"""O que o lab/vbox/vm.py (VirtualBox) e o lab/qemu/vm.py (QEMU) têm igual: a linha de comando, os perfis do
lab/lab.conf, o shell pela serial e os códigos de teclado. Quem fala com a máquina virtual é cada um deles.

As funções recebem a pasta da VM (GROS_LAB/vms/gros-lab-<nome>), onde o serial.log guarda tudo que saiu na ttyS0.
"""
from __future__ import annotations

import argparse
import configparser
import re
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PREFIXO = "gros-lab-"


def nome_vm(nome: str) -> str:
    if re.search(r"[\\/:]|\.\.", nome):               # vira caminho: "gros-lab-x/../gros-forja" apagaria a forja
        raise SystemExit(f"nome de VM inválido: {nome}")
    return nome if nome.startswith(PREFIXO) else PREFIXO + nome


def conf() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(inline_comment_prefixes=("#",))
    cp.read(REPO / "lab" / "lab.conf", encoding="utf-8")
    return cp


def perfil(nome: str) -> dict[str, str]:
    cp = conf()
    sec = f"vm.{nome}"
    if not cp.has_section(sec):
        raise SystemExit(f"perfil desconhecido: {nome} (veja lab/lab.conf)")
    return dict(cp[sec])


def tamanhos(a, p: dict[str, str]) -> tuple[int, int, int, str]:
    """(RAM em MB, vCPUs, disco em GB, firmware): o que veio na linha de comando vale mais que o perfil."""
    return (a.ram or int(float(p.get("ram_gb", "4")) * 1024), a.cpus or int(p.get("vcpus", "2")),
            a.disco or int(p.get("disco_gb", "32")), a.firmware or p.get("firmware", "uefi"))


# ------------------------------------------------------------------ serial

def ler_log(pasta: Path) -> str:
    f = pasta / "serial.log"
    return f.read_bytes().decode("utf-8", errors="replace") if f.exists() else ""


def esperar(pasta: Path, regex: str, tempo: float, desde: int = 0, passo: float = 1,
            viva: Callable[[], bool] = lambda: True) -> re.Match | None:
    """Espera a expressão aparecer no log da serial. Com a VM apagada (viva() falso), nada mais vai aparecer: desiste."""
    fim = time.time() + tempo
    r = re.compile(regex, re.M)
    while time.time() < fim:
        ligada = viva()                 # antes de ler: o que ela escreveu ao apagar ainda conta
        m = r.search(ler_log(pasta), desde)
        if m:
            return m
        if not ligada:
            break
        time.sleep(passo)
    return None


# OSC (ESC ] ... BEL/ST): o systemd do 26.04 põe "OSC 3008" (contexto do shell) no prompt e antes de cada comando
OSC = r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
ANSI = re.compile(OSC + r"|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][0-9A-B]|\r")


def shell(pasta: Path, comando: str, tempo: float, enviar: Callable[[bytes], None], **espera) -> None:
    """Roda um comando no shell da ttyS0 (já logado), mostra a saída e sai com o código dele."""
    marca = uuid.uuid4().hex[:10]
    desde = max(0, len(ler_log(pasta)) - 4096)
    # as marcas valem no fim da linha: no eco da linha digitada vêm seguidas de ";" ou de "$?" e não casam
    # num subshell: um "exit" no comando não pode encerrar o login da serial
    enviar(f"echo __INI_{marca}__; ( {comando}\n); echo __FIM_{marca}__ $?\n".encode())
    # sem âncora no começo: a marca pode vir depois do prompt de continuação ("> ") e de um OSC 3008
    m = esperar(pasta, rf"__FIM_{marca}__ (\d+)\r?$", tempo, desde, **espera)
    texto = ler_log(pasta)
    if not m:
        print(ANSI.sub("", texto[-3000:]))
        raise SystemExit(f"o comando não terminou em {tempo:.0f} s")
    ini = re.compile(rf"__INI_{marca}__\r?$", re.M).search(texto, desde, m.start())
    trecho = ANSI.sub("", texto[ini.end() if ini else m.start():m.start()])
    print(trecho.strip("\n").rstrip())
    sys.exit(int(m.group(1)))


# ------------------------------------------------------------------ teclado

SC = {  # conjunto 1 (make); solta = make | 0x80
    "esc": [0x01], "1": [0x02], "2": [0x03], "3": [0x04], "4": [0x05], "5": [0x06], "6": [0x07], "7": [0x08],
    "8": [0x09], "9": [0x0A], "0": [0x0B], "minus": [0x0C], "equal": [0x0D], "backspace": [0x0E], "tab": [0x0F],
    "q": [0x10], "w": [0x11], "e": [0x12], "r": [0x13], "t": [0x14], "y": [0x15], "u": [0x16], "i": [0x17],
    "o": [0x18], "p": [0x19], "enter": [0x1C], "ctrl": [0x1D], "a": [0x1E], "s": [0x1F], "d": [0x20], "f": [0x21],
    "g": [0x22], "h": [0x23], "j": [0x24], "k": [0x25], "l": [0x26], "shift": [0x2A], "z": [0x2C], "x": [0x2D],
    "c": [0x2E], "v": [0x2F], "b": [0x30], "n": [0x31], "m": [0x32], "alt": [0x38], "space": [0x39],
    "f1": [0x3B], "f2": [0x3C], "f3": [0x3D], "f4": [0x3E], "f5": [0x3F], "f6": [0x40], "f7": [0x41],
    "f8": [0x42], "f9": [0x43], "f10": [0x44], "f11": [0x57], "f12": [0x58],
    "up": [0xE0, 0x48], "down": [0xE0, 0x50], "left": [0xE0, 0x4B], "right": [0xE0, 0x4D],
    "home": [0xE0, 0x47], "end": [0xE0, 0x4F], "pgup": [0xE0, 0x49], "pgdn": [0xE0, 0x51],
    "del": [0xE0, 0x53], "meta": [0xE0, 0x5B], "altgr": [0xE0, 0x38],
}

# ABNT2: caractere -> (tecla, shift, altgr). Letras e dígitos iguais ao US.
ABNT2 = {
    " ": ("space", 0, 0), "\n": ("enter", 0, 0), "\t": ("tab", 0, 0),
    "-": ("minus", 0, 0), "_": ("minus", 1, 0), "=": ("equal", 0, 0), "+": ("equal", 1, 0),
    "!": ("1", 1, 0), "@": ("2", 1, 0), "#": ("3", 1, 0), "$": ("4", 1, 0), "%": ("5", 1, 0),
    "&": ("7", 1, 0), "*": ("8", 1, 0), "(": ("9", 1, 0), ")": ("0", 1, 0),
    ",": ([0x33], 0, 0), "<": ([0x33], 1, 0), ".": ([0x34], 0, 0), ">": ([0x34], 1, 0),
    ";": ([0x35], 0, 0), ":": ([0x35], 1, 0), "/": ([0x73], 0, 0), "?": ([0x73], 1, 0),
    "'": ([0x29], 0, 0), '"': ([0x29], 1, 0), "[": ([0x1B], 0, 0), "{": ([0x1B], 1, 0),
    "]": ([0x2B], 0, 0), "}": ([0x2B], 1, 0), "\\": ([0x56], 0, 0), "|": ([0x56], 1, 0),
    "ç": ([0x27], 0, 0), "Ç": ([0x27], 1, 0),
    "~": ([0x28], 0, 0, " "), "^": ([0x28], 1, 0, " "), "`": ([0x1A], 1, 0, " "),
}


def solta(c: list[int]) -> list[int]:
    return c[:-1] + [c[-1] | 0x80]


def combo(spec: str) -> list[int]:
    partes = spec.lower().split("+")
    for p in partes:
        if p not in SC:
            raise SystemExit(f"tecla desconhecida: {p}")
    seq: list[int] = []
    for p in partes:
        seq += SC[p]
    for p in reversed(partes):
        seq += solta(SC[p])
    return seq


def codigos_do_texto(texto: str, mapa: dict, layout: str) -> list[int]:
    """Os códigos de apertar e soltar que digitam o texto num teclado com esse mapa."""
    seq: list[int] = []
    for ch in texto:
        if ch.isascii() and ch.isalnum():
            k, sh, ag, morta = ch.lower(), ch.isupper(), 0, None
        elif ch in mapa:
            k, sh, ag, *resto = mapa[ch]
            morta = resto[0] if resto else None
        else:
            raise SystemExit(f"sem mapeamento {layout} para {ch!r}")
        cod = SC[k] if isinstance(k, str) else k
        if sh:
            seq += SC["shift"]
        if ag:
            seq += SC["altgr"]
        seq += cod + solta(cod)
        if ag:
            seq += solta(SC["altgr"])
        if sh:
            seq += solta(SC["shift"])
        if morta:        # tecla morta (~ ^ `): espaço para sair o próprio caractere
            seq += SC["space"] + solta(SC["space"])
    return seq


# ------------------------------------------------------------------ linha de comando

def analisador(descricao: str, acoes: dict[str, Callable], internas: tuple[str, ...] = ()) -> argparse.ArgumentParser:
    """Os subcomandos e opções dos dois vm.py: os roteiros só conhecem isto. `internas` são os que cada um chama a si mesmo."""
    ap = argparse.ArgumentParser(prog="vm.py", description=descricao)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def novo(nome: str, com_vm: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(nome)
        p.set_defaults(f=acoes[nome])
        if com_vm:
            p.add_argument("nome")
        return p

    p = novo("criar"); p.add_argument("--perfil", required=True)
    p.add_argument("--iso"); p.add_argument("--firmware", choices=["uefi", "bios"]); p.add_argument("--secureboot", action="store_true")
    p.add_argument("--ram", type=int); p.add_argument("--cpus", type=int); p.add_argument("--disco", type=int)
    p.add_argument("--noite", action="store_true")
    for nome in ("ligar", "retomar"):
        novo(nome).add_argument("--noite", action="store_true")
    for nome in ("pausar", "destruir", "estado", *internas):
        novo(nome)
    novo("clonar").add_argument("novo")
    p = novo("snapshot"); p.add_argument("acao", choices=["tirar", "voltar", "apagar", "listar"]); p.add_argument("rotulo", nargs="?")
    p = novo("desligar"); p.add_argument("--forcar", action="store_true")
    p = novo("iso"); p.add_argument("arq")
    # o HD externo de mentira: criar (vazio, com a VM desligada), tirar e pôr com ela andando
    p = novo("externo"); p.add_argument("acao", choices=["criar", "tirar", "por"]); p.add_argument("--mb", type=int, default=6144)
    p = novo("tela"); p.add_argument("arq", nargs="?")
    p = novo("teclas"); p.add_argument("texto"); p.add_argument("--abnt2", action="store_true")
    p = novo("clicar"); p.add_argument("x", type=int); p.add_argument("y", type=int)
    p.add_argument("--botao", choices=["esq", "dir", "meio"], default="esq"); p.add_argument("--vezes", type=int, default=1)
    p = novo("tecla"); p.add_argument("teclas", nargs="+"); p.add_argument("--pausa", type=float, default=0.15)
    p = novo("serial"); p.add_argument("texto")
    p = novo("esperar"); p.add_argument("regex"); p.add_argument("--tempo", type=float, default=300)
    p = novo("shell"); p.add_argument("comando"); p.add_argument("--tempo", type=float, default=120)
    novo("listar", com_vm=False)
    return ap
