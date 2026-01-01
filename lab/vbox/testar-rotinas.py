#!/usr/bin/env python3
"""A semana de rotinas sem ninguém (portão 4e), acelerada, num GROS instalado em VM.

    python lab/vbox/instalar-iso.py ISO --nome inst --manter              # primeiro: a VM instalada
    python lab/vbox/testar-rotinas.py --vm inst --saida D:/gros-lab/relatorios/4e [--rodadas …] [--iso NOME]

Adianta o relógio da VM noite a noite e deixa os timers dispararem sozinhos. Um repositório local oferece um pacote bom,
um cujo postinst falha e um que quebra um teste de fumaça: o bom tem de ficar, os outros dois têm de voltar sem ninguém
mexer. Depois: uma rodada sem rede, a volta da rede, e um PC que passou nove noites desligado. Tudo sem login no Claude.
As rodadas ia-* põem um Claude de mentira no /usr/bin/claude (nenhum login entra na VM) e conferem a atualização conduzida
por ele: a semana boa, o pacote que quebra, a IA que erra, que demora e que fica sem internet no meio. A tela-de-login
confere as rotinas do dono sem ninguém ter entrado: para ela valer, deixe a VM desligada antes (o roteiro a liga).
Deixe a VM na tela de login (sessão gráfica aberta conta como PC em uso). Leva de 1 a 3 horas; o que demora são os
testes de fumaça de cada atualização.

Sai 0 se tudo passou e grava PASTA/resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha),
PASTA/relatorio.md e PASTA/fatos.json (o que a VM respondeu em cada rodada).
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

from roteiro import AQUI, Parou, Roteiro, vm

_spec = importlib.util.spec_from_file_location("instalar_iso", AQUI / "instalar-iso.py")
instalar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(instalar_iso)
USUARIO, SENHA = instalar_iso.USUARIO, instalar_iso.SENHA

DENTRO = "/var/tmp/teste-rotinas"
BOM, POSTINST, FUMACA = "teste-rotinas-bom", "teste-rotinas-postinst", "teste-rotinas-fumaca"
RODADAS = [
    {"nome": "noite-1", "oferta": {BOM: "2"}},
    *[{"nome": f"noite-{n}"} for n in range(2, 8)],
    {"nome": "postinst-ruim", "oferta": {POSTINST: "2"}, "mensageiro": True},
    {"nome": "fumaca-ruim", "dias": 7, "oferta": {FUMACA: "2"}, "mensageiro": True},
    {"nome": "sem-rede", "dias": 7, "sem_rede": True, "oferta": {BOM: "3"}},
    {"nome": "rede-voltou", "oferta": {BOM: "3"}},
    {"nome": "noites-desligado", "dias": 9, "hora": 15, "oferta": {BOM: "4"}},
    {"nome": "tela-de-login", "dias": 7, "dono": True},
    {"nome": "ia-boa", "ia": "boa", "oferta": {BOM: "5"}},
    {"nome": "ia-quebra", "dias": 7, "ia": "quebra", "oferta": {BOM: "6", FUMACA: "2"}},
    {"nome": "ia-erra", "dias": 7, "ia": "erra", "oferta": {BOM: "7"}},
    {"nome": "ia-demora", "dias": 7, "ia": "demora", "oferta": {BOM: "8"}},
    {"nome": "ia-sem-internet", "dias": 7, "ia": "sem-internet", "oferta": {BOM: "9"}},
]
# rodada -> (versão do pacote bom no fim, por que a IA saiu; vazio = conduziu até o fim)
COM_IA = {"ia-boa": ("5", ""), "ia-quebra": ("6", ""), "ia-erra": ("7", "fora do combinado"),
          "ia-demora": ("8", "demorou demais"), "ia-sem-internet": ("9", "sem internet")}


def avaliar(f: dict) -> list[tuple[str, bool, str]]:
    """(o que se esperava, aconteceu?, o que veio) para os fatos de uma rodada."""
    nome = f["nome"]
    if "quebrou" in f:
        return [(f"{nome}: a rodada terminou", False, f["quebrou"])]
    def regs(rotina):
        return [r for r in f["registros"] if r.get("rotina") == rotina]
    saude, atual = regs("saude-diaria"), regs("atualizacao-semanal")
    ult = atual[-1] if atual else {}
    versoes, resumo = f["versoes"], str(ult.get("resumo") or "")
    veio = json.dumps({k: f[k] for k in ("registros", "versoes", "falhas", "dpkg_audit", "fumaca")}, ensure_ascii=False, indent=1)
    itens = [(f"{nome}: as unidades terminaram", all(f["terminou"].values()), veio),
             (f"{nome}: a saúde rodou uma vez", len(saude) == 1 and saude[0]["nivel"] in ("ok", "problema"), veio),
             (f"{nome}: nenhuma unidade gros-* com falha", not f["falhas"], veio)]

    def ficou(pacote, versao):
        return versoes.get(pacote) == f"{versao} installed" and not f["dpkg_audit"] and f["fumaca"] == 0
    if re.fullmatch(r"noite-[2-7]", nome):
        itens.append((f"{nome}: a atualização semanal não rodou de novo", not atual, veio))
    elif nome in ("noite-1", "rede-voltou", "noites-desligado"):
        versao = {"noite-1": "2", "rede-voltou": "3", "noites-desligado": "4"}[nome]
        itens.append((f"{nome}: a atualização boa entrou sozinha",
                      len(atual) == 1 and ult.get("nivel") == "ok" and "atualizado(s)" in resumo and ficou(BOM, versao), veio))
    elif nome in ("postinst-ruim", "fumaca-ruim"):
        pacote, motivo = {"postinst-ruim": (POSTINST, "apt upgrade falhou"), "fumaca-ruim": (FUMACA, "90-teste-rotinas")}[nome]
        itens.append((f"{nome}: a atualização ruim voltou sozinha",
                      len(atual) == 1 and ult.get("nivel") == "falhou" and "rollback automático ok" in resumo
                      and motivo in resumo and ficou(pacote, "1"), veio))
        ia = [r for r in f["registros"] if str(r.get("rotina") or "").startswith("ia:")]
        itens.append((f"{nome}: sem login, o pedido de IA foi pulado e registrado",
                      bool(ia) and all("IA pulada" in str(r.get("resumo")) for r in ia if r.get("rotina") != "ia:login"), veio))
    elif nome in COM_IA:
        versao, saiu = COM_IA[nome]
        quebrou = nome == "ia-quebra"
        itens.append((f"{nome}: a atualização terminou na mesma noite",
                      len(atual) == 1 and ult.get("nivel") == ("problema" if quebrou else "ok") and "atualizado(s)" in resumo
                      and ficou(BOM, versao) and (not quebrou or ficou(FUMACA, "1")), veio))
        ia = [str(r.get("resumo")) for r in f["registros"] if r.get("rotina") == "ia:atualizacao-semanal"]
        itens.append((f"{nome}: " + (f"a IA saiu ({saiu}) e o script seguiu sozinho" if saiu else "a IA conduziu até o fim"),
                      len(ia) == 1 and ("IA pulada: " in ia[0] and saiu in ia[0] if saiu else "conduziu a atualização" in ia[0]),
                      json.dumps(ia, ensure_ascii=False)))
        fala = [x for x in f.get("conversas", []) if x.get("conversa")]
        itens.append((f"{nome}: uma conversa só, como o dono e sem ferramenta",
                      len(fala) == 1 and fala[0]["uid"] >= 1000 and fala[0]["ferramentas"] == "", json.dumps(fala)))
    elif nome == "tela-de-login":
        d = f["dono"]
        antes = d["subiu_s"] is not None and all(d["subiu_s"] < x for x in d["logins_s"])
        itens += [(f"{nome}: o systemd do dono sobe no boot, antes de ele entrar", d["linger"] == "yes" and antes, json.dumps(d)),
                  (f"{nome}: a higiene do ROS rodou com o PC na tela de login",
                   d["area_de_trabalho"] != "active" and (d["higiene_completa"] or 0) >= (d["inicio"] or float("inf")), json.dumps(d)),
                  (f"{nome}: o que precisa da área de trabalho esperou, e nada falhou",
                   not d["remoto_rodou"] and not d["extensoes_rodou"] and not d["falhas"], json.dumps(d))]
    elif nome == "sem-rede":
        itens.append((f"{nome}: sem rede, nada foi instalado e ficou registrado",
                      len(atual) == 1 and "apt update falhou" in resumo and versoes.get(BOM, "").startswith("2 "), veio))
    return itens


class Semana(Roteiro):
    def __init__(self, a: argparse.Namespace):
        super().__init__("Semana de rotinas (portão 4e)", a.vm.removeprefix("gros-lab-"))
        try:
            self.pasta.rmdir()                          # o Roteiro cria a pasta da data; aqui quem manda é a --saida
        except OSError:
            pass
        self.pasta = Path(a.saida)
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)      # resultado velho não pode passar por este
        self.iso, self.inicio, self.fatos = a.iso, dt.datetime.now().isoformat(timespec="seconds"), []

    def raiz(self, comando: str, tempo: float = 120) -> tuple[int, str]:
        """Como root. A senha é a do usuário de laboratório que o instalar-iso.py criou."""
        return self.sh(f"echo {shlex.quote(SENHA)} | sudo -S -p '' sh -c {shlex.quote(comando)}", tempo)

    def enviar(self, arquivo: Path) -> None:
        dados = arquivo.read_bytes().replace(b"\r\n", b"\n")
        texto, destino = base64.b64encode(gzip.compress(dados, mtime=0)).decode(), f"{DENTRO}/{arquivo.name}"
        for _ in range(3):
            self.sh(f"mkdir -p {DENTRO} && : > {destino}.b64", 60)
            for i in range(0, len(texto), 1500):
                self.sh(f"printf %s {texto[i:i + 1500]} >> {destino}.b64", 60)
            if self.sh(f"base64 -d {destino}.b64 | gunzip > {destino} && "
                       f"echo '{hashlib.sha256(dados).hexdigest()}  {destino}' | sha256sum -c", 60)[0] == 0:
                return
        raise Parou(f"não consegui copiar {arquivo.name} para a VM")

    def dentro(self, acao: str, arg: str = "-", tempo: float = 600) -> dict:
        """Roda uma ação do rotinas_dentro.py em segundo plano e espera o arquivo de resultado."""
        saida = f"{DENTRO}/{acao}-{len(self.fatos)}.json"
        self.raiz(f"rm -f {saida}; setsid nohup python3 {DENTRO}/rotinas_dentro.py {acao} {shlex.quote(arg)} {saida} "
                  f"> {DENTRO}/{acao}.log 2>&1 < /dev/null &", 60)
        fim = time.time() + tempo
        while time.time() < fim:
            if self.sh(f"test -s {saida}", 60)[0] == 0:
                for _ in range(3):                      # mensagem do kernel no meio da linha estraga o base64: relê
                    m = re.search(r"INI([A-Za-z0-9+/=\s]+)FIM", self.sh(f"echo INI$(base64 -w0 {saida})FIM", 60)[1])
                    try:
                        return json.loads(base64.b64decode(re.sub(r"\s", "", m.group(1))))
                    except (AttributeError, ValueError):
                        time.sleep(1)
                raise Parou(f"{acao}: não consegui ler o resultado")
            time.sleep(10)
        raise Parou(f"{acao}: não terminou em {tempo:.0f} s: {self.sh(f'tail -5 {DENTRO}/{acao}.log', 60)[1]}")

    def rodar(self, rodadas: list[dict]) -> None:
        if vm("estado", self.nome).stdout.strip() != "running":
            self.girar_serial()
            vm("ligar", self.nome)
            self.entrar_pela_serial(USUARIO, SENHA, 420)
        elif self.sh("true", 30)[0] != 0:
            raise Parou("a VM está ligada, mas sem shell na serial: desligue-a e rode de novo")
        if self.raiz("test $(id -u) = 0 && dmesg -n 1")[0] != 0:
            raise Parou("o sudo não aceitou a senha do laboratório")
        if not self.iso:
            self.iso = self.sh(". /etc/os-release; echo $PRETTY_NAME $VERSION_ID", 60)[1][-80:]
        self.enviar(AQUI / "rotinas_dentro.py")
        pronto = self.dentro("preparar", USUARIO)
        self.anotar("a VM está pronta (timers, snapper, repositório local)",
                    bool(pronto.get("timers") and pronto.get("snapper")), json.dumps(pronto, ensure_ascii=False))
        if not self.ok:
            raise Parou("sem os timers ou sem o snapper não há o que provar")
        try:
            for p in rodadas:
                self.marco(f"rodada {p['nome']}")
                f = {"nome": p["nome"], **self.dentro("rodada", json.dumps(p), 7200)}
                self.fatos.append(f)
                for desc, passou, veio in avaliar(f):
                    self.anotar(desc, passou, veio)
                if not self.ok:
                    self.captura(p["nome"])
        finally:
            self.dentro("limpar", tempo=600)

    def gravar(self, parou: str = "") -> int:
        self.relatorio()
        (self.pasta / "fatos.json").write_text(json.dumps(self.fatos, ensure_ascii=False, indent=1), encoding="utf-8")
        ruins = [d for d, obrig, passou, _ in self.checagens if obrig and not passou] + ([parou] if parou else [])
        passou = self.ok and not ruins and bool(self.fatos)
        regs = [r for f in self.fatos for r in f.get("registros", [])]
        dados = {"caso": "semana-de-rotinas", "passou": passou, "inicio": self.inicio,
                 "fim": dt.datetime.now().isoformat(timespec="seconds"), "vm": "gros-lab-" + self.nome, "iso": self.iso,
                 "numeros": {"rodadas": len(self.fatos), "saude": sum(r["rotina"] == "saude-diaria" for r in regs),
                             "atualizacoes": sum(r["rotina"] == "atualizacao-semanal" and r["nivel"] == "ok" for r in regs),
                             "voltas_automaticas": sum("rollback automático ok" in str(r["resumo"]) for r in regs)},
                 "evidencias": sorted(p.name for p in self.pasta.iterdir() if p.suffix in (".png", ".log", ".md") or p.name == "fatos.json"),
                 "falha": "; ".join(ruins) or ("" if passou else "nenhuma rodada foi feita")}
        (self.pasta / "resultado.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if passou else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM instalada pelo instalar-iso.py --manter (com ou sem gros-lab-)")
    ap.add_argument("--saida", required=True, help="pasta do resultado.json")
    ap.add_argument("--iso", default="", help="nome da ISO de onde a VM veio (só vai para o resultado)")
    ap.add_argument("--rodadas", default="", help="só estas, na ordem dada: " + ",".join(p["nome"] for p in RODADAS))
    a = ap.parse_args()
    por_nome = {p["nome"]: p for p in RODADAS}
    nomes = [n for n in a.rodadas.split(",") if n] or list(por_nome)
    if set(nomes) - set(por_nome):
        ap.error("não conheço a rodada: " + ", ".join(sorted(set(nomes) - set(por_nome))))
    s, parou = Semana(a), ""
    try:
        s.rodar([por_nome[n] for n in nomes])
    except (Parou, RuntimeError) as e:
        parou = f"interrompido: {e}"
        s.marco(parou)
        s.ok = False
    return s.gravar(parou)


if __name__ == "__main__":
    sys.exit(main())
