#!/usr/bin/env python3
"""Roda a suíte do pytest em paralelo: um processo por arquivo de teste.

    python3 tests/rodar.py                       # tudo (é o que o "make teste" chama)
    python3 tests/rodar.py tests/test_mime.py    # só estes arquivos
    GROS_TESTE_PARALELO=1 python3 tests/rodar.py # em série

Cada arquivo roda no seu processo, então um teste com janela (Qt) que caia não leva os outros junto, e dois
arquivos nunca dividem QApplication, variável de ambiente ou módulo importado. Os mais lentos entram primeiro
(tempo da última rodada em build/tempos-dos-testes.json), para o total ficar perto do arquivo mais demorado.
Sai com 0 só se todos os arquivos passarem.

Teste pulado aparece no fim, com o motivo. Com GROS_PULOS_ACEITOS=tests/ci-pulos.txt (a CI usa), pulo cujo motivo não
está naquele arquivo reprova: ferramenta que falta no runner não pode virar teste que ninguém roda.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TEMPOS = RAIZ / "build" / "tempos-dos-testes.json"
RESUMO = re.compile(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected)")
PULO = re.compile(r"^SKIPPED \[(\d+)\] (\S+?)(?::\d+)?: (.*)$", re.M)
SEM_TESTE = 5       # código do pytest para "nenhum teste coletado"


def rodar(arquivo: Path) -> tuple[Path, int, str, float]:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", str(arquivo)],
                       cwd=RAIZ, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
    return arquivo, r.returncode, r.stdout, time.time() - t0


def pulos_fora_da_lista(pulos: list[tuple[str, str, str]], lista: Path) -> list[tuple[str, str, str]]:
    """Os pulos cujo motivo não contém nenhuma linha da lista (linha vazia e comentário não contam)."""
    aceitos = [l.strip() for l in lista.read_text(encoding="utf-8").splitlines() if l.strip() and l.strip()[0] != "#"]
    return [p for p in pulos if not any(a in p[2] for a in aceitos)]


def main() -> int:
    arquivos = [Path(a).resolve() for a in sys.argv[1:]] or sorted((RAIZ / "tests").glob("test_*.py"))
    faltam = [a for a in arquivos if not a.is_file()]
    if faltam:
        print("não existe:", *faltam, file=sys.stderr)
        return 2
    try:
        tempos = json.loads(TEMPOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tempos = {}
    arquivos.sort(key=lambda a: -tempos.get(a.name, 1e9))
    juntos = int(os.environ.get("GROS_TESTE_PARALELO") or os.cpu_count() or 1)
    total: dict[str, int] = {}
    ruins: list[tuple[Path, int, str]] = []
    pulos: list[tuple[str, str, str]] = []
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=max(1, juntos)) as fila:
        for fut in cf.as_completed([fila.submit(rodar, a) for a in arquivos]):
            arquivo, codigo, saida, durou = fut.result()
            tempos[arquivo.name] = round(durou, 1)
            linha = saida.strip().splitlines()[-1] if saida.strip() else "(sem saída)"
            for n, tipo in RESUMO.findall(linha):
                total[tipo.rstrip("s") if tipo.startswith("error") else tipo] = \
                    total.get(tipo.rstrip("s") if tipo.startswith("error") else tipo, 0) + int(n)
            pulos += PULO.findall(saida)
            bom = codigo in (0, SEM_TESTE)
            print(f"{'ok   ' if bom else 'FALHA'} {arquivo.name:36} {linha}", flush=True)
            if not bom:
                ruins.append((arquivo, codigo, saida))
    for arquivo, codigo, saida in ruins:
        print(f"\n{'=' * 30} {arquivo.name} (saiu com {codigo}) {'=' * 30}\n{saida}")
    for n, onde, motivo in sorted(pulos, key=lambda p: p[1:]):
        print(f"pulou {n:>2}  {onde}: {motivo}")
    aceitos = os.environ.get("GROS_PULOS_ACEITOS")
    fora = pulos_fora_da_lista(pulos, RAIZ / aceitos) if aceitos else []
    for _, onde, motivo in fora:
        print(f"FALHA pulo fora de {aceitos}: {onde}: {motivo}")
    try:
        TEMPOS.parent.mkdir(exist_ok=True)
        TEMPOS.write_text(json.dumps(tempos, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass
    partes = ", ".join(f"{n} {tipo}" for tipo, n in sorted(total.items(), key=lambda x: x[0] != "failed"))
    print(f"\n{'FALHOU' if ruins or fora else 'PASSOU'}: {partes or 'nada'} em {len(arquivos)} arquivos, {time.time() - t0:.0f} s")
    return 1 if ruins or fora else 0


if __name__ == "__main__":
    sys.exit(main())
