"""As janelas abertas, perguntadas ao KWin (ADR 0036). Quem chama é o desktop_tela.py.

    _kwin.py listar        uma linha de JSON: a lista das janelas
    _kwin.py focar {ID}    põe na frente a janela com esse id e diz qual era a ativa

No Wayland só o compositor sabe das janelas. Vai um script para ele pelo D-Bus, a resposta volta por callDBus num
endereço sorteado, e o script é descarregado. Precisa de python3-dbus e python3-gi.
"""
import json
import os
import secrets
import sys
import tempfile

KWIN, ESPERA_MS = "org.kde.KWin", 5000
COMUM = """
function responder(r) { callDBus("%(nome)s", "%(caminho)s", "org.gros.Janelas", "Resposta", JSON.stringify(r)); }
function comuns() { return workspace.windowList().filter(function (w) { return w.normalWindow || w.dialog; }); }
"""
LISTAR = """
responder(comuns().map(function (w) {
    var g = w.frameGeometry;
    return {id: String(w.internalId), titulo: String(w.caption), aplicativo: String(w.desktopFileName || w.resourceClass),
            area: [g.x, g.y, g.width, g.height].map(Math.round), monitor: w.output ? String(w.output.name) : null,
            minimizada: Boolean(w.minimized), ativa: w === workspace.activeWindow, pid: Number(w.pid)};
}));
"""
FOCAR = """
var alvo = comuns().filter(function (w) { return String(w.internalId) === %(id)s; })[0], antes = workspace.activeWindow;
if (alvo) {
    alvo.minimized = false;
    workspace.activeWindow = alvo;
}
responder({achou: Boolean(alvo), focada: Boolean(alvo) && workspace.activeWindow === alvo, titulo: alvo ? String(alvo.caption) : null,
           anterior: antes ? String(antes.internalId) : null});
"""


def perguntar(roteiro: str):
    """Roda o roteiro uma vez no KWin e devolve o que ele passou ao responder()."""
    import dbus
    import dbus.mainloop.glib
    import dbus.service
    from gi.repository import GLib

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus, laco, recebido = dbus.SessionBus(), GLib.MainLoop(), []
    caminho = "/gros/" + secrets.token_hex(8)

    class Volta(dbus.service.Object):
        @dbus.service.method("org.gros.Janelas", in_signature="s", out_signature="")
        def Resposta(self, texto):  # noqa: N802 — nome do método no D-Bus
            recebido.append(str(texto))
            laco.quit()

    def servico(objeto, interface):
        # sem introspecção: o loadScript do KWin tem duas formas, e o python3-dbus ficaria com a errada
        return dbus.Interface(bus.get_object(KWIN, objeto, introspect=False), interface)

    volta = Volta(bus, caminho)
    nome = "gros-mcp-" + secrets.token_hex(8)
    scripting = servico("/Scripting", "org.kde.kwin.Scripting")
    with tempfile.NamedTemporaryFile("w", suffix=".js", dir=os.environ.get("XDG_RUNTIME_DIR"), encoding="utf-8") as f:
        f.write(COMUM % {"nome": bus.get_unique_name(), "caminho": caminho} + roteiro)
        f.flush()
        try:
            n = scripting.loadScript(f.name, nome)
            servico(f"/Scripting/Script{n}", "org.kde.kwin.Script").run()
            GLib.timeout_add(ESPERA_MS, laco.quit)
            if not recebido:
                laco.run()
        finally:
            scripting.unloadScript(nome)
            volta.remove_from_connection()
    if not recebido:
        raise RuntimeError("o KWin não respondeu em 5 s")
    return json.loads(recebido[0])


def main(argv: list[str]) -> int:
    if argv == ["listar"]:
        roteiro = LISTAR
    elif len(argv) == 2 and argv[0] == "focar":
        roteiro = FOCAR % {"id": json.dumps(argv[1])}
    else:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(json.dumps(perguntar(roteiro), ensure_ascii=False))
    except ImportError as e:
        print(f"falta o {e.name} do Python (pacotes python3-dbus e python3-gi)", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 — KWin fora do ar, sem barramento, resposta quebrada: a ferramenta conta
        print(f"não consegui falar com o KWin: {e}"[:400], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
