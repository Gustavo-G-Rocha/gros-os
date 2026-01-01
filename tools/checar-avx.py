#!/usr/bin/env python3
"""Acha quem exige AVX, AVX2, FMA, BMI ou AVX-512 num sistema montado ou em pacotes .deb (spike K, ADR 0045).

    sudo tools/checar-avx.py /srv/gros-lab/iso/full/root                 # varre; a segunda rodada usa o cache
    sudo tools/checar-avx.py RAIZ --provar                               # e carrega/executa os suspeitos
    sudo tools/checar-avx.py RAIZ --so-arquivos '/opt/ros/*'             # só uma parte
    tools/checar-avx.py dist/extras/*.deb dist/ros/*.deb                 # .deb em vez de raiz
    tools/checar-avx.py --md docs/evidencias/avx.md *.jsonl              # junta varreduras (--json) sem medir de novo
    tools/checar-avx.py --gros dist/*.deb                                # guarda do `make lint` (regra 10)

O note B (Ivy Bridge) tem AVX e F16C, mas não AVX2, FMA, BMI, LZCNT nem MOVBE. As VMs do laboratório não têm nem AVX.

Vereditos, por arquivo e depois por pacote (vale o pior arquivo):
  exige-avx2   usa AVX2, FMA, BMI ou AVX-512 sem perguntar: não roda no note B
  exige-avx    usa só AVX sem perguntar: roda no note B, morre nas VMs do laboratório
  conferir     tem a instrução, e nada no arquivo mostra se há escolha: rode com --provar ou decida à mão
  escolhe      tem a instrução e escolhe ao rodar (cpuid, ifunc, glibc-hwcaps ou consulta a outra biblioteca)
  limpo        nenhuma instrução além do x86-64 com SSE

Decisões tomadas à mão ficam em tools/avx-conferidos.ini, cada uma com a prova; de lá sai também a lista que o gros doctor
mostra numa CPU que não roda o programa. Saída 1 se houver "exige-avx2" ou "conferir" sem explicação lá. Não olha: kernel e módulos (escolhem pelo kernel), bibliotecas .a,
programas .exe, binário dentro de .jar ou .asar, código que um compilador JIT gera na hora. Precisa de binutils.
A edição Full inteira, sem montar a ISO: tools/avx-da-full.sh.
"""
from __future__ import annotations

import argparse
import configparser
import fnmatch
import hashlib
import importlib.util
import json
import multiprocessing
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True            # com sudo, um __pycache__ do root travaria o repositório
REPO = Path(__file__).resolve().parent.parent
CONFERIDOS = REPO / "tools" / "avx-conferidos.ini"
CACHE = REPO / "build" / "avx-cache.jsonl"
VERSAO_MEDIDA = 1          # suba quando medir() mudar: o cache antigo deixa de valer
ORDEM = ("limpo", "escolhe", "exige-avx", "conferir", "exige-avx2")          # do melhor para o pior


def _modulo(nome: str, caminho: Path):
    if nome not in sys.modules:
        spec = importlib.util.spec_from_file_location(nome, caminho)
        sys.modules[nome] = m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    return sys.modules[nome]


REG_AVX = _modulo("ros_deb_construir", REPO / "tools/ros-deb/construir.py").REG_AVX            # ymm e zmm
FLAG_PROIBIDA = sys.modules["ros_deb_construir"].FLAG_PROIBIDA

# ------------------------------------------------------------------------------------------ medir um arquivo

# O grep corta a saída do objdump antes do Python: sem ele a varredura da Lite levaria horas a mais.
FILTRO = (r"^[0-9a-f]+ <|%xmm|\s(v[a-z]|cpuid|xgetbv|andn|bextr|bls[ir]|blsmsk|bzhi|mulx|pdep|pext|rorx|sarx|shlx|shrx"
          r"|lzcnt|movbe)")
INSTR = re.compile(r"^\s*[0-9a-f]+:\s+(?:\{\w+\}\s+)?(\S+)\s*(.*)$")
FUNCAO = re.compile(r"^[0-9a-f]+ <(.+)>:$")
NAO_AVX = re.compile(r"^(verr|verw|vm[a-z]*(call|func|launch|resume|load|run|save|read|write|clear|ptrld|ptrst|xoff|xon)"
                     r"[lwq]?|vmgexit)$")
FMA = re.compile(r"^vfn?m(add|sub)")
BMI = re.compile(r"^(andn|bextr|blsi|blsr|blsmsk|bzhi|mulx|pdep|pext|rorx|sarx|shlx|shrx|lzcnt|movbe)[lqw]?$")
AVX512 = re.compile(r"%zmm|%k[0-7]\b|%[xy]mm(1[6-9]|2\d|3[01])\b")
AVX2_SEMPRE = re.compile(r"^(vpbroadcast|vbroadcasti|vextracti|vinserti|v(p)?gather|vpsllv|vpsrlv|vpsrav|vpblendd|vpmaskmov"
                         r"|vperm(q|d|pd|ps)$)")
AVX1_YMM = re.compile(r"^(vpermil|vperm2f128|vptest)")

# nome de símbolo de quem pergunta à CPU, ou de quem guarda uma versão por CPU
PERGUNTA = re.compile(r"cpu_?(id|flags?|features?|supports?|capab|detect|info|model|indicator|has)|get_?cpu|hwcap|getauxval"
                      r"|checkHardwareSupport|instruction_?set|simd_?(level|support|detect|cap)"
                      r"|x86_64_v[34]|GetChosenTarget"                              # GEGL; Highway (libjxl)
                      r"|(^|[_.\d])(avx2?|avx512\w*|fma3?|haswell|hsw|skx)([_.\d]|$)", re.I)
# arquivo que é a própria variante: quem escolhe é o programa que o carrega
VARIANTE = re.compile(r"glibc-hwcaps/|[-_./](x86[-_]64[-_]v[34]|avx2?|avx512\w*|haswell|hsw|skylakex?|skx|zen\d?|alderlake)[-_./]", re.I)


def classe(mn: str, ops: str) -> str | None:
    """'avx512' | 'fma' | 'avx2' | 'bmi' | 'avx' | 'sse' | 'cpuid' | None de uma instrução em sintaxe AT&T."""
    if mn in ("cpuid", "xgetbv"):
        return "cpuid"
    if BMI.match(mn):
        return "bmi"
    if not mn.startswith("v") or NAO_AVX.match(mn):
        return "sse" if "%xmm" in ops else None
    if AVX512.search(ops):
        return "avx512"
    if FMA.match(mn):
        return "fma"
    if AVX2_SEMPRE.match(mn) or (mn.startswith("vbroadcasts") and ops.startswith("%xmm")):   # da memória é AVX
        return "avx2"
    if mn.startswith(("vp", "vmovntdqa", "vmpsadbw", "vdbpsadbw")) and REG_AVX.search(ops) and not AVX1_YMM.match(mn):
        return "avx2"
    return "avx" if "%" in ops or mn.startswith("vzero") else None


def contar(linhas) -> dict:
    """Conta as instruções da saída do objdump e guarda um exemplo por classe."""
    n: dict[str, int] = defaultdict(int)
    exemplo: dict[str, str] = {}
    funcao = "?"
    for linha in linhas:
        f = FUNCAO.match(linha)
        if f:
            funcao = f.group(1)
            continue
        i = INSTR.match(linha)
        c = i and classe(i.group(1), i.group(2))
        if c:
            n[c] += 1
            if c not in exemplo and c not in ("sse", "cpuid"):
                exemplo[c] = f"{funcao[:80]}: {' '.join(linha.split())[:110]}"
    return {"n": dict(n), "exemplo": exemplo}


def medir(caminho: Path) -> dict:
    """Mede um ELF. Só o que é fato sobre o conteúdo entra aqui (vai para o cache por sha256)."""
    amb = dict(os.environ, LC_ALL="C")
    od = subprocess.Popen(["objdump", "-d", "-w", "--no-show-raw-insn", str(caminho)], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=amb)
    gr = subprocess.Popen(["grep", "-aE", FILTRO], stdin=od.stdout, stdout=subprocess.PIPE, env=amb, text=True,
                          errors="replace")
    od.stdout.close()
    m = contar(gr.stdout)
    gr.wait()
    erro = od.stderr.read().decode(errors="replace").strip()
    if od.wait() or gr.returncode > 1:
        m["erro"] = (erro or f"objdump saiu com {od.returncode}")[:200]
    m["sinais"] = []
    if any(c in m["n"] for c in ("avx", "avx2", "fma", "bmi", "avx512")):
        r = subprocess.run(["readelf", "-W", "--dyn-syms", "--symbols", "--relocs", str(caminho)], capture_output=True,
                           text=True, errors="replace", env=amb)
        nomes, ifunc = set(), False
        for linha in r.stdout.splitlines():
            ifunc = ifunc or " IFUNC " in linha or "_IRELATIV" in linha
            p = linha.split()
            if len(p) >= 8 and p[0].endswith(":") and PERGUNTA.search(p[7]):
                nomes.add(p[7].split("@")[0][:70])
        if "cpuid" in m["n"]:
            m["sinais"].append("cpuid")
        if ifunc:
            m["sinais"].append("ifunc")
        m["sinais"] += sorted(nomes, key=lambda s: (len(s), s))[:4]
    return m


# --------------------------------------------------------------------------------------------------- veredito

def novas(n: dict) -> int:
    """Instruções que o Ivy Bridge não tem."""
    return sum(n.get(c, 0) for c in ("avx2", "fma", "bmi", "avx512"))


def veredito(m: dict, caminho: str) -> tuple[str, str]:
    """(veredito, motivo) de um arquivo medido."""
    n = m["n"]
    vex, sse, alem = sum(n.get(c, 0) for c in ("avx", "avx2", "fma", "avx512")), n.get("sse", 0), novas(n)
    if m.get("erro"):
        return "conferir", f"objdump falhou: {m['erro']}"
    if not vex and not alem:
        return "limpo", ""
    v = VARIANTE.search(caminho)
    if v:
        return "escolhe", f"variante carregada por quem escolhe ({v.group(0).strip('-_./')} no caminho)"
    # Compilado inteiro com -mavx*, o gcc troca TODA instrução SSE pela versão VEX. Quem escolhe ao rodar guarda as duas.
    if vex >= 30 and sse * 20 < vex:
        pior = next((c for c in ("avx512", "avx2", "fma", "bmi") if n.get(c)), "avx")
        return ("exige-avx2" if alem else "exige-avx",
                f"compilado inteiro com AVX: {vex} instruções VEX e {sse} SSE; `{m['exemplo'][pior]}`")
    if m["sinais"]:
        return "escolhe", "escolhe por " + ", ".join(m["sinais"][:3])
    return "conferir", f"{resumo(n)}, sem sinal de escolha; `{next(iter(m['exemplo'].values()))}`"


def resumo(n: dict) -> str:
    return ", ".join(f"{n[c]} {r}" for c, r in (("avx", "AVX"), ("avx2", "AVX2"), ("fma", "FMA"), ("bmi", "BMI"),
                                                ("avx512", "AVX-512")) if n.get(c))


def ler_conferidos(ini: Path = CONFERIDOS) -> list[dict]:
    """Seções [glob do caminho]: veredito, prova (obrigatórios); comando = o que o --provar executa dentro da raiz.
    De quem exige: programa, pede e saida (o que o gros doctor diz), ou aceito = por que não precisa de aviso."""
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cp.read(ini, encoding="utf-8")
    regras = []
    for s in cp.sections():
        r = {"glob": s, **cp[s]}
        if r.get("veredito") not in ORDEM or not r.get("prova", "").strip():
            raise SystemExit(f"{ini}: [{s}] precisa de veredito ({', '.join(ORDEM)}) e de prova")
        aviso = [bool(r.get(c, "").strip()) for c in ("programa", "pede", "saida")]
        if any(aviso) != all(aviso) or (r["veredito"].startswith("exige") and not (all(aviso) or r.get("aceito"))):
            raise SystemExit(f"{ini}: [{s}] exige CPU nova: diga programa, pede e saida, ou aceito")
        regras.append(r)
    return regras


# --------------------------------------------------------------------------------------------------- arquivos

def arquitetura(caminho: Path) -> int:
    """e_machine de um ELF (62 = x86-64, 3 = i386); 0 se não for ELF."""
    try:
        with open(caminho, "rb", buffering=0) as f:           # sem buffer: são centenas de milhares de arquivos
            c = f.read(20)
    except OSError:
        return 0
    return int.from_bytes(c[18:20], "little") if c[:4] == b"\x7fELF" and len(c) == 20 else 0


FORA = {"proc", "sys", "dev", "run", "tmp", "boot", "usr/lib/modules", "lib/modules", "var/lib/flatpak/repo",
        "var/cache", "var/tmp"}


def elfs(raiz: Path, so: str = "*"):
    """Caminhos (relativos à raiz) dos ELF x86, um por inode, sem seguir link nem sair do disco da raiz.
    Do menor para o maior: meia dúzia de gigantes (LLVM, WebEngine) leva metade do tempo e fica para o fim."""
    achados, vistos, disco = [], set(), raiz.stat().st_dev
    for d, subs, arqs in os.walk(raiz):
        rel = Path(d).relative_to(raiz)
        subs[:] = sorted(s for s in subs if (rel / s).as_posix() not in FORA and not (Path(d) / s).is_symlink()
                         and (Path(d) / s).stat().st_dev == disco)
        for a in sorted(arqs):
            p = Path(d) / a
            if not fnmatch.fnmatchcase("/" + (rel / a).as_posix(), so):
                continue
            st = p.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size < 64 or (st.st_ino, st.st_dev) in vistos:
                continue
            if arquitetura(p) in (62, 3):
                vistos.add((st.st_ino, st.st_dev))
                achados.append((st.st_size, (rel / a).as_posix()))
    return [c for _, c in sorted(achados)]


def donos(raiz: Path) -> tuple[dict[str, str], dict[str, str]]:
    """({caminho: pacote}, {pacote: versão}) pela base do dpkg da raiz."""
    de, versoes = {}, {}
    for lista in sorted((raiz / "var/lib/dpkg/info").glob("*.list")):
        pac = lista.name[:-5].split(":")[0]
        for linha in lista.read_text(encoding="utf-8", errors="replace").splitlines():
            c = linha.lstrip("/")
            de[c] = pac
            if re.match(r"(lib|lib64|bin|sbin)/", c):                # /usr unificado: o dpkg guarda o nome antigo
                de.setdefault("usr/" + c, pac)
    estado = raiz / "var/lib/dpkg/status"
    if estado.is_file():
        for bloco in estado.read_text(encoding="utf-8", errors="replace").split("\n\n"):
            campos = dict(l.split(": ", 1) for l in bloco.splitlines() if ": " in l and l[0] != " ")
            if "Package" in campos and "Version" in campos:
                versoes[campos["Package"]] = campos["Version"]
    return de, versoes


def dono(caminho: str, de: dict[str, str]) -> str:
    if caminho in de:
        return de[caminho]
    f = re.match(r"var/lib/flatpak/(?:app|runtime)/([^/]+)/", caminho)
    return f"flatpak:{f.group(1)}" if f else "(sem pacote) /" + "/".join(caminho.split("/")[:3])


class Cache:
    def __init__(self, arquivo: Path):
        self.arquivo, self.dados = arquivo, {}
        if arquivo.is_file():
            for linha in arquivo.read_text(encoding="utf-8").splitlines():
                try:
                    d = json.loads(linha)
                except ValueError:                                   # rodada interrompida no meio da linha
                    continue
                if d.get("v") == VERSAO_MEDIDA:
                    self.dados[d["sha256"]] = d["m"]
        arquivo.parent.mkdir(parents=True, exist_ok=True)

    def olhar(self, caminho: Path) -> tuple[str, dict]:
        """(sha256, medida) de um arquivo; não grava (roda também nos processos do --processos)."""
        with open(caminho, "rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        return sha, self.dados.get(sha) or medir(caminho)

    def medir_todos(self, caminhos: list[Path], processos: int):
        if processos < 2:
            yield from (self.guardar(*self.olhar(c)) for c in caminhos)
            return
        with multiprocessing.get_context("fork").Pool(processos) as grupo:
            yield from (self.guardar(*sm) for sm in grupo.imap(self.olhar, caminhos))

    def guardar(self, sha: str, m: dict) -> dict:
        if sha not in self.dados:
            self.dados[sha] = m
            with open(self.arquivo, "a", encoding="utf-8") as f:
                f.write(json.dumps({"v": VERSAO_MEDIDA, "sha256": sha, "m": m}, ensure_ascii=False) + "\n")
            if os.environ.get("SUDO_UID"):
                os.chown(self.arquivo, int(os.environ["SUDO_UID"]), int(os.environ.get("SUDO_GID", "-1")))
        return self.dados[sha]


def julgar(caminho: str, pacote: str, m: dict, regras: list[dict]) -> dict:
    """A linha de um arquivo medido: caminho, pacote, veredito, motivo, a medida e, se houver, aceito."""
    v, motivo = veredito(m, caminho.lstrip("/"))
    linha = {"caminho": caminho, "pacote": pacote, "veredito": v, "motivo": motivo, "n": m["n"], "medida": m}
    if v != "limpo":
        for r in regras:
            if fnmatch.fnmatchcase(caminho, r["glob"]):
                linha.update(veredito=r["veredito"], motivo=r["prova"].replace("\n", " "), aceito=r.get("aceito") or r.get("saida", ""))
                break
    return linha


def lista_do_doctor(regras: list[dict]) -> str:
    """O /usr/share/gros/processador.tsv, que o tools/gros/cli/doctor_cpu.py lê."""
    um = lambda s: " ".join(s.split())  # noqa: E731
    return ("# Gerado do tools/avx-conferidos.ini: arquivo, instruções que ele exige, programa, o que fazer (ADR 0045)\n"
            + "".join("\t".join((r["glob"], um(r["pede"]), um(r["programa"]), um(r["saida"]))) + "\n"
                      for r in regras if r.get("programa")))


def varrer(raiz: Path, de: dict[str, str], cache: Cache, regras: list[dict], so: str = "*", processos: int = 1) -> list[dict]:
    """Uma linha por ELF (ver julgar)."""
    saida = []
    todos = elfs(raiz, so)
    for i, (c, m) in enumerate(zip(todos, cache.medir_todos([raiz / c for c in todos], processos))):
        saida.append(julgar("/" + c, dono(c, de), m, regras))
        if i % 500 == 499:
            print(f"   {i + 1} de {len(todos)} arquivos...", file=sys.stderr, flush=True)
    return saida


# ------------------------------------------------------------------------------------------- prova executando

# Espaços de nomes próprios (montagem, processos, rede) e a raiz por baixo de um overlay: nada é escrito nela e as
# montagens somem com o processo. O programa roda como nobody.
CAIXA = r"""
set -e
M=$1 R=$2; shift 2
mount -t tmpfs gros-avx "$M"
mkdir "$M/up" "$M/work" "$M/r"
mount -t overlay overlay -o "lowerdir=$R,upperdir=$M/up,workdir=$M/work" "$M/r"
mount -t proc proc "$M/r/proc"
mount -t tmpfs dev "$M/r/dev"
for d in null zero full random urandom; do : > "$M/r/dev/$d"; mount --bind "/dev/$d" "$M/r/dev/$d"; done
mkdir -m 1777 "$M/r/dev/shm"
mount -t tmpfs -o mode=1777 tmp "$M/r/tmp"
exec chroot "$M/r" setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs "$@"
"""
EMULADO = ("qemu-x86_64", "-cpu", "IvyBridge")
CARREGAR = "import ctypes,sys; ctypes.CDLL(sys.argv[1]); print('carregou')"


def na_caixa(raiz: Path, argv: list[str], limite: int = 120) -> tuple[str, str]:
    """('ok' | 'sigill' | 'erro', detalhe) de um comando rodado dentro da raiz, numa CPU sem AVX2. Se esta tem, o comando
    roda no processador emulado do note B; um programa que ele chame sairia da emulação: por isso não passa por shell."""
    if _modulo("gros_externos", REPO / "tools/externos.py")._cpu_tem_avx2():
        if not (raiz / "usr/bin/qemu-x86_64").exists():
            return "erro", "esta CPU tem AVX2: instale o qemu-user na raiz"
        argv = [*EMULADO, *argv]
    ros = "for s in /opt/ros/*/setup.sh; do [ ! -f $s ] || . $s; done; exec \"$@\""
    with tempfile.TemporaryDirectory(prefix="gros-avx-") as m:
        try:
            r = subprocess.run(["unshare", "--mount", "--net", "--pid", "--fork", "--kill-child", "sh", "-c", CAIXA, "caixa",
                                m, str(raiz.resolve()), "env", "-i", "PATH=/usr/bin:/bin:/usr/sbin", "HOME=/tmp",
                                "LC_ALL=C.UTF-8", "QT_QPA_PLATFORM=offscreen", "sh", "-c", ros, "sh", *argv],
                               capture_output=True, text=True, errors="replace", timeout=limite)
        except subprocess.TimeoutExpired:
            return "ok", f"continuava rodando depois de {limite} s"
    texto = " ".join((r.stdout + " " + r.stderr).split())[-220:]
    if r.returncode in (-4, 132) or "signal 4" in texto or "Illegal instruction" in texto or "SIGILL" in texto:
        d = subprocess.run(["dmesg"], capture_output=True, text=True, errors="replace").stdout
        traps = [l.split("] ", 1)[-1] for l in d.splitlines() if "invalid opcode" in l]
        return "sigill", "morre com SIGILL" + (f" ({traps[-1]})" if traps else "")
    return ("ok" if r.returncode == 0 else "erro"), f"código {r.returncode}: {texto}"


def condenar(l: dict) -> None:
    """Quem morreu com SIGILL exige, diga o que disser o objdump."""
    if l["prova_estado"] == "sigill" and not l["veredito"].startswith("exige"):
        l.update(veredito="exige-avx2" if novas(l["n"]) else "exige-avx", motivo="morre com SIGILL", aceito="")


def como_provar(l: dict, regras: list[dict]) -> tuple[list[str], str]:
    """(comando, como contar) da prova de um arquivo: o `comando` da regra; senão, carregar a biblioteca ou `--version`."""
    regra = next((r for r in regras if fnmatch.fnmatchcase(l["caminho"], r["glob"])), {})
    if regra.get("comando"):
        return shlex.split(regra["comando"]), f"`{regra['comando']}`"
    if ".so" in Path(l["caminho"]).name or ".node" in l["caminho"]:
        return ["/usr/bin/python3", "-c", CARREGAR, l["caminho"]], "dlopen"
    return [l["caminho"], "--version"], "`--version`"


def provar(raiz: Path, linhas: list[dict], regras: list[dict], processos: int = 1) -> None:
    """Carrega ou executa cada arquivo com instrução nova, menos as variantes; anota em cada linha."""
    def um(l):
        argv, feito = como_provar(l, regras)
        estado, detalhe = na_caixa(raiz, argv)
        l["prova"] = f"{feito}: {detalhe if estado != 'ok' else 'roda sem AVX2'}"
        l["prova_estado"] = estado
        condenar(l)
        print(f"   {estado:6} {l['caminho']}: {l['prova'][:160]}", file=sys.stderr, flush=True)

    with ThreadPoolExecutor(processos) as grupo:
        list(grupo.map(um, [l for l in linhas if l["veredito"] != "limpo" and not VARIANTE.search(l["caminho"])]))


# ------------------------------------------------------------------------------------------------------ saída

def por_pacote(linhas: list[dict], versoes: dict[str, str]) -> list[dict]:
    grupos = defaultdict(list)
    for l in linhas:
        grupos[l["pacote"]].append(l)
    saida = []
    for p, ls in grupos.items():
        pior = max((l["veredito"] for l in ls), key=ORDEM.index)
        do_pior = [l for l in ls if l["veredito"] == pior]
        saida.append({"pacote": p, "versao": versoes.get(p, ""), "elf": len(ls), "veredito": pior, "arquivos": do_pior,
                      "aceito": pior == "limpo" or all(l.get("aceito") for l in do_pior)})
    return sorted(saida, key=lambda g: (-ORDEM.index(g["veredito"]), g["pacote"]))


def tabela_md(pacotes: list[dict]) -> str:
    """Tabela dos pacotes que têm alguma instrução nova; os limpos só entram na contagem."""
    cont = {v: sum(p["veredito"] == v for p in pacotes) for v in ORDEM}
    t = [f"{len(pacotes)} pacotes com binário: " + ", ".join(f"{cont[v]} {v}" for v in reversed(ORDEM)) + ".", "",
         "| Pacote | Versão | Veredito | Arquivos | Prova |", "|---|---|---|---|---|"]
    for p in pacotes:
        if p["veredito"] == "limpo":
            continue
        a = p["arquivos"]
        provas = dict.fromkeys(l["motivo"] + (f"; {l['prova']}" if l.get("prova_estado") in ("ok", "sigill") else "") for l in a)
        prova = " / ".join(list(provas)[:2]).replace("|", "\\|")
        nomes = ", ".join(f"`{Path(l['caminho']).name}`" for l in a[:3]) + (f" e mais {len(a) - 3}" if len(a) > 3 else "")
        t.append(f"| {p['pacote']} | {p['versao']} | {p['veredito']} | {nomes} | {prova} |")
    return "\n".join(t) + "\n"


def guarda_gros(debs: list[str], cache: Cache) -> int:
    """Regra 10: pacote gros-* não leva instrução além do x86-64 básico, nem se escolher ao rodar."""
    ruins = []
    for deb in debs:
        for l in linhas_do_deb(Path(deb), cache, []):
            if l["veredito"] != "limpo":
                ruins.append(f"{Path(deb).name}: {l['caminho']}: {resumo(l['n']) or l['motivo']}")
    for montar in sorted((REPO / "packages").glob("*/montar")):
        for i, linha in enumerate(montar.read_text(encoding="utf-8").splitlines(), 1):
            f = FLAG_PROIBIDA.search(linha.split("#")[0])
            if f:
                ruins.append(f"{montar.relative_to(REPO)}:{i}: {f.group(0)}")
    print("\n".join(f"regra 10 (o note B não tem AVX2): {r}" for r in ruins)
          or f"regra 10: {len(debs)} pacotes, nenhuma instrução além do x86-64 básico", file=sys.stderr if ruins else sys.stdout)
    return 1 if ruins else 0


def ler_varredura(arquivo: Path, regras: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """As linhas que um --json gravou, julgadas de novo com as regras de agora. A prova feita (--provar) continua valendo."""
    linhas, versoes = [], {}
    for texto in arquivo.read_text(encoding="utf-8").splitlines():
        d = json.loads(texto)
        l = julgar(d["caminho"], d["pacote"], d["medida"], regras)
        if d.get("prova"):
            l.update(prova=d["prova"], prova_estado=d["prova_estado"])
            condenar(l)
        versoes[d["pacote"]] = d.get("versao", "")
        linhas.append(l)
    return linhas, versoes


def linhas_do_deb(deb: Path, cache: Cache, regras: list[dict]) -> list[dict]:
    pac = subprocess.run(["dpkg-deb", "-f", str(deb), "Package"], capture_output=True, text=True, check=True).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="gros-avx-") as tmp:
        subprocess.run(["dpkg-deb", "-x", str(deb), tmp], check=True)
        ls = varrer(Path(tmp), {}, cache, regras)
    for l in ls:
        l["pacote"] = pac
    return ls


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("alvos", nargs="*", metavar="RAIZ|DEB|JSONL")
    ap.add_argument("--provar", action="store_true", help="carrega/executa os suspeitos dentro da raiz (root; com AVX2 na CPU, pede o qemu-user na raiz)")
    ap.add_argument("--so-arquivos", default="*", metavar="GLOB", help="ex.: '/opt/ros/*'")
    ap.add_argument("--gros", action="store_true", help="guarda dos .deb do GROS: falha com qualquer instrução nova")
    ap.add_argument("--md", type=Path, help="grava a tabela por pacote")
    ap.add_argument("--tsv", type=Path, help="grava todos os pacotes, inclusive os limpos")
    ap.add_argument("--json", type=Path, help="grava uma linha por arquivo, para juntar depois")
    ap.add_argument("--processos", type=int, default=1, metavar="N", help="mede N arquivos ao mesmo tempo")
    ap.add_argument("--tsv-do-doctor", type=Path, metavar="ARQ", help="grava a lista que o gros doctor lê, e sai")
    ap.add_argument("--cache", type=Path, default=CACHE)
    a = ap.parse_args(argv)
    if a.tsv_do_doctor:
        a.tsv_do_doctor.parent.mkdir(parents=True, exist_ok=True)
        a.tsv_do_doctor.write_text(lista_do_doctor(ler_conferidos()), encoding="utf-8")
        return 0
    if not a.alvos:
        ap.error("diga a raiz, os .deb ou as varreduras")
    if hasattr(os, "nice"):
        os.nice(19)
        subprocess.run(["ionice", "-c3", "-p", str(os.getpid())], check=False)
    cache = Cache(a.cache)
    if a.gros:
        return guarda_gros(a.alvos, cache)
    regras = ler_conferidos()
    linhas, versoes = [], {}
    for alvo in map(Path, a.alvos):
        if alvo.is_dir():
            de, v = donos(alvo)
            ls = varrer(alvo, de, cache, regras, a.so_arquivos, a.processos)
            versoes.update(v)
            if a.provar:
                provar(alvo, ls, regras, a.processos)
        elif alvo.suffix == ".deb":
            ls = linhas_do_deb(alvo, cache, regras)
            versoes[ls[0]["pacote"] if ls else ""] = alvo.name.split("_")[1] if "_" in alvo.name else ""
        elif alvo.suffix == ".jsonl":
            ls, v = ler_varredura(alvo, regras)
            versoes.update(v)
        else:
            ap.error(f"{alvo}: nem diretório, nem .deb, nem .jsonl")
        linhas += ls
    pacotes = por_pacote(linhas, versoes)
    if a.md:
        a.md.write_text(tabela_md(pacotes), encoding="utf-8")
    if a.tsv:
        a.tsv.write_text("pacote\tversao\telf\tveredito\n" + "".join(
            f"{p['pacote']}\t{p['versao']}\t{p['elf']}\t{p['veredito']}\n" for p in pacotes), encoding="utf-8")
    if a.json:
        a.json.write_text("".join(json.dumps({"versao": versoes.get(l["pacote"], ""), **l}, ensure_ascii=False) + "\n"
                                  for l in linhas), encoding="utf-8")
    print(f"{len(linhas)} ELF em {len(pacotes)} pacotes")
    ruins = 0
    for p in pacotes:
        if p["veredito"] in ("exige-avx2", "exige-avx", "conferir"):
            ruins += not p["aceito"] and p["veredito"] != "exige-avx"
            print(f"  {p['veredito']:10} {'(aceito) ' if p['aceito'] else ''}{p['pacote']} {p['versao']}")
            for l in p["arquivos"][:6]:
                print(f"             {l['caminho']}: {l['motivo'][:230]}")
    return 1 if ruins else 0


if __name__ == "__main__":
    sys.exit(main())
