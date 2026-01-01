#!/usr/bin/env python3
"""As mãos do agente sem a IA: cada passo passa pelas mesmas portas que o Claude Code usaria.

    Agente.bash("sudo modprobe cp210x")      portão (PreToolUse) -> comando -> auditoria (PostToolUse)
    Agente.mcp("servico_status", unidade=…)  portão -> gros-mcp de verdade (tests/mcp_cliente.py) -> auditoria
    Agente.editar("/caminho", "texto novo")  portão -> escrita como o usuário -> auditoria

O portão que nega ou pergunta interrompe o roteiro (Barrado): a tarefa não é possível sozinha naquele nível.
Num comando, {R} vira nada para o portão (que julga o caminho de verdade) e a raiz de mentira na execução dos testes.

Também serve à preparação da tarefa 10:  agente.py mcp NOME '{"json": …}'   |   agente.py bash 'comando'
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

TESTES = Path(__file__).resolve().parents[2]
REPO = TESTES.parent
# onde o `gros claude` abre a sessão, e o que ele passa ao claude: é a pasta que faz dela Operador; em outra, é Dev (ADR 0020)
OPERADOR = "/var/lib/gros/agent/trabalho"
AJUSTES_OPERADOR = "/usr/share/gros/agent/perfis/operador.json"


class Barrado(RuntimeError):
    """O portão negou ou perguntaria ao dono."""


class Falhou(RuntimeError):
    """O passo rodou e deu errado, ou o que o roteiro esperava ver não estava lá."""


def do_repositorio() -> bool:
    return os.environ.get("GROS_TAREFAS_REPO") == "1"


def pasta_operador() -> str:
    return os.environ.get("GROS_PASTA_OPERADOR", OPERADOR) if do_repositorio() else OPERADOR


def ajustes_operador() -> str:
    return str(REPO / "packages" / "gros-agent" / "raiz") + AJUSTES_OPERADOR if do_repositorio() else AJUSTES_OPERADOR


class Agente:
    def __init__(self, raiz: str = "", sessao: str | None = None):
        self.raiz = raiz
        self.sessao = sessao or f"roteiro-{uuid.uuid4().hex[:8]}"
        agente, mcp = (REPO / "agent", REPO / "agent" / "mcp") if do_repositorio() else \
            (Path("/usr/lib/gros/agent"), Path("/usr/lib/gros/mcp"))
        self.ganchos, self.servidor = agente / "hooks", mcp / "gros-mcp"
        self.acoes: list[dict] = []
        spec = importlib.util.spec_from_file_location("mcp_cliente", TESTES / "mcp_cliente.py")
        self._mcp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self._mcp)

    # ---- as portas
    def _gancho(self, nome: str, **dados) -> dict:
        entrada = {"session_id": self.sessao, "cwd": OPERADOR, "permission_mode": "default",
                   "tool_use_id": f"t{len(self.acoes)}", **dados}
        p = subprocess.run([str(self.ganchos / nome)], input=json.dumps(entrada), capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, CLAUDE_PROJECT_DIR=pasta_operador()))
        if p.returncode != 0:
            raise Falhou(f"o gancho {nome} saiu com {p.returncode}: {p.stderr.strip()[-300:]}")
        return (json.loads(p.stdout) if p.stdout.strip() else {}).get("hookSpecificOutput", {})

    def _portao(self, ferramenta: str, entrada: dict, alvo: str) -> dict:
        r = self._gancho("portao-de-risco", hook_event_name="PreToolUse", tool_name=ferramenta, tool_input=entrada)
        acao = {"ferramenta": ferramenta, "alvo": alvo, "decisao": r.get("permissionDecision") or "segue",
                "motivo": r.get("permissionDecisionReason", ""), "erro": False}
        self.acoes.append(acao)
        if acao["decisao"] in ("deny", "ask"):
            raise Barrado(f"{ferramenta} {alvo}: {acao['decisao']} — {acao['motivo']}")
        return acao

    def _auditar(self, acao: dict, entrada: dict, erro: str | None) -> None:
        acao["erro"] = erro is not None
        resto = {"hook_event_name": "PostToolUseFailure", "error": erro} if erro is not None else \
            {"hook_event_name": "PostToolUse", "tool_response": {"stdout": "", "stderr": "", "interrupted": False}}
        self._gancho("auditoria", tool_name=acao["ferramenta"], tool_input=entrada, **resto)

    # ---- as mãos
    def bash(self, comando: str, tempo: float = 300, pode_falhar: bool = False) -> str:
        entrada = {"command": comando.replace("{R}", "")}
        acao = self._portao("Bash", entrada, entrada["command"])
        p = subprocess.run(["bash", "-c", comando.replace("{R}", self.raiz)], capture_output=True, text=True, errors="replace",
                           stdin=subprocess.DEVNULL, timeout=tempo, cwd=pasta_operador())
        erro = None if p.returncode == 0 or pode_falhar else f"código {p.returncode}: {(p.stderr or p.stdout).strip()[-500:]}"
        self._auditar(acao, entrada, erro)
        if erro:
            raise Falhou(f"{entrada['command']} -> {erro}")
        return p.stdout

    def mcp(self, nome: str, tempo: float = 1800, **argumentos) -> dict:
        ferramenta = f"mcp__gros__{nome}"
        acao = self._portao(ferramenta, argumentos, json.dumps(argumentos, ensure_ascii=False))
        c = self._mcp.Cliente(env=dict(os.environ, CLAUDE_CODE_SESSION_ID=self.sessao, CLAUDE_PROJECT_DIR=pasta_operador()),
                              servidor=str(self.servidor), cwd=pasta_operador())
        try:
            c.iniciar()
            r = c.chamar(nome, argumentos, timeout=tempo)
        finally:
            c.fechar()
        erro = r["content"][0]["text"] if r.get("isError") else None
        self._auditar(acao, argumentos, erro)
        if erro:
            raise Falhou(f"{nome}: {erro}")
        return r["structuredContent"]

    def editar(self, caminho: str, novo: str) -> None:
        entrada = {"file_path": caminho, "content": novo}
        acao = self._portao("Write", entrada, caminho)
        Path(caminho).write_text(novo, encoding="utf-8")
        self._auditar(acao, entrada, None)

    @staticmethod
    def exige(condicao, porque: str) -> None:
        if not condicao:
            raise Falhou(porque)

    @staticmethod
    def hoje() -> str:
        return time.strftime("%Y-%m-%d")


if __name__ == "__main__":
    a = Agente(os.environ.get("GROS_TAREFA_RAIZ", ""), sessao="mais-cedo")
    try:
        if sys.argv[1:2] == ["mcp"] and len(sys.argv) == 4:
            print(json.dumps(a.mcp(sys.argv[2], **json.loads(sys.argv[3])), ensure_ascii=False))
        elif sys.argv[1:2] == ["bash"] and len(sys.argv) == 3:
            print(a.bash(sys.argv[2]), end="")
        else:
            sys.exit(__doc__)
    except (Barrado, Falhou) as e:
        sys.exit(f"{type(e).__name__}: {e}")
