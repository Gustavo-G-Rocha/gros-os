"""O que sustenta a pista da distro fora do gros-mcp (ADR 0037): o mapa de origens dentro dos .deb (tools/origens.py), os roteiros
de contêiner (tools/conteiner/, com podman falso) e o `gros distro`."""
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tools"))

import origens  # noqa: E402

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux")


def falso(caminho, corpo):
    caminho.write_text("#!/bin/bash\n" + corpo + "\n")
    caminho.chmod(0o755)


def roda(args, **kw):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, **kw)


def git(repo, *args):
    r = roda(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args])
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def deb(pasta, nome, arquivos):
    d = pasta / f"_{nome}"
    (d / "DEBIAN").mkdir(parents=True)
    (d / "DEBIAN/control").write_text(f"Package: {nome}\nVersion: 1\nArchitecture: all\nMaintainer: x <x@x>\nDescription: x\n")
    for a, corpo in arquivos.items():
        (d / a).parent.mkdir(parents=True, exist_ok=True)
        (d / a).write_text(corpo)
    saida = pasta / f"{nome}_1_all.deb"
    assert roda(["dpkg-deb", "--root-owner-group", "-b", d, saida]).returncode == 0
    return str(saida)


# ====================================================================== origens

def test_cada_etapa_do_build_vira_a_origem_certa(tmp_path):
    repo, d = tmp_path / "repo", tmp_path / "d"
    for rel, corpo in {"packages/gros-x/raiz/etc/a": "a", "agent/util.py": "util\n", "theme/saida/kde/cor": "gerado do token",
                       "tools/build-deb.sh": ""}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(corpo)

    def foto():
        return {p.relative_to(d).as_posix(): f"{p.lstat().st_ino} {p.lstat().st_size} {p.lstat().st_mtime_ns}"
                for p in d.rglob("*") if p.is_symlink() or p.is_file()}
    (d / "etc").mkdir(parents=True)
    (d / "etc/a").write_text("a")
    (d / "etc/muda").write_text("antes")
    (d / "etc/some").write_text("x")
    etapas = [("raiz", foto())]
    (d / "usr").mkdir()
    (d / "usr/util").write_text("util\n")
    (d / "usr/cor").write_text("gerado do token")
    (d / "usr/feito").write_text("escrito pelo montar")
    (d / "usr/vazio").write_text("")
    (d / "usr/link").symlink_to("util")
    (d / "etc/muda").write_text("depois do montar")
    (d / "etc/some").unlink()
    etapas.append(("packages/gros-x/montar", foto()))
    assert origens.origens(d, "gros-x", "packages/gros-x", etapas, repo) == {
        "etc/a": ("packages/gros-x/raiz/etc/a", "copia"), "etc/muda": ("packages/gros-x/montar", "gerado"),
        "usr/util": ("agent/util.py", "copia"), "usr/cor": ("distro.conf", "token"), "usr/feito": ("packages/gros-x/montar", "gerado"),
        "usr/vazio": ("packages/gros-x/montar", "gerado"), "usr/link": ("packages/gros-x/montar", "gerado")}


def test_build_de_verdade_poe_o_mapa_e_o_conferir_aprova(tmp_path):
    """Um pacote nosso inteiro pelo tools/build-deb.sh, numa cópia: todo arquivo com origem, e ela existe."""
    copia = tmp_path / "gros"
    shutil.copytree(RAIZ, copia, symlinks=True, ignore=shutil.ignore_patterns(".git", "dist", "build", "__pycache__", ".pytest_cache"))
    r = roda(["tools/build-deb.sh", "gros-ros-lite"], cwd=copia)
    assert r.returncode == 0, r.stderr
    [pronto] = (copia / "dist").glob("gros-ros-lite_*.deb")
    assert origens.conferir([str(pronto)], copia) == []
    with tarfile.open(fileobj=io.BytesIO(subprocess.run(["dpkg-deb", "--fsys-tarfile", pronto], capture_output=True).stdout)) as tar:
        mapa = tar.extractfile("./usr/share/gros/origens/gros-ros-lite.tsv").read().decode()
    achado = [l.split("\t") for l in mapa.splitlines() if l.split("\t")[1].startswith("ros/perfis/")]
    assert achado and all(t == "copia" for _, _, t in achado)


def test_conferir_acusa_arquivo_sem_origem_e_origem_que_nao_existe(tmp_path):
    repo = tmp_path / "repo"
    (repo / "packages").mkdir(parents=True)
    (repo / "packages/metapacotes.ini").write_text("[gros-a]\n")
    tsv = "usr/share/gros/origens/{}.tsv"
    p = origens.conferir([
        deb(tmp_path, "gros-a", {"usr/x": "x", tsv.format("gros-a"): f"/{tsv.format('gros-a')}\tpackages/metapacotes.ini [gros-a]\tmeta\n"}),
        deb(tmp_path, "gros-b", {tsv.format("gros-b"): f"/{tsv.format('gros-b')}\tsumiu.sh\tgerado\n/usr/y\tpackages/metapacotes.ini [z]\tmeta\n"}),
        deb(tmp_path, "gros-c", {"usr/z": "z"})], repo)
    assert p == ["gros-a: /usr/x sem origem", "gros-b: /usr/y está no mapa e não no pacote",
                 "gros-b: a origem packages/metapacotes.ini [z] não existe no repositório",
                 "gros-b: a origem sumiu.sh não existe no repositório", "gros-c: sem o mapa de origens"]


def test_so_os_pacotes_que_a_mudanca_alcanca():
    mapas = {"gros-a": "/x\tagent/x.py\tcopia\n/usr/share/doc/gros-a/c\ttools/build-deb.sh\tgerado\n", "gros-b": "/y\tdistro.conf\ttoken\n",
             "gros-m": "/usr/share/gros/m\tpackages/metapacotes.ini [gros-m]\tmeta\n"}
    assert origens.tocados(mapas, ["agent/x.py"], set()) == ["gros-a"]
    assert origens.tocados(mapas, ["theme/gerar.py"], set()) == ["gros-b"]
    assert origens.tocados(mapas, ["packages/gros-a/postinst"], set()) == ["gros-a"]
    assert origens.tocados(mapas, ["packages/metapacotes.ini"], origens.secoes_mudadas("[gros-m]\na=1\n[gros-n]\na=1", "[gros-m]\na=2\n[gros-n]\na=1")) \
        == ["gros-m"]
    assert origens.tocados(mapas, ["docs/x.md", "tools/build-deb.sh"], set()) == []


# ====================================================================== contêiner

def test_imagem_fixada_por_digest_e_ubuntu_unico():
    linhas = [l for l in (RAIZ / "tools/conteiner/Containerfile").read_text(encoding="utf-8").splitlines() if l.startswith("FROM ")]
    assert re.fullmatch(r"FROM docker\.io/library/ubuntu@sha256:[0-9a-f]{64} AS limpo", linhas[0]) and linhas[1:] == ["FROM limpo AS construir"]


@pytest.fixture
def obra(tmp_path):
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    roda(["cp", "-a", RAIZ / "tools/conteiner", RAIZ / "tools/ci-dependencias.sh", repo / "tools"])
    (repo / "tests").mkdir()
    (repo / "tests/fumaca-chroot.sh").write_text("")
    git(tmp_path, "init", "-q", "-b", "main", repo)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x")
    (repo / "sem-commit").write_text("não pode entrar")
    (tmp_path / "bin").mkdir()
    # o contêiner falso: guarda o que entrou pelo cano e devolve um .deb e o resultado pedido
    falso(tmp_path / "bin/podman", f'''echo "$*" >> "{tmp_path}/podman.log"
case "$1" in image) [ -f "{tmp_path}/tem-imagem" ] ;; build) touch "{tmp_path}/tem-imagem" ;;
run) t=$(mktemp -d); cat > "{tmp_path}/entrou.tar"; echo deb > $t/gros-a_1_all.deb; echo > $t/Packages; echo "E: x" > $t/lint.txt
     echo "${{RESULTADO:-0}}" > $t/resultado; case "$*" in *construir*) tar -c -C $t . ;; esac ;; esac''')
    amb = dict(os.environ, PATH=f"{tmp_path}/bin:{os.environ['PATH']}")
    amb.pop("RESULTADO", None)
    return {"t": tmp_path, "repo": repo, "env": amb}


@pytest.mark.skipif(os.name == "posix" and os.geteuid() == 0, reason="os roteiros recusam root")
def test_conteiner_recebe_so_o_commit_e_nenhuma_pasta_daqui(obra):
    saida = obra["t"] / "saida"
    r = roda(["bash", obra["repo"] / "tools/conteiner/construir.sh", "HEAD", saida], env=obra["env"])
    assert r.returncode == 0, r.stderr
    assert sorted(os.listdir(saida)) == ["Packages", "SHA256SUMS", "gros-a_1_all.deb", "lint.txt"]
    assert "sem-commit" not in tarfile.open(obra["t"] / "entrou.tar").getnames()
    r = roda(["bash", obra["repo"] / "tools/conteiner/testar.sh", "HEAD", saida, "gros-a"], env=obra["env"])
    assert r.returncode == 0, r.stderr
    entrou = tarfile.open(obra["t"] / "entrou.tar").getmembers()
    assert {"./dist/gros-a_1_all.deb", "./dist/Packages", "./tests/fumaca-chroot.sh"} <= {m.name for m in entrou}
    assert all(m.mode & 0o4 and (not m.isdir() or m.mode & 0o1) for m in entrou), "o usuário _apt do contêiner não leria os .deb"
    chamadas = (obra["t"] / "podman.log").read_text()
    assert chamadas.count("\nrun ") == 2 and chamadas.count("build ") == 1                      # a imagem é aproveitada
    assert not re.search(r"--privileged|--volume|--mount|(^| )-v |--network[ =]host|--userns|--pid", chamadas, re.M)


@pytest.mark.skipif(os.name == "posix" and os.geteuid() == 0, reason="os roteiros recusam root")
def test_build_vermelho_no_conteiner_sai_com_erro(obra):
    r = roda(["bash", obra["repo"] / "tools/conteiner/construir.sh", "HEAD", obra["t"] / "saida"], env=dict(obra["env"], RESULTADO="2"))
    assert r.returncode == 1 and "make lint falhou" in r.stderr and (obra["t"] / "saida/lint.txt").exists()


def test_fumaca_aqui_so_dentro_de_conteiner():
    """--aqui instala e remove pacotes no próprio sistema: fora de contêiner ela para antes de tocar em qualquer coisa."""
    t = (RAIZ / "tests/fumaca-chroot.sh").read_text(encoding="utf-8")
    assert t.index("/run/.containerenv") < t.index('T=""') < t.index("policy-rc.d")


# ====================================================================== gros distro

def test_extra_distro_traz_o_que_a_ci_usa():
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    pede = set(cp["gros-extra-distro"]["depende"].split())
    ci = set(roda(["bash", RAIZ / "tools/ci-dependencias.sh", "--listar"]).stdout.split())
    assert ci and ci <= pede and {"git", "gh", "make", "podman", "uidmap"} <= pede
    assert cp["gros-extra-distro"]["edicoes"] == "demanda"


@pytest.fixture
def conta(tmp_path):
    t = tmp_path
    for p in ("bin", "etc", "home", "origem/packages"):
        (t / p).mkdir(parents=True)
    (t / "origem/packages/metapacotes.ini").write_text("[gros-extra-distro]\ndepende = gh podman\n    lintian\n")
    git(t, "init", "-q", "-b", "main", t / "origem")
    git(t / "origem", "add", "-A")
    git(t / "origem", "commit", "-qm", "x")
    for p in ("make", "podman", "lintian", "rsvg-convert", "pytest-3"):
        falso(t / "bin" / p, "exit 0")
    falso(t / "bin/gh", f'''echo "$*" >> "{t}/gh.log"
case "$1 $2" in "auth status") [ -f "{t}/logado" ] ;; "repo clone") git clone -q "{t}/origem" "$4" ;; esac''')
    falso(t / "bin/sudo", f'echo "$*" >> "{t}/sudo.log"')
    falso(t / "bin/apt-cache", "exit 100")
    env = dict(os.environ, PATH=f"{t}/bin:/usr/bin:/bin", GROS_ETC=str(t / "etc"), HOME=str(t / "home"), GIT_CONFIG_NOSYSTEM="1",
               GROS_LIB=str(t / "vazia"), GIT_AUTHOR_NAME="", LANG="C.UTF-8")

    def gros(acao, url="https://github.com/alguem/gros-os.git"):
        texto = (RAIZ / "distro.conf").read_text(encoding="utf-8")
        (t / "etc/distro.conf").write_text(re.sub(r"(?m)^endereco = .*$", f"endereco = {url}", texto), encoding="utf-8")
        return roda([sys.executable, RAIZ / "tools/gros/gros", "distro", acao], env=env)
    return {"t": t, "gros": gros, "repo": t / "home/gros-os", "env": env}


def test_preparar_sem_login_para_antes_de_clonar(conta):
    r = conta["gros"]("preparar")
    assert r.returncode and "gh auth login" in r.stderr and not conta["repo"].exists()
    assert "repo clone" not in (conta["t"] / "gh.log").read_text()


def test_preparar_clona_pelo_gh_e_diz_o_que_falta(conta):
    (conta["t"] / "logado").write_text("")
    r = conta["gros"]("preparar")
    assert "repo clone alguem/gros-os" in (conta["t"] / "gh.log").read_text(), r.stderr
    assert git(conta["repo"], "config", "credential.https://github.com.helper") == "!gh auth git-credential"
    assert r.returncode == 1 and "git config --global user.name" in r.stdout                   # ninguém disse quem assina
    (conta["t"] / "home/.gitconfig").write_text("[user]\nname = D\nemail = d@d\n")
    r = conta["gros"]("status")
    assert r.returncode == 0 and "pronto: peça ao Claude" in r.stdout, r.stdout
    assert not (conta["t"] / "sudo.log").exists()                                              # nada faltava: não pede root


def test_preparar_instala_o_que_falta_pela_lista_do_repositorio(conta):
    t = conta["t"]
    (t / "bin/podman").unlink()
    (t / "usr").mkdir()                                       # o /usr/bin daqui sem o podman, que a máquina do teste pode ter
    for p in os.scandir("/usr/bin"):
        if p.name != "podman":
            (t / "usr" / p.name).symlink_to(p.path)
    conta["env"]["PATH"] = f"{t}/bin:{t}/usr"
    conta["gros"]("preparar", str(t / "origem"))
    assert "apt-get install -y gh podman lintian" in (conta["t"] / "sudo.log").read_text()


def test_preparar_nao_mexe_em_pasta_que_nao_e_o_repositorio(conta):
    conta["repo"].mkdir()
    (conta["repo"] / "meu").write_text("x")
    (conta["t"] / "logado").write_text("")
    r = conta["gros"]("preparar")
    assert r.returncode and "não é o repositório do GROS" in r.stderr and os.listdir(conta["repo"]) == ["meu"]
