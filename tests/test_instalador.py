"""Instalador do GROS (ADR 0022): pasta EFI, subvolumes, disco mínimo, sobras, criptografia, freio do dual-boot e o
disco de ensaio. O que precisa de root está em tests/instalador-chroot.sh, tests/instalador-freio.sh (Calamares de
verdade) e tests/btrfs-snapshots.sh. Os registros em tests/dados/calamares são de execuções reais do Calamares 3.3.14.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CAL = RAIZ / "iso" / "calamares"
MOD = CAL / "modules"
REGISTROS = RAIZ / "tests" / "dados" / "calamares"
so_linux = pytest.mark.skipif(sys.platform == "win32", reason="roda comandos do Linux")


def conf(nome):
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load((MOD / nome).read_text(encoding="utf-8"))


def carregar(caminho, nome):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def passos():
    yaml = pytest.importorskip("yaml")
    s = yaml.safe_load((CAL / "settings.conf").read_text(encoding="utf-8"))
    return s, next(x["exec"] for x in s["sequence"] if "exec" in x)


def comandos(nome, raiz, usuario="gustavo"):
    """Roda o script de um shellprocess como o Calamares: "-" na frente ignora a falha."""
    for c in conf(nome)["script"]:
        assert not re.search(r"\$(?!\{(ROOT|USER)\})", c), f"o Calamares trocaria este cifrão: {c}"
        r = subprocess.run(["sh", "-c", c.lstrip("-")], env=dict(os.environ, ROOT=str(raiz), USER=usuario),
                           capture_output=True, text=True)
        assert c.startswith("-") or r.returncode == 0, r.stderr


# ---------------------------------------------------------------- pasta EFI

def test_bootloader_grava_em_efi_ubuntu_sem_trocar_o_shim_da_reserva():
    b = conf("bootloader.conf")
    assert b["efiBootLoader"] == "grub" and b["efiBootloaderId"] == "ubuntu"
    assert b["installEFIFallback"] is False, "true põe o GRUB por cima do shim: a reserva não passa no Secure Boot"


CFG_GRUB = RAIZ / "packages/gros-desktop/raiz/etc/default/grub.d/50-gros.cfg"


@so_linux
@pytest.mark.parametrize("quem,nome", [("/usr/sbin/grub-mkconfig", "GROS"), ("/usr/sbin/grub-install", "Ubuntu"),
                                       ("/usr/lib/grub/grub-multi-install", "Ubuntu"), ("sh", "Ubuntu")])
def test_grub_grava_como_ubuntu_e_escreve_gros_no_menu(quem, nome):
    r = subprocess.run(["sh", "-ec", f'. "{CFG_GRUB}"; printf %s "$GRUB_DISTRIBUTOR"', quem], capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (0, nome), r.stderr


@so_linux
@pytest.mark.parametrize("windows,valor", [(True, "false"), (False, "")])
def test_windows_na_efi_liga_a_procura_de_outros_sistemas(tmp_path, windows, valor):
    efi = tmp_path / "Microsoft"
    if windows:
        efi.mkdir()
    cfg = CFG_GRUB.read_text(encoding="utf-8")
    assert "/boot/efi/EFI/Microsoft" in cfg
    (tmp_path / "50.cfg").write_text(cfg.replace("/boot/efi/EFI/Microsoft", str(efi)), encoding="utf-8")
    # "set -e" como no grub-mkconfig: sem Windows, a linha não pode derrubar o menu
    r = subprocess.run(["sh", "-ec", '. "$0"; printf %s "${GRUB_DISABLE_OS_PROBER:-}"', str(tmp_path / "50.cfg")],
                       capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (0, valor), r.stderr


def test_quem_le_o_nome_do_grub_sem_shell_encontra_ubuntu():
    """O grub-install lê o arquivo sem shell e fica com a última linha que começa com GRUB_DISTRIBUTOR=."""
    assert re.findall(r"^GRUB_DISTRIBUTOR=(.*)$", CFG_GRUB.read_text(encoding="utf-8"), re.M) == ['"Ubuntu"']


def test_menu_do_grub_nao_espera_30_segundos_em_btrfs():
    """Em btrfs com UEFI, o GRUB do Ubuntu usa o tempo de "o boot anterior falhou" em toda ligada; o padrão dele é 30 s."""
    tempos = dict(re.findall(r"^(GRUB_TIMEOUT|GRUB_RECORDFAIL_TIMEOUT)=(\d+)$", CFG_GRUB.read_text(encoding="utf-8"), re.M))
    assert tempos["GRUB_RECORDFAIL_TIMEOUT"] == tempos["GRUB_TIMEOUT"] == "3"


# ---------------------------------------------------------------- btrfs, subvolumes, disco mínimo

def test_apagar_disco_so_cria_btrfs():
    p = conf("partition.conf")
    assert p["defaultFileSystemType"] == "btrfs" and p["availableFileSystemTypes"] == ["btrfs"]


def test_grub_btrfs_ignora_os_subvolumes_do_docker():
    t = (RAIZ / "packages/gros-grub-btrfs/montar").read_text(encoding="utf-8")
    lista = re.search(r"^GRUB_BTRFS_IGNORE_PREFIX_PATH=\((.*)\)$", t, re.M).group(1)
    assert {'"@docker"', '"@containerd"'} <= set(lista.split())


@so_linux
@pytest.mark.parametrize("edicao,minimo,recomendado", [("lite", 40, 64), ("full", 100, 128), ("outra", None, None)])
def test_disco_minimo_por_edicao(tmp_path, edicao, minimo, recomendado):
    (tmp_path / "etc/calamares/modules").mkdir(parents=True)
    shutil.copy(MOD / "welcome.conf", tmp_path / "etc/calamares/modules")
    atalhos = [tmp_path / "usr/share/applications/gros-instalar.desktop", tmp_path / "etc/skel/Desktop/gros-instalar.desktop"]
    for a in atalhos:
        a.parent.mkdir(parents=True)
        shutil.copy(RAIZ / "iso/extras/gros-instalar.desktop", a)
    r = subprocess.run(["bash", "-euc", 'log() { echo "$*"; }; . "$G" || exit 7; echo seguiu'], capture_output=True, text=True,
                       env=dict(os.environ, G=str(RAIZ / "iso/ganchos/vivo-40-instalador.sh"), R=str(tmp_path), EDICAO=edicao))
    if minimo is None:
        assert r.returncode == 7
        return
    assert "seguiu" in r.stdout, r.stdout + r.stderr
    w = (tmp_path / "etc/calamares/modules/welcome.conf").read_text(encoding="utf-8")
    assert re.search(rf"^    requiredStorage: +{minimo}$", w, re.M)
    for a in atalhos:
        assert f"mínimo de {minimo} GB, recomendado {recomendado} GB" in a.read_text(encoding="utf-8")


# ---------------------------------------------------------------- sobras e criptografia

@so_linux
def test_nada_do_instalador_sobra_no_sistema_instalado(tmp_path):
    casa = tmp_path / "home/gustavo"
    for f in ("etc/calamares/settings.conf", "etc/calamares/modules/gros_freio/main.py", "etc/casper.conf",
              "usr/share/calamares/lang/calamares_pt_BR.qm", "usr/share/applications/gros-instalar.desktop",
              "etc/skel/Desktop/gros-instalar.desktop", "etc/xdg/kscreenlockerrc", "home/gustavo/Desktop/gros-instalar.desktop",
              "home/outro/Desktop/gros-instalar.desktop", "home/outro/Desktop/meu.txt"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    comandos("shellprocess_gros_final.conf", tmp_path)
    sobrou = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file() and "var/log" not in str(p)}
    assert sobrou == {"home/outro/Desktop/meu.txt"}
    assert casa.is_dir() and not (casa / "Desktop").exists() and not (tmp_path / "etc/skel/Desktop").exists()


@so_linux
@pytest.mark.parametrize("antes,depois", [
    ("luks-1a UUID=1a                                       none ", "luks-1a UUID=1a                                       none luks,discard"),
    ("luks-1a UUID=1a /crypto_keyfile.bin luks,keyscript=/bin/cat", "luks-1a UUID=1a /crypto_keyfile.bin luks,keyscript=/bin/cat,discard"),
    ("luks-1a UUID=1a none luks,discard", "luks-1a UUID=1a none luks,discard"),
    ("# <name> <device> <password> <options>", "# <name> <device> <password> <options>"),
    ("cryptswap /dev/sda9 /dev/urandom swap", "cryptswap /dev/sda9 /dev/urandom swap"),
])
def test_descarte_do_ssd_atravessa_a_criptografia(tmp_path, antes, depois):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/crypttab").write_text(antes + "\n")
    comandos("shellprocess_gros_cripto.conf", tmp_path)
    assert re.sub(" +", " ", (tmp_path / "etc/crypttab").read_text()) == re.sub(" +", " ", depois) + "\n"


def test_ordem_dos_passos():
    s, exec_ = passos()
    assert exec_[0] == "gros_freio", "o freio tem de vir antes de qualquer passo que grave"
    assert exec_.index("fstab") < exec_.index("shellprocess@gros_cripto") < exec_.index("initramfs")
    assert exec_.index("packages") < exec_.index("shellprocess@gros_final")
    assert s["modules-search"] == ["local", "/etc/calamares/modules"]
    for i in s["instances"]:
        assert i["config"].startswith("shellprocess_fixconkeys") or (MOD / i["config"]).is_file(), i["config"]


# ---------------------------------------------------------------- freio do dual-boot

def parte(n, fs=None, tipo="ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", disco="/dev/nbd0", **k):
    return {"path": f"{disco}p{n}", "pkname": disco, "type": "part", "fstype": fs, "parttype": tipo, "label": None,
            "partlabel": None, "size": 4 << 30, **k}


ESP = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
PC_COM_WINDOWS = [{"path": "/dev/nbd0", "pkname": None, "type": "disk", "fstype": None, "parttype": None, "label": None,
                   "partlabel": None, "size": 50 << 30},
                  parte(1, "vfat", ESP, label="SYSTEM"), parte(2, None, "e3c9e316-0b5c-4db8-817d-f92df00215ae"),
                  parte(3, "ntfs", label="Windows"), parte(4, "ntfs", "de94bba4-06d1-4d40-a16a-bfd50179d6ac")]


@pytest.fixture
def freio(monkeypatch):
    m = carregar(MOD / "gros_freio" / "main.py", "gros_freio")
    m.libcalamares = types.SimpleNamespace(utils=types.SimpleNamespace(warning=lambda *_: None, debug=lambda *_: None))
    m.perguntas = []

    def montar(discos, texto, resposta=False):
        monkeypatch.setattr(m, "lsblk", lambda: {"blockdevices": discos})
        monkeypatch.setattr(m, "assinatura", lambda _c: b"")
        monkeypatch.setattr(m, "registro", lambda: texto)
        monkeypatch.setattr(m, "perguntar", lambda t: (m.perguntas.append(t), resposta)[1])
        return m.run()
    m.montar = montar
    return m


def registro(nome):
    return (REGISTROS / f"{nome}.log").read_text(encoding="utf-8")


def no_espaco_livre():
    return re.sub(r'.*Job 5 "Redimensionar.*\n', "", registro("ao-lado"))


@pytest.mark.parametrize("nome,citadas", [("apagar-disco", ("p1", "p3", "p4")), ("substituir-windows", ("p3",))])
def test_freio_para_quando_o_windows_seria_apagado(freio, nome, citadas):
    titulo, texto = freio.montar(PC_COM_WINDOWS, registro(nome))
    assert titulo == "A instalação parou para não apagar o Windows"
    assert set(re.findall(r"/dev/nbd0(p\d)", texto)) == set(citadas)
    assert "Nada foi gravado" in texto and not freio.perguntas


def test_freio_deixa_instalar_no_espaco_livre(freio):
    assert freio.montar(PC_COM_WINDOWS, no_espaco_livre()) is None
    assert not freio.perguntas


def test_freio_para_quando_o_windows_seria_formatado_no_lugar(freio):
    t = re.sub(r'(mapping for "/dev/nbd0p3".*\n(?:     .*\n){2}     claimed :   )"false"', r'\1"true"', no_espaco_livre())
    assert t != no_espaco_livre()
    assert "/dev/nbd0p3" in freio.montar(PC_COM_WINDOWS, t)[1]


@pytest.mark.parametrize("resposta,segue", [(True, True), (False, False), (None, False)])
def test_encolher_o_windows_so_com_confirmacao(freio, resposta, segue):
    r = freio.montar(PC_COM_WINDOWS, registro("ao-lado"), resposta)
    assert len(freio.perguntas) == 1 and "Diminuir volume" in freio.perguntas[0]
    assert (r is None) == segue


@pytest.mark.parametrize("estrago", [
    lambda t: "", lambda t: t.replace("There are", "Existem"), lambda t: t.replace("claimed", "nosso"),
    lambda t: t.replace("Building partition information map", "?"), lambda t: t.replace("mapping for", "mapa de"),
    lambda t: t.replace("partitions on", "?"), lambda t: t + "=== START CALAMARES 3.3.14\n"])
def test_sem_ler_o_plano_o_freio_so_solta_quem_nao_tem_windows(freio, estrago):
    t = estrago(no_espaco_livre())
    assert freio.montar(PC_COM_WINDOWS, t)[0] == "A instalação parou: há um Windows neste computador"
    assert freio.montar([parte(1, "vfat", ESP), parte(2, "ext4")], t) is None


def test_vale_so_a_ultima_execucao_do_instalador(freio):
    assert freio.montar(PC_COM_WINDOWS, registro("apagar-disco") + no_espaco_livre()) is None
    assert freio.montar(PC_COM_WINDOWS, no_espaco_livre() + registro("apagar-disco"))


def test_windows_em_disco_que_o_instalador_nao_ve_nao_atrapalha(freio):
    outro = [parte(1, "ntfs", disco="/dev/sdb")]
    assert freio.montar(outro, registro("apagar-disco")) is None
    # mas uma tarefa que cite o disco dele para tudo, mesmo fora do mapa
    assert freio.montar(outro, registro("apagar-disco").replace("gpt em /dev/nbd0", "gpt em /dev/sdb"))


def test_acha_o_windows_pela_assinatura_e_pelo_tipo(freio):
    m = freio
    cabecalho = {"/dev/nbd0p5": b"-FVE-FS-", "/dev/nbd0p6": b"NTFS    "}
    p = [parte(1, "vfat", ESP), parte(5), parte(6), parte(7, None, "af9b60a0-1431-4f62-bc68-3311714a69ad"),
         parte(8, "BitLocker"), parte(9, "ext4"), parte(1, "vfat", ESP, disco="/dev/sdb")]
    achadas = m.partes_a_proteger({"blockdevices": p}, lambda c: cabecalho.get(c, b""))
    assert [(x["path"], x["tipo"]) for x in achadas] == [
        ("/dev/nbd0p5", "windows"), ("/dev/nbd0p6", "windows"), ("/dev/nbd0p7", "windows"), ("/dev/nbd0p8", "windows"),
        ("/dev/nbd0p1", "efi")]


def test_assinatura_le_o_byte_3(freio, tmp_path):
    freio = carregar(MOD / "gros_freio" / "main.py", "gros_freio2")
    (tmp_path / "p").write_bytes(b"\xeb\x52\x90NTFS    \x00\x02")
    assert freio.assinatura(tmp_path / "p").startswith(freio.ASSINATURAS)
    assert freio.assinatura(tmp_path / "nao-existe") == b""


@pytest.mark.parametrize("resposta,segue", [(True, True), (False, False), (None, True)])
def test_raiz_sem_btrfs_avisa_que_nao_ha_volta_atras(freio, resposta, segue):
    t = no_espaco_livre().replace('"btrfs"', '"ext4"')
    r = freio.montar([], t, resposta)
    assert "sem volta atrás" in freio.perguntas[0] and "ext4" in freio.perguntas[0]
    assert (r is None) == segue


@so_linux
def test_freio_acha_o_registro_aberto_pelo_calamares(tmp_path):
    m = carregar(MOD / "gros_freio" / "main.py", "gros_freio3")
    assert m.registro() == ""
    with open(tmp_path / "session.log", "w", encoding="utf-8") as f:
        f.write("plano")
        f.flush()
        assert m.registro() == "plano"


@so_linux
def test_freio_le_o_lsblk_desta_maquina(monkeypatch):
    m = carregar(MOD / "gros_freio" / "main.py", "gros_freio4")
    d = m.lsblk()
    assert all(x["path"].startswith("/dev/") for x in d["blockdevices"])
    assert all(x["pkname"].startswith("/dev/") for x in d["blockdevices"] if x["type"] == "part")
    m.partes_a_proteger(d)


# ---------------------------------------------------------------- disco de ensaio

@pytest.fixture
def dw():
    return carregar(RAIZ / "lab" / "vbox" / "disco-windows.py", "disco_windows")


@pytest.mark.parametrize("caminho", ["/dev/sda", r"\\.\PhysicalDrive0", "//./PhysicalDrive0"])
def test_disco_de_ensaio_recusa_dispositivo(dw, caminho):
    with pytest.raises(SystemExit, match="nunca com um dispositivo"):
        dw.arquivo_comum(caminho)


@so_linux
@pytest.mark.skipif(not all(map(shutil.which, ("mkntfs", "ntfscp", "mkfs.vfat", "mcopy"))), reason="faltam ntfs-3g e mtools")
def test_disco_de_ensaio_percebe_um_byte_trocado(dw, tmp_path):
    disco = tmp_path / "d.vdi"
    script = str(RAIZ / "lab/vbox/disco-windows.py")
    subprocess.run([sys.executable, script, "criar", str(disco), "--windows-gb", "0.125", "--livre-gb", "0.125"], check=True)

    def conferir(*opcoes):
        r = subprocess.run([sys.executable, script, "conferir", str(disco), *opcoes], capture_output=True, text=True)
        return r.returncode, r.stdout
    assert conferir()[0] == 0 and conferir("--intacto")[0] == 0
    cabecalho = disco.read_bytes()[:0x1D8]
    assert all(int.from_bytes(cabecalho[i:i + 4], "little") == 512 for i in (0x168, 0x1D4)), "o VirtualBox confere os dois"
    with dw.Vdi(disco) as d:
        partes = dw.ler_gpt(d)
        assert [p["nome"].split()[0] for p in partes] == ["EFI", "Microsoft", "Basic", "Basic"]
        assert partes[3]["inicio"] - partes[2]["inicio"] - partes[2]["tamanho"] == 128 << 20, "espaço livre"

        def no_arquivo(pos):
            return d.dados + d.mapa[pos // d.bloco] * d.bloco + pos % d.bloco
        ntfs, efi = no_arquivo(partes[2]["inicio"] + 600), partes[0]
        bcd = no_arquivo(efi["inicio"] + d.ler(efi["inicio"], efi["tamanho"]).index(
            dw.arquivos_fat32(d.ler(efi["inicio"], efi["tamanho"]))["EFI/Microsoft/Boot/BCD"][:64]))
        reserva = no_arquivo(efi["inicio"] + d.ler(efi["inicio"], efi["tamanho"]).index(
            dw.arquivos_fat32(d.ler(efi["inicio"], efi["tamanho"]))["EFI/Boot/bootx64.efi"][:64]))

    def trocar(pos):
        with open(disco, "r+b") as f:
            f.seek(pos)
            b = f.read(1)
            f.seek(pos)
            f.write(bytes([b[0] ^ 1]))
    trocar(reserva)          # o GRUB troca a cópia de reserva: normal ao instalar ao lado, errado se nada devia mudar
    assert conferir()[0] == 0 and conferir("--intacto")[0] == 1
    trocar(reserva)
    for pos, o_que in ((ntfs, "partição 3"), (bcd, "BCD")):
        trocar(pos)
        codigo, saida = conferir()
        assert codigo == 1 and re.search(rf"FALHA .*{o_que}.*sha256", saida), saida
        trocar(pos)
    assert conferir("--intacto")[0] == 0


def test_anexar_so_em_vm_do_laboratorio_vazia_e_desligada(dw, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(RAIZ / "lab" / "vbox"))
    import vm
    chamadas, estado = [], {"v": "poweroff"}
    monkeypatch.setattr(vm, "LAB", tmp_path)
    monkeypatch.setattr(vm, "estado", lambda _n: estado["v"])
    monkeypatch.setattr(vm, "vb", lambda *a, **_k: chamadas.append(a) or "")
    pasta = tmp_path / "vms/gros-lab-dual"
    pasta.mkdir(parents=True)
    (pasta / "gros-lab-dual.vdi").write_bytes(bytes(1000))
    disco = tmp_path / "w.vdi"
    disco.write_bytes(bytes(0x400))
    (tmp_path / "w.json").write_text("{}")
    estado["v"] = "running"
    with pytest.raises(SystemExit, match="desligada"):
        dw.trocar(vm, disco, "gros-lab-dual")
    estado["v"] = "poweroff"
    with open(pasta / "gros-lab-dual.vdi", "wb") as f:
        f.truncate(17 << 20)
    with pytest.raises(SystemExit, match="não está vazio"):
        dw.trocar(vm, disco, "gros-lab-dual")
    assert not chamadas
    (pasta / "gros-lab-dual.vdi").write_bytes(bytes(1000))
    dw.trocar(vm, disco, "gros-lab-dual")
    novo = pasta / "windows.vdi"
    assert [c[0] for c in chamadas] == ["storageattach", "closemedium", "storageattach"]
    assert all(c[1] == "gros-lab-dual" for c in chamadas if c[0] == "storageattach")
    assert str(novo) in chamadas[2] and json.loads((pasta / "windows.json").read_text()) == {}
    assert novo.read_bytes()[0x188:0x198] != bytes(16) and disco.read_bytes() == bytes(0x400), "UUID novo só na cópia"
