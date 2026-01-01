"""Reduz uma foto da tela antes de ela ir para o modelo: _reduzir.py ENTRADA SAIDA LADO_MAXIMO TAMANHO_MAXIMO

Grava PNG ou, se passar do tamanho, JPEG. Imprime "largura altura largura_nova altura_nova". Precisa de python3-pyqt6
(o QImage funciona sem tela).
"""
import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage


def main(entrada: str, saida: str, lado: str, maximo: str) -> int:
    foto = QImage(entrada)
    if foto.isNull():
        print("a foto não abriu como imagem", file=sys.stderr)
        return 1
    menor = foto
    if max(foto.width(), foto.height()) > int(lado):
        menor = foto.scaled(int(lado), int(lado), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    menor = menor.convertToFormat(QImage.Format.Format_RGB32)
    if not menor.save(saida, "PNG") or os.path.getsize(saida) > int(maximo):
        if not menor.save(saida, "JPEG", 85):
            print("não consegui gravar a foto reduzida", file=sys.stderr)
            return 1
    print(foto.width(), foto.height(), menor.width(), menor.height())
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
