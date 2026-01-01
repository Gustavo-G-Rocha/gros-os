#!/usr/bin/python3
"""Metade da galeria que roda dentro da VM, na sessão Plasma (quem manda e chama é o lab/vbox/galeria.py).

    convidado.py janela EXPRESSAO [--em X,Y,L,A] [--tempo S]   # espera a janela, põe no lugar e na frente
    convidado.py popup org.gros.agente                         # abre o widget do painel como o clique abre

No Wayland só o KWin sabe das janelas: vai um script para ele pelo D-Bus e a resposta volta por callDBus.
EXPRESSAO é procurada, sem ligar para maiúsculas, em "classe|nome|título". Usa python3-dbus e python3-gi.
"""
import argparse
import json
import os
import sys
import tempfile
import time

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

KWIN = "org.kde.KWin"
ARRUMAR = """
(function () {
    var expr = new RegExp(%(expr)s, "i"), em = %(em)s, alvo = null, outras = [];
    workspace.windowList().forEach(function (w) {
        if (!(w.normalWindow || w.dialog)) return;
        var nome = w.resourceClass + "|" + w.resourceName + "|" + w.caption;
        if (expr.test(nome) && (!alvo || w.frameGeometry.width * w.frameGeometry.height
                                > alvo.frameGeometry.width * alvo.frameGeometry.height)) {
            if (alvo) outras.push(alvo);
            alvo = w;
        } else outras.push(w);
    });
    var r = {achou: alvo !== null, outras: outras.map(function (w) { return w.resourceClass + "|" + w.caption; })};
    if (alvo) {
        var g = alvo.frameGeometry, tela = workspace.virtualScreenSize;
        alvo.minimized = false;
        if (em && alvo.resizeable) {
            alvo.setMaximize(false, false);
            alvo.frameGeometry = {x: em[0], y: em[1], width: em[2], height: em[3]};
        } else {
            alvo.frameGeometry = {x: Math.round((tela.width - g.width) / 2), y: Math.round((tela.height - g.height) / 2),
                                  width: g.width, height: g.height};
        }
        outras.forEach(function (w) { if (w.minimizable && w.transientFor !== alvo) w.minimized = true; });
        workspace.activeWindow = alvo;
        g = alvo.frameGeometry;
        r.classe = String(alvo.resourceClass); r.titulo = String(alvo.caption);
        r.em = [g.x, g.y, g.width, g.height];
    }
    responder(r);
})();
"""
# os balões do painel (lançador, widgets) não são janelas comuns
BALOES = """
responder(workspace.windowList().filter(function (w) { return w.appletPopup || w.popupWindow; }).map(function (w) {
    var g = w.frameGeometry;
    return {classe: String(w.resourceClass), em: [g.x, g.y, g.width, g.height]};
}));
"""


class Volta(dbus.service.Object):
    def __init__(self, bus, laco):
        super().__init__(bus, "/galeria")
        self.laco, self.texto = laco, None

    @dbus.service.method("org.gros.galeria", in_signature="s", out_signature="")
    def resposta(self, texto):
        self.texto = str(texto)
        self.laco.quit()


def servico(bus, nome, caminho, interface):
    # sem introspecção: o loadScript do KWin tem duas formas e o python3-dbus fica com a errada
    return dbus.Interface(bus.get_object(nome, caminho, introspect=False), interface)


def perguntar_ao_kwin(bus, volta, roteiro):
    """Roda o roteiro uma vez e devolve o que ele passou ao responder() (None se nada veio em 5 s)."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write('function responder(r) { callDBus("%s", "/galeria", "org.gros.galeria", "resposta", JSON.stringify(r)); }\n%s'
                % (bus.get_unique_name(), roteiro))
    nome = f"gros-galeria-{time.time_ns()}"
    scripting = servico(bus, KWIN, "/Scripting", "org.kde.kwin.Scripting")
    volta.texto = None
    try:
        n = scripting.loadScript(f.name, nome)
        servico(bus, KWIN, f"/Scripting/Script{n}", "org.kde.kwin.Script").run()
        prazo = GLib.timeout_add(5000, volta.laco.quit)
        if volta.texto is None:
            volta.laco.run()
        if volta.texto is not None:
            GLib.source_remove(prazo)
        return json.loads(volta.texto) if volta.texto else None
    finally:
        scripting.unloadScript(nome)
        os.unlink(f.name)


def janela(bus, a) -> int:
    em = [int(v) for v in a.em.split(",")] if a.em else None
    volta = Volta(bus, GLib.MainLoop())
    fim, antes = time.monotonic() + a.tempo, None
    while True:
        r = perguntar_ao_kwin(bus, volta, ARRUMAR % {"expr": json.dumps(a.expressao), "em": json.dumps(em)})
        # no Wayland quem muda o tamanho é o programa, depois do pedido: só vale quando ela para no lugar
        if r and r["achou"] and (r["em"] == antes or time.monotonic() > fim):
            print(json.dumps(r, ensure_ascii=False))
            return 0
        antes = r["em"] if r and r["achou"] else None
        if time.monotonic() > fim:
            print("não apareceu janela para", a.expressao, "- abertas:", (r or {}).get("outras", "o KWin não respondeu"))
            return 1
        time.sleep(1)


def popup(bus, a) -> int:
    """O atalho do widget dispara a mesma ação do clique; sem atalho a ação nem existe, então ele ganha um."""
    casca = servico(bus, "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell")
    ident = str(casca.evaluateScript(
        "panels().forEach(function (p) { p.widgets(%s).forEach(function (w) { "
        "w.globalShortcut = 'Meta+Ctrl+Shift+F11'; print(w.id); }); });" % json.dumps(a.widget))).strip()
    if not ident.isdigit():
        print(f"o widget {a.widget} não está no painel ({ident or 'nada'})")
        return 1
    time.sleep(1)
    servico(bus, "org.kde.kglobalaccel", "/component/plasmashell",
            "org.kde.kglobalaccel.Component").invokeShortcut(f"activate widget {ident}")
    volta = Volta(bus, GLib.MainLoop())
    for _ in range(10):
        time.sleep(1)
        if baloes := perguntar_ao_kwin(bus, volta, BALOES):
            print(json.dumps(baloes, ensure_ascii=False))
            return 0
    print(f"o widget {a.widget} está no painel (id {ident}), mas não abriu")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("janela")
    p.add_argument("expressao")
    p.add_argument("--em")
    p.add_argument("--tempo", type=float, default=30)
    p.set_defaults(f=janela)
    p = sub.add_parser("popup")
    p.add_argument("widget")
    p.set_defaults(f=popup)
    a = ap.parse_args()
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    return a.f(dbus.SessionBus(), a)


if __name__ == "__main__":
    sys.exit(main())
