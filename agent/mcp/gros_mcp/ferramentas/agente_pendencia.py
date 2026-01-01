"""Deixar uma decisão para o dono (plano 5.5, "Agente"; ADR 0033). Só anota: por isso é leitura no portão."""
from __future__ import annotations

import re
import unicodedata

from .. import auditoria
from ..registro import ErroFerramenta, ferramenta, inteiro, lista, texto
from . import _comum as c

NOME = "agente_pendencia"
MAX_ABERTAS = 15
RE_CREDENCIAL = re.compile(r"\b(senhas?|passwords?|passphrases?|tokens?|credencia(l|is)|credentials?|segredos?|secrets?|api[ _-]?keys?|"
                           r"chaves? (privadas?|secretas?|ssh|de (api|acesso|ssh))|codigos? de (verificacao|acesso|seguranca|login)|"
                           r"(numero|dados) do cartao|2fa|otp|pin d[eoa] (banco|cartao|celular|chip))\b")


def _simples(t: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 -]", " ", unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()).split())


@ferramenta(NOME, "Deixar uma decisão para o dono",
            "Registra uma pergunta que só o dono pode responder, com 2 a 4 opções e a que você sugere. Aparece no 'gros agent "
            "status' e no widget. A mesma pergunta não é registrada duas vezes. Nunca use para pedir senha, token ou chave.",
            "leitura",
            {"pergunta": texto("A decisão, numa frase que o dono entenda.", minimo=10, maximo=160),
             "opcoes": lista("As opções, cada uma dizendo o que acontece.", texto("Opção.", minimo=2, maximo=70), 2, 4),
             "sugestao": inteiro("Número da opção que você sugere (a primeira é 1).", 1, 4),
             "porque": texto("Por que você sugere essa.", minimo=5, maximo=120)}, ["pergunta", "opcoes", "sugestao", "porque"])
def agente_pendencia(a, ctx):
    if a["sugestao"] > len(a["opcoes"]):
        raise ErroFerramenta(f"a sugestão é a opção {a['sugestao']}, mas só há {len(a['opcoes'])}")
    letras = "ABCD"
    resumo = (a["pergunta"] + " " + " ".join(f"{letras[i]}) {o}" for i, o in enumerate(a["opcoes"]))
              + f". Sugiro {letras[a['sugestao'] - 1]}: {a['porque']}")
    if RE_CREDENCIAL.search(_simples(resumo)) or c.sem_credencial(resumo) != resumo:
        raise ErroFerramenta("recusado: pendência não pede nem carrega senha, token, chave ou código (plano 5.12). Se falta um "
                             "login, diga em qual programa o dono precisa entrar.")
    chave = _simples(a["pergunta"])
    iguais = auditoria._abertas(NOME, chave)
    if iguais and iguais[0].get("resumo") == resumo:
        return {"pendencia": iguais[0]["id"], "ja_existia": True, "resumo": "pergunta que já esperava o dono"}
    if not iguais:
        abertas = [p for p in auditoria.registro.pendencias(auditoria.registro.ler(sistema=False, giros=1))
                   if p.get("ferramenta") == "mcp__gros__" + NOME]
        if len(abertas) >= MAX_ABERTAS:
            raise ErroFerramenta(f"já há {len(abertas)} perguntas esperando o dono: mostre a ele as que existem antes de criar outra")
    else:                                            # a mesma pergunta com outras opções toma o lugar da antiga
        auditoria.resolver_pendencia(NOME, chave, "trocada pela versão nova da mesma pergunta")
    pid = ctx.pendencia(resumo, chave)
    return {"pendencia": pid, "ja_existia": False, "resumo": "pergunta deixada para o dono: " + a["pergunta"],
            "proximo": "siga com o que não depende da resposta e conte ao dono que ficou essa pergunta"}
