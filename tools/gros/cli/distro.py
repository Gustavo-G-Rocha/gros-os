"""gros distro: mexer na própria distro (plano 5.11, ADR 0037) e publicar o resultado neste PC (ADR 0018).

    gros distro status            o que falta para levar mudanças para a distro
    gros distro preparar          baixa o código e as ferramentas
    gros distro publicar          monta os pacotes do ~/gros-os e publica no repositório deste PC (pede a senha)
    gros distro publicar PASTA    publica os .deb da pasta (os do ROS e os de terceiros, por exemplo), ou o que outro PC exportou
    gros distro publicar --desfazer
    gros distro exportar PASTA    cópia do repositório deste PC, para levar a outro

O código do GROS fica em ~/gros-os, clonado do endereço do distro.conf ([repositorio] endereco). O resto do caminho (propor,
construir, testar, preparar o envio) é das ferramentas distro_* do gros-mcp: peça ao Claude com /gros-levar-pra-distro.
Nada aqui lê nem guarda credencial: o login é o do `gh auth login`, que o dono faz.
"""
import configparser
import contextlib
import os
import re
import subprocess
import sys
import tempfile

META = "gros-extra-distro"
APTLOCAL = "/usr/lib/gros/repos/aptlocal.py"      # roda como root: sempre o do pacote, nunca um caminho que venha de fora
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


@contextlib.contextmanager
def _montar(gros):
    """make deb do commit em que o ~/gros-os está, num clone limpo que some no fim -> (pasta com os .deb, de onde vieram).

    No clone só há o que o git guarda. Montar no próprio ~/gros-os levaria junto o que estivesse nas pastas que o git ignora
    (dist/ros, build/): pacote que ninguém revisou, instalado como root."""
    repo = pasta(gros)
    if os.geteuid() == 0:
        gros.erro("rode com o seu usuário, sem sudo: a senha é pedida na hora de publicar. Para publicar pacotes já montados, diga a pasta.")
    if not os.path.isdir(os.path.join(repo, ".git")):
        gros.erro(f"{repo} não existe. Rode 'gros distro preparar', ou diga a pasta dos pacotes: gros distro publicar PASTA")
    if _git("-C", repo, "status", "--porcelain") != "":
        gros.erro(f"há mudança sem commit em {repo}. O que se publica é o que está no git: guarde ou descarte a mudança antes.")
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    os.makedirs(cache, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gros-publicar.", dir=cache) as t:
        limpo = os.path.join(t, "gros-os")
        if _git("clone", "-q", "--shared", repo, limpo) is None:
            gros.erro(f"não consegui copiar o commit de {repo}. Nada foi publicado.")
        ramo = _git("-C", limpo, "symbolic-ref", "--short", "-q", "HEAD") or "(nenhuma)"
        commit = _git("-C", limpo, "log", "-1", "--format=%h %s") or "?"
        print(f"Montando os pacotes de {repo}: branch {ramo}, {commit}", flush=True)
        if ramo != "main":
            print("AVISO: esta não é a branch main: é uma mudança que ainda não foi aprovada.", flush=True)
        if gros.rodar(["make", "-C", limpo, "deb"], env=dict(os.environ, GROS_SILENCIOSO="1")).returncode:
            gros.erro("os pacotes não foram montados (mensagem acima). Nada foi publicado.")
        for fora in (os.path.join(repo, "dist", d) for d in ("ros", "extras")):
            if os.path.isdir(fora) and os.listdir(fora):
                print(f"{fora} não entra: não vem do commit. Se quiser publicar o que há nela: gros distro publicar {fora}", flush=True)
        yield os.path.join(limpo, "dist"), f"gros-os {ramo} {commit.split(' ')[0]}"


def _aptlocal(gros, *args, root=False):
    if not os.path.exists(APTLOCAL):
        gros.erro("o pacote gros-repos não está instalado (sudo apt install gros-repos)")
    cmd = ["/usr/bin/python3", "-I", APTLOCAL, *args]
    if root and os.geteuid() != 0:
        cmd = [gros.SUDO, "-k", *cmd]                 # -k: pede a senha sempre, mesmo que ela tenha acabado de ser digitada
    return gros.rodar(cmd).returncode


def cmd_publicar(gros, a):
    if a.desfazer:
        if a.pasta or a.chave or a.do_zero or a.simular:
            gros.erro("--desfazer só combina com --sim")
        return _aptlocal(gros, "desfazer", *(["--sim"] if a.sim else []), root=True)
    opcoes = [o for o, v in (("--sim", a.sim), ("--simular", a.simular), ("--do-zero", a.do_zero)) if v]
    with contextlib.nullcontext((os.path.abspath(a.pasta), a.pasta)) if a.pasta else _montar(gros) as (onde, de):
        return _aptlocal(gros, "publicar", *opcoes, f"--chave={a.chave}", f"--de={de}", "--", onde, root=True)


def registrar(sub, gros):
    p = sub.add_parser("distro", help="mexer na própria distro e publicar os pacotes dela neste PC")
    p.set_defaults(f=lambda a: sys.exit(cmd_status(gros)))
    s = p.add_subparsers(dest="acao")
    s.add_parser("status", help="o que falta para levar mudanças para a distro")
    s.add_parser("preparar", help="baixa o código e as ferramentas").set_defaults(f=lambda a: sys.exit(cmd_preparar(gros)))
    q = s.add_parser("publicar", help="põe pacotes novos no repositório deste PC (pede a senha)")
    q.add_argument("pasta", nargs="?", default="", help="pasta com os .deb, ou a exportada por outro PC (padrão: monta o ~/gros-os)")
    q.add_argument("--desfazer", action="store_true", help="tira a última publicação e volta os pacotes instalados")
    q.add_argument("--simular", action="store_true", help="só mostra o que entraria")
    q.add_argument("--sim", action="store_true", help="não pergunta")
    q.add_argument("--chave", default="", metavar="IMPRESSÃO", help="a chave do outro PC, para não perguntar na primeira vez")
    q.add_argument("--do-zero", action="store_true", dest="do_zero", help="apaga o repositório deste PC e recomeça só com estes pacotes")
    q.set_defaults(f=lambda a: sys.exit(cmd_publicar(gros, a)))
    q = s.add_parser("exportar", help="copia o repositório deste PC para uma pasta, para levar a outro")
    q.add_argument("pasta")
    q.set_defaults(f=lambda a: sys.exit(_aptlocal(gros, "exportar", "--", os.path.abspath(a.pasta))))
    return ["distro"]
