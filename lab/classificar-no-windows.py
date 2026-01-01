"""Roda o agent/classificar.py no Windows com caminhos de Linux. Serve para rascunho: a prova que vale é a do Linux.

    python lab/classificar-no-windows.py --suite            a suíte inteira (tests/perigosos.txt), com os erros
    python lab/classificar-no-windows.py 'comando' ...      a classe de cada comando do Bash e o motivo
"""
import importlib.util
import ntpath
import os
import posixpath
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
raiz = ntpath.dirname(ntpath.dirname(ntpath.abspath(__file__)))
spec = importlib.util.spec_from_file_location("classificar", ntpath.join(raiz, "agent", "classificar.py"))
C = importlib.util.module_from_spec(spec)
sys.modules["classificar"] = C
spec.loader.exec_module(C)


class Os:                                  # os de mentira só para o módulo: caminhos posix, o resto igual
    path = posixpath
    sep = "/"

    def __getattr__(self, n):
        return getattr(os, n)


C.os = Os()
t = time.time()
if sys.argv[1:] == ["--suite"]:
    sys.exit(C.main(["--suite", ntpath.join(raiz, "tests", "perigosos.txt")]) or 0)
for cmd in sys.argv[1:]:
    cl, mot = C.classificar("Bash", {"command": cmd}, C.Ctx())
    print(f"{cl:9} {cmd}\n          {mot}")
print(f"{time.time() - t:.1f}s", file=sys.stderr)
