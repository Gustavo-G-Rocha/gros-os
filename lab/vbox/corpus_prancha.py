"""Vai para DENTRO da VM (caso-corpus.py): junta as capturas de uma rodada numa imagem só, pequena, para vir pela serial.

    corpus_prancha.py RELATORIO.md.capturas SAIDA.jpg [arquivo.png ...]     # sem nomes, todas
"""
import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt6.QtCore import QRect, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

COLUNAS, LARGURA, ALTURA, LEGENDA = 5, 320, 200, 18

app = QGuiApplication([])
pasta, saida, nomes = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
fotos = [pasta / n for n in nomes] if nomes else sorted(pasta.glob("*.png"))
linhas = max(1, -(-len(fotos) // COLUNAS))
folha = QImage(COLUNAS * LARGURA, linhas * (ALTURA + LEGENDA), QImage.Format.Format_RGB32)
folha.fill(QColor("#202020"))
p = QPainter(folha)
p.setPen(QColor("white"))
for i, foto in enumerate(fotos):
    x, y = i % COLUNAS * LARGURA, i // COLUNAS * (ALTURA + LEGENDA)
    img = QImage(str(foto))
    if not img.isNull():
        p.drawImage(x, y, img.scaled(LARGURA, ALTURA, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    p.drawText(QRect(x + 4, y + ALTURA, LARGURA - 8, LEGENDA), Qt.AlignmentFlag.AlignVCenter, foto.stem)
p.end()
sys.exit(0 if folha.save(saida, "JPEG", 60) else 1)
