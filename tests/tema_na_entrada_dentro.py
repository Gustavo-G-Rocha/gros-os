#!/usr/bin/env python3
"""Roda DENTRO do chroot de tests/tema-na-entrada-chroot.sh, como root: entra no Plasma seis vezes e confere o tema.

Em cada entrada: o que já estava escolhido quando o kwin subiu, se o kded trocou as cores no meio da subida (é o defeito: quem
leu antes fica no tema velho) e, na imagem, papel de parede, painel, barra de título e Boas-vindas no mesmo tema. A primeira
entrada é sem o script, e tem de mostrar o defeito: se não mostrar, este teste não prova nada.
"""
import configparser
import importlib.util
import json
import os
import pwd
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path("/opt/t")
SAIDA = AQUI / "saida"
SCRIPT = Path("/etc/xdg/plasma-workspace/env/10-gros-tema.sh")
UID, U = 4344, "k44"
CASA = Path(f"/home/{U}")
RUN = Path(f"/tmp/run-{U}")
sys.dont_write_bytecode = True
sys.path.insert(0, str(AQUI / "lab/vbox"))


def modulo(nome, arq):
    spec = importlib.util.spec_from_file_location(nome, AQUI / "lab/vbox" / arq)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


dentro, caso = modulo("tema_dentro", "tema_dentro.py"), modulo("caso_tema", "caso-tema-na-entrada.py")
falhas = 0


def confere(desc, certo, veio=""):
    global falhas
    falhas += not certo
    print(f"  {'ok   ' if certo else 'FALHA'} {desc}" + ("" if certo else f"\n        {veio}"), flush=True)


# o kwin sem placa de vídeo, na frente do de verdade; antes, guarda como estava a configuração
KWIN = """#!/bin/sh
cp "$HOME/.config/kdeglobals" "$XDG_RUNTIME_DIR/quando-o-kwin-subiu" 2>/dev/null
exec /usr/bin/kwin_wayland_wrapper --virtual --width 1280 --height 800 --no-lockscreen "$@"
"""
# a tela, pela interface do Spectacle
FOTO = """
import os, sys
import dbus                      # o QtDBus do PyQt6 6.10 não sabe mandar descritor de arquivo dentro da lista de argumentos
from PyQt6.QtGui import QImage
r, w = os.pipe()
try:
    a = dbus.SessionBus().call_blocking("org.kde.KWin.ScreenShot2", "/org/kde/KWin/ScreenShot2", "org.kde.KWin.ScreenShot2",
                                        "CaptureWorkspace", "a{sv}h", ({}, dbus.types.UnixFd(w)), timeout=20)
except dbus.DBusException as e:
    sys.exit(f"{e.get_dbus_name()} {e.get_dbus_message()}")
os.close(w)
b = bytearray()
while pedaco := os.read(r, 1 << 20): b += pedaco
img = QImage(bytes(b), int(a["width"]), int(a["height"]), int(a["stride"]), QImage.Format(int(a["format"])))
sys.exit(0 if img.convertToFormat(QImage.Format.Format_RGB888).save(sys.argv[1], "PNG") else "não gravei a imagem")
"""


def fuso(hora):
    """Deixa a hora local em `hora` sem mexer no relógio da máquina: um fuso inventado, a no máximo 12 h do UTC."""
    h, m = map(int, hora.split(":"))
    utc = datetime.now(timezone.utc)
    seg = (h * 3600 + m * 60 - utc.hour * 3600 - utc.minute * 60 - utc.second + 43200) % 86400 - 43200
    sinal, seg = "-" if seg < 0 else "", abs(seg)
    (AQUI / "zona").write_text(f"Zone Lab {sinal}{seg // 3600}:{seg // 60 % 60:02d}:{seg % 60:02d} - LAB\n")
    subprocess.run(["zic", "-d", "/usr/share/zoneinfo", str(AQUI / "zona")], check=True)
    Path("/etc/localtime").unlink(missing_ok=True)
    Path("/etc/localtime").symlink_to("/usr/share/zoneinfo/Lab")
    time.tzset()                 # este processo também: sem isto ele segue no fuso em que nasceu e lê errado as horas do knighttimed


def como(*args, tempo=60):
    return dentro.como(U, *args, tempo=tempo)


def usuario_novo():
    sair()
    if any(p.pw_name == U for p in pwd.getpwall()):
        subprocess.run(["userdel", "-r", "-f", U], capture_output=True)
    subprocess.run(["useradd", "-m", "-u", str(UID), "-s", "/bin/bash", U], check=True)


def sair():
    subprocess.run(["pkill", "-KILL", "-u", str(UID)])
    time.sleep(1.5)


def ini(arq):
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    cp.read(arq, encoding="utf-8")
    return cp


def avisos_do_kded(log):
    """Quantas trocas de paleta (notifyChange 0) saíram do kded6: o dbus-monitor mostra o nome curto de quem mandou."""
    r = subprocess.run(["runuser", "-u", U, "--", "env", *[f"{k}={v}" for k, v in dentro.ambiente(U).items()], "busctl", "--user",
                        "--no-legend", "--no-pager", "--unique", "list"], capture_output=True, text=True).stdout
    kded = {x.split()[0] for x in r.splitlines() if len(x.split()) > 2 and x.split()[2] == "kded6"}
    blocos = log.read_text(errors="replace").split("\nsignal ")
    return sum("member=notifyChange" in b and "int32 0" in b.split("\n")[1:2][0] and any(f"sender={k} " in b for k in kded)
               for b in blocos if "\n" in b), kded


def esperar(pronto, tempo):
    fim = time.time() + tempo
    while True:
        f = dentro.fatos(U)
        if pronto(f) or time.time() > fim:
            return f
        time.sleep(1)


def entrar(nome, hora, agenda=""):
    """Sobe a sessão e devolve os fatos, com a janela das Boas-vindas já aberta e tudo assentado."""
    print(f">> {nome}: entra às {hora}", flush=True)
    sair()
    fuso(hora)
    dentro.por_agenda(U, agenda)
    subprocess.run(["rm", "-rf", str(RUN)], check=True)
    RUN.mkdir(mode=0o700)
    os.chown(RUN, UID, UID)
    env = dict(HOME=str(CASA), USER=U, LOGNAME=U, SHELL="/bin/bash", PATH="/usr/local/bin:/usr/bin:/bin", LANG="C.UTF-8",
               XDG_RUNTIME_DIR=str(RUN), XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="KDE", QT_QUICK_BACKEND="software",
               KWIN_COMPOSE="O2", KWIN_SCREENSHOT_NO_PERMISSION_CHECKS="1", **{k: os.environ[k] for k in ("CI",) if k in os.environ})
    linha = ("dbus-monitor --session \"type='signal',interface='org.kde.KGlobalSettings'\" > $XDG_RUNTIME_DIR/avisos & sleep 0.5; "
             "exec startplasma-wayland")
    subprocess.Popen(["runuser", "-u", U, "--", "env", "-i", *[f"{k}={v}" for k, v in env.items()], "dbus-run-session", "--",
                      "sh", "-c", linha], stdout=open(SAIDA / f"{nome}.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
    f = esperar(lambda f: any("gros-boas-vindas" in j["classe"] for j in f["janelas"]), 90)
    time.sleep(6)
    return f


def mostra(nome, quer):
    """A imagem e os arquivos no tema pedido."""
    f, arq = dentro.fatos(U), SAIDA / f"{nome}.png"
    tmp = RUN / "tela.png"
    cod, _, err = como("python3", str(AQUI / "foto.py"), str(tmp))
    if cod != 0:
        return confere(f"{nome}: captura da tela", False, err)
    arq.write_bytes(tmp.read_bytes())
    partes = caso.partes_da_tela(arq, f)
    confere(f"{nome}: papel de parede, painel, barra de título e Boas-vindas no tema {quer}", set(partes.values()) == {quer},
            json.dumps({**partes, **f}, ensure_ascii=False))
    confere(f"{nome}: os arquivos dizem {quer}", (f["pacote"], f["esquema"], f["icones"]) == caso.ARQUIVOS[quer], str(f))


def sobe_inteira(nome, hora, quer, agenda=""):
    entrar(nome, hora, agenda)
    antes = ini(RUN / "quando-o-kwin-subiu")
    cor = antes.get("Colors:Window", "BackgroundNormal", fallback="244,242,237" if quer == "claro" else "15,15,16")
    confere(f"{nome}: tema e cores prontos antes do kwin", antes.get("KDE", "LookAndFeelPackage", fallback="org.gros.escuro")
            == caso.ARQUIVOS[quer][0] and (int(cor.split(",")[0]) > 128) == (quer == "claro"), 
            f"{cor} {dict(antes['KDE']) if 'KDE' in antes else antes.sections()}")
    n, kded = avisos_do_kded(RUN / "avisos")
    confere(f"{nome}: o kded subiu e não trocou nada no caminho", n == 0 and bool(kded), f"{n} avisos de {kded}")
    mostra(nome, quer)


def anoitecer():
    """Com a sessão aberta: o lookandfeelautoswitcher de verdade relê a hora quando a chave do automático muda."""
    fuso("20:00")
    subprocess.run(["pkill", "-u", str(UID), "-x", "knighttimed"])
    for v in ("false", "true"):
        como("kwriteconfig6", "--notify", "--file", "kdeglobals", "--group", "KDE", "--key", "AutomaticLookAndFeel", "--type", "bool", v)
        time.sleep(1)
    esperar(lambda f: f["esquema"] == "GrosDark", 20)
    time.sleep(4)


def horario_do_servico():
    """O knighttimed de verdade com o /etc/xdg/knighttimerc do pacote: as horas que ele manda para o kded."""
    cod, texto, err = como("busctl", "--user", "--json=short", "call", "org.kde.NightTime", "/org/kde/NightTime/Manager",
                           "org.kde.NightTime.Manager", "Subscribe", "a{sv}", "0")
    try:
        ciclos = json.loads(texto)["data"][0]["Schedule"]["data"][1]["data"]
        horas = {tuple(datetime.fromtimestamp(x / 1000).strftime("%H:%M:%S") for x in c[1:]) for c in ciclos}
    except (ValueError, KeyError, IndexError, TypeError) as e:
        horas = f"{type(e).__name__}: {cod} {texto[:300]} {err[:300]}"
    confere("o knighttimed vira nas horas do pacote", horas == {("06:00:00", "06:30:00", "18:00:00", "18:30:00")}, horas)


def script_sozinho():
    """Com o KConfig de verdade: quanto custa, e o que faz quando não dá para gravar."""
    usuario_novo()
    fuso("12:00")
    base = ["runuser", "-u", U, "--", "env", "-i", f"HOME={CASA}", "PATH=/usr/bin:/bin", "sh", "-c"]

    def rodar(antes=""):
        t0 = time.monotonic()
        r = subprocess.run([*base, f"{antes} . {SCRIPT}; echo seguiu"], capture_output=True, text=True, timeout=60)
        return time.monotonic() - t0, r.stdout + r.stderr
    tempos = [rodar() for _ in range(10)]
    meio = sorted(t for t, _ in tempos)[5]
    print(f"     mediana de 10: {meio * 1000:.0f} ms, contando o runuser e o sh")
    confere("o script custa menos de 0,1 s", meio < 0.1 and all(s == "seguiu\n" for _, s in tempos), tempos[:2])
    grav = ini(CASA / ".config/kdeglobals")
    confere("sem kdeglobals no começo, grava o tema da hora", grav.get("KDE", "LookAndFeelPackage", fallback="") == "org.gros.claro",
            grav.sections())
    (CASA / ".config/kdeglobals").chmod(0o400)
    (CASA / ".config").chmod(0o500)
    t, s = rodar()
    confere("com a pasta só leitura, a entrada segue sem demora", s == "seguiu\n" and t < 3, (t, s))
    (CASA / ".config").chmod(0o700)


def main():
    SAIDA.mkdir(exist_ok=True)
    (AQUI / "foto.py").write_text(FOTO, encoding="utf-8")
    alvo = Path("/usr/local/bin/kwin_wayland_wrapper")
    alvo.write_text(KWIN, encoding="utf-8")
    alvo.chmod(0o755)
    Path("/etc/xdg/startkderc").write_text("[General]\nsystemdBoot=false\n")          # não há systemd no chroot
    print(subprocess.run(["dpkg-query", "-W", "-f", "   ${Package} ${Version}\n", "plasma-workspace", "kwin-wayland", "knighttime"],
                         capture_output=True, text=True).stdout.rstrip())
    confere("a sessão que o roteiro de VM escolhe na tela de login existe", Path(dentro.PLASMA).is_file(), dentro.PLASMA)
    print(">> o script sozinho")
    script_sozinho()

    guardado = SCRIPT.read_bytes()
    SCRIPT.write_bytes(b"")
    usuario_novo()
    entrar("sem-o-script", "12:00")
    n, kded = avisos_do_kded(RUN / "avisos")
    confere("sem-o-script: o defeito aparece (o kded troca as cores com a sessão subindo)", n > 0, f"{n} avisos de {kded}")
    SCRIPT.write_bytes(guardado)

    usuario_novo()
    sobe_inteira("primeira-de-dia", "12:00", "claro")
    horario_do_servico()
    anoitecer()
    mostra("anoiteceu", "escuro")
    sobe_inteira("voltou-de-dia", "12:00", "claro", "sem-agenda")
    anoitecer()
    sobe_inteira("voltou-com-agenda", "12:00", "claro", "com-agenda")
    usuario_novo()
    sobe_inteira("primeira-a-noite", "21:00", "escuro")
    # 18:20: o Plasma 6.6 ainda está no claro e o 6.7 já escureceu (vira no meio da transição). Falhou aqui? ADR 0052, "Plasma 6.7"
    usuario_novo()
    sobe_inteira("anoitecendo", "18:20", "claro")
    sair()
    print("tema na entrada: " + ("tudo certo" if not falhas else f"{falhas} falha(s)"))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
