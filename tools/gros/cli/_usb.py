"""Aparelhos USB ligados e o que cada um é: a leitura da tabela única /usr/share/gros/hw/usb.tsv (ADR 0035).

Começa com _ : não é subcomando. Usam este arquivo o `gros doctor` (hw.py), o assistente de boas-vindas (ambiente.py)
e o gros-mcp (ferramentas/_hardware.py). Só lê; só biblioteca padrão.
"""
import functools
import glob
import os
from collections import namedtuple

_AQUI = os.path.dirname(os.path.realpath(__file__))
_RAIZ = os.path.normpath(os.path.join(_AQUI, "..", "..", ".."))
# instalado, _RAIZ é /usr; no repositório a tabela está na árvore do gros-core
TABELA = next((c for c in (os.path.join(_RAIZ, "share", "gros", "hw", "usb.tsv"),
                           os.path.join(_RAIZ, "packages", "gros-core", "raiz", "usr", "share", "gros", "hw", "usb.tsv"))
               if os.path.isfile(c)), "")

Item = namedtuple("Item", "nome pacotes")


@functools.lru_cache(maxsize=None)
def tabela():
    """{fabricante: [(começo do produto, exato?, Item)]}, do mais específico para o mais geral."""
    por_vid = {}
    if TABELA:
        with open(TABELA, encoding="utf-8") as f:
            for linha in f:
                campos = linha.rstrip("\n").split("\t")
                if linha.startswith("#") or len(campos) != 4:
                    continue
                vid, pid, nome, pacotes = campos
                item = Item(nome, () if pacotes == "-" else tuple(pacotes.split()))
                por_vid.setdefault(vid, []).append((pid.rstrip("*"), not pid.endswith("*"), item))
    for linhas in por_vid.values():
        linhas.sort(key=lambda x: (x[1], len(x[0])), reverse=True)
    return por_vid


def procurar(vid, pid):
    """O Item deste aparelho, ou None se ele não está na tabela."""
    for comeco, exato, item in tabela().get((vid or "").lower(), ()):
        if (pid or "").lower() == comeco if exato else (pid or "").lower().startswith(comeco):
            return item
    return None


def _ler(caminho):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read(300).strip() or None
    except OSError:
        return None


def aparelho(caminho, sys_="/sys"):
    """Sobe do nó do /sys (a porta serial, a interface) até o aparelho USB, o que tem idVendor; {} se não for USB."""
    raiz, p = os.path.realpath(sys_), os.path.realpath(caminho)
    while p.startswith(raiz + os.sep):
        if os.path.exists(os.path.join(p, "idVendor")):
            return {"vid": _ler(os.path.join(p, "idVendor")), "pid": _ler(os.path.join(p, "idProduct")),
                    "fabricante": _ler(os.path.join(p, "manufacturer")), "produto": _ler(os.path.join(p, "product")),
                    "serie": _ler(os.path.join(p, "serial")), "entrada": os.path.basename(p), "vez": _ler(os.path.join(p, "devnum"))}
        p = os.path.dirname(p)
    return {}


def ligados(sys_="/sys"):
    """Os aparelhos USB ligados agora, sem os hubs do próprio computador."""
    achados = []
    for d in sorted(glob.glob(os.path.join(sys_, "bus", "usb", "devices", "*"))):
        if ":" in os.path.basename(d) or not os.path.exists(os.path.join(d, "idVendor")):
            continue
        a = aparelho(d, sys_)
        if a and a["vid"] != "1d6b":
            achados.append(a)
    return achados


def sugestoes(ids, instalado):
    """[(pacote, [nomes dos aparelhos])] do que ajudaria com estes (vid, pid) e não está instalado."""
    por_pacote = {}
    for vid, pid in sorted(ids):
        item = procurar(vid, pid)
        for pacote in item.pacotes if item else ():
            nomes = por_pacote.setdefault(pacote, [])
            if item.nome not in nomes:
                nomes.append(item.nome)
    return [(p, nomes) for p, nomes in sorted(por_pacote.items()) if not instalado(p)]
