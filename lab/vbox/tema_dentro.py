#!/usr/bin/env python3
"""Lado de dentro da VM do caso-tema-na-entrada.py: roda como root. A resposta é a última linha, @@{json}.

    tema_dentro.py usuario-novo USUARIO SENHA
    tema_dentro.py tela-de-login USUARIO HH:MM[:SS] [com-agenda|sem-agenda]   encerra a sessão, acerta o relógio e volta ao SDDM
    tema_dentro.py relogio HH:MM[:SS]          com a sessão aberta; o dia não muda, para não disparar as rotinas da noite
    tema_dentro.py relogio certo SEGUNDOS      volta à hora do PC e religa o NTP
    tema_dentro.py fatos USUARIO               o tema nos arquivos e as janelas do KWin

Usa python3-dbus e python3-gi só para perguntar as janelas ao KWin. A fumaça tests/tema-na-entrada-chroot.sh usa o "fatos".
"""
import base64
import json
import os
import pwd
import shutil
import struct
import subprocess
import sys
import time
from datetime import datetime, timedelta

SDDM_ESTADO = "/var/lib/sddm/state.conf"
PLASMA = "/usr/share/wayland-sessions/plasma.desktop"
AGENDA = ".local/state/lookandfeelautoswitcherstaterc"
RELOGIO_DO_PC = ("virtualbox-guest-utils", "vboxadd-service", "vboxservice")      # devolveriam a VM à hora do PC
GRUPOS = "sudo dialout plugdev video render"               # os que o instalador dá, menos o que a tela não usa


def rodar(*args, tempo=60, entrada=None):
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=tempo, input=entrada)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def pids(uid, nome=""):
    achados = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/comm") as f:
                    if os.stat(f"/proc/{d}").st_uid == uid and nome[:15] in ("", f.read().strip()):
                        achados.append(int(d))
            except OSError:
                pass
    return achados


def ambiente(usuario):
    """O ambiente da sessão gráfica dele, tirado do plasmashell."""
    u = pwd.getpwnam(usuario)
    env = {}
    for pid in pids(u.pw_uid, "plasmashell")[:1]:
        with open(f"/proc/{pid}/environ", "rb") as f:
            env = dict(x.decode(errors="replace").split("=", 1) for x in f.read().split(b"\0") if b"=" in x)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{u.pw_uid}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={env['XDG_RUNTIME_DIR']}/bus")
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.update(HOME=u.pw_dir, USER=usuario, LOGNAME=usuario)
    return env


def como(usuario, *args, tempo=60):
    return rodar("runuser", "-u", usuario, "--", "env", "-i", *[f"{k}={v}" for k, v in ambiente(usuario).items()], *args, tempo=tempo)


# ---------------------------------------------------------------- usuário, relógio e tela de login

def encerrar(usuario):
    rodar("systemctl", "stop", "sddm", tempo=90)
    rodar("loginctl", "terminate-user", usuario)
    uid = pwd.getpwnam(usuario).pw_uid
    for n in range(40):
        if not pids(uid):
            return True
        if n > 20:
            rodar("pkill", "-KILL", "-u", usuario)
        time.sleep(1)
    return False


def usuario_novo(usuario, senha):
    if any(p.pw_name == usuario for p in pwd.getpwall()):
        encerrar(usuario)
        rodar("userdel", "-r", "-f", usuario)
    grupos = [g for g in GRUPOS.split() if rodar("getent", "group", g)[0] == 0]
    cod, _, err = rodar("useradd", "-m", "-s", "/bin/bash", "-c", "Laboratorio", "-G", ",".join(grupos), usuario)
    if cod == 0:
        cod, _, err = rodar("chpasswd", entrada=f"{usuario}:{senha}\n")
    return {"ok": cod == 0, "erro": err}


def relogio(hora, segundos=""):
    rodar("timedatectl", "set-ntp", "false")
    for s in RELOGIO_DO_PC:
        rodar("systemctl", "start" if hora == "certo" else "stop", s)
    time.sleep(1)
    cod, _, err = rodar("date", "-s", f"@{segundos}" if hora == "certo" else time.strftime("%Y-%m-%d ") + hora)
    if hora == "certo":
        rodar("timedatectl", "set-ntp", "true")
    return {"ok": cod == 0, "erro": err, "agora": time.strftime("%F %T")}


def agenda_salva():
    """O SerializedSchedule que o kded gravaria com o horário do GROS (KDarkLightSchedule::toState): 06:00 e 18:00, 30 min."""
    meio = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)

    def ms(dia, minutos):
        return int((meio + timedelta(days=dia, minutes=minutos)).timestamp() * 1000)
    dados = struct.pack(">ii", 1, 8)
    for d in range(-1, 7):
        dados += struct.pack(">qiqqiqq", ms(d, 0), 0, ms(d, -360), ms(d, -330), 1, ms(d, 360), ms(d, 390))
    return base64.b64encode(dados).decode()


def por_agenda(usuario, como_fica):
    u = pwd.getpwnam(usuario)
    arq = os.path.join(u.pw_dir, AGENDA)
    if como_fica == "sem-agenda" and os.path.exists(arq):
        os.unlink(arq)
    if como_fica == "com-agenda":
        for pasta in (".local", ".local/state"):
            os.makedirs(os.path.join(u.pw_dir, pasta), exist_ok=True)
            shutil.chown(os.path.join(u.pw_dir, pasta), u.pw_uid, u.pw_gid)
        with open(arq, "w", encoding="utf-8") as f:
            f.write(f"[DarkLightCycle]\nSerializedSchedule={agenda_salva()}\n")
        shutil.chown(arq, u.pw_uid, u.pw_gid)


def tela_de_login(usuario, hora, agenda=""):
    if not encerrar(usuario):
        return {"ok": False, "erro": "a sessão anterior não terminou"}
    r = relogio(hora)
    por_agenda(usuario, agenda)
    with open(SDDM_ESTADO, "w", encoding="utf-8") as f:         # usuário e sessão já escolhidos: falta só a senha
        f.write(f"[Last]\nSession={PLASMA}\nUser={usuario}\n")
    shutil.chown(SDDM_ESTADO, "sddm", "sddm")
    rodar("systemctl", "reset-failed", "sddm")
    rodar("systemctl", "start", "sddm", tempo=90)
    for _ in range(60):
        if any(pids(p.pw_uid, n) for p in pwd.getpwall() if p.pw_name == "sddm" for n in ("sddm-greeter-qt6", "sddm-greeter")):
            return r
        time.sleep(1)
    return {**r, "ok": False, "erro": "a tela de login não apareceu"}


# ---------------------------------------------------------------- o que a sessão mostra

JS = """
var achadas = [], lista = workspace.windowList();
for (var i = 0; i < lista.length; i++) {
    var w = lista[i], q = w.frameGeometry, c = w.clientGeometry;
    achadas.push({classe: String(w.resourceClass), titulo: String(w.caption), painel: !!w.dock, normal: !!w.normalWindow,
                  mesa: !!w.desktopWindow, quadro: [q.x, q.y, q.width, q.height], dentro: [c.x, c.y, c.width, c.height]});
}
var t = workspace.virtualScreenSize;
callDBus("org.gros.K44", "/", "org.gros.K44", "Janelas", JSON.stringify({tela: [t.width, t.height], janelas: achadas}));
"""


def perguntar_ao_kwin():
    """Roda como o usuário da sessão. Sem introspecção: o loadScript tem duas assinaturas e a escolhida seria a errada."""
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    DBusGMainLoop(set_as_default=True)
    bus, resposta = dbus.SessionBus(), []
    nome = dbus.service.BusName("org.gros.K44", bus)

    class Escuta(dbus.service.Object):
        @dbus.service.method("org.gros.K44", in_signature="s")
        def Janelas(self, texto):
            resposta.append(str(texto))
    escuta = Escuta(nome, "/")
    arq = os.path.join(os.environ["XDG_RUNTIME_DIR"], f"k44-{os.getpid()}.js")
    with open(arq, "w", encoding="utf-8") as f:
        f.write(JS)
    rot = dbus.Interface(bus.get_object("org.kde.KWin", "/Scripting", introspect=False), "org.kde.kwin.Scripting")
    try:
        num = int(rot.loadScript(arq, arq))
        dbus.Interface(bus.get_object("org.kde.KWin", f"/Scripting/Script{num}", introspect=False), "org.kde.kwin.Script").run()
        ctx, fim = GLib.MainContext.default(), time.monotonic() + 10
        while not resposta and time.monotonic() < fim:
            ctx.iteration(False) or time.sleep(0.02)
    finally:
        rot.unloadScript(arq)
        os.unlink(arq)
        escuta.remove_from_connection()
    print(resposta[0] if resposta else "")


def fatos(usuario):
    u = pwd.getpwnam(usuario)

    def cfg(grupo, chave):
        return como(usuario, "kreadconfig6", "--file", "kdeglobals", "--group", grupo, "--key", chave)[1]
    cor = cfg("Colors:Window", "BackgroundNormal")
    d = {"hora": time.strftime("%H:%M"), "plasmashell": bool(pids(u.pw_uid, "plasmashell")),
         "pacote": cfg("KDE", "LookAndFeelPackage"), "esquema": cfg("General", "ColorScheme"), "icones": cfg("Icons", "Theme"),
         "cor_da_janela": cor, "agenda": os.path.exists(os.path.join(u.pw_dir, AGENDA)), "tela": [0, 0], "janelas": []}
    if d["plasmashell"]:
        cod, saida, err = como(usuario, "python3", os.path.abspath(__file__), "perguntar-ao-kwin")
        try:
            d.update(json.loads(saida.splitlines()[-1]))
        except (IndexError, ValueError):
            d["erro_kwin"] = f"{cod}: {err[-300:]}"
    return d


def main(argv):
    acoes = {"usuario-novo": usuario_novo, "relogio": relogio, "tela-de-login": tela_de_login, "fatos": fatos}
    if argv == ["perguntar-ao-kwin"]:
        return perguntar_ao_kwin()
    print("@@" + json.dumps(acoes[argv[0]](*argv[1:]), ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
