"""Receita da ISO (ADR 0023): manifesto por canal, comparador, procura de segredo, chaves refeitas e fontes por data.

O que precisa de apt, Flatpak e MySQL de verdade está na tests/fumaca-iso.sh. Chaves e tokens daqui são de mentira.
"""
import json
import os
import py_compile
import re
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux")
COMMIT = "a34010d9a215ff74aecb3a7a7797f7d161e46fcf8e2e0d90776265610f4a3041"
TOKEN = "sk-ant-" + "x" * 30
PACOTES = {"vim": "1", "firefox": "160.0", "libssl": "3.1", "claude-code": "2.1", "ros-lyrical-desktop": "0.12", "velho": "1"}


def por(base, caminho, texto=""):
    arq = base / caminho.lstrip("/")
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(texto, encoding="utf-8")
    return arq


def roda(*args, **kw):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, **kw)


def manifesto(*args):
    return roda(sys.executable, RAIZ / "tools/manifesto-iso.py", *args)


# ------------------------------------------------------------------ manifesto

@pytest.fixture
def raiz(tmp_path):
    r = tmp_path / "root"
    ub = "_etc_apt_gros-montagem.espelhos_dists_"

    def lista(nome, *pacotes):
        por(r, "var/lib/apt/lists/" + nome, "".join(f"Package: {n}\nVersion: {v}\nDescription: x\n\n" for n, v in pacotes))
    for s in ("resolute", "resolute-updates", "resolute-security"):
        por(r, f"var/lib/apt/lists/{ub}{s}_InRelease", "Hash: SHA512\n\nOrigin: Ubuntu\n")
    lista(ub + "resolute_universe_binary-amd64_Packages", ("vim", "1"), ("firefox", "1:1snap1"), ("velho", "2"))
    lista(ub + "resolute-updates_main_binary-amd64_Packages", ("libssl", "3.1"))
    lista(ub + "resolute-security_main_binary-amd64_Packages", ("libssl", "3.1"))
    lista("packages.mozilla.org_apt_dists_mozilla_main_binary-amd64_Packages", ("firefox", "160.0"))
    lista("downloads.claude.ai_claude-code_apt_stable_dists_stable_main_binary-amd64_Packages", ("claude-code", "2.1"))
    lista("packages.ros.org_ros2_ubuntu_dists_resolute_main_binary-amd64_Packages", ("ros-lyrical-desktop", "0.12"))
    lista("exemplo.invalid_apt_dists_x_main_binary-amd64_Packages", ("intruso", "1"))
    return r


def anotar(raiz, pacotes, *extra):
    lista = por(raiz.parent, "pacotes", "".join(f"{n} {v}\n" for n, v in pacotes.items()))
    return manifesto("origens", "--raiz", raiz, "--pacotes", lista, "--saida", raiz.parent / "origens.tsv", *extra)


def gerar(raiz, nome="a.manifest"):
    r = manifesto("gerar", "--raiz", raiz, "--pacotes", raiz.parent / "pacotes", "--origens", raiz.parent / "origens.tsv",
                  "--edicao", "full", "--versao", "0.1.0", "--commit", "abc", "--saida", raiz.parent / nome)
    assert r.returncode == 0, r.stderr
    return raiz.parent / nome


def test_cada_pacote_sai_com_o_canal_de_onde_veio(raiz):
    r = anotar(raiz, PACOTES)
    assert r.returncode == 0, r.stderr
    linhas = gerar(raiz).read_text(encoding="utf-8").splitlines()
    assert "mozilla\tfirefox\t160.0\tmozilla/main" in linhas                    # e não o atalho para snap do Ubuntu
    assert "anthropic\tclaude-code\t2.1\tstable/main" in linhas
    assert "ros\tros-lyrical-desktop\t0.12\tresolute/main" in linhas
    assert "ubuntu\tlibssl\t3.1\tresolute-updates/main" in linhas               # em -security também: vale sempre o mesmo
    assert "ubuntu\tvelho\t1\tsaiu do índice" in linhas
    assert "# gros-os: abc" in linhas and "# edicao: full" in linhas and any(l.startswith("# montada: 20") for l in linhas)


@pytest.mark.parametrize("nome", ["intruso", "de-lugar-nenhum"])
def test_pacote_sem_canal_conhecido_para_a_montagem(raiz, nome):
    r = anotar(raiz, {**PACOTES, nome: "1"})
    assert r.returncode == 2 and nome in r.stderr


def test_pacote_que_entra_depois_das_anotacoes_e_acusado(raiz):
    anotar(raiz, PACOTES)
    por(raiz.parent, "pacotes", "vim 1\ntardio 1\n")
    r = manifesto("gerar", "--raiz", raiz, "--pacotes", raiz.parent / "pacotes", "--origens", raiz.parent / "origens.tsv",
                  "--edicao", "full", "--saida", raiz.parent / "x")
    assert r.returncode == 2 and "tardio" in r.stderr


def test_sem_as_listas_do_apt_nao_inventa(raiz):
    for arq in (raiz / "var/lib/apt/lists").iterdir():
        arq.unlink()
    r = anotar(raiz, PACOTES)
    assert r.returncode == 2 and "listas do apt" in r.stderr


def test_a_segunda_anotacao_soma_a_primeira(raiz):
    """A etapa apps anota de novo: o que a gros já sabia continua, mesmo que o repositório tenha trocado a versão."""
    anotar(raiz, PACOTES)
    por(raiz, "var/lib/apt/lists/packages.mozilla.org_apt_dists_mozilla_main_binary-amd64_Packages", "Package: firefox\nVersion: 161\n")
    assert anotar(raiz, PACOTES).returncode == 0
    assert "mozilla\tfirefox\t160.0\tmozilla/main" in gerar(raiz).read_text(encoding="utf-8")


def test_debs_nossos_e_de_terceiros(raiz, tmp_path):
    dist = tmp_path / "dist"
    for pasta, nome in (("", "gros-core"), ("ros", "ros-lyrical-micro-ros-agent"), ("extras", "rstudio")):
        (dist / pasta).mkdir(parents=True, exist_ok=True)
        por(tmp_path, f"d/{nome}/DEBIAN/control", f"Package: {nome}\nVersion: 1:2+3\nArchitecture: all\nMaintainer: x <x@x>\nDescription: x\n")
        assert roda("dpkg-deb", "--build", tmp_path / "d" / nome, dist / pasta / f"{nome}_2_all.deb").returncode == 0
    r = anotar(raiz, {"gros-core": "1:2+3", "ros-lyrical-micro-ros-agent": "1:2+3", "rstudio": "1:2+3"}, "--dist", dist)
    assert r.returncode == 0, r.stderr
    t = gerar(raiz).read_text(encoding="utf-8")
    assert "gros\tgros-core\t1:2+3\tdist\n" in t and "gros\tros-lyrical-micro-ros-agent\t1:2+3\tdist/ros\n" in t
    assert "externo\trstudio\t1:2+3\texternos/rstudio\n" in t


def por_flatpak(raiz, commit=COMMIT):
    base = raiz / "var/lib/flatpak"
    por(raiz, f"var/lib/flatpak/app/org.x.App/x86_64/stable/{commit}/files/share/metainfo/org.x.App.metainfo.xml",
        '<component><releases><release date="2026-01-01" version="5.0.0"/><release version="4"/></releases></component>')
    ativo = base / "app/org.x.App/x86_64/stable/active"
    ativo.unlink(missing_ok=True)
    ativo.symlink_to(commit)
    por(raiz, "var/lib/flatpak/repo/refs/remotes/flathub/app/org.x.App/x86_64/stable", commit)


def test_flatpak_com_commit_e_pipx_com_versao(raiz):
    anotar(raiz, PACOTES)
    por_flatpak(raiz)
    por(raiz, "opt/pipx/venvs/uv/pipx_metadata.json", json.dumps({"main_package": {"package": "uv", "package_version": "0.9"}}))
    t = gerar(raiz).read_text(encoding="utf-8")
    assert f"flatpak\torg.x.App//stable\t5.0.0\tflathub@{COMMIT}\n" in t and "pipx\tuv\t0.9\tPyPI\n" in t


def test_comparar_dois_manifestos(raiz):
    anotar(raiz, PACOTES)
    por_flatpak(raiz)
    a = gerar(raiz)
    b = gerar(raiz, "b.manifest")
    r = manifesto("comparar", a, b)
    assert (r.returncode, r.stdout) == (0, "iguais\n")
    b.write_text(b.read_text(encoding="utf-8").replace("vim\t1\t", "vim\t2\t").replace("anthropic\tclaude-code\t2.1\tstable/main\n", "")
                 .replace("resolute-updates/main", "resolute-security/main").replace(COMMIT, "b" * 64), encoding="utf-8")
    r = manifesto("comparar", a, b)
    assert r.returncode == 1
    assert "~ ubuntu\tvim\t1 -> 2\n" in r.stdout and "- anthropic\tclaude-code\t2.1\n" in r.stdout
    assert "org.x.App" in r.stdout                                              # mesma versão, outro commit
    assert "libssl" not in r.stdout                                             # mudou só de prateleira
    assert "0 a mais, 1 a menos, 2 com outra versão" in r.stdout
    assert manifesto("comparar", a, b, "--canal", "ros").returncode == 0
    assert manifesto("comparar", a, por(raiz.parent, "c", "vim 1\n")).returncode == 2


# ------------------------------------------------------------------ sem segredo

@pytest.fixture
def limpa(tmp_path):
    r = tmp_path / "iso"
    por(r, "etc/shadow", "root:*:1::::::\nfulano:!:1::::::\n")
    por(r, "etc/machine-id", "")
    por(r, "etc/apt/sources.list", "deb http://archive.ubuntu.com/ubuntu resolute main\n# deb [trusted=yes] http://x ./\n")
    por(r, "var/lib/dpkg/info/ovmf.list", "/usr/share/ovmf/snakeoil.key\n")
    por(r, "var/lib/dpkg/info/gros-core.list", "/usr/share/gros/nota\n")
    return r


def chave(corpo="OPENSSH "):
    return f"-----BEGIN {corpo}PRIVATE KEY-----\nbWVudGlyYQ==\n-----END {corpo}PRIVATE KEY-----\n"


def procurar(raiz):
    return roda(sys.executable, RAIZ / "tools/sem-segredos.py", raiz)


def test_sistema_limpo_passa(limpa):
    por(limpa, "usr/share/ovmf/snakeoil.key", chave(""))                         # chave de teste de um pacote público
    por(limpa, "opt/gros/x/lib/python3/site-packages/tornado/test/test.key", chave(""))
    por(limpa, "var/lib/flatpak/x/chave.pem", chave("RSA "))
    por(limpa, "etc/apt/sources.list.d/bom.list", "deb [arch=amd64 trusted=no] http://x ./\n")
    por(limpa, "etc/exemplo.conf", 'export GITHUB="$GITHUB"\nsenha = pergunte\n')
    r = procurar(limpa)
    assert (r.returncode, r.stdout) == (0, "nenhum segredo\n"), r.stderr


def test_pyc_de_pacote_publico_vale_como_o_py_dele(limpa):
    """O py3compile gera o .pyc na instalação e pacote nenhum o lista. A ISO Full parava no yt-dlp, que traz a chave de um site."""
    def compilado(caminho, texto):
        fonte = por(limpa, caminho, texto)
        return fonte, Path(py_compile.compile(str(fonte), doraise=True))
    lista = "/usr/lib/python3/dist-packages/yt_dlp/site.py"
    por(limpa, "var/lib/dpkg/info/yt-dlp.list", lista + "\n")
    fonte, pyc = compilado(lista[1:], f"CHAVE = {TOKEN!r}\n")
    assert TOKEN.encode() in pyc.read_bytes()
    assert procurar(limpa).stdout == "nenhum segredo\n"

    # o .py mudou depois: o .pyc não é mais o que o pacote gerou
    os.utime(fonte, (1, 1))
    dentro = "/" + pyc.relative_to(limpa).as_posix()
    assert procurar(limpa).stdout == f"{dentro}: token ou senha\n"
    pyc.unlink()

    # .py que ninguém trouxe e .py de pacote nosso continuam lidos, e o .pyc deles também
    for caminho in ("opt/x/avulso.py", "usr/lib/gros/nosso.py"):
        por(limpa, "var/lib/dpkg/info/gros-agent.list", "/usr/lib/gros/nosso.py\n")
        fonte, pyc = compilado(caminho, f"CHAVE = {TOKEN!r}\n")
        r = procurar(limpa)
        assert r.returncode == 1 and len(r.stdout.splitlines()) == 2, r.stdout
        fonte.unlink(), pyc.unlink()


@pytest.mark.parametrize("caminho,texto", [
    ("/opt/x/qualquer", chave()), ("/etc/ssl/private/x.key", chave("RSA ")), ("/root/chave.asc", "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n"),
    ("/usr/share/gros/nota", chave()),                                          # pacote nosso não é "público"
    ("/etc/ssh/ssh_host_rsa_key", "x"), ("/etc/skel/.ssh/config", "x"), ("/etc/.git/HEAD", "x"), ("/var/lib/mysql/auto.cnf", "x"),
    ("/root/.claude/.credentials.json", "{}"), ("/home/a/.claude.json", "{}"), ("/root/.config/gh/hosts.yml", "x"), ("/root/.netrc", "x"),
    ("/var/lib/x/y", f"k {TOKEN}\n"), ("/usr/share/gros/nota", "ghp" + "_" + "a" * 36), ("/etc/environment", "ANTHROPIC_API_KEY=abcdefgh\n"),
    ("/etc/pip.conf", "index = https://eu:segredo@exemplo.invalid/\n"), ("/var/lib/systemd/credential.secret", "x"),
    ("/etc/NetworkManager/system-connections/casa.nmconnection", "x"), ("/etc/netplan/90-NM-1.yaml", "x"),
    ("/etc/apt/sources.list.d/x.list", "deb [ arch=amd64 trusted=yes ] http://x ./\n"),
    ("/etc/apt/sources.list.d/x.sources", "Types: deb\nURIs: http://x\nTrusted: yes\n"),
    ("/etc/apt/sources.list.d/y.sources", "Types: deb\nURIs: file:/usr/share/gros/apt-local http://x\nTrusted: yes\n"),
    ("/etc/apt/sources.list.d/gros-local.sources", "Types: deb\nURIs: file:/usr/share/gros/apt-local\nSuites: resolute\nTrusted: yes\n"),
    ("/root/.gnupg/gros-apt/private-keys-v1.d/A1.key", "x"),                    # a do repositório é de cada máquina (ADR 0018)
    ("/etc/shadow", "gros:$y$j9T$x:1::::::\n"), ("/etc/shadow", "gros::1::::::\n"), ("/etc/machine-id", "0123456789abcdef\n"),
])
def test_cada_segredo_e_acusado_sem_mostrar_o_conteudo(limpa, caminho, texto):
    por(limpa, caminho, texto)
    r = procurar(limpa)
    assert r.returncode == 1 and r.stdout.startswith(caminho + ": "), r.stdout + r.stderr
    assert len(r.stdout.splitlines()) == 1 and TOKEN not in r.stdout and "segredo@" not in r.stdout


# ------------------------------------------------------------------ chaves da máquina

def test_apagar_tira_o_que_repete_e_so_isso(tmp_path):
    r = tmp_path
    saem = ["etc/ssh/ssh_host_rsa_key", "etc/ssh/ssh_host_rsa_key.pub", "etc/ssl/private/ssl-cert-snakeoil.key",
            "etc/ssl/certs/ssl-cert-snakeoil.pem", "var/lib/mysql/auto.cnf", "var/lib/mysql/server-key.pem", "etc/.git/HEAD"]
    ficam = ["etc/ssh/sshd_config", "etc/ssl/certs/outra.pem", "var/lib/mysql/ibdata1", "etc/gitconfig"]
    for c in saem + ficam:
        por(r, c, "x")
    por(r, "etc/iscsi/initiatorname.iscsi", "InitiatorName=iqn.x\n")
    os.symlink("ssl-cert-snakeoil.pem", r / "etc/ssl/certs/abcd.0")
    os.symlink("outra.pem", r / "etc/ssl/certs/ffff.0")
    s = roda("sh", RAIZ / "packages/gros-core/raiz/usr/lib/gros/chaves-da-maquina", "apagar", env={**os.environ, "GROS_RAIZ": str(r)})
    assert s.returncode == 0, s.stderr
    assert not [c for c in saem if (r / c).exists()] and all((r / c).exists() for c in ficam)
    assert not (r / "etc/ssl/certs/abcd.0").is_symlink() and (r / "etc/ssl/certs/ffff.0").is_symlink()
    assert (r / "etc/iscsi/initiatorname.iscsi").read_text() == "GenerateName=yes\n"
    assert (r / "var/lib/gros/chaves-da-maquina.refazer").exists()


def test_a_unidade_so_roda_com_a_marca_e_nunca_ao_vivo():
    u = (RAIZ / "packages/gros-core/raiz/usr/lib/systemd/system/gros-chaves-da-maquina.service").read_text(encoding="utf-8")
    script = (RAIZ / "packages/gros-core/raiz/usr/lib/gros/chaves-da-maquina").read_text(encoding="utf-8")
    marca = re.search(r"^MARCA=(\S+)", script, re.M).group(1)
    assert f"ConditionPathExists={marca}\n" in u and "ConditionKernelCommandLine=!boot=casper\n" in u
    assert "gros-primeiro-boot.service" in re.search(r"^Before=(.*)", u, re.M).group(1)
    assert (RAIZ / "packages/gros-core/raiz/usr/lib/systemd/system/multi-user.target.wants/gros-chaves-da-maquina.service").is_symlink()


# ------------------------------------------------------------------ receita

def test_fontes_da_data_na_montagem_e_normais_no_sistema(tmp_path):
    for d in ("etc/apt/apt.conf.d", "etc/dpkg/dpkg.cfg.d"):
        (tmp_path / d).mkdir(parents=True)
    amb = {**os.environ, "R": str(tmp_path), "REPO": str(RAIZ), "CODINOME": "resolute", "ESPELHO": "http://espelho/ubuntu",
           "ESPELHO_SEG": "http://seguranca/ubuntu"}

    def f(nome, **mais):
        s = roda("bash", "-euc", f'. "$REPO/iso/funcoes.sh"; {nome}', env={**amb, **mais})
        assert s.returncode == 0, s.stderr
        return [l.split()[1:3] for l in (tmp_path / "etc/apt/sources.list").read_text().splitlines()]
    lista = "mirror+file:/etc/apt/gros-montagem.espelhos"
    assert f("apt_da_montagem", DATA="20261222T000000Z") == [[lista, "resolute"], [lista, "resolute-updates"], [lista, "resolute-security"]]
    # o índice só pode vir do snapshot; o .deb, primeiro do espelho normal
    assert (tmp_path / "etc/apt/gros-montagem.espelhos").read_text().split() == [
        "http://espelho/ubuntu", "priority:1", "type:deb", "https://snapshot.ubuntu.com/ubuntu/20261222T000000Z", "priority:2"]
    assert "Phased" in (tmp_path / "etc/apt/apt.conf.d/99gros-montagem").read_text()
    assert f("apt_da_montagem")[2] == ["http://seguranca/ubuntu", "resolute-security"]
    normais = f("apt_do_sistema", DATA="20261222T000000Z")
    assert normais[0] == ["http://archive.ubuntu.com/ubuntu", "resolute"] and normais[2] == ["http://security.ubuntu.com/ubuntu", "resolute-security"]
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["sources.list"]


def test_a_etapa_vivo_devolve_as_fontes_antes_de_apagar_as_listas():
    t = (RAIZ / "iso/construir.sh").read_text(encoding="utf-8")
    vivo = t[t.index("if ! feita vivo; then\n    log"):t.index("carimbar vivo")]
    assert "\n    apt_do_sistema\n" in vivo


def test_todo_gancho_esta_na_tabela():
    tabela = (RAIZ / "iso/ganchos/LEIA-ME.md").read_text(encoding="utf-8")
    faltam = [g.stem for g in sorted((RAIZ / "iso/ganchos").glob("*.sh")) if f"| `{g.stem}` |" not in tabela]
    assert not faltam, f"ponha na tabela de iso/ganchos/LEIA-ME.md, com o que cada um exige: {faltam}"
