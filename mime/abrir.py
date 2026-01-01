#!/usr/bin/env python3
"""Abre um programa na sessão do Plasma e diz se ele abriu de verdade (plano mestre 8.3, 8.4 e critério 6 do Portão).

Ficar de pé não prova nada: um programa mostrando "erro ao abrir" também fica. O que vale é uma janela nova com o nome do
arquivo no título, sem diálogo de erro, com o processo sem sair com erro. As janelas são lidas do KWin por um script
carregado pelo D-Bus e descarregado em seguida. A janela pode ser de outro processo (programa de instância única).

Programa que não põe o nome no título tem o critério dele, com o motivo, em mime/abertura.ini. Quem usa: checar-mime.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import signal
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

LIMITE = 60.0           # quanto esperar a janela aparecer (primeira abertura do LibreOffice numa VM lenta)
ASSENTAR = 2.0          # a janela boa tem de continuar boa por este tempo: o erro costuma vir logo depois dela
FECHAR = 8.0            # depois de pedir para fechar, quanto esperar antes de matar

RE_ERRO = re.compile(
    r"\b(erros?|errors?|falha|falhou|failed|failure|desculpe|sorry|crash(ed)?|exception|exce[çc][ãa]o)\b"
    r"|\bn[ãa]o (foi|é|e) poss[íi]vel\b|\bn[ãa]o (p[ôo]de|conseguiu)\b|\b(cannot|can't|could not|couldn't|unable to)\b"
    r"|fechou inesperadamente", re.I)
# janela destes programas é sempre um aviso, qualquer que seja o título (o acao do gros-mime avisa pelo kdialog)
RE_AVISO = re.compile(r"kdialog|drkonqi|xmessage|zenity", re.I)
# o que aparece sozinho na sessão e não é resposta ao que foi aberto
RE_DA_SESSAO = re.compile(r"plasmashell|spectacle|ksmserver|krunner|polkit-kde|gros-boas-vindas|xwaylandvideobridge", re.I)


class SemKWin(RuntimeError):
    """Não há sessão do KWin para olhar: nada pode ser provado."""


# ---------------------------------------------------------------- critério

@dataclass(frozen=True)
class Regra:
    """Critério próprio de um .desktop (uma seção do abertura.ini)."""
    titulo: str = ""            # expressão que o título tem de ter quando o nome do arquivo não aparece nele
    classe: str = ""            # e, se dita, a classe da janela
    processo: str = ""          # e, se dito, um processo descendente do que foi aberto (linha de comando)
    dialogos: str = ""          # diálogos que este programa abre sem ser erro
    aviso: str = ""             # caixa do kdialog que é a resposta certa (a ação pergunta ou explica), com o nome do arquivo no título
    primeira: str = ""          # pergunta da primeira vez, que esconde o documento: é fechada uma vez e fica anotada
    limite: float = 0           # segundos até a janela aparecer, quando os 60 não bastam
    motivo: str = ""


def ler_regras(caminho: Path) -> dict[str, Regra]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(caminho, encoding="utf-8")
    regras = {}
    for desktop in cp.sections():
        s = cp[desktop]
        if ruins := set(s) - set(Regra.__dataclass_fields__):
            raise ValueError(f"{caminho}: [{desktop}] tem campo desconhecido: {', '.join(sorted(ruins))}")
        if not s.get("motivo"):
            raise ValueError(f"{caminho}: [{desktop}] sem motivo")
        textos = {c: s.get(c, "") for c in ("titulo", "classe", "processo", "dialogos", "aviso", "primeira")}
        for expr in textos.values():
            re.compile(expr)
        regras[desktop] = Regra(**textos, limite=s.getfloat("limite", 0), motivo=s["motivo"])
    return regras


def igualar(texto: str) -> str:
    return unicodedata.normalize("NFC", texto).casefold()


def nome_no_titulo(titulo: str, arquivo: str) -> str:
    """"nome", "nome sem extensão" (KiCad, GIMP, FreeCAD) ou "" se o título não fala do arquivo."""
    titulo, nome = igualar(titulo), igualar(os.path.basename(arquivo))
    if nome in titulo:
        return "nome"
    for base in dict.fromkeys((nome.rsplit(".", 1)[0], nome.split(".", 1)[0])):
        # "robo.rviz - RViz" não fala do robo.urdf: o nome seguido de outra extensão é outro arquivo
        if len(base) >= 3 and re.search(rf"(?<!\w){re.escape(base)}(?!\w|\.\w)", titulo):
            return "nome sem extensão"
    return ""


def titulo_de_erro(titulo: str, arquivo: str | None) -> bool:
    if arquivo:                                 # um arquivo chamado "erros.txt" não é um erro
        nome = igualar(os.path.basename(arquivo))
        titulo = igualar(titulo).replace(nome, " ").replace(nome.rsplit(".", 1)[0], " ")
    return bool(RE_ERRO.search(titulo))


@dataclass
class Olhar:
    """O que as janelas dizem num instante."""
    janela: dict | None = None      # a janela que prova a abertura
    criterio: str = ""
    erro: str = ""                  # diálogo de erro: reprova na hora
    dialogos: list[str] = field(default_factory=list)       # diálogo que ninguém explicou: reprova se ficar
    novas: list[dict] = field(default_factory=list)


def rotulo(j: dict) -> str:
    return f"“{j['titulo']}” ({j['classe'] or '?'})"


def olhar(antes: list[dict], agora: list[dict], arquivo: str | None, regra: Regra = Regra()) -> Olhar:
    """Compara as janelas de antes de abrir com as de agora. Sem arquivo (modo programas), qualquer janela normal prova."""
    velhas = {j["id"]: j["titulo"] for j in antes}
    o = Olhar()
    for j in agora:
        if j.get("enfeite") or RE_DA_SESSAO.search(j["classe"]):
            continue
        nova = j["id"] not in velhas
        if not nova and (velhas[j["id"]] == j["titulo"] or not arquivo):
            continue
        if nova:
            o.novas.append(j)
            if (arquivo and regra.aviso and RE_AVISO.search(j["classe"]) and re.search(regra.aviso, j["titulo"], re.I)
                    and nome_no_titulo(j["titulo"], arquivo) == "nome"):
                if not regra.titulo:            # com título na regra, a prova é a janela que vem depois da caixa
                    o.janela, o.criterio = j, "critério próprio"
                continue
            if RE_AVISO.search(j["classe"]) or titulo_de_erro(j["titulo"], arquivo):
                o.erro = o.erro or f"diálogo de erro: {rotulo(j)}"
                continue
        criterio = ""
        if arquivo:                             # janela que já existia só vale se o título passou a falar do arquivo
            criterio = nome_no_titulo(j["titulo"], arquivo)
            if criterio and not nova and nome_no_titulo(velhas[j["id"]], arquivo):
                criterio = ""
            if (not criterio and nova and regra.titulo and re.search(regra.titulo, j["titulo"], re.I)
                    and (not regra.classe or re.search(regra.classe, j["classe"], re.I))):
                criterio = "critério próprio"
        elif not j["filha"]:
            criterio = "janela"
        if criterio:
            if o.janela is None or (criterio == "nome" and o.criterio != "nome"):
                o.janela, o.criterio = j, criterio
        elif nova and j["filha"] and not (regra.dialogos and re.search(regra.dialogos, j["titulo"], re.I)):
            o.dialogos.append(rotulo(j))
    return o


@dataclass
class Abertura:
    passou: bool
    motivo: str
    janela: str = ""
    criterio: str = ""
    segundos: float = 0.0
    codigo: int | None = None       # com que saiu; None = estava de pé
    stderr: str = ""
    captura: str = ""
    sem_captura: str = ""           # por que não há captura
    dialogos: list[str] = field(default_factory=list)
    fechados: list[str] = field(default_factory=list)       # perguntas de primeira vez que o conferidor fechou


# ---------------------------------------------------------------- o KWin

JS = """
var P = %s, achadas = [], ws = workspace;
var lista = ws.windowList();
for (var i = 0; i < lista.length; i++) {
    var w = lista[i];
    if (P.fechar.indexOf(String(w.internalId)) >= 0) { w.closeWindow(); }
    achadas.push({id: String(w.internalId), titulo: String(w.caption), classe: String(w.resourceClass), pid: w.pid,
                  filha: !!(w.dialog || w.transient || w.modal),
                  enfeite: !(w.normalWindow || w.dialog) || !!(w.splash || w.popupWindow)});
}
callDBus("%s", "/", "org.gros.Janelas", "ver", JSON.stringify(achadas));
"""


class Tela:
    """As janelas da sessão, pelo KWin."""

    def __init__(self):
        try:
            import dbus
            import dbus.service
            from dbus.mainloop.glib import DBusGMainLoop
            from gi.repository import GLib
        except ImportError as e:
            raise SemKWin(f"faltam python3-dbus e python3-gi para falar com o KWin ({e})") from None
        DBusGMainLoop(set_as_default=True)
        self.dbus, self.contexto, self.resposta, self.vez = dbus, GLib.MainContext.default(), None, 0
        self.servico = f"org.gros.Janelas.p{os.getpid()}"
        eu = self

        class Escuta(dbus.service.Object):
            @dbus.service.method("org.gros.Janelas", in_signature="s")
            def ver(self, texto):
                eu.resposta = json.loads(str(texto))
        try:
            self.bus = dbus.SessionBus()
            self.nome = dbus.service.BusName(self.servico, self.bus)
            self.escuta = Escuta(self.nome, "/")
            # introspect=False: o loadScript tem duas formas, e a introspecção do python3-dbus fica só com uma
            self.scripts = dbus.Interface(self.bus.get_object("org.kde.KWin", "/Scripting", introspect=False), "org.kde.kwin.Scripting")
        except dbus.DBusException as e:
            raise SemKWin(f"não achei o KWin nesta sessão ({e.get_dbus_message()})") from None

    def janelas(self, fechar: tuple[str, ...] = ()) -> list[dict]:
        erro = "não respondeu"
        for _ in range(3):                      # com a máquina sem fôlego o KWin demora
            try:
                if (r := self._perguntar(fechar)) is not None:
                    return r
            except self.dbus.DBusException as e:
                erro = str(e.get_dbus_message())
                time.sleep(2)
        raise SemKWin(f"o KWin parou de responder: {erro}")

    def _perguntar(self, fechar) -> list[dict] | None:
        self.vez += 1
        nome = f"{self.servico}.{self.vez}"
        fd, arq = tempfile.mkstemp(prefix="gros-janelas-", suffix=".js", dir=os.environ.get("XDG_RUNTIME_DIR"))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(JS % (json.dumps({"fechar": list(fechar)}), self.servico))
            self.resposta = None
            num = int(self.scripts.loadScript(arq, nome))
            try:
                obj = self.bus.get_object("org.kde.KWin", f"/Scripting/Script{num}", introspect=False)
                self.dbus.Interface(obj, "org.kde.kwin.Script").run()
                fim = time.monotonic() + 10
                while self.resposta is None and time.monotonic() < fim:
                    if not self.contexto.iteration(False):
                        time.sleep(0.02)
            finally:
                self.scripts.unloadScript(nome)
        finally:
            os.unlink(arq)
        return self.resposta

    def capturar(self, destino: Path) -> str:
        """A tela inteira num PNG, pelo Spectacle em segundo plano (só ele tem licença do KWin). Devolve o erro, ou ""."""
        with tempfile.TemporaryDirectory(prefix="gros-captura-") as d:
            png = Path(d) / "tela.png"
            try:
                r = subprocess.run(["spectacle", "--background", "--nonotify", "--fullscreen", "--output", str(png)],
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
                dados = png.read_bytes() if png.exists() else b""
            except (OSError, subprocess.TimeoutExpired) as e:
                return f"spectacle: {e}"
        if not dados:
            disse = " ".join(r.stderr.decode(errors="replace").split())[-300:]
            return f"o spectacle saiu com {r.returncode} sem gravar" + (f": {disse}" if disse else "")
        gravar(destino, dados)
        return ""


def gravar(destino: Path, dados: bytes | str) -> None:
    """Escreve ao lado e troca de nome: um link simbólico com o nome do destino é substituído, nunca seguido."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".gros-", dir=destino.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dados.encode("utf-8") if isinstance(dados, str) else dados)
        os.chmod(tmp, 0o644)
        os.replace(tmp, destino)
    except BaseException:
        os.unlink(tmp)
        raise


# ---------------------------------------------------------------- abrir

def vivos() -> set[int]:
    return {int(d) for d in os.listdir("/proc") if d.isdigit()}


def fechar(tela, proc: subprocess.Popen, antes: list[dict], pids_antes: set[int]) -> None:
    """Pede para as janelas novas fecharem e só depois mata (o LibreOffice morto pergunta pela recuperação na próxima vez).
    Processo que já existia antes de abrir nunca é morto."""
    velhas, pids, pedir_em = {j["id"] for j in antes}, set(), 0.0
    fim, aperto = time.monotonic() + FECHAR, time.monotonic() + FECHAR / 2
    while True:
        novas = [j for j in tela.janelas() if j["id"] not in velhas and not RE_DA_SESSAO.search(j["classe"])]
        pids |= {j["pid"] for j in novas if j["pid"] > 1} - pids_antes
        if not novas and (proc.poll() is not None or time.monotonic() >= aperto):
            break
        if time.monotonic() >= fim:
            break
        if novas and time.monotonic() >= pedir_em:      # de novo de tempos em tempos: a janela só fecha depois do diálogo dela
            tela.janelas(tuple(j["id"] for j in novas))
            pedir_em = time.monotonic() + 1.5
        time.sleep(0.3)
    for sinal, espera in ((signal.SIGTERM, 3.0), (signal.SIGKILL, 3.0)):
        try:
            os.killpg(proc.pid, sinal)
        except (ProcessLookupError, PermissionError):
            pass
        for p in pids:
            try:
                os.kill(p, sinal)
            except (ProcessLookupError, PermissionError):
                pass
        ate = time.monotonic() + espera
        while time.monotonic() < ate:
            proc.poll()
            if not grupo_vivo(proc.pid) and not pids & vivos():
                return
            time.sleep(0.1)


def descendentes(pid: int) -> list[str]:
    """Linha de comando de pid e de tudo que nasceu dele."""
    filhos: dict[int, list[int]] = {}
    for p in vivos():
        try:
            filhos.setdefault(int(Path(f"/proc/{p}/stat").read_text().rpartition(")")[2].split()[1]), []).append(p)
        except (OSError, ValueError, IndexError):
            continue
    fila, linhas = [pid], []
    while fila:
        p = fila.pop()
        fila += filhos.get(p, [])
        try:
            linhas.append(Path(f"/proc/{p}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip())
        except OSError:
            continue
    return linhas


def grupo_vivo(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def abrir(argv: list[str], tela, arquivo: str | None = None, regra: Regra = Regra(), segundos: float = 8,
          limite: float = LIMITE, captura: Path | None = None) -> Abertura:
    """Abre argv, espera a prova e fecha. `segundos` = tempo mínimo de observação a partir da abertura."""
    limite = max(limite, regra.limite, segundos)
    antes, pids_antes = tela.janelas(), vivos()
    with tempfile.TemporaryFile() as erros:
        t0 = time.monotonic()
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=erros,
                                    start_new_session=True)
        except OSError as e:
            return Abertura(False, f"não abriu: {e}")
        try:
            r = _observar(proc, tela, antes, arquivo, regra, segundos, limite, t0)
            if captura:
                if not r.passou:
                    time.sleep(1)               # o diálogo de erro acabou de nascer: deixa desenhar
                r.sem_captura = tela.capturar(captura)
                r.captura = "" if r.sem_captura else captura.name
        finally:
            fechar(tela, proc, antes, pids_antes)
        erros.seek(0, os.SEEK_END)
        erros.seek(max(0, erros.tell() - 4000))
        r.stderr = erros.read().decode(errors="replace").strip()
    return r


def _observar(proc, tela, antes, arquivo, regra, segundos, limite, t0) -> Abertura:
    boa_desde, ultima, primeira = None, "", 0.0
    fechadas: dict[str, str] = {}
    while True:
        o, falta = olhar(antes, tela.janelas(), arquivo, regra), ""
        if o.criterio == "critério próprio" and regra.processo:
            if not any(re.search(regra.processo, linha) for linha in descendentes(proc.pid)):
                o.janela, o.criterio, falta = None, "", f"; e não há processo {regra.processo}"
        if perguntas := {j["id"]: rotulo(j) for j in o.novas if regra.primeira and j["id"] not in fechadas
                         and re.search(regra.primeira, j["titulo"], re.I)}:
            tela.janelas(tuple(perguntas))
            fechadas |= perguntas
        codigo, agora = proc.poll(), time.monotonic()
        passou = agora - t0

        def fim(ok: bool, motivo: str) -> Abertura:
            return Abertura(ok, motivo, o.janela["titulo"] if o.janela else "", o.criterio, round(primeira or passou, 1),
                            codigo, dialogos=o.dialogos, fechados=list(fechadas.values()))
        if o.erro:
            return fim(False, o.erro)
        if codigo:
            return fim(False, f"saiu com {codigo}" if codigo > 0 else f"morreu com o sinal {-codigo}")
        if o.janela:
            boa_desde, ultima, primeira = boa_desde or agora, rotulo(o.janela), primeira or passou
            # no modo programas, pergunta de primeira abertura não é defeito: fica anotada
            if passou >= segundos and agora - boa_desde >= ASSENTAR and not (arquivo and o.dialogos):
                return fim(True, f"janela {rotulo(o.janela)}")
        else:
            boa_desde = None
        if passou >= limite:
            if o.janela:
                return fim(False, "diálogo sem explicação por cima: " + "; ".join(o.dialogos))
            if ultima:
                return fim(False, f"a janela {ultima} sumiu sozinha")
            if o.novas:
                return fim(False, ("nenhuma janela com o nome do arquivo; abriram: " if arquivo else "só abriram diálogos: ")
                           + "; ".join(map(rotulo, o.novas)) + falta)
            return fim(False, f"nenhuma janela em {limite:g} s" + (" (saiu com 0)" if codigo == 0 else ""))
        time.sleep(0.5)
