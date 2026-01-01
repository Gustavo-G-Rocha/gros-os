#!/usr/bin/env python3
"""Laboratório de VMs do GROS em QEMU com KVM, para Linux (ADR 0051): os mesmos subcomandos, opções e códigos de saída
do lab/vbox/vm.py, que é onde está a lista deles. Os roteiros de lab/vbox escolhem este sozinhos no Linux.

    python3 lab/qemu/vm.py criar NOME --perfil a-normal --iso ARQ [--firmware uefi|bios] [--secureboot] [--ram MB] …
    python3 lab/qemu/vm.py ligar NOME

Cada VM é uma pasta em GROS_LAB/vms/gros-lab-<nome>: vm.json (como ela é), disco.qcow2, vars.fd (as variáveis do UEFI),
serial.log (tudo que saiu na ttyS0), entrada (o que se escreve nela chega na ttyS0), qemu.log, qmp.sock e, se ela está
pausada, pausada.estado (a memória dela). A cota do lab.conf é do PC A: aqui --noite não faz diferença, e ligar só confere
se a memória livre cobre a VM.
Nunca toca em disco real: disco e ISO só podem ser arquivos comuns. A tela tem sempre 1280x800, porque os roteiros clicam
por posição. Precisa dos pacotes qemu-system-x86, qemu-utils e ovmf.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vm_comum as comum  # noqa: E402
from vm_comum import ABNT2, PREFIXO, combo, nome_vm, perfil  # noqa: E402

LAB = Path(os.environ.get("GROS_LAB", "/srv/gros-lab"))
KVM = Path("/dev/kvm")
OVMF = Path("/usr/share/OVMF")
LARGURA, ALTURA = 1280, 800
VIDEO = {"virtio": f"virtio-vga,xres={LARGURA},yres={ALTURA}", "std": f"VGA,vgamem_mb=64,xres={LARGURA},yres={ALTURA}"}
VIDEO["software"] = VIDEO["std"]
PASSO = 0.2             # segundos entre uma olhada e outra no log da serial


def pasta(nome: str) -> Path:
    return LAB / "vms" / nome_vm(nome)


def ficha(nome: str) -> dict:
    try:
        return json.loads((pasta(nome) / "vm.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"{nome_vm(nome)} não existe")


def guardar(nome: str, f: dict) -> None:
    (pasta(nome) / "vm.json").write_text(json.dumps(f, indent=1, ensure_ascii=False), encoding="utf-8")


def pid(nome: str) -> int:
    """O processo do QEMU desta VM, ou 0. Confere o nome: depois de um reinício do PC o número pode ser de outro."""
    try:
        n = int((pasta(nome) / "qemu.pid").read_text())
        args = Path(f"/proc/{n}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return 0
    return n if nome_vm(nome).encode() in args else 0


def estado(nome: str) -> str:
    if not (pasta(nome) / "vm.json").exists():
        return "inexistente"
    if pid(nome):
        return "running"
    return "saved" if (pasta(nome) / "pausada.estado").exists() else "poweroff"


def exige_kvm() -> None:
    if not KVM.exists():
        raise SystemExit(f"não há {KVM}: sem virtualização do processador a VM levaria horas. Ligue-a no BIOS ou use outra máquina")
    if not os.access(KVM, os.R_OK | os.W_OK):
        raise SystemExit(f"este usuário não pode usar {KVM}: entre no grupo kvm (sudo usermod -aG kvm $USER) e abra outra sessão")


def exige_ligada(nome: str) -> None:
    if estado(nome) != "running":
        raise SystemExit(f"{nome_vm(nome)} não está ligada ({estado(nome)})")


# ------------------------------------------------------------------ criar

def arquivo_iso(arq: str) -> str:
    p = Path(arq).resolve()
    if not p.is_file():                 # /dev/sr0 e outros aparelhos do PC não são arquivo comum
        raise SystemExit(f"a ISO tem de ser um arquivo comum: {p}")
    return str(p)


def firmware(secureboot: bool) -> tuple[Path, Path]:
    """(código, variáveis de fábrica) do UEFI. As de Secure Boot já vêm com as chaves da Microsoft e com ele ligado."""
    par = (OVMF / "OVMF_CODE_4M.ms.fd", OVMF / "OVMF_VARS_4M.ms.fd") if secureboot else \
          (OVMF / "OVMF_CODE_4M.fd", OVMF / "OVMF_VARS_4M.fd")
    for f in par:
        if not f.exists():
            raise SystemExit(f"não achei {f}: instale o pacote ovmf")
    return par


def criar(a) -> None:
    n = nome_vm(a.nome)
    if estado(n) != "inexistente":
        raise SystemExit(f"{n} já existe")
    exige_kvm()
    p = perfil(a.perfil)
    ram, cpus, disco, fw = comum.tamanhos(a, p)
    video = p.get("video", "std")
    if video not in VIDEO:
        raise SystemExit(f"vídeo desconhecido no perfil {a.perfil}: {video}")
    f = {"nome": n, "ram": ram, "cpus": cpus, "firmware": fw, "secureboot": bool(a.secureboot and fw == "uefi"),
         "cpu": p.get("cpu", "host"), "video": video, "iso": arquivo_iso(a.iso) if a.iso else ""}
    d = pasta(n)
    d.mkdir(parents=True, exist_ok=True)
    if fw == "uefi":
        shutil.copyfile(firmware(f["secureboot"])[1], d / "vars.fd")
    qemu_img("create", "-q", "-f", "qcow2", str(d / "disco.qcow2"), f"{disco}G")
    guardar(n, f)                       # por último: é o que faz a VM existir
    print(f"{n}: {cpus} vCPU · {ram} MB · {disco} GB · {fw}{' + Secure Boot' if f['secureboot'] else ''}"
          f"{' · cpu ' + f['cpu'] if f['cpu'] != 'host' else ''} · serial em {d / 'serial.log'}")


def argumentos(f: dict, d: Path) -> list[str]:
    """A linha do QEMU para a ficha f, com tudo dentro da pasta d."""
    sb = f["secureboot"]
    args = ["qemu-system-x86_64", "-name", f["nome"], "-machine", f"q35,accel=kvm,smm={'on' if sb else 'off'}", "-cpu", f["cpu"],
            "-smp", str(f["cpus"]), "-m", str(f["ram"]), "-nodefaults", "-no-user-config", "-display", "none", "-rtc", "base=utc",
            "-device", VIDEO[f["video"]], "-device", "qemu-xhci", "-device", "usb-tablet",
            "-netdev", "user,id=rede", "-device", "virtio-net-pci,netdev=rede,romfile=",
            # num socket com logfile, o QEMU repete uma letra no log quando quem mandou o comando desconecta, e a marca do fim do
            # comando se perde. "append" deixa o roteiro esvaziar o arquivo com a VM ligada
            "-chardev", f"file,id=s0,path={d / 'serial.log'},append=on,input-path={d / 'entrada'}",
            "-device", "isa-serial,chardev=s0",
            "-qmp", f"unix:{d / 'qmp.sock'},server=on,wait=off", "-pidfile", str(d / "qemu.pid"), "-daemonize", "-D", str(d / "qemu.log")]
    if f["firmware"] == "uefi":
        if sb:                          # sem isto o sistema da VM poderia reescrever as chaves, e o OVMF com SMM nem liga
            args += ["-global", "driver=cfi.pflash01,property=secure,value=on", "-global", "ICH9-LPC.disable_s3=1"]
        args += ["-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={firmware(sb)[0]}",
                 "-drive", f"if=pflash,format=raw,unit=1,file={d / 'vars.fd'}"]
    # como no VirtualBox: SATA, o DVD antes do disco. "unsafe" só perde dado se a máquina de fora cair; desligar a VM na marra, não
    args += ["-drive", f"if=none,id=disco,format=qcow2,cache=unsafe,discard=unmap,detect-zeroes=unmap,file={d / 'disco.qcow2'}",
             "-device", "ide-hd,drive=disco,bus=ide.0,rotation_rate=1,bootindex=2",
             "-drive", "if=none,id=dvd,media=cdrom,readonly=on" + (f",format=raw,file={f['iso']}" if f["iso"] else ""),
             "-device", "ide-cd,id=unidade,drive=dvd,bus=ide.1,bootindex=1"]
    if f.get("externo"):
        args += ["-blockdev", json.dumps(no_externo(d)), "-device", "usb-storage,id=hd,drive=externo"]
    return args


def no_externo(d: Path) -> dict:
    return {"driver": "qcow2", "node-name": "externo", "file": {"driver": "file", "filename": str(d / "externo.qcow2")}}


def ligar(a) -> None:
    n = nome_vm(a.nome)
    f = ficha(n)
    if estado(n) != "running":
        exige_kvm()
        livre = next(int(x.split()[1]) // 1024 for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable"))
        if livre < f["ram"] + 300:
            raise SystemExit(f"{n} pede {f['ram']} MB e só há {livre} MB de memória livre")
        d = pasta(n)
        for velho in ("qemu.pid", "entrada"):
            (d / velho).unlink(missing_ok=True)
        os.mkfifo(d / "entrada", 0o600)
        pausada = d / "pausada.estado"
        volta = ["-incoming", f"file:{pausada}"] if pausada.exists() else []
        # o QEMU herda uma ponta de escrita aberta: sem ela, para de ler a entrada quando o primeiro que escreveu fecha
        ponta = os.open(d / "entrada", os.O_RDWR)
        r = subprocess.run(argumentos(f, d) + volta, capture_output=True, text=True, stdin=subprocess.DEVNULL, pass_fds=(ponta,))
        os.close(ponta)
        if r.returncode:
            raise SystemExit(f"o QEMU não ligou {n}: {r.stderr.strip()[-1500:]}")
        if r.stderr.strip():
            print(r.stderr.strip()[-1500:], file=sys.stderr)
        if volta:
            with QMP(n) as q:
                esperar_migracao(q, "query-status", ("inmigrate",), "paused")
                q("cont")
            pausada.unlink()
    print(f"{n} ligada · serial: {pasta(n) / 'serial.log'}")


# ------------------------------------------------------------------ QMP: a conversa com o QEMU

class QMP:
    def __init__(self, nome: str):
        exige_ligada(nome)
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(30)
        self.s.connect(str(pasta(nome) / "qmp.sock"))
        self.f = self.s.makefile("rb")
        json.loads(self.f.readline())   # a saudação
        self("qmp_capabilities")

    def __call__(self, comando: str, **args):
        self.s.sendall(json.dumps({"execute": comando, **({"arguments": args} if args else {})}).encode() + b"\n")
        while True:
            linha = self.f.readline()
            if not linha:
                raise SystemExit(f"o QEMU fechou a conversa no meio de {comando}")
            r = json.loads(linha)
            if "error" in r:
                raise SystemExit(f"QEMU {comando}: {r['error'].get('desc', r['error'])}")
            if "return" in r:           # o resto são avisos do que aconteceu na VM
                return r["return"]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.f.close()
        self.s.close()


def trocar_iso(a) -> None:
    f = ficha(a.nome)
    if estado(a.nome) == "saved":
        raise SystemExit(f"{nome_vm(a.nome)} está pausada: retome antes de trocar a ISO")
    f["iso"] = "" if a.arq == "nenhuma" else arquivo_iso(a.arq)
    if estado(a.nome) == "running":
        with QMP(a.nome) as q:
            if f["iso"]:
                q("blockdev-change-medium", id="unidade", filename=f["iso"], format="raw", force=True)
            else:
                q("eject", id="unidade", force=True)
    guardar(a.nome, f)
    print("ok")


def externo(a) -> None:
    """Um HD externo de mentira: o arquivo externo.qcow2 da pasta da VM, ligado no USB dela."""
    n, f, d = nome_vm(a.nome), ficha(a.nome), pasta(a.nome)
    if a.acao == "criar":
        if estado(n) != "poweroff":
            raise SystemExit(f"{n} tem de estar desligada para ganhar o disco (está: {estado(n)})")
        qemu_img("create", "-q", "-f", "qcow2", str(d / "externo.qcow2"), f"{a.mb}M")
    elif not (d / "externo.qcow2").exists():
        raise SystemExit(f"{n} não tem disco externo: use externo {a.nome} criar")
    por = a.acao != "tirar"
    if estado(n) == "running" and por != bool(f.get("externo")):
        with QMP(n) as q:
            if por:
                if not any(x.get("node-name") == "externo" for x in q("query-named-block-nodes")):
                    q("blockdev-add", **no_externo(d))
                q("device_add", driver="usb-storage", id="hd", drive="externo")
            else:
                q("device_del", id="hd")
    f["externo"] = por
    guardar(n, f)
    print("ok")


# ------------------------------------------------------------------ serial

def enviar_serial(nome: str, dados: bytes) -> None:
    """Entrega os bytes na ttyS0 e só volta quando o QEMU leu todos (o sistema de dentro os recebe aos poucos)."""
    import fcntl
    import termios
    exige_ligada(nome)
    cano = os.open(pasta(nome) / "entrada", os.O_WRONLY | os.O_NONBLOCK)
    try:
        fim = time.time() + 60
        while time.time() < fim:
            if dados:
                try:
                    dados = dados[os.write(cano, dados):]
                    continue
                except BlockingIOError:                         # cheio: a VM ainda está lendo
                    pass
            elif not int.from_bytes(fcntl.ioctl(cano, termios.FIONREAD, bytes(4)), sys.byteorder):
                return
            exige_ligada(nome)
            time.sleep(0.02)
    finally:
        os.close(cano)
    raise SystemExit("a VM não leu a serial em 60 s")


def serial(a) -> None:
    enviar_serial(a.nome, a.texto.encode().decode("unicode_escape").encode("latin-1"))


def espera(nome: str) -> dict:
    return {"passo": PASSO, "viva": lambda: estado(nome) == "running"}


def cmd_esperar(a) -> None:
    m = comum.esperar(pasta(a.nome), a.regex, a.tempo, **espera(a.nome))
    if not m:
        porque = f"em {a.tempo:.0f} s" if estado(a.nome) == "running" else "e a VM está desligada"
        raise SystemExit(f"não apareceu {porque}: {a.regex}")
    print(m.group(0))


def shell(a) -> None:
    comum.shell(pasta(a.nome), a.comando, a.tempo, lambda dados: enviar_serial(a.nome, dados), **espera(a.nome))


# ------------------------------------------------------------------ tela, teclado e mouse

def tela(a) -> None:
    d = pasta(a.nome) / "telas"
    d.mkdir(parents=True, exist_ok=True)
    arq = Path(a.arq).absolute() if a.arq else d / f"tela-{time.strftime('%H%M%S')}.png"
    with QMP(a.nome) as q:
        q("screendump", filename=str(arq), format="png")
    print(arq)


# caractere que não é letra nem número -> (tecla, shift, altgr), no teclado americano
US = {
    " ": ("space", 0, 0), "\n": ("enter", 0, 0), "\t": ("tab", 0, 0), "-": ("minus", 0, 0), "_": ("minus", 1, 0),
    "=": ("equal", 0, 0), "+": ("equal", 1, 0), "[": ([0x1A], 0, 0), "{": ([0x1A], 1, 0), "]": ([0x1B], 0, 0),
    "}": ([0x1B], 1, 0), ";": ([0x27], 0, 0), ":": ([0x27], 1, 0), "'": ([0x28], 0, 0), '"': ([0x28], 1, 0),
    "`": ([0x29], 0, 0), "~": ([0x29], 1, 0), "\\": ([0x2B], 0, 0), "|": ([0x2B], 1, 0), ",": ([0x33], 0, 0),
    "<": ([0x33], 1, 0), ".": ([0x34], 0, 0), ">": ([0x34], 1, 0), "/": ([0x35], 0, 0), "?": ([0x35], 1, 0),
    **{c: (str(i), 1, 0) for i, c in enumerate(")!@#$%^&*(")},
}


def eventos(seq: list[int]) -> list[dict]:
    """Códigos do conjunto 1 -> eventos do QMP. O QEMU conta as teclas estendidas (E0 xx) como xx | 0x80."""
    ev, estendida = [], 0
    for c in seq:
        if c == 0xE0:
            estendida = 0x80
            continue
        ev.append({"type": "key", "data": {"down": not c & 0x80, "key": {"type": "number", "data": c & 0x7F | estendida}}})
        estendida = 0
    return ev


def mandar_scancodes(nome: str, seq: list[int]) -> None:
    with QMP(nome) as q:
        for e in eventos(seq):          # um por vez e com calma: o teclado PS/2 guarda só 16 bytes e joga fora o resto
            q("input-send-event", events=[e])
            time.sleep(0.02)


def tecla(a) -> None:
    for spec in a.teclas:
        mandar_scancodes(a.nome, combo(spec))
        time.sleep(a.pausa)


def teclas(a) -> None:
    mapa, layout = (ABNT2, "ABNT2") if a.abnt2 else (US, "US")
    mandar_scancodes(a.nome, comum.codigos_do_texto(a.texto, mapa, layout))


def clicar(a) -> None:
    """Clique em (x, y) da tela da VM, em pixels. O mouse é um USB de posição absoluta, que vai de 0 a 32767."""
    if not (0 <= a.x < LARGURA and 0 <= a.y < ALTURA):
        raise SystemExit(f"({a.x}, {a.y}) está fora da tela de {LARGURA}x{ALTURA}")
    onde = [{"type": "abs", "data": {"axis": eixo, "value": int((v + 0.5) * 32768 / total)}}
            for eixo, v, total in (("x", a.x, LARGURA), ("y", a.y, ALTURA))]
    botao = {"esq": "left", "dir": "right", "meio": "middle"}[a.botao]
    with QMP(a.nome) as q:
        for _ in range(a.vezes):
            q("input-send-event", events=onde)
            time.sleep(0.15)
            for aperta in (True, False):
                q("input-send-event", events=[{"type": "btn", "data": {"down": aperta, "button": botao}}])
                time.sleep(0.1)


# ------------------------------------------------------------------ pausar, clonar, snapshot

def esperar_migracao(q: QMP, pergunta: str, andando: tuple[str, ...], bom: str) -> None:
    fim = time.time() + 300
    while time.time() < fim:
        r = q(pergunta)
        if r.get("status") == bom:
            return
        if r.get("status") not in andando:
            break
        time.sleep(0.2)
    raise SystemExit(f"a memória da VM não passou pelo disco: {r.get('status')} {r.get('error-desc', '')}")


def pausar(a) -> None:
    n = nome_vm(a.nome)
    if estado(n) != "running":
        raise SystemExit(f"{n} não está ligada ({estado(n)})")
    parcial = pasta(n) / "pausando.estado"          # só vira "pausada" quando a memória foi inteira para o disco
    with QMP(n) as q:
        q("migrate-set-parameters", **{"max-bandwidth": 10**10})    # de fábrica são 128 MB/s
        q("stop")
        try:
            q("migrate", uri=f"file:{parcial}")
            esperar_migracao(q, "query-migrate", ("setup", "active", "device", "pre-switchover"), "completed")
        except SystemExit:
            parcial.unlink(missing_ok=True)
            q("cont")
            raise
    matar(n)
    parcial.rename(pasta(n) / "pausada.estado")
    print(f"{n} pausada em disco; para voltar: vm.py retomar {a.nome}")


def retomar(a) -> None:
    if estado(a.nome) != "saved":
        raise SystemExit(f"{nome_vm(a.nome)} não está pausada ({estado(a.nome)})")
    ligar(a)


def qemu_img(*args: str) -> None:
    r = subprocess.run(["qemu-img", *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"qemu-img: {r.stderr.strip()}")


def clonar(a) -> None:
    n, novo = nome_vm(a.nome), nome_vm(a.novo)
    if estado(n) != "poweroff":
        raise SystemExit(f"{n} tem de estar desligada para clonar (está: {estado(n)})")
    if estado(novo) != "inexistente":
        raise SystemExit(f"{novo} já existe")
    pasta(novo).mkdir(parents=True, exist_ok=True)
    qemu_img("convert", "-O", "qcow2", str(pasta(n) / "disco.qcow2"), str(pasta(novo) / "disco.qcow2"))    # sem os snapshots
    if (pasta(n) / "vars.fd").exists():
        shutil.copyfile(pasta(n) / "vars.fd", pasta(novo) / "vars.fd")
    guardar(novo, {**ficha(n), "nome": novo, "snapshots": {}})
    print(f"{novo}: cópia de {n} · serial em {pasta(novo) / 'serial.log'}")


def snapshot(a) -> None:
    """O disco fica dentro do qcow2 com um nome nosso; o rótulo e a cópia do vars.fd, na ficha e na pasta da VM."""
    n, f, d = nome_vm(a.nome), ficha(a.nome), pasta(a.nome)
    tem, disco = f.setdefault("snapshots", {}), str(d / "disco.qcow2")
    if a.acao == "listar":
        print("\n".join(tem) or "nenhum")
        return
    if not a.rotulo:
        raise SystemExit("diga o rótulo do snapshot")
    ligada = estado(n) == "running"
    if a.acao == "tirar":
        if a.rotulo in tem:
            raise SystemExit(f"{n} já tem o snapshot {a.rotulo!r}")
        marca = f"s{1 + max((int(m[1:]) for m in tem.values()), default=0)}"
        if ligada:                      # como puxar da tomada: "voltar" deixa a VM desligada, com o disco deste instante
            with QMP(n) as q:
                q("blockdev-snapshot-internal-sync", device="disco", name=marca)
        else:
            qemu_img("snapshot", "-c", marca, disco)
        if (d / "vars.fd").exists():
            shutil.copyfile(d / "vars.fd", d / f"vars-{marca}.fd")
        tem[a.rotulo] = marca
    elif a.rotulo not in tem:
        raise SystemExit(f"{n} não tem o snapshot {a.rotulo!r} (tem: {', '.join(tem) or 'nenhum'})")
    elif a.acao == "apagar":
        marca = tem.pop(a.rotulo)
        if ligada:
            with QMP(n) as q:
                q("blockdev-snapshot-delete-internal-sync", device="disco", name=marca)
        else:
            qemu_img("snapshot", "-d", marca, disco)
        (d / f"vars-{marca}.fd").unlink(missing_ok=True)
    else:
        parar_ja(n)
        marca = tem[a.rotulo]
        qemu_img("snapshot", "-a", marca, disco)
        f.pop("externo", None)          # o HD externo é do teste, não do instante guardado
        if (d / f"vars-{marca}.fd").exists():
            shutil.copyfile(d / f"vars-{marca}.fd", d / "vars.fd")
        log = d / "serial.log"          # quem espera o próximo boot não pode casar com o texto do anterior
        if log.exists():
            shutil.copy(log, log.with_name("serial-anterior.log"))
            log.write_bytes(b"")
    guardar(n, f)
    print(f"{n}: snapshot {a.rotulo!r} — {a.acao}: ok")


# ------------------------------------------------------------------ resto

def acabou(nome: str, segundos: float) -> bool:
    fim = time.time() + segundos
    while time.time() < fim:
        if not pid(nome):
            return True
        time.sleep(0.2)
    return False


def matar(nome: str) -> None:
    n = pid(nome)
    for sinal in (signal.SIGTERM, signal.SIGKILL):      # com o primeiro o QEMU fecha o disco virtual direito
        if n and pid(nome):
            os.kill(n, sinal)
            if acabou(nome, 15):
                return


def parar_ja(nome: str) -> None:
    """Desliga na hora, qualquer que seja o estado."""
    matar(nome)
    (pasta(nome) / "pausada.estado").unlink(missing_ok=True)


def desligar(a) -> None:
    if not a.forcar:
        if estado(a.nome) != "running":
            print("já desligada" if estado(a.nome) != "saved" else "está pausada: use retomar ou desligar --forcar")
            return
        with QMP(a.nome) as q:
            q("system_powerdown")
        if acabou(a.nome, 120):
            print("desligada")
            return
    parar_ja(a.nome)
    print("desligada (forçado)")


def destruir(a) -> None:
    n = nome_vm(a.nome)
    matar(n)
    shutil.rmtree(pasta(n), ignore_errors=True)
    print(f"{n} destruída")


def listar(_a) -> None:
    for f in sorted((LAB / "vms").glob(f"{PREFIXO}*/vm.json")):
        nome = f.parent.name
        print(f"{nome:28s} {estado(nome):12s} serial {f.parent / 'serial.log'}")


def main() -> None:
    a = comum.analisador("Laboratório de VMs do GROS (QEMU)", {
        "criar": criar, "ligar": ligar, "retomar": retomar, "pausar": pausar, "destruir": destruir, "clonar": clonar,
        "snapshot": snapshot, "estado": lambda a: print(estado(a.nome)),
        "desligar": desligar, "iso": trocar_iso, "externo": externo, "tela": tela, "teclas": teclas, "clicar": clicar, "tecla": tecla,
        "serial": serial, "esperar": cmd_esperar, "shell": shell, "listar": listar}).parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
