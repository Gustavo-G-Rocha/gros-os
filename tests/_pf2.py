"""Leitor mínimo de fonte .pf2 do GRUB (só biblioteca padrão): nome e largura de cada caractere.

Serve para os testes medirem um texto do jeito que o GRUB mede (grub_font_get_string_width soma a
'device width' de cada glifo). Formato: seções <nome de 4 letras><tamanho big-endian 32 bits><dados>;
CHIX = índice (código 32 bits, 1 byte de flags, posição 32 bits); na posição de cada glifo:
largura, altura, x, y, avanço (16 bits cada, big-endian, com sinal).
"""
from __future__ import annotations

import struct
from pathlib import Path


class Pf2:
    def __init__(self, caminho: Path):
        dados = Path(caminho).read_bytes()
        self.secoes: dict[str, bytes] = {}
        pos = 0
        while pos + 8 <= len(dados):
            nome = dados[pos:pos + 4].decode("ascii")
            n = struct.unpack(">I", dados[pos + 4:pos + 8])[0]
            if nome == "DATA":                     # vai até o fim do arquivo; os glifos são lidos pelo CHIX
                break
            self.secoes[nome] = dados[pos + 8:pos + 8 + n]
            pos += 8 + n
        assert self.secoes.get("FILE") == b"PFF2", f"{caminho}: não é .pf2"
        self.nome = self.secoes["NAME"].rstrip(b"\0").decode()
        self.avanco: dict[int, int] = {}
        chix = self.secoes["CHIX"]
        for i in range(0, len(chix), 9):
            codigo, _flags, onde = struct.unpack(">IBI", chix[i:i + 9])
            self.avanco[codigo] = struct.unpack(">h", dados[onde + 8:onde + 10])[0]
        self.altura_max = struct.unpack(">H", self.secoes["MAXH"])[0]

    def faltando(self, texto: str) -> set[str]:
        """Caracteres sem glifo na fonte (o GRUB desenha um quadrado no lugar)."""
        return {c for c in texto if ord(c) not in self.avanco}

    def largura(self, texto: str) -> int:
        return sum(self.avanco.get(ord(c), self.altura_max) for c in texto)
