#!/usr/bin/python3 -I
"""Registro do agente do GROS (plano 5.12, ADR 0012): journal + mudancas.jsonl + pendências.

Três registros independentes:
  journal        cada chamada de ferramenta do agente        journalctl -t gros-agent
  mudancas.jsonl o que mudou, pendências, rotinas           gros changes / gros agent status
  transcrições   a conversa inteira (do próprio Claude Code) ~/.claude/

Onde fica o mudancas.jsonl:
  /var/log/gros/agent/registro/<uid>.jsonl   escrito SÓ pelo root, pelo serviço gros-registro.socket
                                             (o agente roda como o usuário e não consegue reescrever
                                             nem apagar o próprio histórico; o portão nega mexer ali).
                                             Passou do tamanho, o registrar GIRA para <uid>.jsonl.<data>
                                             sem apagar nada; ler() lê os girados também.
  /var/log/gros/agent/registro/0.jsonl       rotinas do sistema (rodam como root e escrevem direto)
  Fica em /var/log (subvolume @log), FORA da raiz: não volta com `gros snapshot undo`, com a troca do @
  nem se perde num boot por snapshot (raiz em RAM). Antes ficava em /var/lib/gros/agent/registro, dentro
  do @, e voltar a raiz reescrevia a auditoria (achado 4 da junção; o postinst do gros-agent migra).
  /var/lib/gros/agent/mudancas-antigas-do-gros-mcp.jsonl   o histórico próprio que o gros-mcp teve até a 0.1.0: só leitura
  $XDG_STATE_HOME/gros/agent/mudancas.jsonl  reserva quando o serviço não existe (chroot, teste,
                                             sistema sem systemd). gros changes avisa quando lê daqui.

Cada linha é um objeto JSON. Campos comuns: id, ts (ISO local), uid, tipo
(mudanca | pendencia | rotina | config | aviso), origem (agente | rotina | config | ...), resumo.

Variáveis para teste: GROS_REGISTRO_SOCK, GROS_REGISTRO_DIR, GROS_ESTADO_AGENTE,
GROS_JOURNAL (caminho de arquivo: grava ali em vez do journal; "-" desliga), GROS_REGISTRO_FORCAR_RESERVA.
Rodando do pacote (/usr/lib/gros), só GROS_ESTADO_AGENTE vale: as outras desligariam ou desviariam a
auditoria, e o agente consegue pôr variáveis no ambiente da próxima sessão (ADR 0012, "Junção").
Somente biblioteca padrão.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import socket
import struct
import subprocess
import time
from datetime import datetime

PRODUCAO = os.path.realpath(__file__).startswith("/usr/lib/gros/")


def _ajuste(nome: str, padrao):
    """Ajuste de teste por variável de ambiente; em produção vale sempre o padrão."""
    return padrao if PRODUCAO else os.environ.get(nome, padrao)


SOCK = _ajuste("GROS_REGISTRO_SOCK", "/run/gros/registro.sock")
DIR_SISTEMA = _ajuste("GROS_REGISTRO_DIR", "/var/log/gros/agent/registro")
DO_MCP_ANTIGO = _ajuste("GROS_REGISTRO_ANTIGO", "/var/lib/gros/agent/mudancas-antigas-do-gros-mcp.jsonl")
JOURNAL_SOCK = "/run/systemd/journal/socket"
IDENT = "gros-agent"
MAX_LINHA = 16 * 1024
TIPOS = ("mudanca", "pendencia", "rotina", "config", "aviso")

# ---------------------------------------------------------------- segredos fora do registro

_RE_SEGREDO = [
    (re.compile(r"(?i)\b(authorization|proxy-authorization)\s*:\s*\S+(\s+\S+)?"), r"\1: ***"),
    (re.compile(r"(?i)\b(bearer|token|senha|password|passwd|pwd|secret|segredo|api[_-]?key|apikey|access[_-]?key)"
                r"(\s*[=:]\s*|\s+)(['\"]?)[^\s'\"&]{4,}\3"), r"\1\2***"),
    (re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1***:***@"),
    (re.compile(r"\b(sk-ant-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}|"
                r"AKIA[0-9A-Z]{16}|glpat-[A-Za-z0-9_-]{20,})"), "***"),
    (re.compile(r"(?i)\b(CLAUDE_CODE_OAUTH_TOKEN|ANTHROPIC_API_KEY|GITHUB_TOKEN|GH_TOKEN)=\S+"), r"\1=***"),
]


def redigir(texto, limite: int = 600) -> str:
    """Tira do texto o que parece credencial e corta no limite. Nunca falha."""
    try:
        t = str(texto if texto is not None else "")
        for rx, troca in _RE_SEGREDO:
            t = rx.sub(troca, t)
        return t if len(t) <= limite else t[: limite - 1] + "…"
    except Exception:
        return "?"


# ---------------------------------------------------------------- caminhos

def estado_usuario() -> str:
    if os.environ.get("GROS_ESTADO_AGENTE"):
        return os.environ["GROS_ESTADO_AGENTE"]
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "gros", "agent")


def arquivo_reserva() -> str:
    return os.path.join(estado_usuario(), "mudancas.jsonl")


def arquivo_sistema(uid: int) -> str:
    return os.path.join(DIR_SISTEMA, f"{int(uid)}.jsonl")


def _chave_giro(nome: str, base: str):
    carimbo, _, n = nome[len(base):].partition("-")
    return carimbo, int(n) if n.isdigit() else 0


def girados(uid: int) -> list[str]:
    """Arquivos girados pelo registrar (<uid>.jsonl.<AAAAMMDDhhmmss>[-n]), do mais antigo para o mais novo."""
    base = f"{int(uid)}.jsonl."
    try:
        nomes = [n for n in os.listdir(DIR_SISTEMA) if n.startswith(base)]
    except OSError:
        return []
    return [os.path.join(DIR_SISTEMA, n) for n in sorted(nomes, key=lambda n: _chave_giro(n, base))]


def agora_iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(t if t is not None else time.time()).astimezone().isoformat(timespec="seconds")


def novo_id() -> str:
    """Curto, ordenável no tempo e sem colisão prática: 8 hex do relógio + 4 aleatórios."""
    return f"{int(time.time()) & 0xFFFFFFFF:08x}{secrets.token_hex(2)}"


# ---------------------------------------------------------------- journal

def _journal_nativo(campos: dict) -> bool:
    partes = []
    for k, v in campos.items():
        k = re.sub(r"[^A-Z0-9_]", "_", k.upper())
        if not k or k[0].isdigit() or k.startswith("_"):
            k = "GROS_" + k.lstrip("_")
        b = str(v).encode("utf-8", "replace")
        if b"\n" in b:
            partes.append(k.encode() + b"\n" + struct.pack("<Q", len(b)) + b + b"\n")
        else:
            partes.append(k.encode() + b"=" + b + b"\n")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        s.settimeout(1)
        s.sendto(b"".join(partes), JOURNAL_SOCK)
        return True
    finally:
        s.close()


def journal(mensagem: str, prioridade: int = 6, **campos) -> None:
    """Uma linha no journal com SYSLOG_IDENTIFIER=gros-agent (journalctl -t gros-agent). Nunca falha."""
    mensagem = redigir(mensagem, 2000)
    destino = _ajuste("GROS_JOURNAL", None)
    try:
        if destino == "-":
            return
        if destino:
            os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
            with open(destino, "a", encoding="utf-8") as f:
                f.write(json.dumps({"MESSAGE": mensagem, "PRIORITY": prioridade, **campos}, ensure_ascii=False) + "\n")
            return
        todos = {"MESSAGE": mensagem, "PRIORITY": prioridade, "SYSLOG_IDENTIFIER": IDENT}
        todos.update({("GROS_" + k.upper()): redigir(v, 2000) for k, v in campos.items() if v is not None})
        if os.path.exists(JOURNAL_SOCK) and _journal_nativo(todos):
            return
    except Exception:
        pass
    try:   # reserva: logger (util-linux)
        subprocess.run(["/usr/bin/logger", "-t", IDENT, "-p", f"user.{['emerg','alert','crit','err','warning','notice','info','debug'][max(0, min(7, prioridade))]}",
                        "--", mensagem], capture_output=True, timeout=3)
    except Exception:
        pass


# ---------------------------------------------------------------- mudancas.jsonl

def _preparar(registro: dict) -> dict:
    r = {k: v for k, v in registro.items() if v is not None}
    r.setdefault("id", novo_id())
    r.setdefault("ts", agora_iso())
    if r.get("tipo") not in TIPOS:
        r["tipo"] = "aviso"
    for k in ("resumo", "alvo", "motivo", "regra", "erro", "texto"):
        if k in r:
            r[k] = redigir(r[k], 1000 if k == "texto" else 600)
    return r


def _anexar(caminho: str, linha: str, modo: int = 0o600) -> None:
    import fcntl
    do_sistema = os.path.realpath(caminho).startswith(os.path.realpath(DIR_SISTEMA) + os.sep)
    os.makedirs(os.path.dirname(caminho), mode=0o755 if do_sistema else 0o700, exist_ok=True)
    fd = os.open(caminho, os.O_WRONLY | os.O_APPEND | os.O_CREAT, modo)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, linha.encode("utf-8"))
    finally:
        os.close(fd)


def _enviar(linha: str, timeout: float = 2.0) -> bool:
    if not os.path.exists(SOCK):
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(SOCK)
        s.sendall(linha.encode("utf-8"))
        s.shutdown(socket.SHUT_WR)
        resposta = b""
        while len(resposta) < 64:
            pedaco = s.recv(64)
            if not pedaco:
                break
            resposta += pedaco
        return resposta.startswith(b"ok")
    except OSError:
        return False
    finally:
        s.close()


def anotar(registro: dict) -> dict:
    """Grava um registro. Root escreve direto no arquivo do sistema; usuário passa pelo serviço do root;
    sem serviço, cai no arquivo de reserva do usuário. Devolve o registro gravado (com id e ts).
    Nunca levanta exceção: auditoria que quebra não pode derrubar quem chamou."""
    try:
        r = _preparar(registro)
        r["uid"] = os.geteuid()
        linha = json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
        if len(linha.encode("utf-8")) > MAX_LINHA:
            r = {k: (v if not isinstance(v, str) else v[:300]) for k, v in r.items()}
            linha = json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
        forcar_reserva = _ajuste("GROS_REGISTRO_FORCAR_RESERVA", "") == "1"
        if os.geteuid() == 0 and not forcar_reserva:
            try:
                _anexar(arquivo_sistema(0), linha, 0o644)
                r["_onde"] = "sistema"
                return r
            except OSError:
                pass
        if not forcar_reserva and _enviar(linha):
            r["_onde"] = "sistema"
            return r
        _anexar(arquivo_reserva(), linha)
        r["_onde"] = "reserva"
        return r
    except Exception as e:  # noqa: BLE001
        journal(f"registro falhou: {type(e).__name__}: {e}", 4)
        return dict(registro)


def _do_mcp_antigo(r: dict) -> dict:
    """Linha do histórico próprio do gros-mcp (até a 0.1.0) no formato de hoje; a que já é de hoje passa como veio."""
    if "quando" not in r or "ts" in r:
        return r
    snap = r.get("snapshot") if isinstance(r.get("snapshot"), dict) else {}
    novo = {"id": r["id"], "ts": r["quando"], "tipo": "aviso" if r.get("resultado") == "recusado" else "mudanca",
            "ferramenta": f"mcp__gros__{r.get('ferramenta')}", "alvo": redigir(json.dumps(r.get("argumentos"), ensure_ascii=False)),
            "snapshot_antes": snap.get("numero"), "comandos": [redigir(c) for c in r.get("comandos") or []],
            **{k: redigir(r.get(k)) for k in ("motivo", "resumo") if r.get(k)},
            **{k: r.get(k) for k in ("origem", "classe", "resultado", "duracao_s", "sessao")}}
    return {k: v for k, v in novo.items() if v not in (None, [])}


def _ler_arquivo(caminho: str, fonte: str):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            for linha in f:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    r = json.loads(linha)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("id"):
                    r = _do_mcp_antigo(r)
                    r["_fonte"] = fonte
                    yield r
    except OSError:
        return


def ler(uid: int | None = None, sistema: bool = True, reserva: bool = True, home: str | None = None,
        giros: int | None = None) -> list[dict]:
    """Registros do usuário (arquivo do sistema, os girados + reserva) e, se pedido, das rotinas do sistema
    (0.jsonl). giros=None lê todos os girados (gros changes); giros=N só os N mais novos (widget e hook, que
    rodam toda hora). Ordenados do mais antigo para o mais novo; ids repetidos ficam só uma vez."""
    uid = os.getuid() if uid is None else uid
    vistos, saida = set(), []
    antigos = girados(uid)
    if giros is not None:
        antigos = antigos[len(antigos) - giros:] if giros > 0 else []
    fontes = [(g, "sistema") for g in antigos] + [(arquivo_sistema(uid), "sistema")]
    if sistema and uid != 0:
        fontes.append((arquivo_sistema(0), "rotinas"))
    if giros is None:
        fontes.append((DO_MCP_ANTIGO, "antigo"))
    if reserva:
        r = arquivo_reserva() if home is None else os.path.join(home, ".local", "state", "gros", "agent", "mudancas.jsonl")
        fontes.append((r, "reserva"))
    for caminho, fonte in fontes:
        for r in _ler_arquivo(caminho, fonte):
            if r["id"] in vistos:
                continue
            vistos.add(r["id"])
            saida.append(r)
    saida.sort(key=lambda r: str(r.get("ts", "")))
    return saida


def _recente(ts, dias: int, agora: float | None = None) -> bool:
    try:
        return datetime.fromisoformat(str(ts)).timestamp() >= (agora or time.time()) - dias * 86400
    except ValueError:
        return False


def avisos_do_registro(registros: list[dict], uid: int | None = None, dias: int = 7) -> list[str]:
    """O que o dono precisa saber sobre o próprio registro (gros agent status e widget): linhas que o root recusou
    (DIR/.<uid>.recusa, que o agente não altera) e linhas recentes que só existem na reserva do usuário."""
    uid = os.getuid() if uid is None else uid
    avisos = []
    try:
        with open(os.path.join(DIR_SISTEMA, f".{int(uid)}.recusa"), encoding="utf-8") as f:
            m = json.load(f)
        if _recente(m.get("ultima"), dias):
            porque = "está cheio" if m.get("motivo") == "cheio" else "passou do limite por hora"
            avisos.append(f"o registro do agente recusou {int(m.get('linhas', 0))} linha(s) entre {m.get('desde')} e "
                          f"{m.get('ultima')} ({porque}): o que ele fez nesse período só está na reserva, que ele consegue "
                          f"alterar. Confira com: gros changes list")
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if os.path.exists(arquivo_sistema(uid)):               # o serviço do root já gravou aqui: a reserva é desvio
        n = sum(1 for r in registros if r.get("_fonte") == "reserva" and _recente(r.get("ts"), dias))
        if n:
            avisos.append(f"{n} registro(s) dos últimos {dias} dias só na reserva do usuário (o serviço do registro "
                          "não respondeu ou recusou)")
    return avisos


def da_sessao(registros: list[dict], sessao: str) -> list[dict]:
    """Mudanças e pendências da sessão, para os hooks `resumo` e `fechamento`. O gros-mcp não sabe a sessão, ou guarda a
    de quando abriu (o /clear troca a do Claude): o hook `auditoria` liga o registro dele à certa com um aviso "completa"."""
    ligadas = {r["completa"] for r in registros if r.get("completa") and r.get("sessao") == sessao}
    return [r for r in registros if r.get("tipo") in ("mudanca", "pendencia") and (r.get("sessao") == sessao or r["id"] in ligadas)]


def pendencias(registros: list[dict], dias: int = 7, agora: float | None = None) -> list[dict]:
    """Pendências recentes ainda não resolvidas (um registro tipo=aviso com resolve=<id> resolve uma)."""
    resolvidas = {r.get("resolve") for r in registros if r.get("resolve")}
    return [r for r in registros if r.get("tipo") == "pendencia" and r.get("id") not in resolvidas
            and _recente(r.get("ts"), dias, agora)]


EDICAO = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def no_historico(r: dict) -> bool:
    """Entra no `gros changes list` sem --tudo, no mudancas_listar e no agente_registro? O que mudou, menos a edição de
    arquivo de projeto (o git dele conta melhor), e a rotina que achou algo."""
    if r.get("tipo") == "rotina":
        return r.get("nivel") not in (None, "ok", "info")
    return r.get("tipo") == "mudanca" and not (r.get("classe") == "outro" and r.get("ferramenta") in EDICAO)


# Ferramenta da conta do usuário que também cria, liga ou baixa: (os campos exatos, as ações) que o `gros changes undo` aceita do
# campo `anterior`. O agente consegue escrever no histórico, e um pedido de criar viria com o comando dele dentro. As que não estão
# aqui só escolhem entre valores: basta o esquema delas.
FORMAS_DE_VOLTA = {"servico_criar": ({"acao", "nome"}, ("remover",)),
                   "dev_container": ({"acao", "nome"}, ("iniciar", "parar", "apagar")),
                   "dev_versao_instalar": ({"caminho", "linguagem", "versao"}, None)}


def volta_aceita(ferramenta: str, anterior) -> bool:
    campos, acoes = FORMAS_DE_VOLTA.get(ferramenta, (None, None))
    return isinstance(anterior, dict) and (campos is None or set(anterior) == campos and (acoes is None or anterior["acao"] in acoes))


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["ler"]:
        for r in ler():
            print(json.dumps(r, ensure_ascii=False))
    else:
        print("uso: registro.py ler", file=sys.stderr)
        sys.exit(2)
