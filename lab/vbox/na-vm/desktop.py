#!/usr/bin/env python3
"""Mãos e olhos dos roteiros caso-*.py DENTRO da VM de teste (lab/vbox/desktop_comum.py traz e chama, como root).

    desktop.py <ação> [argumentos]        # a resposta é a última linha: @@{json}

Fala com a sessão gráfica de um usuário (KWin e acessibilidade pelo D-Bus) e cria um mouse e um teclado virtuais do kernel
(uinput), que chegam ao KWin pelo libinput como os de verdade. Usa python3-dbus e python3-gi, que a edição Lite já traz.
Nunca é instalado: só existe em /var/tmp/k38 das VMs gros-lab-*.
"""
import json
import os
import pwd
import re
import shutil
import signal
import struct
import subprocess
import sys
import time

AQUI = "/var/tmp/k38"
SDDM_ESTADO = "/var/lib/sddm/state.conf"
ACAO = "/usr/lib/gros/mime/acao"
GRUPOS = "sudo dialout plugdev video render kvm"          # os que o instalador dá
# aberto fora do systemd do usuário: só para o ensaio em chroot (tests/casos-desktop-chroot.sh)
DIRETO = os.environ.get("K38_DIRETO") == "1"


def rodar(args, tempo=60, entrada=None, env=None):
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=tempo, input=entrada, env=env)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"{args[0]}: não existe"
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else "", "demorou demais"


# ---------------------------------------------------------------- processos e sessão

def processos():
    """(pid, uid, nome, linha de comando) de tudo que está rodando."""
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/comm") as f:
                    nome = f.read().strip()
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    linha = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
                yield int(d), os.stat(f"/proc/{d}").st_uid, nome, linha
            except OSError:
                continue


def pid_de(nome, uid=None):
    return next((p for p, u, n, _ in processos() if n == nome[:15] and uid in (None, u)), 0)


def ambiente(usuario):
    """O ambiente de um programa aberto na sessão gráfica dele (o do plasmashell; na GROS Sim, o do Konsole)."""
    u = pwd.getpwnam(usuario)
    env = {}
    for nome in ("plasmashell", "konsole", "dolphin"):
        pid = pid_de(nome, u.pw_uid)
        if pid:
            with open(f"/proc/{pid}/environ", "rb") as f:
                env = dict(x.decode(errors="replace").split("=", 1) for x in f.read().split(b"\0") if b"=" in x)
            break
    run = env.get("XDG_RUNTIME_DIR") or f"/run/user/{u.pw_uid}"
    env.update(HOME=u.pw_dir, USER=usuario, LOGNAME=usuario, XDG_RUNTIME_DIR=run)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={run}/bus")
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("LANG", "pt_BR.UTF-8")
    if DIRETO:                               # as ferramentas do ensaio ficam fora do lugar
        env.update({k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "QT_QPA_PLATFORM") if k in os.environ})
    return env


def como(usuario, args, tempo=60):
    """Comando simples com o ambiente da sessão (ler configuração, D-Bus). Não conta como sessão ativa no polkit."""
    env = ambiente(usuario)
    return rodar(["runuser", "-u", usuario, "--", "env", "-i", *[f"{k}={v}" for k, v in env.items()], *args], tempo)


def na_sessao(usuario, args, tempo=120, unidade=None, env=()):
    """Comando pelo systemd do usuário, como o Plasma abre os programas: para o polkit, é a sessão ativa.
    Com unidade, fica solto (k38-<unidade>); sem, espera e devolve a saída."""
    if DIRETO:
        return como(usuario, ["env", *env, *args], tempo)
    base = ["systemd-run", "--user", "--quiet", "--collect", *[f"--setenv={e}" for e in env]]
    if unidade:
        como(usuario, ["systemctl", "--user", "stop", f"k38-{unidade}.service"], 30)
        base += [f"--unit=k38-{unidade}", "-p", "KillMode=process"]
    else:
        base += ["--pipe", "--wait"]
    return como(usuario, [*base, "--", *args], tempo)


# ---------------------------------------------------------------- usuário e tela de login

def usuario_novo(usuario, senha):
    rodar(["systemctl", "stop", "sddm"], 90) if pid_de("plasmashell") else None
    if usuario in [p.pw_name for p in pwd.getpwall()]:
        rodar(["loginctl", "terminate-user", usuario], 60)
        for _ in range(20):
            if not any(u == pwd.getpwnam(usuario).pw_uid for _, u, _, _ in processos()):
                break
            rodar(["pkill", "-KILL", "-u", usuario])
            time.sleep(1)
        rodar(["userdel", "-r", "-f", usuario], 60)
    existentes = [g for g in GRUPOS.split() if rodar(["getent", "group", g])[0] == 0]
    cod, _, err = rodar(["useradd", "-m", "-s", "/bin/bash", "-c", "Laboratorio", "-G", ",".join(existentes), usuario], 60)
    if cod == 0:
        cod, _, err = rodar(["chpasswd"], 30, f"{usuario}:{senha}\n")
    return {"ok": cod == 0, "erro": err.strip(), "uid": pwd.getpwnam(usuario).pw_uid if cod == 0 else None}


def sessoes_do_sddm(raiz="/", dri=None):
    """Na ordem da caixa do SDDM 0.21 (SessionModel.cpp): as Wayland, se há /dev/dri, e depois as X11, por nome de arquivo."""
    lista = []
    dri = os.path.exists("/dev/dri") if dri is None else dri
    for pasta in (["wayland-sessions"] if dri else []) + ["xsessions"]:
        d = os.path.join(raiz, "usr/share", pasta)
        for arq in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if arq.endswith(".desktop"):
                with open(os.path.join(d, arq), encoding="utf-8") as f:
                    chaves = dict(x.strip().split("=", 1) for x in f if "=" in x and not x.startswith("#"))
                tenta = chaves.get("TryExec", "")
                if tenta and not shutil.which(tenta) and not os.path.exists(os.path.join(raiz, tenta.lstrip("/"))):
                    continue
                if "true" not in (chaves.get("Hidden", "").lower(), chaves.get("NoDisplay", "").lower()):
                    lista.append(arq)
    return lista


def trocar_no_ini(texto, secao, chave, valor):
    """Troca (ou acrescenta) uma chave num INI sem mexer no resto."""
    saida, dentro, feito = [], False, False
    for linha in texto.splitlines():
        if linha.strip().startswith("["):
            if dentro and not feito:
                saida.append(f"{chave}={valor}")
                feito = True
            dentro = linha.strip() == f"[{secao}]"
        elif dentro and linha.split("=", 1)[0].strip() == chave:
            if not feito:
                saida.append(f"{chave}={valor}")
                feito = True
            continue
        saida.append(linha)
    if not feito:
        saida += ([] if dentro else [f"[{secao}]"]) + [f"{chave}={valor}"]
    return "\n".join(saida) + "\n"


def tela_de_login(usuario):
    """Volta ao SDDM com este usuário já escolhido na lista. A sessão quem escolhe é o roteiro, pela tela."""
    rodar(["systemctl", "stop", "sddm"], 90)
    rodar(["loginctl", "terminate-user", usuario], 60)
    uid = pwd.getpwnam(usuario).pw_uid
    for _ in range(30):
        if not any(u == uid for _, u, _, _ in processos()):
            break
        time.sleep(1)
    try:
        with open(SDDM_ESTADO, encoding="utf-8") as f:
            texto = f.read()
    except OSError:
        texto = ""
    if os.path.isdir(os.path.dirname(SDDM_ESTADO)):
        with open(SDDM_ESTADO, "w", encoding="utf-8") as f:
            f.write(trocar_no_ini(texto, "Last", "User", usuario))
        shutil.chown(SDDM_ESTADO, "sddm", "sddm")
    rodar(["systemctl", "reset-failed", "sddm"])
    rodar(["systemctl", "start", "sddm"], 90)
    ok = False
    for _ in range(60):
        ok = bool(pid_de("sddm-greeter-qt6") or pid_de("sddm-greeter"))
        if ok:
            break
        time.sleep(1)
    return {"ok": ok, "sessoes": sessoes_do_sddm()}


def quem(usuario):
    uid = pwd.getpwnam(usuario).pw_uid
    d = {n: pid_de(n, uid) for n in ("plasmashell", "kwin_wayland", "kwin_x11", "Xwayland", "konsole", "spectacle")}
    d["sddm"], d["greeter"] = pid_de("sddm"), pid_de("sddm-greeter-qt6") or pid_de("sddm-greeter")
    d["tipo"] = ambiente(usuario).get("XDG_SESSION_TYPE", "")
    try:
        with open(SDDM_ESTADO, encoding="utf-8") as f:
            d["sessao_escolhida"] = os.path.basename(next((x.split("=", 1)[1].strip() for x in f if x.startswith("Session=")), ""))
    except OSError:
        d["sessao_escolhida"] = ""
    return d


# grupo -> expressão na linha de comando dos processos DO USUÁRIO
MATAR = {
    "boas-vindas": r"gros-boas-vindas",
    "ros": r"rviz2|gz[ -]sim|\bgz\b.*sim|rqt|ros2|gros sim|nav2|component_container|lifecycle_manager|robot_state|"
           r"map_server|joint_state|loopback|ruby.*gz",
    "janelas": r"^konsole|/konsole|dolphin|kdialog|\bclaude\b",
}


def matar(usuario, *grupos):
    uid = pwd.getpwnam(usuario).pw_uid
    mortos = 0
    for sinal in (signal.SIGTERM, signal.SIGKILL):
        alvos = [p for g in grupos for p, u, _, linha in processos() if u == uid and re.search(MATAR[g], linha)]
        for p in alvos:
            try:
                os.kill(p, sinal)
                mortos += 1
            except OSError:
                pass
        if not alvos:
            break
        time.sleep(3)
    return {"mortos": mortos}


# ---------------------------------------------------------------- janelas (script do KWin)

JS = """
var P = %s, achadas = [], ws = workspace;
var lista = (typeof ws.windowList === "function") ? ws.windowList() : ws.clientList();
for (var i = 0; i < lista.length; i++) {
    var w = lista[i], q = w.frameGeometry, c = w.clientGeometry || q;
    if (P.id && String(w.internalId) === P.id) {
        if (P.fazer === "ativar") { w.minimized = false; ws.activeWindow = w; }
        if (P.fazer === "fechar") { w.closeWindow(); }
        if (P.fazer === "geometria") {
            if (w.setMaximize) { w.setMaximize(false, false); }
            w.frameGeometry = {x: P.x, y: P.y, width: P.l, height: P.a};
        }
    }
    achadas.push({id: String(w.internalId), titulo: String(w.caption), classe: String(w.resourceClass), pid: w.pid,
                  x: Math.round(q.x), y: Math.round(q.y), l: Math.round(q.width), a: Math.round(q.height),
                  cx: Math.round(c.x), cy: Math.round(c.y), normal: !!w.normalWindow, ativa: ws.activeWindow === w});
}
var t = ws.virtualScreenSize;
callDBus("org.gros.K38", "/", "org.gros.K38", "Janelas", JSON.stringify({tela: [t.width, t.height], janelas: achadas}));
"""


def virar(usuario):
    """Deixa de ser root e passa a ser o usuário, com o D-Bus da sessão dele."""
    env = ambiente(usuario)
    u = pwd.getpwnam(usuario)
    if os.getuid() == 0 and u.pw_uid != 0:
        os.initgroups(usuario, u.pw_gid)
        os.setgid(u.pw_gid)
        os.setuid(u.pw_uid)
    os.environ.clear()
    os.environ.update(env)


def laco():
    """Laço de eventos do D-Bus. Importado aqui: as outras ações não precisam destas bibliotecas."""
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    DBusGMainLoop(set_as_default=True)
    return dbus, GLib


class Kwin:
    def __init__(self, dbus, GLib):
        import dbus.service
        self.dbus, self.GLib, self.resposta = dbus, GLib, None
        self.bus = dbus.SessionBus()
        nome = dbus.service.BusName("org.gros.K38", self.bus)
        eu = self

        class Escuta(dbus.service.Object):
            @dbus.service.method("org.gros.K38", in_signature="s")
            def Janelas(self, texto):
                eu.resposta = json.loads(str(texto))
        self.escuta = Escuta(nome, "/")

    def rodar(self, **pedido):
        arq = os.path.join(os.environ["XDG_RUNTIME_DIR"], f"k38-{os.getpid()}.js")
        nome = f"k38-{os.getpid()}-{time.monotonic_ns()}"
        with open(arq, "w", encoding="utf-8") as f:
            f.write(JS % json.dumps(pedido))
        # sem introspecção: o loadScript tem duas assinaturas e o dbus-python escolheria a de um argumento só
        rot = self.dbus.Interface(self.bus.get_object("org.kde.KWin", "/Scripting", introspect=False), "org.kde.kwin.Scripting")
        self.resposta = None
        try:
            num = int(rot.loadScript(arq, nome))
            obj = self.bus.get_object("org.kde.KWin", f"/Scripting/Script{num}", introspect=False)
            self.dbus.Interface(obj, "org.kde.kwin.Script").run()
            ctx, fim = self.GLib.MainContext.default(), time.monotonic() + 10
            while self.resposta is None and time.monotonic() < fim:
                if not ctx.iteration(False):
                    time.sleep(0.02)
        finally:
            rot.unloadScript(nome)
            os.unlink(arq)
        if self.resposta is None:
            raise RuntimeError("o KWin não respondeu ao script de janelas")
        return self.resposta


def enfeitar(resposta):
    """Junta o que só o /proc sabe: linha de comando e se a janela é X11 (XWayland) ou Wayland nativa."""
    for j in resposta["janelas"]:
        j["cmd"] = j["plataforma"] = ""
        try:
            with open(f"/proc/{j['pid']}/cmdline", "rb") as f:
                j["cmd"] = f.read().replace(b"\0", b" ").decode(errors="replace").strip()[:200]
            with open(f"/proc/{j['pid']}/maps") as f:
                mapas = f.read()
            j["plataforma"] = "xcb" if "/platforms/libqxcb" in mapas else "wayland" if "/platforms/libqwayland" in mapas else ""
        except OSError:
            pass
    return resposta


def janelas(usuario, **pedido):
    virar(usuario)
    return enfeitar(Kwin(*laco()).rodar(**pedido))


def janela(usuario, ident, fazer, *geo):
    pedido = {"id": ident, "fazer": fazer}
    if fazer == "geometria":
        pedido.update(zip(("x", "y", "l", "a"), map(int, geo)))
    return janelas(usuario, **pedido)


# ---------------------------------------------------------------- mouse e teclado virtuais

TECLAS = {"esc": 1, "enter": 28, "up": 103, "left": 105, "right": 106, "down": 108}
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
BOTOES = {"esq": 0x110, "dir": 0x111, "meio": 0x112}


class Entrada:
    """Dois aparelhos do kernel: mouse de posição absoluta (como o "USB Tablet" da VM) com roda, e teclado."""
    MAXIMO = 65535

    def __init__(self, tela=(1280, 800)):
        import fcntl
        self.tela = tela
        rodar(["modprobe", "uinput"])
        self.mouse, self.teclado = (os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK) for _ in range(2))
        UI_EV, UI_KEY, UI_REL, UI_ABS, UI_CRIAR = 0x40045564, 0x40045565, 0x40045566, 0x40045567, 0x5501
        for tipo in (EV_KEY, EV_REL, EV_ABS):
            fcntl.ioctl(self.mouse, UI_EV, tipo)
        for b in BOTOES.values():
            fcntl.ioctl(self.mouse, UI_KEY, b)
        fcntl.ioctl(self.mouse, UI_REL, 8)              # REL_WHEEL
        for eixo in (0, 1):
            fcntl.ioctl(self.mouse, UI_ABS, eixo)
        fcntl.ioctl(self.teclado, UI_EV, EV_KEY)
        for t in range(1, 128):                         # teclado inteiro: o udev só reconhece como teclado assim
            fcntl.ioctl(self.teclado, UI_KEY, t)
        for fd, nome, maximo in ((self.mouse, b"K38 mouse", self.MAXIMO), (self.teclado, b"K38 teclado", 0)):
            absmax = [maximo, maximo] + [0] * 62
            # struct uinput_user_dev: nome, id (barramento USB), ff_effects_max, absmax, absmin, absfuzz, absflat
            os.write(fd, struct.pack("80sHHHHi64i64i64i64i", nome, 3, 0x1209, 0x38, 1, 0, *absmax, *[0] * 192))
            fcntl.ioctl(fd, UI_CRIAR)
        time.sleep(2)                                   # o udev e o KWin precisam adotar os aparelhos

    def _ev(self, fd, *eventos):
        for tipo, codigo, valor in (*eventos, (EV_SYN, 0, 0)):
            os.write(fd, struct.pack("llHHi", 0, 0, tipo, codigo, valor))
        time.sleep(0.05)

    def mover(self, x, y):
        for dx in (3, 0):                               # dois passos: um só poderia repetir a posição e não gerar evento
            self._ev(self.mouse, (EV_ABS, 0, round((x + dx) * self.MAXIMO / (self.tela[0] - 1))),
                     (EV_ABS, 1, round(y * self.MAXIMO / (self.tela[1] - 1))))
        time.sleep(0.3)

    def clicar(self, x, y, botao="esq"):
        self.mover(x, y)
        self._ev(self.mouse, (EV_KEY, BOTOES[botao], 1))
        self._ev(self.mouse, (EV_KEY, BOTOES[botao], 0))

    def rodar_roda(self, x, y, cliques):
        self.mover(x, y)
        for _ in range(abs(cliques)):
            self._ev(self.mouse, (EV_REL, 8, 1 if cliques > 0 else -1))
            time.sleep(0.1)

    def tecla(self, nome):
        self._ev(self.teclado, (EV_KEY, TECLAS[nome], 1))
        self._ev(self.teclado, (EV_KEY, TECLAS[nome], 0))

    def fechar(self):
        time.sleep(0.3)
        for fd in (self.mouse, self.teclado):
            os.close(fd)


class EntradaX:
    """A mesma coisa pelo xdotool, num X virtual: só para o ensaio em chroot, onde não há KWin lendo o libinput."""

    def __init__(self, tela=(1280, 800)):
        self.tela = tela

    def _x(self, *args):
        rodar(["xdotool", *map(str, args)])
        time.sleep(0.3)

    def clicar(self, x, y, botao="esq"):
        self._x("mousemove", x, y, "click", {"esq": 1, "meio": 2, "dir": 3}[botao])

    def rodar_roda(self, x, y, cliques):
        self._x("mousemove", x, y, "click", "--repeat", abs(cliques), 4 if cliques > 0 else 5)

    def tecla(self, nome):
        self._x("key", {"esc": "Escape", "enter": "Return"}.get(nome, nome.capitalize()))

    def fechar(self):
        pass


def entrada(tela):
    return (EntradaX if os.environ.get("K38_ENTRADA") == "xdotool" else Entrada)(tela)


def mouse(fazer, x, y, larg, alt, *resto):
    e = entrada((int(larg), int(alt)))
    try:
        if fazer == "roda":
            e.rodar_roda(int(x), int(y), int(resto[0]))
        else:
            e.clicar(int(x), int(y), resto[0] if resto else "esq")
    finally:
        e.fechar()
    return {"ok": True}


# ---------------------------------------------------------------- menu do Dolphin pela acessibilidade (AT-SPI)

ACESSIVEL = "org.a11y.atspi.Accessible"
RAIZ_A11Y = "/org/a11y/atspi/accessible/root"
PRAZO = 40                     # s por pergunta: um Dolphin carregando plugins fica mudo por um bom tempo


class Arvore:
    """Lê os textos da tela pela acessibilidade, a mesma que um leitor de tela usa: nada de OCR nem de posição fixa.
    O Qt só avisa qual item de menu ganhou o foco se houver alguém registrado, por isso a escuta fica aberta."""

    def __init__(self, dbus, GLib):
        self.dbus, self.GLib, self.focos = dbus, GLib, []
        sessao = dbus.SessionBus()
        fim = dbus.Interface(sessao.get_object("org.a11y.Bus", "/org/a11y/bus", introspect=False), "org.a11y.Bus").GetAddress()
        self.bus = dbus.bus.BusConnection(str(fim))
        reg = self.bus.get_object("org.a11y.atspi.Registry", "/org/a11y/atspi/registry", introspect=False)
        dbus.Interface(reg, "org.a11y.atspi.Registry").RegisterEvent("object:state-changed:focused")
        self.bus.add_signal_receiver(self._foco, "StateChanged", "org.a11y.atspi.Event.Object",
                                     sender_keyword="de", path_keyword="onde")

    def _foco(self, qual, ligado, *_resto, de=None, onde=None):
        if str(qual) == "focused" and int(ligado):
            self.focos.append((str(de), str(onde)))

    def esperar_foco(self, tempo=20.0):
        """O último item que ganhou o foco (o Qt manda um aviso por item)."""
        ctx, fim, quieto = self.GLib.MainContext.default(), time.monotonic() + tempo, None
        while time.monotonic() < fim and (quieto is None or time.monotonic() < quieto):
            antes = len(self.focos)
            if not ctx.iteration(False):
                time.sleep(0.02)
            if len(self.focos) > antes:
                quieto = time.monotonic() + 0.3
        achado = self.focos[-1] if self.focos else None
        self.focos.clear()
        return achado

    def _prop(self, no, nome):
        obj = self.bus.get_object(*no, introspect=False)
        return self.dbus.Interface(obj, "org.freedesktop.DBus.Properties").Get(ACESSIVEL, nome, timeout=PRAZO)

    def nome(self, no):
        try:
            return str(self._prop(no, "Name")).replace("&", "").strip()
        except self.dbus.DBusException:
            return ""

    def pai(self, no):
        return tuple(map(str, self._prop(no, "Parent")))

    def filhos(self, no):
        try:
            obj = self.bus.get_object(*no, introspect=False)
            return [tuple(map(str, f)) for f in self.dbus.Interface(obj, ACESSIVEL).GetChildren(timeout=PRAZO)]
        except self.dbus.DBusException:
            return []

    def retangulo(self, no):
        """(x, y, largura, altura) dentro da janela."""
        obj = self.bus.get_object(*no, introspect=False)
        return tuple(map(int, self.dbus.Interface(obj, "org.a11y.atspi.Component").GetExtents(self.dbus.UInt32(1), timeout=PRAZO)))

    def procurar(self, programa, texto, limite=4000):
        """O primeiro item do programa cujo nome é `texto` (o Dolphin pode acrescentar algo depois do nome)."""
        fila = [f for f in self.filhos(("org.a11y.atspi.Registry", RAIZ_A11Y)) if programa in self.nome(f).lower()]
        vistos = 0
        while fila and vistos < limite:
            no = fila.pop(0)
            vistos += 1
            n = self.nome(no)
            if n == texto or n.startswith((texto + ",", texto + " ", texto + "\n")):
                _, _, l, a = self.retangulo(no)
                if l > 0 and a > 0:
                    return no
            fila += self.filhos(no)
        return None

    def menu(self, no_do_menu):
        """[{nome, itens?}] de um menu e dos submenus dele."""
        lista = []
        for f in self.filhos(no_do_menu):
            n = self.nome(f)
            if n:
                sub = [s for m in self.filhos(f) for s in self.menu(m)]
                lista.append({"nome": n, "itens": sub} if sub else {"nome": n})
        return lista


def ligar_acessibilidade(usuario):
    cod, _, err = como(usuario, ["busctl", "--user", "set-property", "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Status",
                                 "IsEnabled", "b", "true"])
    return {"ok": cod == 0, "erro": err.strip()}


def menu(usuario, arquivo, escolher=""):
    """Botão direito em `arquivo` no Dolphin aberto. Devolve o menu; com escolher ("Item" ou "Submenu/Item"), aciona-o."""
    sem_kwin = os.environ.get("K38_SEM_KWIN")          # só no ensaio; virar() troca o ambiente
    e = entrada((1280, 800))                 # precisa de root: antes de virar o usuário
    virar(usuario)
    dbus, GLib = laco()
    kwin = Kwin(dbus, GLib) if not sem_kwin else None
    arv = Arvore(dbus, GLib)
    try:
        no = None
        fim = time.monotonic() + 150                 # o Dolphin só responde depois de carregar os plugins dele
        while no is None and time.monotonic() < fim:
            no = arv.procurar("dolphin", arquivo)
            if no is None:
                time.sleep(1)
        if no is None:
            return {"ok": False, "erro": f"não achei {arquivo} na janela do Dolphin"}
        x, y, l, a = arv.retangulo(no)
        if kwin:
            r = kwin.rodar()
            e.tela = tuple(r["tela"])
            j = next((j for j in r["janelas"] if "dolphin" in j["classe"].lower() and j["normal"]), None)
            if j is None:
                return {"ok": False, "erro": "o KWin não vê a janela do Dolphin"}
            x, y = x + j["cx"], y + j["cy"]
        arv.esperar_foco(0.5)
        e.clicar(x + l // 2, y + min(a // 2, 40), "dir")
        time.sleep(1.5)
        arv.esperar_foco(0.5)
        e.tecla("down")
        foco = arv.esperar_foco()
        if foco is None:
            return {"ok": False, "erro": "o menu não abriu (nenhum item ganhou o foco)", "clique": [x + l // 2, y + min(a // 2, 40)]}
        itens = arv.menu(arv.pai(foco))
        partes, acionado = [p for p in escolher.split("/") if p], False
        for i, parte in enumerate(partes):
            for _ in range(60):
                if foco and arv.nome(foco) == parte:
                    break
                e.tecla("down")
                foco = arv.esperar_foco()
            else:
                break
            e.tecla("enter" if i == len(partes) - 1 else "right")
            acionado = i == len(partes) - 1
            if not acionado:
                foco = arv.esperar_foco()
        if not acionado:
            for _ in range(3):
                e.tecla("esc")
        return {"ok": bool(itens), "itens": itens, "acionado": acionado}
    finally:
        e.fechar()


def registrar_acoes(fazer):
    """Põe na frente do ajudante dos menus um que anota cada chamada e chama o de verdade."""
    registro, frente, copia = f"{AQUI}/acoes.log", f"{AQUI}/acao-anotada", f"{AQUI}/acao-real"
    if fazer == "ligar":
        rodar(["umount", ACAO])
        shutil.copy(ACAO, copia)
        with open(frente, "w") as f:
            f.write(f"#!/bin/bash\nprintf '%s\\t' \"$@\" >> {registro}; echo >> {registro}\nexec python3 {copia} \"$@\"\n")
        for p in (frente, copia):
            os.chmod(p, 0o755)
        open(registro, "w").close()
        os.chmod(registro, 0o666)
        cod, _, err = rodar(["mount", "--bind", frente, ACAO])
        return {"ok": cod == 0, "erro": err.strip()}
    if fazer == "desligar":
        return {"ok": rodar(["umount", ACAO])[0] == 0}
    with open(registro, encoding="utf-8", errors="replace") as f:
        linhas = [x.rstrip("\n").rstrip("\t").split("\t") for x in f if x.strip()]
    open(registro, "w").close()
    return {"chamadas": linhas}


# ---------------------------------------------------------------- modo, tema, avisos

def modo(usuario):
    casa = pwd.getpwnam(usuario).pw_dir
    uid = pwd.getpwnam(usuario).pw_uid

    def ler(caminho):
        try:
            with open(caminho, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""
    d = {"marca": ler(f"/run/user/{uid}/gros/modo"), "marca_sistema": ler("/run/gros/modo").split(" ")[0],
         "nota": bool(ler(f"{casa}/.local/state/gros/modo.json")), "spectacle": bool(pid_de("spectacle", uid))}
    try:
        feito = json.loads(ler(f"{casa}/.local/state/gros/modo.json") or "{}").get("feito", [])
    except ValueError:
        feito = []
    d["feito"] = [i.get("acao") for i in feito]
    cod, out, _ = como(usuario, ["busctl", "--user", "--json=short", "get-property", "org.kde.KWin", "/Effects",
                                 "org.kde.kwin.Effects", "loadedEffects"])
    d["efeitos"] = sorted(json.loads(out)["data"]) if cod == 0 else None
    d["animacao"] = como(usuario, ["kreadconfig6", "--file", "kdeglobals", "--group", "KDE", "--key", "AnimationDurationFactor"])[1].strip()
    d["energia"] = rodar(["powerprofilesctl", "get"])[1].strip()
    d["perfis"] = [x.strip(" *:") for x in rodar(["powerprofilesctl", "list"])[1].splitlines() if re.match(r"[* ] \S+:$", x)]
    d["gravar_regiao"] = como(usuario, ["kreadconfig6", "--file", "kglobalshortcutsrc", "--group", "services", "--group",
                                        "org.kde.spectacle.desktop", "--key", "RecordRegion"])[1].strip()
    return d


def energia_falsa():
    """VM não tem controle de frequência, então o serviço não oferece 'performance'. Liga o driver de teste do próprio
    power-profiles-daemon, para exercitar o caminho inteiro (polkit, D-Bus, volta)."""
    d = "/run/systemd/system/power-profiles-daemon.service.d"
    os.makedirs(d, exist_ok=True)
    with open(f"{d}/k38.conf", "w") as f:
        f.write("[Service]\nEnvironment=POWER_PROFILE_DAEMON_FAKE_DRIVER=1\n")
    rodar(["systemctl", "daemon-reload"])
    rodar(["systemctl", "restart", "power-profiles-daemon"], 60)
    time.sleep(2)
    return {"ok": "performance:" in rodar(["powerprofilesctl", "list"])[1]}


def vigiar_avisos(usuario):
    arq = f"{AQUI}/avisos.txt"
    open(arq, "w").close()
    os.chmod(arq, 0o666)
    cod, _, err = na_sessao(usuario, ["bash", "-c", f"exec dbus-monitor --session \"interface='org.freedesktop.Notifications',"
                                      f"member='Notify'\" > {arq}"], unidade="avisos")
    time.sleep(1)
    return {"ok": cod == 0, "erro": err.strip()}


def ler_avisos(texto):
    """[programa, título, texto] de cada Notify que o dbus-monitor escreveu."""
    lista = []
    for parte in re.split(r"^method call .*member=Notify$", texto, flags=re.M)[1:]:
        # app_name, replaces_id, app_icon, summary, body: o corpo pode ter várias linhas
        s = re.findall(r'^   string "(.*?)"$(?=\n   |\n?\Z)', parte, re.M | re.S)
        if len(s) >= 4:
            lista.append([s[0], s[2], s[3]])
    return lista


def avisos():
    with open(f"{AQUI}/avisos.txt", encoding="utf-8", errors="replace") as f:
        return {"avisos": ler_avisos(f.read())}


def tema(usuario):
    casa = pwd.getpwnam(usuario).pw_dir

    def cfg(arq, grupo, chave):
        return como(usuario, ["kreadconfig6", "--file", arq, "--group", grupo, "--key", chave])[1].strip()
    d = {"hora": time.strftime("%H:%M"), "pacote": cfg("kdeglobals", "KDE", "LookAndFeelPackage"),
         "cores": cfg("kdeglobals", "General", "ColorScheme"), "icones": cfg("kdeglobals", "Icons", "Theme"),
         "cursor": cfg("kcminputrc", "Mouse", "cursorTheme")}
    try:
        with open(f"{casa}/.config/plasma-org.kde.plasma.desktop-appletsrc", encoding="utf-8") as f:
            d["papel"] = next((x.split("=", 1)[1].strip() for x in f if x.startswith("Image=")), "")
    except OSError:
        d["papel"] = ""
    for v in ("3.0", "4.0"):
        try:
            with open(f"{casa}/.config/gtk-{v}/settings.ini", encoding="utf-8") as f:
                s = dict(x.strip().split("=", 1) for x in f if "=" in x)
        except OSError:
            s = {}
        d[f"gtk{v[0]}"] = {"escuro": s.get("gtk-application-prefer-dark-theme", ""), "icones": s.get("gtk-icon-theme-name", ""),
                           "cursor": s.get("gtk-cursor-theme-name", ""), "tema": s.get("gtk-theme-name", "")}
    try:
        with open(f"{casa}/.config/gtk-3.0/colors.css", encoding="utf-8") as f:
            d["gtk_fundo"] = (re.search(r"@define-color theme_bg_color\w* (#\w+|rgb\([^)]*\))", f.read()) or [None, ""])[1].lower()
    except OSError:
        d["gtk_fundo"] = ""
    d["preferencia"] = como(usuario, ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"])[1].strip().strip("'")
    d.update({k: quem(usuario)[k] for k in ("plasmashell", "kwin_wayland")})
    return d


def relogio(quando):
    """AAAA-MM-DD HH:MM:SS, ou 'certo SEGUNDOS' para voltar à hora do PC (a rede acerta o resto)."""
    rodar(["timedatectl", "set-ntp", "false"], 30)
    time.sleep(1)
    if quando.startswith("certo "):
        quando = "@" + quando.split()[1]
        cod, _, err = rodar(["date", "-s", quando])
        rodar(["timedatectl", "set-ntp", "true"], 30)
    else:
        cod, _, err = rodar(["date", "-s", quando])
    return {"ok": cod == 0, "erro": err.strip(), "agora": time.strftime("%F %T")}


# ---------------------------------------------------------------- PostgreSQL

def banco(fazer):
    if fazer == "instalar":
        if rodar(["dpkg-query", "-W", "-f=${Status}", "postgresql"])[1] != "install ok installed":
            rodar(["apt-get", "-o", "DPkg::Lock::Timeout=300", "update", "-qq"], 600)
            cod, _, err = rodar(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=300", "install",
                                 "-y", "-qq", "--no-install-recommends", "postgresql"], 1200)
            if cod != 0:
                return {"ok": False, "erro": err.strip()[-600:]}
        fazer = "ligar"
    if fazer == "ocupar":
        rodar(["systemd-run", "--quiet", "--collect", "--unit=k38-cliente", "--uid=postgres", "psql", "-c", "select pg_sleep(3600)"])
        time.sleep(3)
    elif fazer == "soltar":
        rodar(["systemctl", "stop", "k38-cliente"])
        time.sleep(2)
    elif fazer in ("ligar", "desligar"):
        rodar(["systemctl", "start" if fazer == "ligar" else "stop", "postgresql"], 120)
        time.sleep(2)
    out = rodar(["systemctl", "list-units", "postgresql@*.service", "--state=active", "--plain", "--no-legend"])[1]
    return {"ok": True, "ativo": bool(out.strip()), "cliente": rodar(["systemctl", "is-active", "k38-cliente"])[0] == 0}


# ---------------------------------------------------------------- arquivos dos roteiros

LANCAMENTOS = {
    "rviz": "from launch import LaunchDescription\nfrom launch_ros.actions import Node\n\n\ndef generate_launch_description():\n"
            "    return LaunchDescription([Node(package='rviz2', executable='rviz2')])\n",
    "rqt": "from launch import LaunchDescription\nfrom launch_ros.actions import Node\n\n\ndef generate_launch_description():\n"
           "    return LaunchDescription([Node(package='rqt_gui', executable='rqt_gui')])\n",
}


def preparar_arquivos(usuario):
    """Lançamentos do ROS e a pasta com um arquivo de cada tipo, tirados do corpus instalado com o gros-mime."""
    casa = pwd.getpwnam(usuario).pw_dir
    for nome, texto in LANCAMENTOS.items():
        with open(f"{AQUI}/{nome}.launch.py", "w") as f:
            f.write(texto)
    cod, _, err = rodar(["python3", "/usr/lib/gros/mime/corpus.py", "gerar", f"{AQUI}/corpus", "--grupo", "ros"], 120)
    destino = f"{casa}/k38-tipos"
    shutil.rmtree(destino, ignore_errors=True)
    if cod == 0:
        shutil.copytree(f"{AQUI}/corpus/ros", destino)
        os.makedirs(f"{destino}/pasta-comum")
        with open(f"{destino}/notas.txt", "w") as f:
            f.write("arquivo comum\n")
        rodar(["chown", "-R", f"{usuario}:", destino])
    return {"ok": cod == 0, "erro": err.strip()[-400:], "pasta": destino}


def plataforma_qt(usuario, plat):
    """[qt] plataforma no ros.conf do usuário: vale para os wrappers, o terminal ROS e o gros sim."""
    pasta = f"{pwd.getpwnam(usuario).pw_dir}/.config/gros"
    os.makedirs(pasta, exist_ok=True)
    with open(f"{pasta}/ros.conf", "w") as f:
        f.write(f"[qt]\nplataforma = {plat}\n" if plat else "")
    rodar(["chown", "-R", f"{usuario}:", pasta])
    return {"ok": True}


def ram():
    with open("/proc/meminfo") as f:
        return {"mb": int(re.search(r"MemTotal:\s+(\d+)", f.read())[1]) // 1024}


def comando(usuario, modo_, *args):
    """sessao: espera e devolve a saída. abrir:NOME[:VAR=valor]: deixa rodando solto."""
    nome, _, var = modo_.removeprefix("abrir:").partition(":")
    solto = modo_.startswith("abrir:")
    cod, out, err = na_sessao(usuario, list(args), 300, nome if solto else None, [var] if solto and var else [])
    return {"codigo": cod, "saida": (out + err).strip()[-3000:]}


ACOES = {
    "ram": ram, "usuario-novo": usuario_novo, "tela-de-login": tela_de_login, "quem": quem, "matar": matar,
    "janelas": janelas, "janela": janela, "mouse": mouse, "menu": menu, "acessibilidade": ligar_acessibilidade,
    "registrar-acoes": registrar_acoes, "modo": modo, "energia-falsa": energia_falsa, "vigiar-avisos": vigiar_avisos,
    "avisos": avisos, "tema": tema, "relogio": relogio, "banco": banco, "preparar-arquivos": preparar_arquivos,
    "plataforma-qt": plataforma_qt, "comando": comando,
}


def main(argv):
    if not argv or argv[0] not in ACOES:
        print("uso: desktop.py <" + "|".join(ACOES) + "> [argumentos]", file=sys.stderr)
        return 2
    print("@@" + json.dumps(ACOES[argv[0]](*argv[1:]), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
