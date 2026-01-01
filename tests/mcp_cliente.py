#!/usr/bin/env python3
"""Cliente MCP mínimo por stdio — para os testes e para conferir o gros-mcp à mão.

  python3 tests/mcp_cliente.py sistema_estado '{}' pacote_buscar '{"termo":"htop"}'
  python3 tests/mcp_cliente.py --moderno --listar
  GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp python3 tests/mcp_cliente.py agente_estado '{}'
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = os.environ.get("GROS_MCP_SERVIDOR", str(RAIZ / "agent" / "mcp" / "gros-mcp"))
MODERNA = "2026-07-28"


class Cliente:
    def __init__(self, env: dict | None = None, servidor: str = SERVIDOR, cwd: str | None = None):
        self.p = subprocess.Popen([sys.executable, "-I", servidor], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env, cwd=cwd)
        self.fila: queue.Queue = queue.Queue()
        self.n = 0
        threading.Thread(target=self._ler, daemon=True).start()

    def _ler(self):
        for linha in self.p.stdout:
            self.fila.put(linha)
        self.fila.put(None)

    def enviar_bruto(self, dados: bytes) -> None:
        self.p.stdin.write(dados)
        self.p.stdin.flush()

    def enviar(self, msg) -> None:
        self.enviar_bruto(json.dumps(msg, ensure_ascii=False).encode("utf-8") + b"\n")

    def receber(self, timeout: float = 60):
        linha = self.fila.get(timeout=timeout)
        if linha is None:
            raise EOFError("servidor fechou a saída: " + self.p.stderr.read().decode("utf-8", "replace")[-2000:])
        assert linha.endswith(b"\n") and b"\n" not in linha[:-1], "mensagem MCP precisa ser uma linha só"
        return json.loads(linha)

    def pedir(self, metodo: str, params: dict | None = None, moderno: bool = False, timeout: float = 60) -> dict:
        self.n += 1
        params = dict(params or {})
        if moderno:
            params["_meta"] = {"io.modelcontextprotocol/protocolVersion": MODERNA,
                               "io.modelcontextprotocol/clientCapabilities": {},
                               "io.modelcontextprotocol/clientInfo": {"name": "mcp_cliente", "version": "1"}}
        self.enviar({"jsonrpc": "2.0", "id": self.n, "method": metodo, "params": params})
        r = self.receber(timeout)
        assert r.get("id") == self.n, r
        return r

    def iniciar(self, versao: str = "2025-11-25") -> dict:
        r = self.pedir("initialize", {"protocolVersion": versao, "capabilities": {},
                                      "clientInfo": {"name": "mcp_cliente", "version": "1"}})
        self.enviar({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return r

    def chamar(self, nome: str, argumentos: dict | None = None, moderno: bool = False, timeout: float = 120) -> dict:
        r = self.pedir("tools/call", {"name": nome, "arguments": argumentos or {}}, moderno=moderno, timeout=timeout)
        assert "result" in r, r
        return r["result"]

    def fechar(self) -> int:
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            return self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return -9


def main(argv: list[str]) -> int:
    moderno = "--moderno" in argv
    argv = [a for a in argv if a != "--moderno"]
    c = Cliente(env=dict(os.environ))
    if not moderno:
        info = c.iniciar()["result"]
        print(f"# {info['serverInfo']['name']} {info['serverInfo']['version']} · protocolo {info['protocolVersion']}")
    else:
        d = c.pedir("server/discover", moderno=True)["result"]
        print(f"# moderno · versões {d['supportedVersions']}")
    if argv[:1] == ["--listar"]:
        for t in c.pedir("tools/list", moderno=moderno)["result"]["tools"]:
            print(f"{t['name']:<24} {t['annotations']['readOnlyHint'] and 'leitura' or 'escrita'}")
        argv = argv[1:]
    for nome, args in zip(argv[::2], argv[1::2]):
        r = c.chamar(nome, json.loads(args), moderno=moderno)
        print(f"## {nome} {'ERRO' if r.get('isError') else 'ok'}")
        print(json.dumps(r.get("structuredContent", r["content"][0]["text"]), ensure_ascii=False, indent=1)[:6000])
    return c.fechar()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
