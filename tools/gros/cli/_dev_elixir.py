"""gros dev elixir preparar|status: Hex, rebar3 e gerador do Phoenix na conta, sem rede (ADR 0047).

O mix procura os três na pasta de cada conta e, sem eles, pergunta se pode baixar. Aqui eles vêm do pacote
elixir-hex-phoenix, com as versões no nome dos arquivos. Quem já tem versão igual ou mais nova fica com a dela.
Com sudo, prepara o /etc/skel: as contas criadas depois já nascem prontas (é o que a ISO faz).
"""
import os
import re
import subprocess
import sys
import tarfile
import tempfile

gros = None


class Falhou(Exception):
    pass


def pasta():
    return gros.ajuste("GROS_ELIXIR", "/opt/gros-extras/elixir-hex-phoenix")


def numeros(texto):
    """(2, 8, 0) de "hex-2.8.0-otp-27.ez"."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", texto)
    return tuple(map(int, m.groups())) if m else (0, 0, 0)


def nossos():
    """{hex, phx_new, rebar3: caminho do arquivo no pacote}"""
    try:
        nomes = os.listdir(pasta())
    except OSError:
        nomes = []
    achados = {n.split("-")[0]: os.path.join(pasta(), n) for n in nomes if re.match(r"(hex|phx_new|rebar3)-\d", n)}
    if len(achados) != 3 or not os.access(programa("mix"), os.X_OK):
        raise Falhou("faltam o Elixir ou as ferramentas dele. Rode antes: gros install gros-dev-web")
    return achados


def programa(nome):
    return os.path.join(gros.ajuste("GROS_BIN", "/usr/bin"), nome)


def ambiente(tmp):
    """O Elixir do sistema, e não o que o mise puser na frente. Com sudo o destino é o /etc/skel, e só o .mix entra lá:
    a pasta pessoal do root e a variável de ninguém valem."""
    # num projeto com Elixir próprio, o mise aponta o MIX_HOME para a pasta daquela versão: ali não é a conta
    amb = {k: v for k, v in os.environ.items() if not (k in ("MIX_HOME", "MIX_ARCHIVES") and "/installs/elixir/" in v)}
    if os.geteuid() == 0:
        amb = {k: v for k, v in amb.items() if not k.startswith(("MIX_", "HEX_", "ERL_", "ELIXIR_"))}
        amb.update(HOME=tmp, MIX_HOME="/etc/skel/.mix")
    if not any(amb.get(v, "").upper().endswith(("UTF-8", "UTF8")) for v in ("LC_ALL", "LC_CTYPE", "LANG")):
        amb["LC_ALL"] = "C.UTF-8"                # sem isto o Erlang reclama e estraga nome com acento
    return dict(amb, MIX_ENV="prod", PATH=gros.ajuste("GROS_BIN", "/usr/bin") + ":/usr/bin:/bin")


def rodar(args, amb, onde="/"):
    r = gros.rodar([programa(args[0]), *args[1:]], capture_output=True, text=True, env=amb, cwd=onde,
                   stdin=subprocess.DEVNULL, timeout=300)
    if r.returncode != 0:
        raise Falhou(f"{' '.join(args[:3])} falhou:\n{(r.stdout + r.stderr).strip()[-1500:]}")
    return r.stdout


def na_conta(amb):
    """{hex, phx_new, rebar3: versão na conta ou (0, 0, 0)}. Quem diz onde olhar é o próprio mix."""
    saida = rodar(["elixir", "-e", "Mix.start(); IO.puts(Mix.path_for(:archives)); IO.puts(Mix.Rebar.local_rebar_path(:rebar3))"],
                  amb)
    arquivos, rebar = saida.strip().splitlines()[-2:]
    try:
        nomes = os.listdir(arquivos)
    except OSError:
        nomes = []
    tem = {n: max((numeros(x) for x in nomes if x.startswith(n + "-")), default=(0, 0, 0)) for n in ("hex", "phx_new")}
    try:
        with open(rebar, "rb") as f:             # a segunda linha do rebar3 diz a versão: "%% Rebar3 3.28.0"
            tem["rebar3"] = numeros(f.read(200).decode("utf-8", "replace"))
    except OSError:
        tem["rebar3"] = (0, 0, 0)
    return tem


def instalar(nome, arquivo, amb, tmp):
    if nome == "hex":
        rodar(["mix", "archive.install", arquivo, "--force"], amb)
    elif nome == "rebar3":
        rodar(["mix", "local.rebar", "rebar3", arquivo, "--force"], amb)
    else:                                        # o phx_new é publicado em código-fonte: o mix compila e instala
        with tarfile.open(arquivo) as t:
            t.extract("contents.tar.gz", tmp, filter="data")
        fonte = os.path.join(tmp, "phx_new")
        with tarfile.open(os.path.join(tmp, "contents.tar.gz")) as t:
            t.extractall(fonte, filter="data")
        rodar(["mix", "archive.install", "--force"], amb, fonte)


def ponto(v):
    return ".".join(map(str, v))


def situacao(amb):
    tem = na_conta(amb)
    for nome, v in sorted(tem.items()):
        print(f"{nome:<8} {ponto(v) if any(v) else 'FALTA'}")
    if not all(any(v) for v in tem.values()):
        print("para pôr na sua conta: gros dev elixir preparar")
        sys.exit(1)


def preparar(arquivos, amb, tmp):
    tem = na_conta(amb)
    for nome in ("hex", "rebar3", "phx_new"):    # o Hex primeiro: sem ele o mix pergunta antes de compilar
        nova = numeros(os.path.basename(arquivos[nome]))
        if tem[nome] >= nova:
            print(f"{nome} {ponto(tem[nome])}: já estava")
            continue
        instalar(nome, arquivos[nome], amb, tmp)
        print(f"{nome} {ponto(nova)}: instalado")
    print("pronto para as contas novas. Quem já tem conta roda, sem sudo: gros dev elixir preparar"
          if os.geteuid() == 0 else "pronto. Projeto novo do Phoenix: mix phx.new nome")


def cmd(a):
    try:
        os.umask(0o022)
        arquivos = nossos()
        with tempfile.TemporaryDirectory(prefix="gros-elixir-") as tmp:
            amb = ambiente(tmp)
            situacao(amb) if a.acao == "status" else preparar(arquivos, amb, tmp)
    except (Falhou, OSError, tarfile.TarError, subprocess.TimeoutExpired) as e:
        gros.erro(str(e))


def registrar(sub, principal):
    global gros
    gros = principal
    p = sub.add_parser("elixir", help="Hex, rebar3 e gerador do Phoenix na sua conta, sem rede")
    p.add_argument("acao", choices=["preparar", "status"])
    p.set_defaults(f=cmd)
    return ["elixir"]
