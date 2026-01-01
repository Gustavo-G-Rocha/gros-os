"""Ganchos da ISO e tools/repo-local.sh do `gros install` sem APT público (ADR 0024), numa raiz de mentira."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GANCHOS = RAIZ / "iso" / "ganchos"
pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which("dpkg-deb") is None, reason="precisa de dpkg-deb")


def deb(pasta, nome, versao="0.1.0"):
    d = pasta / f"_{nome}"
    (d / "DEBIAN").mkdir(parents=True)
    (d / "DEBIAN/control").write_text(f"Package: {nome}\nVersion: {versao}\nArchitecture: all\nMaintainer: x <x@x>\n"
                                      "Gros-Flatpak: org.x.Y\nDescription: teste\n")
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(d), str(pasta / f"{nome}_{versao}_all.deb")],
                   check=True, stdout=subprocess.DEVNULL)
    shutil.rmtree(d)


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "repo" / "dist"
    for sub in ("ros", "extras"):
        (d / sub).mkdir(parents=True)
    deb(d, "gros-core")
    deb(d, "gros-eng-cad")
    deb(d / "ros", "ros-lyrical-ldlidar-stl-ros2")
    deb(d / "extras", "rstudio")
    return d


def local(raiz, dist):
    return subprocess.run(["bash", str(RAIZ / "tools/repo-local.sh"), str(raiz), str(dist)], capture_output=True, text=True)


def test_repo_local_leva_os_nossos_e_nao_os_de_fornecedor(tmp_path, dist):
    r = local(tmp_path / "raiz", dist)
    assert r.returncode == 0, r.stderr
    d = tmp_path / "raiz/usr/share/gros/apt-local"
    indice = (d / "Packages").read_text()
    assert re.findall(r"^Package: (.+)$", indice, re.M) == ["gros-core", "gros-eng-cad", "ros-lyrical-ldlidar-stl-ros2"]
    assert "Gros-Flatpak: org.x.Y" in indice                       # o gros install lê estes campos pelo apt-cache
    for arq, tam, soma in re.findall(r"^Filename: \./(.+)\nSize: (\d+)\nSHA256: (\w+)$", indice, re.M):
        dados = (d / arq).read_bytes()
        assert (len(dados), hashlib.sha256(dados).hexdigest()) == (int(tam), soma)
    soma = hashlib.sha256(indice.encode()).hexdigest()
    assert f" {soma} {len(indice.encode())} Packages" in (d / "Release").read_text()
    # menor que os 500 de um repositório comum: o público, quando ligado, ganha
    pref = (tmp_path / "raiz/etc/apt/preferences.d/gros-local").read_text()
    assert 100 < int(re.search(r"^Pin-Priority: (\d+)$", pref, re.M).group(1)) < 500
    assert re.search(r"^Pin: release o=(.+)$", pref, re.M).group(1) in (d / "Release").read_text()


def test_repo_local_refeito_nao_guarda_o_velho_e_sem_dist_para(tmp_path, dist):
    local(tmp_path / "raiz", dist)
    (dist / "gros-eng-cad_0.1.0_all.deb").unlink()
    assert local(tmp_path / "raiz", dist).returncode == 0
    assert not list((tmp_path / "raiz/usr/share/gros/apt-local").glob("gros-eng-cad*"))
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    r = local(tmp_path / "raiz2", vazio)
    assert r.returncode == 1 and "make deb" in r.stderr


def gancho(tmp_path, nome, *, ligado="nao", sem_fornecedor="0", programas=None, edicao="lite"):
    """Lê o gancho como o construir.sh faz; `dentro` roda aqui mesmo, com os programas de mentira na frente."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for p, corpo in (programas or {}).items():
        (bin_ / p).write_text("#!/bin/sh\n" + corpo + "\n")
        (bin_ / p).chmod(0o755)
    codigo = (f'set -euo pipefail\nR="{tmp_path}/raiz" REPO="{tmp_path}/repo" EDICAO={edicao} SEM_FORNECEDOR={sem_fornecedor}\n'
              f'log() {{ echo "LOG $*"; }}\nler() {{ echo {ligado}; }}\ndentro() {{ "$@"; }}\n'
              f'mkdir -p "$R"\ng() {{ . "{GANCHOS / nome}"; }}\ng\necho CHEGOU-AO-FIM\n')
    return subprocess.run(["bash", "-c", codigo], capture_output=True, text=True, env=dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}"))


APT_VE = {"apt-get": "exit 0", "apt-cache": 'echo " gros-eng-cad | 0.1.0 | file:/usr/share/gros/apt-local ./ Packages"'}


@pytest.fixture
def repo(tmp_path, dist):
    for a in ("tools/repo-local.sh", "packages/metapacotes.ini"):
        (tmp_path / "repo" / a).parent.mkdir(exist_ok=True)
        shutil.copy(RAIZ / a, tmp_path / "repo" / a)
    return tmp_path


def test_gancho_do_repo_local_so_sem_o_apt_publico(repo):
    fonte = repo / "raiz/etc/apt/sources.list.d/gros-local.sources"
    publica = repo / "raiz/usr/share/gros/apt/gros.sources"
    publica.parent.mkdir(parents=True)
    publica.write_text("")
    r = gancho(repo, "gros-30-repo-local.sh", ligado="sim", programas=APT_VE)
    assert r.returncode == 0 and not fonte.exists() and not (repo / "raiz/usr/share/gros/apt-local").exists()
    publica.unlink()                                               # "ligado" sem a chave não dá fonte nenhuma ao sistema
    assert gancho(repo, "gros-30-repo-local.sh", ligado="sim", programas=APT_VE).returncode == 0 and fonte.exists()
    fonte.unlink()
    r = gancho(repo, "gros-30-repo-local.sh", programas=APT_VE)
    assert r.returncode == 0 and fonte.exists() and "3 pacotes" in r.stdout


def test_gancho_do_repo_local_para_se_o_apt_nao_o_ve(repo):
    r = gancho(repo, "gros-30-repo-local.sh", programas={**APT_VE, "apt-cache": "exit 0"})
    assert r.returncode == 1 and "não enxerga" in r.stderr and "CHEGOU" not in r.stdout


# dpkg-query de mentira: -W -f=FORMATO nomes...; responde o Recommends dos metapacotes e o estado de cada pacote
DPKG = '''fmt="$2"; shift 2
for p in "$@"; do
  case "$fmt" in
    *Recommends*) case "$p" in gros-lite) echo "installed gros-agent (= 0.1.0), gros-mcp (= 0.1.0)";;
                               gros-embedded) echo "installed arduino-ide";; esac ;;
    *) case " FALTAM " in *" $p "*) exit 1 ;; *) printf installed ;; esac ;;
  esac
done'''


def test_gancho_da_edicao_completa(repo):
    r = gancho(repo, "gros-10-edicao-completa.sh", programas={"dpkg-query": DPKG.replace("FALTAM", "")})
    assert r.returncode == 0 and "CHEGOU" in r.stdout, r.stderr
    r = gancho(repo, "gros-10-edicao-completa.sh", programas={"dpkg-query": DPKG.replace("FALTAM", "arduino-ide gros-mcp")})
    assert r.returncode == 1 and "saiu sem: arduino-ide gros-mcp" in r.stderr and "CHEGOU" not in r.stdout


def test_gancho_do_pipx(repo):
    pipx = {"pipx": f'echo "$*" >> "{repo}/pipx.log"; n="${{4%%==*}}"; mkdir -p "{repo}/raiz/opt/pipx/venvs/$n"; '
                    f'[ "$n" = ruim ] || touch "{repo}/raiz/opt/pipx/venvs/$n/pipx_metadata.json"'}
    r = gancho(repo, "apps-20-pipx.sh", programas=pipx)
    assert r.returncode == 0 and not (repo / "pipx.log").exists()  # a Lite não tem lista
    d = repo / "raiz/usr/share/gros/pipx"
    d.mkdir(parents=True)
    (d / "gros-a.list").write_text("uv==0.14.0\n")
    (d / "gros-b.list").write_text("platformio==6.2.0\nuv==0.14.0\n")
    assert gancho(repo, "apps-20-pipx.sh", sem_fornecedor="1", programas=pipx).returncode == 0
    assert not (repo / "pipx.log").exists()
    assert gancho(repo, "apps-20-pipx.sh", programas=pipx).returncode == 0
    assert (repo / "pipx.log").read_text().splitlines() == ["install --global --force platformio==6.2.0", "install --global --force uv==0.14.0"]
    (d / "gros-c.list").write_text("ruim==1.0\n")
    r = gancho(repo, "apps-20-pipx.sh", programas=pipx)
    assert r.returncode == 1 and "ruim==1.0" in r.stderr


def test_etapa_gros_refeita_tira_a_fonte_antiga_antes_de_instalar():
    """Senão o apt veria duas cópias da mesma versão, a nova e a da montagem anterior."""
    s = (RAIZ / "iso/construir.sh").read_text(encoding="utf-8")
    tira = s.index('rm -rf "$R/etc/apt/sources.list.d/gros-local.sources"')
    assert s.index("if ! feita gros; then") < tira < s.index('apt_instalar "gros-$EDICAO"')
