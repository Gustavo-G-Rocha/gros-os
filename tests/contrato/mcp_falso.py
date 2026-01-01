#!/usr/bin/python3 -I
"""Servidor MCP de mentira (stdio) do teste de contrato: oferece as ferramentas pedidas e não faz nada.

    mcp_falso.py ARQUIVO-DE-FERRAMENTAS [ARQUIVO-DE-ANOTAÇÃO]

Uma ferramenta por linha. Na anotação vai a pasta e o CLAUDE_PROJECT_DIR que o servidor recebe ao nascer e a cada
chamada (o perfil Dev/Operador do k21 depende disso).
"""
import json
import os
import sys


def main():
    with open(sys.argv[1], encoding="utf-8") as f:
        nomes = [n.strip() for n in f if n.strip()]

    def anotar(quando):
        if len(sys.argv) > 2:
            with open(sys.argv[2], "a", encoding="utf-8") as f:
                f.write(json.dumps({"quando": quando, "pasta": os.getcwd(), "projeto": os.environ.get("CLAUDE_PROJECT_DIR")}) + "\n")

    anotar("nasceu")
    for linha in sys.stdin:
        try:
            p = json.loads(linha)
        except ValueError:
            continue
        if "id" not in p or "method" not in p:
            continue
        r = {"jsonrpc": "2.0", "id": p["id"]}
        if p["method"] == "initialize":
            r["result"] = {"protocolVersion": p["params"]["protocolVersion"], "capabilities": {"tools": {}},
                           "serverInfo": {"name": "falso", "version": "1"}}
        elif p["method"] == "tools/list":
            r["result"] = {"tools": [{"name": n, "description": "falsa", "inputSchema": {"type": "object"}} for n in nomes]}
        elif p["method"] == "tools/call":
            anotar("chamada")
            r["result"] = {"content": [{"type": "text", "text": "RODOU " + p["params"]["name"]}]}
        elif p["method"] == "ping":
            r["result"] = {}
        else:
            r["error"] = {"code": -32601, "message": "não existe"}
        print(json.dumps(r), flush=True)


if __name__ == "__main__":
    main()
