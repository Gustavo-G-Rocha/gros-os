"""Peças comuns dos roteiros de teste em VM (testar-iso.py, instalar-iso.py): dirigir a VM, anotar e relatar.

Um roteiro cria a VM, avança por marcos (com capturas), roda checagens pelo shell da serial e grava
GROS_LAB/relatorios/<data>-<nome>/relatorio.md. Passou só se toda checagem obrigatória passou.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
LAB = Path(os.environ.get("GROS_LAB") or ("D:/gros-lab" if os.name == "nt" else "/srv/gros-lab"))

# O boot parou de vez: depois de uma destas linhas o login não vem mais, e esperar o tempo todo só gasta máquina
NAO_SOBE = r"Kernel panic - not syncing|You are in emergency mode|for maintenance|\(initramfs\) *$|Freezing execution|" \
          r"you need to load the kernel first"


def programa_vm(escolha: str | None = None) -> Path:
    """O vm.py que dirige as VMs: VirtualBox no Windows, QEMU no Linux. GROS_LAB_VM=vbox|qemu manda."""
    qual = escolha or os.environ.get("GROS_LAB_VM") or ("vbox" if os.name == "nt" else "qemu")
    if qual not in ("vbox", "qemu"):
        sys.exit(f"GROS_LAB_VM={qual}: só existe vbox ou qemu")
    return AQUI.parent / qual / "vm.py"


VM = [sys.executable, str(programa_vm())]
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("PYTHONUTF8", "1")
for _fluxo in (sys.stdout, sys.stderr):              # no Windows, saída redirecionada sairia sem os acentos
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

# variáveis da sessão Plasma de um usuário, para abrir programa nela a partir da serial
SESSAO = ('eval "$(tr "\\0" "\\n" < /proc/$(pgrep -u $(id -un) -x plasmashell | head -1)/environ | '
          'grep -E "^(WAYLAND_DISPLAY|DISPLAY|XAUTHORITY|XDG_RUNTIME_DIR|DBUS_SESSION_BUS_ADDRESS|XDG_SESSION_TYPE|'
          'XDG_CURRENT_DESKTOP|KDE_FULL_SESSION|XDG_DATA_DIRS|XDG_CONFIG_DIRS)=" | sed "s/^/export /; s/=/=\\"/; s/$/\\"/")"')


def vm(*args: str, checar: bool = True, tempo: float | None = None) -> subprocess.CompletedProcess:
    r = subprocess.run([*VM, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=tempo)
    if checar and r.returncode != 0:
        raise RuntimeError(f"vm.py {' '.join(args)[:200]} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


class Parou(RuntimeError):
    """O roteiro não tem como seguir (a VM não chegou no ponto esperado)."""


class Roteiro:
    def __init__(self, titulo: str, nome: str):
        self.nome = nome
        agora = dt.datetime.now().strftime("%Y%m%d-%H%M")
        self.pasta = LAB / "relatorios" / f"{agora}-{nome}"
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.linhas = [f"# {titulo}", "", f"- VM: gros-lab-{nome}", f"- Início: {agora}", ""]
        self.checagens: list[tuple[str, bool, bool, str]] = []
        self.capturas = 0
        self.ok = True
        self.t0 = time.time()

    # ---- anotar
    def marco(self, texto: str) -> None:
        texto = texto.strip()
        print(f"[{time.time() - self.t0:6.0f} s] {texto}", flush=True)
        self.linhas.append(f"- `{time.time() - self.t0:5.0f} s` {texto}")

    def captura(self, rotulo: str) -> Path:
        self.capturas += 1
        arq = self.pasta / f"{self.capturas:02d}-{rotulo}.png"
        vm("tela", self.nome, str(arq), checar=False)
        if arq.exists():
            self.linhas.append(f"\n![{rotulo}]({arq.name})\n")
        return arq

    def tela_parada(self, antes: bytes = b"", tempo: float = 120) -> bytes:
        """Espera a tela ficar diferente de `antes` e parar de mexer (duas capturas iguais); devolve a captura.
        Pausa de tempo fixo não serve: com o PC cheio, uma página que leva 1 s chega a levar 30."""
        arq, fim, ultima = self.pasta / ".tela.png", time.time() + tempo, b""
        while time.time() < fim:
            vm("tela", self.nome, str(arq), checar=False)
            agora = arq.read_bytes() if arq.exists() else b""
            if agora and agora == ultima and agora != antes:
                break
            ultima = agora
            time.sleep(1)
        arq.unlink(missing_ok=True)
        return ultima

    # ---- dirigir
    def sh(self, comando: str, tempo: float = 120) -> tuple[int, str]:
        r = vm("shell", self.nome, comando, "--tempo", str(tempo), checar=False, tempo=tempo + 30)
        return r.returncode, (r.stdout + (r.stderr if r.returncode not in (0, 1) else "")).strip()

    def esperar_serial(self, regex: str, tempo: float) -> bool:
        return vm("esperar", self.nome, regex, "--tempo", str(tempo), checar=False, tempo=tempo + 30).returncode == 0

    def esperar_ate(self, comando: str, tempo: float, passo: float = 10) -> bool:
        """Repete o comando no shell da serial até ele sair com 0."""
        fim = time.time() + tempo
        while time.time() < fim:
            if self.sh(comando, 60)[0] == 0:
                return True
            time.sleep(passo)
        return False

    def tecla(self, *specs: str, pausa: float = 0.3) -> None:
        vm("tecla", self.nome, *specs, "--pausa", str(pausa))

    def digitar(self, texto: str) -> None:
        vm("teclas", self.nome, texto, "--abnt2")

    def clicar(self, x: int, y: int) -> None:
        vm("clicar", self.nome, str(x), str(y))

    def log_serial(self) -> int:
        """Tamanho atual do log da serial: quem espera um segundo boot olha só daqui para a frente."""
        f = LAB / "vms" / f"gros-lab-{self.nome}" / "serial.log"
        return f.stat().st_size if f.exists() else 0

    def girar_serial(self) -> None:
        """Guarda o log da serial do boot anterior no relatório e começa outro, para as esperas não casarem com o velho."""
        f = LAB / "vms" / f"gros-lab-{self.nome}" / "serial.log"
        if f.exists():
            n = len(list(self.pasta.glob("serial-*.log"))) + 1
            shutil.copy(f, self.pasta / f"serial-{n}.log")
            with open(f, "wb"):
                pass

    def esperar_login(self, tempo: float) -> bool:
        """Espera o login na serial; desiste antes do tempo se o boot parou de vez."""
        r = vm("esperar", self.nome, rf"login: *$|{NAO_SOBE}", "--tempo", str(tempo), checar=False, tempo=tempo + 30)
        if r.returncode == 0 and not r.stdout.startswith("login:"):
            self.marco(f"o boot parou: {r.stdout.strip()}")
            return False
        return r.returncode == 0

    def entrar_pela_serial(self, usuario: str, senha: str = "", tempo: float = 900) -> None:
        if not self.esperar_login(tempo):
            self.captura("sem-login")
            raise Parou(f"o login da serial não apareceu (espera de até {tempo:.0f} s)")
        self.marco("login na serial disponível")
        vm("serial", self.nome, usuario + "\\n")
        time.sleep(3)
        vm("serial", self.nome, senha + "\\n")
        time.sleep(4)
        vm("serial", self.nome, "export TERM=dumb PAGER=cat SYSTEMD_PAGER= SYSTEMD_COLORS=0; stty -echo cols 200\\n")
        time.sleep(2)
        if self.sh("true", 60)[0] != 0:
            self.captura("sem-shell")
            raise Parou("o shell da serial não respondeu depois do login")

    def boot_ao_vivo(self) -> None:
        """Do GRUB da ISO até o shell do usuário ao vivo, pela entrada de diagnóstico (tecla D: console na serial)."""
        if self.esperar_serial(r"experimentar ou instalar|GNU GRUB", 180):
            # primeiro segura a contagem de 8 s: com o PC cheio, só a captura já passa disso e o menu segue sozinho, sem serial
            self.tecla("up", pausa=0)
            self.marco("menu do GRUB apareceu na serial")
            self.captura("grub")
            vm("serial", self.nome, "d")
        else:
            self.marco("menu do GRUB não apareceu na serial em 180 s; tentando a tecla D pelo teclado")
            self.captura("sem-grub-na-serial")
            vm("teclas", self.nome, "d", checar=False)
        self.marco("kernel iniciou" if self.esperar_serial(r"Linux version|Booting", 240)
                   else "kernel não apareceu na serial em 240 s")
        self.entrar_pela_serial("gros")

    # ---- menu do GRUB (o do sistema instalado, com o console do laboratório na serial)
    def tela_grub(self) -> list[str]:
        return desenhar_terminal((LAB / "vms" / f"gros-lab-{self.nome}" / "serial.log").read_bytes())

    def escolher_no_grub(self, *opcoes_re: str, tempo: float = 120) -> None:
        """Entra em cada nível do menu pela linha que casa com a expressão, descendo com a seta, como uma pessoa faria.
        A tela é lida pela serial, que tem 80 colunas: título comprido aparece cortado, com ">" no fim."""
        for nivel, expr in enumerate(opcoes_re):
            alvo, fim, vistas = re.compile(expr), time.time() + tempo, 0
            while True:
                marcada = next((x for x in self.tela_grub() if re.match(r"\s*[|│]?\*", x)), "")
                if marcada and alvo.search(marcada):
                    break
                if time.time() > fim or vistas > 80:
                    self.captura("grub-nao-achei")
                    raise Parou(f"não achei no menu do GRUB (nível {nivel + 1}): {expr}\n" + "\n".join(self.tela_grub()))
                if marcada:
                    # seta para baixo pelo teclado: na serial ela são três bytes, e se atrasam 12 ms o GRUB entende Esc e sai do submenu
                    self.tecla("down", pausa=0)
                    vistas += 1
                time.sleep(1)
            self.captura(f"grub-nivel-{nivel + 1}")
            vm("serial", self.nome, "\\r")
            time.sleep(2)

    def esperar_plasma(self, usuario: str, tempo: float = 900) -> bool:
        if self.esperar_ate(f"pgrep -u {usuario} -x plasmashell >/dev/null", tempo):
            self.marco("plasmashell rodando")
            return True
        self.marco(f"plasmashell não subiu em {tempo:.0f} s")
        self.captura("sem-plasma")
        return False

    # ---- checar e relatar
    def checar(self, lista: list[tuple[str, str, bool]], tempo: float = 120) -> None:
        for desc, cmd, obrigatoria in lista:
            cod, saida = self.sh(cmd, tempo)
            self.anotar(desc, cod == 0, saida, obrigatoria)

    def anotar(self, desc: str, passou: bool, saida: str = "", obrigatoria: bool = True) -> None:
        self.checagens.append((desc, obrigatoria, passou, saida))
        if obrigatoria and not passou:
            self.ok = False
        print(f"   {'ok   ' if passou else ('FALHA' if obrigatoria else 'info ')} {desc}", flush=True)
        if obrigatoria and not passou and saida:
            print("         " + re.sub(r"\n", "\n         ", saida[-600:]), flush=True)

    def relatorio(self) -> Path:
        f = LAB / "vms" / f"gros-lab-{self.nome}" / "serial.log"
        if f.exists():
            shutil.copy(f, self.pasta / "serial.log")
        t = [*self.linhas, "", "## Checagens", "", "| Checagem | Obrigatória | Resultado |", "|---|---|---|"]
        for desc, obrig, passou, _ in self.checagens:
            t.append(f"| {desc} | {'sim' if obrig else 'não'} | {'ok' if passou else 'FALHA' if obrig else 'ver saída'} |")
        t += ["", "## Saídas", ""]
        for desc, _, _, saida in self.checagens:
            t += [f"### {desc}", "```", saida[-4000:], "```", ""]
        t.append(f"**Resultado: {'PASSOU' if self.ok else 'FALHOU'}** em {time.time() - self.t0:.0f} s")
        arq = self.pasta / "relatorio.md"
        arq.write_text("\n".join(t), encoding="utf-8")
        print(f"{'PASSOU' if self.ok else 'FALHOU'} · relatório: {arq}")
        return arq


def desenhar_terminal(dados: bytes, linhas: int = 60, colunas: int = 132) -> list[str]:
    """Interpreta o que um programa de tela cheia (o GRUB) mandou pela serial e devolve a tela como ficou."""
    grade = [[" "] * colunas for _ in range(linhas)]
    y = x = 0
    texto = dados.decode("utf-8", errors="replace")
    for m in re.finditer(r"\x1b\[([0-9;?]*)([A-Za-z])|\x1b.|([\r\n\x08])|([^\x1b\r\n\x08]+)", texto):
        args, letra, controle, escrito = m.group(1), m.group(2), m.group(3), m.group(4)
        if letra:
            n = [int(v) if v.isdigit() else 0 for v in (args or "").lstrip("?").split(";")]
            if letra in "Hf":
                y, x = max(0, (n[0] or 1) - 1), max(0, ((n[1] if len(n) > 1 else 1) or 1) - 1)
            elif letra == "J" and n[0] in (0, 2):
                ini = 0 if n[0] == 2 else y
                for i in range(min(ini, linhas), linhas):
                    grade[i] = [" "] * colunas
                if n[0] == 2:
                    y = x = 0
            elif letra == "K":
                for c in range(x, colunas):
                    if y < linhas:
                        grade[y][c] = " "
            elif letra in "ABCD":
                d = n[0] or 1
                y, x = {"A": (y - d, x), "B": (y + d, x), "C": (y, x + d), "D": (y, x - d)}[letra]
                y, x = max(0, y), max(0, x)
        elif controle == "\r":
            x = 0
        elif controle == "\n":
            y += 1
        elif controle == "\x08":
            x = max(0, x - 1)
        elif escrito:
            for ch in escrito:
                if 0 <= y < linhas and 0 <= x < colunas:
                    grade[y][x] = ch
                x += 1
        if y >= linhas:                      # rolou: descarta o topo
            for _ in range(y - linhas + 1):
                grade.pop(0)
                grade.append([" "] * colunas)
            y = linhas - 1
    return ["".join(g).rstrip() for g in grade if "".join(g).strip()]


def criar_vm(r: Roteiro, iso: Path, a) -> None:
    """Cria (do zero) e liga a VM do roteiro com as opções comuns da linha de comando."""
    vm("destruir", r.nome, checar=False)
    args = ["criar", r.nome, "--perfil", a.perfil, "--iso", str(iso), "--firmware", a.firmware]
    if a.secureboot:
        args.append("--secureboot")
    if a.ram:
        args += ["--ram", str(a.ram)]
    if a.cpus:
        args += ["--cpus", str(a.cpus)]
    r.marco(vm(*args).stdout)
    vm("ligar", r.nome)


def opcoes(ap) -> None:
    ap.add_argument("iso")
    ap.add_argument("--firmware", choices=["uefi", "bios"], default="uefi")
    ap.add_argument("--secureboot", action="store_true")
    ap.add_argument("--perfil", default="a-normal", help="perfil do lab/lab.conf")
    ap.add_argument("--ram", type=int, help="MB (o instalador exige 3,5 GB)")
    ap.add_argument("--cpus", type=int)
    ap.add_argument("--nome")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
