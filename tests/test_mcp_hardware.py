"""As ferramentas de hardware do gros-mcp (ADR 0035): porta serial, nome fixo, placa de vídeo e gravação de placa. As placas
são de mentira: um par de pty no lugar da porta, um /sys falso, um udev que lê as regras gravadas e gravadores que só anotam."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from test_mcp import MENSAGENS_DO_SUDO, RAIZ, _escrever, amb, log, mudancas, ok  # noqa: F401
from test_mcp_base import _ate, _kdialog, base, pendencias  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")
UDEVADM = shutil.which("udevadm")

# o udev de mentira: lê as regras gravadas, compara com as propriedades de cada porta e faz ou tira os links
UDEV_FALSO = r'''#!{python}
import glob, os, re, sys
t = os.environ["TESTE"]
args = sys.argv[1:]
def props(porta):
    with open(f"{{t}}/props-{{porta}}") as f:
        return dict(l.rstrip("\n").split("=", 1) for l in f if "=" in l)
if args[0] == "info":
    print(open(f"{{t}}/props-{{os.path.basename(args[-1])}}").read()); sys.exit()
if args[0] == "verify":
    if os.environ.get("VERIFY_RUIM"):
        sys.exit("regra: Invalid key")
    if {udevadm!r}:
        os.execv({udevadm!r}, ["udevadm", *args])
    sys.exit()
with open(f"{{t}}/udev.log", "a") as f:
    f.write(" ".join(args) + "\n")
if args[0] == "trigger" and not os.environ.get("UDEV_SURDO"):
    for l in glob.glob(f"{{t}}/dev/*"):
        if os.path.islink(l) and not os.path.basename(l).startswith("tty"):
            os.unlink(l)
    for arq in sorted(glob.glob(f"{{t}}/udev/*.rules")):
        for linha in open(arq):
            if linha.startswith("#"):
                continue
            pede = dict(re.findall(r'ENV\{{(\w+)\}}=="([^"]*)"', linha))
            for p in sorted(glob.glob(f"{{t}}/props-*")):
                porta = p.rsplit("props-", 1)[1]
                if all(props(porta).get(k) == v for k, v in pede.items()):
                    link = f"{{t}}/dev/" + re.search(r'SYMLINK\+="([^"]*)"', linha).group(1)
                    if os.path.lexists(link):
                        os.unlink(link)
                    os.symlink(porta, link)
'''
ARDUINO = r'''echo "arduino-cli $*" >> "$TESTE/placa.log"
if [ "$1 $2" = "board list" ]; then cat "$TESTE/placas.json" 2>/dev/null || echo '{"detected_ports":[]}'; exit; fi
if [ "$1" = compile ]; then [ -n "$SEM_NUCLEO" ] && { echo "Error during build: Platform 'arduino:avr' not found: platform not installed"; exit 1; }
  while [ $# -gt 1 ]; do [ "$1" = --output-dir ] && s="$2"; shift; done
  [ -n "$DEMORA" ] && sleep "$DEMORA"; mkdir -p "$s"; [ -e "$s/velho" ] && echo "havia sobra" >> "$TESTE/placa.log"; echo ":00000001FF" > "$s/pisca.ino.hex"; fi'''


class Placa:
    """O lado da placa num par de pty: fala `texto` só quando a porta está na velocidade dela; nas outras saem bytes sem sentido."""
    LIXO = bytes(range(128, 256)) + b"\x00\x01\x02\x03"

    def __init__(self, porta: Path, texto: bytes, velocidade: int):
        import pty
        import tty
        self.mestre, escravo = pty.openpty()
        tty.setraw(escravo)                                             # sem eco: o que voltar para cá foi escrito de propósito
        self.nome = os.ttyname(escravo)
        os.close(escravo)
        os.set_blocking(self.mestre, False)
        porta.symlink_to(self.nome)
        self.texto, self.velocidade, self.viva = texto, velocidade, True
        self.velocidades_vistas = []
        self.fio = threading.Thread(target=self._falar, daemon=True)
        self.fio.start()

    def atributos(self):
        import termios
        return termios.tcgetattr(self.mestre)                           # no mestre de um pty, são os do outro lado

    def _falar(self):
        import termios
        certa = getattr(termios, f"B{self.velocidade}")
        while self.viva:
            agora = self.atributos()[5]
            if agora not in self.velocidades_vistas:
                self.velocidades_vistas.append(agora)
            try:
                if self.texto:
                    os.write(self.mestre, self.texto if agora == certa else self.LIXO)
            except OSError:
                pass
            time.sleep(0.05)

    def recebido(self) -> bytes:
        try:
            return os.read(self.mestre, 4096)
        except OSError:                                                  # nada escrito, ou ninguém do outro lado
            return b""

    def fechar(self):
        if self.viva:
            self.viva = False
            self.fio.join(5)
            os.close(self.mestre)


@pytest.fixture
def bancada(base):
    """O servidor com /sys, /dev e regras de mentira. `ligar` põe um aparelho na entrada USB; `abrir` começa uma sessão."""
    t = base["t"]
    for d in ("dev", "udev", "sys/class/tty", "sys/bus/usb/devices"):
        (t / d).mkdir(parents=True)
    (t / "bin" / "udevadm").write_text(UDEV_FALSO.format(python=sys.executable, udevadm=UDEVADM))
    (t / "bin" / "udevadm").chmod(0o755)
    _escrever(t / "bin" / "arduino-cli", ARDUINO)
    for nome in ("esptool", "pio"):
        _escrever(t / "bin" / nome, f'echo "{nome} $*" >> "$TESTE/placa.log"')
    base["env"].update(GROS_SYS=str(t / "sys"), GROS_DEV=str(t / "dev"), GROS_UDEV_DIR=str(t / "udev"))
    placas = []

    def ligar(porta="ttyUSB0", vid="10c4", pid="ea60", serie="0001", entrada="1-2", vez="7", texto=b"", velocidade=115200, produto="CP2102 USB to UART"):
        aparelho = t / "sys/devices/pci0/usb1" / entrada
        (aparelho / f"{entrada}:1.0").mkdir(parents=True, exist_ok=True)
        for nome, valor in (("idVendor", vid), ("idProduct", pid), ("serial", serie), ("product", produto), ("devnum", vez)):
            (aparelho / nome).write_text((valor or "") + "\n")
        no = t / "sys/class/tty" / porta
        if not no.exists():
            no.mkdir()
            (no / "device").symlink_to(aparelho / f"{entrada}:1.0")
            (t / "sys/bus/usb/devices" / entrada).symlink_to(aparelho)
            placas.append(Placa(t / "dev" / porta, texto, velocidade))
        (t / f"props-{porta}").write_text(f"DEVNAME=/dev/{porta}\nID_VENDOR_ID={vid}\nID_MODEL_ID={pid}\nID_SERIAL_SHORT={serie}\n"
                                          f"ID_PATH=pci-0000:00:14.0-usb-0:{entrada[2:]}:1.0\nID_USB_INTERFACE_NUM=00\n")
        return placas[-1]
    yield {**base, "ligar": ligar}
    for p in placas:
        p.fechar()


def erro(r) -> str:
    assert r["isError"] is True, r
    return r["content"][0]["text"]


# ====================================================================== monitor serial

TEXTO = "distancia=123 mm temperatura=25\r\n".encode()


def test_monitor_le_e_nao_escreve_nem_derruba_as_linhas(bancada):
    import termios
    placa = bancada["ligar"](texto=TEXTO)
    r = ok(bancada["abrir"]().chamar("hw_serial_monitor", {"porta": "/dev/ttyUSB0".replace("/dev", bancada["env"]["GROS_DEV"]), "segundos": 1}))
    assert r["velocidade"] == 115200 and r["tentadas"] == [115200] and r["legivel"] is True
    assert "distancia=123 mm temperatura=25" in r["linhas"] and "CP210x" in r["provavel"]
    assert placa.recebido() == b""                                      # nenhum byte foi para a placa
    assert not placa.atributos()[2] & termios.HUPCL                     # fechar a porta não derruba DTR e RTS
    assert not mudancas(bancada) and not log(bancada, "sudo.log")


def test_monitor_nao_tem_como_escrever_nem_mexer_nas_linhas():
    """A porta abre só para leitura e o código não conhece os ioctls das linhas de controle."""
    codigo = (RAIZ / "agent/mcp/gros_mcp/ferramentas/hardware_serial.py").read_text(encoding="utf-8")
    assert re.findall(r"os\.open\(.*", codigo) == ['os.open(p["dispositivo"], os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)']
    assert not re.search(r"TIOC|ioctl|os\.write|O_RDWR|O_WRONLY", codigo)


def test_monitor_descobre_a_velocidade(bancada):
    placa = bancada["ligar"](texto=TEXTO, velocidade=57600)
    r = ok(bancada["abrir"]().chamar("hw_serial_monitor", {"porta": str(bancada["t"] / "dev/ttyUSB0"), "segundos": 1}))
    assert r["velocidade"] == 57600 and r["tentadas"] == [115200, 9600, 230400, 57600] and r["legivel"] is True, r
    assert any("distancia=123" in l for l in r["linhas"]) and len(placa.velocidades_vistas) >= 4


def test_monitor_reconhece_o_ld06_e_diz_quando_nao_entende(bancada):
    quadro = b"\x54\x2c" + bytes(range(100, 145))
    porta = {"porta": str(bancada["t"] / "dev/ttyUSB0"), "segundos": 1}
    placa = bancada["ligar"](texto=quadro * 6, velocidade=230400)
    c = bancada["abrir"]()
    r = ok(c.chamar("hw_serial_monitor", porta))
    assert r["velocidade"] == 230400 and "LD06" in r["protocolo"] and r["linhas"] == [] and r["inicio_hex"], r
    placa.texto = placa.LIXO
    r = ok(c.chamar("hw_serial_monitor", porta))
    assert r["velocidade"] is None and r["protocolo"] is None and "nenhuma velocidade" in r["dica"]
    placa.texto = b""
    time.sleep(0.2)
    r = ok(c.chamar("hw_serial_monitor", {**porta, "velocidade": 9600}))
    assert r["bytes"] == 0 and r["tentadas"] == [9600] and "não mandou nada" in r["dica"]


def test_monitor_recusa_porta_ocupada_dizendo_por_quem(bancada):
    placa = bancada["ligar"](texto=TEXTO)
    dono = os.open(placa.nome, os.O_RDWR | os.O_NOCTTY)
    try:
        t = erro(bancada["abrir"]().chamar("hw_serial_monitor", {"porta": str(bancada["t"] / "dev/ttyUSB0")}))
    finally:
        os.close(dono)
    assert "em uso por" in t and f"pid {os.getpid()}" in t


def test_monitor_so_abre_porta_que_a_lista_enxerga(bancada):
    bancada["ligar"](texto=TEXTO)
    c, t = bancada["abrir"](), bancada["t"]
    (t / "segredo").write_text("senha\n")
    (t / "dev" / "ttyUSB9").write_text("arquivo com nome de porta\n")   # no /dev, mas o kernel não a conhece
    (t / "dev" / "apelido").symlink_to("ttyUSB0")
    for alvo in (t / "segredo", t / "dev/ttyUSB9", t / "dev/../segredo", "/dev/tty", "/dev/mem"):
        assert "não é uma porta serial ligada" in erro(c.chamar("hw_serial_monitor", {"porta": str(alvo)})), alvo
    assert ok(c.chamar("hw_serial_monitor", {"porta": str(t / "dev/apelido"), "segundos": 1}))["legivel"]
    assert "Entrada inválida" in erro(c.chamar("hw_serial_monitor", {"porta": "ttyUSB0; reboot"}))


def test_monitor_esconde_credencial_e_limpa_sequencia_de_terminal(bancada):
    bancada["ligar"](texto=b"\x1b[31mwifi password=abc12345xyz\x1b[0m\r\n")
    r = bancada["abrir"]().chamar("hw_serial_monitor", {"porta": str(bancada["t"] / "dev/ttyUSB0"), "segundos": 1})
    assert ok(r)["legivel"] and "abc12345xyz" not in json.dumps(r) and "\\u001b" not in json.dumps(r)


# ====================================================================== nome fixo

def criar(c, b, nome="lidar", porta="ttyUSB0", **mais):
    return c.chamar("hw_udev_regra", {"acao": "criar", "nome": nome, "porta": str(b["t"] / "dev" / porta), **mais})


def test_dois_cp2102_iguais_ganham_nomes_pela_entrada_usb(bancada):
    bancada["ligar"]("ttyUSB0", entrada="1-2")
    bancada["ligar"]("ttyUSB1", entrada="1-3")
    c, t = bancada["abrir"](), bancada["t"]
    r = ok(criar(c, bancada, "lidar", "ttyUSB0"))
    assert r["por"] == "porta_usb" and "ligando em outra" in r["aviso"] and r["snapshot"]["estado"] == "criado"
    ok(criar(c, bancada, "rplidar_a1", "ttyUSB1"))
    assert os.readlink(t / "dev/lidar") == "ttyUSB0" and os.readlink(t / "dev/rplidar_a1") == "ttyUSB1"
    regras = sorted((t / "udev").iterdir())
    assert [p.name for p in regras] == ["99-gros-lidar.rules", "99-gros-rplidar_a1.rules"]
    for p in regras:
        texto = p.read_text()
        assert "RUN" not in texto and "PROGRAM" not in texto and "ID_SERIAL_SHORT" not in texto
        assert p.stat().st_mode & 0o777 == 0o644
        if UDEVADM:
            v = subprocess.run([UDEVADM, "verify", str(p)], capture_output=True, text=True)
            assert v.returncode == 0, v.stdout + v.stderr
    lista = ok(c.chamar("hw_udev_regra", {"acao": "listar"}))["regras"]
    assert [(x["nome"], os.path.basename(x["ligado_em"])) for x in lista] == [
        (n, os.path.basename(os.path.realpath(t / "dev" / p))) for n, p in (("lidar", "ttyUSB0"), ("rplidar_a1", "ttyUSB1"))]
    n = len(mudancas(bancada))
    assert "já existe" in ok(criar(c, bancada, "lidar", "ttyUSB0"))["resumo"] and len(mudancas(bancada)) == n    # repetir não muda nada


def test_serie_propria_segue_o_aparelho_em_qualquer_entrada(bancada):
    bancada["ligar"](vid="2341", pid="0043", serie="85734323930351D0E1A2")
    r = ok(criar(bancada["abrir"](), bancada, "base"))
    assert r["por"] == "serie" and 'ENV{ID_SERIAL_SHORT}=="85734323930351D0E1A2"' in r["regra"] and "ID_PATH" not in r["regra"]


@pytest.mark.parametrize("serie,generica", [("0001", True), ("", True), (None, True), ("0123456789", True), ("AAAAAAAA", True), ("00000000", True),
                                            ("0123456789ABCDEF", True), ("85734323930351D0E1A2", False), ("DN03F4KL", False)])
def test_serie_generica(serie, generica):
    from gros_mcp.ferramentas import _hardware
    assert _hardware.serie_generica(serie) is generica


def test_remover_apaga_a_regra_e_o_link(bancada):
    bancada["ligar"]()
    c, t = bancada["abrir"](), bancada["t"]
    ok(criar(c, bancada))
    r = ok(c.chamar("hw_udev_regra", {"acao": "remover", "nome": "lidar"}))
    assert not list((t / "udev").iterdir()) and not os.path.lexists(t / "dev/lidar") and r["ainda_existe_em"] is None
    (t / "udev/99-gros-dono.rules").write_text("# do dono\n")
    assert "não há regra minha" in erro(c.chamar("hw_udev_regra", {"acao": "remover", "nome": "dono"}))
    assert "não mexo" in erro(criar(c, bancada, "dono")) and (t / "udev/99-gros-dono.rules").read_text() == "# do dono\n"


@pytest.mark.parametrize("havia", [False, True])
def test_link_que_nao_aparece_desfaz_a_regra(bancada, havia):
    bancada["ligar"]("ttyUSB0", entrada="1-2")
    bancada["ligar"]("ttyUSB1", entrada="1-3")
    arq = bancada["t"] / "udev/99-gros-lidar.rules"
    if havia:
        ok(criar(bancada["abrir"](), bancada, porta="ttyUSB1"))
    antes = arq.read_text() if havia else None
    t = erro(criar(bancada["abrir"](UDEV_SURDO="1"), bancada))
    assert "não apareceu" in t and "Desfiz" in t
    assert (arq.read_text() if arq.exists() else None) == antes
    assert log(bancada, "udev.log").splitlines()[-2:] == ["control --reload", "trigger --settle --action=change --subsystem-match=tty"]


def test_regra_que_o_udev_recusa_nao_e_gravada(bancada):
    bancada["ligar"]()
    t = erro(criar(bancada["abrir"](VERIFY_RUIM="1"), bancada))
    assert "recusou a regra" in t and "Invalid key" in t and not list((bancada["t"] / "udev").iterdir()) and not mudancas(bancada)


def test_aparelho_malicioso_nao_vira_comando(bancada):
    """A série é escrita por quem fez o aparelho: aspas e RUN dentro dela não podem virar outra chave da regra."""
    from gros_mcp.ferramentas.hardware_serial import montar_regra
    from gros_mcp.registro import ErroFerramenta
    ruim = 'X", RUN+="/bin/sh -c reboot'
    bancada["ligar"](serie=ruim)
    c = bancada["abrir"]()
    assert "não há como reconhecer" in erro(criar(c, bancada, por="serie")) and not list((bancada["t"] / "udev").iterdir())
    props = {"ID_VENDOR_ID": "10c4", "ID_MODEL_ID": "ea60", "ID_PATH": "pci-0-usb-0:2:1.0", "ID_SERIAL_SHORT": "A1B2C3"}
    for campo in props:
        for valor in (ruim, "a\nRUN+=x", "*", "a|b", "$env{X}", ""):
            por = "serie" if campo == "ID_SERIAL_SHORT" else "porta_usb"
            with pytest.raises(ErroFerramenta):
                montar_regra("x", {**props, campo: valor}, por)
    assert "RUN" not in montar_regra("x", {**props, "ID_USB_INTERFACE_NUM": ruim}, "serie")


@pytest.mark.parametrize("nome", ["sda", "null", "tty5", "video0", "input", "serial", "random"])
def test_nome_do_sistema_e_recusado(bancada, nome):
    bancada["ligar"]()
    assert "nome do sistema" in erro(criar(bancada["abrir"](), bancada, nome)) and not mudancas(bancada)


def test_regra_no_nivel_1_devolve_o_comando(bancada):
    if os.geteuid() == 0:
        pytest.skip("como root o sudo não entra")
    bancada["ligar"]()
    r = criar(bancada["abrir"](SUDO_SENHA=MENSAGENS_DO_SUDO[0]), bancada)
    comando = r["structuredContent"]["comando_para_o_dono"]
    m = re.match(r"sudo install -m 0644 (\S+) (\S+) && sudo udevadm control --reload && sudo udevadm trigger$", comando)
    assert r["isError"] and m and m.group(2) == str(bancada["t"] / "udev/99-gros-lidar.rules")
    assert 'SYMLINK+="lidar"' in Path(m.group(1)).read_text() and not list((bancada["t"] / "udev").iterdir())       # o arquivo fica para o dono
    shutil.rmtree(Path(m.group(1)).parent)


# ====================================================================== placa de vídeo

def test_gpu_teste_mede_sem_gravar_e_avisa_a_diferenca(bancada):
    d = {"placas": [{"fabricante": "NVIDIA", "nome": "GTX 1650", "driver": "nvidia", "principal": True, "slot": "x"}],
         "renderizador": {"renderizador": "NVIDIA GeForce GTX 1650", "gl": 4.6, "software": False}, "sessao": "wayland",
         "escolha": {"motor": "ogre2", "software": False, "motivo": "OpenGL 4.6"}, "difere_do_gravado": "gravado ogre, medido ogre2",
         "diagnostico": [{"estado": "ok", "texto": "driver"}, {"estado": "aviso", "texto": "modeset desligado"}]}
    (bancada["t"] / "gpu.json").write_text(json.dumps(d))
    gros = bancada["t"] / "bin/gros"
    _escrever(gros, 'echo "gros $*" >> "$TESTE/gros.log"; cat "$TESTE/gpu.json"')
    c = bancada["abrir"]()
    r = ok(c.chamar("hw_gpu_teste"))
    assert log(bancada, "gros.log") == "gros hw gpu --json --nao-gravar\n" and r["motor"] == "ogre2" and r["opengl"] == 4.6
    assert r["avisos"][0] == "modeset desligado" and "gravado ogre, medido ogre2" in r["avisos"][1] and not mudancas(bancada)
    (bancada["t"] / "gpu.json").write_text(json.dumps({**d, "difere_do_gravado": None}))
    assert ok(c.chamar("hw_gpu_teste"))["avisos"] == ["modeset desligado"]
    _escrever(gros, "echo quebrou >&2; exit 1")
    assert "quebrou" in erro(c.chamar("hw_gpu_teste"))


# ====================================================================== gravar placa (de mentira)

UNO = dict(porta="ttyACM0", vid="2341", pid="0043", serie="85734323930351D0E1A2", produto="Arduino Uno")
FQBN = "arduino:avr:uno"


@pytest.fixture
def oficina(bancada):
    """bancada com um sketch e atalhos: compilar até o fim e gravar."""
    t = bancada["t"]
    sketch = t / "home/pisca"
    sketch.mkdir()
    (sketch / "pisca.ino").write_text("void setup(){} void loop(){}\n")

    def compilar(c, caminho=sketch, placa=FQBN, **mais):
        r = c.chamar("hw_firmware_gravar", {"acao": "compilar", "caminho": str(caminho), **({"placa": placa} if placa else {}), **mais})
        assert _ate(lambda: not ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))["compilacao"]["rodando"])
        return r

    def gravar(c, caminho=sketch, porta="ttyACM0", **mais):
        return c.chamar("hw_firmware_gravar", {"acao": "gravar", "caminho": str(caminho), "porta": str(t / "dev" / porta), **mais})

    def gravou():
        return [l for l in log(bancada, "placa.log").splitlines() if re.search(r" upload | -t upload|write_flash", l + " ")]
    return {**bancada, "sketch": sketch, "compilar": compilar, "gravar": gravar, "gravou": gravou}


def test_gravar_pergunta_so_na_primeira_vez_da_placa(oficina):
    oficina["ligar"](**UNO)
    c = oficina["abrir"](**_kdialog(oficina, "exit 0"))
    assert ok(oficina["compilar"](c))["placa"] == FQBN
    r = ok(oficina["gravar"](c))
    assert r["placa"] == FQBN and _ate(oficina["gravou"])
    janela = log(oficina, "kdialog.log")
    for x in ("Arduino Uno", FQBN, "pisca", "apagado", "rodas no ar"):
        assert x in janela, x
    dev, saida = oficina["t"] / "dev/ttyACM0", re.search(r"--output-dir (\S+)", log(oficina, "placa.log")).group(1)
    assert oficina["gravou"]() == [f"arduino-cli upload --port {dev} --fqbn {FQBN} --input-dir {saida} {oficina['sketch']}"]
    assert _ate(lambda: ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))["gravacao"]["estado"] == "terminou")
    (oficina["t"] / "kdialog.log").unlink()
    ok(oficina["gravar"](c))
    assert _ate(lambda: len(oficina["gravou"]()) == 2) and not log(oficina, "kdialog.log")
    (oficina["t"] / "sys/devices/pci0/usb1/1-2/serial").write_text("OUTRA5PLACA9\n")       # mesma porta, outra placa
    assert _ate(lambda: ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))["gravacao"]["estado"] == "terminou")
    ok(oficina["gravar"](c))
    assert log(oficina, "kdialog.log") and not log(oficina, "snaps.log")                    # gravar placa não muda o sistema


@pytest.mark.parametrize("caso", ["nao", "tempo", "sem_tela", "rotina"])
def test_sem_o_clique_do_dono_nada_e_gravado(oficina, caso):
    oficina["ligar"](**UNO)
    env = _kdialog(oficina, {"nao": "exit 1", "tempo": "exec sleep 20"}.get(caso, "exit 0"))
    env.update({"sem_tela": {"WAYLAND_DISPLAY": ""}, "rotina": {"GROS_ROTINA": "higiene-ros"}}.get(caso, {}))
    c = oficina["abrir"](**env)
    oficina["compilar"](c)
    for _ in range(2):                                                  # insistir não vence
        assert "não gravei" in erro(oficina["gravar"](c))
    time.sleep(0.3)
    assert oficina["gravou"]() == [] and len(pendencias(oficina)) == (0 if caso == "nao" else 1)
    assert "placas" not in json.loads((oficina["t"] / "agente/firmware/estado.json").read_text())


def test_serie_generica_pergunta_de_novo_quando_a_placa_sai(oficina):
    oficina["ligar"]("ttyUSB0", serie="0001", vez="7")
    c = oficina["abrir"](**_kdialog(oficina, "exit 0"))
    oficina["compilar"](c)
    ok(oficina["gravar"](c, porta="ttyUSB0"))
    assert "até ela ser desligada" in log(oficina, "kdialog.log") and _ate(oficina["gravou"])
    (oficina["t"] / "kdialog.log").unlink()
    assert _ate(lambda: ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))["gravacao"]["estado"] == "terminou")
    ok(oficina["gravar"](c, porta="ttyUSB0"))
    assert not log(oficina, "kdialog.log")
    assert _ate(lambda: ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))["gravacao"]["estado"] == "terminou")
    oficina["ligar"]("ttyUSB0", serie="0001", vez="9")                  # tirou e pôs: pode ser outra igual
    ok(oficina["gravar"](c, porta="ttyUSB0"))
    assert log(oficina, "kdialog.log")


def test_placa_trocada_com_a_pergunta_na_tela_nao_e_gravada(oficina):
    oficina["ligar"](**UNO)
    serie = oficina["t"] / "sys/devices/pci0/usb1/1-2/serial"
    c = oficina["abrir"](**_kdialog(oficina, f"echo OUTRA5PLACA9 > {serie}; exit 0"))
    oficina["compilar"](c)
    assert "não é mais a que você confirmou" in erro(oficina["gravar"](c)) and oficina["gravou"]() == []


def test_so_grava_o_que_compilou(oficina):
    oficina["ligar"](**UNO)
    env = _kdialog(oficina, "exit 0")
    c = oficina["abrir"](**env)
    assert "compile antes" in erro(oficina["gravar"](c))
    oficina["compilar"](c)
    assert "compile antes" in erro(oficina["gravar"](c, placa="arduino:avr:mega"))         # compilado para outra placa
    futuro = time.time() + 5
    os.utime(oficina["sketch"] / "pisca.ino", (futuro, futuro))
    assert "pisca.ino mudou depois" in erro(oficina["gravar"](c))
    os.utime(oficina["sketch"] / "pisca.ino", (1, 1))
    (oficina["t"] / "agente/firmware/saida/velho").write_text("")
    oficina["compilar"](c)
    assert "havia sobra" not in log(oficina, "placa.log")
    c2 = oficina["abrir"](**env, SEM_NUCLEO="1")
    c2.chamar("hw_firmware_gravar", {"acao": "compilar", "caminho": str(oficina["sketch"]), "placa": FQBN})
    assert _ate(lambda: not ok(c2.chamar("hw_firmware_gravar", {"acao": "estado"}))["compilacao"]["rodando"])
    assert "gros dev arduino preparar" in ok(c2.chamar("hw_firmware_gravar", {"acao": "estado"}))["dica"]
    assert "não terminou bem" in erro(oficina["gravar"](c2)) and oficina["gravou"]() == [] and not log(oficina, "kdialog.log")


def test_gravar_com_a_porta_ocupada_ou_sem_porta(oficina):
    placa = oficina["ligar"](**UNO)
    c = oficina["abrir"](**_kdialog(oficina, "exit 0"))
    oficina["compilar"](c)
    dono = os.open(placa.nome, os.O_RDWR | os.O_NOCTTY)
    try:
        assert "em uso por" in erro(oficina["gravar"](c))
    finally:
        os.close(dono)
    assert "falta dizer: porta" in erro(c.chamar("hw_firmware_gravar", {"acao": "gravar", "caminho": str(oficina["sketch"])}))
    assert not log(oficina, "kdialog.log") and oficina["gravou"]() == []


def test_platformio_hex_e_bin(oficina):
    oficina["ligar"](**UNO)
    c, casa, dev = oficina["abrir"](**_kdialog(oficina, "exit 0")), oficina["t"] / "home", oficina["t"] / "dev/ttyACM0"
    fim = lambda: _ate(lambda: ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))["gravacao"]["estado"] == "terminou")  # noqa: E731
    pio = casa / "robo"
    pio.mkdir()
    (pio / "platformio.ini").write_text("[env:esp32dev]\n")
    ok(oficina["compilar"](c, pio, "esp32dev"))
    ok(oficina["gravar"](c, pio))
    assert fim() and oficina["gravou"]()[-1] == f"pio run -d {pio} -e esp32dev -t upload --upload-port {dev}"
    (casa / "a.hex").write_text(":00000001FF\n")
    assert "diga a placa" in erro(oficina["gravar"](c, casa / "a.hex"))
    (oficina["t"] / "placas.json").write_text(json.dumps({"detected_ports": [{"port": {"address": str(dev)}, "matching_boards": [{"fqbn": FQBN}]}]}))
    ok(oficina["gravar"](c, casa / "a.hex"))                            # agora o arduino-cli reconhece a placa ligada
    assert fim() and oficina["gravou"]()[-1] == f"arduino-cli upload --port {dev} --fqbn {FQBN} --input-file {casa / 'a.hex'}"
    (casa / "a.bin").write_bytes(b"\xe9\x03\x02\x20" + bytes(60))
    (casa / "outro.bin").write_bytes(b"\x7fELF")
    assert "endereco" in erro(oficina["gravar"](c, casa / "a.bin"))
    assert "não parece imagem de ESP32" in erro(oficina["gravar"](c, casa / "outro.bin", endereco="0x0"))
    ok(oficina["gravar"](c, casa / "a.bin", endereco="0x10000"))
    assert fim() and oficina["gravou"]()[-1] == f"esptool --port {dev} write_flash 0x10000 {casa / 'a.bin'}"
    assert "já está compilado" in erro(c.chamar("hw_firmware_gravar", {"acao": "compilar", "caminho": str(casa / "a.hex")}))
    assert "não reconheço" in erro(c.chamar("hw_firmware_gravar", {"acao": "compilar", "caminho": str(casa)}))


def test_parar_derruba_a_compilacao(oficina):
    c = oficina["abrir"](DEMORA="60")
    ok(c.chamar("hw_firmware_gravar", {"acao": "compilar", "caminho": str(oficina["sketch"] / "pisca.ino"), "placa": FQBN}))
    r = ok(c.chamar("hw_firmware_gravar", {"acao": "parar"}))
    assert r["compilacao"]["estado"] == "parada" and r["gravacao"]["rodando"] is False
    oficina["ligar"](**UNO)
    assert "não terminou bem" in erro(oficina["gravar"](c))


# ====================================================================== com o arduino-cli de verdade, numa placa de mentira

class UnoDeMentira(Placa):
    """O carregador de um Uno (optiboot, STK500 v1) do outro lado do pty: guarda na memória o que o avrdude gravar."""

    def __init__(self, porta):
        self.flash, self.endereco, self.trabalhos = bytearray(b"\xff" * 32768), 0, 0
        super().__init__(porta, b"", 115200)

    def _byte(self):
        while self.viva:
            try:
                b = os.read(self.mestre, 1)
                if b:
                    return b[0]
            except OSError:
                pass
            time.sleep(0.0005)
        raise EOFError

    def _falar(self):
        extra = {0x41: 1, 0x42: 20, 0x45: 5, 0x55: 2, 0x56: 4}           # bytes de argumento de cada ordem
        try:
            while True:
                ordem, dados, volta = self._byte(), b"", b""
                if ordem in (0x64, 0x74):                                # gravar e ler página: tamanho, tipo e (gravar) os dados
                    alto, baixo, _ = self._byte(), self._byte(), self._byte()
                    n = alto << 8 | baixo
                    if ordem == 0x64:
                        dados = bytes(self._byte() for _ in range(n))
                        self.flash[self.endereco:self.endereco + n] = dados
                    else:
                        volta = bytes(self.flash[self.endereco:self.endereco + n])
                else:
                    dados = bytes(self._byte() for _ in range(extra.get(ordem, 0)))
                if self._byte() != 0x20:
                    continue
                if ordem == 0x55:
                    self.endereco = (dados[0] | dados[1] << 8) * 2
                elif ordem == 0x75:
                    volta = b"\x1e\x95\x0f"                              # ATmega328P
                elif ordem in (0x41, 0x56):
                    volta = b"\x04" if ordem == 0x41 else b"\x00"
                elif ordem == 0x51:
                    self.trabalhos += 1
                os.write(self.mestre, b"\x14" + volta + b"\x10")
        except EOFError:
            pass


ARDUINO_REAL = os.environ.get("GROS_TESTE_ARDUINO", "")                 # bin/arduino-cli e dados/ com o núcleo arduino:avr


@pytest.mark.skipif(not ARDUINO_REAL, reason="diga em GROS_TESTE_ARDUINO a pasta com bin/arduino-cli e dados/ (arduino:avr)")
def test_arduino_cli_de_verdade_grava_o_uno_de_mentira(oficina):
    t = oficina["t"]
    oficina["ligar"](**UNO).fechar()
    (t / "dev/ttyACM0").unlink()
    placa = UnoDeMentira(t / "dev/ttyACM0")
    (t / "bin/arduino-cli").unlink()
    (t / "bin/arduino-cli").symlink_to(Path(ARDUINO_REAL) / "bin/arduino-cli")
    (oficina["sketch"] / "pisca.ino").write_text("void setup(){pinMode(13,OUTPUT);}\nvoid loop(){digitalWrite(13,!digitalRead(13));delay(500);}\n")
    c = oficina["abrir"](**_kdialog(oficina, "exit 0"), ARDUINO_DIRECTORIES_DATA=f"{ARDUINO_REAL}/dados",
                         ARDUINO_DIRECTORIES_DOWNLOADS=f"{ARDUINO_REAL}/baixados", ARDUINO_UPDATER_ENABLE_NOTIFICATION="false")
    try:
        estado = lambda: ok(c.chamar("hw_firmware_gravar", {"acao": "estado"}))  # noqa: E731
        ok(c.chamar("hw_firmware_gravar", {"acao": "compilar", "caminho": str(oficina["sketch"]), "placa": FQBN}))
        assert _ate(lambda: not estado()["compilacao"]["rodando"], 180) and estado()["compilacao"]["estado"] == "terminou", estado()
        ok(oficina["gravar"](c))
        assert _ate(lambda: not estado()["gravacao"]["rodando"], 60) and estado()["gravacao"]["estado"] == "terminou", estado()
    finally:
        placa.fechar()
    hexa = (t / "agente/firmware/saida/pisca.ino.hex").read_text().split()
    imagem = b"".join(bytes.fromhex(l[9:-2]) for l in hexa if l[7:9] == "00")
    assert len(imagem) > 500 and bytes(placa.flash[:len(imagem)]) == imagem and placa.trabalhos >= 1
