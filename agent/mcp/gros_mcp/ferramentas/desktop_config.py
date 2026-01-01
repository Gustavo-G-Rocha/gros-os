"""Configuração do Plasma: chaves do KDE, aplicativo padrão de cada tipo de arquivo e monitores (plano 5.5; ADR 0036).

As três que escrevem só mexem na conta do usuário. O valor de antes é guardado no formato que a própria ferramenta aceita
de volta: é assim que o `gros changes undo` desfaz (agent/mcp/voltar).
"""
from __future__ import annotations

import configparser
import json
import os
import re

from .. import auditoria, confirmar, executar
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, lista, texto
from ._comum import ler, sem_credencial
from ._desktop import AUSENTE, escrita_permitida, exigir_sessao, guardar, no_arquivo, pasta_config, pastas_de_dados, sem_rotina, tirar_linha, valores

# ---------------------------------------------------------------- chaves do KDE

ARQUIVO_KDE = r"^(kdeglobals|[A-Za-z0-9][A-Za-z0-9._-]{0,90}rc)$"
NOME_KDE = r"^[^\[\]$\\=]+$"                   # sem [$e] (o KDE rodaria o $(comando) do valor) nem cabeçalho de outro grupo
PROIBIDOS = {
    "kwalletrc": "é a configuração do cofre de senhas",
    "kscreenlockerrc": "é o bloqueio da tela",
    "kglobalshortcutsrc": "guarda os atalhos, o botão de emergência entre eles",
    "kwinrulesrc": "uma regra de janela esconderia a janela em que o dono aprova o que o agente pede",
    "plasmanotifyrc": "silenciaria os avisos do agente",
    "krdpserverrc": "é o acesso remoto à tela",
}
RE_EXECUTA = re.compile(r"exec|comm?and|\bcmd|script|program|launch|terminal(application|service)|browserapplication|shell|"
                        r"defaultprofile|autostart|startup|inputmethod", re.I)
# [Xwayland] do kwinrc: programa X11 que lê o teclado dos outros (Eavesdrops) ou clica sem perguntar (EisNoPrompt) aprovaria
# por conta própria o que o agente pede
RE_XWAYLAND = re.compile(r"xwayland(eavesdrop|eis)", re.I)
CHAVES = {"arquivo": texto("Só o nome, sem pasta: kdeglobals, kwinrc, plasmarc, dolphinrc.", ARQUIVO_KDE, maximo=95),
          "grupo": lista("O grupo; um grupo dentro de outro é uma lista: [\"Containments\", \"1\", \"General\"].",
                         texto("Nome do grupo.", NOME_KDE, maximo=120), 1, 6),
          "chave": texto("A chave.", NOME_KDE, maximo=120)}


def _args_kde(a) -> list[str]:
    return ["--file", a["arquivo"], *(x for g in a["grupo"] for x in ("--group", g)), "--key", a["chave"]]


def _valor_kde(ctx, a) -> str | None:
    r = ctx.rodar(["kreadconfig6", *_args_kde(a), "--default", AUSENTE], timeout=10)
    if not r.ok:
        raise ErroFerramenta(f"não consegui ler a chave: {r.resumo_erro(1)}")
    v = r.out.removesuffix("\n")
    return None if v == AUSENTE else v


def _parece_credencial(chave: str) -> bool:
    return bool(auditoria.RE_CHAVE_SECRETA.search(chave))


@ferramenta("kde_config_ler", "Ler configuração do KDE",
            "O valor em uso de uma chave dos arquivos de configuração do Plasma, do KWin e dos programas do KDE, e se quem definiu "
            "foi o usuário ou o padrão do sistema.", "leitura", CHAVES, ["arquivo", "grupo", "chave"], timeout=15)
def kde_config_ler(a, ctx):
    if a["arquivo"] in ("kwalletrc", "krdpserverrc") or _parece_credencial(a["chave"]):
        raise ErroFerramenta("não leio: " + PROIBIDOS.get(a["arquivo"], "a chave parece guardar credencial"))
    v = _valor_kde(ctx, a)
    return {"valor": v if v is None else sem_credencial(v), "definida": v is not None,
            "pelo_usuario": no_arquivo(os.path.join(pasta_config(), a["arquivo"]), a["grupo"], a["chave"])}


@ferramenta("kde_config_escrever", "Mudar configuração do KDE",
            "Grava uma chave de configuração do Plasma, do KWin ou de um programa do KDE, só para este usuário, e avisa quem está "
            "aberto. padrao=true apaga o que o usuário definiu e volta ao padrão do sistema. Recusa cofre de senhas, bloqueio de "
            "tela, atalhos, regras de janela e chave que executa programa. Volta com gros changes undo.", "sistema",
            {**CHAVES, "valor": texto("O valor novo, como texto (true, 125, Breeze).", minimo=0, maximo=1500),
             "padrao": booleano("Voltar ao padrão do sistema, em vez de gravar um valor.")},
            ["arquivo", "grupo", "chave"], timeout=20, idempotente=True, so_usuario=True)
def kde_config_escrever(a, ctx):
    if ("valor" in a) == a["padrao"]:
        raise ErroFerramenta("diga o valor ou padrao=true, um dos dois")
    if a["arquivo"] in PROIBIDOS:
        raise ErroFerramenta(f"não mexo no {a['arquivo']}: {PROIBIDOS[a['arquivo']]}. O dono muda nas Configurações do sistema")
    if RE_EXECUTA.search(a["chave"]) or _parece_credencial(a["chave"]):
        raise ErroFerramenta(f"não mexo na chave {a['chave']}: ela escolhe um programa que o KDE executa, ou guarda credencial. "
                             "O dono muda nas Configurações do sistema")
    if RE_XWAYLAND.search(a["chave"]):
        raise ErroFerramenta(f"não mexo na chave {a['chave']}: ela deixa um programa ler o teclado ou clicar no lugar do dono. "
                             "Ele muda nas Configurações do sistema")
    if re.search(r"\$\(|`", a.get("valor", "")):
        raise ErroFerramenta("valor com comando dentro: o KDE pode executar isso. Nada foi alterado")
    caminho = os.path.join(pasta_config(), a["arquivo"])
    escrita_permitida(caminho)
    antes, do_usuario = _valor_kde(ctx, a), no_arquivo(caminho, a["grupo"], a["chave"])
    onde = {k: a[k] for k in CHAVES}
    if a["padrao"] and not do_usuario or not a["padrao"] and do_usuario and antes == a["valor"]:
        return {"valor": antes, "anterior": antes, "resumo": "já estava assim"}
    guardar(ctx, {**onde, "valor": antes or ""} if do_usuario else {**onde, "padrao": True})
    if a["padrao"]:
        ctx.antes_de_mudar(f"tira [{']['.join(a['grupo'])}] {a['chave']} de {caminho}")
        tirar_linha(caminho, a["grupo"], a["chave"])
        # o mesmo sinal do kwriteconfig6 --notify: programa aberto lê a chave de novo
        chave = [str(b) for b in a["chave"].encode()]
        ctx.rodar(["busctl", "--user", "emit", "/" + re.sub(r"[^A-Za-z0-9_]", "_", a["arquivo"]), "org.kde.kconfig.notify",
                   "ConfigChanged", "a{saay}", "1", "\x1d".join(a["grupo"]), "1", str(len(chave)), *chave], timeout=10)
    else:
        r = ctx.mudar(["kwriteconfig6", *_args_kde(a), "--notify", "--", a["valor"]], timeout=15)
        if not r.ok:
            raise ErroFerramenta(f"o kwriteconfig6 falhou: {r.resumo_erro(1)}")
    if a["arquivo"] == "kwinrc":                 # o KWin não acompanha todas as chaves dele pelo sinal
        ctx.rodar(["busctl", "--user", "call", "org.kde.KWin", "/KWin", "org.kde.KWin", "reconfigure"], timeout=10)
    agora = _valor_kde(ctx, a)
    if not a["padrao"] and agora != a["valor"]:
        raise ErroFerramenta(f"gravei, mas o valor em uso é {agora!r}: o sistema trava esta chave ou outro arquivo ganha dela")
    return {"valor": agora, "anterior": antes, "resumo": f"{a['arquivo']} {a['chave']}: {antes} -> {agora}"}


# ---------------------------------------------------------------- aplicativo padrão

TIPO = r"^(\.?[A-Za-z0-9][A-Za-z0-9_+-]{0,30}(\.[A-Za-z0-9_+-]{1,20})?|[a-z0-9][a-z0-9-]{0,40}/[A-Za-z0-9][A-Za-z0-9.+_-]{0,120})$"
APLICATIVO = r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,150}(\.desktop)?$"


def _tipo_da_extensao(ext: str) -> str:
    """Pelo globs2 do shared-mime-info: "peso:tipo:*.ext". Ganha o maior peso e, no empate, a pasta que vem antes."""
    melhor = (-1, "")
    for pasta in pastas_de_dados():
        for linha in (ler(os.path.join(pasta, "mime", "globs2"), 4_000_000) or "").splitlines():
            partes = linha.split(":")
            if len(partes) >= 3 and partes[0].isdigit() and partes[2].lower() == "*." + ext.lower() and int(partes[0]) > melhor[0]:
                melhor = (int(partes[0]), partes[1])
    if not melhor[1]:
        raise ErroFerramenta(f"não conheço a extensão .{ext}: passe o tipo (como model/stl)")
    return melhor[1]


def _tipo_e_pais(tipo: str) -> set[str]:
    """O tipo e os de que ele deriva: quem abre text/plain abre text/x-python."""
    pais: dict[str, set] = {}
    for pasta in pastas_de_dados():
        for linha in (ler(os.path.join(pasta, "mime", "subclasses"), 4_000_000) or "").splitlines():
            filho, _, pai = linha.partition(" ")
            pais.setdefault(filho, set()).add(pai.strip())
    vistos, fila = set(), [tipo]
    while fila:
        t = fila.pop()
        if t not in vistos:
            vistos.add(t)
            fila += pais.get(t, ())
    return vistos | ({"text/plain"} if tipo.startswith("text/") else set())


def _aplicativos() -> dict[str, dict]:
    """id do .desktop -> nome e tipos. O da pasta que vem antes ganha, e Hidden=true apaga."""
    apps: dict[str, dict] = {}
    for pasta in (os.path.join(p, "applications") for p in pastas_de_dados()):
        for raiz, _, arquivos in os.walk(pasta):
            for arq in arquivos:
                ident = os.path.relpath(os.path.join(raiz, arq), pasta).replace(os.sep, "-")
                if not arq.endswith(".desktop") or ident in apps:
                    continue
                cp = configparser.RawConfigParser(strict=False, delimiters=("=",), comment_prefixes=("#",))
                cp.optionxform = str
                try:
                    cp.read_string(ler(os.path.join(raiz, arq)) or "")
                    d = cp["Desktop Entry"]
                except (configparser.Error, KeyError):
                    continue
                apps[ident] = {"nome": d.get("Name", ident), "tipos": {t for t in d.get("MimeType", "").split(";") if t},
                               "existe": d.get("Hidden", "false").lower() != "true" and bool(d.get("Exec"))}
    return apps


def _associados(tipo: str) -> set[str]:
    """Os que o dono ou o sistema já ligaram ao tipo nas listas mimeapps.list, mesmo sem o programa declarar."""
    listas = [os.path.join(pasta_config(), "mimeapps.list"), "/etc/xdg/mimeapps.list",
              *(os.path.join(p, "applications", "mimeapps.list") for p in pastas_de_dados())]
    return {app for caminho in listas for grupo in ("Default Applications", "Added Associations")
            for v in valores(caminho, [grupo], tipo) for app in v.split(";") if app}


def _padrao_de(ctx, tipo: str) -> str | None:
    r = ctx.rodar(["xdg-mime", "query", "default", tipo], timeout=15)
    if r.ausente:
        raise ErroFerramenta("falta o xdg-mime (pacote xdg-utils)")
    return r.out.strip() or None


@ferramenta("arquivo_padrao", "Aplicativo padrão de um tipo",
            "Que programa abre um tipo de arquivo. Sem aplicativo, só mostra o de agora e quem mais abre. Com aplicativo, passa a "
            "abrir com ele (só para este usuário), se ele existe e declara o tipo. Volta com gros changes undo.", "sistema",
            {"tipo": texto("Extensão (.stl) ou tipo (model/stl).", TIPO, maximo=165),
             "aplicativo": texto("O .desktop do programa (org.kde.kate.desktop).", APLICATIVO, maximo=160),
             "simular": booleano("Só confere e diz o que mudaria."),
             "padrao": booleano("Esquecer a escolha do usuário e voltar ao padrão do sistema.")},
            ["tipo"], timeout=40, idempotente=True, so_usuario=True)
def arquivo_padrao(a, ctx):
    tipo = a["tipo"] if "/" in a["tipo"] else _tipo_da_extensao(a["tipo"].lstrip("."))
    antes, apps, aceitos, associados = _padrao_de(ctx, tipo), _aplicativos(), _tipo_e_pais(tipo), _associados(tipo)
    abrem = sorted(i for i, d in apps.items() if d["existe"] and (d["tipos"] & aceitos or i in associados))
    r = {"tipo": tipo, "anterior": antes}
    if "aplicativo" not in a and not a["padrao"]:
        return {**r, "atual": antes, "abrem": abrem[:30], "resumo": f"{tipo}: {antes or 'nenhum'}"}
    if "aplicativo" in a and a["padrao"]:
        raise ErroFerramenta("diga o aplicativo ou padrao=true, um dos dois")
    lista_do_usuario = os.path.join(pasta_config(), "mimeapps.list")
    escrita_permitida(lista_do_usuario)
    do_usuario = no_arquivo(lista_do_usuario, ["Default Applications"], tipo)
    volta = {"tipo": tipo, "aplicativo": antes} if do_usuario and antes else {"tipo": tipo, "padrao": True}
    if a["padrao"]:
        if a["simular"] or not do_usuario:
            return {**r, "resumo": f"{tipo}: " + ("voltaria ao padrão do sistema" if do_usuario else "já é o padrão do sistema")}
        guardar(ctx, volta)
        ctx.antes_de_mudar(f"tira {tipo} de {lista_do_usuario}")
        tirar_linha(lista_do_usuario, ["Default Applications"], tipo)
        agora = _padrao_de(ctx, tipo)
        return {**r, "atual": agora, "resumo": f"{tipo}: {antes} -> {agora} (padrão do sistema)"}
    app = a["aplicativo"].removesuffix(".desktop") + ".desktop"
    if not apps.get(app, {}).get("existe"):
        raise ErroFerramenta(f"não há programa instalado com o nome {app}. Abrem {tipo}: {', '.join(abrem[:15]) or 'nenhum'}")
    if app not in abrem:
        raise ErroFerramenta(f"{app} não declara que abre {tipo}. Abrem: {', '.join(abrem[:15]) or 'nenhum'}. Se for esse mesmo, "
                             "o dono escolhe no Dolphin: botão direito, Propriedades, Alterar")
    r.update(atual=app, nome=apps[app]["nome"])
    if a["simular"] or antes == app:
        return {**r, "atual": antes, "resumo": f"{tipo}: " + ("já é " + app if antes == app else f"passaria de {antes} para {app}")}
    guardar(ctx, volta)
    s = ctx.mudar(["xdg-mime", "default", app, tipo], timeout=20)
    if not s.ok or _padrao_de(ctx, tipo) != app:
        raise ErroFerramenta(f"o xdg-mime não trocou o programa padrão: {s.resumo_erro(2)}")
    return {**r, "resumo": f"{tipo}: {antes or 'nenhum'} -> {app}"}


# ---------------------------------------------------------------- monitores

CONFIRMAR_S = 15
GUARDA_S = CONFIRMAR_S + 10         # o systemd volta a tela mesmo se este servidor morrer com a pergunta aberta
GUARDA = "gros-tela-volta"
ROTACAO = {"normal": 1, "esquerda": 2, "invertida": 4, "direita": 8}
ROTACAO_CLI = {"normal": "normal", "esquerda": "left", "invertida": "inverted", "direita": "right"}


def _saidas(ctx) -> dict[str, dict]:
    r = ctx.rodar(["kscreen-doctor", "--json"], timeout=15)
    try:
        saidas = json.loads(r.out[r.out.index("{"):])["outputs"] if r.ok else None
    except (ValueError, KeyError):
        saidas = None
    if not saidas:
        raise ErroFerramenta(f"não consegui ler os monitores: {r.resumo_erro(1)}")
    return {s["name"]: s for s in saidas if s.get("connected")}


def _nome_modo(m: dict) -> str:
    hz = f"{m['refreshRate']:.2f}".rstrip("0").rstrip(".")
    return f"{m['size']['width']}x{m['size']['height']}@{hz}"


def _modo_atual(s: dict) -> dict | None:
    return next((m for m in s["modes"] if m["id"] == s.get("currentModeId")), None)


def _resumo_saida(s: dict) -> dict:
    atual = _modo_atual(s)
    return {"saida": s["name"], "ligada": s["enabled"], "modo": _nome_modo(atual) if atual else None,
            "escala_pct": round(s.get("scale", 1) * 100), "posicao": f"{s['pos']['x']},{s['pos']['y']}",
            "rotacao": next((n for n, v in ROTACAO.items() if v == s.get("rotation")), "outra"), "principal": s.get("priority") == 1,
            "modos": list(dict.fromkeys(_nome_modo(m) for m in s["modes"]))[:40]}


def _achar_modo(s: dict, pedido: str) -> dict:
    tamanho, _, hz = pedido.partition("@")
    do_tamanho = [m for m in s["modes"] if f"{m['size']['width']}x{m['size']['height']}" == tamanho]
    alvo = float(hz) if hz else (_modo_atual(s) or {}).get("refreshRate", 60)
    melhor = min(do_tamanho, key=lambda m: abs(m["refreshRate"] - alvo), default=None)
    if melhor is None or hz and abs(melhor["refreshRate"] - alvo) > 0.5:
        raise ErroFerramenta(f"{s['name']} não anuncia o modo {pedido}. Modos: {', '.join(_resumo_saida(s)['modos'])}")
    return melhor


def _como_esta(saidas: dict) -> list[str]:
    """Os argumentos do kscreen-doctor que põem todos os monitores como estão agora."""
    args = []
    for nome, s in saidas.items():
        o = f"output.{nome}."
        if not s["enabled"]:
            args.append(o + "disable")
            continue
        rot = next((ROTACAO_CLI[n] for n, v in ROTACAO.items() if v == s.get("rotation")), None)
        args += [o + "enable", *([f"{o}mode.{s['currentModeId']}"] if s.get("currentModeId") else []),
                 f"{o}position.{s['pos']['x']},{s['pos']['y']}", f"{o}scale.{s.get('scale', 1):g}",
                 *([f"{o}rotation.{rot}"] if rot else []), *([f"{o}priority.{s['priority']}"] if s.get("priority") else [])]
    return args


def _parar_guarda() -> bool:
    return executar.rodar(["systemctl", "--user", "stop", GUARDA + ".timer"], timeout=10, poupar=True).ok


def _armar_guarda(volta: list[str]) -> None:
    _parar_guarda()                                      # sobra de uma vez anterior tomaria o nome
    ambiente = [f"--setenv={k}" for k in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR", "XDG_CURRENT_DESKTOP", "KDE_SESSION_VERSION",
                                         "KDE_FULL_SESSION", "XDG_SESSION_TYPE") if os.environ.get(k)]
    r = executar.rodar(["systemd-run", "--user", "--collect", "--quiet", f"--unit={GUARDA}", f"--on-active={GUARDA_S}",
                        "--timer-property=AccuracySec=500ms", "--description=GROS: volta a tela que ninguém confirmou", *ambiente,
                        "--", executar.achar("kscreen-doctor") or "kscreen-doctor", *volta], timeout=10, poupar=True)
    if not r.ok:
        raise ErroFerramenta(f"não consegui armar a volta automática da tela, então não mudei nada: {r.resumo_erro(1)}")


@ferramenta("tela_configurar", "Configurar monitores",
            "Sem argumentos, lista os monitores com os modos que cada um aceita. Com saida, muda resolução, escala, posição, rotação, "
            "liga ou desliga. O dono tem 15 s para clicar em Confirmar; sem isso a tela volta sozinha ao que era. Nunca desliga o "
            "último monitor.", "sistema",
            {"saida": texto("Nome do monitor (HDMI-A-1).", r"^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$", maximo=41),
             "estado": texto("Ligar ou desligar.", enum=["ligada", "desligada"]),
             "modo": texto("Resolução e, se quiser, frequência: 1920x1080 ou 1920x1080@60.", r"^\d{3,5}x\d{3,5}(@\d{1,3}(\.\d{1,3})?)?$", maximo=20),
             "escala_pct": inteiro("Escala em %: 100, 125, 150.", 50, 300),
             "posicao": texto("Canto de cima, à esquerda, na área total: 1920,0.", r"^\d{1,5},\d{1,5}$", maximo=11),
             "rotacao": texto("Rotação.", enum=list(ROTACAO)),
             "principal": booleano("Tornar o monitor principal (peça sozinho, sem outra mudança).")}, timeout=60, so_usuario=True)
def tela_configurar(a, ctx):
    exigir_sessao("não dá para configurar monitores")
    saidas = _saidas(ctx)
    pedidos = [k for k in ("estado", "modo", "escala_pct", "posicao", "rotacao") if k in a] + (["principal"] if a["principal"] else [])
    if not pedidos:
        return {"monitores": [_resumo_saida(s) for s in saidas.values()], "resumo": "lista de monitores"}
    sem_rotina("não mexo nos monitores")
    s = saidas.get(a.get("saida", ""))
    if s is None:
        raise ErroFerramenta(f"diga qual monitor em saida: {', '.join(saidas)}")
    nome, era = s["name"], _resumo_saida(s)
    o = f"output.{nome}."
    if a["principal"] and len(pedidos) > 1:
        raise ErroFerramenta("troque o monitor principal numa chamada só para isso")
    if a.get("estado") == "desligada":
        if len(pedidos) > 1:
            raise ErroFerramenta("para desligar, não peça outra mudança junto")
        if not any(x["enabled"] for n, x in saidas.items() if n != nome):
            raise ErroFerramenta(f"{nome} é o único monitor ligado: não desligo a última tela")
        novo = [o + "disable"]
    else:
        if not s["enabled"] and a.get("estado") != "ligada":
            raise ErroFerramenta(f"{nome} está desligado: peça estado=ligada junto")
        novo = [o + "enable"] if a.get("estado") else []
        if "modo" in a:
            novo.append(f"{o}mode.{_achar_modo(s, a['modo'])['id']}")
        if "posicao" in a:
            novo.append(f"{o}position.{a['posicao']}")
        if "escala_pct" in a:
            novo.append(f"{o}scale.{a['escala_pct'] / 100:g}")
        if "rotacao" in a:
            novo.append(f"{o}rotation.{ROTACAO_CLI[a['rotacao']]}")
        if a["principal"]:
            novo.append(o + "priority.1")
    if a["principal"]:
        antiga = next((n for n, x in saidas.items() if x["enabled"] and x.get("priority") == 1), nome)
        anterior = {"saida": antiga, "principal": True}
    elif not s["enabled"]:
        anterior = {"saida": nome, "estado": "desligada"}
    else:
        anterior = {"saida": nome, "estado": "ligada",
                    **{k: era[k] for k in ("modo", "escala_pct", "posicao", "rotacao") if era[k] and era[k] != "outra"}}
    guardar(ctx, anterior)
    volta = _como_esta(saidas)
    _armar_guarda(volta)
    r = ctx.mudar(["kscreen-doctor", *novo], timeout=15)
    sim, porque = False, r.resumo_erro(1)
    if r.ok:
        muda = "\n".join(x.removeprefix("output.") for x in novo)
        sim, porque = confirmar.perguntar("Manter a tela assim?", f"{muda}\n\nSem o seu clique em {CONFIRMAR_S} segundos, ela volta "
                                          "sozinha ao que era.", CONFIRMAR_S)
        auditoria.journal("tela_configurar", {True: "confirmado", False: "negado pelo dono"}.get(sim, "sem resposta"),
                          classe=ctx.classe, alvo=ctx.alvo, erro=porque or None)
    if not sim:
        # direto no executar: a tela volta mesmo que o dono tenha acabado de acionar a parada de emergência
        v = executar.rodar(["kscreen-doctor", *volta], timeout=15, poupar=True)
        if v.ok:
            _parar_guarda()
        raise ErroFerramenta(("a tela voltou ao que era: " if v.ok else f"a tela volta ao que era em {GUARDA_S - CONFIRMAR_S} s: ")
                             + (porque or "o dono disse não; não insista"))
    if not _parar_guarda():
        raise ErroFerramenta("o dono confirmou, mas não consegui cancelar a volta automática: a tela vai voltar ao que era")
    return {"monitores": [{k: v for k, v in _resumo_saida(x).items() if k != "modos"} for x in _saidas(ctx).values()],
            "resumo": f"{nome}: " + ", ".join(x.removeprefix(o) for x in novo)}
