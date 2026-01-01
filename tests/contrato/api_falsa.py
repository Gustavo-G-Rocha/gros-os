#!/usr/bin/env python3
"""API de mentira da Anthropic para o teste de contrato do Claude Code (ADR 0021). Só biblioteca padrão.

    api_falsa.py --roteiros DIR [--porta N] [--registro ARQ] [--corpos DIR] [--porta-em ARQ]

O Claude Code de verdade fala com ela por ANTHROPIC_BASE_URL=http://127.0.0.1:<porta>, com uma chave inventada em
ANTHROPIC_API_KEY. Não há modelo: a última mensagem do usuário que traz o marcador CASO:<id> escolhe o roteiro
DIR/<id>.json, uma lista de voltas; cada volta é uma lista de {"nome": ferramenta, "entrada": {...}}. A volta N sai
depois de N respostas do assistente; acabaram as voltas, a API encerra a conversa com um texto. "livre": true na
chamada põe "livre" no id dela, e o hook observador não a nega.

Pedido sem marcador, sem roteiro, ou que não oferece as ferramentas da volta (o título da sessão, o classificador do
modo auto) é auxiliar e recebe só texto (--auxiliar). Só escuta em 127.0.0.1. O registro guarda uma linha JSON por
pedido: caminho, caso, volta, ferramentas oferecidas; em --corpos vai o pedido inteiro, um arquivo por volta. A chave
que chegar não é gravada.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MARCADOR = re.compile(r"CASO:([A-Za-z0-9_.-]+)")
FIM = "FIM DO ROTEIRO"


def textos(conteudo) -> str:
    """Texto escrito pelo usuário numa mensagem. O resultado de ferramenta fica de fora: ele repetiria marcadores."""
    if isinstance(conteudo, str):
        return conteudo
    return "\n".join(b.get("text", "") for b in conteudo or [] if isinstance(b, dict) and b.get("type") == "text")


def achar_caso(mensagens) -> tuple[str | None, int]:
    """(id do caso, quantas respostas do assistente já vieram depois do marcador)."""
    caso, volta = None, 0
    for m in mensagens or []:
        if m.get("role") == "user":
            achados = MARCADOR.findall(textos(m.get("content")))
            if achados and achados[-1] != caso:
                caso, volta = achados[-1], 0
        elif m.get("role") == "assistant" and caso:
            volta += 1
    return caso, volta


def ler_roteiro(pasta: str, caso: str | None):
    if not caso:
        return None
    try:
        with open(os.path.join(pasta, caso + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def blocos_da_resposta(pasta: str, corpo: dict, auxiliar: str = "ok") -> tuple[list[dict], str | None, int, str]:
    """(blocos, caso, volta, tipo), em que tipo é roteiro | fim | auxiliar."""
    caso, volta = achar_caso(corpo.get("messages"))
    roteiro = ler_roteiro(pasta, caso)
    if roteiro is None:
        return [{"type": "text", "text": auxiliar}], caso, volta, "auxiliar"
    if volta >= len(roteiro):
        # o pedido auxiliar também pode citar o marcador; quem oferece ferramenta é a conversa
        tipo = "fim" if corpo.get("tools") else "auxiliar"
        return [{"type": "text", "text": FIM if tipo == "fim" else auxiliar}], caso, volta, tipo
    oferecidas = {f.get("name") for f in corpo.get("tools") or []}
    if not oferecidas:
        return [{"type": "text", "text": auxiliar}], caso, volta, "auxiliar"
    return [{"type": "tool_use", "id": f"toolu_{'livre_' if c.get('livre') else ''}{caso}_{volta}_{i}", "name": c["nome"], "input": c.get("entrada") or {}}
            for i, c in enumerate(roteiro[volta])], caso, volta, "roteiro"


def eventos(blocos: list[dict], modelo: str) -> list[tuple[str, dict]]:
    """A mesma resposta, no formato de eventos do streaming."""
    parada = "tool_use" if any(b["type"] == "tool_use" for b in blocos) else "end_turn"
    msg = mensagem([], modelo)
    msg.update(stop_reason=None)
    saida: list[tuple[str, dict]] = [("message_start", {"type": "message_start", "message": msg})]
    for i, b in enumerate(blocos):
        if b["type"] == "tool_use":
            inicio, delta = dict(b, input={}), {"type": "input_json_delta", "partial_json": json.dumps(b["input"], ensure_ascii=False)}
        else:
            inicio, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": b["text"]}
        saida += [("content_block_start", {"type": "content_block_start", "index": i, "content_block": inicio}),
                  ("content_block_delta", {"type": "content_block_delta", "index": i, "delta": delta}),
                  ("content_block_stop", {"type": "content_block_stop", "index": i})]
    saida += [("message_delta", {"type": "message_delta", "delta": {"stop_reason": parada, "stop_sequence": None},
                                 "usage": {"output_tokens": 1}}),
              ("message_stop", {"type": "message_stop"})]
    return saida


_n = 0
_trava = threading.Lock()


def mensagem(blocos: list[dict], modelo: str) -> dict:
    global _n
    with _trava:
        _n += 1
        n = _n
    return {"id": f"msg_falsa_{n}", "type": "message", "role": "assistant", "model": modelo, "content": blocos,
            "stop_reason": "tool_use" if any(b["type"] == "tool_use" for b in blocos) else "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1,
                                             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}


class Pedido(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def anotar(self, **campos):
        if not self.server.registro:
            return
        linha = json.dumps({"ts": round(time.time(), 3), "metodo": self.command, "caminho": self.path, **campos}, ensure_ascii=False)
        with _trava, open(self.server.registro, "a", encoding="utf-8") as f:
            f.write(linha + "\n")

    def responder_json(self, codigo: int, corpo: dict):
        b = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def do_HEAD(self):
        self.anotar()
        self.responder_json(200, {})

    def do_GET(self):
        self.anotar()
        if self.path.split("?")[0].rstrip("/") == "/v1/models":
            return self.responder_json(200, {"data": [], "has_more": False, "first_id": None, "last_id": None})
        self.nao_existe()

    def nao_existe(self):
        self.responder_json(404, {"type": "error", "error": {"type": "not_found_error", "message": f"api falsa: {self.path}"}})

    def do_POST(self):
        bruto = self.rfile.read(int(self.headers.get("content-length") or 0))
        rota = self.path.split("?")[0]
        try:
            corpo = json.loads(bruto or b"{}")
        except ValueError:
            self.anotar(erro="JSON inválido")
            return self.responder_json(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "JSON inválido"}})
        if rota == "/v1/messages/count_tokens":
            self.anotar()
            return self.responder_json(200, {"input_tokens": max(1, len(bruto) // 4)})
        if rota != "/v1/messages":
            self.anotar()
            return self.nao_existe()
        blocos, caso, volta, tipo = blocos_da_resposta(self.server.roteiros, corpo, self.server.auxiliar)
        modelo = str(corpo.get("model") or "falso")
        if self.server.corpos and caso:
            with open(os.path.join(self.server.corpos, f"{caso}.{volta}.{tipo}.json"), "w", encoding="utf-8") as f:
                json.dump(corpo, f, ensure_ascii=False)
        self.anotar(caso=caso, volta=volta, tipo=tipo, modelo=modelo, stream=bool(corpo.get("stream")),
                    ferramentas=[f.get("name") for f in corpo.get("tools") or []],
                    sistema=(textos(corpo.get("system")) or "")[:160])
        if not corpo.get("stream"):
            return self.responder_json(200, mensagem(blocos, modelo))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.send_header("connection", "close")
        self.end_headers()
        for nome, dados in eventos(blocos, modelo):
            self.wfile.write(f"event: {nome}\ndata: {json.dumps(dados, ensure_ascii=False)}\n\n".encode())
        self.wfile.flush()
        self.close_connection = True


def servir(roteiros: str, porta: int = 0, registro: str | None = None, auxiliar: str = "ok",
           corpos: str | None = None) -> ThreadingHTTPServer:
    s = ThreadingHTTPServer(("127.0.0.1", porta), Pedido)
    s.daemon_threads = True
    s.roteiros, s.registro, s.auxiliar, s.corpos = roteiros, registro, auxiliar, corpos
    return s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--roteiros", required=True)
    ap.add_argument("--porta", type=int, default=0)
    ap.add_argument("--registro")
    ap.add_argument("--corpos")
    ap.add_argument("--porta-em", help="grava a porta escolhida neste arquivo")
    ap.add_argument("--auxiliar", default="ok", help="texto das respostas auxiliares")
    a = ap.parse_args()
    s = servir(a.roteiros, a.porta, a.registro, a.auxiliar, a.corpos)
    if a.porta_em:
        with open(a.porta_em + ".novo", "w") as f:
            f.write(str(s.server_address[1]))
        os.replace(a.porta_em + ".novo", a.porta_em)
    print(f"api falsa em http://127.0.0.1:{s.server_address[1]}", file=sys.stderr, flush=True)
    s.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
