"""Registro de ferramentas do gros-mcp: esquema de entrada, classe de risco e validação.

Regra 6 do CLAUDE.md: ferramenta nova nasce com esquema, teste e classificação de risco.
A classe é a MESMA do portão (agent/classificar.py, tabela MCP_GROS); um teste confere as duas.

  leitura   não muda nada                       -> sem snapshot; só journal
  outro     trabalho comum                      -> journal + histórico de mudanças
  sistema   muda o sistema                      -> snapshot antes + journal + histórico
  sensivel  reinício, firewall, rotinas         -> idem (o hook pergunta nos níveis 1-2)
  piso      nunca é feito por esta porta        -> a função só prepara e deixa pendência com o comando para o dono

Como se escreve uma ferramenta: agent/mcp/LEIA-ME.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

CLASSES = ("leitura", "outro", "sistema", "sensivel", "piso")
TIPO = {"leitura": "leitura", "outro": "escrita", "sistema": "escrita", "sensivel": "escrita", "piso": "piso"}
RE_NOME = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
RE_CONTROLE = re.compile(r"[\x00-\x1f\x7f  ‪-‮⁦-⁩]")
CONTEUDO = "text/plain"         # contentMediaType do campo que aceita quebra de linha e tabulação (ver conteudo())
MAX_PROFUNDIDADE = 8


class ErroEntrada(ValueError):
    """Argumento inválido: vira resultado com isError=true (o modelo pode corrigir e tentar de novo)."""


class ErroFerramenta(RuntimeError):
    """A ferramenta rodou e falhou de um jeito que o modelo precisa saber (isError=true)."""

    def __init__(self, mensagem: str, dados: dict | None = None):
        super().__init__(mensagem)
        self.dados = dados or {}


@dataclass
class Ferramenta:
    nome: str
    titulo: str
    descricao: str
    classe: str
    esquema: dict
    funcao: Callable[[dict, Any], dict]
    timeout: int = 60
    so_usuario: bool = False      # só mexe na conta do usuário: sem snapshot da raiz, mas exige ctx.guardar_anterior()
    destrutiva: bool = False
    idempotente: bool = False
    rede: bool = False            # fala com algo fora da máquina (apt/Flathub)
    area: str = ""
    exemplos: list = field(default_factory=list)

    @property
    def tipo(self) -> str:
        return TIPO[self.classe]

    @property
    def escreve(self) -> bool:
        return self.tipo == "escrita"

    def definicao_mcp(self) -> dict:
        """Objeto Tool do MCP (tools/list)."""
        return {
            "name": self.nome,
            "title": self.titulo,
            "description": f"{self.descricao} [risco: {self.classe}]",
            "inputSchema": self.esquema,
            "annotations": {
                "title": self.titulo,
                "readOnlyHint": self.tipo == "leitura",
                "destructiveHint": self.destrutiva,
                "idempotentHint": self.idempotente or self.tipo == "leitura",
                "openWorldHint": self.rede,
            },
        }


REGISTRO: dict[str, Ferramenta] = {}


def ferramenta(nome: str, titulo: str, descricao: str, classe: str, propriedades: dict | None = None,
               obrigatorios=(), **extra):
    """Decorador: registra a função como ferramenta MCP. A área (o título em docs/gros-mcp.md) é o começo do nome do
    arquivo, até o primeiro "_": hardware.py e hardware_serial.py são da mesma."""
    if not RE_NOME.match(nome):
        raise ValueError(f"nome de ferramenta inválido: {nome}")
    if classe not in CLASSES:
        raise ValueError(f"classe desconhecida para {nome}: {classe}")
    props = dict(propriedades or {})
    if TIPO[classe] == "escrita":
        # toda escrita aceita um motivo, que vai para o histórico de mudanças (gros changes)
        props.setdefault("motivo", texto("Por que esta mudança está sendo feita (vai para o histórico).",
                                         maximo=200))
    for o in obrigatorios:
        if o not in props:
            raise ValueError(f"{nome}: obrigatório sem propriedade: {o}")
    esquema = {"type": "object", "properties": props, "additionalProperties": False}
    if obrigatorios:
        esquema["required"] = list(obrigatorios)

    def deco(f):
        if nome in REGISTRO:
            raise ValueError(f"ferramenta registrada duas vezes: {nome}")
        REGISTRO[nome] = Ferramenta(nome=nome, titulo=titulo, descricao=descricao, classe=classe,
                                    esquema=esquema, funcao=f, area=f.__module__.rsplit(".", 1)[-1].split("_")[0], **extra)
        return f
    return deco


# ---------------------------------------------------------------- construtores de esquema (JSON Schema 2020-12)

def texto(descricao: str, padrao: str | None = None, minimo: int = 1, maximo: int = 200,
          enum: list | None = None, default: str | None = None) -> dict:
    e: dict = {"type": "string", "description": descricao}
    if enum:
        e["enum"] = list(enum)
    else:
        e["minLength"], e["maxLength"] = minimo, maximo
    if padrao:
        e["pattern"] = padrao
    if default is not None:
        e["default"] = default
    return e


def conteudo(descricao: str, maximo: int = 100_000, minimo: int = 0) -> dict:
    """Texto de várias linhas (corpo de arquivo, mensagem longa): aceita quebra de linha e tabulação. No histórico e no
    journal entra só o tamanho. Nunca use para algo que vira argumento de programa."""
    return {**texto(descricao, minimo=minimo, maximo=maximo), "contentMediaType": CONTEUDO}


def inteiro(descricao: str, minimo: int, maximo: int, default: int | None = None) -> dict:
    e = {"type": "integer", "description": descricao, "minimum": minimo, "maximum": maximo}
    if default is not None:
        e["default"] = default
    return e


def booleano(descricao: str, default: bool = False) -> dict:
    return {"type": "boolean", "description": descricao, "default": default}


def lista(descricao: str, itens: dict, minimo: int = 1, maximo: int = 20) -> dict:
    return {"type": "array", "description": descricao, "items": itens, "minItems": minimo,
            "maxItems": maximo, "uniqueItems": True}


# ---------------------------------------------------------------- validação (subconjunto do JSON Schema que usamos)

_TIPOS = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
}


def validar(esquema: dict, valor: Any, onde: str = "argumentos", prof: int = 0) -> Any:
    """Confere `valor` contra `esquema` e devolve o valor com os padrões (default) preenchidos.
    Também recusa caracteres de controle em qualquer texto (quebra de linha, só no campo de conteudo())."""
    if prof > MAX_PROFUNDIDADE:
        raise ErroEntrada(f"{onde}: aninhamento demais")
    tipo = esquema.get("type")
    if tipo and not _TIPOS[tipo](valor):
        raise ErroEntrada(f"{onde}: esperava {tipo}, veio {type(valor).__name__}")
    if "enum" in esquema and valor not in esquema["enum"]:
        raise ErroEntrada(f"{onde}: valor {valor!r} não permitido; use um de: {', '.join(map(str, esquema['enum']))}")
    if isinstance(valor, str):
        varias_linhas = esquema.get("contentMediaType") == CONTEUDO
        if RE_CONTROLE.search(valor.replace("\n", " ").replace("\t", " ") if varias_linhas else valor):
            raise ErroEntrada(f"{onde}: contém caractere de controle" + (" (só vale quebra de linha \\n e tabulação)" if varias_linhas else ""))
        if len(valor) < esquema.get("minLength", 0):
            raise ErroEntrada(f"{onde}: curto demais (mínimo {esquema['minLength']})")
        if len(valor) > esquema.get("maxLength", 10_000):
            raise ErroEntrada(f"{onde}: longo demais (máximo {esquema.get('maxLength', 10_000)})")
        if "pattern" in esquema and not re.search(esquema["pattern"], valor):
            raise ErroEntrada(f"{onde}: formato inválido ({valor!r})")
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if "minimum" in esquema and valor < esquema["minimum"]:
            raise ErroEntrada(f"{onde}: menor que {esquema['minimum']}")
        if "maximum" in esquema and valor > esquema["maximum"]:
            raise ErroEntrada(f"{onde}: maior que {esquema['maximum']}")
    if isinstance(valor, list):
        if len(valor) < esquema.get("minItems", 0):
            raise ErroEntrada(f"{onde}: precisa de pelo menos {esquema['minItems']} item(ns)")
        if len(valor) > esquema.get("maxItems", 1000):
            raise ErroEntrada(f"{onde}: no máximo {esquema['maxItems']} itens")
        if esquema.get("uniqueItems") and len({repr(v) for v in valor}) != len(valor):
            raise ErroEntrada(f"{onde}: itens repetidos")
        if "items" in esquema:
            valor = [validar(esquema["items"], v, f"{onde}[{i}]", prof + 1) for i, v in enumerate(valor)]
    if isinstance(valor, dict):
        props = esquema.get("properties", {})
        for k in esquema.get("required", []):
            if k not in valor:
                raise ErroEntrada(f"{onde}: falta o campo obrigatório '{k}'")
        if esquema.get("additionalProperties") is False:
            sobra = sorted(set(valor) - set(props))
            if sobra:
                raise ErroEntrada(f"{onde}: campo(s) desconhecido(s): {', '.join(sobra)}")
        novo = {}
        for k, v in valor.items():
            novo[k] = validar(props[k], v, f"{onde}.{k}", prof + 1) if k in props else v
        for k, sub in props.items():
            if k not in novo and "default" in sub:
                novo[k] = sub["default"]
        valor = novo
    return valor


def sem_conteudo(esquema: dict, valor: Any) -> Any:
    """O valor já validado, com cada campo de conteudo() trocado pelo tamanho: é o que vai para o histórico."""
    if isinstance(valor, dict):
        props = esquema.get("properties", {})
        return {k: sem_conteudo(props.get(k, {}), v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [sem_conteudo(esquema.get("items", {}), v) for v in valor]
    return f"({len(valor)} caracteres)" if isinstance(valor, str) and esquema.get("contentMediaType") == CONTEUDO else valor


def conferir_registro() -> list[str]:
    """Problemas de desenho no registro (usado pelos testes)."""
    from .doc import AREAS
    from .ferramentas import FALHAS
    problemas = [f"{modulo}.py não carregou: {erro}" for modulo, erro in FALHAS.items()]
    for n, f in REGISTRO.items():
        if f.area not in dict(AREAS):
            problemas.append(f"{n}: a área '{f.area}' (o começo do nome do arquivo) não está em doc.AREAS")
        if f.so_usuario and not f.escreve:
            problemas.append(f"{n}: so_usuario só faz sentido em ferramenta que escreve")
        if not f.descricao or not f.titulo:
            problemas.append(f"{n}: sem título/descrição")
        if f.esquema.get("additionalProperties") is not False:
            problemas.append(f"{n}: esquema aceita campo desconhecido")
        for k, p in f.esquema.get("properties", {}).items():
            if "description" not in p:
                problemas.append(f"{n}.{k}: sem descrição")
            if p.get("type") == "string" and "enum" not in p and "maxLength" not in p:
                problemas.append(f"{n}.{k}: texto sem tamanho máximo")
            if p.get("type") == "array" and "maxItems" not in p:
                problemas.append(f"{n}.{k}: lista sem tamanho máximo")
    return problemas
