"""gros distro preparar|status: deixa este PC pronto para mexer na própria distro (plano 5.11, ADR 0037).

O código do GROS fica em ~/gros-os, clonado do endereço do distro.conf ([repositorio] endereco). O resto do caminho (propor,
construir, testar, preparar o envio) é das ferramentas distro_* do gros-mcp: peça ao Claude com /gros-levar-pra-distro.
Nada aqui lê nem guarda credencial: o login é o do `gh auth login`, que o dono faz.
"""
import configparser
import os
import re
import subprocess
import sys

META = "gros-extra-distro"
# o que cada etapa chama, para dizer o que falta sem depender do nome do pacote
PROGRAMAS = ("git", "gh", "make", "podman", "lintian", "rsvg-convert", "pytest-3")
RE_GITHUB = re.compile(r"^https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$")


def pasta(gros):
    return gros.ajuste("GROS_FONTE", os.path.join(os.path.expanduser("~"), "gros-os"))


def endereco(gros):
    return gros.conf().get("repositorio", "endereco", fallback="").strip()


def _git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C.UTF-8"))
    return r.stdout.strip() if r.returncode == 0 else None


def _logado():
    return subprocess.run(["gh", "auth", "status", "--hostname", "github.com"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0


def itens(gros):
    """[(ok, o quê, detalhe ou o que fazer)], na ordem em que se resolve."""
    url, repo = endereco(gros), pasta(gros)
    faltam = [p for p in PROGRAMAS if not gros.tem(p)]
    yield bool(url), "endereço", url or "o distro.conf não diz onde está o gros-os ([repositorio] endereco)"
    yield not faltam, "ferramentas", "instaladas" if not faltam else "faltam " + ", ".join(faltam) + ": gros distro preparar"
    if RE_GITHUB.match(url):
        ok = gros.tem("gh") and _logado()
        yield ok, "login no GitHub", "feito" if ok else "falta entrar na sua conta: gh auth login (responda HTTPS e Sim para o git)"
    clonado = os.path.isdir(os.path.join(repo, ".git"))
    if clonado:
        sujo = _git("-C", repo, "status", "--porcelain")
        yield True, "código", f"{repo} na branch {_git('-C', repo, 'symbolic-ref', '--short', '-q', 'HEAD') or '(nenhuma)'}" + \
            (", com mudança sem commit" if sujo else "")
    else:
        yield False, "código", f"{repo} não existe: gros distro preparar"
    nome = gros.tem("git") and _git(*(["-C", repo] if clonado else []), "config", "user.name")
    email = gros.tem("git") and _git(*(["-C", repo] if clonado else []), "config", "user.email")
    yield bool(nome and email), "assinatura dos commits", f"{nome} <{email}>" if nome and email else \
        'diga quem você é: git config --global user.name "Seu Nome" e git config --global user.email "seu@email"'


def cmd_status(gros):
    lidos = list(itens(gros))
    for ok, nome, detalhe in lidos:
        print(f"[{'ok   ' if ok else 'FALTA'}] {nome:<24} {detalhe}")
    pronto = all(ok for ok, _, _ in lidos)
    print("\n" + ("pronto: peça ao Claude /gros-levar-pra-distro" if pronto else "ainda não dá para levar mudanças para a distro."))
    return 0 if pronto else 1


def _instalar(gros, pacotes):
    if gros.rodar(gros.root(["apt-get", "install", "-y", *pacotes])).returncode:
        gros.erro("não consegui instalar " + " ".join(pacotes) + " (mensagem do apt acima).")


def _lista_do_repositorio(repo):
    """O que o gros-extra-distro pediria: serve enquanto não houver repositório APT do GROS de onde ele possa vir."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(repo, "packages", "metapacotes.ini"), encoding="utf-8")
    return cp.get(META, "depende", fallback="").split()


def cmd_preparar(gros):
    if os.geteuid() == 0:
        gros.erro("rode com o seu usuário, sem sudo: o código fica na sua pasta.")
    url, repo = endereco(gros), pasta(gros)
    if not url:
        gros.erro("o distro.conf não diz onde está o gros-os. Falta a linha 'endereco = https://github.com/CONTA/gros-os.git' "
                  f"na seção [repositorio] de {gros.ETC}/distro.conf.")
    base = [p for p in ("git", "gh") if not gros.tem(p)]
    if base:
        _instalar(gros, base)
    if not os.path.isdir(os.path.join(repo, ".git")):
        if os.path.lexists(repo) and (not os.path.isdir(repo) or os.listdir(repo)):
            gros.erro(f"{repo} já existe e não é o repositório do GROS. Mude de nome e rode de novo.")
        github = RE_GITHUB.match(url)
        if github and not _logado():
            gros.erro("falta entrar na sua conta do GitHub. Rode 'gh auth login' (responda HTTPS e Sim para o git) e depois "
                      "'gros distro preparar' de novo.")
        cmd = ["gh", "repo", "clone", github.group(1), repo] if github else ["git", "clone", url, repo]
        if gros.rodar(cmd).returncode:
            gros.erro(f"não consegui baixar o gros-os de {url} (mensagem acima).")
        if github:
            # só neste repositório: o git pede o login ao gh, sem mexer na configuração geral nem guardar senha
            _git("-C", repo, "config", "credential.https://github.com.helper", "!gh auth git-credential")
    if any(not gros.tem(p) for p in PROGRAMAS):
        pacotes = [META] if gros.saida(["apt-cache", "show", META]) else _lista_do_repositorio(repo)
        if not pacotes:
            gros.erro(f"não achei a lista de ferramentas ({META}) em {repo}/packages/metapacotes.ini.")
        _instalar(gros, pacotes)
    return cmd_status(gros)


def registrar(sub, gros):
    p = sub.add_parser("distro", help="mexer na própria distro: baixa o código e as ferramentas")
    p.add_argument("acao", choices=["preparar", "status"], nargs="?", default="status")
    p.set_defaults(f=lambda a: sys.exit({"preparar": cmd_preparar, "status": cmd_status}[a.acao](gros)))
    return ["distro"]
