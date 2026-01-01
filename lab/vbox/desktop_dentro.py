"""O MCP de desktop provado por dentro de uma sessão do Plasma (ADR 0036). Quem leva e chama é o testar-desktop.py (VM) e o
tests/desktop-kwin.sh (chroot, KWin sem tela). Só biblioteca padrão; a conta de quem roda é de teste, e volta como estava.

    konsole -e python3 desktop_dentro.py PASTA [--so foto,janelas,…] [--sem-foto MOTIVO] [--sem-bloqueio]

Fala com o servidor instalado pelo mesmo caminho do Claude (JSON-RPC por stdio) e desfaz com o `gros changes undo` num
pseudoterminal. Grava PASTA/fatos.json: {"itens": [[descrição, passou, saída]], "pulados": […], "numeros": {…}, "fotos": […]}.
"""
import argparse
import base64
import glob
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import threading
import time
import traceback

SERVIDOR = os.environ.get("GROS_MCP_SERVIDOR", "/usr/lib/gros/mcp/gros-mcp")
TRABALHO = os.environ.get("GROS_TRABALHO", "/var/lib/gros/agent/trabalho")      # fora daqui o servidor só lê (ADR 0020)
CORES = os.path.expanduser("~/.local/share/color-schemes/GrosDark.colors")
TITULO = "GROS alvo do teste"
PRESSA = float(os.environ.get("TESTE_PRESSA", "1"))           # o teste com a sessão de mentira corre este tanto mais rápido


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen(["python3", "-I", SERVIDOR], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  cwd=TRABALHO if os.path.isdir(TRABALHO) else None)
        self.n = 0
        self.pedir("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "teste", "version": "1"}})
        self._mandar({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _mandar(self, m):
        self.p.stdin.write(json.dumps(m) + "\n")
        self.p.stdin.flush()

    def pedir(self, metodo, params):
        self.n += 1
        self._mandar({"jsonrpc": "2.0", "id": self.n, "method": metodo, "params": params})
        linha = self.p.stdout.readline()
        if not linha:
            raise RuntimeError("o gros-mcp fechou a conversa")
        return json.loads(linha)

    def __call__(self, nome, /, **args):               # a barra deixa a ferramenta ter um campo "nome" (tema_token)
        """(deu certo, dados ou texto do erro, bytes da foto ou None)"""
        r = self.pedir("tools/call", {"name": nome, "arguments": args})
        if "error" in r:
            return False, r["error"].get("message", ""), None
        r = r["result"]
        foto = next((base64.b64decode(c["data"]) for c in r["content"] if c["type"] == "image"), None)
        texto = "\n".join(c.get("text", "") for c in r["content"] if c["type"] == "text")
        return not r.get("isError"), texto if r.get("isError") else r.get("structuredContent", texto), foto


def rodar(*args, tempo=30):
    r = subprocess.run(args, capture_output=True, text=True, timeout=tempo, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout + r.stderr).strip()


def pausa(s):
    time.sleep(s / PRESSA)


def esperar(funcao, tempo=20, passo=0.5):
    fim = time.time() + tempo / PRESSA
    while time.time() < fim:
        v = funcao()
        if v:
            return v
        pausa(passo)
    return None


def olhar(foto: bytes):
    """(largura, altura, claridade média 0-255, quantas cores) — None sem o PyQt6."""
    try:
        from PyQt6.QtGui import QImage
    except ImportError:
        return None
    im = QImage.fromData(foto)
    if im.isNull():
        return None
    p = im.scaled(64, 40)
    pontos = [p.pixelColor(x, y).getRgb()[:3] for x in range(64) for y in range(40)]
    return im.width(), im.height(), sum(map(sum, pontos)) / (3 * len(pontos)), len(set(pontos))


class Teste:
    def __init__(self, pasta, sem_foto, sem_bloqueio):
        self.pasta, self.sem_foto, self.sem_bloqueio = pasta, sem_foto, sem_bloqueio
        self.itens, self.pulados, self.numeros, self.fotos = [], [], {}, []
        self.mcp = Mcp()
        self.alvo = None

    def item(self, desc, passou, saida=""):
        saida = saida if isinstance(saida, str) else json.dumps(saida, ensure_ascii=False)
        self.itens.append([desc, bool(passou), saida[-1500:]])
        print(("ok    " if passou else "FALHA ") + desc + ("" if passou else f"\n      {saida[-600:]}"), flush=True)
        return bool(passou)

    def pular(self, desc, por_que):
        self.pulados.append([desc, por_que])
        print(f"pulei {desc}: {por_que}", flush=True)

    def foto(self, rotulo, alvo="tela"):
        """Pede a foto pelo MCP e guarda uma cópia pequena, que é o que o dono vai ver no relatório."""
        t = time.time()
        ok, dados, foto = self.mcp("tela_capturar", alvo=alvo)
        self.numeros[f"foto_{rotulo}_s"] = round(time.time() - t, 2)
        if not ok or not foto:
            return None, dados
        arq = os.path.join(self.pasta, f"{len(self.fotos) + 1:02d}-{rotulo}")
        try:
            from PyQt6.QtCore import Qt
            from PyQt6.QtGui import QImage
            arq += ".jpg"
            QImage.fromData(foto).scaledToWidth(960, Qt.TransformationMode.SmoothTransformation).save(arq, "JPEG", 72)
        except ImportError:
            arq += ".png"
            with open(arq, "wb") as f:
                f.write(foto)
        self.fotos.append(os.path.basename(arq))
        return foto, dados

    def desfazer(self, ferramenta):
        """O `gros changes undo` da última mudança dessa ferramenta, com o SIM digitado num terminal."""
        cod, saida = rodar("gros", "changes", "list", "--origem", "agente", "--json", "-n", "10")
        try:
            itens = json.loads(saida[saida.index("["):])
        except ValueError:
            return False, f"changes list: {saida[-400:]}"
        achado = next((i for i in itens if str(i["detalhe"].get("ferramenta")).endswith("__" + ferramenta)
                       and i["detalhe"].get("resultado") == "ok"), None)
        if not achado:
            return False, f"a mudança do {ferramenta} não está no gros changes list: {saida[-600:]}"
        pid, fd = pty.fork()
        if pid == 0:
            os.execvp("gros", ["gros", "changes", "undo", achado["id"]])
        saida, fim, mandou = b"", time.time() + 60, False
        while time.time() < fim:
            if select.select([fd], [], [], 0.5)[0]:
                try:
                    saida += os.read(fd, 4096)
                except OSError:                          # fim do pseudoterminal
                    break
            if not mandou and b"Digite SIM" in saida:
                os.write(fd, b"SIM\n")
                mandou = True
        else:
            os.kill(pid, signal.SIGKILL)
        cod = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        return cod == 0, saida.decode("utf-8", "replace")

    # ---------------------------------------------------------------- spike F

    def janelas(self):
        scripts = self._scripts()

        def achar():
            ok, d, _ = self.mcp("janela_listar")
            self.visto = d
            return ok and next((j for j in d["janelas"] if TITULO in j["titulo"]), None)
        self.alvo = subprocess.Popen(["kdialog", "--title", TITULO, "--msgbox", "Janela do teste do gros-mcp."],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        j = esperar(achar)
        if not self.item("janela_listar acha a janela que acabou de abrir", j, self.visto):
            return
        self.item("ela vem com área, processo e aplicativo", j["area"][2] > 50 and j["pid"] == self.alvo.pid and j["aplicativo"], j)
        konsole = next((x for x in self.visto["janelas"] if "konsole" in x["aplicativo"].lower()), None)
        if not self.item("janela_listar acha o Konsole", konsole, self.visto):
            return
        for nome, janela in (("o Konsole", konsole), ("a janela do teste", j)):
            ok, d, _ = self.mcp("janela_focar", id=janela["id"])
            _, d2, _ = self.mcp("janela_listar")
            ativa = isinstance(d2, dict) and next((x["id"] for x in d2["janelas"] if x["ativa"]), None)
            self.item(f"janela_focar põe {nome} na frente", ok and ativa == janela["id"], [d, ativa])
        ok, d, _ = self.mcp("janela_focar", id="{00000000-0000-4000-8000-000000000000}")
        self.item("janela que não existe é recusada", not ok and "não há janela" in d, d)
        self.item("nenhum script nosso ficou no KWin", self._scripts() == scripts, f"{scripts} -> {self._scripts()}")

    def _scripts(self):
        return sorted(re.findall(r"/Scripting/\w+", rodar("busctl", "--user", "tree", "org.kde.KWin", "--list")[1]))

    def _imagens(self):
        achadas = glob.glob(os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/nada"), "**", "foto-*"), recursive=True)
        for pasta in ("~/Imagens", "~/Pictures", "~/Área de trabalho", "~/Desktop", "~"):
            achadas += glob.glob(os.path.join(os.path.expanduser(pasta), "*.png")) + glob.glob(os.path.join(os.path.expanduser(pasta), "Capturas*", "*"))
        return set(achadas)

    def _kwin_direto(self):
        """O KWin só fotografa para programa cujo .desktop pede essa interface. É por isso que a foto sai pelo Spectacle, e se um
        dia qualquer programa puder, o aviso ao dono deixa de valer."""
        try:
            cod, saida = rodar("gdbus", "call", "--session", "--dest", "org.kde.KWin.ScreenShot2", "--object-path",
                               "/org/kde/KWin/ScreenShot2", "--method", "org.kde.KWin.ScreenShot2.CaptureWorkspace", "{}", "1")
        except FileNotFoundError:
            return self.pular("programa qualquer não fotografa direto pelo KWin", "falta o gdbus (libglib2.0-bin)")
        self.item("programa qualquer não fotografa direto pelo KWin", cod != 0 and "NoAuthorized" in saida, f"{cod}: {saida}")

    def foto_da_tela(self):
        antes = self._imagens()
        if self.sem_foto:
            foto, d = self.foto("sem-tela")
            if foto:                                     # melhor que o esperado: vale como prova
                self.item("tela_capturar devolve a foto (não era esperado aqui)", olhar(foto) and olhar(foto)[3] > 8, str(olhar(foto)))
            else:
                self.item("sem foto, o erro diz por quê", "Spectacle" in str(d), d)
                self.pular("tela_capturar devolve a foto", self.sem_foto)
            self.item("nenhum arquivo ficou para trás", self._imagens() == antes, str(self._imagens() - antes))
            return
        self._kwin_direto()
        klipper = ("qdbus6", "org.kde.klipper", "/klipper")
        tem_klipper = rodar(*klipper, "org.kde.klipper.klipper.setClipboardContents", "marca-do-teste")[0] == 0
        for alvo in ("tela", "monitor", "janela"):
            foto, d = self.foto(alvo, alvo)
            v = foto and olhar(foto)
            self.item(f"tela_capturar ({alvo}) devolve uma foto com conteúdo", foto and (v is None or v[3] > 8), f"{d} {v}")
        self.item("nenhum arquivo ficou para trás", self._imagens() == antes, str(self._imagens() - antes))
        if tem_klipper:
            _, texto = rodar(*klipper, "org.kde.klipper.klipper.getClipboardContents")
            self.item("a área de transferência ficou como estava", texto == "marca-do-teste", texto[:200])
        if self.sem_bloqueio:
            self.pular("tela bloqueada recusa a foto", self.sem_bloqueio)
            return
        rodar("loginctl", "lock-session")

        def travada():
            return rodar("busctl", "--user", "call", "org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver",
                         "GetActive")[1] == "b true"
        try:
            if self.item("a tela bloqueou", esperar(travada), ""):
                pausa(2)
                ok, d, foto = self.mcp("tela_capturar")
                self.item("tela bloqueada recusa a foto", not ok and foto is None and "bloqueada" in d, d)
        finally:
            rodar("loginctl", "unlock-session")
            self.item("a tela desbloqueou de novo", esperar(lambda: not travada()), "")
            pausa(2)

    # ---------------------------------------------------------------- configuração

    def config(self):
        c = {"arquivo": "kdeglobals", "grupo": ["KDE"], "chave": "AnimationDurationFactor"}
        ok, era, _ = self.mcp("kde_config_ler", **c)
        self.item("kde_config_ler lê uma chave", ok, era)
        novo = "0.35" if ok and era.get("valor") != "0.35" else "0.45"
        ok, d, _ = self.mcp("kde_config_escrever", **c, valor=novo)
        lido = rodar("kreadconfig6", "--file", "kdeglobals", "--group", "KDE", "--key", c["chave"])[1]
        self.item("kde_config_escrever muda a chave", ok and lido == novo, [d, lido])
        voltou, saida = self.desfazer("kde_config_escrever")
        _, agora, _ = self.mcp("kde_config_ler", **c)
        self.item("gros changes undo volta a chave ao que era", voltou and agora == era, f"{agora} (era {era})\n{saida}")
        for arquivo, chave in (("kwalletrc", "Enabled"), ("kdeglobals", "TerminalApplication")):
            ok, d, _ = self.mcp("kde_config_escrever", arquivo=arquivo, grupo=["General"], chave=chave, valor="x")
            self.item(f"{arquivo} {chave} é recusado", not ok and "não mexo" in str(d), d)

    def aplicativo(self):
        ok, era, _ = self.mcp("arquivo_padrao", tipo=".txt")
        outros = [x for x in era["abrem"] if x != era["atual"]] if ok else []
        if not self.item("arquivo_padrao diz quem abre .txt", ok and era["tipo"] == "text/plain", era):
            return
        if not outros:
            self.pular("arquivo_padrao troca o programa", "só um programa abre .txt aqui")
            return
        ok, d, _ = self.mcp("arquivo_padrao", tipo=".txt", aplicativo=outros[0])
        agora = rodar("xdg-mime", "query", "default", "text/plain")[1]
        self.item("arquivo_padrao troca o programa", ok and agora == outros[0], [d, agora])
        voltou, saida = self.desfazer("arquivo_padrao")
        agora = rodar("xdg-mime", "query", "default", "text/plain")[1]
        self.item("gros changes undo volta o programa", voltou and agora == (era["atual"] or ""), f"{agora}\n{saida}")

    def monitor(self):
        ok, d, _ = self.mcp("tela_configurar")
        if not self.item("tela_configurar lista os monitores e os modos", ok and d["monitores"][0]["modos"], d):
            return
        era = next(m for m in d["monitores"] if m["ligada"])
        ok, d, _ = self.mcp("tela_configurar", saida=era["saida"], estado="desligada")
        self.item("não desliga a última tela", not ok and "última tela" in str(d), d)
        ok, d, _ = self.mcp("tela_configurar", saida=era["saida"], modo="7777x4444")
        self.item("modo que o monitor não anuncia é recusado", not ok and "não anuncia" in str(d), d)
        outro = next((m for m in era["modos"] if m.split("@")[0] != era["modo"].split("@")[0] and int(m.split("x")[0]) >= 1024), None)
        pedido = {"modo": outro} if outro else {"escala_pct": 150 if era["escala_pct"] != 150 else 100}
        segundo, no_meio = Mcp(), {}

        def olhar_no_meio():
            pausa(8)
            no_meio["telas"] = segundo("tela_configurar")[1]
            no_meio["janelas"] = segundo("janela_listar")[1]
        fio = threading.Thread(target=olhar_no_meio, daemon=True)
        fio.start()
        t = time.time()
        ok, d, _ = self.mcp("tela_configurar", saida=era["saida"], **pedido)
        demorou = self.numeros["tela_volta_s"] = round((time.time() - t) * PRESSA, 1)
        fio.join(20)

        def como(telas):
            return next(({k: m[k] for k in ("modo", "escala_pct", "posicao", "rotacao")} for m in telas["monitores"]
                         if m["saida"] == era["saida"]), None) if isinstance(telas, dict) else telas
        self.item(f"a tela muda ({pedido}) enquanto pergunta", como(no_meio.get("telas")) not in (None, como({"monitores": [era]})), no_meio)
        self.item("a pergunta aparece na tela", "pede a sua confirmação" in json.dumps(no_meio.get("janelas"), ensure_ascii=False), no_meio)
        self.item("sem clique, a tela volta sozinha em 15 s", not ok and "voltou ao que era" in str(d) and 14 <= demorou <= 24, f"{demorou} s: {d}")
        _, d, _ = self.mcp("tela_configurar")
        self.item("e fica igual a antes", como(d) == como({"monitores": [era]}), [como(d), era])
        self.item("o guardião do systemd foi desarmado", rodar("systemctl", "--user", "is-active", "gros-tela-volta.timer")[1] != "active", "")

    # ---------------------------------------------------------------- tema

    def _esquema(self):
        return rodar("kreadconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme")[1]

    def _cor_na_tela(self):
        return rodar("kreadconfig6", "--file", "kdeglobals", "--group", "Colors:Selection", "--key", "BackgroundNormal")[1]

    def _claridade(self, foto):
        v = foto and olhar(foto)
        return v[2] if v else None

    def tema(self):
        """O teste do portão: o agente muda o tema e mostra duas capturas."""
        fotos = {}
        for modo in ("escuro", "claro"):
            ok, d, _ = self.mcp("tema_aplicar", modo=modo)
            esperado = {"escuro": "GrosDark", "claro": "GrosLight"}[modo]
            self.item(f"o agente põe o tema {modo}", ok and esperar(lambda: self._esquema() == esperado), [d, self._esquema()])
            pausa(6)                                # o Plasma redesenha aos poucos
            if not self.sem_foto:
                fotos[modo], d = self.foto(f"tema-{modo}")
        if self.sem_foto:
            self.pular("duas capturas, escuro e claro", self.sem_foto)
        else:
            a, b = self._claridade(fotos["escuro"]), self._claridade(fotos["claro"])
            self.numeros["claridade"] = [a, b]
            self.item("duas capturas, e a do tema claro é mais clara", fotos["escuro"] and fotos["claro"] and
                      (a is None or b > a + 15), f"claridade média {a} -> {b}")
        self.mcp("tema_aplicar", modo="escuro")
        esperar(lambda: self._esquema() == "GrosDark")

    def token(self):
        if self._esquema() != "GrosDark":
            self.mcp("tema_aplicar", modo="escuro")
            esperar(lambda: self._esquema() == "GrosDark")
        ok, d, _ = self.mcp("tema_token", modo="escuro")
        if not self.item("tema_token lista as cores", ok and "primaria" in d["cores"], d):
            return
        era = self._cor_na_tela()
        if not self.sem_foto:
            self.foto("cor-antes")
        ok, d, _ = self.mcp("tema_token", modo="escuro", nome="primaria", valor="#C4A7FF")
        self.item("tema_token troca a cor na hora", ok and d["na_tela"] and self._cor_na_tela() != era, [d, era, self._cor_na_tela()])
        self.item("continua sendo o tema do GROS", self._esquema() == "GrosDark" and os.path.exists(CORES), self._esquema())
        pausa(4)
        if not self.sem_foto:
            self.foto("cor-depois")
        ok, d, _ = self.mcp("tema_token", modo="escuro", nome="texto", valor="#202020")
        self.item("cor ilegível é recusada com o contraste", not ok and ":1" in str(d), d)
        voltou, saida = self.desfazer("tema_token")
        self.item("gros changes undo volta a cor", voltou and self._cor_na_tela() == era and not os.path.exists(CORES), f"{self._cor_na_tela()}\n{saida}")

    def gravar(self, erro=""):
        if self.alvo:
            self.alvo.terminate()
        temp = os.path.join(self.pasta, ".fatos")
        with open(temp, "w", encoding="utf-8") as f:
            json.dump({"itens": self.itens, "pulados": self.pulados, "numeros": self.numeros, "fotos": self.fotos, "erro": erro}, f, ensure_ascii=False)
        os.replace(temp, os.path.join(self.pasta, "fatos.json"))


BLOCOS = {"janelas": Teste.janelas, "foto": Teste.foto_da_tela, "config": Teste.config, "aplicativo": Teste.aplicativo,
          "monitor": Teste.monitor, "token": Teste.token, "tema": Teste.tema}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pasta")
    ap.add_argument("--so", default="", help=",".join(BLOCOS))
    ap.add_argument("--sem-foto", default="", metavar="MOTIVO", help="aqui o KWin não tem como fotografar")
    ap.add_argument("--sem-bloqueio", default="", metavar="MOTIVO", help="aqui não dá para bloquear a tela")
    a = ap.parse_args()
    if not re.fullmatch(r"[\w,]*", a.so) or set(filter(None, a.so.split(","))) - set(BLOCOS):
        ap.error("blocos: " + ",".join(BLOCOS))
    os.makedirs(a.pasta, exist_ok=True)
    t = Teste(a.pasta, a.sem_foto, a.sem_bloqueio)
    erro = ""
    for nome, bloco in BLOCOS.items():
        if a.so and nome not in a.so.split(","):
            continue
        try:
            bloco(t)
        except Exception:  # noqa: BLE001 — um bloco que quebra vira falha com o motivo; os outros seguem
            erro = traceback.format_exc()
            t.item(f"{nome}: o bloco chegou ao fim", False, erro)
    t.gravar(erro)
    return 0 if all(p for _, p, _ in t.itens) else 1


if __name__ == "__main__":
    sys.exit(main())
