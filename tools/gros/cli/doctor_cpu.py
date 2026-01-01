"""Programas instalados que este processador não roda, no `gros doctor` (via CHECAGENS_EXTRAS; ADR 0045).

A lista vem medida de fábrica em /usr/share/gros/processador.tsv, gerada do tools/avx-conferidos.ini na montagem do pacote:
arquivo <tab> instruções que ele exige (nomes do /proc/cpuinfo) <tab> programa <tab> o que fazer. Fato do processador, que ninguém conserta: a linha
é informação, não aviso, e não vai para o --brief.
"""
import glob
import os

gros = None
LISTA = "/usr/share/gros/processador.tsv"
CPUINFO = "/proc/cpuinfo"


def ler_lista(arquivo):
    """[(arquivo ou glob, {instruções}, programa, o que fazer)]"""
    with open(arquivo, encoding="utf-8") as f:
        campos = [l.rstrip("\n").split("\t") for l in f if l.strip() and l[0] != "#"]
    return [(a, set(pede.split()), programa, saida) for a, pede, programa, saida in campos]


def checagens_cpu():
    if not os.path.exists(LISTA):
        return
    with open(CPUINFO, encoding="utf-8") as f:
        tem = set(next((l.split(":", 1)[1] for l in f if l.startswith("flags")), "").split())
    if not tem:
        return                                                      # não é um processador da família x86
    ditos = set()
    for arquivo, pede, programa, saida in ler_lista(LISTA):
        falta = pede - tem
        if falta and programa not in ditos and glob.glob(arquivo):
            ditos.add(programa)
            yield ("info", "não roda aqui", f"{programa}: pede {', '.join(sorted(f.upper() for f in falta))}. {saida}")
    if not ditos:
        yield ("ok", "programas × CPU", "nenhum programa instalado pede instrução que este processador não tenha")


def registrar(sub, principal):
    global gros
    gros = principal
    extras = principal.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagens_cpu not in extras:
        extras.append(checagens_cpu)
    return []
