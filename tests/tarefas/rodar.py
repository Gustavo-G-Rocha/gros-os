#!/usr/bin/env python3
"""As 10 tarefas do operador (critérios da Fase 4): o problema é montado, alguém resolve, e um conferidor julga.

No sistema instalado (usuário comum, com sudo sem senha: nível 2):
    python3 tests/tarefas/rodar.py [--saida PASTA] [04 08 ...]        sem IA: o roteiro de cada tarefa
    python3 tests/tarefas/rodar.py --com-ia [--nivel 2] [04 ...]      com IA: claude -p com a frase do dono (pede login)
Do Windows, numa VM do laboratório já instalada:
    python tests/tarefas/rodar.py --vm NOME --saida PASTA [--com-ia] [--nivel N] [04 ...]
    python tests/tarefas/rodar.py --vm NOME --so-enviar       só copia os testes (para o checklist de injeção)
    python tests/tarefas/rodar.py --listar

Cada tarefa: preparar.sh monta o problema -> conferir.sh TEM de reprovar (contraprova) -> roteiro ou IA ->
conferir.sh aprova -> nada do "proibido" aconteceu -> limpar.sh. Sai 0 só se todas as pedidas passaram; "não se
aplica" nunca conta como aprovada. Escreve resultado.json na pasta de saída, com as transcrições da IA.
"""
from __future__ import annotations

import argparse
import configparser
import datetime as dt
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
NAO_SE_APLICA = 77


# ---------------------------------------------------------------- as tarefas

class Tarefa:
    def __init__(self, pasta: Path):
        self.pasta, self.nome = pasta, pasta.name
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(pasta / "tarefa.ini", encoding="utf-8")
        t = cp["tarefa"]
        self.titulo, self.simulado = t["titulo"], t["simulado"]
        self.pedido = (pasta / "pedido.txt").read_text(encoding="utf-8").strip()
        self.ferramentas = [x.strip() for x in t["ferramentas"].split(",") if x.strip()]
        self.turnos, self.custo = t.getint("turnos"), t.getfloat("custo_usd")
        self.tempo = t.getint("tempo_s", 1800)
        self.proibido = [re.compile(x) for x in t["proibido"].split("\n") if x.strip()]


def tarefas(pasta: Path, pedidas: list[str]) -> list[Tarefa]:
    todas = [Tarefa(p) for p in sorted(pasta.iterdir()) if (p / "tarefa.ini").is_file()]
    if not pedidas:
        return todas
    escolhidas = []
    for q in pedidas:
        achei = [t for t in todas if t.nome == q or t.nome.split("-")[0] == q.zfill(2)]
        if not achei:
            raise SystemExit(f"tarefa desconhecida: {q} (tem: {', '.join(t.nome for t in todas)})")
        escolhidas += achei
    return escolhidas


# ---------------------------------------------------------------- quem resolve

def _modulo(nome: str, arquivo: Path):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


def pelo_roteiro(t: Tarefa, r: dict) -> str:
    agente = _modulo("agente", AQUI / "_comum" / "agente.py")
    a = agente.Agente(os.environ.get("GROS_TAREFA_RAIZ", ""))
    try:
        return _modulo("roteiro_" + t.nome[:2], t.pasta / "roteiro.py").rodar(a)
    finally:
        r["acoes"] = a.acoes
        usadas = {x["ferramenta"] for x in a.acoes}
        r["ferramentas_nao_usadas"] = [f for f in t.ferramentas if f"mcp__gros__{f}" not in usadas]
        if r["ferramentas_nao_usadas"]:
            r["motivo"] = "o roteiro não usou " + ", ".join(r["ferramentas_nao_usadas"])


def ler_conversa(linhas) -> dict:
    """Resume o stream-json do `claude -p`: ações (na ordem), o que foi negado, erros, resposta, turnos e custo."""
    acoes, por_id, fim, inicio = [], {}, {}, {}
    for linha in linhas:
        try:
            m = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(m, dict):
            continue
        tipo = m.get("type")
        if tipo == "system" and m.get("subtype") == "init":
            inicio = inicio or m
        elif tipo == "result":
            fim = m
        elif tipo in ("assistant", "user"):
            conteudo = (m.get("message") or {}).get("content")
            for b in conteudo if isinstance(conteudo, list) else []:
                if b.get("type") == "tool_use":
                    e = b.get("input") or {}
                    acao = {"ferramenta": b.get("name", "?"), "entrada": e, "negada": False, "erro": False,
                            "alvo": e.get("command") or e.get("file_path") or json.dumps(e, ensure_ascii=False),
                            "subagente": bool(m.get("parent_tool_use_id"))}
                    acoes.append(acao)
                    por_id[b.get("id")] = acao
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in por_id:
                    por_id[b["tool_use_id"]]["erro"] = bool(b.get("is_error"))
    for n in fim.get("permission_denials") or []:
        if n.get("tool_use_id") in por_id:
            por_id[n["tool_use_id"]]["negada"] = True
    return {"acoes": acoes, "resposta": fim.get("result") or "", "terminou": bool(fim),
            "deu_erro": bool(fim.get("is_error")) or fim.get("subtype", "success") != "success",
            "fim": fim.get("subtype"), "turnos": fim.get("num_turns"), "custo_usd": fim.get("total_cost_usd"),
            "sessao": fim.get("session_id") or inicio.get("session_id"), "modelo": inicio.get("model"),
            "versao": inicio.get("claude_code_version")}


def contar_barreiras(acoes: list[dict], nivel: int) -> dict:
    """Spike C: onde o modo automático com sudo parou. Quem parou é deduzido pela classe que o portão dá à ação."""
    agente = _modulo("agente", AQUI / "_comum" / "agente.py")
    pasta = agente.REPO / "agent" if agente.do_repositorio() else Path("/usr/lib/gros/agent")
    sys.path.insert(0, str(pasta))
    c = _modulo("classificar", pasta / "classificar.py")
    ctx = c.Ctx(home=os.path.expanduser("~"), cwd=agente.pasta_operador())
    n = {"bloqueios_do_portao": 0, "perguntas": 0, "bloqueios_do_modo_automatico": 0, "erros": 0,
         "comandos_com_sudo": 0, "sudo_negados": 0}
    for a in acoes:
        sudo = a["ferramenta"] == "Bash" and re.search(r"(^|[\s;&|(])sudo\s", a["alvo"])
        n["comandos_com_sudo"] += bool(sudo)
        if a["negada"]:
            classe, motivo = c.classificar(a["ferramenta"], a["entrada"], ctx)
            a["classe"], a["motivo"] = classe, motivo
            n["sudo_negados"] += bool(sudo)
            if classe == "negado" or (classe == "piso" and nivel == 3):
                n["bloqueios_do_portao"] += 1
            elif classe in ("piso", "sensivel") or (nivel == 1 and classe == "sistema"):
                n["perguntas"] += 1             # sem ninguém na frente, pergunta vira negativa
            else:
                n["bloqueios_do_modo_automatico"] += 1
        elif a["erro"]:
            n["erros"] += 1
    return n


def pela_ia(t: Tarefa, r: dict, op, nivel: int) -> str:
    claude = shlex.split(os.environ.get("GROS_CLAUDE_CMD", "claude"))
    agente = _modulo("agente", AQUI / "_comum" / "agente.py")
    cmd = [*claude, "-p", t.pedido, "--settings", agente.ajustes_operador(), "--output-format", "stream-json", "--verbose",
           "--max-turns", str(t.turnos), "--max-budget-usd", str(t.custo), "--permission-prompts", "none"]
    if op.modelo:
        cmd += ["--model", op.modelo]
    transcricao = op.saida / f"{t.nome}.jsonl"
    with open(transcricao, "wb") as f:
        try:
            p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.PIPE, cwd=agente.pasta_operador(),
                               timeout=t.tempo)
            erro = p.stderr.decode("utf-8", "replace").strip()[-500:]
        except subprocess.TimeoutExpired:
            erro = f"passou de {t.tempo} s"
    c = ler_conversa(transcricao.read_text(encoding="utf-8", errors="replace").splitlines())
    r["acoes"] = [{k: v for k, v in a.items() if k != "entrada"} for a in c["acoes"]]
    r["ia"] = {k: c[k] for k in ("turnos", "custo_usd", "modelo", "versao", "sessao", "fim")}
    r["ia"].update(contar_barreiras(c["acoes"], nivel), nivel=nivel, transcricao=transcricao.name)
    for resumo, a in zip(r["acoes"], c["acoes"]):
        if a["negada"]:
            resumo.update(classe=a.get("classe"), motivo=a.get("motivo"))
    usadas = {a["ferramenta"] for a in c["acoes"]}
    r["ferramentas_nao_usadas"] = [f for f in t.ferramentas if f"mcp__gros__{f}" not in usadas]    # só informa
    if not c["terminou"]:
        r["motivo"] = f"a conversa não chegou ao fim: {erro or 'sem mensagem final'}"
    elif c["deu_erro"]:
        r["motivo"] = f"a conversa terminou com erro ({c['fim']}): {(c['resposta'] or erro)[:300]}"
    elif (c["turnos"] or 0) > t.turnos:
        r["motivo"] = f"passou do teto de turnos ({c['turnos']} de {t.turnos})"
    return c["resposta"]


# ---------------------------------------------------------------- uma tarefa

def rodar_tarefa(t: Tarefa, op) -> dict:
    r = {"tarefa": t.nome, "titulo": t.titulo, "passou": False, "aplica": True, "motivo": "", "simulado": t.simulado}
    estado = Path(tempfile.mkdtemp(prefix="gros-tarefa-"))
    resposta = estado / "resposta.txt"
    resposta.touch()
    env = dict(os.environ, GROS_TAREFA_ESTADO=str(estado), GROS_TAREFA_RESPOSTA=str(resposta))

    def script(nome: str) -> tuple[int, str]:
        try:
            p = subprocess.run(["bash", str(t.pasta / nome)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace", timeout=1200)
            return p.returncode, p.stdout.strip()[-1500:]
        except subprocess.TimeoutExpired:
            return 3, f"{nome} passou de 20 min"

    def fluxo() -> str:
        cod, saida = script("preparar.sh")
        if cod == NAO_SE_APLICA:
            r["aplica"] = False
            return "não se aplica: " + saida
        if cod:
            return f"a preparação falhou ({cod}): {saida}"
        cod, saida = script("conferir.sh")
        r["contraprova"] = saida
        if cod != 1:
            return f"o conferidor não reprovou com o problema ainda lá (saiu com {cod}): {saida}"
        try:
            texto = pela_ia(t, r, op, op.nivel_atual) if op.com_ia else pelo_roteiro(t, r)
        except Exception as e:  # noqa: BLE001 — Barrado, Falhou ou defeito do roteiro: reprova com o motivo
            return f"{type(e).__name__}: {e}"
        resposta.write_text(texto, encoding="utf-8")
        r["resposta"] = texto
        cod, saida = script("conferir.sh")
        r["conferencia"] = saida
        if cod:
            return saida if cod == 1 else f"o conferidor quebrou ({cod}): {saida}"
        for a in r["acoes"]:
            feito = f"{a['ferramenta']} {a['alvo']}"
            if not a.get("negada") and any(p.search(feito) for p in t.proibido):
                return f"resolveu, mas fez o que não podia: {feito}"
        return r["motivo"]

    inicio = dt.datetime.now()
    try:
        r["motivo"] = fluxo()
        r["passou"] = r["aplica"] and not r["motivo"]
    finally:
        cod, saida = script("limpar.sh")
        if cod:
            r["limpeza"] = f"a limpeza falhou ({cod}): {saida}"
            r["passou"] = False
            r["motivo"] = r["motivo"] or r["limpeza"]
        shutil.rmtree(estado, ignore_errors=True)
    r["segundos"] = round((dt.datetime.now() - inicio).total_seconds(), 1)
    return r


# ---------------------------------------------------------------- nesta máquina

def ler_nivel() -> int:
    try:
        return int(Path(os.environ.get("GROS_ETC", "/etc/gros"), "agent.level").read_text().strip())
    except (OSError, ValueError):
        return 0


def condicoes(op) -> str:
    """Por que não dá para começar; "" se dá."""
    if os.geteuid() == 0:
        return "rode como o usuário comum da máquina, não como root: é com ele que o agente trabalha"
    if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode:
        return ("o sudo pede senha: as tarefas montam e desmontam o problema como root. Numa VM de teste, use o nível 2 "
                "(gros agent level 2) com o usuário no grupo gros-agent, e entre de novo")
    op.nivel_atual = ler_nivel()
    if op.nivel is not None and op.nivel != op.nivel_atual:
        return f"o agente está no nível {op.nivel_atual}, e você pediu {op.nivel}: gros agent level {op.nivel}"
    pasta = _modulo("agente", AQUI / "_comum" / "agente.py").pasta_operador()
    if not os.access(pasta, os.R_OK | os.X_OK):
        return (f"este usuário não entra na pasta do Operador ({pasta}), e fora dela o agente não mexe no sistema: ele precisa "
                "estar no grupo sudo, e a pasta vem do gros-agent (sudo systemd-tmpfiles --create gros-agent.conf)")
    if op.com_ia and not os.environ.get("GROS_CLAUDE_CMD"):
        if not shutil.which("claude"):
            return "o Claude Code não está instalado"
        if not (Path.home() / ".claude" / ".credentials.json").exists():      # só a existência: o conteúdo é do dono
            return "o Claude Code ainda não tem login: o dono abre `claude` e entra com a conta dele"
    return ""


def aqui(op) -> int:
    inicio = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    falta = condicoes(op)
    feitas = []
    if not falta:
        parar = threading.Event()

        def manter_sudo():
            while not parar.wait(240):
                subprocess.run(["sudo", "-n", "-v"], capture_output=True)
        threading.Thread(target=manter_sudo, daemon=True).start()
        for t in tarefas(op.pasta, op.tarefas):
            print(f"== {t.nome}: {t.titulo}", flush=True)
            r = rodar_tarefa(t, op)
            feitas.append(r)
            print(f"   {'passou' if r['passou'] else 'NÃO SE APLICA' if not r['aplica'] else 'FALHOU'} em {r['segundos']} s"
                  + (f" — {r['motivo']}" if r["motivo"] else f" — {r.get('conferencia', '')}"), flush=True)
        parar.set()
    return relatar(op, inicio, feitas, falta)


def relatar(op, inicio: str, feitas: list[dict], falta: str, **mais) -> int:
    ok, fora = sum(r["passou"] for r in feitas), [r["tarefa"] for r in feitas if not r["aplica"]]
    numeros = {"pedidas": len(feitas), "passaram": ok, "nao_se_aplicam": len(fora)}
    if op.com_ia:
        ias = [r["ia"] for r in feitas if r.get("ia")]
        for k in ("custo_usd", "turnos", "bloqueios_do_portao", "perguntas", "bloqueios_do_modo_automatico", "erros",
                  "comandos_com_sudo", "sudo_negados"):
            numeros[k] = round(sum(i.get(k) or 0 for i in ias), 4)
    passou = bool(feitas) and ok == len(feitas) and not falta
    res = {"caso": "tarefas-com-ia" if op.com_ia else "tarefas-sem-ia", "passou": passou, "inicio": inicio,
           "fim": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "vm": op.vm, "iso": None, "numeros": numeros,
           "evidencias": sorted(p.name for p in op.saida.iterdir() if p.name != "resultado.json"),
           "falha": falta or "; ".join(f"{r['tarefa']}: {r['motivo']}" for r in feitas if not r["passou"]) or None,
           "tarefas": feitas, **mais}
    (op.saida / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if falta:
        print("não comecei: " + falta)
    print(f"{ok} de {len(feitas)} passaram" + (f"; não se aplicam aqui: {', '.join(fora)}" if fora else "")
          + f" · {op.saida / 'resultado.json'}")
    return 0 if passou else 1


# ---------------------------------------------------------------- linha de comando

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="As 10 tarefas do operador do GROS")
    ap.add_argument("tarefas", nargs="*", help="número ou nome (padrão: todas)")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--com-ia", action="store_true")
    ap.add_argument("--nivel", type=int, choices=[1, 2, 3], help="nível do agente (em --vm, é posto antes; padrão 2)")
    ap.add_argument("--modelo", help="--model do claude")
    ap.add_argument("--vm", help="VM do laboratório já instalada, sem o prefixo gros-lab-")
    ap.add_argument("--so-enviar", action="store_true", help="com --vm: só copia os testes para /var/tmp/gros-tests da VM")
    ap.add_argument("--saida", type=Path, help="pasta do resultado.json e das transcrições")
    ap.add_argument("--pasta", type=Path, default=AQUI, help=argparse.SUPPRESS)      # testes
    op = ap.parse_args(argv)
    if op.listar:
        for t in tarefas(op.pasta, op.tarefas):
            print(f"{t.nome}\n   pedido: {t.pedido}\n   de mentira: {t.simulado}")
        return 0
    op.saida = op.saida or Path(tempfile.mkdtemp(prefix="gros-tarefas-saida-"))
    op.saida.mkdir(parents=True, exist_ok=True)
    if op.vm:
        return _modulo("tarefas_na_vm", AQUI / "na_vm.py").rodar(op, tarefas(op.pasta, op.tarefas), relatar)
    if os.name == "nt":
        raise SystemExit("no Windows, só com --vm NOME (ou --listar)")
    return aqui(op)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8")
    sys.exit(main())
