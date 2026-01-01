#!/usr/bin/env python3
"""Arquivo de parâmetros do ROS 2 (YAML): ler e mudar sem perder comentário, ordem nem formato do que não mudou.

    python3 yaml_params.py '{"acao": "ler", "arquivo": "/…/nav2.yaml", "no": "/amcl", "nomes": ["max_particles"]}'
    python3 yaml_params.py '{"acao": "escrever", "arquivo": "/…/nav2.yaml", "no": "/amcl", "nome": "max_particles", "valor": "500"}'

Quem chama é o gros-mcp (ferramentas/ros_nav2.py), que já conferiu o caminho. Devolve um JSON; {"erro": …} quando não dá.
O PyYAML só diz onde cada valor está no texto; a troca é no texto. No fim o arquivo novo é relido e tem de dar exatamente os
dados pedidos: se não der (âncoras, formato exótico), nada é gravado.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

try:
    import yaml
except ImportError:
    yaml = None

PARAMS = "ros__parameters"


class Recusa(Exception):
    """Não dá para fazer, com o motivo em português."""


def iguais(a, b) -> bool:
    """Mesmos dados e mesmos tipos (para o ROS, 1 e 1.0 são parâmetros diferentes)."""
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


# ---------------------------------------------------------------- texto <-> dados

class _Despejo(yaml.SafeDumper if yaml else object):
    """Lista de valores simples numa linha só, como nos arquivos do Nav2."""


if yaml:
    _Despejo.add_representer(list, lambda d, v: d.represent_sequence(
        "tag:yaml.org,2002:seq", v, flow_style=all(isinstance(x, (str, int, float, bool)) for x in v)))
    # para o leitor de parâmetros do ROS, y e n soltos são booleanos; para o PyYAML, texto
    _Despejo.add_representer(str, lambda d, v: d.represent_scalar(
        "tag:yaml.org,2002:str", v, style="'" if v in ("y", "Y", "n", "N") else None))


def _linhas(valor) -> list[str]:
    linhas = yaml.dump(valor, Dumper=_Despejo, sort_keys=False, allow_unicode=True, width=10_000).splitlines()
    return linhas[:-1] if linhas[-1] == "..." else linhas


def _entrada(chave, valor, recuo: int) -> str:
    """`chave: valor` já recuado, sem a quebra do fim."""
    return "\n".join(" " * recuo + l for l in _linhas({chave: valor}))


def _fim(no) -> int:
    """Onde o valor acaba no texto. O bloco do PyYAML vai até o próximo símbolo, passando por cima dos comentários."""
    if isinstance(no, yaml.CollectionNode) and not no.flow_style and no.value:
        ultimo = no.value[-1]
        return _fim(ultimo[1] if isinstance(ultimo, tuple) else ultimo)
    return no.end_mark.index


def _fim_da_linha(texto: str, i: int) -> int:
    n = texto.find("\n", i)
    return len(texto) if n < 0 else n


def _mapa(no) -> bool:
    return isinstance(no, yaml.MappingNode) and not no.flow_style and bool(no.value)


def _diferencas(texto: str, no, velho, novo, renomear: dict, caminho: tuple, trocas: list) -> None:
    """Junta em `trocas` (início, fim, profundidade, texto novo) o que leva o mapa `no` de `velho` para `novo`."""
    fundo, vistas = len(caminho), set()
    for chave_no, valor_no in no.value:
        chave = yaml.safe_load(texto[chave_no.start_mark.index:chave_no.end_mark.index])
        nome = renomear.get((*caminho, chave), chave)
        vistas.add(nome)
        if nome not in novo:
            inicio = texto.rfind("\n", 0, chave_no.start_mark.index)
            trocas.append((max(inicio, 0), _fim_da_linha(texto, _fim(valor_no)), fundo, ""))
            continue
        if nome != chave:
            trocas.append((chave_no.start_mark.index, chave_no.end_mark.index, fundo, _linhas(nome)[0]))
        antes, depois = velho[chave], novo[nome]
        if iguais(antes, depois):
            continue
        if _mapa(valor_no) and isinstance(depois, dict) and depois:
            _diferencas(texto, valor_no, antes, depois, renomear, (*caminho, chave), trocas)
            continue
        em_bloco = isinstance(valor_no, yaml.CollectionNode) and not valor_no.flow_style or isinstance(depois, dict) and depois
        linhas = _linhas({nome: depois})
        if em_bloco or len(linhas) > 1:
            corpo = linhas[0][len(_linhas({nome: 0})[0]) - 3:] + "".join("\n" + " " * chave_no.start_mark.column + l for l in linhas[1:])
            trocas.append((chave_no.end_mark.index, _fim(valor_no), fundo, corpo))
        else:
            vazio = valor_no.start_mark.index == valor_no.end_mark.index
            trocas.append((valor_no.start_mark.index, _fim(valor_no), fundo, " " * vazio + linhas[0][len(_linhas({nome: 0})[0]) - 1:]))
    novas = [k for k in novo if k not in vistas]
    if novas:
        recuo = no.value[0][0].start_mark.column
        onde = _fim_da_linha(texto, _fim(no))
        trocas.append((onde, onde, fundo, "".join("\n" + _entrada(k, novo[k], recuo) for k in novas)))


def reescrever(texto: str, novo: dict, renomear: dict | None = None) -> str:
    """O `texto` com os dados de `novo`. `renomear`: {caminho em tupla: nome novo}, para o bloco renomeado manter o texto."""
    velho = carregar(texto)
    trocas: list = []
    _diferencas(texto, yaml.compose(texto, Loader=yaml.SafeLoader), velho, novo, renomear or {}, (), trocas)
    # de trás para a frente. No mesmo ponto, quem entra por último fica antes no texto: o mais fundo tem de ser o último
    saida = texto
    for inicio, fim, _, corpo in sorted(trocas, key=lambda t: (-t[0], t[2])):
        saida = saida[:inicio] + corpo + saida[fim:]
    try:
        certo = iguais(carregar(saida), novo)
    except Recusa:
        certo = False
    if not certo:
        raise Recusa("não consegui mudar este arquivo sem estragar o resto (âncora, chave repetida ou formato incomum); "
                     "nada foi gravado. Edite à mão")
    return saida


# ---------------------------------------------------------------- arquivo

def carregar(texto: str) -> dict:
    try:
        dados = yaml.safe_load(texto)
    except yaml.YAMLError as e:
        marca = getattr(e, "problem_mark", None)
        raise Recusa("o arquivo não é um YAML válido" + (f" (linha {marca.line + 1})" if marca else "")) from None
    if not isinstance(dados, dict) or not list(achar_nos(dados)):
        raise Recusa(f"não é um arquivo de parâmetros do ROS 2 (não tem nenhum {PARAMS})")
    return dados


def ler_arquivo(caminho: str) -> tuple[str, bool]:
    """(texto com \\n, se o arquivo usa \\r\\n)."""
    try:
        with open(caminho, encoding="utf-8", newline="") as f:
            bruto = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise Recusa(f"não consegui ler {caminho}: {getattr(e, 'strerror', None) or 'não é texto em UTF-8'}") from None
    return bruto.replace("\r\n", "\n"), "\r\n" in bruto


def gravar(caminho: str, texto: str, crlf: bool) -> None:
    """Troca o arquivo de uma vez, com a permissão de antes: quem lê no meio vê o velho ou o novo, nunca metade."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(caminho), prefix=".gros-", suffix=".yaml")
    try:
        with open(fd, "w", encoding="utf-8", newline="") as f:
            f.write(texto.replace("\n", "\r\n") if crlf else texto)
        os.chmod(tmp, os.stat(caminho).st_mode & 0o7777)
        os.replace(tmp, caminho)
    except OSError as e:
        os.unlink(tmp)
        raise Recusa(f"não consegui gravar {caminho}: {e.strerror}") from None


# ---------------------------------------------------------------- nós e parâmetros

def achar_nos(dados: dict, caminho: tuple = ()):
    """(caminho no arquivo, nome completo do nó, parâmetros) de cada bloco ros__parameters."""
    for chave, valor in dados.items():
        if not isinstance(valor, dict) or not isinstance(chave, str):
            continue
        aqui = (*caminho, chave)
        if isinstance(valor.get(PARAMS), dict):
            yield aqui, "/" + "/".join(p.strip("/") for p in aqui), valor[PARAMS]
        yield from achar_nos({k: v for k, v in valor.items() if k != PARAMS}, aqui)


def escolher_no(dados: dict, no: str):
    """O bloco do nó pedido: pelo nome completo ou, se só um servir, pelo fim dele."""
    todos = list(achar_nos(dados))
    pedido = "/" + no.strip("/")
    certos = [n for n in todos if n[1] == pedido] or [n for n in todos if n[1].endswith(pedido)]
    if len(certos) != 1:
        raise Recusa(f"{'mais de um bloco serve para' if certos else 'não há no arquivo o nó'} {pedido}; há: "
                     + ", ".join(n[1] for n in (certos or todos)[:30]))
    return certos[0]


def achar(dados: dict, partes: tuple):
    """Onde está o parâmetro `a.b.c`: (dicionário, chave), ou None. No YAML ele pode ser a: {b: {c: …}}, "a.b": {c: …}, "a.b.c": …"""
    for n in range(len(partes), 0, -1):
        chave = ".".join(partes[:n])
        if chave in dados:
            if n == len(partes):
                return dados, chave
            achou = achar(dados[chave], partes[n:]) if isinstance(dados[chave], dict) else None
            if achou:
                return achou
    return None


def por(dados: dict, partes: tuple, valor) -> None:
    """Muda o parâmetro, ou cria dentro do bloco que já existe."""
    onde = achar(dados, partes)
    if onde:
        onde[0][onde[1]] = valor
        return
    for n in range(len(partes) - 1, 0, -1):
        pai = achar(dados, partes[:n])
        if pai and isinstance(pai[0][pai[1]], dict):
            return por(pai[0][pai[1]], partes[n:], valor)
    dados[".".join(partes)] = valor


def achatar(params: dict, antes: tuple = ()):
    """(nome com pontos, valor) de cada parâmetro."""
    for k, v in params.items():
        if isinstance(v, dict) and v:
            yield from achatar(v, (*antes, str(k)))
        else:
            yield ".".join((*antes, str(k))), v


def _tipo(v) -> str:
    return {bool: "booleano", int: "inteiro", float: "decimal", str: "texto", list: "lista", dict: "bloco"}.get(type(v), "vazio")


def acertar_tipo(novo, atual):
    """O valor novo no tipo do atual: o nó do ROS cai se um decimal vira inteiro. Outro tipo é recusado."""
    if atual is None:
        return novo
    if isinstance(atual, float) and isinstance(novo, int) and not isinstance(novo, bool):
        return float(novo)
    if type(novo) is not type(atual):
        raise Recusa(f"o parâmetro é {_tipo(atual)} (vale {atual!r}) e o valor pedido é {_tipo(novo)}: o nó não aceitaria")
    if isinstance(atual, list) and atual and novo:
        if any(type(x) is not type(atual[0]) for x in atual):
            return novo
        return [acertar_tipo(x, atual[0]) for x in novo]
    return novo


def ler_valor(texto: str):
    """O valor que o modelo escreveu, lido como YAML: 0.5, true, [scan, points], um texto."""
    try:
        v = yaml.safe_load(texto)
    except yaml.YAMLError:
        raise Recusa("não entendi o valor: escreva como no YAML (0.5, true, [a, b], texto)") from None
    if v is None or isinstance(v, dict) or isinstance(v, list) and any(isinstance(x, (dict, list, type(None))) for x in v):
        raise Recusa("o valor tem de ser número, booleano, texto ou uma lista simples deles")
    if not isinstance(v, (bool, int, float, str, list)):        # data e hora do YAML
        return texto
    return v


# ---------------------------------------------------------------- comandos

def ler(a: dict) -> dict:
    dados = carregar(ler_arquivo(a["arquivo"])[0])
    if not a.get("no"):
        return {"nos": {n: len(list(achatar(p))) for _, n, p in achar_nos(dados)}}
    _, nome, params = escolher_no(dados, a["no"])
    todos = dict(achatar(params))
    nomes = a.get("nomes")
    if not nomes:
        return {"no": nome, "parametros": todos}
    # um nome de bloco (FollowPath) traz tudo o que está dentro dele
    achados = {k: v for k, v in todos.items() if any(k == n or k.startswith(n + ".") for n in nomes)}
    faltam = [n for n in nomes if not any(k == n or k.startswith(n + ".") for k in todos)]
    return {"no": nome, "parametros": achados, **({"nao_estao_no_arquivo": faltam} if faltam else {})}


def escrever(a: dict) -> dict:
    texto, crlf = ler_arquivo(a["arquivo"])
    dados = carregar(texto)
    _, nome, params = escolher_no(dados, a["no"])
    partes = tuple(a["nome"].split("."))
    onde = achar(params, partes)
    antes = onde[0][onde[1]] if onde else None
    if isinstance(antes, dict):
        raise Recusa(f"{a['nome']} é um bloco; escreva um parâmetro de dentro dele: {', '.join(list(antes)[:20])}")
    valor = acertar_tipo(ler_valor(a["valor"]), antes)
    res = {"no": nome, "parametro": a["nome"], "antes": antes, "existia": bool(onde), "depois": valor, "mudou": not onde or not iguais(antes, valor)}
    if res["mudou"]:
        por(params, partes, valor)
        gravar(a["arquivo"], reescrever(texto, dados), crlf)
    return res


def principal(comandos: dict) -> int:
    """Lê o pedido (JSON no primeiro argumento), roda e imprime a resposta numa linha."""
    try:
        if yaml is None:
            raise Recusa("falta o python3-yaml (vem com o ROS: gros install gros-ros)")
        a = json.loads(sys.argv[1])
        r = comandos[a["acao"]](a)
    except Recusa as e:
        r = {"erro": str(e)}
    print(json.dumps(r, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(principal({"ler": ler, "escrever": escrever}))
