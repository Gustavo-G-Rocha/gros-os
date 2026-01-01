"""Auditoria e ponto de restauração (plano 5.4 item 3/4 e 5.12).

O histórico é UM só, o do gros-agent (agent/registro.py, ADR 0012): quem grava é o root, pelo gros-registro.socket, e
`gros changes` lê. Aqui só se monta a linha:
  journal      toda chamada (leitura, escrita, recusa): journalctl -t gros-agent
  mudança      tipo=mudanca: o que mexeu na máquina (ou tentou). Simulação, entrada inválida e "precisa de senha" não são
  recusa       tipo=aviso, resultado=recusado: escrita que o portão interno barrou
  pendência    tipo=pendencia: o que ficou para o dono (ctx.confirmar sem resposta, ferramenta de piso, ctx.pendencia)
  snapshot     antes de escrever: `gros snapshot create --auto` (o mesmo comando do portão). Se o portão acabou de criar
               um (marca em /run/user/<uid>/gros/ultimo-snapshot, de 0 a 20 s atrás), reaproveita, com o número dele.
O hook `auditoria` reconhece o id que a resposta traz e não repete a linha. Nada com cara de credencial é gravado: tudo
passa por registro.redigir.

Variáveis para teste: as do registro.py (GROS_REGISTRO_DIR, GROS_REGISTRO_SOCK, GROS_ESTADO_AGENTE, GROS_JOURNAL) e
GROS_ESTADO, GROS_SNAPSHOT_CMD, GROS_ETC_GIT, GROS_ROTINA.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import time

from . import config, executar, portao  # noqa: F401 — o portao põe a pasta do agente no sys.path

import registro  # noqa: E402 — agent/registro.py (o registro.py desta pasta é outro: o das ferramentas)
from .registro import ErroFerramenta  # noqa: E402

INTERVALO_SNAPSHOT_S = 20           # igual ao portão (agent/hooks/portao-de-risco)
# uma linha do registro tem no máximo 16 KB (registro.MAX_LINHA), contados em bytes; estes tetos somados cabem nela
MAX_COMANDOS = 10
BYTES_COMANDOS = 3_000              # do que uma ferramenta rodou: o que passar vira "… e mais N"
BYTES_PENDENCIA = 7_000             # do que o dono vai rodar: passou, é recusado, porque cortado seria outro comando
RE_CHAVE_SECRETA = re.compile(r"(?i)(senha|password|passwd|token|secret|segredo|credencial|credential|api[_-]?key)")


def sessao() -> str | None:
    for v in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
        if os.environ.get(v):
            return os.environ[v][:80]
    return None


def compacto(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def bytes_na_linha(obj) -> int:
    """Quanto isto ocupa numa linha do registro."""
    return len(json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))


def limpo(obj, limite: int = 600):
    """Cópia sem credencial: cada texto passa por redigir; campo chamado senha/token/… sai inteiro."""
    if isinstance(obj, dict):
        return {registro.redigir(k, 80): "***" if RE_CHAVE_SECRETA.search(str(k)) else limpo(v, limite) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [limpo(v, limite) for v in obj]
    return registro.redigir(obj, limite) if isinstance(obj, str) else obj


def alvo(argumentos: dict) -> str:
    """Os argumentos numa linha, sem o motivo (que tem campo próprio) e sem credencial."""
    return compacto(limpo({k: v for k, v in argumentos.items() if k != "motivo"}))


# ---------------------------------------------------------------- journal

def journal(ferramenta: str, resultado: str, **campos) -> None:
    """Uma linha no journal com a etiqueta gros-agent; os campos viram GROS_*. Nunca derruba a ferramenta."""
    campos = {k: v for k, v in campos.items() if v is not None}
    texto = f"gros-mcp {ferramenta}: {resultado}" + (f" — {campos['erro']}" if campos.get("erro") else "")
    registro.journal(registro.redigir(texto, 1000), 5 if resultado in ("recusado", "falhou") else 6, evento="gros-mcp",
                     ferramenta="mcp__gros__" + ferramenta, resultado=resultado, rotina=rotina(), sessao=sessao(),
                     **limpo(campos, 2000))


def rotina() -> str | None:
    return os.environ.get("GROS_ROTINA", "").strip()[:80] or None


# ---------------------------------------------------------------- histórico de mudanças

def _comandos_que_cabem(comandos) -> list[str]:
    todos = limpo(list(comandos))
    cabem = todos[:MAX_COMANDOS]
    while cabem and bytes_na_linha(cabem) > BYTES_COMANDOS:
        cabem.pop()
    return cabem + ([f"… e mais {len(todos) - len(cabem)}"] if len(cabem) < len(todos) else [])


def anotar(ferramenta: str, classe: str, argumentos: dict, resultado: str, resumo: str = "", erro: str | None = None,
           snapshot: dict | None = None, comandos=(), duracao: float | None = None, anterior=None) -> str | None:
    """Uma linha no registro do agente. Devolve o id ("ag-…", o mesmo do `gros changes`) ou None se não gravou.
    escopo=usuario é a mudança que guardou o valor de antes no lugar do snapshot; com snapshot, é ele que desfaz."""
    recusa = resultado == "recusado"
    r = rotina()
    linha = {"tipo": "aviso" if recusa else "mudanca", "origem": "rotina" if r else "agente", "rotina": r,
             "ferramenta": "mcp__gros__" + ferramenta, "alvo": alvo(argumentos), "classe": classe,
             "motivo": argumentos.get("motivo") or None, "resultado": resultado, "erro": erro, "sessao": sessao(),
             "resumo": registro.redigir(resumo or f"{ferramenta} {alvo(argumentos)}", 200),
             "comandos": _comandos_que_cabem(comandos) or None, "duracao_s": duracao,
             "anterior": anterior, "escopo": "usuario" if anterior is not None and (snapshot or {}).get("estado") == "dispensado" else None}
    if snapshot:
        linha["snapshot_antes"] = snapshot.get("numero")
        linha["snapshot"] = limpo({k: snapshot.get(k) for k in ("estado", "detalhe")})
    if comandos and resultado != "andamento" and (snapshot or {}).get("estado") != "dispensado":
        porque = registro.redigir(argumentos.get("motivo") or "", 200)
        linha["etckeeper"], linha["etckeeper_situacao"] = commit_etc(f"gros-agent: {ferramenta} {linha['alvo'][:200]}"
                                                                     + (f" — {porque}" if porque else ""))
    gravado = registro.anotar(linha)
    return "ag-" + gravado["id"] if gravado.get("id") and gravado.get("_onde") else None


def _abertas(ferramenta: str, chave: str) -> list[dict]:
    return [p for p in registro.pendencias(registro.ler(sistema=False, giros=1))
            if p.get("ferramenta") == "mcp__gros__" + ferramenta and p.get("chave") == chave]


def conferir_comandos(comandos: list[str]) -> None:
    """O dono copia e roda o que estiver na pendência: ela guarda o comando exato ou nenhum."""
    junto = " && ".join(comandos)
    if registro.redigir(junto, len(junto)) != junto:
        raise ErroFerramenta("não deixei a pendência: o comando tem algo com cara de credencial (uma palavra depois de "
                             "\"senha\", \"token\"…), que o histórico apagaria, e o dono rodaria outro comando. Mude o texto, "
                             "ou grave-o num arquivo e deixe o comando que o usa (ex.: git commit -F arquivo)")
    if len(comandos) > MAX_COMANDOS or bytes_na_linha(comandos) > BYTES_PENDENCIA:
        raise ErroFerramenta("não deixei a pendência: comando grande demais para o dono conferir. Grave num arquivo e deixe "
                             "o comando que o usa")


def anotar_pendencia(ferramenta: str, classe: str, alvo_: str, resumo: str, chave: str, comandos: list[str]) -> str:
    """Id da pendência (o que o `gros agent status` mostra). A mesma chave com os mesmos comandos continua sendo a mesma;
    com outros, a nova toma o lugar da velha."""
    conferir_comandos(comandos)
    chave, resumo = registro.redigir(chave, 200), registro.redigir(resumo, 400)
    for p in _abertas(ferramenta, chave):
        if (p.get("comandos") or []) == comandos:
            return p["id"]
    pid, r = registro.novo_id(), rotina()
    if comandos:                                          # cortado no meio, o comando seria outro
        rodar = " && ".join(comandos)
        inteiro = f"{resumo} — rode no terminal: {rodar}"
        resumo = inteiro if len(inteiro) <= 500 else f"{resumo} — os comandos estão em: gros changes show ag-{pid}"
    gravado = registro.anotar({
        "id": pid, "tipo": "pendencia", "origem": "rotina" if r else "gros-mcp", "rotina": r, "chave": chave,
        "ferramenta": "mcp__gros__" + ferramenta, "alvo": alvo_, "classe": classe, "sessao": sessao(), "resumo": resumo,
        "comandos": comandos or None})
    if not gravado.get("_onde"):
        raise RuntimeError("não consegui gravar a pendência no registro do agente")
    resolver_pendencia(ferramenta, chave, f"trocada por {pid}", menos=pid)
    return pid


def resolver_pendencia(ferramenta: str, chave: str, resumo: str, menos: str | None = None) -> None:
    for p in _abertas(ferramenta, registro.redigir(chave, 200)):
        if p["id"] != menos:
            registro.anotar({"tipo": "aviso", "origem": "gros-mcp", "resolve": p["id"], "resumo": resumo})


def commit_etc(mensagem: str) -> tuple[str | None, str]:
    """(hash | None, situação). O hook `auditoria` faz o mesmo para o que não passa por aqui; sem isto o
    `gros changes undo` não saberia voltar só o /etc desta ação."""
    if not os.path.isdir(config.var("GROS_ETC_GIT", "/etc/.git")) or not executar.achar("etckeeper"):
        return None, "sem etckeeper"
    if not executar.sudo_livre():
        return None, "pendente: sem sudo sem senha (o commit diário do etckeeper registra)"
    if not executar.rodar(["etckeeper", "unclean"], timeout=25, root=True).ok:
        return None, "sem mudança no /etc"
    r = executar.rodar(["etckeeper", "commit", mensagem], timeout=60, root=True, poupar=True)
    if not r.ok:
        return None, "commit falhou: " + registro.redigir(r.resumo_erro(1), 120)
    h = executar.rodar(["etckeeper", "vcs", "rev-parse", "--short", "HEAD"], timeout=10, root=True)
    return h.out.strip() or None, "commit feito"


def registros() -> list[dict]:
    """Tudo o que o agente registrou (hooks, servidor e rotinas), do mais novo para o mais velho."""
    return registro.ler()[::-1]


# ---------------------------------------------------------------- snapshot

def dir_estado() -> str:
    """A pasta da sessão, a mesma dos hooks. A do logind ganha do XDG_RUNTIME_DIR, que o agente consegue trocar."""
    if config.tem_var("GROS_ESTADO"):
        return config.var("GROS_ESTADO")
    logind = f"/run/user/{getattr(os, 'getuid', lambda: 0)()}"
    return os.path.join(logind if os.path.isdir(logind) else os.environ.get("XDG_RUNTIME_DIR") or logind, "gros")


def pasta_de_saida() -> str | None:
    """Onde o rodar_longo escreve a saída do apt; None (= /tmp) se a pasta da sessão não existir."""
    try:
        os.makedirs(dir_estado(), mode=0o700, exist_ok=True)
        return dir_estado()
    except OSError:
        return None


def _marca_recente() -> dict | None:
    """{'numero': int | None} se o portão (ou o servidor) acabou de tirar um snapshot. A pasta e os arquivos precisam
    ser meus, e marca do futuro não vale. O número só entra se foi gravado junto com a marca."""
    d = dir_estado()
    marca, info = os.path.join(d, "ultimo-snapshot"), os.path.join(d, "ultimo-snapshot.json")
    try:
        meu = getattr(os, "getuid", lambda: None)()
        st_d, st_m = os.stat(d), os.stat(marca)
        if meu is not None and (st_d.st_uid != meu or st_m.st_uid != meu):
            return None
        if not 0 <= time.time() - st_m.st_mtime < INTERVALO_SNAPSHOT_S:
            return None
    except OSError:
        return None
    try:
        st_i = os.stat(info)
        if (meu is not None and st_i.st_uid != meu) or abs(st_i.st_mtime - st_m.st_mtime) > 5:
            return {"numero": None}
        with open(info, encoding="utf-8") as f:
            numero = json.load(f).get("numero")
        return {"numero": numero if isinstance(numero, int) and not isinstance(numero, bool) else None}
    except (OSError, ValueError, AttributeError):
        return {"numero": None}


def _marcar(numero: int | None, descricao: str) -> None:
    """A mesma marca do portão: o próximo comando (Bash ou ferramenta) reaproveita, e a auditoria sabe o número."""
    try:
        d = dir_estado()
        os.makedirs(d, mode=0o700, exist_ok=True)
        with open(os.path.join(d, "ultimo-snapshot"), "w", encoding="utf-8") as f:
            f.write(str(time.time()))
        with open(os.path.join(d, "ultimo-snapshot.json"), "w", encoding="utf-8") as f:
            json.dump({"numero": numero, "ts": time.time(), "descricao": descricao}, f)
    except OSError:
        pass


def snapshot_disponivel() -> tuple[bool, str]:
    if config.tem_var("GROS_SNAPSHOT_CMD"):
        return True, "comando de snapshot configurado"
    if not executar.achar("snapper"):
        return False, "snapper não está instalado"
    if not os.path.exists("/etc/snapper/configs/root"):
        return False, "snapper sem configuração para / (a raiz precisa ser btrfs)"
    if not executar.achar("gros"):
        return False, "CLI gros não encontrada"
    return True, "snapper configurado"


def criar_snapshot(descricao: str, reaproveitar: bool = True, timeout: int = 60) -> dict:
    """{'estado': criado|reaproveitado|indisponivel|falhou, 'numero': int|None, 'detalhe': str}"""
    recente = _marca_recente() if reaproveitar else None
    if recente:
        return {"estado": "reaproveitado", "numero": recente["numero"], "detalhe": "ponto criado há menos de 20 s"}
    ok, por_que = snapshot_disponivel()
    if not ok:
        return {"estado": "indisponivel", "numero": None, "detalhe": por_que}
    descricao = registro.redigir(descricao, 120)
    cmd = shlex.split(config.var("GROS_SNAPSHOT_CMD", "gros snapshot create --auto"))
    r = executar.rodar(cmd + [descricao], timeout=timeout, poupar=True)
    if not r.ok:
        return {"estado": "falhou", "numero": None, "detalhe": registro.redigir(r.resumo_erro())}
    numeros = re.findall(r"^\s*(\d+)\s*$", r.out, re.M)
    numero = int(numeros[-1]) if numeros else None
    _marcar(numero, descricao)
    return {"estado": "criado", "numero": numero, "detalhe": "snapper"}
