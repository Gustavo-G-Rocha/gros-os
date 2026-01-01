"""O roteiro lab/vbox/testar-dual-boot.py contra uma VM de mentira, o localizador das opções do Calamares contra telas de
verdade e a leitura do disco das VMs do QEMU (ADR 0022). A VM de mentira tem o instalador página por página: cada defeito
dela é um jeito de o Windows ser perdido, ou de o GROS não voltar, que o roteiro tem de reprovar.
"""
import functools
import importlib.util
import json
import struct
import subprocess
import sys
import types
import zlib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
VBOX = RAIZ / "lab" / "vbox"
TELAS = RAIZ / "tests" / "dados" / "calamares"


def carregar(caminho, nome):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def caso(tmp_path, monkeypatch):
    monkeypatch.setenv("GROS_LAB", str(tmp_path))
    monkeypatch.syspath_prepend(str(VBOX))
    for m in ("roteiro", "desktop_comum", "tela_calamares"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    relogio = [1_797_000_000.0]
    monkeypatch.setattr("time.sleep", lambda s: relogio.__setitem__(0, relogio[0] + s))
    monkeypatch.setattr("time.time", lambda: relogio[0])
    return carregar(VBOX / "testar-dual-boot.py", "testar_dual_boot")


# ---------------------------------------------------------------- as opções na tela

@pytest.mark.parametrize("foto,janela,opcoes,barra", [
    ("tela-vm-disco-vazio.png", (128, 40, 190), [110, 214], 589),
    ("tela-com-windows.png", (0, 0, 168), None, None)])
def test_acha_as_opcoes_e_a_barra_em_telas_de_verdade(caso, foto, janela, opcoes, barra):
    import tela_calamares
    img = caso.desktop_comum.Imagem(TELAS / foto)
    achadas = tela_calamares.opcoes(img, *janela)
    if opcoes:
        assert achadas == opcoes and tela_calamares.barra_atual(img, *janela) == barra
    else:
        assert len(achadas) == 4 and achadas == sorted(achadas)
        assert janela[1] + 490 < tela_calamares.barra_atual(img, *janela) < janela[1] + 700


# ---------------------------------------------------------------- a VM de mentira

FUNDO = b"\x0f\x0f\x10"
OPCOES = (110, 164, 218, 272)
PAGINAS = ["boas-vindas", "localizacao", "teclado", "particoes", "usuarios", "resumo", "confirmar", "instalando"]


@functools.cache
def desenhar(estado, opcoes):
    """Uma tela diferente para cada estado; na página de partições, as bolinhas, a linha de 1 px e a barra."""
    linhas = [FUNDO * 1280] * 800
    linhas[799] = b"\xff" * 3 * estado + FUNDO * (1280 - estado)

    def pintar(y0, y1, x0, x1, cor):
        linhas[y0:y1] = [linhas[y0][:x0 * 3] + cor * (x1 - x0) + linhas[y0][x1 * 3:]] * (y1 - y0)
    for o in opcoes:
        pintar(o - 8, o + 8, 326, 342, b"\x50\x50\x50")
    if opcoes:
        pintar(533, 534, 323, 1146, b"\x40\x40\x40")
        pintar(575, 605, 378, 1146, b"\x4b\x3f\x50")
    png = b"\x89PNG\r\n\x1a\n"
    for tipo, corpo in ((b"IHDR", struct.pack(">IIBBBBB", 1280, 800, 8, 2, 0, 0, 0)),
                        (b"IDAT", zlib.compress(b"".join(b"\0" + lin for lin in linhas), 1)), (b"IEND", b"")):
        png += struct.pack(">I", len(corpo)) + tipo + corpo + struct.pack(">I", zlib.crc32(tipo + corpo))
    return png


class VMFalsa:
    def __init__(self, defeito=""):
        self.defeito, self.pedidos, self.boots = defeito, [], 0
        self.ligada = self.dvd = False
        self.instalado = self.reinstalou = self.grub_estragado = False
        self.windows = "intacto"                         # intacto | ao-lado (só a EFI mudou) | perdido
        self.pagina = self.escolha = self.livre = None
        self.log = ""

    def __call__(self, cmd, nome, *args, checar=True, tempo=None):
        self.pedidos.append((cmd, *args))
        rc, saida = getattr(self, cmd)(*args) or (0, "")
        if checar and rc:
            raise RuntimeError(saida)
        return subprocess.CompletedProcess(args, rc, saida, "")

    def destruir(self): pass
    def serial(self, texto): pass
    def teclas(self, texto, *_): pass

    def criar(self, *args): self.dvd, self.secureboot = True, "--secureboot" in args

    def iso(self, qual): self.dvd = qual != "nenhuma"

    def ligar(self):
        assert not self.ligada
        self.ligada, self.pagina, self.log = True, None, ""
        self.boots += 1

    def desligar(self, *_): self.ligada = False

    def esperar(self, regex, *_):
        vivo = self.dvd or self.instalado and not (self.reinstalou and self.defeito == "grub-nao-volta")
        return (0, "login: ") if vivo else (1, "")

    def tecla(self, *teclas):
        if teclas[0] == "alt+p" and self.pagina is not None:
            pronto = self.escolha == 2 or self.escolha == 1 and self.livre is not None
            if PAGINAS[self.pagina] != "particoes" or pronto:
                self.pagina += 1
        elif teclas[0] == "enter" and self.pagina is not None and PAGINAS[self.pagina] == "confirmar":
            self.pagina += 1
            self.gravar()

    def gravar(self):
        perde = self.escolha == 2 or not self.livre
        if perde and self.defeito != "sem-freio":
            self.log = 'Starting job "gros_freio"\nInstallation failed: "A instalação parou para não apagar o Windows"'
            if self.defeito == "freio-tarde":
                self.windows = "ao-lado"
            return
        self.log = 'Starting job "gros_freio"\ncompletion: succeeded'
        self.instalado, self.windows = True, "perdido" if perde or self.defeito == "mexe-no-windows" else "ao-lado"

    def clicar(self, x, y):
        x, y, pagina = int(x), int(y), PAGINAS[self.pagina]
        if pagina == "resumo":
            self.pagina += 1
        elif pagina == "particoes" and abs(x - 334) < 9 and any(abs(y - o) < 9 for o in self.opcoes()):
            self.escolha, self.livre = next(i for i, o in enumerate(self.opcoes()) if abs(y - o) < 9), None
        elif pagina == "particoes" and self.escolha == 1 and 574 < y < 605:
            self.livre = 540 < x < 1130                  # no desenho, onde o espaço livre está

    def opcoes(self): return OPCOES[:2] if self.defeito == "nao-ve-windows" else OPCOES

    def tela(self, arq):
        particoes = self.ligada and self.pagina is not None and PAGINAS[self.pagina] == "particoes"
        estado = (self.pagina or 0) + 8 * (self.escolha or 0) + 40 * (self.livre is not None) + 100 * self.boots
        Path(arq).write_bytes(desenhar(estado, self.opcoes() if particoes else ()))

    def shell(self, cmd, *_):
        if not self.ligada:
            return 1, "desligada"
        if "rm -f /root/.cache/calamares" in cmd:
            self.pagina, self.escolha, self.livre = 0, None, None
        elif "Starting job'" in cmd:
            return int("Starting job" not in self.log), ""
        elif "completion:" in cmd or "gros_freio|" in cmd:
            achou = "completion" in self.log or "Installation failed" in self.log
            return int(not achou), self.log
        elif "--reinstall" in cmd:
            assert "rm /boot/efi/EFI/ubuntu/grubx64.efi" in cmd, "sem apagar antes, o cmp não prova nada"
            self.reinstalou = True
            return int(self.defeito == "grub-em-outra-pasta"), ""
        elif "boot microsoft ubuntu" in cmd:
            return int(self.reinstalou and self.defeito == "grub-em-outra-pasta"), "BOOT\nMicrosoft\nubuntu"
        elif "mokutil --sb-state | tee" in cmd:
            return int(("enabled" in cmd) != self.secureboot), ""
        elif "menuentry 'Windows" in cmd:
            return int(self.defeito == "sem-windows-no-menu"), ""


@pytest.fixture
def rodar(caso, tmp_path, monkeypatch):
    def _rodar(defeito="", *opcoes):
        falsa = VMFalsa(defeito)
        import roteiro
        for mod in (roteiro, caso, caso.instalar_iso):
            monkeypatch.setattr(mod, "vm", falsa)
        pasta = tmp_path / "vms/gros-lab-dual"
        pasta.mkdir(parents=True)
        (pasta / "windows.vdi").write_bytes(b"x")
        (tmp_path / "w.vdi").write_bytes(b"x")
        falsa.conferidas = []

        def run(cmd, **_k):
            assert cmd[1].endswith("disco-windows.py")
            if cmd[2] == "anexar":
                assert cmd[3:] == ["dual", str(tmp_path / "w.vdi")] and not falsa.ligada
                return subprocess.CompletedProcess(cmd, 0)
            assert cmd[2] == "conferir" and not falsa.ligada, "disco lido com a VM ligada"
            assert cmd[3:6] == [str(pasta / "windows.vdi"), "--ficha", str(pasta / "windows.json")]
            falsa.conferidas.append("--intacto" in cmd)
            certo = falsa.windows == "intacto" if "--intacto" in cmd else falsa.windows != "perdido"
            return subprocess.CompletedProcess(cmd, int(not certo), "WINDOWS INTACTO" if certo else "WINDOWS MEXIDO", "")
        monkeypatch.setattr(caso, "subprocess", types.SimpleNamespace(run=run, CalledProcessError=subprocess.CalledProcessError))
        monkeypatch.setattr(sys, "argv", ["x", "gros.iso", "--disco", str(tmp_path / "w.vdi"), *opcoes])
        codigo = caso.main()
        return codigo, next(tmp_path.glob("relatorios/*-dual/relatorio.md")).read_text(encoding="utf-8"), falsa
    return _rodar


@pytest.mark.parametrize("opcoes,sb", [((), True), (("--sem-secureboot",), False)])
def test_dual_boot_certo_passa(rodar, opcoes, sb):
    codigo, texto, vm = rodar("", *opcoes)
    assert codigo == 0, texto
    assert vm.secureboot is sb and vm.reinstalou and vm.livre is True
    assert vm.conferidas == [True, False, False], "o disco é conferido depois do freio, da instalação e do último boot"
    assert ("destruir",) in vm.pedidos


@pytest.mark.parametrize("defeito,reprova", [
    ("sem-freio", "formatar barrado: disco idêntico, byte a byte"),
    ("freio-tarde", "formatar barrado: disco idêntico, byte a byte"),
    ("mexe-no-windows", "instalado ao lado: Windows intacto"),
    ("sem-windows-no-menu", "o Windows está no menu do GRUB"),
    ("grub-em-outra-pasta", "pastas na EFI: só as do Windows, EFI/ubuntu e EFI/BOOT"),
    ("grub-em-outra-pasta", "reinstalar o GRUB e o shim grava em EFI/ubuntu")])
def test_dual_boot_reprova(rodar, defeito, reprova):
    codigo, texto, _ = rodar(defeito)
    assert codigo == 1 and f"| {reprova} | sim | FALHA |" in texto, texto


@pytest.mark.parametrize("defeito,motivo", [("nao-ve-windows", "não reconheceu o Windows"), ("grub-nao-volta", "login da serial não apareceu")])
def test_dual_boot_para_com_o_motivo(rodar, defeito, motivo):
    codigo, texto, _ = rodar(defeito)
    assert codigo == 1 and "interrompido: " in texto and motivo in texto


# ---------------------------------------------------------------- o disco das VMs do QEMU

def qcow2(blocos: dict[int, bytes], n: int, zerados=()) -> bytes:
    """Um qcow2 de verdade, versão 3, com blocos de 64 KiB: cabeçalho, L1, L2 e os dados."""
    b = 1 << 16
    cab = struct.pack(">4sIQIIQIIQQIIQQQQII", b"QFI\xfb", 3, 0, 0, 16, n * b, 0, 1, b, 0, 0, 0, 0, 0, 0, 0, 4, 104)
    l2, dados = [0] * (b // 8), b""
    for i, corpo in blocos.items():
        l2[i] = 1 << 63 | 3 * b + len(dados) | (1 if i in zerados else 0)
        dados += corpo.ljust(b, b"\0")
    return cab.ljust(b, b"\0") + struct.pack(">Q", 1 << 63 | 2 * b).ljust(b, b"\0") + struct.pack(f">{b // 8}Q", *l2) + dados


def test_le_o_disco_do_qemu(tmp_path):
    dw = carregar(VBOX / "disco-windows.py", "disco_windows_q")
    (tmp_path / "d").write_bytes(qcow2({0: b"a" * 65536, 2: b"b" * 10, 3: b"velho"}, 5, zerados=(3,)))
    with dw.abrir(tmp_path / "d") as d:
        assert d.tamanho == 5 * 65536
        assert d.ler(65530, 12) == b"a" * 6 + bytes(6) and d.ler(2 * 65536 - 1, 12) == b"\0" + b"b" * 10 + b"\0"
        assert d.ler(3 * 65536, 2 * 65536) == bytes(2 * 65536)
    base = bytearray(qcow2({}, 1))
    base[8:16] = struct.pack(">Q", 200)
    (tmp_path / "d").write_bytes(base)
    with pytest.raises(SystemExit, match="não sei ler"):
        dw.abrir(tmp_path / "d")


def test_anexar_no_qemu_troca_so_disco_vazio(tmp_path):
    dw = carregar(VBOX / "disco-windows.py", "disco_windows_a")
    (tmp_path / "w.vdi").write_bytes(b"novo")
    (tmp_path / "w.json").write_text("{}")
    pasta = tmp_path / "vm"
    pasta.mkdir()
    (pasta / "disco.qcow2").write_bytes(b"vazio")
    chamadas = []
    vm = types.SimpleNamespace(estado=lambda _n: "poweroff", pasta=lambda _n: pasta, qemu_img=lambda *a: chamadas.append(a))
    dw.trocar(vm, tmp_path / "w.vdi", "gros-lab-x")
    assert chamadas == [("convert", "-q", "-f", "vdi", "-O", "qcow2", str(tmp_path / "w.vdi"), str(pasta / "disco.qcow2"))]
    assert json.loads((pasta / "windows.json").read_text()) == {} and dw.disco_da_vm(pasta) == pasta / "disco.qcow2"
    with pytest.raises(SystemExit, match="já está"):
        dw.trocar(vm, tmp_path / "w.vdi", "gros-lab-x")
    (pasta / "windows.json").unlink()
    with open(pasta / "disco.qcow2", "r+b") as f:
        f.truncate(17 << 20)
    with pytest.raises(SystemExit, match="não está vazio"):
        dw.trocar(vm, tmp_path / "w.vdi", "gros-lab-x")
    assert len(chamadas) == 1


@pytest.mark.parametrize("qual", ["vbox", "qemu"])
def test_anexar_fala_com_o_mesmo_programa_de_vm_dos_roteiros(tmp_path, monkeypatch, qual):
    monkeypatch.setenv("GROS_LAB_VM", qual)
    monkeypatch.setenv("GROS_LAB", str(tmp_path))
    monkeypatch.syspath_prepend(str(VBOX))
    monkeypatch.delitem(sys.modules, "roteiro", raising=False)
    dw = carregar(VBOX / "disco-windows.py", "disco_windows_p")
    pedidos = []
    monkeypatch.setattr(dw, "trocar", lambda vm, disco, n: pedidos.append((Path(vm.__file__).parent.name, disco.name, n)))
    dw.anexar(types.SimpleNamespace(vm="x", disco=str(tmp_path / "w.vdi")))
    assert pedidos == [(qual, "w.vdi", "gros-lab-x")]
