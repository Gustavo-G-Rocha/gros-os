#!/usr/bin/python3 -I
"""Terminal suspenso do Operador (Meta+C; plano 5.8, ADR 0043). Instalado em /usr/lib/gros/agent/terminal.py.

    terminal.py                    um terminal só: o 1º toque cria, os seguintes escondem e mostram a mesma conversa
    terminal.py --pedido TEXTO     janela à parte, com o Claude já respondendo ao pedido (KRunner)
    terminal.py --sessao [PEDIDO]  o que roda dentro do Konsole: explica o que impede, ou abre o `gros claude`

Nada fica residente além do próprio Konsole. Quem esconde e mostra a janela é o KWin, com um script de uma vez só pelo
D-Bus: no Wayland um programa não mexe na janela de outro. Somente biblioteca padrão.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
from urllib.parse import quote, unquote

AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, AQUI)

import ganchos  # noqa: E402

KONSOLE = ganchos.ajuste("GROS_KONSOLE", "/usr/bin/konsole")
GROS = ganchos.ajuste("GROS_GROS", "/usr/bin/gros")
BUSCTL = ganchos.ajuste("GROS_BUSCTL", "/usr/bin/busctl")
SYSTEMD_RUN = ganchos.ajuste("GROS_SYSTEMD_RUN", "/usr/bin/systemd-run")
EU = os.path.realpath(__file__)
SCRIPT_KWIN = "gros-operador"
# o app_id da janela é o do .desktop: o Plasma mostra "Claude Operador" na barra, separado dos outros terminais
DESKTOP = "org.gros.operador"


def impedimento() -> str:
    """Por que o Claude não abre agora, e o que fazer; "" se abre."""
    if ganchos.parado():
        return "O agente está em parada de emergência. Para voltar, num terminal: gros agent start"
    if ganchos.nivel() == 0:
        return "O agente está desligado (nível 0). Para ligar, num terminal: gros agent level 1"
    if not shutil.which("claude"):
        return "O Claude Code não está instalado. Para instalar, num terminal: gros install claude"
    return ""


def em_escopo(argv: list[str]) -> list[str]:
    """argv num escopo próprio do systemd: quem nos chama (plasmashell, D-Bus) pode reiniciar, ou ser morto por falta de
    RAM, sem levar a conversa junto. O systemd-run --scope vira o próprio programa, então o PID é o mesmo."""
    if os.path.exists(os.path.join(os.path.dirname(ganchos.ESTADO), "systemd", "private")) and os.access(SYSTEMD_RUN, os.X_OK):
        return [SYSTEMD_RUN, "--user", "--scope", "--quiet", "--collect", "--slice=app.slice", "--", *argv]
    return argv


def abrir_konsole(*texto: str) -> int:
    """Konsole novo, em processo próprio, rodando a sessão. Devolve o PID. O pedido vai codificado (%24 no lugar de $)
    porque o Konsole troca $VARIÁVEL dentro dos argumentos do comando que ele abre."""
    argv = [KONSOLE, "--separate", "--desktopfile", DESKTOP, "--profile", "GROS-Claude", "-e", EU, "--sessao", *map(quote, texto)]
    return subprocess.Popen(em_escopo(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True).pid


# ---------------------------------------------------------------- um terminal só

def _nascimento(pid: int) -> str:
    """Hora em que o processo nasceu (campo 22 do stat): PID reaproveitado por outro programa não engana."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            campos = f.read().rpartition(")")[2].split()
        return "" if campos[0] in "ZX" else campos[19]
    except (OSError, IndexError):
        return ""


def aberto() -> int:
    """PID do Konsole do Meta+C, ou 0."""
    try:
        with open(os.path.join(ganchos.ESTADO, "operador.json"), encoding="utf-8") as f:
            nota = json.load(f)
        pid = int(nota["pid"])
        return pid if nota["nasceu"] and nota["nasceu"] == _nascimento(pid) else 0
    except (OSError, ValueError, KeyError, TypeError):
        return 0


SCRIPT = """
const pid = %(pid)d, nova = %(nova)s;
function dele(w) { return w.pid === pid && w.normalWindow && !w.transient; }
function mostrar(w) {
    if (!w.onAllDesktops) w.desktops = [workspace.currentDesktop];
    if (w.output !== workspace.activeScreen) workspace.sendClientToScreen(w, workspace.activeScreen);
    w.minimized = false;
    workspace.activeWindow = w;
}
function descer(w) {
    const a = workspace.clientArea(KWin.MaximizeArea, w);
    w.frameGeometry = {x: a.x, y: a.y, width: a.width, height: Math.round(a.height / 2)};
}
if (nova) {
    const chegou = w => { if (dele(w)) { workspace.windowAdded.disconnect(chegou); descer(w); } };
    workspace.windowAdded.connect(chegou);
    workspace.windowList().filter(dele).forEach(chegou);
} else {
    const w = workspace.windowList().find(dele);
    if (w && workspace.activeWindow === w) w.minimized = true;
    else if (w) mostrar(w);
}
"""


def _kwin(objeto: str, *args: str) -> str | None:
    r = subprocess.run([BUSCTL, "--user", "--json=short", "call", "org.kde.KWin", objeto, *args],
                       capture_output=True, text=True, timeout=10)
    return r.stdout if r.returncode == 0 else None


def janela(pid: int, nova: bool) -> bool:
    """Manda o KWin pôr a janela nova na metade de cima da tela, ou esconder/mostrar a que existe."""
    caminho = os.path.join(ganchos.ESTADO, "operador.js")
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(SCRIPT % {"pid": pid, "nova": "true" if nova else "false"})
    try:
        _kwin("/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s", SCRIPT_KWIN)
        saida = _kwin("/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss", caminho, SCRIPT_KWIN)
        numero = json.loads(saida)["data"][0] if saida else -1
        return numero >= 0 and _kwin(f"/Scripting/Script{numero}", "org.kde.kwin.Script", "run") is not None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return False


def alternar() -> int:
    os.makedirs(ganchos.ESTADO, mode=0o700, exist_ok=True)
    with open(os.path.join(ganchos.ESTADO, "operador.lock"), "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)           # dois toques seguidos não criam dois terminais
        pid = aberto()
        if pid:
            if janela(pid, nova=False):
                return 0
            print("gros: o KWin não respondeu; a janela do Operador continua onde está.", file=sys.stderr)
            return 1
        pid = abrir_konsole()
        with open(os.path.join(ganchos.ESTADO, "operador.json"), "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "nasceu": _nascimento(pid)}, f)
        janela(pid, nova=True)                      # sem o KWin a janela só não desce do topo
        return 0


# ---------------------------------------------------------------- dentro do Konsole

def _marca_da_conversa() -> str:
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "gros", "operador-conversa")


def _perguntar(texto: str) -> str | None:
    """A resposta, ou None se a pessoa fechou (Ctrl+D ou Ctrl+C)."""
    try:
        return input(texto).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def sessao(pedido: str) -> int:
    motivo = impedimento()
    if motivo:
        print(motivo)
        _perguntar("\nEnter fecha. ")
        return 1
    ajuda = subprocess.run([GROS, "claude", "--help"], capture_output=True, text=True, timeout=30).stdout
    marca = _marca_da_conversa()
    argv = [GROS, "claude"]
    if pedido:
        if "pedido" in ajuda:
            argv += ["--", pedido]
        else:                                       # gros sem `claude 'pedido'`: o Claude Code direto
            argv = ["claude", "--", pedido]
    elif "--continuar" in ajuda and os.path.exists(marca):
        r = _perguntar("A última conversa terminou. Continuar de onde parou? [S/n] ")
        if r is None:
            return 0
        if r in ("", "s", "sim"):
            if subprocess.run([*argv, "--continuar"]).returncode == 0:
                return 0
            print("\nNão deu para continuar a conversa anterior; abrindo uma nova.\n")
    if not pedido:
        try:
            os.makedirs(os.path.dirname(marca), mode=0o700, exist_ok=True)
            with open(marca, "w"):
                pass
        except OSError:
            pass
    cod = subprocess.run(argv).returncode
    if cod != 0:                                    # senão a janela some com o motivo do erro dentro
        _perguntar(f"\nO Claude saiu com o código {cod}. Enter fecha. ")
    return cod


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--sessao"]:
        return sessao(unquote(args[1]) if len(args) > 1 else "")
    if args[:1] == ["--pedido"] and len(args) == 2:
        abrir_konsole(args[1])
        return 0
    if args:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    return alternar()


if __name__ == "__main__":
    sys.exit(main())
