"""Quem exige AVX2 (tools/checar-avx.py, ADR 0045). O que depende de gcc e objdump é pulado onde não houver."""
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("checar_avx", RAIZ / "tools/checar-avx.py")
ca = importlib.util.module_from_spec(spec)
sys.modules["checar_avx"] = ca
spec.loader.exec_module(ca)

tem_gcc = pytest.mark.skipif(sys.platform == "win32" or not all(map(shutil.which, ("gcc", "objdump", "readelf", "grep"))),
                             reason="precisa de gcc e binutils")


@pytest.mark.parametrize("instr,esperado", [
    ("vaddps %ymm0,%ymm1,%ymm2", "avx"),
    ("vaddsd %xmm0,%xmm1,%xmm2", "avx"),                     # sem ymm: a checagem do ros-deb não veria
    ("vptest %ymm0,%ymm0", "avx"),
    ("vpaddd %xmm0,%xmm1,%xmm2", "avx"),
    ("vpaddd %ymm0,%ymm1,%ymm2", "avx2"),
    ("vpbroadcastb %xmm0,%xmm1", "avx2"),
    ("vbroadcastss (%rax),%ymm0", "avx"),
    ("vbroadcastss %xmm0,%ymm0", "avx2"),
    ("vfmadd231sd %xmm0,%xmm1,%xmm2", "fma"),
    ("shlx %eax,(%rdi),%ecx", "bmi"),
    ("vpaddd %zmm0,%zmm1,%zmm2", "avx512"),
    ("vmovdqu8 %ymm16,(%rax)", "avx512"),
    ("addsd %xmm0,%xmm1", "sse"),
    ("cpuid ", "cpuid"),
    ("verw 0x10(%rax)", None),
    ("vmcall ", None),
    ("mov %rax,%rbx", None),
])
def test_classe_da_instrucao(instr, esperado):
    mn, _, ops = instr.partition(" ")
    assert ca.classe(mn, ops) == esperado


def medida(sinais=(), **n):
    return {"n": n, "exemplo": {c: f"f: {c}" for c in n if c != "sse"}, "sinais": list(sinais)}


@pytest.mark.parametrize("m,caminho,esperado", [
    (medida(sse=900), "usr/lib/liba.so", "limpo"),
    (medida(avx=900, fma=20, sse=3), "opt/ros/lyrical/lib/libmppi_controller.so", "exige-avx2"),
    (medida(["cpuid"], avx=900, avx2=20, sse=3), "usr/bin/duckdb", "exige-avx2"),       # cpuid não absolve quem é todo AVX
    (medida(avx=900, sse=3), "usr/lib/liba.so", "exige-avx"),
    (medida(["cpuid"], avx=900, avx2=99, sse=5000), "usr/lib/libx265.so", "escolhe"),
    (medida(["checkHardwareSupport"], avx2=99, sse=5000), "usr/lib/libopencv_imgproc.so", "escolhe"),
    (medida(avx2=99, sse=5000), "usr/lib/liba.so", "conferir"),
    (medida(avx=900, avx2=99), "usr/lib/x86_64-linux-gnu/glibc-hwcaps/x86-64-v3/liba.so", "escolhe"),
    (medida(avx=900, avx2=99), "usr/lib/x86_64-linux-gnu/gegl-0.4/gegl-common-x86_64-v3.so", "escolhe"),
    (medida(bmi=4, sse=10), "usr/lib/liba.so", "conferir"),
])
def test_veredito(m, caminho, esperado):
    assert ca.veredito(m, caminho)[0] == esperado


def test_objdump_que_falha_nao_vira_limpo():
    assert ca.veredito({"n": {}, "exemplo": {}, "sinais": [], "erro": "file truncated"}, "usr/bin/x")[0] == "conferir"


def test_conferidos_tem_prova():
    for r in ca.ler_conferidos():
        assert r["glob"].startswith("/"), r
        if r["veredito"].startswith("exige") and r.get("aceito") is not None:
            assert len(r["aceito"]) > 10, r


def test_conferido_sem_prova_e_recusado(tmp_path):
    ini = tmp_path / "c.ini"
    ini.write_text("[/usr/bin/x]\nveredito = escolhe\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        ca.ler_conferidos(ini)


# O x86-64 básico vai escrito: na máquina do GitHub (Ubuntu na variante amd64v3) o gcc usa AVX2 e FMA sem ninguém pedir
BASICO = ["-march=x86-64", "-mtune=generic"]
C = {
    "limpo": ("double f(double *a, int n){double s=0; for(int i=0;i<n;i++) s+=a[i]*a[i]; return s;}", ["-O2"]),
    # laços bastantes para o arquivo ser reconhecido como "inteiro com AVX"
    "exige": ("\n".join(f"double f{k}(double *a, double *b, int n){{double s={k}; for(int i=0;i<n;i++) s+=a[i]*b[i]+a[i]; "
                        "return s;}" for k in range(20)), ["-O3", "-ffast-math", "-mavx2", "-mfma"]),
    "escolhe": ("__attribute__((target_clones(\"avx2,fma\",\"default\"))) double f(double *a, int n)"
                "{double s=0; for(int i=0;i<n;i++) s+=a[i]*a[i]; return s;}\n"
                "double g(double *a, int n){double s=0; for(int i=0;i<n;i++) s-=a[i]/3; return s;}", ["-O3", "-ffast-math"]),
    "conferir": ("#include <immintrin.h>\n__attribute__((target(\"avx2\"))) __m256i f(__m256i a){return _mm256_add_epi32(a,a);}\n"
                 "double g(double *a, int n){double s=0; for(int i=0;i<n;i++) s+=a[i]*3+n; return s;}", ["-O2"]),
}


@pytest.fixture(scope="module")
def raiz(tmp_path_factory):
    """Raiz falsa com uma biblioteca de cada tipo e a base do dpkg."""
    r = tmp_path_factory.mktemp("raiz")
    lib, info = r / "usr/lib", r / "var/lib/dpkg/info"
    lib.mkdir(parents=True), info.mkdir(parents=True)
    estado = ""
    for nome, (fonte, flags) in C.items():
        subprocess.run(["gcc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(lib / f"lib{nome}.so"), *BASICO, *flags],
                       input=fonte, text=True, check=True)
        (info / f"pac-{nome}:amd64.list").write_text(f"/.\n/lib/lib{nome}.so\n", encoding="utf-8")
        estado += f"Package: pac-{nome}\nVersion: 1.0\nDescription: x\n continua\n\n"
    (r / "var/lib/dpkg/status").write_text(estado, encoding="utf-8")
    (lib / "atalho.so").symlink_to("libexige.so")
    (lib / "texto.so").write_text("GROUP ( libc.so.6 ) " * 10, encoding="utf-8")
    return r


@tem_gcc
def test_varredura_de_uma_raiz(raiz, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ca.os, "nice", lambda n: 0)
    args = [str(raiz), "--cache", str(tmp_path / "c.jsonl"), "--md", str(tmp_path / "t.md"), "--tsv", str(tmp_path / "t.tsv"),
            "--json", str(tmp_path / "t.jsonl"), "--processos", "2"]
    assert ca.main(args) == 1
    achado = {l["pacote"]: l for l in map(json.loads, (tmp_path / "t.jsonl").read_text(encoding="utf-8").splitlines())}
    assert {p: l["veredito"] for p, l in achado.items()} == {
        "pac-exige": "exige-avx2", "pac-escolhe": "escolhe", "pac-conferir": "conferir", "pac-limpo": "limpo"}
    assert "ifunc" in achado["pac-escolhe"]["motivo"]
    assert "pac-limpo\t1.0\t1\tlimpo" in (tmp_path / "t.tsv").read_text(encoding="utf-8")
    assert "| pac-exige | 1.0 | exige-avx2 | `libexige.so` |" in (tmp_path / "t.md").read_text(encoding="utf-8")
    # segunda rodada: tudo do cache, nenhum objdump
    monkeypatch.setattr(ca, "medir", lambda p: pytest.fail(f"mediu de novo: {p}"))
    assert ca.main(args[:-2]) == 1


@tem_gcc
def test_conferido_a_mao_vale_e_o_aceito_libera_a_saida(raiz, tmp_path, monkeypatch):
    monkeypatch.setattr(ca.os, "nice", lambda n: 0)
    ini = tmp_path / "c.ini"
    ini.write_text("[/usr/lib/libexige.so]\nveredito = exige-avx2\nprova = SIGILL\naceito = plugin opcional\n"
                   "[/usr/lib/libconferir.so]\nveredito = escolhe\nprova = lido no código\n", encoding="utf-8")
    ler = ca.ler_conferidos
    monkeypatch.setattr(ca, "ler_conferidos", lambda: ler(ini))
    assert ca.main([str(raiz), "--cache", str(tmp_path / "c.jsonl")]) == 0


@tem_gcc
@pytest.mark.skipif(not shutil.which("dpkg-deb"), reason="precisa do dpkg-deb")
@pytest.mark.parametrize("nome,saida", [("limpo", 0), ("escolhe", 1), ("exige", 1)])
def test_guarda_da_regra_10(raiz, tmp_path, monkeypatch, nome, saida):
    """`make lint`: pacote gros-* com qualquer instrução nova é recusado, mesmo que escolha ao rodar."""
    monkeypatch.setattr(ca.os, "nice", lambda n: 0)
    d = tmp_path / "gros-x"
    (d / "DEBIAN").mkdir(parents=True), (d / "usr/lib").mkdir(parents=True)
    (d / "DEBIAN").chmod(0o755)
    (d / "DEBIAN/control").write_text("Package: gros-x\nVersion: 1\nArchitecture: amd64\nMaintainer: a <a@b>\nDescription: x\n",
                                      encoding="utf-8")
    shutil.copy(raiz / f"usr/lib/lib{nome}.so", d / "usr/lib")
    subprocess.run(["dpkg-deb", "--build", str(d), str(tmp_path / "gros-x.deb")], check=True, capture_output=True)
    assert ca.main(["--gros", str(tmp_path / "gros-x.deb"), "--cache", str(tmp_path / "c.jsonl")]) == saida


def test_guarda_le_as_flags_do_montar(tmp_path, monkeypatch, capsys):
    p = tmp_path / "packages/gros-y"
    p.mkdir(parents=True)
    (p / "montar").write_text("# nada de -march=native\ngcc -O2 -march=x86-64-v3 x.c\n", encoding="utf-8")
    monkeypatch.setattr(ca, "REPO", tmp_path)
    assert ca.guarda_gros([], ca.Cache(tmp_path / "c.jsonl")) == 1
    erro = capsys.readouterr().err
    assert "montar:2" in erro and "montar:1" not in erro


def test_o_lint_chama_a_guarda():
    lint = (RAIZ / "Makefile").read_text(encoding="utf-8").split("\nlint:")[1].split("\n\n")[0]
    assert "checar-avx.py --gros dist/*.deb" in lint


def varredura(tmp_path, *linhas):
    arq = tmp_path / "v.jsonl"
    arq.write_text("".join(json.dumps(l) + "\n" for l in linhas), encoding="utf-8")
    return arq


def test_juntar_varreduras_julga_de_novo(tmp_path, monkeypatch, capsys):
    """O que foi medido noutra máquina entra na tabela com as regras de agora, e o SIGILL visto lá continua valendo."""
    monkeypatch.setattr(ca.os, "nice", lambda n: 0, raising=False)
    monkeypatch.setattr(ca.subprocess, "run", lambda *a, **k: None)              # o ionice
    base = {"versao": "2.1", "veredito": "velho", "motivo": "velho", "n": {}}
    arq = varredura(
        tmp_path,
        {**base, "caminho": "/usr/lib/liba.so", "pacote": "a", "medida": medida(avx2=9, sse=500)},
        {**base, "caminho": "/usr/lib/libb.so", "pacote": "b", "medida": medida(["cpuid"], avx2=9, sse=500),
         "prova": "dlopen: morre com SIGILL", "prova_estado": "sigill"},
        {**base, "caminho": "/usr/lib/libc.so", "pacote": "c", "medida": medida(sse=5)})
    regras = [{"glob": "/usr/lib/liba.so", "veredito": "escolhe", "prova": "lido no código"}]
    monkeypatch.setattr(ca, "ler_conferidos", lambda: regras)
    assert ca.main([str(arq), "--cache", str(tmp_path / "c.jsonl"), "--md", str(tmp_path / "t.md")]) == 1
    md = (tmp_path / "t.md").read_text(encoding="utf-8")
    assert "| a | 2.1 | escolhe | `liba.so` | lido no código |" in md
    assert "| b | 2.1 | exige-avx2 | `libb.so` | morre com SIGILL" in md
    assert "3 pacotes com binário: 1 exige-avx2" in md and "| c |" not in md


@pytest.mark.parametrize("tem_avx2,emulado", [(True, True), (False, False)])
def test_prova_roda_na_cpu_emulada_quando_esta_tem_avx2(tmp_path, monkeypatch, tem_avx2, emulado):
    monkeypatch.setattr(ca._modulo("gros_externos", RAIZ / "tools/externos.py"), "_cpu_tem_avx2", lambda: tem_avx2)
    (tmp_path / "usr/bin").mkdir(parents=True)
    if tem_avx2:
        assert ca.na_caixa(tmp_path, ["true"])[0] == "erro"                      # sem o emulador a prova não vale
        (tmp_path / "usr/bin/qemu-x86_64").touch()
    visto = []
    monkeypatch.setattr(ca.subprocess, "run", lambda argv, **k: visto.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    assert ca.na_caixa(tmp_path, ["prog", "--version"])[0] == "ok"
    assert visto[0][-2:] == ["prog", "--version"]
    assert (visto[0][-5:-2] == ["qemu-x86_64", "-cpu", "IvyBridge"]) is emulado
