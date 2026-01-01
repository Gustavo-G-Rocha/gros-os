#!/usr/bin/env python3
"""Critério 6 do Portão, numa VM já instalada: cada arquivo do corpus abre no programa certo, com a janela dele (plano 8.3 e 8.4).

    python lab/vbox/caso-corpus.py --vm NOME --saida PASTA [--iso ARQ] [--so lite] [--abrir 8]

Lite: os tipos cujo programa padrão vem do gros-lite, numa rodada (uns 15 min). Full: arquivos por grupo e os programas de
cada metapacote de engenharia, na ordem de entrega do plano 8.4: elétrica, CAD, civil, mecânica, o resto (umas 2 h; os
Flatpaks já instalados com `gros apps sync`). Quem abre e julga é o `gros files` de dentro da VM, na sessão do Plasma.

Sai 0 só se todas as rodadas passaram. Grava PASTA/resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias,
falha) e, por rodada, o relatório em Markdown e JSON e uma prancha com as capturas; as das reprovadas vêm também à parte.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import datetime as dt
import gzip
import hashlib
import importlib.util
import json
import re
import sys
import time
import traceback
from pathlib import Path

import roteiro
from roteiro import AQUI, Parou, Roteiro

_spec = importlib.util.spec_from_file_location("instalar_iso", AQUI / "instalar-iso.py")
_instalar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_instalar)
USUARIO, SENHA = _instalar.USUARIO, _instalar.SENHA      # só existem dentro das VMs de teste

NA_VM = "~/gros-corpus"
PEDACO = 32 * 1024
# rodada -> argumentos do `gros files`
RODADAS = {
    "lite": {"lite": "check --edicao lite"},
    "full": {
        "eletrica-arquivos": "check --grupo ele", "eletrica-programas": "programas --grupo gros-eng-eletrica",
        "cad-arquivos": "check --grupo cad", "cad-programas": "programas --grupo gros-eng-cad",
        "civil-arquivos": "check --grupo gis", "civil-programas": "programas --grupo gros-eng-civil",
        "mecanica-programas": "programas --grupo gros-eng-mecanica",
        "controle-programas": "programas --grupo gros-eng-controle", "ciencia-programas": "programas --grupo gros-ciencia",
        "estatistica-programas": "programas --grupo gros-estatistica", "maker-programas": "programas --grupo gros-maker",
        "documentos": "check --grupo doc", "imagem": "check --grupo img", "audio-video": "check --grupo av",
        "compactados": "check --grupo comp", "dados": "check --grupo dados", "ros": "check --grupo ros",
    },
}


def agora() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class Corpus(Roteiro):
    def __init__(self, a: argparse.Namespace):
        super().__init__("Corpus de arquivos em VM", a.vm.removeprefix("gros-lab-"))
        try:
            self.pasta.rmdir()                          # a pasta datada do Roteiro não é usada: quem manda é --saida
        except OSError:
            pass
        self.a, self.inicio, self.iso = a, agora(), a.iso or ""
        self.pasta = Path(a.saida).resolve()
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)      # um verde velho não pode passar por este
        self.numeros: dict = {}
        self.falhas: list[str] = []

    # ---- levar e trazer pela serial
    def levar(self, arq: Path) -> None:
        dados = arq.read_bytes().replace(b"\r\n", b"\n")
        texto, destino = base64.b64encode(gzip.compress(dados, mtime=0)).decode(), f"{NA_VM}/{arq.name}"
        for _ in range(3):
            self.sh(f"mkdir -p {NA_VM} && : > {destino}.b64", 60)
            for i in range(0, len(texto), 900):
                self.sh(f"printf %s '{texto[i:i + 900]}' >> {destino}.b64", 60)
            if hashlib.sha256(dados).hexdigest() in self.sh(f"base64 -d {destino}.b64 | gunzip > {destino}; sha256sum {destino}", 60)[1]:
                return
        raise Parou(f"não consegui levar {arq.name} pela serial")

    def trazer(self, nome: str) -> bytes | None:
        """Um arquivo de ~/gros-corpus, em pedaços conferidos (mensagem do kernel pode cair no meio). None se não existe."""
        cod, saida = self.sh(f"stat -c %s {NA_VM}/{nome}", 60)
        if cod != 0:
            return None
        dados = b""
        for i in range(-(-int(saida.split()[-1]) // PEDACO)):
            for _ in range(3):
                _, saida = self.sh(f"p={NA_VM}/.pedaco; dd if={NA_VM}/{nome} of=$p bs={PEDACO} skip={i} count=1 status=none; "
                                   "sha256sum < $p; base64 -w 160 $p", 300)
                m = re.search(r"^([0-9a-f]{64})  -$", saida, re.M)
                try:
                    parte = base64.b64decode("".join(re.findall(r"^[A-Za-z0-9+/]+=*$", saida, re.M)))
                except binascii.Error:
                    continue
                if m and hashlib.sha256(parte).hexdigest() == m.group(1):
                    dados += parte
                    break
            else:
                raise Parou(f"{nome} chegou estragado pela serial")
        return dados

    # ---- chegar na sessão
    def preparar(self) -> None:
        estado = roteiro.vm("estado", self.nome).stdout.strip()
        if estado == "inexistente":
            raise Parou(f"a VM {self.nome} não existe: instale com instalar-iso.py ISO --nome {self.nome} --manter")
        if estado != "running":
            self.girar_serial()
            roteiro.vm("ligar", self.nome)
            self.entrar_pela_serial(USUARIO, SENHA, 420)
        elif self.sh("true", 30)[0] != 0:
            roteiro.vm("serial", self.nome, "\\n", checar=False)
            self.entrar_pela_serial(USUARIO, SENHA, 60)
        self.sh(f"echo '{SENHA}' | sudo -S dmesg -n 1", 60)          # o kernel para de escrever no meio da serial
        if self.sh(f"pgrep -u {USUARIO} -x plasmashell >/dev/null", 30)[0] != 0:
            self.esperar_ate("pgrep -f '[s]ddm-greeter' >/dev/null", 180, 3)
            time.sleep(10)
            self.digitar(SENHA)
            self.tecla("enter")
            if not self.esperar_plasma(USUARIO, 300):
                raise Parou("a sessão do Plasma não abriu")
            time.sleep(40)                              # painel e autostart do primeiro login
        self.sh("pkill -f '[g]ros-boas-vindas'; systemctl --user stop gros-corpus gros-corpus-acordado 2>/dev/null; "
                "systemd-run --user --quiet --collect --unit=gros-corpus-acordado kde-inhibit --power --screenSaver sleep infinity", 60)
        self.iso = self.iso or self.sh("cat /var/log/installer/media-info 2>/dev/null", 60)[1].strip()
        self.sh(f"rm -rf {NA_VM}", 60)
        self.levar(AQUI / "corpus_prancha.py")
        self.captura("sessao")

    def edicao(self) -> str:
        return "full" if self.sh("dpkg-query -W gros-full >/dev/null 2>&1", 60)[0] == 0 else "lite"

    # ---- uma rodada
    def rodada(self, nome: str, args: str) -> None:
        self.marco(f"rodada {nome}: gros files {args}")
        base = f"{NA_VM}/{nome}"
        cod, saida = self.sh(
            f"rm -f {base}.*; systemd-run --user --quiet --collect --unit=gros-corpus bash -c "
            f"'gros files {args} --abrir {self.a.abrir:g} --relatorio ~/gros-corpus/{nome}.md > {base}.log 2>&1; echo $? > {base}.fim'", 60)
        if cod != 0:
            raise RuntimeError(f"não consegui abrir a rodada na sessão: {saida[-300:]}")
        no_prazo = self.esperar_ate(f"test -s {base}.fim", self.a.limite_min * 60, 10)
        if not no_prazo:
            self.captura(nome + "-parada")
            self.sh("systemctl --user stop gros-corpus", 60)
        fim = self.sh(f"cat {base}.fim 2>/dev/null", 60)[1].strip()
        cru = self.trazer(f"{nome}.md.json")
        if not no_prazo or cru is None:
            log = self.sh(f"tail -n 15 {base}.log", 60)[1]
            raise RuntimeError((f"não terminou em {self.a.limite_min:g} min" if not no_prazo else f"saiu com {fim or '?'} e sem relatório") + f": {log[-600:]}")
        dados = json.loads(cru)
        (self.pasta / f"{nome}.json").write_bytes(cru)
        (self.pasta / f"{nome}.md").write_bytes(self.trazer(f"{nome}.md") or b"")
        ruins = [x for x in dados["itens"] if x["passou"] is False]
        self.pranchas(nome, [x["abertura"]["captura"] for x in ruins if x["abertura"] and x["abertura"]["captura"]])
        self.numeros[nome] = dados["numeros"]
        passou = dados["passou"] is True and fim == "0"
        diz = [f"{x.get('arquivo') or x['desktop']} ({x['obs']})" for x in ruins] + dados.get("faltam", [])
        self.anotar(f"{nome}: tudo abriu", passou, "\n".join(diz) or f"código {fim}")
        if not passou:
            self.falhas.append(f"{nome}: " + ("; ".join(diz)[:600] or f"saiu com {fim}"))

    def pranchas(self, nome: str, ruins: list[str]) -> None:
        """Capturas são evidência, não veredito: se não vierem, a rodada vale o que o relatório diz."""
        for sufixo, quais in (("", []), ("-reprovadas", ruins[:15])):
            if sufixo and not quais:
                continue
            cod, saida = self.sh(f"cd {NA_VM} && python3 corpus_prancha.py {nome}.md.capturas {nome}{sufixo}.jpg {' '.join(quais)}", 180)
            dados = self.trazer(f"{nome}{sufixo}.jpg") if cod == 0 else None
            if dados:
                (self.pasta / f"{nome}{sufixo}.jpg").write_bytes(dados)
            else:
                self.marco(f"aviso: sem a prancha {nome}{sufixo}: {saida[-300:]}")

    # ---- a volta completa
    def rodar(self) -> int:
        try:
            self.preparar()
            edicao = self.edicao()
            rodadas = RODADAS[edicao]
            if ruins := set(self.a.so) - set(rodadas):
                raise Parou(f"a edição {edicao} não tem a rodada {', '.join(sorted(ruins))}; há: {', '.join(rodadas)}")
            self.numeros["edicao"] = edicao
            for nome, args in rodadas.items():
                if self.a.so and nome not in self.a.so:
                    continue
                try:
                    self.rodada(nome, args)
                except Exception as e:  # noqa: BLE001 — uma rodada quebrada não cala as outras
                    self.anotar(f"{nome}: chegou ao fim", False, str(e))
                    self.falhas.append(f"{nome}: {e}")
        except BaseException as e:  # noqa: BLE001 — sem resultado.json a noite não sabe o que houve
            self.anotar("o roteiro chegou ao fim", False, traceback.format_exc()[-1500:])
            self.falhas.append(f"roteiro: {e}")
            if not isinstance(e, Exception):
                raise
        finally:
            codigo = self.fechar()
        return codigo

    def fechar(self) -> int:
        try:
            self.sh("systemctl --user stop gros-corpus gros-corpus-acordado 2>/dev/null; true", 60)
            self.captura("final")
        except Exception as e:  # noqa: BLE001 — a VM pode ter caído; o resultado sai assim mesmo
            self.marco(f"aviso: {e}")
        provadas = [n for n in self.numeros if n != "edicao"]
        if not provadas and not self.falhas:
            self.falhas.append("nenhuma rodada rodou")
        passou = not self.falhas
        self.ok = passou
        self.relatorio()
        (self.pasta / "resultado.json").write_text(json.dumps({
            "caso": "corpus", "passou": passou, "inicio": self.inicio, "fim": agora(), "vm": "gros-lab-" + self.nome, "iso": self.iso,
            "numeros": self.numeros, "evidencias": sorted(p.name for p in self.pasta.iterdir() if p.is_file() and p.name != "resultado.json"),
            "falha": "; ".join(self.falhas)}, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if passou else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM já instalada pelo instalar-iso.py --manter")
    ap.add_argument("--saida", required=True, help="pasta do resultado.json, dos relatórios e das pranchas")
    ap.add_argument("--iso", help="nome da ISO de onde a VM veio (só vai para o resultado)")
    ap.add_argument("--abrir", type=float, default=8, metavar="SEGUNDOS", help="tempo mínimo de observação de cada um")
    ap.add_argument("--so", type=lambda t: [x for x in t.split(",") if x], default=[], metavar="RODADAS",
                    help="só estas rodadas: " + ", ".join([*RODADAS["lite"], *RODADAS["full"]]))
    ap.add_argument("--limite-min", type=float, default=60, metavar="MIN", help="por rodada")
    return Corpus(ap.parse_args(argv)).rodar()


if __name__ == "__main__":
    sys.exit(main())
