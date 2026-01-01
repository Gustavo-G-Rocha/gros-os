"""O repositório do GROS que mora neste PC (ADR 0018): aptlocal.py, tools/repo-local.sh, tools/repo-apt.sh e os ganchos da ISO.

As chaves são de TESTE, geradas na hora numa raiz de mentira em /tmp. O apt de verdade lendo tudo isto, em dois Ubuntu
limpos e sem rede, é o tests/repo-apt-chroot.sh.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GANCHOS = RAIZ / "iso" / "ganchos"
APTLOCAL = RAIZ / "packages/gros-repos/raiz/usr/lib/gros/repos/aptlocal.py"
pytestmark = pytest.mark.skipif(sys.platform == "win32" or any(shutil.which(p) is None for p in ("dpkg-deb", "gpg", "gpgv")),
                                reason="precisa de dpkg-deb, gpg e gpgv")


def deb(pasta, nome, versao="0.1.0", corpo="", campos="", arq="all"):
    d = pasta / f"_{nome}"
    (d / "DEBIAN").mkdir(parents=True)
    (d / "DEBIAN/control").write_text(f"Package: {nome}\nVersion: {versao}\nArchitecture: {arq}\nMaintainer: x <x@x>\n{campos}"
                                      "Description: teste\n com mais\n .\n de uma linha\n")
    (d / "arquivo").write_text(corpo)
    alvo = pasta / f"{nome}_{versao.partition(':')[2] or versao}_{arq}.deb"
    subprocess.run(["dpkg-deb", "-Znone", "--root-owner-group", "--build", str(d), str(alvo)], check=True, stdout=subprocess.DEVNULL,
                   env=dict(os.environ, SOURCE_DATE_EPOCH="1600000000"))      # mesmo conteúdo, mesmo .deb
    shutil.rmtree(d)
    return alvo


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "repo" / "dist"
    for sub in ("ros", "extras"):
        (d / sub).mkdir(parents=True)
    deb(d, "gros-core")
    deb(d, "gros-eng-cad", campos="Gros-Flatpak: org.x.Y\nGros-Externo: rstudio=2026.1\n outro=1\n")
    deb(d / "ros", "ros-lyrical-ldlidar-stl-ros2")
    deb(d / "extras", "rstudio")
    return d


def local(raiz, dist):
    return subprocess.run(["bash", str(RAIZ / "tools/repo-local.sh"), str(raiz), str(dist)], capture_output=True, text=True)


class Pc:
    """Uma raiz de mentira. O caminho é curto porque o soquete do gpg-agent mora nela."""

    def __init__(self, base, nome):
        self.raiz = Path(base) / nome
        self.raiz.mkdir()
        self.repo = self.raiz / "usr/share/gros/apt-local"
        self.dists = self.repo / "dists/resolute"
        self.chave = self.raiz / "root/.gnupg/gros-apt"
        self.chaveiro = self.raiz / "usr/share/keyrings/gros-local.gpg"
        self.fonte = self.raiz / "etc/apt/sources.list.d/gros-local.sources"

    def __call__(self, *args):
        return subprocess.run([sys.executable, "-I", str(APTLOCAL), "--raiz", str(self.raiz), *map(str, args)],
                              capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)

    def ok(self, *args):
        r = self(*args)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def nao(self, *args):
        """Recusou, e nada mudou no repositório."""
        antes = self.foto()
        r = self(*args)
        assert r.returncode == 1 and "Traceback" not in r.stderr, r.stdout + r.stderr
        assert self.foto() == antes
        return r.stderr

    def foto(self):
        return {str(p.relative_to(self.raiz)): p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}

    def versoes(self, nome):
        return re.findall(rf"^Package: {re.escape(nome)}\n(?:.*\n)*?Version: (.+)$", (self.dists / "main/binary-amd64/Packages").read_text(), re.M)

    def digital(self):
        return re.search(r"chave desta máquina: ([0-9A-F]{40})", self.ok("estado")).group(1)


@pytest.fixture
def novo_pc(dist):
    base = tempfile.mkdtemp(prefix="gl", dir="/tmp")

    def criar(nome="a", ligado=True):
        pc = Pc(base, nome)
        assert local(pc.raiz, dist).returncode == 0
        if ligado:
            pc.ok("iniciar")
        return pc
    try:
        yield criar
    finally:
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def lote(tmp_path):
    """lote(gros-core="0.2.0") -> pasta com esses .deb"""
    n = [0]

    def criar(corpo="novo", **pacotes):
        n[0] += 1
        d = tmp_path / f"lote{n[0]}"
        d.mkdir()
        for nome, versao in pacotes.items():
            deb(d, nome.replace("_", "-"), versao, corpo)
        return d
    return criar


# ---------------------------------------------------------------- como nasce

def test_a_iso_leva_os_nossos_os_do_ros_e_os_de_terceiro_sem_chave_nenhuma(novo_pc):
    pc = novo_pc(ligado=False)
    indice = (pc.dists / "main/binary-amd64/Packages").read_text()
    assert re.findall(r"^Package: (.+)$", indice, re.M) == ["gros-core", "gros-eng-cad", "ros-lyrical-ldlidar-stl-ros2", "rstudio"]
    assert "Gros-Flatpak: org.x.Y" in indice                       # o gros install lê estes campos pelo apt-cache
    achados = re.findall(r"^Filename: (.+)\nSize: (\d+)\nSHA256: (\w+)$", indice, re.M)
    assert len(achados) == 4
    for arq, tam, soma in achados:
        dados = (pc.repo / arq).read_bytes()
        assert (len(dados), hashlib.sha256(dados).hexdigest()) == (int(tam), soma)
    soma = hashlib.sha256(indice.encode()).hexdigest()
    assert f" {soma} {len(indice.encode())} main/binary-amd64/Packages" in (pc.dists / "Release").read_text()
    # toda instalação pela mesma ISO teria a mesma chave: ela só nasce no primeiro boot
    assert not (pc.dists / "InRelease").exists() and not pc.chaveiro.exists() and not pc.fonte.exists() and not pc.chave.exists()


def test_repo_da_iso_refeito_nao_guarda_o_velho_e_sem_dist_para(tmp_path, dist):
    raiz = tmp_path / "raiz"
    assert local(raiz, dist).returncode == 0
    (dist / "gros-eng-cad_0.1.0_all.deb").unlink()
    assert local(raiz, dist).returncode == 0
    assert not list((raiz / "usr/share/gros/apt-local").rglob("gros-eng-cad*"))
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    r = local(tmp_path / "raiz2", vazio)
    assert r.returncode == 1 and "make deb" in r.stderr


def test_primeiro_boot_gera_a_chave_assina_e_liga_a_fonte(novo_pc):
    pc = novo_pc()
    assert (pc.chave.stat().st_mode & 0o777, pc.chave.parent.stat().st_mode & 0o777) == (0o700, 0o700)
    assert list((pc.chave / "private-keys-v1.d").glob("*.key"))
    assert subprocess.run(["gpgv", "--keyring", str(pc.chaveiro), str(pc.dists / "InRelease")], capture_output=True).returncode == 0
    assert b"PRIVATE" not in pc.chaveiro.read_bytes() and pc.chaveiro.stat().st_mode & 0o777 == 0o644
    fonte = pc.fonte.read_text()
    assert "Signed-By: /usr/share/keyrings/gros-local.gpg\n" in fonte and "URIs: file:/usr/share/gros/apt-local\n" in fonte
    assert "Trusted" not in fonte
    antes, chave = pc.foto(), pc.digital()
    pc.ok("iniciar")
    assert (pc.foto(), pc.digital()) == (antes, chave)             # repetir não muda nada
    pc.fonte.unlink()                                              # apagaram a fonte: volta, com a mesma chave
    assert "desligado" in pc.ok("problemas")
    pc.ok("iniciar")
    assert pc.fonte.read_text() == fonte and pc.digital() == chave and pc.ok("problemas") == ""


def test_montagem_da_iso_esquece_a_chave_e_a_maquina_seguinte_tem_outra(novo_pc):
    pc = novo_pc()
    chave = pc.digital()
    programa = pc.raiz / "usr/lib/gros/repos/aptlocal.py"
    programa.parent.mkdir(parents=True)
    shutil.copy(APTLOCAL, programa)
    subprocess.run(["sh", str(RAIZ / "packages/gros-core/raiz/usr/lib/gros/chaves-da-maquina"), "apagar"], check=True,
                   env=dict(os.environ, GROS_RAIZ=str(pc.raiz)))
    assert not pc.chave.exists() and not pc.chaveiro.exists() and not pc.fonte.exists() and not (pc.dists / "InRelease").exists()
    pc.ok("iniciar")
    assert pc.digital() != chave


# ---------------------------------------------------------------- publicar

def test_publicar_poe_a_versao_nova_e_guarda_a_anterior(novo_pc, lote):
    pc, pasta = novo_pc(), lote(gros_core="0.2.0", gros_novo="0.2.0")
    assert "0.1.0 -> 0.2.0" in pc.ok("publicar", pasta, "--simular") and pc.versoes("gros-core") == ["0.1.0"]
    assert "publicado: 2 pacote(s)" in pc.ok("publicar", pasta, "--sim")
    assert pc.versoes("gros-core") == ["0.2.0", "0.1.0"] and pc.versoes("gros-novo") == ["0.2.0"]
    assert "nada novo" in pc.ok("publicar", pasta, "--sim")
    assert not list(pc.repo.glob(".entrada.*")) and not (pc.repo / "dists.velho").exists()
    assert "gros-core 0.2.0" in pc.ok("estado") and list(pasta.glob("*.deb"))              # os originais ficam onde estavam


def test_versao_repetida_com_outro_conteudo_e_recusada_mesmo_depois_de_desfeita(novo_pc, lote):
    pc = novo_pc()
    assert "outro conteúdo" in pc.nao("publicar", lote("mudou", gros_core="0.1.0"), "--sim")
    pc.ok("publicar", lote("a", gros_core="0.2.0"), "--sim")
    # um pacote repetido segura o lote inteiro: nada entra pela metade
    recusa = pc.nao("publicar", lote("b", gros_core="0.2.0", gros_eng_cad="0.2.0"), "--sim")
    assert "gros-core 0.2.0" in recusa and "distro.conf" in recusa
    pc.ok("desfazer", "--sim")
    assert "outro conteúdo" in pc.nao("publicar", lote("b", gros_core="0.2.0"), "--sim")
    pc.ok("publicar", lote("a", gros_core="0.2.0"), "--sim")                               # a mesma de antes pode voltar


def test_sem_terminal_nao_publica_sem_o_sim(novo_pc, lote):
    pc = novo_pc()
    assert "--sim" in pc.nao("publicar", lote(gros_core="0.2.0"))
    pc.ok("publicar", lote(gros_core="0.2.0"), "--sim")
    assert "--sim" in pc.nao("desfazer")


def test_so_entra_pacote_do_gros(novo_pc, lote, tmp_path):
    pc = novo_pc()
    assert "não são pacotes do GROS: sudo" in pc.nao("publicar", lote(gros_core="0.2.0", sudo="9:9.9"), "--sim")
    # os de terceiro que um gros-* declara entram: "outro" só está no Gros-Externo, na linha dobrada
    pc.ok("publicar", lote(rstudio="0.2.0", outro="1"), "--sim")
    ruim = tmp_path / "ruim"
    ruim.mkdir()
    (ruim / "gros-core_9_all.deb").write_text("isto não é um pacote")
    assert "não é um .deb" in pc.nao("publicar", ruim, "--sim")
    (ruim / "gros-core_9_all.deb").unlink()
    (ruim / "link.deb").symlink_to(next(lote(gros_core="0.3.0").glob("*.deb")))
    assert "nenhum .deb" in pc.nao("publicar", ruim, "--sim")
    deb(ruim, "gros-core", "0.3.0", arq="arm64")
    assert "arm64" in pc.nao("publicar", ruim, "--sim")


def test_versao_mais_velha_fica_de_fora_e_da_pasta_vale_a_maior(novo_pc, lote):
    pc = novo_pc()
    pasta = lote(gros_core="0.10.0")
    deb(pasta, "gros-core", "0.9.0")
    pc.ok("publicar", pasta, "--sim")
    assert pc.versoes("gros-core") == ["0.10.0", "0.1.0"]
    assert "mais velho" in pc.ok("publicar", lote(gros_core="0.9.0"), "--sim") and pc.versoes("gros-core") == ["0.10.0", "0.1.0"]


def test_o_repositorio_nao_cresce_para_sempre(novo_pc, lote):
    pc = novo_pc()
    for n in range(2, 9):
        pc.ok("publicar", lote(gros_core=f"0.{n}.0"), "--sim")
    assert pc.versoes("gros-core") == [f"0.{n}.0" for n in (8, 7, 6, 5, 4)]
    assert len(list((pc.repo / "pool").rglob("gros-core_*.deb"))) == 5
    assert "outro conteúdo" in pc.nao("publicar", lote("x", gros_core="0.8.0"), "--sim")
    assert json.loads((pc.dists / "gros-estado.json").read_text())["versoes"]["gros-core 0.2.0 all"]   # saiu do disco, não da memória


def test_desfazer_volta_a_versao_anterior(novo_pc, lote):
    pc = novo_pc()
    assert "como nasceu" in pc.nao("desfazer", "--sim")
    pc.ok("publicar", lote(gros_core="0.2.0", gros_novo="0.2.0"), "--sim")
    r = pc.ok("desfazer", "--sim")
    assert "0.2.0 -> 0.1.0" in r and "sai do repositório" in r
    assert pc.versoes("gros-core") == ["0.1.0"] and pc.versoes("gros-novo") == []
    assert not list((pc.repo / "pool").rglob("*0.2.0*")) and pc.ok("problemas") == ""


def test_queda_no_meio_da_publicacao_nao_estraga_nada(novo_pc, lote):
    pc = novo_pc()
    (pc.repo / ".entrada.caiu").mkdir()
    (pc.repo / ".entrada.caiu/0.deb").write_text("x")
    (pc.repo / "dists.novo").mkdir()
    pc.ok("publicar", lote(gros_core="0.2.0"), "--sim")
    assert sorted(p.name for p in pc.repo.iterdir()) == ["dists", "pool"]


def test_queda_entre_as_duas_trocas_do_indice_tem_volta(novo_pc, lote, tmp_path):
    """O instante em que o índice velho já saiu e o novo ainda não entrou: nada se perde, nem a memória das versões."""
    pc = novo_pc()
    pc.ok("publicar", lote("a", gros_core="0.2.0"), "--sim")
    antes, chave = pc.foto(), pc.digital()

    def cair():
        shutil.copytree(pc.repo / "dists", pc.repo / "dists.novo")
        (pc.repo / "dists").rename(pc.repo / "dists.velho")
    cair()
    assert "gros repos sincronizar" in pc.nao("estado") and "sincronizar" in pc.ok("problemas")
    pc.ok("iniciar")                                               # é o que o gros repos sincronizar chama
    assert pc.digital() == chave and pc.versoes("gros-core") == ["0.2.0", "0.1.0"] and antes.items() <= pc.foto().items()
    shutil.rmtree(pc.repo / "dists.novo")
    cair()
    assert "outro conteúdo" in pc("publicar", lote("b", gros_core="0.2.0"), "--sim").stderr
    pc.ok("publicar", lote("a", gros_core="0.3.0"), "--sim")
    assert pc.versoes("gros-core") == ["0.3.0", "0.2.0", "0.1.0"] and sorted(p.name for p in pc.repo.iterdir()) == ["dists", "pool"]


def test_epoca_diferente_e_outro_arquivo(novo_pc, lote, tmp_path):
    pc = novo_pc()
    pc.ok("publicar", lote("um", gros_x="1:1.0"), "--sim")
    pc.ok("publicar", lote("dois", gros_x="2:1.0"), "--sim")
    assert pc.versoes("gros-x") == ["2:1.0", "1:1.0"] and len(list((pc.repo / "pool").rglob("gros-x_*.deb"))) == 2
    pc.ok("desfazer", "--sim")
    assert pc.versoes("gros-x") == ["1:1.0"]
    pc.ok("exportar", tmp_path / "hd")                             # confere cada pacote com o índice


# ---------------------------------------------------------------- mexido por fora

@pytest.mark.parametrize("arquivo", ["main/binary-amd64/Packages", "gros-estado.json", "InRelease"])
def test_repositorio_adulterado_e_recusado(novo_pc, lote, arquivo):
    pc = novo_pc()
    alvo = pc.dists / arquivo
    alvo.write_text(alvo.read_text().replace("gros", "gr0s", 1).replace("GROS", "GR0S", 1))
    for cmd in (("publicar", lote(gros_core="0.2.0"), "--sim"), ("desfazer", "--sim"), ("estado",), ("iniciar",)):
        assert "mexido por fora" in pc.nao(*cmd)
    assert pc.ok("problemas").startswith("falha\t")
    pc.ok("publicar", lote(gros_core="0.3.0"), "--sim", "--do-zero")                       # a saída que a mensagem ensina
    assert pc.versoes("gros-core") == ["0.3.0"] and pc.ok("problemas") == ""


def test_assinado_por_outra_chave_e_recusado(novo_pc, lote):
    pc, outro = novo_pc(), novo_pc("b")
    outro.ok("publicar", lote(gros_core="0.9.0"), "--sim")
    shutil.rmtree(pc.dists)
    shutil.copytree(outro.dists, pc.dists)
    assert "mexido por fora" in pc.nao("estado")


# ---------------------------------------------------------------- o outro PC da casa

def test_exportar_e_publicar_no_outro_pc(novo_pc, lote, tmp_path):
    a, b = novo_pc(), novo_pc("b")
    a.ok("publicar", lote("a", gros_core="0.2.0"), "--sim")
    pasta = tmp_path / "pendrive"
    assert a.digital() in a.ok("exportar", pasta)
    levado = pasta / "gros-apt"
    assert "0 copiados agora" in a.ok("exportar", pasta)                                   # de novo: só o que mudou
    assert not [p for p in levado.rglob("*") if "private" in p.name or p.suffix == ".key"]
    # a primeira vez pede que alguém confira a chave do outro PC
    assert "terminal" in b.nao("publicar", levado, "--sim")
    assert "não a chave que você disse" in b.nao("publicar", levado, "--sim", "--chave", "A1" * 20)
    b.ok("publicar", levado, "--sim", "--chave", a.digital())
    assert b.versoes("gros-core") == ["0.2.0", "0.1.0"] and b.digital() != a.digital()
    a.ok("publicar", lote("a", gros_core="0.3.0"), "--sim")
    a.ok("exportar", pasta)
    b.ok("publicar", levado, "--sim")                                                      # as seguintes já conhecem a chave
    assert b.versoes("gros-core")[0] == "0.3.0"


@pytest.mark.parametrize("onde", ["dists/resolute/main/binary-amd64/Packages", "dists/resolute/InRelease", "pool/main/g/gros-core/gros-core_0.2.0_all.deb"])
def test_pasta_exportada_e_mexida_no_caminho_nao_entra(novo_pc, lote, tmp_path, onde):
    a, b = novo_pc(), novo_pc("b")
    a.ok("publicar", lote("a", gros_core="0.2.0"), "--sim")
    a.ok("exportar", tmp_path)
    alvo = tmp_path / "gros-apt" / onde
    dados = bytearray(alvo.read_bytes())
    dados[len(dados) // 2] ^= 1
    alvo.write_bytes(dados)
    b.nao("publicar", tmp_path / "gros-apt", "--sim", "--chave", a.digital())


def test_exportar_confere_o_que_copia_e_nao_mexe_em_pasta_alheia(novo_pc, tmp_path):
    pc = novo_pc()
    alheia = tmp_path / "x/gros-apt"
    alheia.mkdir(parents=True)
    (alheia / "meu").write_text("x")
    assert "não vou mexer" in pc.nao("exportar", tmp_path / "x") and os.listdir(alheia) == ["meu"]
    alvo = next((pc.repo / "pool").rglob("gros-core_*.deb"))
    alvo.write_bytes(alvo.read_bytes() + b"x")
    assert "não confere com o índice" in pc.nao("exportar", tmp_path / "y")
    assert "não foi ligado" in novo_pc("b", ligado=False).nao("exportar", tmp_path / "z")


def programa():
    spec = importlib.util.spec_from_file_location("aptlocal", APTLOCAL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_exportar_para_disco_cheio_avisa_e_a_copia_continua_depois(novo_pc, tmp_path, monkeypatch, capsys):
    import errno
    from types import SimpleNamespace
    pc, m = novo_pc(), programa()
    exportar = ["--raiz", str(pc.raiz), "exportar", str(tmp_path)]
    with monkeypatch.context() as mp:                              # já se sabe que não cabe: nem começa
        mp.setattr(m.shutil, "disk_usage", lambda p: SimpleNamespace(free=2**20))
        assert m.main(exportar) == 1 and "não cabe" in capsys.readouterr().err
    assert not (tmp_path / "gros-apt/pool").exists()
    copiar, n = shutil.copyfile, []

    def enche(origem, alvo, **kw):                                 # a chave e um pacote passam; o segundo para no meio
        n.append(alvo)
        if len(n) == 3:
            Path(alvo).write_bytes(b"pela metade")
            raise OSError(errno.ENOSPC, "No space left on device", str(alvo))
        return copiar(origem, alvo, **kw)
    with monkeypatch.context() as mp:
        mp.setattr(m.shutil, "copyfile", enche)
        assert m.main(exportar) == 1
    erro = capsys.readouterr().err
    assert "o disco encheu" in erro and "Traceback" not in erro
    levado = tmp_path / "gros-apt"
    outro = novo_pc("b")
    assert "não terminou" in outro.nao("publicar", levado, "--sim", "--chave", pc.digital())      # nem como pasta de .deb soltos
    assert "3 copiados agora" in pc.ok("exportar", tmp_path)       # retoma: o que já tinha ido não vai de novo
    assert pc.digital() == outro.ok("conferir", levado).strip()


# ---------------------------------------------------------------- tools/repo-apt.sh (o --repo do instalar.sh)

def test_repo_avulso_para_o_instalar(tmp_path, dist):
    def montar(*args):
        return subprocess.run(["bash", str(RAIZ / "tools/repo-apt.sh"), "--origem", str(dist), "--saida", str(tmp_path / "apt"), *args],
                              capture_output=True, text=True)
    r = montar()
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "apt/dists/resolute/Release").exists() and list((tmp_path / "apt/pool").rglob("gros-core_*.deb"))
    assert montar().returncode == 0
    (tmp_path / "meus").mkdir()
    (tmp_path / "meus/foto").write_text("x")
    r = montar("--saida", str(tmp_path / "meus"))
    assert r.returncode and "não vou apagar" in r.stderr and (tmp_path / "meus/foto").exists()


# ---------------------------------------------------------------- ganchos da ISO

def gancho(tmp_path, nome, *, sem_fornecedor="0", programas=None, edicao="lite"):
    """Lê o gancho como o construir.sh faz; `dentro` roda aqui mesmo, com os programas de mentira na frente."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for p, corpo in (programas or {}).items():
        (bin_ / p).write_text("#!/bin/sh\n" + corpo + "\n")
        (bin_ / p).chmod(0o755)
    codigo = (f'set -euo pipefail\nR="{tmp_path}/raiz" REPO="{tmp_path}/repo" EDICAO={edicao} SEM_FORNECEDOR={sem_fornecedor} CODINOME=resolute\n'
              f'log() {{ echo "LOG $*"; }}\ndentro() {{ "$@"; }}\n'
              f'mkdir -p "$R"\ng() {{ . "{GANCHOS / nome}"; }}\ng\necho CHEGOU-AO-FIM\n')
    return subprocess.run(["bash", "-c", codigo], capture_output=True, text=True, env=dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}"))


APT_VE = {"apt-get": "exit 0", "apt-cache": 'echo " gros-eng-cad | 0.1.0 | file:/usr/share/gros/apt-local resolute/main amd64 Packages"'}


@pytest.fixture
def repo(tmp_path, dist):
    for a in ("tools/repo-local.sh", "packages/metapacotes.ini", str(APTLOCAL.relative_to(RAIZ))):
        (tmp_path / "repo" / a).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(RAIZ / a, tmp_path / "repo" / a)
    return tmp_path


def test_gancho_do_repo_local_confere_e_nao_deixa_fonte_ligada(repo):
    r = gancho(repo, "gros-30-repo-local.sh", programas=APT_VE)
    assert r.returncode == 0 and "4 pacotes" in r.stdout, r.stderr
    assert (repo / "raiz/usr/share/gros/apt-local/dists/resolute/Release").exists()
    assert not list((repo / "raiz").rglob("*.sources"))            # a fonte só liga com a chave da máquina, no primeiro boot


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


# ---------------------------------------------------------------- roteiro da VM (lab/vbox/testar-atualizacao.py)

def test_roteiro_do_portao_4f_com_comandos_falsos(novo_pc, dist, tmp_path, monkeypatch):
    """Os comandos do roteiro rodam aqui no bash, com o aptlocal de verdade em duas raízes; o resto é de mentira."""
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(RAIZ / "lab" / "vbox"))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("testar_atualizacao", RAIZ / "lab" / "vbox" / "testar-atualizacao.py")
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    casa, bin_, hd, prova = tmp_path / "casa", tmp_path / "bin", tmp_path / "hd", tmp_path / "instalado/ajuste.txt"
    codigo = tmp_path / "codigo"
    for p in (casa, bin_, hd, prova.parent, codigo):
        p.mkdir()
    (codigo / "distro.conf").write_text("[distro]\nversao = 0.1.0\n")
    (codigo / ".gitignore").write_text("dist/\n")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(codigo), *args], check=True)
    monkeypatch.setattr(T, "MONTAGEM", str(hd))
    monkeypatch.setattr(T, "MONTAR", "true")
    monkeypatch.setattr(T, "digitando", lambda c: c)              # a senha no terminal quem prova é o tests/repo-apt-chroot.sh
    pedidos = []
    monkeypatch.setattr(T, "vb", lambda *a, checar=True: pedidos.append(a) or "")
    monkeypatch.setattr(T, "vm", lambda *a, checar=True, tempo=None: subprocess.CompletedProcess(a, 0, "poweroff\n", ""))
    monkeypatch.setattr(T, "entrar", lambda r: None)
    montador = tmp_path / "montar.py"
    montador.write_text(f"""import re, sys
from pathlib import Path
sys.path.insert(0, {str(RAIZ / 'tests')!r})
from test_repo_local import deb
repo, prova = Path(sys.argv[1]), Path({str(prova)!r})
(repo / 'dist').mkdir(exist_ok=True)
for v in (repo / 'dist').glob('*.deb'): v.unlink()
fonte = Path(str(repo / 'packages/gros-core/raiz') + str(prova))
deb(repo / 'dist', 'gros-core', re.search('versao = (.+)', (repo / 'distro.conf').read_text()).group(1), fonte.read_text())
""")
    pcs = {"ata": novo_pc("a"), "atb": novo_pc("b")}

    def falso(nome, corpo):
        (bin_ / nome).write_text("#!/bin/bash\n" + corpo + "\n")
        (bin_ / nome).chmod(0o755)
    falso("gros", f'''L=({sys.executable} -I {APTLOCAL} --raiz "$PC")
case "$1 $2" in
  "repos estado") "${{L[@]}}" estado ;;
  "distro exportar") "${{L[@]}}" exportar "$3" ;;
  "distro publicar") shift 2
    case "$1" in
      --desfazer) "${{L[@]}}" desfazer --sim && echo 0.1.0 > "$PC/instalada" && rm -f "{prova}" ;;
      --sim) mkdir -p ~/gros-os/packages/gros-core/raiz && {sys.executable} {montador} ~/gros-os && "${{L[@]}}" publicar --sim ~/gros-os/dist ;;
      *) "${{L[@]}}" publicar "$@" ;;
    esac ;;
esac''')
    falso("sudo", 'export E_ROOT=1; while [ "$1" = -S ] || [ "$1" = -p ]; do [ "$1" = -p ] && shift; shift; done; [ "$1" != env ] || shift 2; exec "$@"')
    nova = '''v=$(sed -n '/^Package: gros-core$/,/^$/s/^Version: //p' "$PC/usr/share/gros/apt-local/dists/resolute/main/binary-amd64/Packages" | head -1)'''
    falso("apt", f'{nova}; [ "$v" = "$(cat "$PC/instalada")" ] || echo "gros-core/resolute $v all [upgradable]"')
    falso("apt-get", f'''[ "$1" = upgrade ] || exit 0
{nova}; echo "$v" > "$PC/instalada"
dpkg-deb --fsys-tarfile "$PC/usr/share/gros/apt-local/pool/main/g/gros-core/gros-core_${{v}}_all.deb" | tar -xO ./arquivo > "{prova}"''')
    falso("dpkg-query", 'cat "$PC/instalada"')
    falso("lsblk", f'case "$*" in -dnbo*) echo "sda 9 disk"; echo "sdc {T.TAMANHO_MB * 1024 * 1024} disk";; *"NAME /dev/sdc") echo sdc;; esac')
    for root in ("mkfs.ext4", "udevadm", "umount"):
        falso(root, '[ -n "$E_ROOT" ]')
    # na serial não há assento, e o polkit nega a rede a quem não é root
    falso("nmcli", f'[ -n "$E_ROOT" ] && [ "$*" = "networking off" ] && touch "{tmp_path}/sem-rede"')
    falso("getent", f'[ ! -e "{tmp_path}/sem-rede" ]')
    for pc in pcs.values():
        (pc.raiz / "instalada").write_text("0.1.0\n")

    class RoteiroFalso(T.Roteiro):
        def __init__(self, titulo, nome):
            super().__init__(titulo, nome)
            prova.unlink(missing_ok=True)                          # a outra máquina
            feitos.append(self)

        def sh(self, comando, tempo=120):
            env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(casa), "PC": str(pcs[self.nome].raiz)}
            r = subprocess.run(["bash", "-c", comando], env=env, cwd=casa, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return r.returncode, r.stdout
    feitos = []
    monkeypatch.setattr(T, "Roteiro", RoteiroFalso)
    monkeypatch.setattr(T, "AJUSTE", str(prova))
    falso("git", f'''mkdir -p "$HOME/gros-os/packages/gros-core/raiz{prova.parent}" 2>/dev/null
[ "$1" != clone ] || rm -rf "$HOME/gros-os"
{shutil.which("git")} "$@" || exit
mkdir -p "$HOME/gros-os/packages/gros-core/raiz{prova.parent}"''')
    ok = T.rodar(argparse.Namespace(primeira="ata", segunda="atb", codigo=str(codigo), ramo="main", prova=str(prova)))
    ruins = [(d, s) for r in feitos for d, _, passou, s in r.checagens if not passou]
    assert ruins == [] and ok and [len(r.checagens) > 10 for r in feitos] == [True, True]
    assert pcs["atb"].versoes("gros-core") == ["0.1.0"]            # o último passo desfaz
    presos = [a[a.index("--medium") + 1] for a in pedidos if a[0] == "storageattach"]
    vdi = str(tmp_path / "lab/vms/gros-lab-ata/pendrive.vdi")
    assert presos == [vdi, "none", vdi, "none"]                    # só arquivo do laboratório, nunca disco real
