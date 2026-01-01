#!/usr/bin/env python3
"""Conserta duas frases da tradução pt_BR do Calamares sem recompilar o pacote.

No Calamares 3.3.14 duas traduções perderam o "%" de "%1", e o Resumo da instalação mostra "Configure timezone
para 1" e "modelo teclado foi configurado para 1" em vez do fuso e do modelo escolhidos.
A tradução vai embutida no programa (recurso Qt ":/lang/"), mas ele procura antes em
/usr/share/calamares/lang/calamares_pt_BR.qm (Retranslator.cpp, tryLoad). Esse arquivo SUBSTITUI a embutida, não
soma; por isso sai daqui inteiro: a tradução do próprio binário instalado, com as duas frases trocadas por
outras do MESMO tamanho (o .qm guarda o comprimento de cada texto; assim nada mais nele muda de lugar).

Uso: traducao-calamares.py <binário-do-calamares> <saída.qm>
Sai com 0 e escreve o arquivo se consertou; com 3, sem escrever nada, se as frases não estão lá (o pacote mudou).
Precisa de Python 3.14 (compression.zstd): o rcc do Qt 6 comprime os recursos com zstd.
"""
import struct
import sys
from pathlib import Path

QM = bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd")      # assinatura de um .qm
ZSTD = bytes.fromhex("28b52ffd")
TROCAS = {
    "Configure timezone para 1": "Fuso horário definido: %1",
    "modelo teclado foi configurado para 1": "Modelo do teclado configurado para %1",
}


def _u16(s: str) -> bytes:
    return s.encode("utf-16-be")


def traducoes_embutidas(binario: bytes):
    """Cada .qm dos recursos Qt do binário: soltos ou comprimidos com zstd (4 bytes de tamanho + quadro)."""
    from compression import zstd  # noqa: PLC0415 — só existe a partir do Python 3.14
    i = -1
    while (i := binario.find(ZSTD, i + 1)) >= 4:
        tamanho = struct.unpack(">I", binario[i - 4:i])[0]
        try:
            dados = zstd.decompress(binario[i:i + tamanho])
        except (zstd.ZstdError, ValueError):
            continue                                        # os 4 bytes apareceram por acaso
        if dados.startswith(QM):
            yield dados
    i = -1
    while (i := binario.find(QM, i + 1)) >= 4:
        yield binario[i:i + struct.unpack(">I", binario[i - 4:i])[0]]


def consertar(qm: bytes) -> bytes | None:
    """O .qm com as frases trocadas; None se alguma não aparece exatamente uma vez."""
    for errada, certa in TROCAS.items():
        a, b = _u16(errada), _u16(certa)
        assert len(a) == len(b), errada
        if qm.count(a) != 1:
            return None
        qm = qm.replace(a, b)
    return qm


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    for qm in traducoes_embutidas(Path(argv[1]).read_bytes()):
        novo = consertar(qm)
        if novo:
            saida = Path(argv[2])
            saida.parent.mkdir(parents=True, exist_ok=True)
            saida.write_bytes(novo)
            return 0
    print("traducao-calamares: as frases com defeito não estão neste Calamares; nada a consertar", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv))
