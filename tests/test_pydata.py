"""gros-pydata e os pacotes do R (ADR 0041): a trava, a troca do ambiente sem meio-termo, o gancho da ISO e o catálogo.

As bibliotecas aqui são rodas de mentira; as de verdade, o Jupyter, o R e a CPU sem AVX2 ficam no tests/fumaca-pydata.sh.
"""
import configparser
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "packages/gros-pydata"
TRAVA = PACOTE / "raiz/usr/share/gros/pydata/trava.txt"
linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")
com_venv = pytest.mark.skipif(sys.platform == "win32" or importlib.util.find_spec("ensurepip") is None, reason="precisa do python3-venv")


def catalogo():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    return cp


# ------------------------------------------------------------------ trava e catálogo

def test_trava_fixa_versao_e_soma_de_tudo_que_foi_pedido():
    linhas = [l for l in TRAVA.read_text(encoding="utf-8").splitlines() if not l.startswith("#")]
    for l in linhas:
        assert re.fullmatch(r"[a-z0-9-]+==[\w.]+ --hash=sha256:[0-9a-f]{64}", l), l
    nomes = {l.split("==")[0] for l in linhas}
    assert len(nomes) == len(linhas)
    assert set((PACOTE / "pedido.txt").read_text().split()) <= nomes


def test_python_da_trava_e_o_que_o_pacote_exige():
    v = re.search(r"Python 3\.(\d+)", TRAVA.read_text(encoding="utf-8"))[1]
    control = (PACOTE / "control").read_text(encoding="utf-8")
    assert f"python3 (>= 3.{v})" in control and f"python3 (<< 3.{int(v) + 1})" in control and "python3-venv" in control


def test_catalogo_liga_o_ambiente_e_os_pacotes_do_r():
    cp = catalogo()
    assert [s for s in cp.sections() if "gros-pydata" in cp[s].get("metas", "").split()] == ["gros-eng-controle", "gros-estatistica"]
    assert {"r-cran-qcc", "r-cran-metrology"} <= set(cp["gros-estatistica"]["externo"].split())
    for s in ("gros-eng-controle", "gros-estatistica"):
        assert s in cp["gros-full"]["metas"].split() and s not in cp["gros-lite"]["metas"].split()
        assert "primeiro uso" not in cp[s]["nota"]


def test_pacote_do_r_so_entra_na_pasta_do_r(tmp_path):
    spec = importlib.util.spec_from_file_location("externos_pydata", RAIZ / "tools/externos.py")
    ext = sys.modules["externos_pydata"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ext)
    for nome in ("r-cran-qcc", "r-cran-metrology"):
        r = ext.receitas([nome])[0]
        assert ext.problemas(r) == []
        for ruim in ("/usr/lib/R/site-library/MASS", "/usr/lib/R/site-library/", "/usr/lib/R/library/qcc", f"/opt/gros-extras/{nome}"):
            r.destino = ruim
            assert any("destino" in p for p in ext.problemas(r)), ruim


@linux
def test_compilar_externos_sem_nome_pula_o_que_esta_fora_do_catalogo():
    t = (RAIZ / "tools/compilar-externos.sh").read_text(encoding="utf-8")
    laco = t[t.index('pacotes=""'):t.index('[ -n "$pacotes" ]')]

    def escolhe(*nomes):
        return subprocess.run(["bash", "-euc", f'RAIZ="{RAIZ}"\n{laco}\necho $pacotes', "x", *nomes], capture_output=True,
                              text=True, check=True).stdout.split()
    assert escolhe() == ["r-cran-metrology", "r-cran-qcc"]
    assert escolhe("qcad") == ["qcad"]


@linux
def test_pacote_do_r_compilado_chega_na_iso_full(tmp_path):
    """Do fim do compilar-externos.sh até o dist/ que o iso/construir.sh recebe, com a pasta de artefatos no meio."""
    repo, artefatos, binarios = tmp_path / "repo", tmp_path / "artefatos", tmp_path / "bin"
    for d in (repo / "forja", repo / "tools", repo / "packages", artefatos / "extras", binarios):
        d.mkdir(parents=True)
    for a in ("forja/montar-iso.sh", "tools/externos.py", "distro.conf", "packages/metapacotes.ini"):
        shutil.copy(RAIZ / a, repo / a)
    shutil.copytree(RAIZ / "externos", repo / "externos")
    for nome, corpo in (("make", "exit 0"), ("chown", f'echo "$*" >> {tmp_path}/chown'),
                        ("sudo", 'if [ "$1" = -u ]; then shift 2; exec "$@"; fi; ls dist/extras')):
        (binarios / nome).write_text(f"#!/bin/sh\n{corpo}\n")
        (binarios / nome).chmod(0o755)
    extras = artefatos / "extras"
    (extras / "rstudio_1_amd64.deb").write_text("rstudio")
    (extras / "r-cran-qcc_1.0-0gros1_all.deb").write_text("velho")
    env = {**os.environ, "HOME": str(tmp_path), "GROS_ARTEFATOS": str(artefatos), "PATH": f"{binarios}:{os.environ['PATH']}"}
    spec = importlib.util.spec_from_file_location("externos_guardar", RAIZ / "tools/externos.py")
    ext = sys.modules["externos_guardar"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ext)
    novos = [ext.receitas([n])[0].arquivo_deb for n in ("r-cran-metrology", "r-cran-qcc")]
    chroot = tmp_path / "chroot/tmp/gros/dist/extras"
    chroot.mkdir(parents=True)
    for n in novos:
        (chroot / n).write_text("novo")

    t = (RAIZ / "tools/compilar-externos.sh").read_text(encoding="utf-8")
    funcao = re.search(r"^externos\(\) .*$", t, re.M)[0]
    fim = t[t.index('mkdir -p "$RAIZ/dist/extras"'):]
    compilar = f'RAIZ={repo} T={tmp_path}/chroot dono=pessoa pacotes="r-cran-metrology r-cran-qcc"\n{funcao}\n{fim}'
    for _ in range(2):          # na segunda vez o dist/extras já é uma ligação para os artefatos
        subprocess.run(["bash", "-euo", "pipefail", "-c", compilar], env=env, check=True, capture_output=True)
        # o dist/ criado pelo root tem de passar para a pessoa, senão o "make deb" dela não escreve nele
        assert str(repo / "dist") in (tmp_path / "chown").read_text().split()
        assert sorted(os.listdir(extras)) == sorted([*novos, "rstudio_1_amd64.deb"])
        r = subprocess.run(["bash", str(repo / "forja/montar-iso.sh"), "full"], env=env)
        log = (tmp_path / "gros-lab/logs/iso-full.log").read_text()
        assert r.returncode == 0 and set(novos) <= set(log.split()) and "r-cran-qcc_1.0" not in log, log
    subprocess.run([sys.executable, str(repo / "tools/externos.py"), "guardar"], env=env, check=True)
    assert (extras / novos[0]).read_text() == "novo"
    # fora da forja não há a pasta, e a compilação termina bem do mesmo jeito
    shutil.rmtree(artefatos)
    subprocess.run(["bash", "-euo", "pipefail", "-c", compilar], env=env, check=True, capture_output=True)
    assert not artefatos.exists()


# ------------------------------------------------------------------ /usr/lib/gros/pydata/ambiente

def roda_de_mentira(pasta):
    """Um ipykernel vazio, com os arquivos de kernel que o de verdade instala; devolve a linha da trava."""
    alvo = pasta / "ipykernel-1.0-py3-none-any.whl"
    arquivos = {"ipykernel/__init__.py": "", "ipykernel-1.0.data/data/share/jupyter/kernels/python3/logo-64x64.png": "png",
                "ipykernel-1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: ipykernel\nVersion: 1.0\n",
                "ipykernel-1.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: teste\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    arquivos["ipykernel-1.0.dist-info/RECORD"] = "".join(f"{n},,\n" for n in arquivos)
    with zipfile.ZipFile(alvo, "w") as z:
        for n, c in arquivos.items():
            z.writestr(n, c)
    return f"ipykernel==1.0 --hash=sha256:{hashlib.sha256(alvo.read_bytes()).hexdigest()}\n"


@pytest.fixture
def maquina(tmp_path):
    base, dados, rodas = tmp_path / "opt", tmp_path / "dados", tmp_path / "rodas"
    dados.mkdir()
    rodas.mkdir()
    (dados / "trava.txt").write_text(roda_de_mentira(rodas))
    (dados / "kernel.json").write_text((PACOTE / "raiz/usr/share/gros/pydata/kernel.json").read_text())
    (dados / "conferir.py").write_text("import ipykernel\n")
    t = (PACOTE / "raiz/usr/lib/gros/pydata/ambiente").read_text(encoding="utf-8")
    for de, para in (("\nBASE=/opt/gros\n", f"\nBASE={base}\n"), ("\nDADOS=/usr/share/gros/pydata\n", f"\nDADOS={dados}\n"),
                     ("\nRODAS=/var/cache/gros/pydata ", f"\nRODAS={rodas} "), ('[ "$(id -u)" = 0 ]', "true")):
        assert t.count(de) == 1, de
        t = t.replace(de, para)
    script = tmp_path / "ambiente"
    script.write_text(t)

    # sem internet: o que não estiver em `rodas` falha na hora
    env = {**os.environ, "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}

    def ambiente(acao, espera=True):
        p = subprocess.Popen(["bash", str(script), acao], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        if not espera:
            return p
        saida, erros = p.communicate(timeout=120)
        return subprocess.CompletedProcess(p.args, p.returncode, saida, erros)
    ambiente.base, ambiente.dados, ambiente.rodas = base, dados, rodas
    return ambiente


@com_venv
def test_ambiente_monta_atualiza_e_apaga_sem_meio_termo(maquina):
    base, trava = maquina.base, maquina.dados / "trava.txt"
    assert maquina("status").returncode == 1
    r = maquina("preparar")
    assert r.returncode == 0, r.stdout + r.stderr
    primeiro = os.readlink(base / "pydata")
    assert sorted(os.listdir(base)) == sorted(["pydata", primeiro])
    kernel = base / "pydata/share/jupyter/kernels/gros-dados"
    assert json.loads((kernel / "kernel.json").read_text())["display_name"] == "GROS dados" and (kernel / "logo-64x64.png").exists()
    assert maquina("status").returncode == 0
    assert "em dia" in maquina("preparar").stdout

    # versão nova que não carrega nesta máquina: a de antes fica, e nada sobra da tentativa
    trava.write_text("# nova\n" + trava.read_text())
    assert maquina("status").returncode == 1
    (maquina.dados / "conferir.py").write_text("raise SystemExit('Illegal instruction')\n")
    r = maquina("preparar")
    assert r.returncode != 0 and "nada mudou" in r.stderr
    assert sorted(os.listdir(base)) == sorted(["pydata", primeiro])

    # máquina desligada no meio de outra tentativa: a sobra some, e a pasta que não é nossa fica
    (maquina.dados / "conferir.py").write_text("import ipykernel\n")
    (base / "pydata-0123456789ab").mkdir()
    (base / "pydata-meu").mkdir()
    r = maquina("preparar")
    assert r.returncode == 0, r.stdout + r.stderr
    segundo = os.readlink(base / "pydata")
    assert segundo != primeiro and sorted(os.listdir(base)) == sorted(["pydata", segundo, "pydata-meu"])

    assert maquina("apagar").returncode == 0
    assert os.listdir(base) == ["pydata-meu"]


@com_venv
def test_ambiente_danificado_e_refeito_ao_lado(maquina):
    """Alguém apagou uma biblioteca de dentro do ambiente: a trava continua a mesma, mas ele não serve mais."""
    base = maquina.base
    assert maquina("preparar").returncode == 0
    atual = os.readlink(base / "pydata")
    for esperado in (f"{atual}-2", atual):              # da segunda vez volta ao primeiro nome
        shutil.rmtree(next((base / "pydata/lib").glob("python3*/site-packages/ipykernel")))
        r = maquina("status")
        assert r.returncode == 1 and "danificado" in r.stdout and "preparar" in r.stdout
        # sem as rodas não dá para refazer: o que existe não é apagado
        guardada = maquina.rodas.rename(maquina.rodas.with_name("fora"))
        r = maquina("preparar")
        assert r.returncode != 0 and len(os.listdir(base)) == 2 and (base / "pydata/bin/python").exists()
        guardada.rename(maquina.rodas)
        r = maquina("preparar")
        assert r.returncode == 0, r.stdout + r.stderr
        assert sorted(os.listdir(base)) == ["pydata", esperado]
        assert maquina("status").returncode == 0 and "em dia" in maquina("preparar").stdout


@com_venv
@pytest.mark.parametrize("problema", ["roda trocada", "trava sem soma"])
def test_ambiente_recusa_roda_que_a_trava_nao_garante(maquina, problema):
    assert maquina("preparar").returncode == 0
    antes = os.readlink(maquina.base / "pydata")
    trava = maquina.dados / "trava.txt"
    if problema == "roda trocada":
        trava.write_text("# nova\n" + trava.read_text())
        with zipfile.ZipFile(next(maquina.rodas.glob("*.whl")), "a") as z:
            z.writestr("intruso.py", "")
    else:
        trava.write_text("ipykernel==1.0\n")
    r = maquina("preparar")
    assert r.returncode != 0 and "nada mudou" in r.stderr, r.stdout + r.stderr
    assert sorted(os.listdir(maquina.base)) == ["pydata", antes]


@com_venv
def test_dois_preparar_ao_mesmo_tempo(maquina):
    ps = [maquina("preparar", espera=False) for _ in range(2)]
    saidas = [p.communicate(timeout=120) for p in ps]
    assert [p.returncode for p in ps] == [0, 0], saidas
    assert sorted("em dia" in s for s, _ in saidas) == [False, True], saidas


@linux
def test_atualizacao_que_falha_nao_para_o_apt(tmp_path):
    (tmp_path / "pydata").symlink_to("pydata-0123456789ab")
    t = (PACOTE / "postinst").read_text(encoding="utf-8")
    for de, para in (("/opt/gros/pydata", str(tmp_path / "pydata")), ("/usr/lib/gros/pydata/ambiente", "false")):
        assert t.count(de) == 1
        t = t.replace(de, para)
    r = subprocess.run(["sh", "-c", t, "postinst", "configure"], capture_output=True, text=True, env={**os.environ, "DPKG_ROOT": ""})
    assert r.returncode == 0 and "o anterior continua valendo" in r.stderr


@linux
def test_ambiente_nao_troca_pasta_que_a_pessoa_criou(maquina):
    (maquina.base / "pydata").mkdir(parents=True)
    (maquina.base / "pydata/meu.txt").write_text("x")
    r = maquina("preparar")
    assert r.returncode == 1 and "não foi feito pelo GROS" in r.stderr
    assert maquina("apagar").returncode == 0
    assert (maquina.base / "pydata/meu.txt").exists()


@linux
def test_kernel_e_atalho_para_dentro_do_ambiente(tmp_path):
    """Sem ambiente o atalho não leva a nada, e o Jupyter não lista um kernel que não abriria."""
    subprocess.run(["bash", str(PACOTE / "montar"), str(tmp_path), str(RAIZ)], check=True)
    assert os.readlink(tmp_path / "usr/share/jupyter/kernels/gros-dados") == "/opt/gros/pydata/share/jupyter/kernels/gros-dados"


# ------------------------------------------------------------------ gros dev pydata

@linux
def test_gros_dev_pydata(tmp_path):
    lib, binarios, etc, registro = tmp_path / "lib", tmp_path / "bin", tmp_path / "etc", tmp_path / "chamadas"
    for d in (lib, binarios, etc):
        d.mkdir()
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"))

    def falso(caminho, corpo):
        caminho.parent.mkdir(exist_ok=True)
        caminho.write_text(f"#!/bin/sh\n{corpo}\n")
        caminho.chmod(0o755)
    ambiente = lib / "pydata/ambiente"
    falso(binarios / "sudo", f'echo "sudo $*" >> {registro}; exec "$@"')
    env = {**os.environ, "PATH": f"{binarios}:/usr/bin:/bin", "GROS_LIB": str(lib), "GROS_ETC": str(etc)}

    def gros(acao):
        registro.write_text("")
        r = subprocess.run([sys.executable, "-I", str(RAIZ / "tools/gros/gros"), "dev", "pydata", acao], capture_output=True,
                           text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)
        return r, registro.read_text().splitlines()

    r, _ = gros("status")
    assert r.returncode == 1 and "não instalado" in r.stdout
    # ISO recém-instalada: o apt está sem as listas, e elas vêm antes
    falso(binarios / "apt-cache", "exit 100")
    falso(binarios / "apt-get", "exit 100")
    r, chamadas = gros("preparar")
    assert r.returncode == 1 and "repositório APT do GROS" in r.stderr
    assert chamadas == ["sudo apt-get update", "sudo apt-get install -y gros-pydata"]
    falso(binarios / "apt-cache", "echo Package: gros-pydata")
    # na Lite: instala o pacote e monta
    falso(binarios / "apt-get", f'mkdir -p {ambiente.parent}; printf \'#!/bin/sh\\necho "ambiente $1"; exit 5\\n\' > {ambiente}; chmod +x {ambiente}')
    r, chamadas = gros("preparar")
    assert (r.returncode, r.stdout) == (5, "ambiente preparar\n"), r.stderr
    assert chamadas == ["sudo apt-get install -y gros-pydata", f"sudo {ambiente} preparar"]
    r, chamadas = gros("status")
    assert (r.returncode, r.stdout, chamadas) == (5, "ambiente status\n", [])


# ------------------------------------------------------------------ gancho da ISO

@linux
def test_gancho_dos_externos_diz_como_resolver(tmp_path):
    (tmp_path / "python3").write_text("#!/bin/sh\necho r-cran-qcc; exit 1\n")
    (tmp_path / "python3").chmod(0o755)
    p = subprocess.run(["bash", "-euc", f"REPO={RAIZ} EDICAO=full; . {RAIZ}/iso/ganchos/repos-50-externos.sh"], capture_output=True,
                       text=True, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert p.returncode == 1 and "r-cran-qcc" in p.stderr
    assert "sudo make compilar-externos" in p.stderr and "tools/externos.py guardar" in p.stderr

@linux
@pytest.mark.parametrize("edicao,sem,rc,esperado", [
    ("lite", 0, 0, []), ("full", 1, 0, []),
    ("full", 0, 0, ["mount", "gros dev pydata preparar", "umount"]),
    ("full", 0, 9, ["mount", "gros dev pydata preparar", "umount"])])
def test_gancho_da_iso(tmp_path, edicao, sem, rc, esperado):
    r = tmp_path / "raiz"
    (r / "opt/gros").mkdir(parents=True)
    script = f"""set -euo pipefail
R={r} EDICAO={edicao} SEM_FORNECEDOR={sem} GROS_CACHE={tmp_path}/cache
log() {{ echo "log $*"; }}
mountpoint() {{ return 1; }}
mount() {{ echo mount; [ "$2 $3" = "{tmp_path}/cache/pydata $R/var/cache/gros/pydata" ]; }}
umount() {{ echo umount; }}
dentro() {{ echo "$*"; return {rc}; }}
. {RAIZ}/iso/ganchos/apps-40-pydata.sh
echo fim
"""
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    linhas = [l for l in p.stdout.splitlines() if not l.startswith("log ")]
    assert linhas == esperado + ([] if rc else ["fim"]), p.stderr
    assert p.returncode == (1 if rc else 0)
    assert not (r / "var/cache/gros/pydata").exists()
