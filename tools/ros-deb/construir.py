#!/usr/bin/env python3
"""Compila em .deb os pacotes ROS que não têm release para o ROS do GROS (ADR 0017).

    tools/ros-deb/construir.py [pacote...] [--instalar-deps] [--instalar] [--isolar-rede] [--jobs N]
    tools/ros-deb/construir.py [pacote...] --arvore      # só imprime o sha256 da árvore (para o fontes.ini)

Para cada seção de tools/ros-deb/fontes.ini, na ordem do arquivo:
  1. baixa o código no commit FIXADO, confere o SHA do commit e o sha256 da árvore exportada
                                                                        (rede: github.com)
  2. aplica os remendos e, se houver, o package.xml nosso; confere que todo pacote que os launch files
     usam está declarado no package.xml (ou no "sugere" do fontes.ini)
  3. bloom-generate rosdebian --ros-distro <ros>, com um rosdep isolado   (rede: rosdistro no GitHub)
     que também conhece os pacotes desta receita (um pode depender do outro)
  4. ajusta o debian/: argumentos de CMake, Maintainer do GROS, Suggests, changelog com a origem, data fixa
  5. confere as dependências de build; --instalar-deps instala o que faltar (sudo apt-get)
  6. fakeroot debian/rules binary                                       (SEM rede; --isolar-rede prova)
  7. confere as flags de compilação efetivas no log (nada de -march=native, x86-64-v2/v3/v4, -mavx...)
     e as instruções dos binários (nada do x86-64-v3: AVX/AVX2/FMA/F16C, BMI1/BMI2, LZCNT, MOVBE, AVX-512)
  8. dist/ros/<pacote>.deb + dist/ros/MANIFESTO.txt

Precisa: ROS <ros> em /opt/ros/<ros>, python3-bloom, python3-rosdep, fakeroot, debhelper, dpkg-dev,
git, patch e binutils. Logs em build/ros-deb/logs/. Nada é gravado fora de build/ e dist/ (nem o
temporário: TMPDIR vira build/ros-deb/tmp; só o --instalar/--instalar-deps mexem no sistema, via apt).
"""
from __future__ import annotations

import argparse
import configparser
import email.utils
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent.parent
TRAB = RAIZ / "build" / "ros-deb"
DIST = RAIZ / "dist" / "ros"

# rosdep padrão (o mesmo do /etc/ros/rosdep/sources.list.d/20-default.list do "rosdep init")
ROSDEP_PADRAO = """yaml https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/base.yaml
yaml https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/python.yaml
yaml https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/ruby.yaml
gbpdistro https://raw.githubusercontent.com/ros/rosdistro/master/releases/fuerte.yaml fuerte
"""

# Flags que fariam o binário exigir CPU mais nova que x86-64 básico (o note B não tem AVX2).
FLAG_PROIBIDA = re.compile(
    r"(?<!\S)-(?:march|mtune|mcpu)=(?!x86-64(?:\s|$)|generic(?:\s|$))\S+"   # qualquer -march= que não seja o básico
    r"|(?<!\S)-m(?:avx\S*|fma4?|bmi2?|f16c|lzcnt|movbe|sse4\S*|ssse3|popcnt|amx\S*)(?=\s|$)"
)
COMPILADOR = re.compile(r"(?:^|\s)(?:/usr/bin/)?(?:c\+\+|g\+\+|gcc|cc|clang\+\+|clang)(?:-\d+)?\s.*\s-c\s")

# Instruções do x86-64-v3 (e acima) no binário = não roda no note B (sem AVX2/FMA/BMI). Lidas do
# "objdump -d" (sintaxe AT&T, uma instrução por linha):
#   - qualquer operando ymm/zmm, registrador de máscara %k ou de tile %tmm (AVX, AVX2, AVX-512, AMX);
#   - mnemônico VEX/EVEX ("v...") sobre xmm, e vzeroupper/vzeroall (AVX, AVX2 em xmm, FMA, F16C);
#   - BMI1, BMI2, LZCNT e MOVBE (o resto do x86-64-v3, que não é VEX).
# O tzcnt NÃO conta: o GCC para x86-64 genérico emite "rep bsf", que o objdump mostra como tzcnt e que
# uma CPU sem BMI1 executa como bsf (mesmo resultado para entrada diferente de zero, o caso do ctz).
REG_AVX = re.compile(r"%(?:[yz]mm\d+|k[0-7]|tmm\d)\b")
LINHA_OBJDUMP = re.compile(r"^\s*[0-9a-f]+:\s+(\S.*)$")
PREFIXOS_X86 = {"lock", "rep", "repz", "repnz", "repe", "repne", "notrack", "bnd", "data16", "addr32",
                "cs", "ds", "es", "fs", "gs", "ss", "{vex}", "{vex3}", "{evex}"}
NAO_V3_ESCALAR = {"andn", "bextr", "blsi", "blsmsk", "blsr", "bzhi", "mulx", "pdep", "pext", "rorx", "sarx",
                  "shlx", "shrx", "lzcnt", "movbe"}

# Launch files: o que eles usam de outros pacotes (package='x', get_package_share_directory('x'),
# $(find-pkg-share x), pkg="x" no XML) e os módulos Python que importam (launch, launch_ros...).
LAUNCH_PACOTE = re.compile(r"""\b(?:package|pkg)\s*=\s*['"]([A-Za-z_]\w*)['"]"""
                           r"""|get_package_share_directory\(\s*['"]([A-Za-z_]\w*)['"]"""
                           r"""|\$\(find-pkg-share\s+([A-Za-z_]\w*)\)""")
LAUNCH_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)", re.M)


@dataclass
class Fonte:
    nome: str
    repo: str
    commit: str
    ref: str = ""
    arvore: str = ""
    pasta: str = ""
    package_xml: str = ""
    remendos: list[str] = field(default_factory=list)
    sugere: list[str] = field(default_factory=list)
    cmake: str = ""
    inc: int = 1

    def deb(self, ros: str) -> str:
        return f"ros-{ros}-{self.nome.replace('_', '-')}"


def falhar(msg: str) -> "None":
    print(f"ERRO: {msg}", file=sys.stderr)
    sys.exit(1)


def distro() -> configparser.SectionProxy:
    cp = configparser.ConfigParser()
    cp.read(RAIZ / "distro.conf", encoding="utf-8")
    return cp["distro"]


def ler_fontes(arquivo: Path = AQUI / "fontes.ini") -> list[Fonte]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(arquivo, encoding="utf-8")
    fontes = []
    for nome in cp.sections():
        s = cp[nome]
        f = Fonte(nome=nome, repo=s["repo"].strip(), commit=s["commit"].strip(), ref=s.get("ref", "").strip(),
                  arvore=s.get("arvore", "").strip(),
                  pasta=s.get("pasta", "").strip().strip("/"), package_xml=s.get("package_xml", "").strip(),
                  remendos=s.get("remendos", "").split(), sugere=s.get("sugere", "").split(),
                  cmake=" ".join(s.get("cmake", "").split()), inc=int(s.get("inc", "1")))
        fontes.append(f)
    return fontes


def problemas_das_fontes(fontes: list[Fonte], exigir_arvore: bool = True) -> list[str]:
    """Conferência estática (sem rede) — também usada pelo pytest."""
    erros = []
    vistos = set()
    for f in fontes:
        if f.nome in vistos:
            erros.append(f"{f.nome}: seção repetida")
        vistos.add(f.nome)
        if not re.fullmatch(r"[a-z][a-z0-9_]*", f.nome):
            erros.append(f"{f.nome}: nome de pacote ROS inválido")
        if not f.repo.startswith("https://"):
            erros.append(f"{f.nome}: repo precisa ser https")
        if not re.fullmatch(r"[0-9a-f]{40}", f.commit):
            erros.append(f"{f.nome}: commit precisa ser o SHA completo (40 hex), não '{f.commit}'")
        if exigir_arvore and not re.fullmatch(r"[0-9a-f]{64}", f.arvore):
            erros.append(f"{f.nome}: arvore precisa ser o sha256 da árvore (64 hex; construir.py --arvore)")
        for s in f.sugere:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", s):
                erros.append(f"{f.nome}: sugere com nome de pacote ROS inválido: '{s}'")
        if f.inc < 1:
            erros.append(f"{f.nome}: inc precisa ser >= 1")
        for r in f.remendos:
            if not (AQUI / r).is_file():
                erros.append(f"{f.nome}: remendo {r} não existe")
        if f.package_xml:
            p = AQUI / f.package_xml
            if not p.is_file():
                erros.append(f"{f.nome}: package_xml {f.package_xml} não existe")
            elif f"<name>{f.nome}</name>" not in p.read_text(encoding="utf-8"):
                erros.append(f"{f.nome}: package_xml com <name> diferente da seção")
        if "-march" in f.cmake or "-mavx" in f.cmake or "x86-64-v" in f.cmake:
            erros.append(f"{f.nome}: cmake com flag de CPU proibida")
    return erros


def rodar(cmd: list[str], *, cwd: Path | None = None, env: dict | None = None, log: Path | None = None,
          checar: bool = True, entrada: bytes | None = None) -> subprocess.CompletedProcess:
    if log:
        with open(log, "ab") as saida:
            saida.write(("\n$ " + " ".join(cmd) + "\n").encode())
            saida.flush()
            r = subprocess.run(cmd, cwd=cwd, env=env, stdout=saida, stderr=subprocess.STDOUT, input=entrada)
    else:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, input=entrada)
    if checar and r.returncode != 0:
        detalhe = ""
        if log:
            detalhe = "\n" + "\n".join(log.read_text(errors="replace").splitlines()[-40:])
        else:
            detalhe = "\n" + (r.stderr or b"").decode(errors="replace")[-3000:]
        falhar(f"falhou ({r.returncode}): {' '.join(cmd)}{detalhe}")
    return r


# --------------------------------------------------------------------------- 1. código
def baixar(f: Fonte) -> Path:
    """Repositório git em build/ros-deb/fontes/<nome>, com o commit fixado presente e conferido."""
    git = TRAB / "fontes" / f.nome
    if not (git / ".git").exists():
        git.mkdir(parents=True, exist_ok=True)
        rodar(["git", "init", "-q", str(git)])
        rodar(["git", "-C", str(git), "remote", "add", "origin", f.repo])
    rodar(["git", "-C", str(git), "remote", "set-url", "origin", f.repo])
    tem = subprocess.run(["git", "-C", str(git), "cat-file", "-e", f"{f.commit}^{{commit}}"], capture_output=True)
    if tem.returncode != 0:
        print(f"   baixando {f.repo} @ {f.commit[:12]}")
        r = subprocess.run(["git", "-C", str(git), "fetch", "-q", "--depth", "1", "origin", f.commit], capture_output=True)
        if r.returncode != 0:                       # servidor que não entrega commit avulso: clone inteiro
            rodar(["git", "-C", str(git), "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*", "--tags"])
    real = rodar(["git", "-C", str(git), "rev-parse", f"{f.commit}^{{commit}}"]).stdout.decode().strip()
    if real != f.commit:
        falhar(f"{f.nome}: o commit baixado é {real}, não {f.commit}")
    # a tag/ramo de referência ainda aponta para o mesmo commit? (só avisa: quem manda é o SHA)
    if f.ref:
        r = subprocess.run(["git", "-C", str(git), "ls-remote", "origin", f"refs/tags/{f.ref}", f"refs/tags/{f.ref}^{{}}",
                            f"refs/heads/{f.ref}"], capture_output=True, text=True)
        alvos = {l.split()[0] for l in r.stdout.splitlines() if l.strip()}
        if r.returncode == 0 and alvos and f.commit not in alvos:
            print(f"   aviso: '{f.ref}' hoje aponta para {', '.join(sorted(a[:12] for a in alvos))}, "
                  f"não para o commit fixado {f.commit[:12]} (o build segue com o fixado)")
    return git


def data_do_commit(git: Path, commit: str) -> int:
    return int(rodar(["git", "-C", str(git), "log", "-1", "--format=%ct", commit]).stdout.decode().strip())


def exportar(f: Fonte, git: Path, destino: Path) -> None:
    """Cópia limpa (sem .git) da pasta do pacote, direto do objeto do commit."""
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)
    arvore = f"{f.commit}:{f.pasta}" if f.pasta else f.commit
    tar = rodar(["git", "-C", str(git), "archive", "--format=tar", arvore]).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(destino, filter="data")


def sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def sha256_arvore(raiz: Path) -> str:
    """sha256 do CONTEÚDO de uma árvore: uma linha "tipo sha256 caminho" por arquivo, em ordem de caminho
    (tipo: f arquivo, x executável, l link). Não depende da versão do git nem do formato do tar, ao
    contrário de um sha256 do "git archive"; é o que o fontes.ini fixa em "arvore"."""
    h = hashlib.sha256()
    for p in sorted(raiz.rglob("*"), key=lambda q: q.relative_to(raiz).as_posix()):
        rel = p.relative_to(raiz).as_posix()
        if p.is_symlink():
            linha = f"l {hashlib.sha256(os.readlink(p).encode()).hexdigest()} {rel}"
        elif p.is_file():
            linha = f"{'x' if p.stat().st_mode & 0o100 else 'f'} {sha256(p)} {rel}"
        else:
            continue                                # diretório: implícito nos caminhos (o git não guarda vazio)
        h.update(linha.encode("utf-8", "surrogateescape") + b"\n")
    return h.hexdigest()


def deps_declaradas(package_xml: str) -> set[str]:
    """Chaves de execução do package.xml (formato 2/3): depend, exec_depend e run_depend."""
    raiz = ET.fromstring(package_xml)
    return {e.text.strip() for tag in ("depend", "exec_depend", "run_depend") for e in raiz.iter(tag) if e.text}


def deps_dos_launch(pkg: Path) -> dict[str, set[str]]:
    """{pacote ROS: {launch files que o usam}}: package='x', get_package_share_directory('x'), pkg="x",
    $(find-pkg-share x) e os imports que não são da biblioteca padrão do Python (launch, launch_ros...)."""
    usados: dict[str, set[str]] = {}
    for arq in sorted(pkg.rglob("*")):
        partes = arq.relative_to(pkg).parts
        e_launch = ".launch." in arq.name or "_launch." in arq.name or "launch" in partes[:-1]
        if not e_launch or arq.suffix not in (".py", ".xml", ".yaml") or "debian" in partes or not arq.is_file():
            continue
        texto = arq.read_text(encoding="utf-8", errors="replace")
        nomes = {next(g for g in grupos if g) for grupos in LAUNCH_PACOTE.findall(texto)}
        if arq.suffix == ".py":
            nomes |= {m for m in LAUNCH_IMPORT.findall(texto) if m not in sys.stdlib_module_names}
        for n in nomes:
            usados.setdefault(n, set()).add(arq.name)
    return usados


def launch_sem_dependencia(f: Fonte, pkg: Path) -> dict[str, set[str]]:
    """O que os launch files usam e o package.xml não declara (nem o "sugere" do fontes.ini aceita).
    Módulo Python "x" conta como declarado pela chave "x" ou "python3-x" (convenção do rosdep)."""
    declaradas = deps_declaradas((pkg / "package.xml").read_text(encoding="utf-8")) | {f.nome} | set(f.sugere)
    return {n: arqs for n, arqs in deps_dos_launch(pkg).items()
            if n not in declaradas and f"python3-{n}" not in declaradas}


def preparar_codigo(f: Fonte, pkg: Path, mantenedor: str, log: Path) -> None:
    for r in f.remendos:
        rodar(["patch", "-p1", "--batch", "--forward", "--no-backup-if-mismatch", "-i", str(AQUI / r)], cwd=pkg, log=log)
    if f.package_xml:
        nome, email_ = email.utils.parseaddr(mantenedor)
        xml = (AQUI / f.package_xml).read_text(encoding="utf-8")
        xml = xml.replace("@MANTENEDOR_NOME@", nome).replace("@MANTENEDOR_EMAIL@", email_)
        (pkg / "package.xml").write_text(xml, encoding="utf-8")
    if not (pkg / "package.xml").is_file():
        falhar(f"{f.nome}: não há package.xml em {f.pasta or 'raiz'} (use package_xml = ...)")
    # um launch file que sobe nó de pacote não declarado instala, mas morre no "ros2 launch" de um sistema
    # sem esse pacote (foi o caso do tf2_ros no LDROBOT, remendo 0005)
    faltam = launch_sem_dependencia(f, pkg)
    if faltam:
        falhar(f"{f.nome}: os launch files usam pacotes que o package.xml não declara: "
               + "; ".join(f"{n} ({', '.join(sorted(a))})" for n, a in sorted(faltam.items()))
               + "\n       declare com <exec_depend> (remendo no package.xml) ou, se for opcional, em 'sugere' no fontes.ini")


# --------------------------------------------------------------------------- 3. rosdep + bloom
def rosdep_isolado(fontes: list[Fonte], ros: str) -> dict:
    """rosdep só desta receita: as listas padrão + as chaves dos pacotes que compilamos aqui."""
    base = TRAB / "rosdep"
    lista = base / "sources.list.d"
    if base.exists():
        shutil.rmtree(base)
    lista.mkdir(parents=True)
    yaml = "".join(f"{f.nome}:\n  ubuntu: [{f.deb(ros)}]\n" for f in fontes)
    (base / "gros.yaml").write_text("# gerado por tools/ros-deb/construir.py — pacotes compilados pelo GROS\n" + yaml)
    (lista / "10-gros.list").write_text(f"yaml file://{base / 'gros.yaml'}\n")
    padrao = Path("/etc/ros/rosdep/sources.list.d/20-default.list")
    (lista / "20-default.list").write_text(padrao.read_text() if padrao.is_file() else ROSDEP_PADRAO)
    env = dict(os.environ, ROSDEP_SOURCE_PATH=str(lista), ROS_HOME=str(base / "home"), ROS_DISTRO=ros,
               PYTHONWARNINGS="ignore")
    print("   rosdep update (isolado em build/ros-deb/rosdep)")
    rodar(["rosdep", "update", "--rosdistro", ros], env=env, log=TRAB / "logs" / "rosdep.log")
    return env


def bloom(pkg: Path, f: Fonte, d, env_rosdep: dict, log: Path) -> None:
    rodar(["bloom-generate", "rosdebian", "--os-name", "ubuntu", "--os-version", d["codinome_base"],
           "--ros-distro", d["ros"], "-i", str(f.inc)], cwd=pkg, env=env_rosdep, log=log)
    if not (pkg / "debian" / "rules").is_file():
        falhar(f"{f.nome}: o bloom não gerou debian/rules")


def ajustar_rules(rules: str) -> str:
    """debian/rules do bloom: $(GROS_CMAKE_ARGS) no dh_auto_configure e --parallel no dh (no compat 9 do
    bloom o dh não paraleliza sozinho; o parallel=N do DEB_BUILD_OPTIONS só vale com isso)."""
    alvo = "$(BUILD_TESTING_ARG)"
    if rules.count(alvo) != 1:
        raise ValueError("debian/rules do bloom mudou de formato: não achei $(BUILD_TESTING_ARG) uma única vez")
    rules = rules.replace(alvo, alvo + " \\\n\t\t$(GROS_CMAKE_ARGS)")
    dh = re.compile(r"^(\tdh \$@)(?= )", re.M)
    if len(dh.findall(rules)) != 1:
        raise ValueError("debian/rules do bloom mudou de formato: não achei a linha 'dh $@' uma única vez")
    return dh.sub(r"\1 --parallel", rules)


def com_suggests(control: str, pacotes: list[str]) -> str:
    """Suggests no pacote binário do debian/control do bloom (o package.xml não tem como dizer "opcional")."""
    if not pacotes:
        return control
    i = control.find("\nPackage: ")
    m = re.compile(r"^Description:", re.M).search(control, i + 1) if i >= 0 else None
    if not m or re.compile(r"^Suggests:", re.M).search(control, i + 1):
        raise ValueError("debian/control do bloom mudou de formato: sem 'Package:'/'Description:' ou já com Suggests")
    return control[:m.start()] + f"Suggests: {', '.join(pacotes)}\n" + control[m.start():]


def ajustar_debian(pkg: Path, f: Fonte, d, data: int) -> tuple[str, str]:
    deb = pkg / "debian"
    (deb / "rules").write_text(ajustar_rules((deb / "rules").read_text()))

    control = (deb / "control").read_text()
    m = re.search(r"^Maintainer: (.*)$", control, re.M)
    original = m.group(1) if m else ""
    control = re.sub(r"^Maintainer: .*$", f"Maintainer: {d['mantenedor']}", control, count=1, flags=re.M)
    # o bloom põe aspas no nome ("Fulano" <e-mail>): compara nome+e-mail, não o texto
    if original and email.utils.parseaddr(original) != email.utils.parseaddr(d["mantenedor"]):
        control = control.replace(f"Maintainer: {d['mantenedor']}\n",
                                  f"Maintainer: {d['mantenedor']}\nXSBC-Original-Maintainer: {original}\n", 1)
    pagina = f.repo[:-4] if f.repo.endswith(".git") else f.repo
    control = re.sub(r"^Homepage: .*$", f"Homepage: {pagina}", control, count=1, flags=re.M)
    control = com_suggests(control, [f"ros-{d['ros']}-{s.replace('_', '-')}" for s in f.sugere])
    (deb / "control").write_text(control)

    # changelog: uma entrada nossa, com a origem exata e a data do commit (build reproduzível)
    cab = (deb / "changelog").read_text().splitlines()[0]
    m = re.match(r"^(\S+) \(([^)]+)\) (\S+);", cab)
    if not m:
        raise ValueError(f"changelog do bloom inesperado: {cab}")
    pacote, versao, serie = m.groups()
    linhas = [f"{pacote} ({versao}) {serie}; urgency=medium", "",
              f"  * Compilado pelo GROS (tools/ros-deb, ADR 0017): sem release no rosdistro {d['ros']}.",
              f"  * Fonte: {f.repo} @ {f.commit}" + (f" ({f.ref})" if f.ref else "")]
    for r in f.remendos:
        linhas.append(f"  * Remendo: {Path(r).name} (sha256 {sha256(AQUI / r)[:16]})")
    if f.package_xml:
        linhas.append(f"  * package.xml do GROS: {f.package_xml} (sha256 {sha256(AQUI / f.package_xml)[:16]})")
    if f.cmake:
        linhas.append(f"  * CMake: {f.cmake}")
    linhas += ["", f" -- {d['mantenedor']}  {email.utils.formatdate(data, usegmt=False)}", ""]
    (deb / "changelog").write_text("\n".join(linhas))
    return pacote, versao


# --------------------------------------------------------------------------- 5. dependências de build
def faltando(pkg: Path) -> list[str]:
    # SEM o perfil nocheck de propósito: o micro_ros_agent faz find_package(ament_lint_auto/ament_cmake_gtest
    # REQUIRED) mesmo sem testes, e o bloom marca esses como <!nocheck>. Instalar as de teste é o seguro.
    env = dict(os.environ, LC_ALL="C")
    env.pop("DEB_BUILD_PROFILES", None)
    r = subprocess.run(["dpkg-checkbuilddeps"], cwd=pkg, env=env, capture_output=True, text=True)
    if r.returncode == 0:
        return []
    m = re.search(r"unmet build dependencies: (.*)", r.stderr, re.I)
    if not m:
        falhar(f"dpkg-checkbuilddeps: {r.stderr.strip()}")
    return nomes_unmet(m.group(1))


def nomes_unmet(texto: str) -> list[str]:
    """'a (>= 1) b | c <!nocheck> d:any' -> ['a', 'b', 'd'] (de alternativas, a primeira)."""
    texto = re.sub(r"\([^)]*\)|<[^>]*>|\[[^]]*\]", " ", texto)
    texto = re.sub(r"\s*\|\s*", "|", texto)
    return [item.split("|")[0].split(":")[0] for item in texto.split()]


def apt_instalar(itens: list[str], reinstalar: bool = False) -> None:
    # --reinstall: um .deb recompilado com a MESMA versão (inc não subiu) não seria trocado pelo apt
    cmd = ["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=900",
           "install", "-y", "-q", "--no-install-recommends", *(["--reinstall"] if reinstalar else []), *itens]
    print("   instalando: " + " ".join(Path(i).name for i in itens))
    rodar(cmd, log=TRAB / "logs" / "apt.log")


def resolver_deps(pkg: Path, f: Fonte, instalar: bool) -> None:
    falta = faltando(pkg)
    if not falta:
        return
    if not instalar:
        falhar(f"{f.nome}: faltam dependências de build: {' '.join(falta)}\n"
               "       rode de novo com --instalar-deps (usa sudo apt-get) ou instale à mão.")
    locais = {p.name.split("_")[0]: p for p in DIST.glob("*.deb")}
    apt_instalar([str(locais[n]) if n in locais else n for n in falta])
    if faltando(pkg):
        falhar(f"{f.nome}: ainda faltam dependências: {' '.join(faltando(pkg))}")


# --------------------------------------------------------------------------- 6. build
def compilar(pkg: Path, f: Fonte, d, jobs: int, isolar_rede: bool, log: Path) -> None:
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": os.environ.get("HOME", "/tmp"),
           "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "DEB_BUILD_PROFILES": "nocheck",
           "DEB_BUILD_OPTIONS": f"nocheck noautodbgsym parallel={jobs}", "GROS_CMAKE_ARGS": f.cmake}
    cmd = ["fakeroot", "debian/rules", "binary"]
    if isolar_rede:
        # namespace de rede vazio (só loopback desligado): se o build tentar baixar algo, falha aqui
        u, g = os.getuid(), os.getgid()
        cmd = ["sudo", "-n", "unshare", "--net", "--", "setpriv", f"--reuid={u}", f"--regid={g}", "--init-groups",
               "env", "-i", *[f"{k}={v}" for k, v in env.items()], *cmd]
        rodar(cmd, cwd=pkg, log=log)
    else:
        rodar(cmd, cwd=pkg, env=env, log=log)


# --------------------------------------------------------------------------- 7. CPU
def checar_flags(texto_log: str) -> tuple[int, list[str], str]:
    """(nº de compilações vistas, linhas com flag proibida, flags de otimização/arquitetura encontradas)."""
    vistas, ruins, flags = 0, [], set()
    for linha in texto_log.splitlines():
        if not COMPILADOR.search(linha):
            continue
        vistas += 1
        if FLAG_PROIBIDA.search(linha):
            ruins.append(linha.strip()[:300])
        flags.update(t for t in linha.split() if re.fullmatch(r"-O\S*|-m\S+|-flto\S*|-f(?:cf|stack)-\S+", t))
    return vistas, ruins, " ".join(sorted(flags))


def march_padrao(ajuda: str) -> str:
    """O -march que o gcc usa quando ninguém pede, lido do "gcc -Q --help=target"."""
    m = re.search(r"^\s*-march=\s+(\S+)", ajuda, re.M)
    return m.group(1) if m else ""


def instrucao_proibida(linha: str) -> str:
    """Linha do objdump -d -> o motivo, se a instrução for do x86-64-v3 ou acima; "" se for permitida."""
    m = LINHA_OBJDUMP.match(linha)
    if not m:
        return ""
    tokens = m.group(1).split()
    while tokens and tokens[0] in PREFIXOS_X86:
        tokens = tokens[1:]
    if not tokens:
        return ""
    mnem, operandos = tokens[0], " ".join(tokens[1:])
    if REG_AVX.search(operandos):
        return "AVX/AVX-512 (ymm/zmm/k)"
    if mnem in ("vzeroupper", "vzeroall") or (mnem.startswith("v") and "%xmm" in operandos):
        return "VEX sobre xmm (AVX/AVX2/FMA/F16C)"
    if mnem in NAO_V3_ESCALAR or (mnem[-1:] in ("b", "w", "l", "q") and mnem[:-1] in NAO_V3_ESCALAR):
        return "BMI1/BMI2/LZCNT/MOVBE"
    return ""


def instrucoes_proibidas(disassembly: str) -> dict[str, tuple[int, str]]:
    """{motivo: (quantas, primeira instrução)} num texto do objdump -d."""
    achadas: dict[str, tuple[int, str]] = {}
    for linha in disassembly.splitlines():
        motivo = instrucao_proibida(linha)
        if motivo:
            n, ex = achadas.get(motivo, (0, LINHA_OBJDUMP.match(linha).group(1).strip()))
            achadas[motivo] = (n + 1, ex)
    return achadas


def checar_binarios(deb: Path) -> tuple[int, dict[str, str]]:
    """(nº de ELFs, {arquivo: resumo das instruções proibidas}) — x86-64-v3 no binário = não roda no note B."""
    with tempfile.TemporaryDirectory(prefix="ros-deb-") as tmp:
        rodar(["dpkg-deb", "-x", str(deb), tmp])
        elfs, ruins = 0, {}
        for p in Path(tmp).rglob("*"):
            if p.is_symlink() or not p.is_file():
                continue
            with open(p, "rb") as fh:
                if fh.read(4) != b"\x7fELF":
                    continue
            elfs += 1
            dis = rodar(["objdump", "-d", "--no-show-raw-insn", str(p)]).stdout.decode(errors="replace")
            achadas = instrucoes_proibidas(dis)
            if achadas:
                ruins[str(p.relative_to(tmp))] = "; ".join(f"{motivo}: {n} (ex.: {ex})"
                                                           for motivo, (n, ex) in sorted(achadas.items()))
        return elfs, ruins


# --------------------------------------------------------------------------- 8. saída
def escrever_manifesto(fontes: list[Fonte], ros: str) -> None:
    por_deb = {f.deb(ros): f for f in fontes}
    linhas = ["# dist/ros — pacotes ROS compilados pelo GROS (tools/ros-deb, ADR 0017). Gerado; não edite.",
              "# arquivo  sha256  origem"]
    for deb in sorted(DIST.glob("*.deb")):
        f = por_deb.get(deb.name.split("_")[0])
        origem = f"{f.repo}@{f.commit}" if f else "?"
        linhas.append(f"{deb.name}  {sha256(deb)}  {origem}")
    (DIST / "MANIFESTO.txt").write_text("\n".join(linhas) + "\n")


def construir(f: Fonte, fontes: list[Fonte], d, env_rosdep: dict, a) -> Path:
    print(f">> {f.nome}")
    log = TRAB / "logs" / f"{f.nome}.log"
    log.write_text(f"# {f.nome}: {f.repo} @ {f.commit}\n")
    git = baixar(f)
    trab = TRAB / "trab" / f.nome
    if trab.exists():
        shutil.rmtree(trab)                     # sem sobra (nem .deb velho) da rodada anterior
    pkg = trab / f.nome
    exportar(f, git, pkg)
    arvore = sha256_arvore(pkg)
    if arvore != f.arvore:
        falhar(f"{f.nome}: a árvore de {f.commit[:12]} tem sha256 {arvore}, mas o fontes.ini fixa {f.arvore}")
    preparar_codigo(f, pkg, d["mantenedor"], log)
    bloom(pkg, f, d, env_rosdep, log)
    pacote, versao = ajustar_debian(pkg, f, d, data_do_commit(git, f.commit))
    resolver_deps(pkg, f, a.instalar_deps)
    print(f"   compilando {pacote} {versao} (log: {log.relative_to(RAIZ)})")
    compilar(pkg, f, d, a.jobs, a.isolar_rede, log)

    vistas, ruins, flags = checar_flags(log.read_text(errors="replace"))
    if vistas == 0:
        falhar(f"{f.nome}: não achei nenhuma linha de compilação no log — não dá para conferir as flags")
    if ruins:
        falhar(f"{f.nome}: flag de CPU proibida em {len(ruins)} compilação(ões):\n  " + "\n  ".join(ruins[:5]))
    print(f"   flags conferidas em {vistas} compilações: {flags}")

    debs = sorted(trab.glob(f"{pacote}_*.deb"))
    if len(debs) != 1:
        falhar(f"{f.nome}: esperava 1 .deb em {trab}, achei {len(debs)}")
    elfs, ruins_bin = checar_binarios(debs[0])
    if ruins_bin:
        falhar(f"{f.nome}: instruções do x86-64-v3 no binário (o note B não roda): {ruins_bin}")
    print(f"   binários conferidos: {elfs} ELF, nenhuma instrução AVX/FMA/BMI/LZCNT/MOVBE")

    DIST.mkdir(parents=True, exist_ok=True)
    for velho in DIST.glob(f"{pacote}_*.deb"):
        velho.unlink()
    destino = DIST / debs[0].name
    shutil.move(str(debs[0]), destino)
    print(f"   pronto: {destino.relative_to(RAIZ)}")
    return destino


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pacotes", nargs="*", help="só estes (padrão: todos do fontes.ini, na ordem)")
    ap.add_argument("--instalar-deps", action="store_true", help="instala dependências de build que faltarem (sudo apt-get)")
    ap.add_argument("--instalar", action="store_true", help="no fim, instala os .deb gerados neste sistema (sudo apt-get)")
    ap.add_argument("--isolar-rede", action="store_true", help="compila num namespace sem rede (sudo unshare)")
    ap.add_argument("--jobs", type=int, default=max(1, min(os.cpu_count() or 1, 4)))
    ap.add_argument("--conferir", action="store_true", help="só confere o fontes.ini (sem rede) e sai")
    ap.add_argument("--arvore", action="store_true",
                    help="baixa cada fonte e imprime o sha256 da árvore exportada (o 'arvore' do fontes.ini) e sai")
    a = ap.parse_args()

    fontes = ler_fontes()
    erros = problemas_das_fontes(fontes, exigir_arvore=not a.arvore)
    if erros:
        falhar("fontes.ini:\n  " + "\n  ".join(erros))
    if a.conferir:
        print(f"fontes.ini ok: {len(fontes)} fontes")
        return 0
    desconhecidos = set(a.pacotes) - {f.nome for f in fontes}
    if desconhecidos:
        falhar(f"pacote(s) fora do fontes.ini: {' '.join(sorted(desconhecidos))}")
    escolhidas = [f for f in fontes if not a.pacotes or f.nome in a.pacotes]

    # temporário dentro de build/ (o /tmp da forja é tmpfs com cota; e "nada fora de build/ e dist/")
    tmp = TRAB / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["TMPDIR"] = str(tmp)
    tempfile.tempdir = None

    if a.arvore:
        for f in escolhidas:
            destino = TRAB / "arvore" / f.nome
            exportar(f, baixar(f), destino)
            print(f"[{f.nome}]\ncommit = {f.commit}\narvore = {sha256_arvore(destino)}")
            shutil.rmtree(destino)
        return 0

    d = distro()
    if not Path(f"/opt/ros/{d['ros']}/setup.sh").is_file():
        falhar(f"ROS {d['ros']} não está em /opt/ros/{d['ros']} (instale ros-{d['ros']}-ros-base e ros-dev-tools)")
    for prog in ("git", "patch", "gcc", "bloom-generate", "rosdep", "fakeroot", "dpkg-checkbuilddeps", "dh", "objdump"):
        if not shutil.which(prog):
            falhar(f"falta o programa '{prog}'")
    # na variante amd64v3 do Ubuntu o gcc gera x86-64-v3 sem flag no log; sem isto só o binário pronto reprovaria
    march = march_padrao(subprocess.run(["gcc", "-Q", "--help=target"], capture_output=True, text=True).stdout)
    if march != "x86-64":
        falhar(f"o gcc desta máquina gera {march or 'não sei que CPU'} por padrão, e o GROS é x86-64 básico (regra fixa 10): "
               "compile no Ubuntu limpo, com sudo make ros-deb-limpo")
    (TRAB / "logs").mkdir(parents=True, exist_ok=True)
    env_rosdep = rosdep_isolado(fontes, d["ros"])

    feitos = [construir(f, fontes, d, env_rosdep, a) for f in escolhidas]
    escrever_manifesto(fontes, d["ros"])
    if a.instalar:
        apt_instalar([str(p) for p in feitos], reinstalar=True)
    print(f"\nROS-DEB: {len(feitos)} pacote(s) em dist/ros/ — ver dist/ros/MANIFESTO.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
