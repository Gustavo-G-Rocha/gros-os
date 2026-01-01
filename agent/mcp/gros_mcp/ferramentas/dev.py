"""Desenvolvimento: versões de linguagens e ferramentas ativas (plano 5.5, "dev_versoes"). Leitura."""
from __future__ import annotations

import glob
import os
import re
from concurrent.futures import ThreadPoolExecutor

from .. import executar
from ..registro import ferramenta
from . import _comum as c

FERRAMENTAS = [
    ("python3", ["--version"]), ("uv", ["--version"]), ("pipx", ["--version"]),
    ("gcc", ["--version"]), ("g++", ["--version"]), ("clang", ["--version"]), ("cmake", ["--version"]),
    ("ninja", ["--version"]), ("make", ["--version"]), ("gdb", ["--version"]),
    ("node", ["--version"]), ("npm", ["--version"]), ("tsc", ["--version"]),
    ("java", ["-version"]), ("javac", ["-version"]), ("dotnet", ["--version"]),
    ("elixir", ["--version"]), ("erl", ["-noshell", "-eval", 'io:format("OTP ~s~n",[erlang:system_info(otp_release)]),halt().']),
    ("rustc", ["--version"]), ("cargo", ["--version"]), ("go", ["version"]),
    ("arduino-cli", ["version"]), ("pio", ["--version"]), ("avr-gcc", ["--version"]),
    ("colcon", ["--help"]), ("git", ["--version"]), ("docker", ["--version"]), ("distrobox", ["--version"]),
]


# uv, cargo e pipx se instalam na conta do usuário, fora do PATH do servidor. O que está ali é mostrado, mas não
# executado: a pasta é gravável pelo próprio agente, e esta leitura roda sem pergunta e fora da sandbox do Bash
PASTAS_DO_USUARIO = (".local/bin", ".cargo/bin")


def na_conta(nome: str) -> str | None:
    casa = os.path.expanduser("~")
    candidatos = (os.path.join(casa, p, nome) for p in PASTAS_DO_USUARIO)
    return next((x for x in candidatos if os.path.isfile(x) and os.access(x, os.X_OK)), None)


def _primeira(texto: str) -> str | None:
    for linha in texto.splitlines():
        l = linha.strip()
        if l and not l.lower().startswith(("picked up", "warning", "usage")):
            return c.cortar(l, 120)
    return None


@ferramenta("dev_versoes", "Versões de linguagens",
            "Versões ativas de Python, uv, GCC/Clang, CMake, Node, Java, .NET, Elixir/Erlang, Rust, Go, Arduino CLI, "
            "PlatformIO, git e Docker, com o caminho de cada um, e as versões alternativas instaladas (Python, Java, GCC). O que "
            "está só na conta do usuário (~/.local/bin, ~/.cargo/bin) aparece com o caminho e sem a versão.", "leitura", timeout=60)
def dev_versoes(a, ctx):
    def uma(item):
        nome, args = item
        caminho = executar.achar(nome)
        if not caminho:
            conta = na_conta(nome)
            return nome, {"caminho": conta, "versao": None, "ver_com": " ".join([nome, *args])} if conta else None
        if nome == "colcon":
            return nome, {"caminho": caminho, "versao": "instalado"}
        r = ctx.rodar([nome, *args], timeout=10)
        return nome, {"caminho": caminho, "versao": _primeira(r.out) or _primeira(r.err)}

    with ThreadPoolExecutor(max_workers=6) as ex:
        resultados = dict(ex.map(uma, FERRAMENTAS))
    ativos = {n: v for n, v in resultados.items() if v}
    alternativas = {
        "python": sorted({os.path.basename(p) for p in glob.glob("/usr/bin/python3.*") if re.match(r".*/python3\.\d+$", p)}),
        "gcc": sorted({os.path.basename(p) for p in glob.glob("/usr/bin/gcc-[0-9]*") if re.match(r".*/gcc-\d+$", p)}),
        "java": sorted(os.path.basename(p) for p in glob.glob("/usr/lib/jvm/*") if os.path.isdir(p) and not os.path.islink(p)),
        "dotnet": sorted(os.path.basename(p) for p in glob.glob("/usr/lib/dotnet/sdk/*")),
    }
    return {"ativos": ativos, "ausentes": sorted(n for n, v in resultados.items() if not v),
            "alternativas": {k: v for k, v in alternativas.items() if v},
            "dica": "não use pip global: o Python do sistema é do ROS — use uv"
                    + (" ou /opt/gros/pydata" if os.path.isdir("/opt/gros/pydata") else "")}
