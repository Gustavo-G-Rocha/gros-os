"""O trabalho longo do distro_propor, distro_construir e distro_testar (ADR 0037), fora do servidor: quem abre é o ctx.tarefa().

  python3 -I _obra.py propor    <repositório> <branch> <base> <árvore> <mensagem.txt>
  python3 -I _obra.py construir <repositório> <commit>
  python3 -I _obra.py testar    <repositório> <commit>

Cada etapa que dá certo deixa um papel em <estado>/<commit>.<etapa>.json. O distro_enviar só prepara o envio de um commit que
tem os três, então mudar uma linha depois dos testes obriga a refazê-los. Só biblioteca padrão e nada do gros_mcp: este arquivo
também roda sozinho. A pasta do estado vem na variável GROS_OBRA.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata

DIAS = 30                               # papéis e diffs mais velhos que isto saem
PRINCIPAL = "main"
# arquivos do repositório que são trava, ou que decidem quem confere e quem publica; o resto sai da classe que o portão dá ao
# caminho instalado (ver trava() em distro_obra.py)
TRAVAS = ("agent/", "packages/gros-agent/", "packages/gros-mcp/", "packages/gros-archive-keyring/", "packages/gros-repos/",
          "tests/perigosos.txt", "tests/fumaca-agente", ".github/", "CLAUDE.md", "tools/conteiner/", "tools/repo-apt.sh",
          "tools/gros/gros", "tools/gros/cli/agente.py", "tools/gros/cli/claude.py", "tools/gros/cli/changes.py", "tools/gros/cli/snapshot.py")
FORA_DAS_TRAVAS = ("agent/skills/",)


class Erro(RuntimeError):
    """Mensagem para o modelo e para o dono."""


def rodar(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, **kw)


def git(repo: str, *args: str) -> str:
    r = rodar(["git", "-C", repo, *args], env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode:
        raise Erro(f"git {args[0]}: {(r.stderr.strip() or r.stdout.strip())[-600:]}")
    return r.stdout.rstrip("\n")


def slug(assunto: str) -> str:
    """Nome de branch: minúsculas sem acento, no máximo 60 caracteres."""
    ascii_ = unicodedata.normalize("NFKD", assunto).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")[:60].strip("-")


def pasta() -> str:
    p = os.environ["GROS_OBRA"]
    os.makedirs(p, mode=0o700, exist_ok=True)
    return p


def papel(estado: str, commit: str, etapa: str) -> dict:
    """O que a etapa deixou para este commit; {} se ela não passou."""
    try:
        with open(os.path.join(estado, f"{commit}.{etapa}.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar(estado: str, commit: str, etapa: str, dados: dict) -> None:
    destino = os.path.join(estado, f"{commit}.{etapa}.json")
    with open(destino + ".novo", "w", encoding="utf-8") as f:
        json.dump({**dados, "quando": int(time.time())}, f, ensure_ascii=False)
    os.replace(destino + ".novo", destino)


def faxina(estado: str) -> None:
    for n in os.listdir(estado):
        p = os.path.join(estado, n)
        if os.path.isfile(p) and time.time() - os.path.getmtime(p) > DIAS * 86400:
            os.unlink(p)


RE_VERSAO = re.compile(r"(?ms)(^\[distro\](?:(?!^\[).)*?^versao[ \t]*=[ \t]*)(\S+)")


def versao(conf: str) -> str:
    """A versao da seção [distro] de um distro.conf: é a de todo pacote gros-*."""
    m = RE_VERSAO.search(conf)
    if not m:
        raise Erro("o distro.conf do repositório está sem a linha versao na seção [distro]")
    return m.group(2)


def com_versao(conf: str, nova: str) -> str:
    return RE_VERSAO.sub(lambda m: m.group(1) + nova, conf, count=1)


def numero(v: str | None) -> tuple[int, ...]:
    """Para comparar; () se não é só número e ponto (a de um pacote que não segue a versão do GROS, por exemplo)."""
    return tuple(int(n) for n in v.split(".")) if re.fullmatch(r"\d+(\.\d+)*", v or "") else ()


def sha256(caminho: str) -> str:
    with open(caminho, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ao_vivo(args: list[str], repo: str) -> int:
    """Roda com a saída indo para o log da tarefa."""
    sys.stdout.flush()
    return subprocess.run(args, cwd=repo, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT).returncode


# ---------------------------------------------------------------- as etapas

def arvore(repo: str) -> str:
    git(repo, "add", "-A")
    return git(repo, "write-tree")


def propor(repo: str, ramo: str, base: str, esperada: str, mensagem: str) -> None:
    def conferir(quando):
        if git(repo, "symbolic-ref", "--short", "HEAD") != ramo or not ramo.startswith("ajuste/"):
            raise Erro(f"o repositório saiu da branch {ramo} {quando}: nada foi commitado")
        if arvore(repo) != esperada:
            raise Erro(f"os arquivos mudaram {quando}: nada foi commitado. Chame o distro_propor de novo")
    conferir("antes dos testes")
    if ao_vivo(["make", "teste"], repo):
        raise Erro("make teste falhou: nada foi commitado. Conserte na branch e chame o distro_propor de novo com o mesmo assunto")
    conferir("durante os testes")
    if git(repo, "rev-parse", "HEAD^{tree}") != esperada:
        git(repo, "commit", "-q", "-F", mensagem)
    commit = git(repo, "rev-parse", "HEAD")
    if git(repo, "rev-parse", "HEAD^{tree}") != esperada:            # um gancho do git mexeu no que ia ser gravado
        raise Erro("o commit saiu diferente do que foi testado (há gancho em .git/hooks?): chame o distro_propor de novo")
    # em arquivo, porque o diff pode ser grande e ter byte que não é texto
    novo = os.path.join(pasta(), "novo.patch")
    with open(novo, "wb") as f:
        subprocess.run(["git", "-C", repo, "-c", "core.quotePath=false", "diff", "--binary", "--no-ext-diff", "--no-color", base, commit],
                       stdout=f, check=True)
    soma = sha256(novo)
    diff = os.path.join(pasta(), soma + ".patch")
    os.replace(novo, diff)
    guardar(pasta(), commit, "propor", {"base": base, "ramo": ramo, "diff": diff, "diff_sha256": soma})
    print(f"commit {commit[:12]} em {ramo}, com make teste verde. Diff para o revisor: {diff}")


def pasta_dos_debs(commit: str) -> str:
    return os.path.join(pasta(), "deb-" + commit[:12])


def construir(repo: str, commit: str) -> None:
    destino = pasta_dos_debs(commit)
    for n in os.listdir(pasta()):                                    # só os .deb do último build ficam
        if n.startswith("deb-"):
            shutil.rmtree(os.path.join(pasta(), n), ignore_errors=True)
    falhou = ao_vivo(["bash", "tools/conteiner/construir.sh", commit, destino], repo)
    try:
        with open(os.path.join(destino, "lint.txt"), encoding="utf-8", errors="replace") as f:
            lintian = [l.rstrip() for l in f if l.startswith("E: ")]
    except OSError:
        lintian = []
    if falhou:
        raise Erro("o build no contêiner falhou" + ("".join("\n" + l for l in lintian[:20]) or ": veja o log"))
    debs = {n: sha256(os.path.join(destino, n)) for n in sorted(os.listdir(destino)) if n.endswith(".deb")}
    guardar(pasta(), commit, "construir", {"pasta": destino, "debs": debs})
    print(f"{len(debs)} pacotes prontos em {destino}, sem erro do lintian")


def pacotes_tocados(repo: str, base: str, commit: str, debs: str) -> list[str]:
    """Pelos mapas de origem que o próprio build pôs nos .deb."""
    spec = importlib.util.spec_from_file_location("origens", os.path.join(repo, "tools", "origens.py"))
    origens = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(origens)
    mudados = git(repo, "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", base, commit).splitlines()
    if "distro.conf" in mudados:                                     # toda proposta sobe a versão; isso não alcança pacote nenhum
        antes, depois = (git(repo, "show", f"{c}:distro.conf") for c in (base, commit))
        if com_versao(antes, versao(depois)) == depois:
            mudados.remove("distro.conf")
    ini, secoes = "packages/metapacotes.ini", set()
    if ini in mudados:
        secoes = origens.secoes_mudadas(git(repo, "show", f"{base}:{ini}"), git(repo, "show", f"{commit}:{ini}"))
    mapas = {}
    for n in os.listdir(debs):
        if n.endswith(".deb"):
            nome = n.split("_")[0]
            tar = subprocess.run(["dpkg-deb", "--fsys-tarfile", os.path.join(debs, n)], stdout=subprocess.PIPE, check=True).stdout
            mapas[nome] = subprocess.run(["tar", "-xO", f"./usr/share/gros/origens/{nome}.tsv"], input=tar, stdout=subprocess.PIPE,
                                         check=True).stdout.decode()
    return origens.tocados(mapas, mudados, secoes)


def testar(repo: str, commit: str) -> None:
    feito, proposta = papel(pasta(), commit, "construir"), papel(pasta(), commit, "propor")
    base = proposta.get("base") or git(repo, "merge-base", PRINCIPAL, commit)
    tocados = pacotes_tocados(repo, base, commit, feito["pasta"])
    print("pacotes que esta mudança alcança:", ", ".join(tocados) or "nenhum")
    if ao_vivo(["bash", "tools/conteiner/testar.sh", commit, feito["pasta"], *tocados], repo):
        raise Erro("a fumaça no contêiner falhou: as linhas com FALHA dizem o quê")
    guardar(pasta(), commit, "testar", {"pacotes": tocados, "debs": feito["debs"]})


if __name__ == "__main__":
    try:
        {"propor": propor, "construir": construir, "testar": testar}[sys.argv[1]](*sys.argv[2:])
    except Erro as e:
        print(f"PAROU: {e}")
        sys.exit(1)
