#!/usr/bin/env python3
"""Caminho do resultado de bench aceito como referência, ou nada se ainda não há um.

    python3 tools/ci-aceito.py github lite          # lê docs/bench/aceitos.json: {"github": {"lite": "arquivo.json"}}

Sai 1 se o aceitos.json existe mas aponta para arquivo que não existe: referência perdida não vira "sem referência".
"""
import json
import sys
from pathlib import Path


def aceito(pasta: Path, maquina: str, perfil: str):
    indice = pasta / "aceitos.json"
    if not indice.exists():
        return None
    nome = json.loads(indice.read_text(encoding="utf-8")).get(maquina, {}).get(perfil)
    if not nome:
        return None
    arq = pasta / nome
    if not arq.is_file():
        raise SystemExit(f"{indice}: {maquina}/{perfil} aponta para {nome}, que não existe")
    return arq


if __name__ == "__main__":
    achado = aceito(Path(__file__).resolve().parent.parent / "docs" / "bench", *sys.argv[1:3])
    if achado:
        print(achado)
