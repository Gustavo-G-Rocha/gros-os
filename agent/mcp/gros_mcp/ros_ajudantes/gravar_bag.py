#!/usr/bin/env python3
"""Grava um bag em mcap e para sozinho no tamanho, no tempo ou quando o disco aperta (ros_bag do gros-mcp; ADR 0034).

    python3 gravar_bag.py PASTA --mb 2048 --segundos 300 --sobra-mb 2048 (--tudo | TOPICO...)

O `ros2 bag record` sabe dividir o arquivo por tamanho, mas não parar. Aqui ele é filho: para com SIGINT, que fecha o mcap
com índice. A última linha da saída é um JSON com o motivo.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time

FECHAR_S = 4            # a tarefa do gros-mcp espera 5 s depois do SIGTERM


def tamanho(pasta: str) -> int:
    total = 0
    for raiz, _, nomes in os.walk(pasta):
        for n in nomes:
            try:
                total += os.path.getsize(os.path.join(raiz, n))
            except OSError:
                pass
    return total


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta")
    ap.add_argument("topicos", nargs="*")
    ap.add_argument("--tudo", action="store_true")
    ap.add_argument("--mb", type=int, required=True)
    ap.add_argument("--segundos", type=int, required=True)
    ap.add_argument("--sobra-mb", type=int, required=True)
    a = ap.parse_args(argv)
    motivo = ""

    def pedido(*_):
        nonlocal motivo
        motivo = motivo or "parada"
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, pedido)
    # cache pequeno: é o que o arquivo pode passar do limite, e o que se perde se a máquina cair
    cmd = ["ros2", "bag", "record", "--storage", "mcap", "--output", a.pasta, "--max-cache-size", str(16 * 2**20)]
    p = subprocess.Popen(cmd + (["--all-topics"] if a.tudo else ["--topics", *a.topicos]), stdin=subprocess.DEVNULL)
    inicio = time.monotonic()
    while p.poll() is None and not motivo:
        time.sleep(0.5)
        if tamanho(a.pasta) >= a.mb * 2**20:
            motivo = "tamanho"
        elif time.monotonic() - inicio >= a.segundos:
            motivo = "tempo"
        elif shutil.disk_usage(os.path.dirname(a.pasta)).free < a.sobra_mb * 2**20:
            motivo = "disco"
    caiu = p.poll()
    if caiu is None:
        p.send_signal(signal.SIGINT)
        try:
            p.wait(timeout=FECHAR_S if motivo == "parada" else 60)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    completo = os.path.isfile(os.path.join(a.pasta, "metadata.yaml"))
    print(json.dumps({"parou_por": motivo or "o ros2 bag saiu sozinho", "mb": round(tamanho(a.pasta) / 2**20, 1),
                      "segundos": round(time.monotonic() - inicio), "completo": completo}, ensure_ascii=False), flush=True)
    return 0 if completo and motivo else 1


if __name__ == "__main__":
    sys.exit(main())
