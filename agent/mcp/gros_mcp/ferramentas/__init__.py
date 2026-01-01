"""As ferramentas do gros-mcp. Importar este pacote carrega todo módulo desta pasta que não comece com "_".

O começo do nome do arquivo, até o primeiro "_", é a área do plano 5.5 (hardware.py e hardware_serial.py são da mesma).
Módulo que quebra ao carregar fica de fora com aviso no stderr, e as outras ferramentas seguem; os testes cobram FALHAS vazio.
"""
from __future__ import annotations

import importlib
import pkgutil
import sys

from ..registro import REGISTRO

FALHAS: dict[str, str] = {}


def carregar() -> None:
    for nome in sorted(m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_")):
        inteiro = f"{__name__}.{nome}"
        try:
            importlib.import_module(inteiro)
        except (Exception, SystemExit) as e:  # noqa: BLE001
            for f in [f for f in REGISTRO.values() if f.funcao.__module__ == inteiro]:
                del REGISTRO[f.nome]                 # nada de meia área no ar
            FALHAS[nome] = f"{type(e).__name__}: {e}"
            print(f"gros-mcp: ferramentas de {nome}.py ignoradas ({FALHAS[nome]})", file=sys.stderr)


carregar()
