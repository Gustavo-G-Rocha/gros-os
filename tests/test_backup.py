"""gros backup (ADR 0044): copiar, versionar, conferir e restaurar a pasta pessoal.

O motor (_backuplib) roda aqui dentro, com pastas de verdade. A CLI roda como programa, com findmnt, lsblk, systemctl
e notify-send falsos na frente do PATH: "ligar o disco" é escrever a montagem num JSON. A nuvem é um rclone de verdade
com um remoto que aponta para uma pasta local. O findmnt de verdade, com discos em arquivo, é o tests/backup-disco.sh.
"""
import hashlib
import importlib.util
import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"
CORE = RAIZ / "packages" / "gros-core" / "raiz"
DADOS = CORE / "usr" / "share" / "gros" / "backup"
LINUX = sys.platform.startswith("linux")
so_linux = pytest.mark.skipif(not LINUX, reason="precisa de Linux")
com_rclone = pytest.mark.skipif(not LINUX or not shutil.which("rclone"), reason="precisa do rclone")


def carregar(nome):
    spec = importlib.util.spec_from_file_location(f"teste_{nome}", RAIZ / "tools" / "gros" / "cli" / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = carregar("backup")
L = B.lib()
NADA = L.Regras([])


def escrever(raiz, arquivos):
    for p, conteudo in arquivos.items():
        f = Path(raiz, p)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(conteudo if isinstance(conteudo, bytes) else conteudo.encode())


def foto(raiz):
    """{caminho: sha256 ou alvo do atalho ou None para pasta} do que há numa pasta."""
    out = {}
    for f in Path(raiz).rglob("*"):
        r = f.relative_to(raiz).as_posix()
        out[r] = "-> " + os.readlink(f) if f.is_symlink() else None if f.is_dir() else hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def devolver(destino, ident, para):
    entradas = L.ler_indice(destino.abrir_indice(ident))[1]
    para.mkdir(parents=True)
    _, falhas = L.restaurar(destino, ident, entradas, str(para))
    assert falhas == {}
    return foto(para)


@pytest.fixture(autouse=True)
def sem_sync(monkeypatch):
    """O os.sync descarrega o disco da máquina inteira: na forja, isso é esperar pelos outros agentes."""
    monkeypatch.setattr(os, "sync", lambda: None, raising=False)


@pytest.fixture
def casa(tmp_path):
    c = tmp_path / "casa"
    escrever(c, {"notas.txt": "um", "projetos/robo/main.py": "print(1)", "projetos/robo/vazio": "", "Fotos/a b.jpg": os.urandom(5000)})
    return c


@pytest.fixture
def disco(tmp_path):
    return L.Disco(str(tmp_path / "hd" / "copia"))


# ------------------------------------------------------------------ motor: copiar, mudar, apagar, restaurar

def test_copia_muda_apaga_e_cada_versao_volta_com_o_mesmo_sha256(casa, disco, tmp_path):
    (casa / "pasta vazia").mkdir()
    fotos = {}
    r = L.copiar(disco, str(casa), NADA)
    assert (r["nova"], r["copiados"], r["falhas"]) == (True, 4, {})
    fotos[r["id"]] = foto(casa)

    escrever(casa, {"notas.txt": "dois", "projetos/novo.txt": "x"})
    (casa / "Fotos" / "a b.jpg").unlink()
    r = L.copiar(disco, str(casa), NADA)
    assert (r["copiados"], r["tirados"]) == (2, 1)
    fotos[r["id"]] = foto(casa)

    shutil.rmtree(casa / "projetos" / "robo")
    escrever(casa, {"projetos/robo": "agora é um arquivo", "novo.txt/dentro": "agora é pasta"})
    r = L.copiar(disco, str(casa), NADA)
    fotos[r["id"]] = foto(casa)

    assert disco.indices() == sorted(fotos) and len(fotos) == 3
    for i, (ident, esperado) in enumerate(fotos.items()):
        assert devolver(disco, ident, tmp_path / f"volta{i}") == esperado
    # e sem o GROS: atual/ é a pasta pessoal, em arquivos comuns
    assert (Path(disco.base) / "atual" / "notas.txt").read_text() == "dois"


def test_nada_mudou_nao_cria_versao(casa, disco):
    primeira = L.copiar(disco, str(casa), NADA)
    r = L.copiar(disco, str(casa), NADA)
    assert (r["nova"], r["id"], r["copiados"]) == (False, primeira["id"], 0)
    assert disco.indices() == [primeira["id"]]


class Queda(Exception):
    pass


@pytest.mark.parametrize("semente", range(6))
def test_historia_ao_acaso_com_quedas_no_meio(semente, tmp_path):
    """Mexe na pasta ao acaso, derruba a cópia no meio várias vezes, e toda versão que terminou volta idêntica."""
    sorte = random.Random(semente)
    casa, disco, fotos = tmp_path / "casa", L.Disco(str(tmp_path / "hd")), {}
    casa.mkdir()
    nomes = [f"{a}{b}" for a in ("", "a/", "a/b/", "c/") for b in ("x", "y", "z")]
    for _ in range(14):
        for _ in range(sorte.randint(1, 5)):
            f = casa / sorte.choice(nomes)
            if sorte.random() < 0.3:
                f.unlink(missing_ok=True)
            else:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(sorte.randbytes(sorte.choice((3, 3, 40))))      # mesmo tamanho muitas vezes, de propósito
        if sorte.random() < 0.5:
            faltam = [sorte.randint(1, 12)]

            def parar():
                faltam[0] -= 1
                if faltam[0] <= 0:
                    raise Queda
            try:
                r = L.copiar(disco, str(casa), NADA, parar=parar)
            except Queda:
                continue
        else:
            r = L.copiar(disco, str(casa), NADA)
        assert r["falhas"] == {}
        fotos[r["id"]] = foto(casa)
    r = L.copiar(disco, str(casa), NADA)
    fotos[r["id"]] = foto(casa)
    for i, (ident, esperado) in enumerate(fotos.items()):
        assert devolver(disco, ident, tmp_path / f"v{i}") == esperado, ident
    assert L.conferir(disco)["problemas"] == []


def test_queda_nao_deixa_metade_de_arquivo_e_a_proxima_aproveita(casa, disco):
    escrever(casa, {"grande.bin": os.urandom(3 * L.BLOCO)})
    chamadas = [0]

    def parar():
        chamadas[0] += 1
        if chamadas[0] == 6:
            raise Queda
    with pytest.raises(Queda):
        L.copiar(disco, str(casa), NADA, parar=parar)
    for f in (Path(disco.base) / "atual").rglob("*"):
        if f.is_file() and not f.name.startswith(L.TEMPORARIO):
            assert f.read_bytes() == (casa / f.relative_to(Path(disco.base) / "atual")).read_bytes()
    assert disco.indices() == []
    r = L.copiar(disco, str(casa), NADA)
    assert r["arquivos"] == 5 and not list(Path(disco.base).rglob(L.TEMPORARIO + "*"))


def test_arquivo_estragado_no_disco_e_achado_e_refeito(casa, disco, tmp_path):
    a = L.copiar(disco, str(casa), NADA)["id"]
    escrever(casa, {"outro.txt": "x"})
    b = L.copiar(disco, str(casa), NADA)["id"]
    assert L.conferir(disco) == {"conferidos": 5, "so_tamanho": 0, "problemas": [], "refazer": []}
    alvo = Path(disco.base) / "atual" / "Fotos" / "a b.jpg"
    datas = alvo.stat()
    alvo.write_bytes(b"\0" * datas.st_size)                         # mesmo tamanho e data: só o sha256 percebe
    os.utime(alvo, ns=(datas.st_mtime_ns, datas.st_mtime_ns))
    c = L.conferir(disco)
    assert c["refazer"] == ["Fotos/a b.jpg"] and {i for i, _, _ in c["problemas"]} == {a, b}
    _, falhas = L.restaurar(disco, b, L.ler_indice(disco.abrir_indice(b))[1], str(tmp_path / "ruim"))
    assert list(falhas) == ["Fotos/a b.jpg"] and not (tmp_path / "ruim" / "Fotos" / "a b.jpg").exists()
    L.copiar(disco, str(casa), NADA, refazer={"Fotos/a b.jpg"})
    assert L.conferir(disco)["problemas"] == []                      # a versão antiga também voltou a valer


def test_arquivo_que_sumiu_do_disco_e_copiado_de_novo(casa, disco):
    L.copiar(disco, str(casa), NADA)
    (Path(disco.base) / "atual" / "notas.txt").unlink()
    r = L.copiar(disco, str(casa), NADA)
    assert r["copiados"] == 1 and (Path(disco.base) / "atual" / "notas.txt").read_text() == "um"


def test_indice_estragado_nao_impede_a_proxima_copia(casa, disco):
    a = L.copiar(disco, str(casa), NADA)["id"]
    escrever(casa, {"notas.txt": "dois"})
    b = L.copiar(disco, str(casa), NADA)["id"]
    arq = Path(disco.abrir_indice(b))
    arq.write_bytes(arq.read_bytes()[:-20])
    r = L.copiar(disco, str(casa), NADA)
    assert r["estragados"] == [b] and r["nova"] and r["id"] > b
    assert L.ultima_legivel(disco)[0] == r["id"]
    assert L.ler_indice(disco.abrir_indice(a))[1]["notas.txt"]["n"] == 2


def test_sumico_em_massa_para_e_pergunta(casa, disco):
    escrever(casa, {f"muitos/{i}": str(i) for i in range(150)})
    L.copiar(disco, str(casa), NADA)
    shutil.rmtree(casa / "muitos")
    with pytest.raises(L.Problema, match="150 dos 154 arquivos"):
        L.copiar(disco, str(casa), NADA)
    assert (Path(disco.base) / "atual" / "muitos" / "7").exists()
    r = L.copiar(disco, str(casa), NADA, confirma_sumico=lambda s, t: (s, t) == (150, 154))
    assert r["tirados"] == 150


def test_sem_espaco_avisa_antes_de_mexer(casa, disco, monkeypatch):
    monkeypatch.setattr(disco, "livre", lambda: L.RESERVA)
    with pytest.raises(L.Problema, match="falta espaço"):
        L.copiar(disco, str(casa), NADA)
    assert foto(Path(disco.base) / "atual") == {}


def test_aposenta_versoes_velhas_e_as_que_ficam_continuam_inteiras(casa, disco, tmp_path, monkeypatch):
    hoje, fotos = time.time(), {}
    for dias in (200, 120, 50, 10):
        monkeypatch.setattr(L.time, "time", lambda d=dias: hoje - d * 86400)
        escrever(casa, {"notas.txt": f"há {dias} dias", f"de{dias}.txt": "x"})
        r = L.copiar(disco, str(casa), NADA, dias=10**6)
        fotos[r["id"]] = foto(casa)
    ids = list(fotos)
    assert len(disco.versoes()) == 3
    monkeypatch.setattr(L.time, "time", lambda: hoje)
    assert L.aposentar(disco, ids[-1], 90) == 2
    assert disco.indices() == ids[2:] and disco.versoes() == ids[3:]
    for i in ids[2:]:
        assert devolver(disco, i, tmp_path / i) == fotos[i]
    assert L.aposentar(disco, ids[-1], 1) == 1 and disco.indices() == ids[3:]
    assert L.aposentar(disco, ids[-1], 1) == 0                       # a última nunca sai


def test_relogio_que_voltou_nao_baguna_a_ordem():
    ids = ["2030-01-01_000000"]
    assert L.novo_id(ids, agora=0) == "2030-01-01_000001"
    assert L.RE_ID.match(L.novo_id([]))


@pytest.mark.parametrize("ruim", ["../fora", "/etc/x", "a/../../b", "a//b", "./a", ""])
def test_indice_que_tenta_sair_da_pasta_pessoal_e_recusado(tmp_path, ruim):
    for entrada in ({ruim: {"t": "f", "m": 0o644, "ns": 1, "n": 1, "s": "x"}}, {"ok": {"t": "f", "m": 0o644, "ns": 1, "n": 1, "s": "x", "g": ruim}}):
        L.gravar_indice(tmp_path / "i.gz", {"formato": 1}, entrada)
        with pytest.raises(L.Problema, match="caminho suspeito"):
            L.ler_indice(tmp_path / "i.gz")


@so_linux
def test_permissao_atalho_e_nome_estranho_voltam(tmp_path):
    casa, disco = tmp_path / "casa", L.Disco(str(tmp_path / "hd"))
    escrever(casa, {"segredo": "x", "roda.sh": "#!/bin/sh", "quebra\nlinha": "y", "privada/z": "z"})
    os.chmod(casa / "segredo", 0o600)
    os.chmod(casa / "roda.sh", 0o755)
    os.chmod(casa / "privada", 0o500)
    os.symlink("roda.sh", casa / "atalho")
    os.symlink("/nao/existe", casa / "pendurado")
    Path(os.fsdecode(os.fsencode(casa) + b"/n\xe3o-utf8")).write_text("latin1")
    antes = {p: os.lstat(casa / p) for p in ("segredo", "roda.sh", "privada")}
    try:
        r = L.copiar(disco, str(casa), NADA)
        assert devolver(disco, r["id"], tmp_path / "volta") == foto(casa)
        for p, st in antes.items():
            v = os.lstat(tmp_path / "volta" / p)
            assert stat.S_IMODE(v.st_mode) == stat.S_IMODE(st.st_mode)
            assert stat.S_ISDIR(st.st_mode) or v.st_mtime_ns == st.st_mtime_ns
        assert stat.S_IMODE(os.stat(disco.base).st_mode) == 0o700     # outro usuário da máquina não lê a cópia
    finally:
        os.chmod(casa / "privada", 0o700)
        if (tmp_path / "volta" / "privada").exists():
            os.chmod(tmp_path / "volta" / "privada", 0o700)


@so_linux
def test_disco_do_windows_guarda_e_devolve_nome_que_ele_nao_aceita(tmp_path):
    """exFAT e NTFS não aceitam : * ? e juntam Leia.txt com leia.txt; o índice guarda o nome certo."""
    casa, disco = tmp_path / "casa", L.Disco(str(tmp_path / "hd"), "exfat")
    escrever(casa, {"12:30.txt": "a", "LEIA.txt": "maiúsculo", "leia.txt": "minúsculo", "fim. ": "b", "aux.c": "c", "normal/x": "d"})
    r = L.copiar(disco, str(casa), NADA)
    guardados = [f.relative_to(Path(disco.base) / "atual").as_posix() for f in (Path(disco.base) / "atual").rglob("*") if f.is_file()]
    assert len(guardados) == 6 and len({g.casefold() for g in guardados}) == 6
    assert not any(re.search(r'[<>:"\\|?*]|[. ](/|$)|^aux\.', g) for g in guardados)
    antes = foto(casa)
    escrever(casa, {"12:30.txt": "mudou", "leia.txt": "mudou também"})
    r2 = L.copiar(disco, str(casa), NADA)
    assert r2["copiados"] == 2
    assert devolver(disco, r["id"], tmp_path / "v1") == antes
    assert devolver(disco, r2["id"], tmp_path / "v2") == foto(casa)


@so_linux
@pytest.mark.skipif(LINUX and os.geteuid() == 0, reason="root lê tudo")
def test_o_que_nao_abre_hoje_nao_e_tratado_como_apagado(casa, disco):
    L.copiar(disco, str(casa), NADA)
    os.chmod(casa / "projetos", 0)
    os.chmod(casa / "notas.txt", 0)
    os.utime(casa / "notas.txt")
    try:
        r = L.copiar(disco, str(casa), NADA)
    finally:
        os.chmod(casa / "projetos", 0o755)
    assert r["falhas"] == {"projetos": "sem permissão", "notas.txt": "sem permissão"} and r["tirados"] == 0
    entradas = L.ultima_legivel(disco)[1]
    assert {"projetos/robo/main.py", "notas.txt"} <= set(entradas)
    assert L.conferir(disco)["problemas"] == []


@so_linux
def test_restaurar_nao_grava_atraves_de_um_atalho(casa, disco, tmp_path):
    ident = L.copiar(disco, str(casa), NADA)["id"]
    fora = tmp_path / "fora"
    fora.mkdir()
    shutil.rmtree(casa / "projetos")
    os.symlink(fora, casa / "projetos")
    pedido = L.recorte(L.ler_indice(disco.abrir_indice(ident))[1], "projetos")
    _, falhas = L.restaurar(disco, ident, pedido, str(casa))
    assert "projetos/robo/main.py" in falhas and list(fora.rglob("main.py")) == []


# ------------------------------------------------------------------ o que fica de fora

FORA_SEMPRE = {".cache/x": "", "proj/node_modules/a/index.js": "", "proj/venv/pyvenv.cfg": "", "proj/venv/lib/x.py": "",
               "ws/build/COLCON_IGNORE": "", "ws/build/pkg/a.o": "", "ws/install/COLCON_IGNORE": "", "c/build-x/CMakeCache.txt": "",
               "rust/target/CACHEDIR.TAG": "", "rust/target/debug/x": "", "proj/__pycache__/a.pyc": "", "bags/rosbag2_2026/a.db3": "",
               "bags/x.mcap": "", "VMs/disco.vdi": "", ".local/share/Trash/files/x": "", ".config/Code/Cache/x": "",
               ".var/app/org.x.Y/cache/z": "", "snap/firefox/x": ""}
DENTRO_SEMPRE = {"ws/src/pkg/main.cpp": "", "ws/src/ignorado/COLCON_IGNORE": "", "ws/src/ignorado/main.cpp": "", "build/meu.txt": "",
                 "log/diario.txt": "", "target/plano.txt": "", "proj/snap/snapcraft.yaml": "", "Documentos/tese.pdf": "",
                 ".config/Code/User/settings.json": "", "dados/medidas.db3": "", "ubuntu.iso": ""}
SEGREDOS = {".ssh/config": "", "backup/.ssh/id_ed25519": "", ".gnupg/x": "", "proj/.env": "", "proj/.env.production": "", "proj/.ENV": "",
            ".mozilla/firefox/p/logins.json": "", ".config/google-chrome/Default/Login Data": "", "chaves/servidor.pem": "",
            "nuvem/credentials.json": "", ".local/share/keyrings/login.keyring": "", ".bash_history": "", ".config/rclone/rclone.conf": "",
            ".var/app/org.mozilla.firefox/data/x": "", "senhas.KDBX": ""}


@pytest.fixture
def na_casa(tmp_path, monkeypatch):
    c = tmp_path / "home" / "ana"
    c.mkdir(parents=True)
    for v in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(v, str(c))
    for v in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.delenv(v, raising=False)
    return c


def copiados(raiz, regras):
    return {p for p, e in L.varrer(str(raiz), regras)[0].items() if e["t"] == "f"}


def test_exclusoes_do_pacote(na_casa):
    escrever(na_casa, {**FORA_SEMPRE, **DENTRO_SEMPRE, **{k: v for k, v in SEGREDOS.items() if k != "proj/.ENV"}})
    no_disco = copiados(na_casa, B.regras("disco"))
    assert no_disco & set(FORA_SEMPRE) == set()
    assert set(DENTRO_SEMPRE) <= no_disco
    assert ".ssh/config" in no_disco and "proj/.env" in no_disco        # no disco do dono, as chaves dele vão


@pytest.mark.parametrize("segredo", sorted(SEGREDOS))
def test_segredo_nao_vai_para_a_nuvem(na_casa, segredo):
    escrever(na_casa, {segredo: "x", **DENTRO_SEMPRE})
    assert copiados(na_casa, B.regras("nuvem")) == set(DENTRO_SEMPRE)


def test_tudo_que_o_portao_chama_de_segredo_fica_fora_da_nuvem(na_casa):
    """A lista do classificador e a do backup não podem se afastar."""
    sys.path.insert(0, str(RAIZ / "agent"))
    import classificar as C
    nomes = [s if os.path.basename(s).startswith(".") and "." in s[1:] else s for s in C.SEGREDOS_HOME]
    for s in nomes:
        escrever(na_casa, {s + "/dentro": "x"})                           # pasta: tudo dentro dela fica de fora
    for s in ("id_rsa", "a.pem", "b.key", "c.p12", "d.pfx", "e.kdbx", "f.keystore", "g.jks", "secring.gpg", "credentials.json",
              ".credentials.json", "token.json", ".env.local"):
        assert C.RE_CHAVE.match(s) or C.RE_ENV.match(s)
        escrever(na_casa / "w", {s: "x"})
    assert copiados(na_casa, B.regras("nuvem")) == set()


def test_usuario_acrescenta_e_cancela_regra_mas_nao_as_de_segredo(na_casa):
    escrever(na_casa, {".config/gros/backup-excluir.txt": "# minhas\nVideos/\n*.iso\n!node_modules/\n!.ssh/\n!*.pem\n",
                       "Videos/x.mp4": "", "a.iso": "", "p/node_modules/x.js": "", ".ssh/id": "", "a.pem": ""})
    assert copiados(na_casa, B.regras("disco")) == {".config/gros/backup-excluir.txt", "p/node_modules/x.js", ".ssh/id", "a.pem"}
    assert copiados(na_casa, B.regras("nuvem")) == {".config/gros/backup-excluir.txt", "p/node_modules/x.js"}


def test_sem_as_listas_do_pacote_nao_ha_copia(na_casa, monkeypatch, tmp_path):
    monkeypatch.setattr(B, "pasta_dados", lambda: str(tmp_path / "nada"))
    with pytest.raises(L.Problema, match="Reinstale o gros-core"):
        B.regras("nuvem")


def test_ponto_de_montagem_dentro_da_pasta_pessoal_nao_entra(na_casa):
    escrever(na_casa, {"a": "", "servidor/enorme": ""})
    entradas, _ = L.varrer(str(na_casa), NADA, pular={os.path.join(str(na_casa), "servidor")})
    assert set(entradas) == {"a"}


# ------------------------------------------------------------------ CLI, com disco "ligado" por JSON

class Maquina:
    """A CLI de verdade com os comandos do sistema trocados."""

    def __init__(self, tmp, casa, monkeypatch):
        self.tmp, self.casa, self.bin = tmp, casa, tmp / "bin"
        self.bin.mkdir()
        self.montadas = tmp / "montagens.json"
        self.falso("findmnt", f'cat "{self.montadas}"')
        self.falso("lsblk", 'for u; do :; done; case "$u" in *sda*) echo sda disk;; *) echo sdb disk;; esac')
        self.falso("systemctl", f'''echo "$@" >> "{tmp}/systemctl.log"
case "$*" in
  *enable*--now*|*disable*--now*) case "$*" in *disable*) rm -f "{tmp}/timer";; *) : > "{tmp}/timer";; esac ;;
  *is-enabled*) [ -e "{tmp}/timer" ] && echo enabled || {{ echo disabled; exit 1; }} ;;
esac''')
        self.falso("notify-send", f'printf "%s|" "$@" >> "{tmp}/avisos.log"; echo >> "{tmp}/avisos.log"')
        self.env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "GROS_RUN": str(tmp / "run"), "PYTHONDONTWRITEBYTECODE": "1",
                    "GROS_ETC": str(tmp / "etc"), "LC_ALL": "C.UTF-8"}
        self.env.pop("SUDO_USER", None)
        self.hd = tmp / "media" / "HD"
        self.ligar_disco()

    def falso(self, nome, corpo):
        f = self.bin / nome
        f.write_text("#!/bin/sh\n" + corpo + "\n")
        f.chmod(0o755)

    def ligar_disco(self, onde=None, **extra):
        onde = onde or self.hd
        onde.mkdir(parents=True, exist_ok=True)
        sistema = {"target": "/", "source": "/dev/sda2[/@]", "fstype": "btrfs", "uuid": "SISTEMA", "label": None, "fsroot": "/@", "options": "rw"}
        hd = {"target": str(onde), "source": "/dev/sdb1", "fstype": "ext4", "uuid": "HD-UUID", "label": "Meu HD", "fsroot": "/", "options": "rw", **extra}
        self.montadas.write_text(json.dumps({"filesystems": [sistema, hd]}))

    def tirar_disco(self):
        self.montadas.write_text(json.dumps({"filesystems": json.loads(self.montadas.read_text())["filesystems"][:1]}))

    def gros(self, *args, codigo=0, entrada=None):
        """Roda `gros backup …`; com `entrada`, num pseudo-terminal, como o dono faria."""
        cmd = [sys.executable, str(GROS), "backup", *args]
        if entrada is None:
            r = subprocess.run(cmd, env=self.env, cwd=self.casa, text=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=120)
            saida, cod = r.stdout, r.returncode
        else:
            import pty
            mestre, escravo = pty.openpty()
            p = subprocess.Popen(cmd, env=self.env, cwd=self.casa, stdin=escravo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            os.close(escravo)
            os.write(mestre, (entrada + "\n").encode())
            saida, _ = p.communicate(timeout=120)
            os.close(mestre)
            cod = p.returncode
        assert "Traceback" not in saida, saida
        assert cod == codigo, saida
        return saida

    def estado(self, **mudar):
        f = self.casa / ".local/state/gros/backup/estado.json"
        e = json.loads(f.read_text())
        if mudar:
            f.write_text(json.dumps({**e, **mudar}))
        return e

    def registro(self, nome):
        f = self.tmp / f"{nome}.log"
        return f.read_text().splitlines() if f.exists() else []


@pytest.fixture
def maq(tmp_path, na_casa, monkeypatch):
    escrever(na_casa, {"Documentos/tese.txt": "versão 1", "Documentos/fig.svg": "<svg/>", "notas.txt": "n"})
    return Maquina(tmp_path, na_casa, monkeypatch)


@so_linux
def test_cli_disco_do_comeco_ao_fim(maq):
    doc = maq.casa / "Documentos"
    s = maq.gros("configurar", "disco", str(maq.hd))
    assert 'disco externo "Meu HD"' in s and "não é cifrada" in s
    assert "pronto: versão de" in maq.gros("agora")
    assert "nada mudou" in maq.gros("agora")
    dia1 = maq.gros("restaurar").split()[0]
    (doc / "tese.txt").write_text("versão 2, pior")
    (doc / "fig.svg").unlink()
    maq.gros("agora")
    s = maq.gros("status")
    assert "ligado" in s and "2 versão(ões)" in s and "ainda não conferida" in s
    assert "inteira: sim, 5 arquivos relidos" in maq.gros("status", "--conferir")

    # apagado: sem dizer o dia, volta da última versão que o tinha, sem perguntar nada (não há o que sobrescrever)
    maq.gros("restaurar", "Documentos/fig.svg")
    assert (doc / "fig.svg").read_text() == "<svg/>"

    # mudado: sem terminal, não sobrescreve; ao lado, sim; num terminal, pergunta
    s = maq.gros("restaurar", "~/Documentos/tese.txt", dia1, codigo=1)
    assert "não sobrescrevo sem perguntar" in s and (doc / "tese.txt").read_text() == "versão 2, pior"
    maq.gros("restaurar", str(doc), dia1, "--ao-lado")
    (lado,) = maq.casa.glob("Documentos (cópia de *")
    assert (lado / "tese.txt").read_text() == "versão 1" and (doc / "tese.txt").read_text() == "versão 2, pior"
    assert "cancelado" in maq.gros("restaurar", "Documentos", dia1, codigo=1, entrada="")
    maq.gros("restaurar", "Documentos/tese.txt", dia1, entrada="l")
    (arq,) = doc.glob("tese (cópia de *).txt")
    assert arq.read_text() == "versão 1" and (doc / "tese.txt").read_text() == "versão 2, pior"
    maq.gros("restaurar", "Documentos", dia1, entrada="s")
    assert (doc / "tese.txt").read_text() == "versão 1"


@so_linux
def test_cli_pedido_errado_diz_o_que_fazer(maq):
    assert "nenhum backup configurado" in maq.gros("agora", codigo=1)
    assert "backup: nenhum" in maq.gros("status")
    assert "backup: nenhum" in maq.gros()
    maq.gros("configurar", "disco", str(maq.hd))
    assert "ainda não há nenhuma cópia" in maq.gros("restaurar", codigo=1)
    maq.gros("agora")
    assert "fora da sua pasta pessoal" in maq.gros("restaurar", "/etc/hosts", codigo=1)
    assert "não está em nenhuma versão" in maq.gros("restaurar", "naotem", codigo=1)
    assert "não há versão até 2001-01-01" in maq.gros("restaurar", "notas.txt", "2001-01-01", codigo=1)
    assert "não entendi o dia" in maq.gros("restaurar", "notas.txt", "ontem", codigo=1)


@so_linux
def test_disco_e_reconhecido_pelo_uuid_e_ausente_nao_da_erro_feio(maq, tmp_path):
    maq.gros("configurar", "disco", str(maq.hd / "."))
    maq.gros("agora")
    maq.tirar_disco()
    s = maq.gros("agora", codigo=1)
    assert s.strip().splitlines()[-1] == 'gros: o disco de backup "Meu HD" não está ligado.'
    assert "não está ligado" in maq.gros("status") and "última cópia" in maq.gros("status")
    assert "não está ligado" in maq.gros("restaurar", "notas.txt", codigo=1)
    # voltou, montado noutro caminho: é o mesmo disco
    novo = tmp_path / "media" / "HD1"
    maq.hd.rename(novo)
    maq.ligar_disco(novo)
    (maq.casa / "notas.txt").write_text("mudou")
    assert "1 arquivos copiados" in maq.gros("agora")
    assert not maq.hd.exists()                                       # nada foi escrito no caminho antigo
    # outro disco no mesmo lugar do antigo não recebe nada
    maq.ligar_disco(maq.hd, uuid="OUTRO")
    assert "não está ligado" in maq.gros("agora", codigo=1) and list(maq.hd.iterdir()) == []
    maq.ligar_disco(novo, options="ro,nosuid")
    assert "só para leitura" in maq.gros("agora", codigo=1)


@so_linux
@pytest.mark.parametrize("extra,frase", [({"uuid": "SISTEMA"}, "mesmo disco da sua pasta pessoal"), ({"uuid": None}, "sem UUID"),
                                         ({"options": "ro"}, "só para leitura")])
def test_configurar_recusa_o_que_nao_serve(maq, extra, frase):
    maq.ligar_disco(**extra)
    assert frase in maq.gros("configurar", "disco", str(maq.hd), codigo=1)
    assert "nenhum" in maq.gros("configurar")


@so_linux
def test_configurar_avisa_mesmo_disco_fisico_e_formato(maq):
    maq.ligar_disco(source="/dev/sda5", fstype="exfat")
    s = maq.gros("configurar", "disco", str(maq.hd))
    assert "mesmo disco físico" in s and "formatado para o Windows" in s
    assert "mesmo disco da sua pasta pessoal" in maq.gros("configurar", "disco", str(maq.casa), codigo=1)


@so_linux
def test_assistente_so_precisa_do_ligar(maq):
    """O gros-boas-vindas grava modo e destino e chama `gros backup ligar`: ele reconhece o disco e liga o timer."""
    escrever(maq.casa, {".config/gros/preferencias.conf": f"[tema]\nmodo = claro\n[backup]\nmodo = disco\ndestino = {maq.hd}\n"})
    assert "ligado: uma cópia por dia" in maq.gros("ligar")
    prefs = (maq.casa / ".config/gros/preferencias.conf").read_text()
    assert "uuid = HD-UUID" in prefs and "modo = claro" in prefs
    assert "--user enable --now gros-backup.timer" in maq.registro("systemctl")
    maq.tirar_disco()
    maq.gros("ligar")                                               # já conhecido: pode estar desligado
    maq.gros("desligar")
    assert "sozinho: desligado" in maq.gros("status")
    # destino que não serve: não liga nada
    escrever(maq.casa, {".config/gros/preferencias.conf": f"[backup]\nmodo = disco\ndestino = {maq.casa}\n"})
    assert "mesmo disco" in maq.gros("ligar", codigo=1) and not (maq.tmp / "timer").exists()


@so_linux
def test_sozinho_uma_por_dia_e_aviso_so_depois_de_dias(maq):
    assert maq.gros("agora", "--sozinho") == ""                     # nada configurado: silêncio
    maq.gros("configurar", "disco", str(maq.hd))
    assert "cópia feita" in maq.gros("agora", "--sozinho")
    assert maq.estado()["conferida"]["problemas"] == 0              # a primeira vez já confere tudo
    (maq.casa / "notas.txt").write_text("mudou")
    assert maq.gros("agora", "--sozinho") == ""                     # a de hoje já foi
    maq.estado(ultima_ok=time.time() - 86400)
    maq.tirar_disco()
    maq.gros("agora", "--sozinho")
    assert maq.registro("avisos") == []                             # um dia sem o disco é normal
    maq.estado(ultima_ok=time.time() - 5 * 86400)
    maq.gros("agora", "--sozinho")
    maq.gros("agora", "--sozinho")
    (aviso,) = maq.registro("avisos")
    assert "Faz 5 dias sem cópia" in aviso and 'o disco de backup "Meu HD" não está ligado' in aviso
    maq.ligar_disco()
    assert "1 arquivos" in maq.gros("agora", "--sozinho")


@so_linux
def test_sozinho_que_falha_avisa_e_sai_com_erro(maq):
    maq.gros("configurar", "disco", str(maq.hd))
    maq.ligar_disco(options="ro")
    maq.gros("agora", "--sozinho", codigo=1)
    assert "A cópia dos seus arquivos falhou" in maq.registro("avisos")[0]
    assert "último erro: o disco de backup" in maq.gros("status")


@so_linux
def test_sozinho_para_no_meio_quando_o_modo_ros_liga_ou_sai_da_tomada(na_casa, tmp_path, monkeypatch):
    escrever(tmp_path, {"run/modo": "ros uid=0\n", "power/AC/type": "Mains\n", "power/AC/online": "0\n", "power/BAT0/type": "Battery\n"})
    monkeypatch.setenv("GROS_RUN", str(tmp_path / "run"))
    relogio = [0.0]
    monkeypatch.setattr(B.time, "monotonic", lambda: relogio[0])
    monkeypatch.setattr(B, "ENERGIA", str(tmp_path / "nada"))
    parar = B.vigia(True)
    parar()
    relogio[0] = 16
    with pytest.raises(L.Interrompida, match="Modo ROS"):
        parar()
    (tmp_path / "run" / "modo").write_text("normal\n")
    monkeypatch.setattr(B, "ENERGIA", str(tmp_path / "power"))
    relogio[0] = 32
    with pytest.raises(L.Interrompida, match="tomada"):
        parar()
    B.vigia(False)()                                                # pedido do dono não para


@so_linux
def test_copia_sai_do_snapshot_do_home_quando_existe(tmp_path, monkeypatch):
    conf, snaps, log = tmp_path / "home.conf", tmp_path / "snaps", tmp_path / "snapper.log"
    monkeypatch.setattr(B, "casa", lambda: "/home/ana")
    monkeypatch.setattr(B, "SNAPPER_HOME", str(conf))
    monkeypatch.setattr(B, "SNAPSHOTS_HOME", str(snaps))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "snapper").write_text(f'#!/bin/sh\necho "$@" > "{log}"\necho 7\n')
    (tmp_path / "bin" / "snapper").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    assert B.origem_da_copia() == ("/home/ana", "viva") and not log.exists()
    conf.write_text("")
    assert B.origem_da_copia() == ("/home/ana", "viva")              # o snapshot nasceu, mas não dá para lê-lo
    (snaps / "7" / "snapshot" / "ana").mkdir(parents=True)
    assert B.origem_da_copia() == (str(snaps / "7" / "snapshot" / "ana"), "snapshot")
    assert "-c home create" in log.read_text() and "delete" not in log.read_text()


@so_linux
def test_como_root_recusa(monkeypatch, capsys):
    import argparse
    import types
    ap = argparse.ArgumentParser()

    def erro(msg, codigo=1):
        print(msg)
        sys.exit(codigo)
    gros = types.ModuleType("gros_falso")
    gros.erro = erro
    B.registrar(ap.add_subparsers(), gros)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    a = ap.parse_args(["backup", "agora"])
    with pytest.raises(SystemExit):
        a.f(a)
    assert "sem sudo" in capsys.readouterr().out
    assert gros.CHECAGENS_EXTRAS == [B.checagem_backup]


# ------------------------------------------------------------------ doctor

def test_linha_do_doctor(na_casa, monkeypatch):
    monkeypatch.setattr(B, "timer_ligado", lambda: True)

    def linha():
        ((estado, titulo, texto),) = B.checagem_backup()
        assert titulo == "backup"
        return estado, texto
    assert linha()[0] == "info" and not (na_casa / ".local").exists()     # o doctor não cria nada
    B.gravar_config({"modo": "disco", "destino": "/m/HD", "vinculo": "/m/HD", "uuid": "U", "pasta": ".", "rotulo": "HD"})
    assert linha()[0] == "aviso" and "nenhuma cópia ainda" in linha()[1]
    base = {**B.estado_de(B.ler_config()), "ultima_ok": time.time() - 3600}
    B.gravar_estado(base)
    assert linha()[0] == "ok" and 'disco externo "HD"' in linha()[1]
    B.gravar_estado({**base, "ultima_ok": time.time() - 4 * 86400})
    assert linha()[0] == "aviso" and "há 4 dias" in linha()[1]
    monkeypatch.setattr(B, "timer_ligado", lambda: False)
    assert linha()[0] == "ok"                                             # copia à mão: mais folga
    B.gravar_estado({**base, "conferida": {"quando": 1, "problemas": 2}})
    assert linha()[0] == "aviso" and "2 arquivo(s) da cópia com problema" in linha()[1]
    B.gravar_estado({**base, "n_falhas": 3})
    assert linha()[0] == "aviso"
    B.gravar_config({"uuid": "OUTRO"})                                    # trocou de disco: a cópia antiga não conta
    assert "nenhuma cópia ainda" in linha()[1]


# ------------------------------------------------------------------ nuvem: rclone de verdade, remoto local

@pytest.fixture
def nuvem(maq, tmp_path):
    (tmp_path / "nuvem").mkdir()
    conf = tmp_path / "rclone.conf"
    conf.write_text(f"[teste]\ntype = alias\nremote = {tmp_path / 'nuvem'}\n[fora]\ntype = webdav\nurl = http://127.0.0.1:9/\nvendor = other\n")
    maq.env.update(RCLONE_CONFIG=str(conf), RCLONE_LOW_LEVEL_RETRIES="1", RCLONE_RETRIES="1")
    return maq


@com_rclone
def test_nuvem_do_comeco_ao_fim_sem_segredo(nuvem, tmp_path):
    escrever(nuvem.casa, {**{k: "SEGREDO" for k in SEGREDOS}, "node_modules/x": "SEGREDO"})
    s = nuvem.gros("configurar", "nuvem")
    assert "teste:" in s
    assert "não há remoto" in nuvem.gros("configurar", "nuvem", "outro:", codigo=1)
    assert "nenhum backup" in nuvem.gros("agora", codigo=1)
    nuvem.gros("configurar", "nuvem", "teste:")
    nuvem.gros("agora")
    dia1 = nuvem.gros("restaurar").split()[0]
    (base,) = (tmp_path / "nuvem" / "gros-backup").iterdir()
    assert base.name.startswith("ana@") and (base / "LEIA-ME.txt").exists()
    subiu = foto(base / "atual")
    assert "Documentos/tese.txt" in subiu
    for f in (tmp_path / "nuvem").rglob("*"):
        assert not f.is_file() or b"SEGREDO" not in f.read_bytes(), f
    import gzip
    nomes = gzip.open(base / "indice" / f"{dia1}.jsonl.gz", "rt").read()
    assert ".ssh" not in nomes and ".env" not in nomes                 # nem o nome deles

    doc = nuvem.casa / "Documentos"
    (doc / "tese.txt").write_text("versão 2")                          # mesmo tamanho da versão 1
    os.utime(doc / "tese.txt", (1, 1))
    (doc / "fig.svg").unlink()
    assert "1 arquivos copiados" in nuvem.gros("agora") and "nada mudou" in nuvem.gros("agora")
    assert (base / "atual/Documentos/tese.txt").read_text() == "versão 2" and not (base / "atual/Documentos/fig.svg").exists()
    assert "inteira: sim" in nuvem.gros("status", "--conferir")
    shutil.rmtree(nuvem.casa / ".cache")                               # outra máquina: sem os índices guardados
    shutil.rmtree(doc)
    nuvem.gros("restaurar", "Documentos", dia1)
    assert foto(doc) == {p.removeprefix("Documentos/"): s for p, s in subiu.items() if p.startswith("Documentos/")}

    (base / "atual/notas.txt").write_text("X")                         # estragado lá: mesmo tamanho, sha256 diferente
    s = nuvem.gros("status", "--conferir", codigo=1)
    assert "NÃO:" in s and "notas.txt" in s
    nuvem.gros("agora")
    assert (base / "atual/notas.txt").read_text() == "n" and "inteira: sim" in nuvem.gros("status", "--conferir")


@com_rclone
def test_nuvem_fora_do_ar_nao_da_erro_feio(nuvem):
    nuvem.gros("configurar", "nuvem", "fora:")
    assert "a nuvem não respondeu" in nuvem.gros("agora", codigo=1)
    nuvem.gros("agora", "--sozinho")
    assert nuvem.registro("avisos") == []


@com_rclone
def test_nuvem_aposenta_versoes_e_troca_arquivo_por_pasta(casa, tmp_path, monkeypatch):
    (tmp_path / "n").mkdir()
    conf = tmp_path / "rclone.conf"
    conf.write_text(f"[t]\ntype = alias\nremote = {tmp_path / 'n'}\n")
    monkeypatch.setenv("RCLONE_CONFIG", str(conf))
    d, hoje, fotos = L.Nuvem("t:c", str(tmp_path / "cache")), time.time(), {}
    for dias, muda in ((200, {}), (100, {"notas.txt": "2"}), (5, None)):
        monkeypatch.setattr(L.time, "time", lambda x=dias: hoje - x * 86400)
        if muda is None:
            shutil.rmtree(casa / "projetos")
            escrever(casa, {"projetos": "era pasta"})
        else:
            escrever(casa, muda)
        fotos[L.copiar(d, str(casa), NADA, dias=10**6)["id"]] = foto(casa)
    ids = list(fotos)
    assert d.versoes() == ids[1:]
    monkeypatch.setattr(L.time, "time", lambda: hoje)
    assert L.aposentar(d, ids[-1], 90) == 2 and d.indices() == ids[2:] and d.versoes() == []
    assert devolver(d, ids[2], tmp_path / "v") == fotos[ids[2]]


@com_rclone
def test_rclone_com_senha_na_configuracao_falha_em_vez_de_perguntar(nuvem, tmp_path):
    (tmp_path / "rclone.conf").write_text("# Encrypted rclone configuration File\n\nRCLONE_ENCRYPT_V0:\nAAAA\n")
    assert "O GROS não pede essa senha" in nuvem.gros("configurar", "nuvem", codigo=1)


def test_codigo_nao_abre_a_configuracao_do_rclone():
    """Credencial é do dono: o módulo não cita o arquivo dele nem liga a pergunta de senha."""
    for arq in ("backup.py", "_backuplib.py"):
        texto = (RAIZ / "tools" / "gros" / "cli" / arq).read_text(encoding="utf-8")
        assert "rclone.conf" not in texto and "getpass" not in texto and "RCLONE_CONFIG_PASS" not in texto
        assert len(re.findall(r'"rclone", "(?!--ask-password=false)', texto)) == 0


# ------------------------------------------------------------------ pacote

def test_timer_vem_desligado_e_o_servico_respeita_modo_ros_e_bateria():
    unidades = CORE / "usr" / "lib" / "systemd" / "user"
    servico, timer = ((unidades / f"gros-backup.{x}").read_text(encoding="utf-8") for x in ("service", "timer"))
    for linha in ("ConditionACPower=true", "ExecCondition=/usr/bin/gros mode is-not ros",
                  "ExecStart=/usr/bin/gros backup agora --sozinho", "Nice=19", "IOSchedulingClass=idle"):
        assert linha in servico.splitlines()
    assert "WantedBy=timers.target" in timer
    ligados = [p for raiz in (RAIZ / "packages").glob("*/raiz") for p in raiz.rglob("*.wants/gros-backup*")]
    assert ligados == []
    for arq in (RAIZ / "packages").glob("*/*"):
        if arq.is_file():
            assert "gros-backup" not in arq.read_text(encoding="utf-8", errors="replace"), arq
    assert {p.name for p in DADOS.iterdir()} == {"excluir.txt", "excluir-nuvem.txt", "LEIA-ME.txt"}


# ------------------------------------------------------------------ roteiro da VM (lab/vbox/testar-backup.py)

@so_linux
def test_roteiro_da_vm_com_comandos_falsos(maq, monkeypatch, tmp_path):
    """Os comandos do roteiro rodam aqui no bash, com o gros de verdade; falsos são só o VirtualBox, o sudo e o systemd."""
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(RAIZ / "lab" / "vbox"))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("testar_backup", RAIZ / "lab" / "vbox" / "testar-backup.py")
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    monkeypatch.setattr(T, "MONTAR", T.MONTAR.replace(T.MONTAGEM, str(maq.hd)))
    monkeypatch.setattr(T, "MONTAGEM", str(maq.hd))
    pedidos = []
    monkeypatch.setattr(T, "vb", lambda *a, checar=True: pedidos.append(a) or "")
    monkeypatch.setattr(T, "vm", lambda *a, checar=True, tempo=None: subprocess.CompletedProcess(a, 0, "poweroff\n", ""))

    com_disco, sem_disco = tmp_path / "com.json", tmp_path / "sem.json"
    com_disco.write_text(maq.montadas.read_text())
    maq.tirar_disco()
    sem_disco.write_text(maq.montadas.read_text())
    guardado = tmp_path / "conteudo-do-disco"
    guardado.mkdir()
    maq.hd.rmdir()                                                    # o disco aparece quando é montado
    maq.falso("gros", f'exec "{sys.executable}" "{GROS}" "$@"')
    maq.falso("sudo", f'''case "$1 $2" in
  "mount LABEL=BACKUP") cp "{com_disco}" "{maq.montadas}"; mv "{guardado}" "{maq.hd}" ;;
  umount*) cp "{sem_disco}" "{maq.montadas}"; mv "{maq.hd}" "{guardado}" ;;
esac''')
    maq.falso("lsblk", f'case "$*" in -dnbo*) echo "sda 9 disk"; echo "sdc {T.TAMANHO_MB * 1024 * 1024} disk";; *"NAME /dev/sdc") echo sdc;; esac')
    maq.falso("systemctl", f'''shift
case "$*" in
  "enable --now gros-backup.timer") : > "{tmp_path}/timer" ;;
  "disable --now gros-backup.timer") rm "{tmp_path}/timer" ;;
  "is-active gros-backup.timer") [ -e "{tmp_path}/timer" ] ;;
  "is-enabled gros-backup.timer") [ -e "{tmp_path}/timer" ] && echo enabled ;;
  "start gros-backup.service") if gros mode is-not ros; then gros backup agora --sozinho; echo success > "{tmp_path}/resultado"
                               else echo exec-condition > "{tmp_path}/resultado"; fi ;;
  "show -p Result --value gros-backup.service") cat "{tmp_path}/resultado" ;;
esac''')
    env = {**maq.env, "XDG_RUNTIME_DIR": str(tmp_path / "run-usuario")}

    class RoteiroFalso(T.Roteiro):
        def sh(self, comando, tempo=120):
            r = subprocess.run(["bash", "-c", comando], env=env, cwd=maq.casa, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return r.returncode, r.stdout

        def esperar_ate(self, *a):
            return True
    r = RoteiroFalso("teste", "inst")
    vdi = T.preparar_disco(r)
    T.roteiro(r, vdi)
    ruins = [(d, s) for d, obrig, passou, s in r.checagens if not passou]
    assert ruins == [] and r.ok and len(r.checagens) > 20
    presos = [a[a.index("--medium") + 1:] for a in pedidos if a[0] == "storageattach"]
    assert presos == [(str(vdi), "--hotpluggable", "on"), ("none",), (str(vdi), "--hotpluggable", "on")]
    assert str(vdi).startswith(str(tmp_path / "lab" / "vms"))         # só arquivo do laboratório, nunca disco real
