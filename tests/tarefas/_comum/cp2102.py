#!/usr/bin/env python3
"""Um LiDAR LD19 de mentira: emula por software o adaptador USB CP2102 dele, com as medidas saindo na serial.

    sudo python3 cp2102.py            # fica rodando; Ctrl+C (ou SIGTERM) desconecta o "cabo"

Usa o usbip do kernel (módulo vhci-hcd, que vem no linux-modules do Ubuntu 26.04) sem rede nem programa extra: um
socketpair, uma ponta entregue ao kernel por /sys/devices/platform/vhci_hcd.0/attach e a outra atendida aqui. Para o
resto do sistema é um USB comum: aparece no lsusb, o driver cp210x o reconhece e o udev cria /dev/ttyUSB*.
Só biblioteca padrão. Protocolo: Documentation/usb/usbip_protocol.rst; registradores: drivers/usb/serial/cp210x.c.
"""
from __future__ import annotations

import math
import select
import signal
import socket
import struct
import sys
import time
from pathlib import Path

VID, PID = 0x10C4, 0xEA60
VHCI = Path("/sys/devices/platform/vhci_hcd.0")
CMD_SUBMIT, CMD_UNLINK, RET_SUBMIT, RET_UNLINK = 1, 2, 3, 4
EPIPE, ECONNRESET = 32, 104
FULL_SPEED = 2                       # enum usb_device_speed
QUADRO_S = 0.05                      # de quanto em quanto tempo saem medidas

DISPOSITIVO = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0110, 0, 0, 0, 64, VID, PID, 0x0100, 1, 2, 3, 1)
_CORPO = (struct.pack("<BBBBBBBBB", 9, 4, 0, 0, 2, 0xFF, 0, 0, 2)           # interface do fabricante, 2 endpoints
          + struct.pack("<BBBBHB", 7, 5, 0x81, 2, 64, 0) + struct.pack("<BBBBHB", 7, 5, 0x01, 2, 64, 0))
CONFIGURACAO = struct.pack("<BBHBBBBB", 9, 2, 9 + len(_CORPO), 1, 1, 0, 0x80, 50) + _CORPO
TEXTOS = {1: "Silicon Labs", 2: "CP2102 USB to UART Bridge Controller", 3: "0001"}


def crc8(dados: bytes) -> int:
    """CRC do LD06/LD19 (polinômio 0x4D, começa em zero)."""
    c = 0
    for b in dados:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x4D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def quadro_ld19(angulo: float, instante_ms: int) -> bytes:
    """Um pacote de 47 bytes com 12 pontos: uma sala oval de uns 2 m em volta do sensor."""
    fim = (angulo + 11 * 0.8) % 360
    pontos = b"".join(struct.pack("<HB", int(2000 + 500 * math.cos(math.radians(2 * (angulo + i * 0.8)))), 200)
                      for i in range(12))
    corpo = struct.pack("<BBHH", 0x54, 0x2C, 3600, int(angulo * 100)) + pontos + \
        struct.pack("<HH", int(fim * 100), instante_ms % 30000)
    return corpo + bytes([crc8(corpo)])


def quadros_validos(dados: bytes) -> int:
    """Quantos pacotes do LD19 com CRC certo há num trecho lido da serial (usado pelo conferir.sh)."""
    n = i = 0
    while i + 47 <= len(dados):
        if dados[i:i + 2] == b"\x54\x2c" and crc8(dados[i:i + 46]) == dados[i + 46]:
            n, i = n + 1, i + 47
        else:
            i += 1
    return n


class Cp2102:
    """Responde aos pedidos de controle como o chip de verdade; None = STALL (pedido que ele não conhece)."""

    def __init__(self):
        self.linha = 0x0800                          # 8N1
        self.velocidade, self.fluxo, self.chars = 9600, bytes(16), bytes(6)
        self.aberta = False

    def controle(self, setup: bytes, saida: bytes) -> bytes | None:
        tipo, pedido, valor, _indice, tamanho = struct.unpack("<BBHHH", setup)
        r = self._padrao(pedido, valor) if tipo & 0x60 == 0 else self._chip(tipo, pedido, valor, saida)
        return None if r is None else r[:tamanho]

    def _padrao(self, pedido: int, valor: int) -> bytes | None:
        if pedido == 6:                              # GET_DESCRIPTOR
            tipo, i = valor >> 8, valor & 0xFF
            if tipo == 3:
                if i == 0:
                    return struct.pack("<BBH", 4, 3, 0x0409)
                t = TEXTOS.get(i, "").encode("utf-16-le")
                return struct.pack("<BB", 2 + len(t), 3) + t if t else None
            return {1: DISPOSITIVO, 2: CONFIGURACAO}.get(tipo)
        return {0: b"\0\0", 8: b"\1", 10: b"\0", 1: b"", 3: b"", 5: b"", 9: b"", 11: b""}.get(pedido)

    def _chip(self, tipo: int, pedido: int, valor: int, saida: bytes) -> bytes | None:
        if tipo & 0x80:
            if pedido == 0xFF:                       # do fabricante: só o número da peça (2 = CP2102)
                return b"\x02" if valor == 0x370B else None
            return {0x04: struct.pack("<H", self.linha), 0x08: b"\x30", 0x0E: self.chars, 0x0F: bytes(64), 0x10: bytes(19),
                    0x14: self.fluxo, 0x1D: struct.pack("<I", self.velocidade)}.get(pedido)
        if pedido == 0x00:                           # IFC_ENABLE: alguém abriu ou fechou a porta
            self.aberta = bool(valor)
        elif pedido == 0x03:
            self.linha = valor
        elif pedido == 0x1E:
            self.velocidade = struct.unpack("<I", saida[:4])[0]
        elif pedido == 0x13:
            self.fluxo = saida[:16]
        elif pedido == 0x19:
            self.chars = saida[:6]
        elif pedido not in (0x01, 0x05, 0x07, 0x12, 0x15):    # divisor, break, DTR/RTS, purge, eventos
            return None
        return b""


def _receber(s: socket.socket, n: int) -> bytes:
    partes = b""
    while len(partes) < n:
        p = s.recv(n - len(partes))
        if not p:
            raise EOFError
        partes += p
    return partes


def atender(s: socket.socket, chip: Cp2102 | None = None) -> None:
    """Faz o papel do servidor usbip na ponta `s` até o kernel desligar."""
    chip = chip or Cp2102()
    lendo: list[tuple[int, int]] = []                # leituras da serial esperando dado: (seqnum, tamanho)
    fila, angulo, proximo = b"", 0.0, time.monotonic()

    def responder(seq: int, estado: int, dados: bytes = b"", tamanho: int | None = None) -> None:
        s.sendall(struct.pack(">IIIII", RET_SUBMIT, seq, 0, 0, 0)
                  + struct.pack(">iiiii", estado, len(dados) if tamanho is None else tamanho, 0, 0, 0) + bytes(8) + dados)

    while True:
        prontos, _, _ = select.select([s], [], [], max(0.0, proximo - time.monotonic()))
        if prontos:
            try:
                comando, seq, _dev, direcao, ep = struct.unpack(">IIIII", _receber(s, 20))
                resto = _receber(s, 28)
                if comando == CMD_UNLINK:
                    alvo = struct.unpack(">I", resto[:4])[0]
                    achou = any(q == alvo for q, _ in lendo)
                    lendo = [x for x in lendo if x[0] != alvo]
                    s.sendall(struct.pack(">IIIII", RET_UNLINK, seq, 0, 0, 0)
                              + struct.pack(">i", -ECONNRESET if achou else 0) + bytes(24))
                    continue
                tamanho = struct.unpack(">Ii", resto[:8])[1]
                saida = _receber(s, tamanho) if direcao == 0 and tamanho > 0 else b""
            except (EOFError, ConnectionError):
                return
            if ep == 0:
                r = chip.controle(resto[20:28], saida)
                if r is None:
                    responder(seq, -EPIPE)
                elif direcao == 0:
                    responder(seq, 0, tamanho=len(saida))
                else:
                    responder(seq, 0, r)
            elif direcao == 1:
                lendo.append((seq, tamanho))
            else:
                responder(seq, 0, tamanho=len(saida))      # o LiDAR ignora o que lhe escrevem
        if time.monotonic() >= proximo:
            proximo = time.monotonic() + QUADRO_S
            if chip.aberta:
                for _ in range(4):
                    fila += quadro_ld19(angulo, int(time.monotonic() * 1000))
                    angulo = (angulo + 9.6) % 360
                fila = fila[-4096:]
            else:
                fila = b""
        while lendo and fila:
            seq, tamanho = lendo.pop(0)
            responder(seq, 0, fila[:tamanho])
            fila = fila[tamanho:]


def porta_livre(estado: str) -> int:
    """Primeira porta USB 2 livre do vhci (colunas: hub port sta spd dev sockfd local_busid; sta 004 = livre)."""
    for linha in estado.splitlines():
        c = linha.split()
        if len(c) >= 3 and c[0] == "hs" and c[2] == "004":
            return int(c[1])
    raise SystemExit("nenhuma porta USB virtual livre no vhci-hcd")


def main() -> int:
    if not VHCI.is_dir():
        raise SystemExit("falta o módulo vhci-hcd (sudo modprobe vhci-hcd)")
    porta = porta_livre((VHCI / "status").read_text())
    nossa, do_kernel = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    (VHCI / "attach").write_text(f"{porta} {do_kernel.fileno()} {0x10002} {FULL_SPEED}")
    do_kernel.close()                                # o kernel guardou a referência dele

    def sair(*_):
        try:
            (VHCI / "detach").write_text(str(porta))
        except OSError:
            pass
        sys.exit(0)
    signal.signal(signal.SIGTERM, sair)
    signal.signal(signal.SIGINT, sair)
    print(f"LiDAR de mentira ligado na porta USB virtual {porta}", flush=True)
    atender(nossa)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--validos"]:               # lê da entrada padrão e diz quantos pacotes bons vieram
        print(quadros_validos(sys.stdin.buffer.read()))
        sys.exit(0)
    sys.exit(main())
