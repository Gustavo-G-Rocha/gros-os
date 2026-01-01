#!/usr/bin/env python3
"""O agente vê e muda o desktop (spike F, ADR 0036), num GROS instalado em VM.

    python lab/vbox/instalar-iso.py ISO --nome inst --manter              # primeiro: a VM instalada
    python lab/vbox/testar-desktop.py --vm inst --saida D:/gros-lab/relatorios/spike-f [--so foto,janelas,…] [--iso NOME]

Entra pela tela de login, abre um Konsole e, de dentro dele, chama o gros-mcp instalado como o Claude chama: fotografa a
tela, lista e troca de janela, bloqueia a tela e tenta de novo, muda e desfaz configuração, programa padrão e cor do tema,
troca a resolução sem ninguém confirmar e passa do tema escuro ao claro com uma captura de cada. Não usa login do Claude.
Leva uns 10 minutos, e a VM fica ligada, com tudo como estava.

Sai 0 se tudo passou e grava PASTA/resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha),
PASTA/relatorio.md, PASTA/fatos.json e PASTA/agente-*.jpg, que são as fotos que o agente tirou.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import importlib.util
import json
import re
import shlex
import sys
import time
from pathlib import Path

from roteiro import AQUI, SESSAO, Parou, Roteiro, vm

_spec = importlib.util.spec_from_file_location("instalar_iso", AQUI / "instalar-iso.py")
instalar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(instalar_iso)
USUARIO, SENHA = instalar_iso.USUARIO, instalar_iso.SENHA

DENTRO = "/var/tmp/teste-desktop"
PEDACO = 1500                       # caracteres por comando na serial


class Desktop(Roteiro):
    def __init__(self, a: argparse.Namespace):
        super().__init__("O agente vê e muda o desktop (spike F)", a.vm.removeprefix("gros-lab-"))
        try:
            self.pasta.rmdir()                          # o Roteiro cria a pasta da data; aqui quem manda é a --saida
        except OSError:
            pass
        self.pasta = Path(a.saida)
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)      # resultado velho não pode passar por este
        self.iso, self.so, self.fatos = a.iso, a.so, {}
        self.inicio = dt.datetime.now().isoformat(timespec="seconds")

    def enviar(self, arquivo: Path) -> None:
        dados = arquivo.read_bytes().replace(b"\r\n", b"\n")
        texto, destino = base64.b64encode(gzip.compress(dados, mtime=0)).decode(), f"{DENTRO}/{arquivo.name}"
        for _ in range(3):
            self.sh(f"mkdir -p {DENTRO} && : > {destino}.b64", 60)
            for i in range(0, len(texto), PEDACO):
                self.sh(f"printf %s {texto[i:i + PEDACO]} >> {destino}.b64", 60)
            if self.sh(f"base64 -d {destino}.b64 | gunzip > {destino} && "
                       f"echo '{hashlib.sha256(dados).hexdigest()}  {destino}' | sha256sum -c", 60)[0] == 0:
                return
        raise Parou(f"não consegui copiar {arquivo.name} para a VM")

    def trazer(self, caminho: str) -> bytes:
        """Um arquivo da VM pela serial, em pedaços, conferido pelo sha256."""
        for _ in range(3):                              # mensagem do kernel no meio estraga um pedaço: tenta de novo
            m = re.search(r"([0-9a-f]{64}) +(\d+)", self.sh(f"echo $(sha256sum < {caminho} | cut -c1-64) $(stat -c %s {caminho})", 60)[1])
            if not m:
                continue
            partes, passo = [], 6000
            for i in range(0, int(m.group(2)), passo):
                p = re.search(r"INI([A-Za-z0-9+/=\s]*)FIM",
                              self.sh(f"echo INI$(tail -c +{i + 1} {caminho} | head -c {passo} | base64 -w0)FIM", 60)[1])
                partes.append(re.sub(r"\s", "", p.group(1)) if p else "")
            try:
                dados = b"".join(base64.b64decode(p) for p in partes)
            except ValueError:
                continue
            if hashlib.sha256(dados).hexdigest() == m.group(1):
                return dados
        raise Parou(f"não consegui trazer {caminho} da VM")

    def entrar(self) -> None:
        if vm("estado", self.nome).stdout.strip() != "running":
            self.girar_serial()
            vm("ligar", self.nome)
            self.entrar_pela_serial(USUARIO, SENHA, 420)
        elif self.sh("true", 30)[0] != 0:
            raise Parou("a VM está ligada, mas sem shell na serial: desligue-a e rode de novo")
        if not self.iso:
            self.iso = self.sh(". /etc/os-release; echo $PRETTY_NAME $VERSION_ID", 60)[1][-80:]
        if self.sh(f"pgrep -u {USUARIO} -x plasmashell >/dev/null", 60)[0] != 0:
            if not self.esperar_ate("pgrep -f '[s]ddm-greeter' >/dev/null", 180, 5):
                raise Parou("a tela de login não apareceu")
            time.sleep(10)                              # o greeter ainda está desenhando
            self.digitar(SENHA)
            self.tecla("enter")
            if not self.esperar_plasma(USUARIO, 300):
                raise Parou("o login pela tela não chegou na área de trabalho")
            time.sleep(40)                              # painel, papel de parede e o que abre no primeiro login

    def rodar(self) -> None:
        self.entrar()
        self.enviar(AQUI / "desktop_dentro.py")
        self.captura("antes")
        self.sh(f"rm -rf {DENTRO}/saida; mkdir -p {DENTRO}/saida", 60)
        so = f" --so {shlex.quote(self.so)}" if self.so else ""
        dentro = f"python3 {DENTRO}/desktop_dentro.py {DENTRO}/saida{so} 2>&1 | tee {DENTRO}/saida/log.txt"
        self.sh(f"{SESSAO}; setsid konsole -e sh -c {shlex.quote(dentro)} > {DENTRO}/konsole.log 2>&1 < /dev/null &", 60)
        if not self.esperar_ate(f"test -s {DENTRO}/saida/fatos.json", 900, 10):
            raise Parou("o teste dentro da sessão não terminou em 15 min: "
                        + self.sh(f"tail -5 {DENTRO}/saida/log.txt {DENTRO}/konsole.log", 60)[1])
        self.captura("depois")
        self.fatos = json.loads(self.trazer(f"{DENTRO}/saida/fatos.json"))
        for desc, passou, veio in self.fatos["itens"]:
            self.anotar(desc, passou, veio)
        for desc, motivo in self.fatos["pulados"]:
            self.marco(f"não provado: {desc} ({motivo})")
        for nome in self.fatos["fotos"]:
            (self.pasta / f"agente-{nome}").write_bytes(self.trazer(f"{DENTRO}/saida/{nome}"))
            self.linhas.append(f"\n![foto que o agente tirou: {nome}](agente-{nome})\n")

    def gravar(self, parou: str = "") -> int:
        self.relatorio()
        (self.pasta / "fatos.json").write_text(json.dumps(self.fatos, ensure_ascii=False, indent=1), encoding="utf-8")
        ruins = [d for d, obrig, passou, _ in self.checagens if obrig and not passou] + ([parou] if parou else [])
        passou = self.ok and not ruins and bool(self.fatos.get("itens"))
        dados = {"caso": "mcp-de-desktop", "passou": passou, "inicio": self.inicio,
                 "fim": dt.datetime.now().isoformat(timespec="seconds"), "vm": "gros-lab-" + self.nome, "iso": self.iso,
                 "numeros": {**self.fatos.get("numeros", {}), "itens": len(self.checagens), "pulados": len(self.fatos.get("pulados", []))},
                 "evidencias": sorted(p.name for p in self.pasta.iterdir() if p.suffix in (".png", ".jpg", ".log", ".md") or p.name == "fatos.json"),
                 "falha": "; ".join(ruins) or ("" if passou else "nada foi provado")}
        (self.pasta / "resultado.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if passou else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM instalada pelo instalar-iso.py --manter (com ou sem gros-lab-)")
    ap.add_argument("--saida", required=True, help="pasta do resultado.json")
    ap.add_argument("--iso", default="", help="nome da ISO de onde a VM veio (só vai para o resultado)")
    ap.add_argument("--so", default="", help="só estes blocos: janelas,foto,config,aplicativo,monitor,token,tema")
    d, parou = Desktop(ap.parse_args()), ""
    try:
        d.rodar()
    except (Parou, RuntimeError, ValueError) as e:
        parou = f"interrompido: {e}"
        d.marco(parou)
        d.captura("parou")
        d.ok = False
    return d.gravar(parou)


if __name__ == "__main__":
    sys.exit(main())
