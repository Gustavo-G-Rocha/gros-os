# Laboratório em QEMU (ADR 0051): lab/qemu/vm.py contra um QMP e uma serial de mentira, o contrato com o lab/vbox/vm.py,
# e o caminho até as máquinas do GitHub (ponte, na-nuvem.sh, nuvem.py) sem rede.
import argparse
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
so_linux = pytest.mark.skipif(not hasattr(socket, "AF_UNIX") or os.name == "nt", reason="precisa de socket Unix")


def carregar(nome, arq):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / arq)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def vm(monkeypatch):
    """O vm.py do QEMU numa pasta curta (caminho de socket tem limite de 108 letras), com a VM "x" ligada de mentira."""
    m = carregar("vm_qemu", "lab/qemu/vm.py")
    d = Path(tempfile.mkdtemp(prefix="gl"))
    monkeypatch.setattr(m, "LAB", d)
    monkeypatch.setattr(m, "estado", lambda _n: "running")
    monkeypatch.setattr(m, "time", types.SimpleNamespace(time=time.time, strftime=time.strftime, sleep=lambda _s: None))
    m.pasta("x").mkdir(parents=True)
    yield m
    shutil.rmtree(d, ignore_errors=True)


def chamar(m, *args):
    """Como na linha de comando."""
    antes, sys.argv = sys.argv, ["vm.py", *args]
    try:
        m.main()
    finally:
        sys.argv = antes


class QemuDeMentira:
    """Atende o qmp.sock: saudação, um aviso no meio de cada resposta (o QEMU manda quando quer) e o que foi pedido em .pedidos."""

    def __init__(self, arq, erro=None):
        self.pedidos, self.erro, self.respostas = [], erro or {}, {}
        self.s = socket.socket(socket.AF_UNIX)
        self.s.bind(str(arq))
        self.s.listen(5)
        threading.Thread(target=self.atender, daemon=True).start()

    def atender(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            f = c.makefile("rwb")
            f.write(b'{"QMP": {"version": {}}}\n'); f.flush()
            for linha in f:
                p = json.loads(linha)
                self.pedidos.append((p["execute"], p.get("arguments", {})))
                if p["execute"] == "screendump":
                    Path(p["arguments"]["filename"]).write_bytes(b"\x89PNG")
                f.write(b'{"event": "RTC_CHANGE", "data": {}}\n')
                f.write(json.dumps({"error": {"desc": self.erro[p["execute"]]}} if p["execute"] in self.erro
                                   else {"return": self.respostas.get(p["execute"], {})}).encode() + b"\n")
                f.flush()

    def teclas(self):
        """[(código, aperta?)] na ordem em que chegaram."""
        return [(e["data"]["key"]["data"], e["data"]["down"]) for c, a in self.pedidos if c == "input-send-event"
                for e in a["events"] if e["type"] == "key"]


@pytest.fixture
def qemu(vm):
    q = QemuDeMentira(vm.pasta("x") / "qmp.sock")
    yield q
    q.s.close()


# ---------------------------------------------------------------- contrato entre os dois vm.py

def analisador_de(monkeypatch, arq):
    class Pegou(Exception):
        pass

    def para(self, *_a, **_k):
        raise Pegou(self)
    m = carregar("vm_contrato", arq)
    with monkeypatch.context() as mp:
        mp.setattr(argparse.ArgumentParser, "parse_args", para)
        with pytest.raises(Pegou) as e:
            m.main()
    return e.value.args[0]


def test_os_dois_vm_py_tem_a_mesma_linha_de_comando(monkeypatch):
    def retrato(arq):
        sub = next(a for a in analisador_de(monkeypatch, arq)._actions if isinstance(a, argparse._SubParsersAction))
        return {nome: [(a.dest, a.option_strings, a.nargs, a.type, a.choices, a.default, a.required) for a in p._actions]
                for nome, p in sub.choices.items() if not nome.startswith("_")}
    vbox, qemu = retrato("lab/vbox/vm.py"), retrato("lab/qemu/vm.py")
    assert vbox == qemu
    assert {"criar", "ligar", "desligar", "destruir", "iso", "tela", "teclas", "tecla", "clicar", "serial", "esperar", "shell",
            "estado", "listar", "pausar", "retomar", "clonar", "snapshot"} == set(qemu)


def test_o_roteiro_escolhe_o_vm_py(monkeypatch):
    monkeypatch.syspath_prepend(str(RAIZ / "lab" / "vbox"))
    r = carregar("roteiro_escolha", "lab/vbox/roteiro.py")
    monkeypatch.delenv("GROS_LAB_VM", raising=False)
    monkeypatch.delenv("GROS_LAB", raising=False)
    assert r.programa_vm() == RAIZ / "lab" / ("vbox" if os.name == "nt" else "qemu") / "vm.py"
    # os dois leem o mesmo serial.log: sem GROS_LAB, a pasta padrão tem de ser a mesma
    assert carregar("roteiro_pasta", "lab/vbox/roteiro.py").LAB == carregar("vm_pasta", r.programa_vm().relative_to(RAIZ)).LAB
    for qual in ("vbox", "qemu"):
        monkeypatch.setenv("GROS_LAB_VM", qual)
        assert r.programa_vm() == RAIZ / "lab" / qual / "vm.py" and r.programa_vm().exists()
    monkeypatch.setenv("GROS_LAB_VM", "vmware")
    with pytest.raises(SystemExit, match="vmware"):
        r.programa_vm()


@pytest.mark.parametrize("fim, chegou", [("gros login: ", True), ("[    3.1] Kernel panic - not syncing: Attempted to kill init!", False),
                                         ("Press Enter for maintenance", False),
                                         ("error: ../linux.c:510:you need to load the kernel first.", False), ("Reached target login-prompts", None)])
def test_boot_que_parou_nao_gasta_a_espera_toda(monkeypatch, tmp_path, fim, chegou):
    monkeypatch.setenv("GROS_LAB", str(tmp_path))
    r = carregar("roteiro_login", "lab/vbox/roteiro.py")
    comum = carregar("vm_comum_login", "lab/vm_comum.py")
    (tmp_path / "serial.log").write_text(f"GNU GRUB\r\n{fim}")
    esperas = []

    def vm(cmd, _nome, regex, _t, espera, **_k):                    # o "esperar" de verdade, sem o processo
        assert cmd == "esperar" and float(espera) == 1
        m = comum.esperar(tmp_path, regex, 1, passo=0.1)
        esperas.append(m)
        return types.SimpleNamespace(returncode=0 if m else 1, stdout=f"{m.group(0)}\n" if m else "")
    monkeypatch.setattr(r, "vm", vm)
    assert r.Roteiro("t", "x").esperar_login(1) is bool(chegou)
    assert bool(esperas[0]) is (chegou is not None)                 # parou de vez: soube na hora, sem esgotar o tempo


def test_escolhe_o_snapshot_no_menu_do_grub(monkeypatch, tmp_path):
    """O menu como o GRUB o desenha na serial (visto na VM em 22/12/2026): 80 colunas, e a descrição do snapshot cortada."""
    monkeypatch.setenv("GROS_LAB", str(tmp_path))
    monkeypatch.syspath_prepend(str(RAIZ / "lab" / "vbox"))
    rollback = carregar("rollback", "lab/vbox/testar-rollback.py")
    roteiro = sys.modules["roteiro"]
    monkeypatch.setattr(roteiro, "LAB", tmp_path)
    monkeypatch.setattr(roteiro, "time", types.SimpleNamespace(time=time.time, sleep=lambda _s: None))
    log = tmp_path / "vms/gros-lab-x/serial.log"
    log.parent.mkdir(parents=True)
    for rotulo, *_ in rollback.CASOS.values():
        def foto(n, texto):
            return f"| 2026-12-22 17:32:04 | @snapshots/{n}/snapshot | single | {texto}"
        menus = [["GROS GNU/Linux", "Advanced options for GROS GNU/Linux", "Snapshots do GROS"],
                 ["|         Date        |        Snapshot       |  Type  |      Description         |", foto(12, "outro"), foto(11, rotulo), foto(1, "GROS")],
                 ["   vmlinuz-7.0.0-56-generic & initrd.img-7.0.0-56-generic"]]
        onde, entrou = [0, 0], []

        def desenha():
            linhas = [x if len(x) <= 75 else x[:74] + ">" for x in menus[onde[0]]]
            with open(log, "ab") as f:
                f.write(("\x1b[H\x1b[J" + "".join(f"\x1b[{5 + i};2H|{'*' if i == onde[1] else ' '}{x}" for i, x in enumerate(linhas))).encode())

        def vm(cmd, _nome, *args, **_k):
            if cmd == "tecla" and args[0] == "down":
                onde[1] = min(onde[1] + 1, len(menus[onde[0]]) - 1)
                desenha()
            elif cmd == "serial" and args == ("\\r",):
                entrou.append(menus[onde[0]][onde[1]])
                if onde[0] < 2:
                    onde[:] = [onde[0] + 1, 0]
                    desenha()
        monkeypatch.setattr(roteiro, "vm", vm)
        monkeypatch.setattr(rollback, "vm", vm)
        log.write_bytes(b"")
        desenha()
        chamou = []
        r = roteiro.Roteiro("t", "x")
        monkeypatch.setattr(r, "esperar_login", lambda _t: False)
        monkeypatch.setattr(r, "sh", lambda *_a: (0, ""))
        monkeypatch.setattr(rollback, "reiniciar_na_marra", lambda _r: None)
        monkeypatch.setattr(rollback, "entrar", lambda _r: chamou.append(1))
        rollback.caso(r, next(k for k, v in rollback.CASOS.items() if v[0] == rotulo))
        assert entrou == ["Snapshots do GROS", foto(11, rotulo), menus[2][0]] and len(chamou) == 2


@pytest.mark.parametrize("entra, passou", [(False, True), (True, False)])
def test_login_que_nao_deixa_entrar_conta_como_quebrado(monkeypatch, tmp_path, entra, passou):
    """Com o /etc estragado, o "login:" aparece na serial e ninguém entra (visto na VM em 22/12/2026)."""
    monkeypatch.setenv("GROS_LAB", str(tmp_path))
    monkeypatch.syspath_prepend(str(RAIZ / "lab" / "vbox"))
    rollback = carregar("rollback_login", "lab/vbox/testar-rollback.py")
    monkeypatch.setattr(sys.modules["roteiro"], "LAB", tmp_path)

    class R(rollback.Roteiro):
        def __init__(self):
            super().__init__("t", "x")
            self.entradas = 0

        def esperar_login(self, _t): return True
        def sh(self, *_a): return 0, ""
        def captura(self, *_a): pass
        def tela_grub(self): return []
        def escolher_no_grub(self, *_a): pass

        def entrar_pela_serial(self, *_a):
            self.entradas += 1
            if self.entradas == 1 and not entra:                    # a primeira é a do sistema quebrado
                raise rollback.Parou("o shell da serial não respondeu depois do login")
    monkeypatch.setattr(rollback, "reiniciar_na_marra", lambda _r: None)
    r = R()
    rollback.caso(r, "etc")
    assert r.ok is passou and r.entradas == 3


def test_teclado_do_virtualbox_nao_mudou(monkeypatch):
    m = carregar("vm_vbox", "lab/vbox/vm.py")
    idas = []
    monkeypatch.setattr(m, "vb", lambda *a, **_k: idas.append(a))
    chamar(m, "teclas", "x", "aB/~", "--abnt2")
    chamar(m, "tecla", "x", "ctrl+alt+del", "--pausa", "0")
    assert idas[0] == ("controlvm", "gros-lab-x", "keyboardputscancode", *"1e 9e 2a 30 b0 aa 73 f3 28 a8 39 b9".split())
    assert idas[1][3:] == tuple("1d 38 e0 53 e0 d3 b8 9d".split())


# ---------------------------------------------------------------- tela, teclado e mouse pelo QMP

@so_linux
def test_combinacao_aperta_na_ordem_e_solta_ao_contrario(vm, qemu):
    chamar(vm, "tecla", "x", "ctrl+altgr+del", "enter")
    assert qemu.teclas() == [(0x1D, True), (0xB8, True), (0xD3, True), (0xD3, False), (0xB8, False), (0x1D, False),
                             (0x1C, True), (0x1C, False)]
    with pytest.raises(SystemExit, match="hiper"):
        chamar(vm, "tecla", "x", "hiper+a")


@so_linux
def test_texto_nos_dois_teclados(vm, qemu):
    def digitado(*args):
        qemu.pedidos.clear()
        chamar(vm, "teclas", "x", *args)
        return [c for c, aperta in qemu.teclas() if aperta]
    assert digitado("aZ9-") == digitado("aZ9-", "--abnt2") == [0x1E, 0x2A, 0x2C, 0x0A, 0x0C]
    assert digitado("/;") == [0x35, 0x27] and digitado("/;", "--abnt2") == [0x73, 0x35]
    assert digitado("@~") == [0x2A, 0x03, 0x2A, 0x29]
    assert digitado("~ç", "--abnt2") == [0x28, 0x39, 0x27]          # tecla morta: o espaço faz sair o til
    with pytest.raises(SystemExit, match="US para 'ç'"):
        chamar(vm, "teclas", "x", "ç")


def test_o_teclado_americano_escreve_todo_o_ascii():
    m = carregar("vm_us", "lab/qemu/vm.py")
    vistos = {tuple(m.comum.codigos_do_texto(chr(c), m.US, "US")) for c in range(32, 127)}
    assert len(vistos) == 95                                        # nenhum falta e nenhum repete a tecla de outro


@so_linux
def test_clique_na_posicao_da_tela(vm, qemu):
    chamar(vm, "clicar", "x", "334", "105", "--botao", "dir", "--vezes", "2")
    um = [p[1]["events"] for p in qemu.pedidos if p[0] == "input-send-event"]
    assert len(um) == 6 and um[:3] == um[3:]                        # vai até lá, aperta e solta, duas vezes
    x, y = (e["data"]["value"] for e in um[0])
    assert (x * 1280 // 32768, y * 800 // 32768) == (334, 105)      # a conta que o kernel da VM faz na volta
    assert [e[0]["data"] for e in um[1:3]] == [{"down": True, "button": "right"}, {"down": False, "button": "right"}]
    with pytest.raises(SystemExit, match="fora da tela"):
        chamar(vm, "clicar", "x", "1280", "10")


@so_linux
def test_captura_sai_em_png_no_caminho_pedido(vm, qemu, tmp_path, capsys):
    chamar(vm, "tela", "x", str(tmp_path / "a.png"))
    assert (tmp_path / "a.png").exists() and ("screendump", {"filename": str(tmp_path / "a.png"), "format": "png"}) in qemu.pedidos
    chamar(vm, "tela", "x")
    assert Path(capsys.readouterr().out.splitlines()[-1]).parent == vm.pasta("x") / "telas"


@so_linux
def test_recusa_do_qemu_vira_erro(vm):
    q = QemuDeMentira(vm.pasta("x") / "qmp.sock", erro={"screendump": "no surface"})
    with pytest.raises(SystemExit, match="no surface"):
        chamar(vm, "tela", "x")
    q.s.close()


@so_linux
def test_trocar_a_iso_com_a_vm_ligada_e_na_proxima_vez(vm, qemu, tmp_path):
    vm.guardar("x", {"nome": "gros-lab-x", "iso": ""})
    (tmp_path / "a.iso").write_bytes(b"x")
    chamar(vm, "iso", "x", str(tmp_path / "a.iso"))
    assert qemu.pedidos[-1][0] == "blockdev-change-medium" and vm.ficha("x")["iso"] == str(tmp_path / "a.iso")
    chamar(vm, "iso", "x", "nenhuma")
    assert qemu.pedidos[-1][0] == "eject" and vm.ficha("x")["iso"] == ""
    with pytest.raises(SystemExit, match="arquivo comum"):          # aparelho do PC nunca
        chamar(vm, "iso", "x", "/dev/null")


@so_linux
def test_pausar_so_vale_com_a_memoria_inteira_no_disco(vm, qemu, monkeypatch):
    d, mortas = vm.pasta("x"), []
    monkeypatch.setattr(vm, "matar", mortas.append)
    (d / "pausando.estado").write_text("memória")                    # o que o QEMU gravaria
    qemu.respostas["query-migrate"] = {"status": "failed", "error-desc": "disco cheio"}
    with pytest.raises(SystemExit, match="failed disco cheio"):
        chamar(vm, "pausar", "x")
    assert qemu.pedidos[-1][0] == "cont" and not mortas and not list(d.glob("*.estado"))     # segue ligada
    (d / "pausando.estado").write_text("memória")
    qemu.respostas["query-migrate"] = {"status": "completed"}
    chamar(vm, "pausar", "x")
    assert mortas == ["gros-lab-x"] and (d / "pausada.estado").exists()
    assert [c for c, _ in qemu.pedidos if c in ("stop", "migrate", "cont")][-2:] == ["stop", "migrate"]


@so_linux
def test_snapshot_volta_disco_uefi_e_log(vm, qemu, monkeypatch, capsys):
    d, img = vm.pasta("x"), []
    vm.guardar("x", {"nome": "gros-lab-x"})
    monkeypatch.setattr(vm, "qemu_img", lambda *a: img.append(a[:3]))
    monkeypatch.setattr(vm, "matar", lambda _n: None)
    (d / "vars.fd").write_text("antes")
    chamar(vm, "snapshot", "x", "tirar", "limpo")                    # com a VM ligada, pelo QMP
    assert qemu.pedidos[-1] == ("blockdev-snapshot-internal-sync", {"device": "disco", "name": "s1"})
    monkeypatch.setattr(vm, "estado", lambda _n: "poweroff")
    chamar(vm, "snapshot", "x", "tirar", "com espaço")
    (d / "vars.fd").write_text("depois"); (d / "serial.log").write_text("login: ")
    chamar(vm, "snapshot", "x", "voltar", "limpo")
    assert img == [("snapshot", "-c", "s2"), ("snapshot", "-a", "s1")]
    assert (d / "vars.fd").read_text() == "antes" and (d / "serial.log").read_text() == ""
    chamar(vm, "snapshot", "x", "apagar", "limpo")
    capsys.readouterr()
    chamar(vm, "snapshot", "x", "listar")
    assert capsys.readouterr().out == "com espaço\n" and not (d / "vars-s1.fd").exists()
    for acao, rotulo, porque in (("tirar", "com espaço", "já tem"), ("voltar", "limpo", "não tem"), ("tirar", None, "diga o rótulo")):
        with pytest.raises(SystemExit, match=porque):
            chamar(vm, "snapshot", "x", acao, *([rotulo] if rotulo else []))


def test_nome_de_vm_nao_vira_caminho():
    m = carregar("vm_nome", "lab/qemu/vm.py")
    for ruim in ("../iso", "x/../../iso", "gros-lab-x/../gros-forja"):
        with pytest.raises(SystemExit, match="inválido"):
            chamar(m, "destruir", ruim)


# ---------------------------------------------------------------- serial

@so_linux
def test_shell_pela_serial_devolve_saida_e_codigo(vm, capsys):
    """Um sistema de mentira na ponta do cano: roda o que chega e escreve no serial.log, como o QEMU faria."""
    os.mkfifo(vm.pasta("x") / "entrada")
    ponta = os.open(vm.pasta("x") / "entrada", os.O_RDWR)            # como o ligar(): a ponta que o QEMU herda
    log = vm.pasta("x") / "serial.log"
    log.write_bytes(b"login: \r\n")

    def sistema():
        sh = subprocess.Popen(["bash"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        for _ in range(2):
            sh.stdin.write(os.read(ponta, 65536)); sh.stdin.flush()
            for l in sh.stdout:
                with open(log, "ab") as f:
                    f.write(l.replace(b"\n", b"\r\n"))
                if b"__FIM_" in l:
                    break
        sh.stdin.close()
    fio = threading.Thread(target=sistema, daemon=True)
    fio.start()
    vm.comum.time = types.SimpleNamespace(time=time.time, sleep=lambda _s: None)
    for comando, codigo, saida in (("echo olá; echo 'duas  linhas'; exit 3", 3, "olá\nduas  linhas\n"), ("true", 0, "\n")):
        with pytest.raises(SystemExit) as e:
            chamar(vm, "shell", "x", comando, "--tempo", "20")
        assert e.value.code == codigo and capsys.readouterr().out == saida
    fio.join(10)
    os.close(ponta)


def test_esperar_desiste_quando_a_vm_desliga(tmp_path):
    m = carregar("vm_comum_teste", "lab/vm_comum.py")
    (tmp_path / "serial.log").write_bytes("boot\r\nPower down\r\n".encode())
    assert m.esperar(tmp_path, "Power down", 5, viva=lambda: False)          # o que ela escreveu ao apagar ainda vale
    t0 = m.time.time()
    assert m.esperar(tmp_path, "login:", 60, viva=lambda: False) is None and m.time.time() - t0 < 5


# ---------------------------------------------------------------- a máquina criada

def ficha(**muda):
    return {"nome": "gros-lab-x", "ram": 4096, "cpus": 2, "firmware": "uefi", "secureboot": False, "cpu": "host",
            "video": "virtio", "iso": "/isos/gros.iso", **muda}


def linha(m, monkeypatch, **muda):
    monkeypatch.setattr(m, "firmware", lambda sb: (Path("/ovmf/sb.fd" if sb else "/ovmf/comum.fd"), None))
    return " ".join(m.argumentos(ficha(**muda), Path("/lab/x"))).replace("\\", "/")


def test_a_linha_do_qemu(monkeypatch):
    m = carregar("vm_linha", "lab/qemu/vm.py")
    uefi, sb, bios = (linha(m, monkeypatch, **x) for x in ({}, {"secureboot": True}, {"firmware": "bios", "video": "std", "iso": ""}))
    for x in (uefi, sb, bios):
        assert "accel=kvm" in x and "xres=1280,yres=800" in x and "/dev/" not in x
        assert "append=on,input-path=" in x                         # o roteiro esvazia o serial.log com a VM ligada
        assert x.index("ide-hd") and "bus=ide.0,rotation_rate=1,bootindex=2" in x and "bus=ide.1,bootindex=1" in x
    assert "/ovmf/comum.fd" in uefi and "smm=off" in uefi and "file=/lab/x/vars.fd" in uefi
    assert "/ovmf/sb.fd" in sb and "smm=on" in sb and "property=secure,value=on" in sb
    assert "pflash" not in bios and "iso" not in bios.replace("isa-serial", "")


@so_linux
def test_criar_pelos_perfis_do_lab(monkeypatch, tmp_path, capsys):
    m = carregar("vm_criar", "lab/qemu/vm.py")
    monkeypatch.setattr(m, "LAB", tmp_path / "lab")
    monkeypatch.setattr(m, "OVMF", tmp_path)
    monkeypatch.setattr(m, "KVM", tmp_path / "kvm")
    for f in ("OVMF_CODE_4M.fd", "OVMF_VARS_4M.fd", "OVMF_CODE_4M.ms.fd", "OVMF_VARS_4M.ms.fd", "a.iso"):
        (tmp_path / f).write_text(f)
    criou = []
    monkeypatch.setattr(m.subprocess, "run", lambda c, **_k: criou.append(c) or types.SimpleNamespace(returncode=0))
    with pytest.raises(SystemExit, match="kvm.*sem virtualização"):
        chamar(m, "criar", "a", "--perfil", "a-normal")
    assert not (tmp_path / "lab").exists()
    (tmp_path / "kvm").write_text("")
    chamar(m, "criar", "sb", "--perfil", "a-normal", "--secureboot", "--ram", "4096", "--cpus", "2", "--iso", str(tmp_path / "a.iso"))
    assert (m.pasta("sb") / "vars.fd").read_text() == "OVMF_VARS_4M.ms.fd"
    assert m.ficha("sb") == ficha(nome="gros-lab-sb", secureboot=True, iso=str(tmp_path / "a.iso"))
    assert "gros-lab-sb: 2 vCPU · 4096 MB · 64 GB · uefi + Secure Boot" in capsys.readouterr().out
    chamar(m, "criar", "b", "--perfil", "b-simulado")               # o note B: sem AVX2, BIOS
    assert {"cpu": "IvyBridge", "firmware": "bios", "ram": 8192}.items() <= m.ficha("b").items()
    assert criou[-1][-2:] == [str(m.pasta("b") / "disco.qcow2"), "128G"]
    for ruim, porque in ((["sb", "--perfil", "a-normal"], "já existe"), (["c", "--perfil", "nada"], "perfil desconhecido"),
                         (["c", "--perfil", "a-normal", "--iso", "/dev/null"], "arquivo comum")):
        with pytest.raises(SystemExit, match=porque):
            chamar(m, "criar", *ruim)
    assert m.estado("sb") == "poweroff" and m.estado("c") == "inexistente"


# ---------------------------------------------------------------- até o GitHub e de volta

@pytest.fixture
def ponte():
    return carregar("ponte_qemu", "forja/ponte.py")


def test_a_ponte_antiga_continua_entendendo_o_modelo(ponte):
    """Quem atende a forja relê o ponte.yml da pasta principal com o programa velho na memória: marca nova quebraria todo pedido."""
    import re
    assert set(re.findall(r"@[A-Z]+@", ponte.MODELO.read_text(encoding="utf-8"))) == {"@ID@", "@PERM@", "@LIMITE@", "@COMANDO@", "@PACOTES@", "@TRAZ@"}
    comum = ponte.workflow("x", "make teste")
    assert "qemu" not in comum and "maquina de VM" not in comum


def test_a_chave_so_entra_no_passo_que_baixa_a_iso(ponte):
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load(ponte.workflow("vm-x", "bash lab/qemu/na-nuvem.sh rodar 'testar-iso.py ISO'", 30, ["vm.tar.gz"], "ponte-iso-lite"))
    passos = {p.get("name", "checkout"): p for p in d["jobs"]["rodar"]["steps"]}
    assert list(passos) == ["checkout", "preparo", "maquina de VM", "iso", "comando", "guarda"]
    assert [n for n, p in passos.items() if "GH_TOKEN" in p.get("env", {})] == ["preparo", "iso", "guarda"]
    assert "na-nuvem" not in passos["iso"]["run"] and "python" not in passos["iso"]["run"] and "ponte-iso-lite" in passos["iso"]["run"]
    assert "qemu-system-x86" in passos["preparo"]["run"] and "lintian" not in passos["preparo"]["run"]
    assert subprocess.run(["bash", "-n"], input=passos["iso"]["run"].encode()).returncode == 0
    with pytest.raises(ValueError):
        ponte.workflow("x", "true", iso='a"; rm -rf /')


@so_linux
def test_o_passo_da_iso_junta_as_partes_e_confere(ponte, tmp_path):
    yaml = pytest.importorskip("yaml")
    run = next(p["run"] for p in yaml.safe_load(ponte.workflow("x", "true", iso="r"))["jobs"]["rodar"]["steps"] if p.get("name") == "iso")
    release, bin_, destino = tmp_path / "release", tmp_path / "bin", tmp_path / "iso"
    for d in (release, bin_, destino):
        d.mkdir()
    (release / "gros-lite.iso.parte00").write_bytes(b"um-"); (release / "gros-lite.iso.parte01").write_bytes(b"dois")
    (release / "iso.log.gz").write_bytes(b"nada")
    soma = subprocess.run("printf um-dois | sha256sum", shell=True, capture_output=True, text=True).stdout.split()[0]
    (release / "gros-lite.iso.sha256").write_text(f"{soma}  gros-lite.iso\n")
    (bin_ / "gh").write_text(f"""#!/bin/bash
cd {release}
if [ "$2" = view ]; then ls; exit; fi
while [ $# -gt 0 ]; do case "$1" in --pattern) p=$2;; --output) o=$2;; esac; shift; done
if [ "$o" = - ]; then cat "$p"; else cp "$p" "{destino}/$o"; fi
""")
    (bin_ / "gh").chmod(0o755)
    amb = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "a/b"}

    def rodar():
        for f in destino.iterdir():
            f.unlink()
        return subprocess.run(["bash", "-e", "-c", run.replace("/srv/gros-lab/iso", str(destino))], env=amb, capture_output=True, text=True)
    r = rodar()
    assert r.returncode == 0, r.stdout + r.stderr
    assert [f.name for f in destino.iterdir()] == ["gros-lite.iso"] and (destino / "gros-lite.iso").read_bytes() == b"um-dois"
    (release / "gros-lite.iso.parte01").write_bytes(b"do")
    r = rodar()
    assert r.returncode and "FAILED" in r.stdout and "GROS-PONTE: preparo falhou" in r.stdout


def test_iso_que_nao_esta_no_release_nao_gasta_maquina(ponte, monkeypatch):
    def com(**arquivos):
        d = {"assets": [{"name": n.replace("__", "."), "size": t} for n, t in arquivos.items()]}
        monkeypatch.setattr(ponte, "gh", lambda *_a: json.dumps(d))
        return ponte.tamanho_da_iso("r")
    lite = {"gros-lite__iso__parte00": 1992294400, "gros-lite__iso__parte01": 1992294400, "gros-lite__iso__parte02": 1034297344}
    assert com(**lite, **{"gros-lite__iso__sha256": 80, "iso__log__gz": 9e9}) == 6
    for ruim in (lite, {"preparo__tar": 5}, {}):
        with pytest.raises(RuntimeError, match="sha256"):
            com(**ruim)


def gh_de_mentira(ponte, monkeypatch, existe, falha_ao_baixar=False):
    feitos = []

    def gh(*a, **_k):
        feitos.append(a[:2])
        if a[:2] == ("release", "view"):
            if not existe[0]:
                raise RuntimeError("gh release view: release not found")
            return '{"assets": [{"name": "vm.tar.gz"}]}'
        if a[:2] == ("release", "download") and falha_ao_baixar:
            raise RuntimeError("rede")
        if a[:2] == ("release", "delete"):
            existe[0] = False
        return ""
    monkeypatch.setattr(ponte, "gh", gh)
    monkeypatch.setattr(ponte, "minutos", lambda *_a: 0)
    monkeypatch.setattr(ponte, "apagar", lambda _i: None)
    monkeypatch.setattr(ponte, "esperar", lambda *_a: existe.__setitem__(0, True) or (0, "", "url", 1, 1))
    monkeypatch.setattr(ponte, "enviar", lambda *a: "sha")
    monkeypatch.setattr(ponte.time, "sleep", lambda _s: None)
    return feitos


def test_baixar_traz_e_apaga_a_passagem(ponte, monkeypatch, tmp_path):
    existe = [False]
    feitos = gh_de_mentira(ponte, monkeypatch, existe)
    ponte.rodar("x", "c", "true", traz=["vm.tar.gz"], baixar=tmp_path)
    assert feitos[-2:] == [("release", "download"), ("release", "delete")] and not existe[0]


def test_nada_se_perde_no_caminho_de_volta(ponte, monkeypatch, tmp_path):
    existe, avisos = [False], []
    feitos = gh_de_mentira(ponte, monkeypatch, existe, falha_ao_baixar=True)
    ponte.rodar("x", "c", "true", traz=["vm.tar.gz"], baixar=tmp_path, avisa=avisos.append)
    assert ("release", "delete") not in feitos and "ponte-x" in avisos[-1]      # não veio: fica lá, e o aviso diz onde
    with pytest.raises(RuntimeError, match="já existe o release ponte-iso-lite"):
        ponte.rodar("iso-lite", "c", "true", traz=["a"], baixar=tmp_path)       # release de outra pessoa não se apaga
    assert ("release", "delete") not in feitos


def na_nuvem(tmp_path):
    """O script numa cópia do repositório: ele deixa o vm.tar.gz na raiz."""
    for d in ("lab/qemu", "lab/vbox"):
        (tmp_path / "repo" / d).mkdir(parents=True)
    return shutil.copy(RAIZ / "lab/qemu/na-nuvem.sh", tmp_path / "repo/lab/qemu/na-nuvem.sh")


@so_linux
def test_na_nuvem_diz_no_comeco_que_nao_cabe(tmp_path):
    (tmp_path / "df").write_text("#!/bin/bash\necho Avail; echo 3G\n"); (tmp_path / "df").chmod(0o755)
    (tmp_path / "iso").mkdir(); (tmp_path / "iso/gros-lite.iso").write_text("x")
    amb = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}        # fora do GitHub ele não apaga nada
    r = subprocess.run(["bash", str(na_nuvem(tmp_path)), "rodar", "instalar-iso.py ISO"], capture_output=True, text=True,
                       env={**amb, "PATH": f"{tmp_path}:{os.environ['PATH']}", "GROS_LAB": str(tmp_path)})
    assert r.returncode == 1 and "só há 3" in r.stdout and "apagando" not in r.stdout and "===" not in r.stdout


@so_linux
def test_na_nuvem_para_no_primeiro_que_falha_e_junta_tudo(tmp_path):
    repo, lab, script = tmp_path / "repo", tmp_path / "lab", na_nuvem(tmp_path)
    (repo / "lab/vbox/caso.py").write_text(
        "import json, os, sys; from pathlib import Path\n"
        "d = Path(os.environ['GROS_LAB']) / 'relatorios'; d.mkdir(exist_ok=True)\n"
        "(d / f'{sys.argv[1]}.json').write_text(json.dumps([os.environ['GROS_LAB_VM'], *sys.argv[3:]])); sys.exit(int(sys.argv[2]))\n")
    (lab / "iso").mkdir(parents=True); (lab / "iso/gros-lite.iso").write_text("x")
    (lab / "vms/gros-lab-inst").mkdir(parents=True); (lab / "vms/gros-lab-inst/serial.log").write_text("fim")
    (lab / "vms/gros-lab-inst/disco.qcow2").write_text("não vai")
    r = subprocess.run(["bash", str(script), "rodar", "caso.py um 0 ISO 'duas palavras' --saida SAIDA/x",
                        "caso.py dois 7", "caso.py tres 0"], env={**os.environ, "GROS_LAB": str(lab)}, capture_output=True, text=True)
    assert r.returncode == 7, r.stdout + r.stderr
    with tarfile.open(repo / "vm.tar.gz") as t:
        nomes = [n for n in t.getnames() if "." in Path(n).name]
        um = json.load(t.extractfile("relatorios/um.json"))
    assert sorted(nomes) == ["relatorios/dois.json", "relatorios/sobras/gros-lab-inst/serial.log", "relatorios/um.json"]
    assert um == ["qemu", str(lab / "iso/gros-lite.iso"), "duas palavras", "--saida", str(lab / "relatorios/x")]


@pytest.fixture
def nuvem():
    return carregar("nuvem", "lab/qemu/nuvem.py")


def test_um_comando_varias_maquinas(nuvem, monkeypatch, tmp_path, capsys):
    juntos, pedidos = threading.Barrier(3, timeout=20), {}

    def rodar(ident, commit, comando, limite, traz, avisa, iso, baixar):
        pedidos[Path(baixar).name] = (ident, comando, limite, iso)
        juntos.wait()                                               # só passa se as três estiverem no ar ao mesmo tempo
        rel = tmp_path / ident / "relatorios" / "r1"
        rel.mkdir(parents=True); (rel / "relatorio.md").write_text("ok")
        with tarfile.open(Path(baixar) / "vm.tar.gz", "w:gz") as t:
            t.add(tmp_path / ident / "relatorios", "relatorios")
        if "bios" in ident:
            raise RuntimeError("a máquina caiu")
        return 0, "PASSOU", "url", 5, 9
    monkeypatch.setattr(nuvem, "LAB", tmp_path)
    monkeypatch.setattr(nuvem.ponte, "rodar", rodar)
    monkeypatch.setattr(nuvem.ponte, "git", lambda *_a: "c" * 40)
    monkeypatch.setattr(sys, "argv", ["nuvem.py", "--iso", "ponte-iso-lite", "--limite", "33", "uefi", "bios",
                                      "mcp=instalar-iso.py ISO --nome inst --manter; caso-mcp.py --vm inst"])
    assert nuvem.main() == 1                                        # uma falhou, e as outras duas chegaram
    saida = capsys.readouterr().out
    assert "passou  uefi" in saida and "FALHOU  bios" in saida and "passou  mcp" in saida
    ident, comando, limite, iso = pedidos["mcp"]
    assert limite == 33 and iso == "ponte-iso-lite" and len({p[0] for p in pedidos.values()}) == 3
    assert comando == "bash lab/qemu/na-nuvem.sh rodar 'instalar-iso.py ISO --nome inst --manter' 'caso-mcp.py --vm inst'"
    base = next((tmp_path / "relatorios").iterdir())
    assert (base / "uefi/r1/relatorio.md").exists() and not (base / "uefi/vm.tar.gz").exists()
    assert (base / "uefi/saida.txt").exists()


def test_caso_que_nao_existe_nao_gasta_maquina(nuvem):
    for ruim in ("uefo", "a=", "Com Espaço=testar-iso.py ISO"):
        with pytest.raises(SystemExit):
            nuvem.ler_caso(ruim)
    for nome, roteiros in nuvem.PRONTOS.items():
        assert all((RAIZ / "lab/vbox" / r.split()[0]).exists() for r in roteiros), nome
