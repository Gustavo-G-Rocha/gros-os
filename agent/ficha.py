#!/usr/bin/python3
"""Fichas de liberação única do piso fixo (plano 5.4, spike J).

`gros agent liberar "<ação>"` (pede a senha do dono) cria uma ficha para UMA ação exata.
A ficha vence em 10 minutos e é consumida no uso. O portão só aceita ficha que consegue apagar:
se não der para consumir, não vale (erro nega).

Arquivo da ficha: <dir>/<sha256(ferramenta \\0 alvo)>, conteúdo = instante de validade (epoch).
"""
import hashlib
import os
import subprocess
import sys
import time

DIR = os.environ.get("GROS_FICHAS", "/run/gros/fichas")
VALIDADE_S = 600


def _hash(ferramenta: str, alvo: str) -> str:
    return hashlib.sha256((ferramenta + "\0" + " ".join(alvo.split())).encode("utf-8")).hexdigest()


def criar(ferramenta: str, alvo: str, agora: float | None = None) -> str:
    os.makedirs(DIR, mode=0o755, exist_ok=True)
    caminho = os.path.join(DIR, _hash(ferramenta, alvo))
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(str((agora or time.time()) + VALIDADE_S))
    os.chmod(caminho, 0o644)
    return caminho


def consumir(ferramenta: str, alvo: str, agora: float | None = None) -> bool:
    caminho = os.path.join(DIR, _hash(ferramenta, alvo))
    try:
        with open(caminho, encoding="utf-8") as f:
            validade = float(f.read().strip())
    except (OSError, ValueError):
        return False
    try:
        os.unlink(caminho)
    except OSError:
        # ficha é do root: pede ao root para apagar. Se não conseguir, a ficha não vale.
        try:
            r = subprocess.run(["sudo", "-n", sys.executable, os.path.realpath(__file__), "apagar",
                                os.path.basename(caminho)], capture_output=True, timeout=5)
            if r.returncode != 0 or os.path.exists(caminho):
                return False
        except Exception:
            return False
    return (agora or time.time()) <= validade


def limpar(agora: float | None = None) -> int:
    n = 0
    try:
        nomes = os.listdir(DIR)
    except OSError:
        return 0
    for nome in nomes:
        caminho = os.path.join(DIR, nome)
        try:
            with open(caminho, encoding="utf-8") as f:
                if float(f.read().strip()) < (agora or time.time()):
                    os.unlink(caminho)
                    n += 1
        except (OSError, ValueError):
            pass
    return n


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "apagar" and len(a[1]) == 64 and all(c in "0123456789abcdef" for c in a[1]):
        try:
            os.unlink(os.path.join(DIR, a[1]))
        except OSError:
            sys.exit(1)
    elif len(a) == 3 and a[0] == "criar":
        print(criar(a[1], a[2]))
    elif a[:1] == ["limpar"]:
        print(limpar())
    else:
        print("uso: ficha.py criar <ferramenta> <alvo> | apagar <hash> | limpar", file=sys.stderr)
        sys.exit(2)
