"""Versão de linguagem por projeto, com o mise do gros-dev-web (plano 5.5, `dev_versao_instalar`; ADR 0047 e 0050)."""
from __future__ import annotations

import os
import re
import tomllib

from ..registro import ErroFerramenta, ferramenta, texto
from . import _admin as adm
from . import _comum as c

# só as que o próprio mise baixa prontas: um nome livre poderia ser um plugin de terceiro, que é código rodando na instalação
LINGUAGENS = ["node", "python", "java", "go", "rust", "elixir", "erlang", "deno"]
VERSAO = r"^[A-Za-z0-9][A-Za-z0-9._+-]*$"
JA_FIXAM = {"node": (".nvmrc", ".node-version"), "python": (".python-version",), "java": (".java-version",), "go": (".go-version",)}


def _nome_da_tarefa(projeto: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", os.path.basename(projeto).lower()).strip("-")
    return ("versao-" + base)[:40].rstrip("-")


def _como_voltar(projeto: str, fixa: str, linguagem: str) -> dict:
    """Para o `gros changes undo`: a versão que estava fixada. Sem uma só, escrita de um jeito que a ferramenta aceita, a versão
    fica vazia (não há como voltar por aqui) e vai o arquivo como era, para o dono ver."""
    era = c.ler(fixa, 5000)
    try:
        versao = tomllib.loads(era or "")["tools"][linguagem]
    except (tomllib.TOMLDecodeError, KeyError, TypeError):
        versao = None
    if isinstance(versao, str) and re.fullmatch(VERSAO, versao) and len(versao) <= 40:
        return {"caminho": projeto, "linguagem": linguagem, "versao": versao}
    return {"caminho": projeto, "linguagem": linguagem, "versao": None, "arquivo": fixa, "conteudo": era}


@ferramenta("dev_versao_instalar", "Versão de linguagem do projeto",
            "Baixa uma versão de Node, Python, Java, Go, Rust, Elixir, Erlang ou Deno e a fixa no mise.toml do projeto; o sistema e os outros projetos "
            "não mudam. Demora: volta na hora e se acompanha com acao=estado.", "sistema",
            {"acao": texto("O que fazer.", enum=["instalar", "estado", "parar"], default="instalar"),
             "caminho": texto("Pasta do projeto, dentro da pasta pessoal.", r"^[^-]", maximo=300),
             "linguagem": texto("Qual linguagem (em instalar).", enum=LINGUAGENS),
             "versao": texto("Versão (24, 3.13.2, temurin-21, lts, latest).", VERSAO, maximo=40)},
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
    ctx.guardar_anterior(_como_voltar(projeto, fixa, a["linguagem"]))
    r = ctx.tarefa("iniciar", tarefa, ["mise", "use", "--path", fixa, f"{a['linguagem']}@{a['versao']}"], memoria="50%", limite_s=3600, pasta=projeto)
    outros = [x for x in JA_FIXAM.get(a["linguagem"], ()) if os.path.exists(os.path.join(projeto, x))]
    return {**r, "projeto": projeto, "arquivo": fixa, "resumo": f"{a['linguagem']} {a['versao']} em {projeto}",
            "como_usar": "terminal novo dentro da pasta, com a troca ligada (gros dev web preparar), ou: mise exec -- <comando>",
            **({"atencao": f"o projeto também tem {', '.join(outros)}: o mise.toml passa a valer no lugar"} if outros else {})}
