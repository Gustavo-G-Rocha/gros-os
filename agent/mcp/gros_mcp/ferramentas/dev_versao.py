"""Versão de linguagem por projeto, com o mise do gros-dev-web (plano 5.5, `dev_versao_instalar`; ADR 0047 e 0050)."""
from __future__ import annotations

import os
import re

from ..registro import ErroFerramenta, ferramenta, texto
from . import _admin as adm
from . import _comum as c

# só as que o próprio mise baixa prontas: um nome livre poderia ser um plugin de terceiro, que é código rodando na instalação
LINGUAGENS = ["node", "python", "java", "go", "rust", "elixir", "erlang", "deno"]
JA_FIXAM = {"node": (".nvmrc", ".node-version"), "python": (".python-version",), "java": (".java-version",), "go": (".go-version",)}


def _nome_da_tarefa(projeto: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", os.path.basename(projeto).lower()).strip("-")
    return ("versao-" + base)[:40].rstrip("-")


@ferramenta("dev_versao_instalar", "Versão de linguagem do projeto",
            "Baixa uma versão de Node, Python, Java, Go, Rust, Elixir, Erlang ou Deno e a fixa no mise.toml do projeto; o sistema e os outros projetos "
            "não mudam. Demora: volta na hora e se acompanha com acao=estado.", "sistema",
            {"acao": texto("O que fazer.", enum=["instalar", "estado", "parar"], default="instalar"),
             "caminho": texto("Pasta do projeto, dentro da pasta pessoal.", r"^[^-]", maximo=300),
             "linguagem": texto("Qual linguagem (em instalar).", enum=LINGUAGENS),
             "versao": texto("Versão (24, 3.13.2, temurin-21, lts, latest).", r"^[A-Za-z0-9][A-Za-z0-9._+-]*$", maximo=40)},
            ["caminho"], so_usuario=True, timeout=60, rede=True)
def dev_versao_instalar(a, ctx):
    projeto = adm.pasta_do_dono(a["caminho"])
    tarefa, fixa = _nome_da_tarefa(projeto), os.path.join(projeto, "mise.toml")
    if a["acao"] != "instalar":
        return ctx.tarefa(a["acao"], tarefa)
    if "linguagem" not in a or "versao" not in a:
        raise ErroFerramenta("diga a linguagem e a versão")
    if ctx.rodar(["mise", "--version"], timeout=15).ausente:
        raise ErroFerramenta("falta o mise, que vem no gros-dev-web: instale com pacote_instalar")
    ctx.guardar_anterior({"arquivo": fixa, "conteudo": c.ler(fixa, 5000)})
    r = ctx.tarefa("iniciar", tarefa, ["mise", "use", "--path", fixa, f"{a['linguagem']}@{a['versao']}"], memoria="50%", limite_s=3600, pasta=projeto)
    outros = [x for x in JA_FIXAM.get(a["linguagem"], ()) if os.path.exists(os.path.join(projeto, x))]
    return {**r, "projeto": projeto, "arquivo": fixa, "resumo": f"{a['linguagem']} {a['versao']} em {projeto}",
            "como_usar": "terminal novo dentro da pasta, com a troca ligada (gros dev web preparar), ou: mise exec -- <comando>",
            **({"atencao": f"o projeto também tem {', '.join(outros)}: o mise.toml passa a valer no lugar"} if outros else {})}
