"""Trabalho longo do ctx.tarefa(): simulação, compilação, gravação. Quem segura o processo é o systemd do usuário.

Cada tarefa é a unidade gros-tarefa-<nome>.service, aberta com `systemd-run --user --collect`: tem limite de memória
(o que passar dele morre sozinho, sem levar a sessão junto), não depende do servidor continuar de pé, e parar derruba
todos os processos dela. Sair da sessão encerra. Em ~/.local/state/gros/agent/tarefas/ ficam, da última vez que rodou:
  <nome>.log    a saída            <nome>.json   o comando e quando começou
  <nome>.fim    resultado, código e status, escritos pelo ExecStopPost: com --collect a unidade some ao terminar
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime

from . import auditoria, executar
from .registro import ErroFerramenta

registro = auditoria.registro            # agent/registro.py
RE_NOME = re.compile(r"[a-z][a-z0-9-]{0,39}")
RE_MEMORIA = re.compile(r"[1-9]\d*(%|[MG])")
PARAR_S = 5                              # do SIGTERM ao SIGKILL em tudo o que a tarefa abriu
CAUDA = 64 * 1024


def unidade(nome: str) -> str:
    if not RE_NOME.fullmatch(nome):
        raise ValueError(f"nome de tarefa inválido: {nome!r}")
    return f"gros-tarefa-{nome}.service"


def arquivo(nome: str, tipo: str) -> str:
    return os.path.join(registro.estado_usuario(), "tarefas", f"{nome}.{tipo}")


def _aspas(texto: str) -> str:
    """Uma palavra na linha de comando do systemd."""
    return '"' + texto.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$") + '"'


def _gravar(caminho: str, texto: str) -> None:
    with open(os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(texto)


def _meta(nome: str) -> dict:
    try:
        with open(arquivo(nome, "json"), encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def _cauda(caminho: str, linhas: int) -> list[str]:
    try:
        with open(caminho, "rb") as f:
            f.seek(max(0, os.path.getsize(caminho) - CAUDA))
            texto = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [registro.redigir(l, 400) for l in texto.splitlines() if l.strip()][-linhas:] if linhas else []


def conferir_pasta(pasta: str | None) -> str:
    pasta = os.path.abspath(os.path.expanduser(pasta or "~"))
    if not os.path.isdir(pasta):
        raise ErroFerramenta(f"a pasta {pasta} não existe: nada foi iniciado")
    return pasta


def _por_que_nao_abriu(nome: str, r) -> str:
    """O systemd-run com --quiet cala o motivo quando é o programa que não abre: ele fica no journal da unidade."""
    if r.err.strip() or r.out.strip() or r.estourou:
        return r.resumo_erro()
    j = executar.rodar(["journalctl", "--user", "--user-unit=" + unidade(nome), "--since=-1min", "-n", "5", "-o", "cat",
                        "--no-pager", "-q"], timeout=5)
    return " | ".join(l for l in j.out.splitlines() if l.strip()) or f"{r.resumo_erro()}, sem explicação do systemd"


def argv_de_inicio(nome: str, exe: str, args: list[str], memoria: str, limite_s: int | None, pasta: str, env) -> list[str]:
    if not RE_MEMORIA.fullmatch(memoria):
        raise ValueError(f"limite de memória inválido: {memoria!r} (use 50%, 800M ou 3G)")
    fim = ("/bin/sh -c 'echo \"$SERVICE_RESULT\" \"$EXIT_CODE\" \"$EXIT_STATUS\" > \"$0\"' " + _aspas(arquivo(nome, "fim")))
    props = {"MemoryMax": memoria, "MemorySwapMax": 0,          # sem isto o excesso ia para o zram e a máquina toda travava
             "TimeoutStopSec": PARAR_S, "StandardOutput": "append:" + arquivo(nome, "log"),
             "StandardError": "inherit", "ExecStopPost": fim}
    if limite_s:
        props["RuntimeMaxSec"] = int(limite_s)
    return ["systemd-run", "--user", "--collect", "--quiet", "--expand-environment=no", "--service-type=exec",
            "--unit=" + unidade(nome), f"--description=GROS: tarefa {nome} do Claude",
            *[f"--property={k}={v}" for k, v in props.items()], "--working-directory=" + pasta,
            *[f"--setenv={k}" for k in sorted(env)],         # só o nome: o valor vai pelo ambiente, fora do ps e do histórico
            "--", exe, *args[1:]]


def iniciar(nome: str, args: list[str], memoria: str = "50%", limite_s: int | None = None, pasta: str | None = None,
            env: dict | None = None) -> None:
    env = {"LANG": "C.UTF-8", **(env or {}), **executar.marca()}
    env["PATH"] = executar.caminho_busca(env.get("PATH"))
    exe = executar.achar(args[0], env["PATH"])
    if exe is None:
        raise ErroFerramenta(f"{args[0]} não encontrado nesta máquina")
    cmd = argv_de_inicio(nome, exe, args, memoria, limite_s, conferir_pasta(pasta), env)
    os.makedirs(os.path.dirname(arquivo(nome, "log")), mode=0o700, exist_ok=True)
    try:
        os.unlink(arquivo(nome, "fim"))
    except FileNotFoundError:
        pass
    _gravar(arquivo(nome, "log"), "")
    _gravar(arquivo(nome, "json"), json.dumps({"comando": registro.redigir(executar.comando_legivel(args), 2000),
                                               "inicio": registro.agora_iso(), "limite_s": limite_s}, ensure_ascii=False))
    r = executar.rodar(cmd, timeout=10, env_extra=env)
    if not r.ok:
        _gravar(arquivo(nome, "fim"), "nao-abriu\n")
        raise ErroFerramenta(f"não consegui abrir a tarefa {nome}: {registro.redigir(_por_que_nao_abriu(nome, r), 600)}")


def parar(nome: str) -> None:
    _gravar(arquivo(nome, "json"), json.dumps({**_meta(nome), "parada": True}, ensure_ascii=False))
    r = executar.rodar(["systemctl", "--user", "stop", "--", unidade(nome)], timeout=PARAR_S + 10, poupar=True)
    if not r.ok and estado(nome, 0)["rodando"]:              # entre a pergunta e o stop ela pode ter acabado sozinha
        raise ErroFerramenta(f"não consegui parar a tarefa {nome}: {r.resumo_erro()}")


def _no_limite(nome: str, meta: dict) -> bool:
    """Durou o limite_s inteiro? O systemd diz "timeout" também para quem ignorou o pedido de parar e foi morto 5 s depois."""
    try:
        durou = os.path.getmtime(arquivo(nome, "fim")) - datetime.fromisoformat(meta["inicio"]).timestamp()
        return not meta.get("parada") and durou >= meta["limite_s"]
    except (OSError, KeyError, TypeError, ValueError):
        return False


def _como_acabou(nome: str, meta: dict) -> tuple[str, str | None]:
    """(estado, código de saída ou sinal) pelo que o ExecStopPost escreveu."""
    if not meta:
        return "nunca_rodou", None
    try:
        with open(arquivo(nome, "fim"), encoding="utf-8") as f:
            campos = f.read().split()
    except OSError:
        campos = []
    if not campos:
        return "interrompida", None                          # a sessão ou a máquina caiu com ela rodando
    if campos[0] == "nao-abriu":
        return "falhou", None
    codigo = campos[2] if len(campos) == 3 else None
    if campos[0] == "oom-kill":
        return "sem_memoria", codigo
    if campos[0] == "timeout":
        return "tempo_esgotado" if _no_limite(nome, meta) else "parada", codigo
    if meta.get("parada") or campos[0] == "success" and campos[1:] and campos[1] != "exited":
        return "parada", codigo
    return ("terminou" if campos[0] == "success" else "falhou"), codigo


def estado(nome: str, linhas: int = 15) -> dict:
    r = executar.rodar(["systemctl", "--user", "show", "-p", "ActiveState,MemoryCurrent", "--", unidade(nome)], timeout=10)
    p = dict(l.split("=", 1) for l in r.out.splitlines() if "=" in l)
    rodando = p.get("ActiveState") in ("active", "activating", "reloading", "deactivating")
    meta, log = _meta(nome), arquivo(nome, "log")
    e = {"tarefa": nome, "rodando": rodando, "comando": meta.get("comando"), "inicio": meta.get("inicio")}
    if rodando:
        mem = p.get("MemoryCurrent", "")
        e.update(estado="rodando", memoria_mb=round(int(mem) / 2**20, 1) if mem.isdigit() else None)
    else:
        e["estado"], e["codigo"] = _como_acabou(nome, meta)
        try:
            e["fim"] = registro.agora_iso(os.path.getmtime(arquivo(nome, "fim")))
        except OSError:
            e["fim"] = None
    if meta:
        e.update(log=log, saida=_cauda(log, linhas))
    return e


def esperar_inicio(nome: str, segundos: float = 0.3) -> dict:
    """O estado logo depois de abrir: pega o comando que morre na largada."""
    time.sleep(segundos)
    return estado(nome, 5)
