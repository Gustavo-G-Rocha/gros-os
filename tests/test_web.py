"""Web e editor da Full (ADR 0047): receitas do tipo npm, mise, Node-RED, `gros dev web|elixir` e extensões do VS Code.

Nada aqui usa a rede. O que roda de verdade, num Ubuntu limpo, está em tests/fumaca-web.sh e tests/web-systemd-usuario.sh.
"""
import base64
import configparser
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("externos_web", RAIZ / "tools" / "externos.py")
ext = importlib.util.module_from_spec(spec)
sys.modules["externos_web"] = ext
spec.loader.exec_module(ext)

posix = pytest.mark.skipif(os.name != "posix" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="Linux, usuário comum")
NODE_DO_UBUNTU = (22, 22, 1)            # nodejs do resolute; o apt só o troca por correção de segurança da mesma série


def executavel(caminho: Path, texto: str) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(texto, encoding="utf-8")
    caminho.chmod(0o755)
    return caminho


# ------------------------------------------------------------------ receitas do tipo npm

def _pacote_npm(tmp: Path, nome: str, versao: str, arquivos: dict, **campos) -> dict:
    """Um .tgz como os do registro, e a entrada dele no package-lock.json."""
    src = tmp / "src" / f"{nome}-{versao}" / "package"
    for rel, texto in {"package.json": json.dumps({"name": nome, "version": versao}), **arquivos}.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(texto, encoding="utf-8")
    tgz = tmp / f"{nome}-{versao}.tgz"
    with tarfile.open(tgz, "w:gz") as t:
        t.add(src, arcname="package")
    soma = base64.b64encode(hashlib.sha512(tgz.read_bytes()).digest()).decode()
    return {"version": versao, "resolved": tgz.resolve().as_uri(), "integrity": f"sha512-{soma}", "license": "MIT", **campos}


def _receita_npm(tmp: Path, pacotes: dict, pedido=None) -> "ext.Receita":
    pasta = tmp / "receitas" / "ola"
    pasta.mkdir(parents=True, exist_ok=True)
    pedido = pedido or {"ola": "1.0.0"}
    (pasta / "package.json").write_text(json.dumps({"name": "ola", "version": "1.0.0", "dependencies": pedido}))
    (pasta / "package-lock.json").write_text(json.dumps(
        {"lockfileVersion": 3, "packages": {"": {"dependencies": pedido}, **pacotes}}))
    (pasta / "receita.ini").write_text("""[pacote]
tipo = npm
versao = 1.0.0
arquitetura = all
licenca = MIT
copyright = 2026 Fulano
site = https://example.org/
resumo = brinquedo
descricao = Só para teste.
destino = /opt/gros/ola
links = /usr/bin/ola -> node_modules/ola/cli.js
licenca_arquivo = node_modules/ola/LICENSE
[teste]
versao = ola
""", encoding="utf-8")
    return ext.ler_receita(pasta)


def _pacotes_de_brinquedo(tmp: Path) -> dict:
    return {
        "node_modules/ola": _pacote_npm(tmp, "ola", "1.0.0", {
            "cli.js": "#!/usr/bin/env node\n", "LICENSE": "Pode usar.\n",
            "package.json": json.dumps({"name": "ola", "version": "1.0.0", "scripts": {"postinstall": "touch /tmp/rodou"}})}),
        "node_modules/ola/node_modules/dentro": _pacote_npm(tmp, "dentro", "2.0.0", {"i.js": "2"}),
        "node_modules/ola/node_modules/junto": {"version": "1.0.0", "inBundle": True},
        "node_modules/so-mac": _pacote_npm(tmp, "so-mac", "1.0.0", {}, os=["darwin"], optional=True),
        "node_modules/so-musl": _pacote_npm(tmp, "so-musl", "1.0.0", {}, os=["linux"], libc=["musl"], optional=True),
        "node_modules/nosso": _pacote_npm(tmp, "nosso", "1.0.0", {}, os=["linux"], cpu=["x64"], libc=["glibc"], optional=True),
    }


def test_npm_escolhe_so_o_que_serve_aqui(tmp_path):
    r = _receita_npm(tmp_path, _pacotes_de_brinquedo(tmp_path))
    assert [f.chave for f in r.fontes] == ["node_modules/nosso", "node_modules/ola", "node_modules/ola/node_modules/dentro"]
    assert all(len(f.sha512) == 128 for f in r.fontes)


def test_npm_recusa_receita_que_nao_e_fixa(tmp_path):
    bom = _pacotes_de_brinquedo(tmp_path)
    for p in bom.values():
        if "resolved" in p:
            p["resolved"] = "https://registry.npmjs.org/x.tgz"
    assert ext.problemas(_receita_npm(tmp_path, bom)) == []

    def erros(pacotes=None, pedido=None):
        return " | ".join(ext.problemas(_receita_npm(tmp_path, pacotes or bom, pedido)))
    assert "não é fixa" in erros(pedido={"ola": "^1.0.0"})
    ola = bom["node_modules/ola"]
    assert "script de instalação" in erros({**bom, "node_modules/ola": {**ola, "hasInstallScript": True}})
    assert "precisa vir de" in erros({**bom, "node_modules/ola": {**ola, "resolved": "https://outro.example/x.tgz"}})
    assert "precisa vir de" in erros({**bom, "node_modules/ola": {**ola, "integrity": "sha1-AAAA"}})
    r = _receita_npm(tmp_path, bom)
    (r.pasta / "package.json").write_text(json.dumps({"version": "1.0.0", "dependencies": {"ola": "1.0.1"}}))
    assert "não é deste package.json" in " | ".join(ext.problemas(r))


@posix
@pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="precisa de dpkg-deb")
def test_npm_vira_deb_sem_rodar_nada_do_que_baixou(tmp_path, monkeypatch):
    monkeypatch.setattr(ext, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(ext, "TRAB", tmp_path / "trab")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1795000000")
    r = _receita_npm(tmp_path, _pacotes_de_brinquedo(tmp_path))
    rodou = []
    real = subprocess.run
    monkeypatch.setattr(ext.subprocess, "run", lambda a, *x, **k: rodou.append(a[0]) or real(a, *x, **k))
    deb = ext.montar_reempacotado(r, tmp_path / "dist")
    assert set(rodou) <= {"git", "dpkg-deb"}
    x = tmp_path / "x"
    real(["dpkg-deb", "-x", deb, x], check=True)
    base = x / "opt/gros/ola/node_modules"
    assert sorted(p.name for p in base.iterdir()) == ["nosso", "ola"]
    assert (base / "ola/node_modules/dentro/i.js").read_text() == "2"
    assert os.access(base / "ola/cli.js", os.X_OK) and os.readlink(x / "usr/bin/ola") == "/opt/gros/ola/node_modules/ola/cli.js"
    copia = (x / "usr/share/doc/ola/copyright").read_text(encoding="utf-8")
    assert "ola/node_modules/dentro 2.0.0: MIT" in copia and "Pode usar." in copia
    # arquivo trocado no registro: não entra
    r.fontes[0].sha512 = "0" * 128
    with pytest.raises(ext.Falha, match="sha512 NÃO confere"):
        ext.montar_reempacotado(r, tmp_path / "dist2")


def _serve(faixa: str, versao: tuple) -> bool:
    """A versão cabe numa faixa do campo engines (só as formas que aparecem aqui: ^x.y.z, >=x.y, com ||)."""
    for parte in faixa.split("||"):
        m = re.fullmatch(r"(\^|>=)(\d+)(?:\.(\d+))?(?:\.(\d+))?", parte.strip().replace(">= ", ">="))
        assert m, f"faixa que este teste não entende: {faixa}"
        minimo = tuple(int(x or 0) for x in m.groups()[1:])
        if versao >= minimo and (m[1] == ">=" or versao[0] == minimo[0]):
            return True
    return False


@pytest.mark.parametrize("pacote", ["gros-npm", "node-red"])
def test_o_que_vai_no_sistema_roda_no_node_do_ubuntu(pacote):
    """O Angular CLI 22 pede Node 22.22.3 e o do Ubuntu é o 22.22.1: subir a versão sem olhar daria um ng que não abre."""
    pasta = RAIZ / "externos" / pacote
    trava = json.loads((pasta / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    for nome in json.loads((pasta / "package.json").read_text(encoding="utf-8"))["dependencies"]:
        assert _serve(trava[f"node_modules/{nome}"]["engines"]["node"], NODE_DO_UBUNTU), nome
    assert not _serve("^22.22.3 || ^24.15.0 || >=26.0.0", NODE_DO_UBUNTU)


def test_receitas_da_web():
    rs = {r.pacote: r for r in ext.receitas(["mise", "gros-npm", "node-red", "elixir-hex-phoenix"])}
    for r in rs.values():
        assert ext.problemas(r) == [], r.pacote
    assert {de for de, _ in rs["gros-npm"].links} >= {"/usr/bin/ng", "/usr/bin/pnpm"} and rs["gros-npm"].destino == "/opt/gros/npm"
    vermelha = json.loads((rs["node-red"].pasta / "package.json").read_text(encoding="utf-8"))
    assert vermelha["dependencies"] == {"node-red": rs["node-red"].versao}
    # o mise não pode se trocar por fora do apt, nem compilar o Erlang do zero, nem mexer no terminal de quem não pediu
    raiz = rs["mise"].pasta / "raiz"
    assert "message" in (raiz / "opt/gros-extras/mise/lib/mise-self-update-instructions.toml").read_text(encoding="utf-8")
    padrao = (raiz / "etc/mise/config.toml").read_text(encoding="utf-8")
    assert 'erlang.precompiled_os = "ubuntu-26.04"' in padrao and 'idiomatic_version_file_enable_tools = ["node"]' in padrao
    assert "[tools]" not in padrao and "musl" not in rs["mise"].fontes[0].url
    assert sorted(p.relative_to(raiz).parts[0] for p in raiz.iterdir()) == ["etc", "opt"] and not (raiz / "etc/profile.d").exists()


def test_metapacotes_da_full_pedem_tudo():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    assert {"mise", "gros-npm", "node-red", "elixir-hex-phoenix"} <= set(cp["gros-dev-web"]["externo"].split())
    assert cp["gros-editor"]["metas"].split() == ["gros-vscode"]
    assert {"gros-dev-web", "gros-editor"} <= set(cp["gros-full"]["metas"].split())


# ------------------------------------------------------------------ Node-RED

@posix
def test_node_red_so_atende_este_pc(tmp_path):
    """Sem isto o Node-RED escuta a rede toda e sem senha. O -D do GROS vem antes, para o da pessoa ganhar."""
    texto = (RAIZ / "externos/node-red/raiz/usr/bin/node-red").read_text(encoding="utf-8")
    node = executavel(tmp_path / "node", '#!/bin/sh\necho "$@"\n')
    prog = executavel(tmp_path / "node-red", texto.replace("/usr/bin/node ", f"{node} "))
    chama = lambda *a: subprocess.run([prog, *a], capture_output=True, text=True, check=True).stdout.split()[1:]
    assert chama() == ["-D", "uiHost=127.0.0.1"]
    assert chama("-D", "uiHost=0.0.0.0") == ["-D", "uiHost=127.0.0.1", "-D", "uiHost=0.0.0.0"]
    assert chama("admin", "hash-pw") == ["admin", "hash-pw"]            # o Node-RED só o reconhece na primeira posição


def test_node_red_e_do_usuario_e_vem_desligado():
    raiz = RAIZ / "externos/node-red/raiz"
    unidades = [p.relative_to(raiz).as_posix() for p in raiz.rglob("*") if "systemd" in p.parts and not p.is_dir()]
    assert unidades == ["usr/lib/systemd/user/node-red.service"]        # nem do sistema, nem ligada por um .wants
    texto = (raiz / unidades[0]).read_text(encoding="utf-8")
    assert "ExecStart=/usr/bin/node-red --port 1880\n" in texto and "WantedBy=default.target" in texto
    assert not (raiz.parent / "postinst").exists()


# ------------------------------------------------------------------ gros dev web

@pytest.fixture
def gros(tmp_path):
    """O gros do repositório numa conta de mentira, com programas de mentira em bin/."""
    casa, bin_ = tmp_path / "casa", tmp_path / "bin"
    casa.mkdir()
    bin_.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GROS_", "MIX_"))}
    env.update(HOME=str(casa), GROS_LIB=str(tmp_path / "nada"), GROS_BIN=str(bin_), GROS_OPT=str(tmp_path / "opt"),
               GROS_ELIXIR=str(tmp_path / "elixir"), LANG="C.UTF-8")

    def chama(*args):
        return subprocess.run([sys.executable, "-I", str(RAIZ / "tools/gros/gros"), *args], capture_output=True, text=True,
                              env=env, cwd=casa, timeout=60)
    chama.casa, chama.bin, chama.tmp, chama.env = casa, bin_, tmp_path, env
    return chama


def _programas_web(gros):
    for nome, v in (("node", "v22.22.1"), ("npm", "9.2.0")):
        executavel(gros.bin / nome, f"#!/bin/sh\necho {v}\n")
    for nome, rel, v in (("pnpm", "npm/node_modules/pnpm", "11.0.0"), ("ng", "npm/node_modules/@angular/cli", "21.0.0"),
                         ("node-red", "node-red/node_modules/node-red", "5.0.0")):
        executavel(gros.bin / nome, "#!/bin/sh\nexit 9\n")
        (gros.tmp / "opt" / rel).mkdir(parents=True)
        (gros.tmp / "opt" / rel / "package.json").write_text(json.dumps({"version": v}))
    executavel(gros.bin / "mise", """#!/bin/sh
case "$1" in --version) echo "2026.12.15 linux-x64" ;;
ls) [ -f .nvmrc ] && echo '[{"version":"24.15.0","source":{"type":".nvmrc","path":"/x/.nvmrc"},"installed":false}]' || echo '[]' ;; esac
""")


@posix
def test_dev_web_preparar_liga_uma_vez_e_guarda_o_que_havia(gros):
    _programas_web(gros)
    rc = gros.casa / ".bashrc"
    rc.write_text("alias x=y")                               # sem quebra de linha no fim, de propósito
    r = gros("dev", "web", "status")
    assert r.returncode == 0 and "desligada (ligar: gros dev web preparar)" in r.stdout, r.stdout + r.stderr
    assert rc.read_text() == "alias x=y"                     # status não muda nada
    assert gros("dev", "web", "preparar").returncode == 0
    texto = rc.read_text(encoding="utf-8")
    assert texto.startswith("alias x=y\n") and texto.count("mise activate bash") == 1
    r = gros("dev", "web", "preparar")
    assert "já estava ligado" in r.stdout and rc.read_text(encoding="utf-8") == texto
    assert subprocess.run(["bash", "-n", rc]).returncode == 0
    (gros.casa / ".nvmrc").write_text("24.15.0")
    r = gros("dev", "web", "status")
    assert "ligada nesta conta" in r.stdout and "24.15.0, por causa de /x/.nvmrc (ainda não baixado" in r.stdout
    assert re.search(r"Angular CLI +21\.0\.0", r.stdout) and re.search(r"mise +2026\.12\.15\n", r.stdout)


@posix
@pytest.mark.parametrize("modo,motivo", [(0o444, "Permission denied"), (0o000, "Permission denied"), (None, "Is a directory")])
def test_dev_web_com_bashrc_que_nao_da_para_mexer(gros, modo, motivo):
    _programas_web(gros)
    rc = gros.casa / ".bashrc"
    if modo is None:
        rc.mkdir()
    else:
        rc.write_text("alias x=y\n")
        rc.chmod(modo)
    r = gros("dev", "web", "preparar")
    assert r.returncode == 1 and f"~/.bashrc: {motivo}" in r.stderr and "Traceback" not in r.stderr, r.stderr
    r = gros("dev", "web", "status")
    assert r.returncode == 0 and "Traceback" not in r.stderr and re.search(r"mise +2026", r.stdout)
    assert ("desligada" if modo == 0o444 else f"não sei: não consegui ler o ~/.bashrc: {motivo}") in r.stdout


@posix
def test_dev_web_diz_o_que_falta(gros):
    _programas_web(gros)
    (gros.bin / "ng").unlink()
    r = gros("dev", "web", "status")
    assert r.returncode == 1 and re.search(r"Angular CLI +FALTA", r.stdout)
    r = gros("dev", "web", "preparar")
    assert r.returncode == 1 and "Angular CLI" in r.stderr and "gros install gros-dev-web" in r.stderr
    assert not (gros.casa / ".bashrc").exists()


# ------------------------------------------------------------------ gros dev elixir

MIX = """#!/bin/sh
# mix de mentira: guarda o que foi pedido e "instala" onde o de verdade instalaria
echo "$@" >> "$HOME/pedidos"
[ "$MIX_ENV" = prod ] || exit 3
H="${MIX_HOME:-$HOME/.mix}"; A="$H/archives"; mkdir -p "$A" "$H/elixir/1-18"
case "$1 $2" in
    "archive.install --force") test -f mix.exs || exit 4; rm -rf "$A"/phx_new-*; mkdir "$A/phx_new-1.8.19" ;;
    "archive.install "*) rm -rf "$A"/hex-*; mkdir "$A/hex-2.8.0" ;;
    "local.rebar rebar3") cp "$3" "$H/elixir/1-18/rebar3" ;;
    *) exit 5 ;;
esac
"""


def _elixir(gros):
    executavel(gros.bin / "mix", MIX)
    executavel(gros.bin / "elixir", '#!/bin/sh\necho "aviso qualquer"\nH="${MIX_HOME:-$HOME/.mix}"\n'
               'echo "$H/archives"\necho "$H/elixir/1-18/rebar3"\n')
    pasta = gros.tmp / "elixir"
    fonte = gros.tmp / "fonte"
    pasta.mkdir()
    fonte.mkdir()
    (pasta / "hex-2.8.0-otp-27.ez").write_text("ez")
    (pasta / "rebar3-3.28.0-otp-27").write_text("#!/usr/bin/env escript\n%% Rebar3 3.28.0\n")
    (fonte / "mix.exs").write_text("x")
    with tarfile.open(gros.tmp / "contents.tar.gz", "w:gz") as t:
        t.add(fonte / "mix.exs", arcname="mix.exs")
    with tarfile.open(pasta / "phx_new-1.8.19.tar", "w") as t:
        t.add(gros.tmp / "contents.tar.gz", arcname="contents.tar.gz")


@posix
def test_dev_elixir_instala_uma_vez_e_nao_rebaixa(gros):
    _elixir(gros)
    r = gros("dev", "elixir", "status")
    assert r.returncode == 1 and r.stdout.count("FALTA") == 3 and not (gros.casa / "pedidos").exists(), r.stdout + r.stderr
    r = gros("dev", "elixir", "preparar")
    assert r.returncode == 0 and r.stdout.count("instalado") == 3, r.stdout + r.stderr
    pedidos = (gros.casa / "pedidos").read_text().splitlines()
    assert [p.split()[0] for p in pedidos] == ["archive.install", "local.rebar", "archive.install"] and "hex-2.8.0" in pedidos[0]
    r = gros("dev", "elixir", "preparar")
    assert r.returncode == 0 and r.stdout.count("já estava") == 3
    assert len((gros.casa / "pedidos").read_text().splitlines()) == 3        # nada foi pedido de novo
    assert gros("dev", "elixir", "status").returncode == 0
    # a pessoa atualizou o Hex; o phx_new dela é velho: só ele muda
    arquivos = gros.casa / ".mix/archives"
    (arquivos / "hex-2.8.0").rename(arquivos / "hex-2.10.0")
    (arquivos / "phx_new-1.8.19").rename(arquivos / "phx_new-1.7.0")
    r = gros("dev", "elixir", "preparar")
    assert "hex 2.10.0: já estava" in r.stdout and "phx_new 1.8.19: instalado" in r.stdout, r.stdout + r.stderr


@posix
def test_dev_elixir_dentro_de_projeto_com_elixir_do_mise(gros):
    """O mise põe MIX_HOME na pasta da versão do projeto: sem ignorá-lo, a conta continuaria sem nada."""
    _elixir(gros)
    do_mise = gros.casa / ".local/share/mise/installs/elixir/1.19.5-otp-28/.mix"
    gros.env.update(MIX_HOME=str(do_mise), MIX_ARCHIVES=str(do_mise / "archives"))
    assert gros("dev", "elixir", "preparar").returncode == 0
    assert (gros.casa / ".mix/archives/phx_new-1.8.19").is_dir() and not do_mise.exists()
    gros.env.update(MIX_HOME=str(gros.casa / "minha"))           # a que a pessoa escolheu vale
    del gros.env["MIX_ARCHIVES"]
    assert gros("dev", "elixir", "preparar").returncode == 0 and (gros.casa / "minha/archives/hex-2.8.0").is_dir()


@posix
def test_dev_elixir_falha_com_o_motivo(gros):
    r = gros("dev", "elixir", "preparar")
    assert r.returncode == 1 and "gros install gros-dev-web" in r.stderr
    _elixir(gros)
    executavel(gros.bin / "mix", "#!/bin/sh\necho deu ruim >&2\nexit 1\n")
    r = gros("dev", "elixir", "preparar")
    assert r.returncode == 1 and "deu ruim" in r.stderr and "Traceback" not in r.stderr


ELIXIR, STATUS = "gros dev elixir preparar", "env HOME=/tmp/gros-web.x gros dev web status"


@posix
@pytest.mark.parametrize("edicao,sem,pede,falha,chamadas,codigo", [
    ("full", "0", "npm, elixir-hex-phoenix", "", [ELIXIR, STATUS], 0), ("lite", "0", "", "", [], 0), ("full", "1", "", "", [], 0),
    ("full", "0", "npm, elixir-hex-phoenix", "elixir", [ELIXIR], 1), ("full", "0", "npm, elixir-hex-phoenix", "web", [ELIXIR, STATUS], 1),
    ("full", "0", "npm, elixir, elixir-hex", "", [], 0),                 # GROS_SEM_EXTERNOS=1: só sugere
    ("full", "0", "", "dpkg-query", [], 1)])                             # nem instalado está: aí é defeito
def test_gancho_da_iso(tmp_path, edicao, sem, pede, falha, chamadas, codigo):
    r = subprocess.run(["bash", "-euo", "pipefail", "-c", f"""
        dentro() {{
            case "$1" in
                dpkg-query) echo "{pede}"; [ "{falha}" != dpkg-query ]; return ;;
                mktemp) mkdir -p "$R/tmp/gros-web.x"; echo /tmp/gros-web.x; return ;;
            esac
            echo "$@" >> "$R/pedidos"
            case "$*" in *"dev {falha} "*) return 1 ;; esac
        }}
        log() {{ echo "$@"; }}
        touch "$R/pedidos"; mkdir -p "$R/etc/skel/.mix"
        . "{RAIZ}/iso/ganchos/apps-50-web.sh"; echo segue"""], capture_output=True, text=True,
        env=dict(os.environ, R=str(tmp_path), EDICAO=edicao, SEM_FORNECEDOR=sem))
    assert (tmp_path / "pedidos").read_text().splitlines() == chamadas
    assert r.returncode == codigo and ("segue" in r.stdout) == (codigo == 0), r.stdout + r.stderr
    assert ("AVISO" in r.stdout) == (pede == "npm, elixir, elixir-hex")
    assert codigo or not (tmp_path / "tmp/gros-web.x").exists()


# ------------------------------------------------------------------ extensões do VS Code

VSCODE = RAIZ / "packages/gros-vscode"
LISTA = VSCODE / "raiz/usr/share/gros/vscode/extensoes.tsv"
CODE = """#!/bin/sh
# code de mentira: a "loja" é o arquivo quebradas; as instaladas ficam em extensoes
cd "$HOME"; touch extensoes quebradas lentas
case "$1" in
    --list-extensions) cat extensoes ;;
    --install-extension) echo "$2" >> pedidos; grep -qx "$2" lentas && { echo $$ > lenta; sleep 50; }; grep -qx "$2" quebradas && { echo sem rede >&2; exit 1; }; echo "$2" >> extensoes ;;
esac
"""


def _lista():
    return [l.split("\t") for l in LISTA.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]


def test_lista_de_extensoes_cobre_o_plano_e_diz_a_licenca():
    linhas = _lista()
    assert all(len(l) == 3 and re.fullmatch(r"[\w-]+\.[\w-]+", l[0]) for l in linhas)
    ids = [l[0].lower() for l in linhas]
    assert len(set(ids)) == len(ids)
    assert {l[1] for l in linhas} <= {"MIT", "Apache-2.0", "EPL-2.0", "Microsoft"}
    # plano 8.7: C/C++, Python, ROS, PlatformIO, C#, Java, Elixir, Angular, ESLint, Docker
    for parte in ("cpptools", "ms-python.python", "rde-ros-2", "platformio", "csharp", "redhat.java", "elixir", "angular", "eslint",
                  "containers"):
        assert any(parte in i for i in ids), parte


@pytest.fixture
def extensoes(tmp_path):
    casa, bin_ = tmp_path / "casa", tmp_path / "bin"
    casa.mkdir()
    executavel(bin_ / "code", CODE)
    executavel(bin_ / "busctl", "#!/bin/sh\necho u 4\n")     # Metered 4 = parece que não é contada; Connectivity 4 = há internet
    executavel(bin_ / "gros", "#!/bin/sh\nexit 0\n")
    lista = tmp_path / "lista.tsv"
    lista.write_text("# comentário\na.um\tMIT\tx\nB.Dois\tMIT\ty\n")

    def chama(**mais):
        return subprocess.run([sys.executable, "-I", str(VSCODE / "raiz/usr/lib/gros/vscode-extensoes")], capture_output=True,
                              text=True, timeout=60, env=dict(os.environ, HOME=str(casa), GROS_BIN=str(bin_),
                                                              GROS_VSCODE_LISTA=str(lista), **mais))
    chama.casa, chama.bin, chama.lista = casa, bin_, lista

    def cortada():
        """O programa que baixava (e não só o script que o chamou) foi embora?"""
        pid, fim = int((casa / "lenta").read_text()), time.monotonic() + 10
        while time.monotonic() < fim:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.05)
        return False
    chama.cortada = cortada
    chama.pedidos = lambda: (casa / "pedidos").read_text().split() if (casa / "pedidos").exists() else []
    return chama


@posix
def test_extensao_entra_uma_vez_e_a_removida_nao_volta(extensoes):
    assert extensoes().returncode == 0 and extensoes.pedidos() == ["a.um", "B.Dois"]
    (extensoes.casa / "extensoes").write_text("")            # a pessoa removeu as duas
    assert extensoes().returncode == 0 and len(extensoes.pedidos()) == 2
    extensoes.lista.write_text(extensoes.lista.read_text() + "c.tres\tMIT\tz\n")      # o GROS acrescentou uma
    assert extensoes().returncode == 0 and extensoes.pedidos()[2:] == ["c.tres"]


@posix
def test_extensao_que_a_pessoa_ja_tem_nao_e_baixada(extensoes):
    (extensoes.casa / "extensoes").write_text("b.dois\n")    # o code guarda o id em minúsculas
    assert extensoes().returncode == 0 and extensoes.pedidos() == ["a.um"]


@posix
def test_sem_rede_tenta_depois_so_o_que_faltou(extensoes):
    (extensoes.casa / "quebradas").write_text("a.um\n")
    r = extensoes()
    assert r.returncode == 75 and "a.um: não instalou: sem rede" in r.stderr
    (extensoes.casa / "quebradas").write_text("")
    assert extensoes().returncode == 0 and extensoes.pedidos() == ["a.um", "B.Dois", "a.um"]


@posix
@pytest.mark.parametrize("programa,texto", [("busctl", "#!/bin/sh\necho u 1\n"), ("gros", '#!/bin/sh\n[ "$*" = "mode is-not ros" ] && exit 1\n')])
def test_nao_baixa_em_internet_contada_nem_no_modo_ros(extensoes, programa, texto):
    executavel(extensoes.bin / programa, texto)
    assert extensoes().returncode == 75 and extensoes.pedidos() == []


@posix
def test_extensao_que_so_falha_passa_a_uma_tentativa_por_dia(extensoes):
    (extensoes.casa / "quebradas").write_text("a.um\n")
    for _ in range(3):
        r = extensoes()
    assert "só uma tentativa por dia" in r.stderr and extensoes.pedidos() == ["a.um", "B.Dois", "a.um", "a.um"]
    assert extensoes().returncode == 75 and len(extensoes.pedidos()) == 4        # continua pendente, sem tocar na rede
    falhas = extensoes.casa / ".local/state/gros/vscode-extensoes-falhas.json"
    n, quando = json.loads(falhas.read_text())["a.um"]
    falhas.write_text(json.dumps({"a.um": [n, quando - 86401]}))
    (extensoes.casa / "quebradas").write_text("")
    assert extensoes().returncode == 0 and extensoes.pedidos()[4:] == ["a.um"]


@posix
def test_falha_por_falta_de_internet_nao_conta(extensoes):
    """Quem ficou horas sem rede não pode esperar um dia depois que ela volta."""
    executavel(extensoes.bin / "busctl", '#!/bin/sh\ncase "$*" in *Connectivity) echo u 1 ;; *) echo u 4 ;; esac\n')
    (extensoes.casa / "quebradas").write_text("a.um\nB.Dois\n")
    for _ in range(4):
        assert extensoes().returncode == 75
    assert len(extensoes.pedidos()) == 8


@posix
def test_extensao_que_passa_do_prazo_e_cortada_inteira(extensoes):
    """O code é um script que chama outro programa: matar só o script deixaria o download correndo ao lado do seguinte."""
    (extensoes.casa / "lentas").write_text("a.um\n")
    executavel(extensoes.bin / "code-de-verdade", CODE)
    executavel(extensoes.bin / "code", f'#!/bin/sh\n"{extensoes.bin}/code-de-verdade" "$@"\nexit $?\n')
    r = extensoes(GROS_VSCODE_PRAZO="4")                     # com a forja cheia, a que não é lenta levava mais de 1 s
    assert r.returncode == 75 and "a.um: não instalou: passou do prazo de 4 s" in r.stderr and "B.Dois: pronta" in r.stdout
    assert extensoes.cortada()


@posix
def test_internet_que_vira_contada_no_meio_para_a_lista(extensoes):
    executavel(extensoes.bin / "busctl", '#!/bin/sh\n[ -s "$HOME/pedidos" ] && echo u 1 || echo u 4\n')
    r = extensoes()
    assert r.returncode == 75 and extensoes.pedidos() == ["a.um"] and "B.Dois e as seguintes" in r.stdout


@posix
@pytest.mark.parametrize("programa,texto", [
    ("busctl", '#!/bin/sh\n[ -s "$HOME/pedidos" ] && echo u 1 || echo u 4\n'), ("gros", '#!/bin/sh\n! [ -s "$HOME/pedidos" ]\n')])
def test_modo_ros_ou_internet_contada_interrompe_a_que_esta_baixando(extensoes, programa, texto):
    """Uma extensão pode levar até 2 h: quem aperta Meta+R no meio não pode dividir a CPU e a rede com ela até o fim."""
    (extensoes.casa / "lentas").write_text("a.um\n")
    executavel(extensoes.bin / programa, texto)
    r = extensoes(GROS_VSCODE_PASSO="0.2")
    assert r.returncode == 75 and extensoes.pedidos() == ["a.um"] and "a.um: interrompida" in r.stdout, r.stdout + r.stderr
    assert not (extensoes.casa / ".local/state/gros/vscode-extensoes-falhas.json").exists()
    assert extensoes.cortada()


@posix
def test_sem_vs_code_nao_faz_nada(extensoes):
    (extensoes.bin / "code").unlink()
    assert extensoes().returncode == 0 and not (extensoes.casa / ".local").exists()


def test_extensoes_so_para_conta_de_pessoa_e_fora_da_sessao_ao_vivo():
    pasta = VSCODE / "raiz/usr/lib/systemd/user"
    servico = (pasta / "gros-vscode-extensoes.service").read_text(encoding="utf-8")
    timer = (pasta / "gros-vscode-extensoes.timer").read_text(encoding="utf-8")
    for texto in (servico, timer):
        assert "ConditionKernelCommandLine=!boot=casper\n" in texto      # a ISO ao vivo guarda tudo na RAM
        assert "ConditionUser=!@system\n" in texto.split("[Service]")[0].split("[Timer]")[0]    # nem a tela de login nem o root
    assert "TimeoutStartSec=infinity" in servico                         # o prazo é por extensão
    assert "Restart=on-failure" in servico and "StartLimitIntervalSec=0" in servico and "OnActiveSec=" in timer
    # o systemd do dono sobe no boot, sem ninguém ter entrado: as extensões esperam a área de trabalho
    assert "PartOf=graphical-session.target\n" in timer and "OnStartupSec" not in timer


@posix
def test_timer_das_extensoes_vale_para_toda_conta(tmp_path):
    subprocess.run(["bash", str(VSCODE / "montar"), str(tmp_path), str(RAIZ)], check=True)
    ligado = tmp_path / "usr/lib/systemd/user/graphical-session.target.wants/gros-vscode-extensoes.timer"
    assert os.readlink(ligado) == "../gros-vscode-extensoes.timer"
    # sair com 75 a cada 15 min é o normal dela: não pode virar diagnóstico de falha, pendência e pedido de IA
    fora = tmp_path / "usr/lib/systemd/user/gros-vscode-extensoes.service.d/50-gros-diagnostico.conf"
    geral = RAIZ / "packages/gros-agent/raiz/usr/lib/systemd/user/gros-.service.d"
    assert os.readlink(fora) == "/dev/null" and [p.name for p in geral.iterdir()] == [fora.name]
