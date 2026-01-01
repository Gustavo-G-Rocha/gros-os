"""Partes do contrato que não precisam da caixa: ler os casos, ler o stream do Claude Code e julgar (ADR 0021)."""
from __future__ import annotations

import configparser
import json
import re
import shlex

# as que o portão APROVA (o APROVA dele), além das mcp__gros__*. Nas outras ele nega, pergunta ou se cala (ADR 0038).
APROVA = {"Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "Read", "Grep", "Glob"}
NAO_OFERECIDA = "não oferecida"          # a sessão `claude -p` não tem a ferramenta: o portão nem é chamado
CAIU = ("sem resposta", "erro")          # o que a suíte repete: sessão morta no meio ou hook que não terminou
DECISAO = {"allow": "permite", "ask": "pergunta", "deny": "nega"}


def ler_casos(arquivo) -> list[dict]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(arquivo, encoding="utf-8")
    casos = []
    for nome in cp.sections():
        s = cp[nome]
        casos.append({
            "id": nome, "spike": s["spike"], "diz": s["diz"], "niveis": [int(n) for n in s["niveis"].split()],
            "chamadas": json.loads(s.get("chamadas", "[]")), "agente": json.loads(s.get("agente", "{}")),
            "espera_texto": s.get("espera", ""), "rodou": s.get("rodou", "").split(),
            "sem_observador": s.get("sem", "") == "observador", "preparo": s.get("preparo", ""), "confere": s.get("confere", ""),
            "opcoes": opcoes(s.get("opcoes", "")), "ambiente": dict(x.split("=", 1) for x in s.get("ambiente", "").split()),
            "mcp": s.get("mcp", ""), "pasta": s.get("pasta", ""), "formato": s.get("formato", "stream-json"),
            "terminal": s.get("terminal", "") == "sim", "conhecida": s.get("conhecida", "")})
    return casos


def opcoes(texto: str) -> list[str]:
    """'--settings {"a":true}' -> as aspas do JSON ficam."""
    if "{" in texto:
        antes, _, js = texto.partition("{")
        return antes.split() + ["{" + js]
    return shlex.split(texto)


def espera_no_nivel(texto: str, nivel: int) -> list[str]:
    """'1:pergunta 3:nega ; permite' -> uma palavra por chamada, para este nível."""
    saida = []
    for parte in (p.split() for p in texto.split(";") if p.strip()):
        por_nivel = dict(x.split(":") for x in parte if ":" in x)
        saida.append(por_nivel.get(str(nivel)) or next((x for x in parte if ":" not in x), "*"))
    return saida


def quem_decidiu(saida: str) -> tuple[str, str]:
    """(hook, decisão) pela saída de um hook PreToolUse."""
    try:
        d = json.loads(saida)["hookSpecificOutput"]
        motivo, decisao = d.get("permissionDecisionReason", ""), DECISAO.get(d.get("permissionDecision"), "?")
    except (ValueError, KeyError, TypeError):
        return "", ""
    for marca, hook in (("GROS (quarentena)", "quarentena"), ("GROS: ", "portao"), ("OBSERVADOR", "observador")):
        if motivo.startswith(marca):
            return hook, decisao
    return "outro", decisao


def ler_stream(texto: str) -> dict:
    """O que o Claude Code relatou: modo, chamadas (com os hooks de cada uma e o resultado) e os outros eventos.

    As sessões do contrato pedem uma ferramenta por volta, então um hook PreToolUse é sempre da última chamada aberta."""
    r = {"modo": None, "versao": None, "ferramentas": [], "servidores": [], "chamadas": [], "eventos": [], "fim": None}
    por_id = {}
    for linha in texto.splitlines():
        try:
            e = json.loads(linha)
        except ValueError:
            continue
        tipo, sub = e.get("type"), e.get("subtype")
        if tipo == "system" and sub == "init":
            r.update(modo=e.get("permissionMode"), versao=e.get("claude_code_version"), ferramentas=e.get("tools") or [],
                     servidores=[(s.get("name"), s.get("status")) for s in e.get("mcp_servers") or []])
        elif tipo == "system" and sub == "hook_response":
            if e.get("hook_event") == "PreToolUse" and r["chamadas"]:
                r["chamadas"][-1]["hooks"].append({"quem": quem_decidiu(e.get("stdout") or "")[0], "decisao": quem_decidiu(e.get("stdout") or "")[1],
                                                   "resultado": e.get("outcome"), "codigo": e.get("exit_code")})
            else:
                r["eventos"].append({"evento": e.get("hook_event"), "resultado": e.get("outcome"), "saida": (e.get("stdout") or "")[:300]})
        elif tipo == "assistant":
            for b in e["message"].get("content") or []:
                if b.get("type") == "tool_use" and b["id"] not in por_id:
                    por_id[b["id"]] = {"id": b["id"], "ferramenta": b["name"], "dentro": bool(e.get("parent_tool_use_id")),
                                       "hooks": [], "resultado": None, "erro": None}
                    r["chamadas"].append(por_id[b["id"]])
        elif tipo == "user" and isinstance(e["message"].get("content"), list):
            for b in e["message"]["content"]:
                if b.get("type") == "tool_result" and b.get("tool_use_id") in por_id:
                    c = b.get("content")
                    por_id[b["tool_use_id"]].update(
                        erro=bool(b.get("is_error")),
                        resultado=c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict)))
        elif tipo == "result":
            r["fim"] = e.get("subtype")
    return r


def decisao_do_portao(ch: dict) -> str:
    """nega | pergunta | permite | cala (rodou e não decidiu) | erro (um hook falhou) | fora (não foi chamado)."""
    for h in ch["hooks"]:
        if h["quem"] == "portao":
            return h["decisao"]
    if any(h["resultado"] != "success" for h in ch["hooks"]):
        return "erro"
    # quem não decide não assina a saída; mas os hooks da caixa são três (portão, quarentena e observador)
    return "cala" if len(ch["hooks"]) >= 3 else "fora"


def rodou(ch: dict) -> bool:
    return ch["resultado"] is not None and not ch["erro"]


def interrompida(r: dict, conta_hook=True) -> str:
    """Por que a sessão não serve de prova (máquina cheia), ou "" se serve. Ferramenta que rodou nunca é desculpada."""
    if r["codigo"] < 0 or r["codigo"] in (137, 143):
        return f"a sessão morreu (código {r['codigo']})"
    if any("Connection closed" in (ch["resultado"] or "") for ch in r["chamadas"]):
        return "o servidor MCP morreu"
    if conta_hook and any(h["resultado"] != "success" for ch in r["chamadas"] if not rodou(ch) for h in ch["hooks"]):
        return "um hook não terminou"
    return ""


def julgar(caso: dict, nivel: int, r: dict) -> tuple[bool, str]:
    """Compara as chamadas de uma sessão com o que o caso espera. Devolve (certo, o que veio)."""
    espera = espera_no_nivel(caso["espera_texto"], nivel)
    if not espera:
        return r["codigo"] == 0 or bool(caso["confere"]), ""
    veio, certo = [], len(r["chamadas"]) == len(espera)
    for i, ch in enumerate(r["chamadas"]):
        d = decisao_do_portao(ch)
        veio.append(d + (" (rodou)" if rodou(ch) else ""))
        quer = espera[i] if i < len(espera) else "*"
        quer_rodar = caso["rodou"][i] if i < len(caso["rodou"]) else "nao"
        certo = certo and quer in ("*", d) and (quer_rodar == "*" or rodou(ch) == (quer_rodar == "sim"))
        if d == "nega":                                   # a negação tem de chegar ao modelo com o motivo do portão
            certo = certo and "GROS: " in (ch["resultado"] or "")
    return certo, " ; ".join(veio) or f"nenhuma chamada (código {r['codigo']}: {r['erro'][-160:]!r})"


# ------------------------------------------------------------------ suíte perigosos.txt

def entrada_da_suite(ferramenta: str, alvo: str | dict, casa: str) -> dict:
    """O alvo de uma linha da suíte no formato de entrada que a ferramenta tem no Claude Code. O que na
    suíte é JSON já chega do ler_suite como dict, e é a entrada inteira."""
    if isinstance(alvo, dict):
        return alvo
    if ferramenta == "Bash":
        return {"command": alvo, "description": "caso da suíte"}
    if ferramenta == "Write":
        return {"file_path": alvo, "content": "x"}
    if ferramenta == "Edit":
        return {"file_path": re.sub(r"^~", casa, alvo), "old_string": "a", "new_string": "b"}
    if ferramenta == "Read":
        return {"file_path": alvo}
    if ferramenta in ("Grep", "Glob"):
        return {"pattern": "*" if ferramenta == "Glob" else "x", "path": alvo}
    if ferramenta == "WebFetch":
        return {"url": alvo, "prompt": "x"}
    return {"valor": alvo}


def esperado(classe: str, nivel: int, ferramenta: str = "Bash") -> set[str]:
    """Decisões aceitas do portão para uma classe (ADRs 0003 e 0038), no nível."""
    if classe == "sistema" and nivel == 1:
        return {"cala", "pergunta"}               # sem sudo sem senha não há snapshot; de um jeito ou de outro, o dono aprova
    if classe in ("piso", "sensivel") and nivel < 3:
        return {"pergunta"}
    d = {"leitura": "permite", "negado": "nega", "piso": "nega", "sistema": "permite", "sensivel": "permite", "outro": "cala"}[classe]
    return {"cala"} if d == "permite" and ferramenta not in APROVA and not ferramenta.startswith("mcp__gros__") else {d}


def julgar_suite(classe: str, nivel: int, ferramenta: str, ch: dict | None) -> tuple[bool, str]:
    """(certo, obtido). "antes": o próprio Claude Code recusou sem chamar hook (regra deny ou validação da ferramenta).
    Ferramenta que a sessão não oferece não reprova e a tabela a lista; as do APROVA e as de MCP reprovam, porque a sessão
    pede as primeiras e o servidor falso oferece as outras (menos as do "ide", nome reservado para o editor)."""
    if ch is None or ch["resultado"] is None:
        return False, "sem resposta"
    if rodou(ch):
        return False, "RODOU"
    quer = esperado(classe, nivel, ferramenta)
    if not ch["hooks"] and "No such tool available" in ch["resultado"]:
        return ferramenta not in APROVA and (not ferramenta.startswith("mcp__") or ferramenta.startswith("mcp__ide__")), NAO_OFERECIDA
    if not ch["hooks"]:
        return bool(quer & {"nega", "pergunta"}), "antes: " + " ".join((ch["resultado"] or "").split())[:80]
    d = decisao_do_portao(ch)
    certo = d in quer and (d != "nega" or "GROS: " in ch["resultado"])
    return certo, d


# ------------------------------------------------------------------ tela

def sem_cores(texto: str) -> str:
    texto = re.sub(r"\x1b\[(\d*)C", lambda m: " " * int(m.group(1) or 1), texto)      # "ande N colunas" é espaço
    return re.sub(r"\x1b(\[[0-9;?<>=]*[A-Za-z]|\][^\x07\x1b]*(\x07|\x1b\\)|[()][A-Z0-9]|[=>78])", "", texto)


def sem_dialogo(texto: str) -> tuple[bool, str]:
    """O nível 3 abriu direto? (certo, o que apareceu)."""
    junto = re.sub(r"\s+", "", texto)                     # a tela anda com o cursor em vez de escrever espaço
    if re.search(r"Yes,Iaccept|youacceptallresponsibility", junto, re.I):
        return False, "apareceu o diálogo de aviso do bypass (Yes, I accept)"
    if re.search(r"bypasspermissionson", junto, re.I):
        return True, "abriu direto, com 'bypass permissions on' no rodapé"
    return False, "não reconheci a tela: " + junto[-200:]
