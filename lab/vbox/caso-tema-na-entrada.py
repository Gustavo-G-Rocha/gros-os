#!/usr/bin/env python3
"""A sessão sobe inteira no tema da hora, numa VM instalada (ADR 0052).

    python lab/vbox/caso-tema-na-entrada.py --vm NOME --saida PASTA [--iso NOME] [--manter]

Cinco momentos de um usuário criado para o teste, entrando pela tela de login com o relógio acertado:

  primeira-de-dia   conta nova, 12h: claro
  anoiteceu         20h com a sessão aberta: tudo escurece junto, inclusive a janela das Boas-vindas
  voltou-de-dia     saiu à noite, entra às 12h: claro (sem agenda salva pelo kded)
  voltou-com-agenda a mesma volta, com a agenda salva
  primeira-a-noite  outra conta nova, 21h: escuro

Em cada um a captura tem de mostrar papel de parede, painel, barra de título e janela das Boas-vindas no mesmo tema, e os
arquivos do KDE têm de dizer o mesmo. Leva uns 15 minutos. Sai 0 se passou e grava PASTA/resultado.json (caso, passou, inicio,
fim, vm, iso, numeros, evidencias, falha) e PASTA/relatorio.md.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import gzip
import hashlib
import importlib.util
import json
import re
import shlex
import statistics
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import roteiro
from roteiro import AQUI, Parou, Roteiro

_spec = importlib.util.spec_from_file_location("instalar_iso", AQUI / "instalar-iso.py")
instalar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(instalar_iso)
USUARIO, SENHA = instalar_iso.USUARIO, instalar_iso.SENHA       # só existem dentro das VMs de teste
NA_TELA = "k44"                                                 # o usuário da serial é outro: a sessão cai e a serial fica
DENTRO = "/var/tmp/tema_dentro.py"
# segundos: a tela de login desenhar, o Plasma subir, a janela das Boas-vindas abrir, tudo assentar, a virada chegar
ESPERA = {"login": 10, "plasma": 300, "janela": 180, "assentar": 25, "virada": 120}
ARQUIVOS = {"claro": ("org.gros.claro", "GrosLight", "breeze"), "escuro": ("org.gros.escuro", "GrosDark", "breeze-dark")}
PARTES = ("papel de parede", "painel", "barra de título", "janela das Boas-vindas")


# ---------------------------------------------------------------- a captura

def luzes(arq: Path) -> tuple[int, int, list[bytes]]:
    """(largura, altura, uma linha de claridade 0-255 por linha) de um PNG de 8 bits, como o VBoxManage grava."""
    dados, pos, idat, larg, alt, n = Path(arq).read_bytes(), 8, b"", 0, 0, 0
    while pos < len(dados):
        tam, tipo = struct.unpack(">I4s", dados[pos:pos + 8])
        corpo = dados[pos + 8:pos + 8 + tam]
        pos += 12 + tam
        if tipo == b"IHDR":
            larg, alt, bits, cor, _, _, entre = struct.unpack(">IIBBBBB", corpo)
            if bits != 8 or cor not in (2, 6) or entre:
                raise ValueError(f"PNG fora do esperado: {bits} bits, tipo {cor}")
            n = 3 if cor == 2 else 4
        elif tipo == b"IDAT":
            idat += corpo
    if not n:
        raise ValueError(f"não é PNG: {arq}")
    cru, passo, ant, linhas = zlib.decompress(idat), larg * n, bytearray(larg * n), []
    for y in range(alt):
        ini = y * (passo + 1)
        filtro, lin = cru[ini], bytearray(cru[ini + 1:ini + 1 + passo])
        if filtro == 2:
            lin = bytearray((a + b) & 255 for a, b in zip(lin, ant))
        elif filtro:
            for i in range(passo):
                a, b, c = (lin[i - n], ant[i], ant[i - n]) if i >= n else (0, ant[i], 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                lin[i] = (lin[i] + (a if filtro == 1 else (a + b) >> 1 if filtro == 3
                                    else a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        linhas.append(bytes((2 * lin[i] + 7 * lin[i + 1] + lin[i + 2]) // 10 for i in range(0, passo, n)))
        ant = lin
    return larg, alt, linhas


def tom(valores: list[int]) -> str:
    """A mediana, e não a média: ícone e letra não contam. O meio-termo não é nenhum dos dois."""
    if len(valores) < 50:
        return "não apareceu"
    m = statistics.median(valores)
    return "claro" if m > 150 else "escuro" if m < 100 else f"meio-termo ({m:.0f})"


def partes_da_tela(arq: Path, fatos: dict) -> dict[str, str]:
    larg, alt, linhas = luzes(arq)
    escala = larg / fatos["tela"][0] if fatos["tela"][0] else 1
    janelas = fatos["janelas"]

    def dentro(ret, folga=0):
        x, y, l, a = (round(v * escala) for v in ret)
        return max(0, x - folga), max(0, y - folga), min(larg, x + l + folga), min(alt, y + a + folga)

    def pontos(ret):
        x0, y0, x1, y1 = dentro(ret)
        return [linhas[y][x] for y in range(y0, y1, 2) for x in range(x0, x1, 3)]
    painel = max((j["quadro"] for j in janelas if j["painel"]), key=lambda q: q[2] * q[3], default=(0, 0, 0, 0))
    bv = next((j for j in janelas if "gros-boas-vindas" in j["classe"]), None)
    quadro, miolo = (bv["quadro"], bv["dentro"]) if bv else ((0, 0, 0, 0),) * 2
    # a barra é o que o quadro tem acima do conteúdo; a sombra das janelas escurece o papel de parede em volta
    barra = (quadro[0] + 8, quadro[1] + 3, quadro[2] - 16, max(0, miolo[1] - quadro[1] - 4))
    cobertos = [dentro(j["quadro"], 40) for j in janelas if not j["mesa"]]
    livres = [linhas[y][x] for y in range(0, alt, 4) for x in range(0, larg, 4)
              if not any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in cobertos)]
    return dict(zip(PARTES, (tom(livres), tom(pontos(painel)), tom(pontos(barra)), tom(pontos(miolo)))))


# ---------------------------------------------------------------- o caso

def agora() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class Caso(Roteiro):
    def __init__(self, a: argparse.Namespace):
        super().__init__("Tema da hora na entrada", a.vm.removeprefix("gros-lab-"))
        with contextlib.suppress(OSError):
            self.pasta.rmdir()                                  # o Roteiro cria a pasta da data; quem manda aqui é a --saida
        self.pasta = Path(a.saida).resolve()
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)  # resultado velho não pode passar por este
        self.a, self.iso, self.inicio, self.numeros, self.liguei = a, a.iso, agora(), {}, False

    # ---- a VM
    def comecar(self) -> None:
        estado = roteiro.vm("estado", self.nome).stdout.strip()
        if estado == "inexistente":
            raise Parou(f"a VM gros-lab-{self.nome} não existe: instale com instalar-iso.py ISO --nome {self.nome} --manter")
        if estado != "running":
            self.girar_serial()
            roteiro.vm("ligar", self.nome)
            self.liguei = True
            self.entrar_pela_serial(USUARIO, SENHA, 420)
        elif self.sh("true", 30)[0] != 0:
            raise Parou("a VM está ligada, mas sem shell na serial: desligue-a e rode de novo")
        # mensagem do kernel no console da serial cairia no meio das respostas
        cod, saida = self.raiz("dmesg -n 1; id -u", 60)
        if cod != 0 or saida.split()[-1:] != ["0"]:
            raise Parou(f"sem root pela serial: {saida[-300:]}")
        self.iso = self.iso or self.sh("cat /var/log/installer/media-info 2>/dev/null", 60)[1].strip()[-120:] or "desconhecida"
        self.levar(AQUI / "tema_dentro.py", DENTRO)

    def raiz(self, comando: str, tempo: float = 120) -> tuple[int, str]:
        # a senha a cada chamada: o caso anda com o relógio, e o sudo esquece
        return self.sh(f"echo '{SENHA}' | sudo -S -v 2>/dev/null; sudo -n bash -c {shlex.quote(comando)} </dev/null", tempo)

    def levar(self, arq: Path, destino: str) -> None:
        dados = arq.read_bytes().replace(b"\r\n", b"\n")
        texto = base64.b64encode(gzip.compress(dados, mtime=0)).decode()
        for _ in range(3):
            self.sh(f": > {destino}.b64", 60)
            for i in range(0, len(texto), 900):
                self.sh(f"printf %s '{texto[i:i + 900]}' >> {destino}.b64", 60)
            if hashlib.sha256(dados).hexdigest() in self.sh(f"base64 -d {destino}.b64 | gunzip > {destino}; sha256sum {destino}", 60)[1]:
                return
        raise Parou(f"não consegui levar {arq.name} pela serial")

    def dentro(self, *args: object, tempo: float = 240) -> dict:
        linha = shlex.join(["python3", DENTRO, *map(str, args)])
        cod, saida = self.raiz(linha, tempo)
        achado = re.findall(r"^@@(\{.*\})\s*$", saida, re.M)
        if not achado:
            raise RuntimeError(f"{args[0]} saiu com {cod} sem resposta: {saida[-400:]}")
        r = json.loads(achado[-1])
        if r.get("ok") is False:
            raise RuntimeError(f"{args[0]}: {r.get('erro')}")
        return r

    def ate(self, pronto, tempo: float) -> dict:
        """Os fatos da sessão, assim que pronto(fatos) valer ou quando o tempo acabar."""
        fim = time.time() + tempo
        while True:
            f = self.dentro("fatos", NA_TELA)
            if pronto(f) or time.time() >= fim:
                return f
            time.sleep(5)

    # ---- os momentos
    def usuario_novo(self) -> None:
        self.dentro("usuario-novo", NA_TELA, SENHA)
        self.marco(f"usuário {NA_TELA} criado do zero")

    def entrar(self, momento: str, hora: str, quer: str, agenda: str = "") -> None:
        self.marco(f"== {momento}: entra às {hora}")
        self.dentro("tela-de-login", NA_TELA, hora, *([agenda] if agenda else []))
        time.sleep(ESPERA["login"])
        self.digitar(SENHA)
        self.tecla("enter")
        t0 = time.time()
        if not self.ate(lambda f: f["plasmashell"], ESPERA["plasma"])["plasmashell"]:
            raise Parou(f"{momento}: a sessão não abriu em {ESPERA['plasma']} s")
        self.ate(lambda f: any("gros-boas-vindas" in j["classe"] for j in f["janelas"]), ESPERA["janela"])
        self.numeros[f"{momento}_s"] = round(time.time() - t0)
        self.conferir(momento, hora, quer)

    def anoitecer(self) -> None:
        self.dentro("relogio", "20:00")
        self.ate(lambda f: f["esquema"] == "GrosDark", ESPERA["virada"])

    def conferir(self, momento: str, hora: str, quer: str) -> None:
        time.sleep(ESPERA["assentar"])
        f = self.dentro("fatos", NA_TELA)
        partes = partes_da_tela(self.captura(momento), f)
        self.numeros[momento] = {"partes": partes, **{k: f[k] for k in ("hora", "pacote", "esquema", "icones", "agenda")}}
        veio = json.dumps({**partes, **f}, ensure_ascii=False, indent=1)
        self.anotar(f"{momento}: a VM está mesmo nas {hora[:2]} horas", f["hora"][:2] == hora[:2], veio)
        for parte in PARTES:
            self.anotar(f"{momento}: {parte} no tema {quer}", partes[parte] == quer, f"{partes[parte]}\n{veio}")
        self.anotar(f"{momento}: os arquivos dizem {quer}", (f["pacote"], f["esquema"], f["icones"]) == ARQUIVOS[quer], veio)

    def rodar(self) -> None:
        self.comecar()
        try:
            self.usuario_novo()
            self.entrar("primeira-de-dia", "12:00", "claro")
            self.anoitecer()
            self.conferir("anoiteceu", "20:00", "escuro")
            self.entrar("voltou-de-dia", "12:00", "claro", "sem-agenda")
            self.anoitecer()
            self.entrar("voltou-com-agenda", "12:00", "claro", "com-agenda")
            self.usuario_novo()
            self.entrar("primeira-a-noite", "21:00", "escuro")
        finally:
            try:
                self.dentro("relogio", "certo", int(time.time()))
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:       # não pode esconder o que parou o caso
                self.anotar("o relógio da VM voltou à hora certa", False, str(e))

    def gravar(self, parou: str) -> int:
        self.relatorio()
        ruins = [d for d, obrigatoria, passou, _ in self.checagens if obrigatoria and not passou] + ([parou] if parou else [])
        passou = bool(self.checagens) and not ruins
        res = {"caso": "tema-na-entrada", "passou": passou, "inicio": self.inicio, "fim": agora(), "vm": "gros-lab-" + self.nome,
               "iso": self.iso, "numeros": self.numeros,
               "evidencias": sorted(p.name for p in self.pasta.iterdir() if p.suffix in (".png", ".log", ".md")),
               "falha": "; ".join(ruins) or (None if passou else "nada foi conferido")}
        (self.pasta / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        if self.liguei and not self.a.manter:
            roteiro.vm("desligar", self.nome, checar=False)
        return 0 if passou else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM instalada pelo instalar-iso.py --manter (com ou sem gros-lab-)")
    ap.add_argument("--saida", required=True, help="pasta do resultado.json e das capturas")
    ap.add_argument("--iso", default="", help="nome da ISO instalada, para o resultado (padrão: o que a instalação anotou)")
    ap.add_argument("--manter", action="store_true", help="não desliga no fim a VM que este roteiro ligou")
    c, parou = Caso(ap.parse_args(argv)), ""
    try:
        c.rodar()
    except (Parou, RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as e:
        parou = f"interrompido: {type(e).__name__}: {e}"
        c.ok = False
        c.marco(parou)
        with contextlib.suppress(Exception):
            c.captura("parou-aqui")
    return c.gravar(parou)


if __name__ == "__main__":
    sys.exit(main())
