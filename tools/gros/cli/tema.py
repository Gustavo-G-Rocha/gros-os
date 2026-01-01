"""gros theme: tema claro, escuro ou automático (comando da casa: ver "comandos da casa" em tools/gros/gros)."""
import os
import sys

gros = None      # o módulo principal, posto pelo carregador

# O tema do GROS é o TEMA GLOBAL (org.gros.escuro/claro: cores, ícones, cursor, papel de parede; ADR 0008).
# O gros-theme liga no /etc/xdg/kdeglobals a troca automática dia/noite do Plasma (AutomaticLookAndFeel,
# com DefaultDark/DefaultLightLookAndFeel = os temas abaixo). Escolher claro ou escuro tem de desligar essa
# troca no kdeglobals do usuário; senão o Plasma desfaz a escolha na próxima virada do dia.
TEMA_GLOBAL = {"dark": "org.gros.escuro", "light": "org.gros.claro"}
ESQUEMA_COR = {"dark": "GrosDark", "light": "GrosLight"}


def tema_global_instalado(pacote):
    dados = [os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")]
    dados += (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    return any(os.path.isfile(os.path.join(d, "plasma", "look-and-feel", pacote, m))
               for d in dados if d for m in ("metadata.json", "metadata.desktop"))


def troca_automatica(ligar):
    """AutomaticLookAndFeel no kdeglobals do usuário. O --notify avisa o kded da sessão (lookandfeelautoswitcher):
    sem ele a troca automática da sessão aberta não fica sabendo e ainda vira o tema na próxima virada."""
    return gros.rodar(["kwriteconfig6", "--file", "kdeglobals", "--group", "KDE", "--key", "AutomaticLookAndFeel",
                       "--type", "bool", "--notify", "true" if ligar else "false"]).returncode


def cmd_theme(a):
    if a.modo == "status":
        if not gros.tem("kreadconfig6"):
            print("desconhecido (sem sessão Plasma)")
            return

        def ler(grupo, chave):
            return gros.saida(["kreadconfig6", "--file", "kdeglobals", "--group", grupo, "--key", chave]) or ""
        auto = ler("KDE", "AutomaticLookAndFeel").lower() in ("true", "1", "yes", "on")
        pacote, esquema = ler("KDE", "LookAndFeelPackage"), ler("General", "ColorScheme")
        if auto:
            modo = "auto (o Plasma troca sozinho: claro de dia, escuro à noite)"
        else:
            modo = next((m for m in ("dark", "light")
                         if pacote == TEMA_GLOBAL[m] or (not pacote and esquema == ESQUEMA_COR[m])),
                        "outro (tema de fora do GROS)" if (pacote or esquema) else "desconhecido")
        print(f"modo: {modo}")
        print(f"tema global: {pacote or '?'}")
        print(f"esquema de cor: {esquema or '?'}")
        return
    if not gros.tem("kwriteconfig6"):
        gros.erro("kwriteconfig6 não encontrado: isto só funciona dentro do Plasma (gros-desktop).")
    if a.modo == "auto":
        if troca_automatica(True):
            gros.erro("não consegui ligar a troca automática do tema (kwriteconfig6).")
        print("tema automático: claro de dia, escuro à noite (o Plasma aplica o certo agora e a cada virada)")
        return
    if gros.tem("plasma-apply-lookandfeel") and tema_global_instalado(TEMA_GLOBAL[a.modo]):
        aplicar = ["plasma-apply-lookandfeel", "-a", TEMA_GLOBAL[a.modo]]     # sem --resetLayout: o painel fica
    elif gros.tem("plasma-apply-colorscheme"):
        aplicar = ["plasma-apply-colorscheme", ESQUEMA_COR[a.modo]]          # sem o gros-theme: só as cores
    else:
        gros.erro("plasma-apply-lookandfeel não encontrado: isto só funciona dentro do Plasma (gros-desktop).")
    # primeiro desliga a troca automática (senão ela reaplica o outro tema na próxima virada), depois aplica
    if troca_automatica(False):
        gros.erro("não consegui desligar a troca automática do tema (kwriteconfig6).")
    sys.exit(gros.rodar(aplicar).returncode)


def registrar(sub, gros):
    p = sub.add_parser("theme", help="tema: dark|light fixam o tema global do GROS; auto troca sozinho (dia/noite)")
    p.add_argument("modo", choices=["dark", "light", "auto", "status"])
    p.set_defaults(f=cmd_theme)
    return ["theme"]
