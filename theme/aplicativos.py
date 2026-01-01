"""Temas do GROS para os aplicativos (ADR 0028). Chamado pelo theme/gerar.py; tudo sai dos tokens do distro.conf.

Escreve em theme/saida/aplicativos/, e o packages/gros-theme/montar põe cada peça no lugar:
  vscode/     extensão "Tema GROS" (GROS Escuro e GROS Claro)
  kate/       os mesmos dois temas para o Kate, o KWrite e o KDevelop (KSyntaxHighlighting)
  firefox/    tema do Firefox (claro e escuro num só, troca com o sistema) e a configuração automática que o instala
  tema.json   cores que o tools/gros/cli/_tema_apps.py põe no RViz e no Gazebo na hora de abrir

Regras: cor só entra por nome de token ou da paleta do terminal, com transparência quando preciso, e todo texto passa
por pares(), que o gerar.py confere (4,5:1). No tema claro o âmbar só preenche: contorno e texto usam "contorno" ou "link".
"""
from __future__ import annotations

import json

MODOS = (("escuro", "GROS Escuro"), ("claro", "GROS Claro"))
AVISO = "GERADO por theme/gerar.py a partir do distro.conf. NÃO EDITE À MÃO."


def terminal(t: dict) -> dict[str, str]:
    """A paleta do terminal por nome: vermelho, vermelho_intenso..."""
    nomes = ("preto", "vermelho", "verde", "amarelo", "azul", "magenta", "ciano", "branco")
    cores = {}
    for nome, (normal, intenso) in zip(nomes, t["_terminal"]):
        cores[nome], cores[f"{nome}_intenso"] = normal, intenso
    return cores


def sintaxe(t: dict) -> dict[str, str]:
    """Papel no código -> cor. A mesma tabela serve ao Kate e ao VS Code."""
    c = terminal(t)
    return {
        "texto": t["texto"], "comentario": t["texto_secundario"], "palavra": c["amarelo"], "funcao": c["azul"],
        "tipo": c["ciano"], "texto_literal": c["verde"], "escape": c["verde_intenso"], "numero": c["magenta"],
        "preprocessador": c["vermelho_intenso"], "erro": c["vermelho"],
    }


# transparência (hexadecimal) do que fica por baixo do código: o texto continua com a cor dele
SELECAO, REALCE, BUSCA = "2E", "1F", "4D"


def sobre(cor: str, alfa: str, fundo: str) -> str:
    """A cor que aparece quando `cor` com transparência `alfa` é pintada em cima de `fundo`."""
    a = int(alfa, 16) / 255
    par = zip((cor[i:i + 2] for i in (1, 3, 5)), (fundo[i:i + 2] for i in (1, 3, 5)))
    return "#" + "".join(f"{round(int(x, 16) * a + int(y, 16) * (1 - a)):02X}" for x, y in par)


def pares(t: dict) -> list[tuple[str, str, float, str]]:
    """(frente, fundo, mínimo, descrição) do que os temas de aplicativo escrevem."""
    s = sintaxe(t)
    out = [(cor, t["fundo"], 4.5, f"código: {papel}") for papel, cor in s.items()]
    selecao = sobre(t["primaria"], SELECAO, t["fundo"])
    out += [(cor, selecao, 3.0 if papel == "comentario" else 4.5, f"VS Code: {papel} dentro da seleção")
            for papel, cor in s.items()]
    out += [(t["texto"], sobre(t["primaria"], BUSCA, t["fundo"]), 4.5, "VS Code: texto no resultado da busca")]
    out += [(t[f], t[b], 4.5, f"VS Code: {f} sobre {b}")
            for f in ("texto", "texto_secundario", "link", "positivo", "negativo", "aviso") for b in ("cartao", "secundaria")]
    out += [(t["contorno"], t[b], 3.0, f"VS Code: contorno de foco e aba ativa sobre {b}")
            for b in ("fundo", "cartao", "secundaria")]
    out += [(t["texto_sobre_primaria"], t["primaria_hover"], 4.5, "VS Code: botão com o mouse em cima")]
    return out


# ---------------------------------------------------------------- VS Code

def vscode_cores(t: dict) -> dict[str, str]:
    fundo, cartao, sup, borda = t["fundo"], t["cartao"], t["secundaria"], t["borda"]
    texto, fraco, ambar, sobre_ambar = t["texto"], t["texto_secundario"], t["primaria"], t["texto_sobre_primaria"]
    contorno = t["contorno"]
    cores = {
        "foreground": texto, "descriptionForeground": fraco, "disabledForeground": fraco, "errorForeground": t["negativo"],
        "icon.foreground": texto, "focusBorder": contorno, "selection.background": ambar + BUSCA,
        "widget.border": borda, "sash.hoverBorder": contorno, "progressBar.background": contorno,
        "textLink.foreground": t["link"], "textLink.activeForeground": t["link"],
        "textCodeBlock.background": sup, "textPreformat.foreground": texto, "textPreformat.background": sup,
        "textBlockQuote.background": cartao, "textBlockQuote.border": borda,
        # janela
        "titleBar.activeBackground": cartao, "titleBar.activeForeground": texto,
        "titleBar.inactiveBackground": cartao, "titleBar.inactiveForeground": fraco, "titleBar.border": borda,
        "activityBar.background": cartao, "activityBar.foreground": texto, "activityBar.inactiveForeground": fraco,
        "activityBar.border": borda, "activityBar.activeBorder": contorno,
        "activityBarBadge.background": ambar, "activityBarBadge.foreground": sobre_ambar,
        "sideBar.background": cartao, "sideBar.foreground": texto, "sideBar.border": borda, "sideBarTitle.foreground": texto,
        "sideBarSectionHeader.background": cartao, "sideBarSectionHeader.foreground": texto, "sideBarSectionHeader.border": borda,
        "statusBar.background": sup, "statusBar.foreground": texto, "statusBar.border": borda,
        "statusBar.noFolderBackground": sup, "statusBar.noFolderForeground": texto,
        "statusBar.debuggingBackground": t["destaque"], "statusBar.debuggingForeground": t["texto_sobre_destaque"],
        "statusBarItem.remoteBackground": ambar, "statusBarItem.remoteForeground": sobre_ambar,
        "statusBarItem.hoverBackground": borda, "statusBarItem.hoverForeground": texto,
        "statusBarItem.errorBackground": sup, "statusBarItem.errorForeground": t["negativo"],
        "statusBarItem.warningBackground": sup, "statusBarItem.warningForeground": t["aviso"],
        # botões e campos
        "button.background": ambar, "button.foreground": sobre_ambar, "button.hoverBackground": t["primaria_hover"],
        "button.secondaryBackground": sup, "button.secondaryForeground": texto, "button.secondaryHoverBackground": borda,
        "badge.background": ambar, "badge.foreground": sobre_ambar,
        "checkbox.background": fundo, "checkbox.foreground": texto, "checkbox.border": borda,
        "dropdown.background": fundo, "dropdown.foreground": texto, "dropdown.border": borda, "dropdown.listBackground": fundo,
        "input.background": fundo, "input.foreground": texto, "input.border": borda, "input.placeholderForeground": fraco,
        "inputOption.activeBackground": ambar + BUSCA, "inputOption.activeForeground": texto, "inputOption.activeBorder": contorno,
        **{f"inputValidation.{k}Background": cartao for k in ("error", "warning", "info")},
        "inputValidation.errorBorder": t["negativo"], "inputValidation.warningBorder": t["aviso"], "inputValidation.infoBorder": t["link"],
        # listas e menus: o item escolhido é âmbar com texto escuro (regra 6.2.3)
        "list.activeSelectionBackground": ambar, "list.activeSelectionForeground": sobre_ambar,
        "list.activeSelectionIconForeground": sobre_ambar, "list.focusOutline": contorno,
        "list.inactiveSelectionBackground": sup, "list.inactiveSelectionForeground": texto,
        "list.hoverBackground": sup, "list.hoverForeground": texto,
        "list.highlightForeground": t["link"], "list.focusHighlightForeground": sobre_ambar,
        "list.errorForeground": t["negativo"], "list.warningForeground": t["aviso"], "list.dropBackground": ambar + SELECAO,
        "tree.indentGuidesStroke": borda,
        "quickInput.background": cartao, "quickInput.foreground": texto, "quickInputTitle.background": sup,
        "quickInputList.focusBackground": ambar, "quickInputList.focusForeground": sobre_ambar,
        "quickInputList.focusIconForeground": sobre_ambar, "pickerGroup.border": borda, "pickerGroup.foreground": t["link"],
        "menu.background": cartao, "menu.foreground": texto, "menu.border": borda, "menu.separatorBackground": borda,
        "menu.selectionBackground": ambar, "menu.selectionForeground": sobre_ambar,
        "menubar.selectionBackground": sup, "menubar.selectionForeground": texto,
        "commandCenter.background": fundo, "commandCenter.foreground": texto, "commandCenter.border": borda,
        "commandCenter.activeBackground": sup, "commandCenter.activeForeground": texto,
        "notifications.background": cartao, "notifications.foreground": texto, "notifications.border": borda,
        "notificationCenterHeader.background": sup, "notificationCenterHeader.foreground": texto,
        "notificationsErrorIcon.foreground": t["negativo"], "notificationsWarningIcon.foreground": t["aviso"],
        "notificationsInfoIcon.foreground": t["link"],
        "scrollbarSlider.background": fraco + "40", "scrollbarSlider.hoverBackground": fraco + "66",
        "scrollbarSlider.activeBackground": fraco + "99",
        # abas e painel
        "editorGroupHeader.tabsBackground": cartao, "editorGroupHeader.noTabsBackground": fundo,
        "editorGroupHeader.tabsBorder": borda, "editorGroup.border": borda, "editorGroup.dropBackground": ambar + SELECAO,
        "tab.activeBackground": fundo, "tab.activeForeground": texto, "tab.activeBorderTop": contorno,
        "tab.inactiveBackground": cartao, "tab.inactiveForeground": fraco, "tab.border": borda, "tab.hoverBackground": sup,
        "tab.unfocusedActiveForeground": texto, "tab.unfocusedInactiveForeground": fraco,
        "breadcrumb.background": fundo, "breadcrumb.foreground": fraco, "breadcrumb.focusForeground": texto,
        "breadcrumb.activeSelectionForeground": texto, "breadcrumbPicker.background": cartao,
        "panel.background": fundo, "panel.border": borda, "panelTitle.activeBorder": contorno,
        "panelTitle.activeForeground": texto, "panelTitle.inactiveForeground": fraco,
        # editor
        "editor.background": fundo, "editor.foreground": texto, "editorCursor.foreground": contorno,
        "editorLineNumber.foreground": fraco, "editorLineNumber.activeForeground": texto,
        "editor.lineHighlightBackground": sup + "80", "editor.lineHighlightBorder": sup + "00",
        "editor.selectionBackground": ambar + SELECAO, "editor.inactiveSelectionBackground": ambar + REALCE,
        "editor.selectionHighlightBackground": ambar + REALCE, "editor.wordHighlightBackground": ambar + REALCE,
        "editor.wordHighlightStrongBackground": ambar + REALCE,
        "editor.findMatchBackground": ambar + BUSCA, "editor.findMatchBorder": contorno,
        "editor.findMatchHighlightBackground": ambar + REALCE, "editor.rangeHighlightBackground": ambar + REALCE,
        "editor.stackFrameHighlightBackground": ambar + REALCE, "editor.focusedStackFrameHighlightBackground": t["positivo"] + REALCE,
        "editorBracketMatch.background": ambar + SELECAO, "editorBracketMatch.border": contorno,
        "editorIndentGuide.background1": borda, "editorIndentGuide.activeBackground1": fraco,
        "editorWhitespace.foreground": borda, "editorRuler.foreground": borda, "editorCodeLens.foreground": fraco,
        "editorLink.activeForeground": t["link"], "editorInlayHint.background": sup, "editorInlayHint.foreground": fraco,
        "editorWidget.background": cartao, "editorWidget.foreground": texto, "editorWidget.border": borda,
        "editorHoverWidget.background": cartao, "editorHoverWidget.foreground": texto, "editorHoverWidget.border": borda,
        "editorSuggestWidget.background": cartao, "editorSuggestWidget.foreground": texto, "editorSuggestWidget.border": borda,
        "editorSuggestWidget.selectedBackground": ambar, "editorSuggestWidget.selectedForeground": sobre_ambar,
        "editorSuggestWidget.selectedIconForeground": sobre_ambar, "editorSuggestWidget.highlightForeground": t["link"],
        "editorSuggestWidget.focusHighlightForeground": sobre_ambar,
        "editorError.foreground": t["negativo"], "editorWarning.foreground": t["aviso"], "editorInfo.foreground": t["link"],
        "editorGutter.addedBackground": t["positivo"], "editorGutter.modifiedBackground": contorno,
        "editorGutter.deletedBackground": t["negativo"],
        "diffEditor.insertedTextBackground": t["positivo"] + SELECAO, "diffEditor.removedTextBackground": t["negativo"] + SELECAO,
        "peekView.border": contorno, "peekViewEditor.background": cartao, "peekViewResult.background": cartao,
        "peekViewResult.selectionBackground": ambar, "peekViewResult.selectionForeground": sobre_ambar,
        "peekViewTitle.background": sup, "peekViewTitleLabel.foreground": texto, "peekViewTitleDescription.foreground": fraco,
        "debugToolBar.background": cartao, "debugToolBar.border": borda,
        "gitDecoration.addedResourceForeground": t["positivo"], "gitDecoration.untrackedResourceForeground": t["positivo"],
        "gitDecoration.modifiedResourceForeground": t["aviso"], "gitDecoration.deletedResourceForeground": t["negativo"],
        "gitDecoration.conflictingResourceForeground": t["negativo"], "gitDecoration.ignoredResourceForeground": fraco,
        "terminal.background": fundo, "terminal.foreground": texto, "terminalCursor.foreground": texto,
        "terminal.selectionBackground": ambar + BUSCA, "terminal.border": borda,
    }
    ingles = ("Black", "Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White")
    for nome, (normal, intenso) in zip(ingles, t["_terminal"]):
        cores[f"terminal.ansi{nome}"], cores[f"terminal.ansiBright{nome}"] = normal, intenso
    return cores


ESCOPOS = (       # papel, estilo, escopos do TextMate
    ("comentario", "italic", "comment, punctuation.definition.comment"),
    ("palavra", "", "keyword, storage, keyword.operator.new, keyword.operator.logical.python, variable.language, constant.language"),
    ("texto", "", "keyword.operator, punctuation, variable, meta.embedded, variable.other.readwrite"),
    ("funcao", "", "entity.name.function, support.function, meta.function-call.generic, entity.name.command"),
    ("tipo", "", "entity.name.type, entity.name.class, entity.other.inherited-class, support.type, support.class, "
                 "storage.type.primitive, storage.type.built-in, entity.name.namespace"),
    ("texto_literal", "", "string, markup.inline.raw, markup.fenced_code"),
    ("escape", "", "constant.character.escape, string.regexp, constant.other.placeholder"),
    ("numero", "", "constant.numeric, constant.other, variable.other.constant, variable.other.enummember"),
    ("preprocessador", "", "meta.preprocessor, keyword.control.directive, entity.name.function.preprocessor, "
                           "entity.name.function.decorator, punctuation.definition.decorator, storage.type.annotation"),
    # XML, URDF, launch e YAML: etiqueta e chave como função, atributo como tipo
    ("funcao", "", "entity.name.tag, support.type.property-name, punctuation.definition.tag"),
    ("tipo", "", "entity.other.attribute-name"),
    ("palavra", "bold", "markup.heading, entity.name.section"),
    ("texto", "bold", "markup.bold"),
    ("texto", "italic", "markup.italic"),
    ("funcao", "underline", "markup.underline.link"),
    ("texto_literal", "", "markup.inserted"),
    ("erro", "", "markup.deleted, invalid"),
    ("preprocessador", "", "markup.changed"),
)
SEMANTICOS = {"enumMember": "numero", "variable.readonly": "numero", "macro": "preprocessador", "decorator": "preprocessador",
              "namespace": "tipo", "type": "tipo", "class": "tipo", "function": "funcao", "method": "funcao"}


def vscode_tema(nome: str, t: dict) -> str:
    s = sintaxe(t)
    regras = []
    for papel, estilo, escopos in ESCOPOS:
        ajuste = {"foreground": s[papel]}
        if estilo:
            ajuste["fontStyle"] = estilo
        regras.append({"scope": [e.strip() for e in escopos.split(",")], "settings": ajuste})
    return _json({"$schema": "vscode://schemas/color-theme", "name": nome, "type": "dark" if t["_modo"] == "escuro" else "light",
                  "semanticHighlighting": True, "semanticTokenColors": {k: s[v] for k, v in SEMANTICOS.items()},
                  "colors": vscode_cores(t), "tokenColors": regras})


def vscode_pacote(tokens: dict) -> str:
    d = tokens["distro"]
    return _json({
        "name": "gros-tema", "displayName": "Tema GROS", "publisher": "gros", "version": d["versao"],
        "description": f"{AVISO} Cores do {d['nome']} no VS Code, clara e escura.", "license": "GPL-3.0-or-later",
        "engines": {"vscode": "^1.80.0"}, "categories": ["Themes"],
        "contributes": {
            "themes": [{"id": nome, "label": nome, "uiTheme": "vs-dark" if modo == "escuro" else "vs", "path": f"./temas/{modo}.json"}
                       for modo, nome in MODOS],
            # só o padrão de quem não escolheu nada: o settings.json do usuário vence
            "configurationDefaults": {
                "workbench.colorTheme": "GROS Escuro",
                "workbench.preferredDarkColorTheme": "GROS Escuro",
                "workbench.preferredLightColorTheme": "GROS Claro",
                "window.autoDetectColorScheme": True,
            },
        },
    })


# ---------------------------------------------------------------- Kate, KWrite e KDevelop

KATE_ESTILOS = {
    "Normal": "texto", "Keyword": "palavra", "Function": "funcao", "Variable": "texto", "ControlFlow": "palavra",
    "Operator": "texto", "BuiltIn": "tipo", "Extension": "tipo", "Preprocessor": "preprocessador", "Attribute": "tipo",
    "Char": "texto_literal", "SpecialChar": "escape", "String": "texto_literal", "VerbatimString": "texto_literal",
    "SpecialString": "escape", "Import": "preprocessador", "DataType": "tipo", "DecVal": "numero", "BaseN": "numero",
    "Float": "numero", "Constant": "numero", "Comment": "comentario", "Documentation": "comentario",
    "Annotation": "preprocessador", "CommentVar": "comentario", "RegionMarker": "comentario", "Information": "preprocessador",
    "Warning": "preprocessador", "Alert": "erro", "Error": "erro", "Others": "texto",
}
KATE_NEGRITO = ("Keyword", "ControlFlow", "Alert")


def kate_tema(nome: str, t: dict) -> str:
    """O KF6 escolhe sozinho o tema com BackgroundColor igual ao fundo da paleta e TextSelection igual à seleção
    (Repository::themeForPalette): os dois têm de ser exatamente o `fundo` e a `primaria` do esquema do KDE."""
    s = sintaxe(t)
    fundo, cartao, sup, borda, fraco, ambar = (t[k] for k in ("fundo", "cartao", "secundaria", "borda", "texto_secundario", "primaria"))
    estilos = {}
    for papel, cor in KATE_ESTILOS.items():
        # a seleção é âmbar cheio: dentro dela todo texto é o escuro (regra 6.2.3)
        e = {"text-color": s[cor], "selected-text-color": t["texto_sobre_primaria"]}
        if papel in KATE_NEGRITO:
            e["bold"] = True
        if papel == "Comment":
            e["italic"] = True
        if papel == "Error":
            e["underline"] = True
        estilos[papel] = e
    return _json({
        "metadata": {"copyright": ["SPDX-FileCopyrightText: 2026 GROS"], "license": "SPDX-License-Identifier: GPL-3.0-or-later",
                     "name": nome, "revision": 1},
        "text-styles": estilos,
        "editor-colors": {
            "BackgroundColor": fundo, "TextSelection": ambar, "CurrentLine": cartao, "IconBorder": cartao, "CodeFolding": sup,
            "BracketMatching": borda, "IndentationLine": borda, "LineNumbers": fraco, "CurrentLineNumber": t["texto"],
            "MarkBookmark": t["link"], "MarkBreakpointActive": t["negativo"], "MarkBreakpointReached": ambar,
            "MarkBreakpointDisabled": fraco, "MarkExecution": t["positivo"], "MarkWarning": t["aviso"], "MarkError": t["negativo"],
            "ModifiedLines": t["contorno"], "SavedLines": t["positivo"], "SearchHighlight": _alfa_antes(ambar, BUSCA),
            "ReplaceHighlight": _alfa_antes(t["positivo"], BUSCA), "Separator": borda, "SpellChecking": t["negativo"],
            "TabMarker": borda, "TemplateBackground": cartao, "TemplatePlaceholder": sup, "TemplateFocusedPlaceholder": sup,
            "TemplateReadOnlyPlaceholder": cartao, "WordWrapMarker": borda,
        },
    })


def _alfa_antes(cor: str, alfa: str) -> str:
    return f"#{alfa}{cor[1:]}"                        # o QColor escreve a transparência na frente: #AARRGGBB


# ---------------------------------------------------------------- RViz e Gazebo

def tema_json(tokens: dict) -> str:
    """O que o _tema_apps.py troca numa cópia do .rviz e do gui.config, na hora de abrir."""
    out = {"_": AVISO}
    for modo, _nome in MODOS:
        t = tokens["temas"][modo]
        out[modo] = {k: t[k] for k in ("fundo", "texto", "texto_secundario", "primaria", "secundaria", "cartao", "contorno")}
    return _json(out)


# ---------------------------------------------------------------- Firefox

def _firefox_cores(t: dict) -> dict:
    fundo, cartao, sup, borda, texto = t["fundo"], t["cartao"], t["secundaria"], t["borda"], t["texto"]
    return {"colors": {
        "frame": cartao, "frame_inactive": cartao, "tab_background_text": texto, "tab_background_separator": borda,
        "tab_selected": sup, "tab_text": texto, "tab_line": t["contorno"], "tab_loading": t["contorno"],
        "toolbar": sup, "toolbar_text": texto, "bookmark_text": texto, "icons": texto, "icons_attention": t["contorno"],
        "toolbar_top_separator": borda, "toolbar_bottom_separator": borda, "toolbar_vertical_separator": borda,
        "toolbar_field": fundo, "toolbar_field_text": texto, "toolbar_field_border": borda,
        "toolbar_field_focus": fundo, "toolbar_field_text_focus": texto, "toolbar_field_border_focus": t["contorno"],
        "toolbar_field_highlight": t["primaria"], "toolbar_field_highlight_text": t["texto_sobre_primaria"],
        "button_background_hover": borda, "button_background_active": borda,
        "popup": cartao, "popup_text": texto, "popup_border": borda,
        "popup_highlight": t["primaria"], "popup_highlight_text": t["texto_sobre_primaria"],
        "sidebar": cartao, "sidebar_text": texto, "sidebar_border": borda,
        "sidebar_highlight": t["primaria"], "sidebar_highlight_text": t["texto_sobre_primaria"],
        "ntp_background": fundo, "ntp_card_background": cartao, "ntp_text": texto,
    }}


FIREFOX_ID = "tema@gros-os"
FIREFOX_PREF = """// {aviso}
// Liga a configuração automática (AutoConfig) do Firefox: ele lê o /usr/lib/firefox/gros.cfg ao abrir.
pref("general.config.filename", "gros.cfg");
pref("general.config.obscure_value", 0);
// sem isto o gros.cfg só mexe em preferência e não consegue registrar o tema
pref("general.config.sandbox_enabled", false);
"""
# Erro que escape daqui impede o Firefox de abrir ("Failed to read the configuration file"): tudo fica dentro de try e o
# catch não usa nada que possa faltar. Neste escopo existem Cc, Ci e ChromeUtils; Services, FileUtils e console não.
# A primeira linha do .cfg é sempre ignorada pelo Firefox: tem de ser comentário.
FIREFOX_CFG = """// {aviso}
// Põe o tema do GROS entre os temas do Firefox e o escolhe UMA vez por perfil, só para quem ainda está no tema padrão.
// Depois disso a escolha é do usuário (Extensões e temas). Não muda mais nada no navegador (ADR 0028).
try {{
  const servico = (nome, tipo) => Cc["@mozilla.org/" + nome].getService(Ci[tipo]);
  const io = servico("network/io-service;1", "nsIIOService");
  const prefs = servico("preferences-service;1", "nsIPrefBranch");
  const avisos = servico("observer-service;1", "nsIObserverService");
  io.getProtocolHandler("resource").QueryInterface(Ci.nsIResProtocolHandler)
    .setSubstitution("gros-tema", io.newURI("file:///usr/share/gros/firefox/tema/"));
  const aplicar = async () => {{
    const {{ AddonManager }} = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
    await AddonManager.maybeInstallBuiltinAddon("{id}", "{versao}", "resource://gros-tema/");
    if (prefs.getBoolPref("gros.tema.oferecido", false)) return;
    if (prefs.getStringPref("extensions.activeThemeID", "{padrao}") === "{padrao}") {{
      const tema = await AddonManager.getAddonByID("{id}");
      await tema.enable();
    }}
    prefs.setBoolPref("gros.tema.oferecido", true);
  }};
  const vigia = {{
    observe() {{
      avisos.removeObserver(vigia, "browser-delayed-startup-finished");
      aplicar().catch(e => prefs.setStringPref("gros.tema.erro", String(e)));
    }},
  }};
  avisos.addObserver(vigia, "browser-delayed-startup-finished");
}} catch (e) {{}}
"""


def firefox_manifesto(tokens: dict) -> str:
    d, temas = tokens["distro"], tokens["temas"]
    return _json({"manifest_version": 2, "name": "GROS", "version": d["versao"], "author": d["nome"],
                  "description": f"Cores do {d['nome']}: claro e escuro, junto com o sistema.",
                  "browser_specific_settings": {"gecko": {"id": FIREFOX_ID}},
                  "theme": _firefox_cores(temas["claro"]), "dark_theme": _firefox_cores(temas["escuro"])})


# ----------------------------------------------------------------

def _json(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False, indent=2) + "\n"


def arquivos(tokens: dict) -> dict[str, str]:
    """{caminho relativo: conteúdo}"""
    temas = tokens["temas"]
    out = {"vscode/package.json": vscode_pacote(tokens), "tema.json": tema_json(tokens),
           "firefox/tema/manifest.json": firefox_manifesto(tokens),
           "firefox/gros.js": FIREFOX_PREF.format(aviso=AVISO),
           "firefox/gros.cfg": FIREFOX_CFG.format(aviso=AVISO, id=FIREFOX_ID, versao=tokens["distro"]["versao"],
                                                  padrao="default-theme@mozilla.org")}
    for modo, nome in MODOS:
        out[f"vscode/temas/{modo}.json"] = vscode_tema(nome, temas[modo])
        out[f"kate/gros-{modo}.theme"] = kate_tema(nome, temas[modo])
    return out
