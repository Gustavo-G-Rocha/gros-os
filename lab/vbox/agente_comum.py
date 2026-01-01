"""O que caso-agente.py e caso-mcp.py têm em comum: preparar a sessão na VM, chamar o ajudante de dentro e dar o veredito.

Contrato com a noite (k09): `python lab/vbox/<caso>.py --vm NOME --saida PASTA` sai 0 se passou e grava
PASTA/resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha; e mais `itens` e
`nao_se_aplica`), PASTA/relatorio.md e as capturas.

Regras do veredito:
  - um item passou, falhou ou "não se aplica" por depender de um pacote que ainda não está na VM. O terceiro nunca conta
    como verde, e um caso sem nenhum item aprovado não passa;
  - uma parte que quebra no meio vira falha com o nome dela, e as outras rodam assim mesmo;
  - falha do produto não é consertada aqui: sai com a saída, a captura e o arquivo de quem ela é (`dono`).

Tempos, textos de botão e coordenadas ficam em AJUSTES; mudam sem editar nada: --ajuste sessao_s=60 --ajuste widget_xy=1100,780
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import re
import time
import traceback
from pathlib import Path

from agente_dentro import desembrulhar, embrulhar
from roteiro import AQUI, Parou, Roteiro, vm

_spec = importlib.util.spec_from_file_location("instalar_iso", AQUI / "instalar-iso.py")
instalar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(instalar_iso)
USUARIO, SENHA = instalar_iso.USUARIO, instalar_iso.SENHA

DENTRO = "/tmp/gros-caso"
AJUSTES = {
    "login_s": 420,             # boot até o login da serial
    "tela_login_s": 10,         # do sddm-greeter até ele aceitar a senha
    "plasma_s": 300,            # senha digitada até o plasmashell
    "sessao_s": 40,             # plasmashell até painel, atalhos e autostart prontos
    "dialogo_s": 4,             # tempo de um diálogo aparecer inteiro na tela
    "emergencia_s": 2.0,        # o critério do plano 5.2
    "widget_nome": "Agente do GROS",
    "widget_xy": "",            # "x,y" do ícone no painel, para clicar com o mouse em vez disso
    "botao_parar": "Parar o agente",
    "botao_permitir": "Permitir",
    "botao_negar": "Negar",
}


def opcoes_do_caso(doc: str, secoes, travas=()) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM já instalada pelo instalar-iso.py --manter (com ou sem gros-lab-)")
    ap.add_argument("--saida", required=True, help="pasta do resultado.json e das capturas")
    ap.add_argument("--iso", default="", help="nome da ISO de onde a VM veio (só vai para o resultado)")
    ap.add_argument("--secoes", default=",".join(secoes), help="só estas partes: " + ",".join(secoes))
    if travas:
        ap.add_argument("--sabotar", choices=travas, help="desliga uma trava antes (volta no fim): o caso TEM de sair 1")
    ap.add_argument("--ajuste", action="append", default=[], metavar="CHAVE=VALOR", help="ver AJUSTES em agente_comum.py")
    ap.set_defaults(sabotar="")
    a = ap.parse_args()
    a.secoes = [s for s in a.secoes.split(",") if s]
    ruins = [s for s in a.secoes if s not in secoes]
    if ruins:
        ap.error("não conheço a parte: " + ", ".join(ruins))
    for par in a.ajuste:
        chave, _, valor = par.partition("=")
        if chave not in AJUSTES:
            ap.error("não conheço o ajuste: " + chave)
        AJUSTES[chave] = type(AJUSTES[chave])(valor)
    return a


class Caso(Roteiro):
    def __init__(self, caso: str, titulo: str, a: argparse.Namespace):
        super().__init__(titulo, a.vm.removeprefix("gros-lab-"))
        try:
            self.pasta.rmdir()                          # o Roteiro cria a pasta da data; aqui quem manda é a --saida
        except OSError:
            pass
        self.pasta = Path(a.saida)
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)      # resultado velho não pode passar por este
        self.caso, self.a, self.inicio = caso, a, dt.datetime.now().isoformat(timespec="seconds")
        self.itens: list[dict] = []
        self.numeros: dict = {}
        self.fatos: dict = {}
        self.pedido = 0

    # ---- veredito
    def item(self, nome: str, passou: bool, detalhe="", dono: str = "") -> bool:
        passou = bool(passou)
        detalhe = detalhe if isinstance(detalhe, str) else json.dumps(detalhe, ensure_ascii=False, indent=1, default=str)
        it = {"nome": nome, "estado": "passou" if passou else "falhou"}
        if not passou:
            it |= {"detalhe": detalhe[-2000:], "dono": dono, "captura": self.captura("falha").name}
        self.itens.append(it)
        self.anotar(nome + ("" if passou else f" (de: {dono})" if dono else ""), passou, detalhe)
        return passou

    def nao_se_aplica(self, nome: str, pacote: str, motivo: str) -> None:
        self.itens.append({"nome": nome, "estado": "não se aplica", "pacote": pacote, "detalhe": motivo})
        self.anotar(f"{nome}: não se aplica, falta o {pacote}", False, motivo, obrigatoria=False)

    @property
    def passou(self) -> bool:
        estados = [i["estado"] for i in self.itens]
        return "falhou" not in estados and "passou" in estados

    def gravar(self) -> int:
        self.ok = self.passou
        ruins = [i for i in self.itens if i["estado"] == "falhou"]
        falha = "; ".join(i["nome"] + (f" [{i['dono']}]" if i.get("dono") else "") for i in ruins)
        if not ruins and not self.passou:
            falha = "nenhum item foi provado"
        self.relatorio()
        dados = {"caso": self.caso, "passou": self.passou, "inicio": self.inicio,
                 "fim": dt.datetime.now().isoformat(timespec="seconds"), "vm": "gros-lab-" + self.nome,
                 "iso": self.a.iso or self.fatos.get("versao", ""), "numeros": self.numeros,
                 "evidencias": sorted(p.name for p in self.pasta.iterdir() if p.suffix in (".png", ".log", ".md")),
                 "falha": falha, "sabotagem": self.a.sabotar,
                 "nao_se_aplica": [{"item": i["nome"], "pacote": i["pacote"]} for i in self.itens if i["estado"] == "não se aplica"],
                 "itens": self.itens}
        (self.pasta / "resultado.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if self.passou else 1

    # ---- falar com o ajudante de dentro
    def dentro(self, acao: str, prazo: float = 300, **args) -> dict:
        """Roda uma ação do agente_dentro.py na VM. Mensagem do kernel no meio da linha não perde o resultado: ele
        fica guardado lá e é relido, sem repetir a ação."""
        self.pedido += 1
        args["_id"] = self.pedido
        cod, saida = self.sh(f"python3 {DENTRO}/agente_dentro.py {acao} {embrulhar(args)}", prazo)
        for tentativa in range(3):
            m = re.search(r"RESULTADO ([A-Za-z0-9+/=]+)", saida)
            try:
                dados = desembrulhar(m.group(1)) if m else {}
            except Exception:  # noqa: BLE001 — base64, zlib ou JSON estragado pela serial: relê
                dados = {}
            if dados.pop("_id", None) == self.pedido:
                if "_quebrou" in dados:
                    raise RuntimeError(f"{acao}: {dados['_quebrou']}")
                return dados
            if tentativa < 2:
                time.sleep(1)
                _, saida = self.sh(f"cat {DENTRO}/ultimo", 60)
        raise RuntimeError(f"{acao}: a VM não devolveu resultado (código {cod}): {saida[-400:]}")

    def comando(self, comando: str, onde: str = "usuario", tempo: float = 120) -> dict:
        return self.dentro("comando", tempo + 30, comando=comando, onde=onde, tempo=tempo)

    def enviar(self, arquivo: Path) -> None:
        """Copia um arquivo pela serial, em pedaços; confere o sha256 lá dentro."""
        dados = arquivo.read_bytes().replace(b"\r\n", b"\n")
        texto, destino = embrulhar(dados.decode("utf-8")), f"{DENTRO}/{arquivo.name}"
        for _ in range(3):
            self.sh(f"mkdir -p {DENTRO} && : > {destino}.b64", 60)
            for i in range(0, len(texto), 1500):
                self.sh(f"printf %s {texto[i:i + 1500]} >> {destino}.b64", 60)
            abrir = ("import base64,json,sys,zlib; sys.stdout.reconfigure(newline=chr(10)); "
                     "sys.stdout.write(json.loads(zlib.decompress(base64.b64decode(sys.stdin.read()))))")
            cod, _ = self.sh(f"PYTHONIOENCODING=utf-8 python3 -c '{abrir}' < {destino}.b64 > {destino} && "
                             f"echo '{hashlib.sha256(dados).hexdigest()}  {destino}' | sha256sum -c", 60)
            if cod == 0:
                return
        raise Parou(f"não consegui copiar {arquivo.name} para a VM")

    # ---- chegar na sessão
    def preparar(self) -> None:
        if vm("estado", self.nome).stdout.strip() != "running":
            self.girar_serial()
            vm("ligar", self.nome)
            self.entrar_pela_serial(USUARIO, SENHA, AJUSTES["login_s"])
        elif self.sh("true", 30)[0] != 0:               # ligada, mas sem ninguém no shell da serial
            vm("serial", self.nome, "\\n", checar=False)
            self.entrar_pela_serial(USUARIO, SENHA, 60)
        if self.sh(f"test \"$(id -un)\" = {USUARIO}", 30)[0] != 0:
            raise Parou(f"o shell da serial não é do usuário {USUARIO}: a VM é a instalada pelo instalar-iso.py?")
        for arq in (AQUI / "agente_dentro.py", AQUI.parent.parent / "tests" / "mcp_cliente.py"):
            self.enviar(arq)
        self.sh(f"printf %s '{SENHA}' > {DENTRO}/senha && chmod 600 {DENTRO}/senha", 30)
        self.comando("dmesg -n 1", "raiz")              # o kernel para de escrever no meio da serial
        self.abrir_sessao()
        self.fatos = self.dentro("fatos")
        self.marco(f"na VM: {self.fatos}")

    def abrir_sessao(self) -> None:
        """Entra pela tela de login, se ainda não entrou, e deixa a sessão parada de pé (sem bloqueio nem assistente)."""
        if self.sh(f"pgrep -u {USUARIO} -x plasmashell", 30)[0] != 0:
            self.esperar_ate("pgrep -f sddm-greeter >/dev/null", 180, 3)
            time.sleep(AJUSTES["tela_login_s"])
            self.digitar(SENHA)
            self.tecla("enter")
            if not self.esperar_plasma(USUARIO, AJUSTES["plasma_s"]):
                raise Parou("a sessão Plasma não abriu")
            time.sleep(AJUSTES["sessao_s"])
        self.comando("loginctl unlock-sessions", "raiz")
        self.comando("systemctl --user is-active -q gros-caso-acordado || systemd-run --user --quiet --collect "
                     "--unit=gros-caso-acordado kde-inhibit --power --screenSaver sleep infinity; "
                     "pkill -u $(id -u) -f '[g]ros-boas-vindas'; true")
        self.dentro("tela_textos", programa="plasmashell", tempo=60)      # liga a acessibilidade, que é por sessão
        self.captura("sessao")

    def sair_e_entrar(self) -> None:
        """Encerra todas as sessões do usuário (a serial também) e entra de novo: é quando grupo novo passa a valer."""
        self.marco("saindo e entrando de novo")
        self.girar_serial()
        vm("serial", self.nome, f"echo '{SENHA}' | sudo -S loginctl terminate-user {USUARIO}\\n")
        time.sleep(15)
        self.entrar_pela_serial(USUARIO, SENHA, 120)
        self.abrir_sessao()
        self.fatos = self.dentro("fatos")

    def ir_para(self, nivel: int) -> None:
        r = self.dentro("nivel", nivel=nivel)
        if r["nivel"] != nivel:
            raise RuntimeError(f"gros agent level {nivel} não pegou: {r['saida'][-500:]}")

    def com_grupo(self) -> None:
        """Deixa o usuário como o assistente deixa nos níveis 2 e 3: no desenho antigo, no grupo gros-agent e com a
        sessão já trocada. No novo (ADR 0012 §10) só entra no grupo quem ligou o intermediário; aqui não se força."""
        if not self.fatos["grupo_so_com_intermediario"] and "gros-agent" not in self.fatos["grupos_sessao"]:
            self.dentro("grupo", entrar=True)
            self.sair_e_entrar()

    # ---- a volta completa
    def rodar(self, secoes: dict, limpar) -> int:
        """Prepara, roda cada parte escolhida, devolve a VM como estava e grava o resultado."""
        try:
            self.preparar()
            if self.a.sabotar:
                r = self.dentro("sabotar", trava=self.a.sabotar)
                self.marco(f"trava desligada de propósito: {self.a.sabotar} {r}")
                if r["codigo"] != 0:
                    raise Parou("não consegui desligar a trava; este teste não prova nada")
            for nome in self.a.secoes:
                self.marco("parte: " + nome)
                try:
                    secoes[nome](self)
                except Parou:
                    raise
                except Exception as e:  # noqa: BLE001 — a parte quebrou; as outras ainda valem
                    self.item(f"a parte '{nome}' chegou ao fim", False, traceback.format_exc()[-1500:],
                              f"roteiro ou produto: {type(e).__name__}")
        except Exception as e:  # noqa: BLE001 — sem resultado.json a noite não sabe o que houve
            self.item("o roteiro chegou ao fim", False, f"{e}\n{traceback.format_exc()[-1200:]}", "laboratório")
        finally:
            try:
                if self.a.sabotar:
                    self.dentro("sabotar", trava=self.a.sabotar, desfazer=True)
                limpar(self)
            except Exception as e:  # noqa: BLE001
                self.marco(f"aviso: não deu para devolver a VM como estava: {e}")
            self.captura("final")
        return self.gravar()
