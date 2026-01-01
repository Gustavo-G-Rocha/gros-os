#!/usr/bin/env python3
"""Laboratório de VMs do GROS no VirtualBox (PC A, Windows) — plano 9.5, perfis do lab/lab.conf.

    python lab/vbox/vm.py criar NOME --perfil a-normal|a-fraco|b-simulado [--iso ARQ] [--firmware uefi|bios]
                                     [--secureboot] [--ram MB] [--cpus N] [--disco GB] [--noite]
    python lab/vbox/vm.py ligar NOME [--noite]  # liga sem janela e prende o "escuta-serial" (log + entrada)
    python lab/vbox/vm.py desligar NOME [--forcar]
    python lab/vbox/vm.py pausar NOME           # guarda a VM em disco e devolve a RAM dela
    python lab/vbox/vm.py retomar NOME          # continua de onde parou
    python lab/vbox/vm.py clonar NOME NOVO      # cópia inteira e independente (a origem tem de estar desligada)
    python lab/vbox/vm.py snapshot NOME tirar|voltar|apagar|listar [ROTULO]   # voltar deixa a VM desligada
    python lab/vbox/vm.py destruir NOME         # apaga a VM e o disco virtual dela (só VMs gros-lab-*)
    python lab/vbox/vm.py iso NOME ARQ|nenhuma  # troca/ejeta a ISO
    python lab/vbox/vm.py tela NOME [ARQ.png]   # captura de tela
    python lab/vbox/vm.py teclas NOME "texto" [--abnt2]   # digita (layout US por padrão; --abnt2 para o teclado do GROS)
    python lab/vbox/vm.py tecla NOME enter tab alt+n ctrl+alt+t ...   # teclas especiais/combinações
    python lab/vbox/vm.py serial NOME "texto"   # manda bytes pela porta serial (ttyS0)
    python lab/vbox/vm.py esperar NOME REGEX [--tempo S]  # espera o texto aparecer no log da serial
    python lab/vbox/vm.py shell NOME "comando" [--tempo S] # roda no shell da serial e devolve a saída + código
    python lab/vbox/vm.py estado NOME | listar

A serial ttyS0 da VM vira um servidor TCP em 127.0.0.1 (porta própria por VM). Um processo "escuta-serial"
fica ligado nela o tempo todo, grava tudo em <vm>/serial.log e manda o que aparecer em <vm>/entrada/.
A entrada de diagnóstico da ISO (tecla D no GRUB) põe o console e um login em ttyS0.

Criar, ligar, retomar e clonar respeitam a cota do lab/lab.conf e recusam com a conta na mensagem. --noite (ou
GROS_LAB_NOITE=1) usa o teto de RAM da madrugada.

Nunca toca em disco real: os discos são arquivos .vdi em GROS_LAB/vms/<nome>/.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vm_comum as comum  # noqa: E402
from vm_comum import ABNT2, PREFIXO, REPO, combo, conf, nome_vm, perfil  # noqa: E402

LAB = Path(os.environ.get("GROS_LAB", "D:/gros-lab"))
FORJA = os.environ.get("GROS_FORJA_VM", "gros-forja")
PORTA_BASE = 23100
for _fluxo in (sys.stdout, sys.stderr):              # no Windows, saída redirecionada não escreve "●" e o programa cai
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")


# ------------------------------------------------------------------ VBoxManage

def vbox() -> str:
    for c in (os.environ.get("VBOXMANAGE", ""), r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe",
              shutil.which("VBoxManage") or ""):
        if c and Path(c).exists():
            return c
    sys.exit("não achei o VBoxManage")


def vb(*args: str, checar: bool = True) -> str:
    r = subprocess.run([vbox(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if checar and r.returncode != 0:
        raise SystemExit(f"VBoxManage {' '.join(args)}\n{r.stderr.strip()}")
    return r.stdout


def pasta(nome: str) -> Path:
    return LAB / "vms" / nome_vm(nome)


def info(nome: str) -> dict[str, str]:
    return info_exata(nome_vm(nome))


def info_exata(nome: str) -> dict[str, str]:
    """Pelo nome como está no VirtualBox (serve para a forja, que não tem o prefixo das VMs de teste)."""
    out = vb("showvminfo", nome, "--machinereadable", checar=False)
    d = {}
    for linha in out.splitlines():
        if "=" in linha:
            k, v = linha.split("=", 1)
            d[k.strip('"')] = v.strip('"')
    return d


def estado(nome: str) -> str:
    return info(nome).get("VMState", "inexistente")


def porta_serial(nome: str) -> int:
    f = pasta(nome) / "porta"
    return int(f.read_text()) if f.exists() else 0


# ------------------------------------------------------------------ cota (lab.conf, [limites])

SEM_RAM = {"poweroff", "saved", "aborted", "aborted-saved", "teleported", "inexistente"}   # o resto ocupa a RAM


def limites() -> dict[str, float]:
    return {k: float(v) for k, v in conf()["limites"].items()}


def vms_do_lab() -> list[str]:
    """A forja e as VMs de teste. As outras VMs do PC são do Gustavo: não entram na conta nem são tocadas."""
    nomes = re.findall(r'^"(.+)" \{', vb("list", "vms"), re.M)
    return [n for n in nomes if n == FORJA or n.startswith(PREFIXO)]


def ligadas() -> list[dict]:
    todas = [(n, info_exata(n)) for n in vms_do_lab()]
    return [{"nome": n, "ram": int(d.get("memory", 0)), "cpus": int(d.get("cpus", 1)),
             "estado": d["VMState"]}
            for n, d in todas if d.get("VMState", "inexistente") not in SEM_RAM]


def ram_livre_mb() -> int | None:
    """RAM que o sistema ainda pode entregar; None se não der para ler."""
    if os.name == "nt":
        class Memoria(ctypes.Structure):
            _fields_ = [("tamanho", ctypes.c_ulong), ("uso", ctypes.c_ulong),
                        *[(c, ctypes.c_ulonglong) for c in ("total", "livre", "tpag", "lpag", "tvirt", "lvirt", "ext")]]
        m = Memoria(tamanho=ctypes.sizeof(Memoria))
        return m.livre >> 20 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None
    try:
        return int(re.search(r"MemAvailable: +(\d+)", Path("/proc/meminfo").read_text()).group(1)) >> 10
    except (OSError, AttributeError):
        return None


def de_noite(a) -> bool:
    return bool(getattr(a, "noite", False)) or os.environ.get("GROS_LAB_NOITE") == "1"


def conferir_cota(nome: str, ram: int, cpus: int, noite: bool, ligando: bool) -> None:
    """RAM e vCPU das VMs ligadas mais esta. O teto de execução do VirtualBox (cpuexecutioncap) não faz efeito sob o
    Hyper-V (medido, ADR 0006), então a parte do laboratório nas threads é cobrada pela soma das vCPUs."""
    lim = limites()
    teto = int(lim["ram_max_noite_gb" if noite else "ram_max_gb"] * 1024)
    outras = [v for v in ligadas() if v["nome"] != nome]
    total = ram + sum(v["ram"] for v in outras)
    if total > teto:
        conta = " + ".join(f"{v['nome']} {v['ram']}" for v in [*outras, {"nome": nome, "ram": ram}])
        dica = "congele a forja (python lab/vbox/forja.py pausar)" if any(v["nome"] == FORJA for v in outras) \
            else "desligue ou pause outra VM, ou use --ram menor"
        if not noite and total <= lim["ram_max_noite_gb"] * 1024:
            dica += ", ou use --noite com o PC parado"
        raise SystemExit(f"acima da cota de RAM: {conta} = {total} MB, e o teto é {teto} MB (lab/lab.conf). Saída: {dica}")
    vcpus, threads = cpus + sum(v["cpus"] for v in outras), int((os.cpu_count() or 4) * lim["cpu_max_pct"] / 100)
    if vcpus > threads:
        raise SystemExit(f"acima da cota de CPU: {vcpus} vCPUs somando as VMs ligadas, e o laboratório tem {threads} threads "
                         "(lab/lab.conf). Saída: --cpus menor ou congelar a forja")
    livre, sobra = ram_livre_mb(), int(lim["sobra_ao_ligar_gb"] * 1024)
    if ligando and livre is not None and livre < ram + sobra:
        raise SystemExit(f"falta RAM no PC: {livre} MB livres, e {nome} precisa de {ram} e de sobrar {sobra} MB. "
                         "Congele a forja ou peça para o Gustavo fechar programas")


def tamanho(p: Path) -> int:
    total = 0
    try:
        with os.scandir(p) as it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    total += 0 if e.is_junction() else tamanho(Path(e.path))
                else:
                    total += e.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return total


def uso_do_lab() -> dict[str, int]:
    """Bytes por pasta de GROS_LAB, com vms/ aberta por VM."""
    uso = {}
    for d in LAB.iterdir():
        if d.name == "vms":
            uso.update({f"vms/{v.name}": tamanho(v) for v in d.iterdir() if v.is_dir()})
        else:
            uso[d.name] = tamanho(d) if d.is_dir() else d.stat().st_size
    return uso


def conta_do_disco(uso: dict[str, int]) -> str:
    maiores = sorted(uso.items(), key=lambda x: -x[1])[:4]
    return f"{sum(uso.values()) / 2**30:.0f} GB (" + ", ".join(f"{k} {v / 2**30:.0f}" for k, v in maiores) + ")"


def conferir_disco(previsto_gb: float) -> None:
    uso, teto = uso_do_lab(), limites()["disco_max_gb"]
    if sum(uso.values()) / 2**30 + previsto_gb > teto:
        raise SystemExit(f"acima da cota de disco: {LAB} usa {conta_do_disco(uso)} e a VM precisa de mais "
                         f"{previsto_gb:.0f}; o teto é {teto:.0f} GB (lab/lab.conf). Saída: python lab/gros-lab limpar")
    livre = shutil.disk_usage(LAB).free / 2**30
    if livre < previsto_gb:
        raise SystemExit(f"disco cheio: {livre:.0f} GB livres e a VM precisa de {previsto_gb:.0f}")


def travar(arq: Path):
    """Trava de um processo só; o sistema solta sozinho se ele morrer. None se outro já a tem."""
    arq.parent.mkdir(parents=True, exist_ok=True)
    f = open(arq, "a+")
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl  # noqa: PLC0415
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


# ------------------------------------------------------------------ criar

CPU_PERFIS = {"IvyBridge": "Intel Core i5-3570"}   # VirtualBox: Ivy Bridge, sem AVX2


def porta_livre() -> int:
    usadas = {porta_serial(x.name) for x in (LAB / "vms").glob(PREFIXO + "*") if (x / "porta").exists()}
    return next(pp for pp in range(PORTA_BASE, PORTA_BASE + 200) if pp not in usadas)


def criar(a) -> None:
    n = nome_vm(a.nome)
    if estado(n) != "inexistente":
        raise SystemExit(f"{n} já existe")
    p = perfil(a.perfil)
    ram, cpus, disco, fw = comum.tamanhos(a, p)
    conferir_cota(n, ram, cpus, de_noite(a), ligando=False)
    conferir_disco(limites()["disco_folga_gb"])
    d = pasta(n)
    d.mkdir(parents=True, exist_ok=True)
    (d / "entrada").mkdir(exist_ok=True)
    porta = porta_livre()
    (d / "porta").write_text(str(porta))
    vb("createvm", "--name", n, "--ostype", "Ubuntu_64", "--basefolder", str(LAB / "vms"), "--register")
    args = ["modifyvm", n, "--memory", str(ram), "--cpus", str(cpus), "--ioapic", "on", "--pae", "on",
            "--paravirtprovider", "kvm", "--firmware", "efi" if fw == "uefi" else "bios",
            "--graphicscontroller", "vmsvga", "--vram", "128", "--accelerate-3d", "off",
            "--audio-enabled", "off", "--usb-ohci", "on", "--usb-xhci", "off", "--mouse", "usbtablet",
            "--nic1", "nat", "--rtc-use-utc", "on", "--boot1", "dvd", "--boot2", "disk", "--boot3", "none",
            "--uart1", "0x3F8", "4", "--uart-mode1", "tcpserver", str(porta)]
    cpu = p.get("cpu", "")
    # Com o VirtualBox sobre o Hyper-V (NEM), o perfil de CPU quebra o boot (OVMF nem desenha; no BIOS o kernel
    # trava calado — testado em 23/11/2026). E sob o NEM a VM já não vê AVX nem AVX2, então todo teste aqui já
    # é "sem AVX2". GROS_LAB_PERFIL_CPU=1 força o perfil (num VirtualBox com VT-x direto ele funciona).
    if cpu and os.environ.get("GROS_LAB_PERFIL_CPU") != "1":
        print(f"aviso: perfil de CPU '{cpu}' ignorado (quebra o boot sob o Hyper-V; a VM já roda sem AVX/AVX2)",
              file=sys.stderr)
        cpu = ""
    if cpu:
        args += ["--cpu-profile", CPU_PERFIS.get(cpu, cpu)]
    vb(*args)
    vdi = d / f"{n}.vdi"
    vb("createmedium", "disk", "--filename", str(vdi), "--size", str(disco * 1024), "--format", "VDI")
    vb("storagectl", n, "--name", "SATA", "--add", "sata", "--controller", "IntelAhci", "--portcount", "2",
       "--hostiocache", "on")
    vb("storageattach", n, "--storagectl", "SATA", "--port", "0", "--type", "hdd", "--medium", str(vdi),
       "--nonrotational", "on", "--discard", "on")
    vb("storageattach", n, "--storagectl", "SATA", "--port", "1", "--type", "dvddrive",
       "--medium", str(Path(a.iso).resolve()) if a.iso else "emptydrive")
    if fw == "uefi":
        vb("modifynvram", n, "inituefivarstore")
        if a.secureboot:
            vb("modifynvram", n, "enrollmssignatures")
            vb("modifynvram", n, "enrollorclpk")
            vb("modifynvram", n, "secureboot", "--enable")
    print(f"{n}: {cpus} vCPU · {ram} MB · {disco} GB · {fw}{' + Secure Boot' if a.secureboot else ''}"
          f"{' · cpu ' + cpu if cpu else ''} · serial em 127.0.0.1:{porta}")


def trocar_iso(a) -> None:
    alvo = "emptydrive" if a.arq == "nenhuma" else str(Path(a.arq).resolve())
    if estado(a.nome) == "running":
        vb("storageattach", nome_vm(a.nome), "--storagectl", "SATA", "--port", "1", "--type", "dvddrive",
           "--medium", alvo, "--forceunmount")
    else:
        vb("storageattach", nome_vm(a.nome), "--storagectl", "SATA", "--port", "1", "--type", "dvddrive", "--medium", alvo)
    print("ok")


# ------------------------------------------------------------------ ligar / escuta-serial

def ligar(a) -> None:
    n = nome_vm(a.nome)
    if estado(n) != "running":
        d = info(n)
        if not d:
            raise SystemExit(f"{n} não existe")
        conferir_cota(n, int(d["memory"]), int(d["cpus"]), de_noite(a), ligando=True)
        vb("startvm", n, "--type", "headless")
        vb("controlvm", n, "vm-process-priority", "low", checar=False)      # quem usa o PC passa na frente
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    log = pasta(n) / "escuta.log"
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_escuta", n],
                     stdout=open(log, "ab"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)
    print(f"{n} ligada · serial: {pasta(n) / 'serial.log'}")


def _escuta(a) -> None:
    """Fica conectado na serial enquanto a VM existir: grava a saída e envia os arquivos de entrada/."""
    n = nome_vm(a.nome)
    d = pasta(n)
    trava = d / "escuta.pid"
    trava.write_text(str(os.getpid()))
    porta = porta_serial(n)
    saida = open(d / "serial.log", "ab", buffering=0)
    while True:
        if estado(n) != "running":
            time.sleep(2)
            if estado(n) != "running":
                break
        try:
            s = socket.create_connection(("127.0.0.1", porta), timeout=3)
        except OSError:
            time.sleep(1)
            continue
        s.settimeout(0.3)
        try:
            while True:
                try:
                    dados = s.recv(65536)
                    if not dados:
                        break
                    saida.write(dados)
                except socket.timeout:
                    pass
                for f in sorted((d / "entrada").glob("*.in")):
                    s.sendall(f.read_bytes())
                    f.unlink()
                if trava.read_text().strip() != str(os.getpid()):
                    return                      # outra escuta assumiu
        except OSError:
            pass
        finally:
            s.close()
        time.sleep(0.5)


def serial(a) -> None:
    enviar_serial(a.nome, a.texto.encode().decode("unicode_escape").encode("latin-1"))


def enviar_serial(nome: str, dados: bytes) -> None:
    d = pasta(nome) / "entrada"
    d.mkdir(exist_ok=True)
    f = d / f"{time.time_ns()}.tmp"
    f.write_bytes(dados)
    f.rename(f.with_suffix(".in"))


def cmd_esperar(a) -> None:
    m = comum.esperar(pasta(a.nome), a.regex, a.tempo)
    if not m:
        raise SystemExit(f"não apareceu em {a.tempo:.0f} s: {a.regex}")
    print(m.group(0))


def shell(a) -> None:
    comum.shell(pasta(a.nome), a.comando, a.tempo, lambda dados: enviar_serial(a.nome, dados))


# ------------------------------------------------------------------ tela e teclado

def tela(a) -> None:
    n = nome_vm(a.nome)
    d = pasta(n) / "telas"
    d.mkdir(parents=True, exist_ok=True)
    arq = Path(a.arq) if a.arq else d / f"tela-{time.strftime('%H%M%S')}.png"
    vb("controlvm", n, "screenshotpng", str(arq))
    print(arq)


def mandar_scancodes(nome: str, seq: list[int]) -> None:
    for i in range(0, len(seq), 32):
        vb("controlvm", nome_vm(nome), "keyboardputscancode", *[f"{c:02x}" for c in seq[i:i + 32]])


def clicar(a) -> None:
    """Clique de mouse em (x, y) da tela da VM, em pixels, pela API COM do VirtualBox (o VBoxManage não tem mouse).
    Precisa do pywin32 (python -m pip install --user pywin32). A VM usa mouse "usbtablet" (posição absoluta)."""
    try:
        import win32com.client  # noqa: PLC0415
    except ImportError:
        raise SystemExit("clicar precisa do pywin32: python -m pip install --user pywin32")
    vbox = win32com.client.Dispatch("VirtualBox.VirtualBox")
    sessao = win32com.client.Dispatch("VirtualBox.Session")
    vbox.FindMachine(nome_vm(a.nome)).LockMachine(sessao, 1)      # 1 = LockType_Shared
    try:
        mouse = sessao.Console.Mouse
        botao = {"esq": 1, "dir": 2, "meio": 4}[a.botao]
        for _ in range(a.vezes):
            mouse.PutMouseEventAbsolute(a.x, a.y, 0, 0, 0)        # move
            time.sleep(0.15)
            mouse.PutMouseEventAbsolute(a.x, a.y, 0, 0, botao)    # aperta
            time.sleep(0.08)
            mouse.PutMouseEventAbsolute(a.x, a.y, 0, 0, 0)        # solta
            time.sleep(0.12)
    finally:
        sessao.UnlockMachine()


def tecla(a) -> None:
    for spec in a.teclas:
        mandar_scancodes(a.nome, combo(spec))
        time.sleep(a.pausa)


def teclas(a) -> None:
    if not a.abnt2:
        vb("controlvm", nome_vm(a.nome), "keyboardputstring", a.texto)
        return
    mandar_scancodes(a.nome, comum.codigos_do_texto(a.texto, ABNT2, "ABNT2"))


# ------------------------------------------------------------------ pausar, clonar, snapshot

def pausar(a) -> None:
    n = nome_vm(a.nome)
    if estado(n) != "running":
        raise SystemExit(f"{n} não está ligada ({estado(n)})")
    vb("controlvm", n, "savestate")
    print(f"{n} pausada em disco; para voltar: vm.py retomar {a.nome}")


def retomar(a) -> None:
    if estado(a.nome) != "saved":
        raise SystemExit(f"{nome_vm(a.nome)} não está pausada ({estado(a.nome)})")
    ligar(a)


def clonar(a) -> None:
    n, novo = nome_vm(a.nome), nome_vm(a.novo)
    if estado(n) not in ("poweroff", "aborted"):
        raise SystemExit(f"{n} tem de estar desligada para clonar (está: {estado(n)})")
    if estado(novo) != "inexistente":
        raise SystemExit(f"{novo} já existe")
    conferir_disco(tamanho(pasta(n)) / 2**30)
    vb("clonevm", n, "--name", novo, "--basefolder", str(LAB / "vms"), "--register", "--mode", "machine")
    (pasta(novo) / "entrada").mkdir(exist_ok=True)
    porta = porta_livre()               # a cópia vem com a porta serial da origem
    (pasta(novo) / "porta").write_text(str(porta))
    vb("modifyvm", novo, "--uart-mode1", "tcpserver", str(porta))
    print(f"{novo}: cópia de {n} · serial em 127.0.0.1:{porta}")


def parar_ja(n: str) -> None:
    """Desliga na hora, qualquer que seja o estado."""
    if estado(n) == "saved":
        vb("discardstate", n)
    elif estado(n) not in SEM_RAM:
        vb("controlvm", n, "poweroff", checar=False)
        for _ in range(20):
            time.sleep(1)
            if estado(n) in SEM_RAM:
                break
        time.sleep(1)                   # o VirtualBox ainda segura a VM por um instante


def rotulos(nome: str) -> list[str]:
    out = vb("snapshot", nome_vm(nome), "list", "--machinereadable", checar=False)
    return re.findall(r'^SnapshotName[-\d]*="(.*)"', out, re.M)


def snapshot(a) -> None:
    n, tem = nome_vm(a.nome), rotulos(a.nome)
    if a.acao == "listar":
        print("\n".join(tem) or "nenhum")
        return
    if not a.rotulo:
        raise SystemExit("diga o rótulo do snapshot")
    if a.acao == "tirar":
        if a.rotulo in tem:             # o VirtualBox aceita nomes repetidos, e aí "voltar" não sabe para qual
            raise SystemExit(f"{n} já tem o snapshot {a.rotulo!r}")
        vb("snapshot", n, "take", a.rotulo)
    elif a.rotulo not in tem:
        raise SystemExit(f"{n} não tem o snapshot {a.rotulo!r} (tem: {', '.join(tem) or 'nenhum'})")
    elif a.acao == "apagar":
        vb("snapshot", n, "delete", a.rotulo)
    else:
        parar_ja(n)
        vb("snapshot", n, "restore", a.rotulo)
        if estado(n) == "saved":        # tirado com a VM ligada
            vb("discardstate", n)
        log = pasta(n) / "serial.log"   # quem espera o próximo boot não pode casar com o texto do anterior
        if log.exists():
            shutil.copy(log, log.with_name("serial-anterior.log"))
            log.write_bytes(b"")
    print(f"{n}: snapshot {a.rotulo!r} — {a.acao}: ok")


# ------------------------------------------------------------------ resto

def desligar(a) -> None:
    n = nome_vm(a.nome)
    if a.forcar:
        parar_ja(n)
        print("desligada (forçado)")
        return
    if estado(n) != "running":
        print("já desligada" if estado(n) != "saved" else "está pausada: use retomar ou desligar --forcar")
        return
    vb("controlvm", n, "acpipowerbutton", checar=False)
    for _ in range(60):
        time.sleep(2)
        if estado(n) != "running":
            print("desligada")
            return
    parar_ja(n)
    print("desligada (forçado)")


def externo(a) -> None:
    """Um segundo disco virtual, o arquivo externo.vdi da pasta da VM, numa porta que aceita tirar e pôr com ela ligada."""
    n = nome_vm(a.nome)
    vdi = pasta(n) / "externo.vdi"

    def prender(meio: str) -> None:
        vb("storageattach", n, "--storagectl", "SATA", "--port", "2", "--type", "hdd", "--medium", meio,
           *([] if meio == "none" else ["--hotpluggable", "on"]))
    if a.acao == "criar":
        if estado(n) != "poweroff":
            raise SystemExit(f"{n} tem de estar desligada para ganhar o disco (está: {estado(n)})")
        vb("storagectl", n, "--name", "SATA", "--portcount", "3")
        if vdi.exists():
            prender("none")
            vb("closemedium", "disk", str(vdi), "--delete")
        vb("createmedium", "disk", "--filename", str(vdi), "--size", str(a.mb), "--format", "VDI")
    elif not vdi.exists():
        raise SystemExit(f"{n} não tem disco externo: use externo {a.nome} criar")
    prender("none" if a.acao == "tirar" else str(vdi))
    print("ok")


def destruir(a) -> None:
    n = nome_vm(a.nome)
    if not n.startswith(PREFIXO):
        raise SystemExit("só destruo VMs do laboratório (gros-lab-*)")
    parar_ja(n)
    if estado(n) != "inexistente":
        vb("unregistervm", n, "--delete-all")
    shutil.rmtree(pasta(n), ignore_errors=True)
    print(f"{n} destruída")


def listar(_a) -> None:
    for linha in vb("list", "vms").splitlines():
        nome = linha.split('"')[1]
        if nome.startswith(PREFIXO):
            print(f"{nome:28s} {estado(nome):12s} serial 127.0.0.1:{porta_serial(nome)}")


def main() -> None:
    a = comum.analisador("Laboratório de VMs do GROS (VirtualBox)", {
        "criar": criar, "ligar": ligar, "retomar": retomar, "pausar": pausar, "destruir": destruir, "_escuta": _escuta,
        "clonar": clonar, "snapshot": snapshot, "estado": lambda a: print(estado(a.nome)), "desligar": desligar, "iso": trocar_iso, "externo": externo,
        "tela": tela, "teclas": teclas, "clicar": clicar, "tecla": tecla, "serial": serial, "esperar": cmd_esperar,
        "shell": shell, "listar": listar}, internas=("_escuta",)).parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
