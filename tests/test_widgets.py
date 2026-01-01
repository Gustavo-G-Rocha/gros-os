"""Widgets do painel (ADR 0043): org.gros.sistema (gros-desktop) e org.gros.agente (gros-agent).

O QML de verdade roda aqui contra um Plasma de mentira (tests/dados/qml-falso): o motor de comandos só anota o que o widget
pediu. O qmllint e a carga com os módulos reais do Plasma 6.6 ficam no tests/widgets-chroot.sh."""
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SISTEMA = RAIZ / "packages/gros-desktop/raiz/usr/share/plasma/plasmoids/org.gros.sistema"
AGENTE = RAIZ / "packages/gros-agent/raiz/usr/share/plasma/plasmoids/org.gros.agente"
FALSO = RAIZ / "tests/dados/qml-falso"

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(RAIZ / "theme"))
import gerar  # noqa: E402


@pytest.fixture(scope="session")
def app():
    pytest.importorskip("PyQt6.QtQuick", reason="PyQt6 ausente (python3-pyqt6.qtquick)")
    from PyQt6.QtGui import QGuiApplication
    return QGuiApplication.instance() or QGuiApplication(["teste"])


class Widget:
    def __init__(self, app, pasta: Path, tmp: Path, trocas: dict):
        from PyQt6.QtCore import QObject, QUrl
        from PyQt6.QtQml import QQmlApplicationEngine
        self.QObject, self.app = QObject, app
        ui = tmp / "ui"
        ui.mkdir()
        for f in (pasta / "contents/ui").iterdir():
            texto = f.read_text(encoding="utf-8")
            if f.name == "main.qml":
                # o anexo Plasmoid vem do C++ do Plasma; o PlasmoidItem de mentira tem um objeto igual no lugar dele
                texto = re.sub(r"\bPlasmoid\.", "anexo.", texto)
                for de, para in trocas.items():
                    assert de in texto, f"o main.qml não tem mais {de!r}"
                    texto = texto.replace(de, para)
            (ui / f.name).write_text(texto, encoding="utf-8")
        self.avisos = []
        self.motor = QQmlApplicationEngine()
        self.motor.warnings.connect(lambda ws: self.avisos.extend(w.toString() for w in ws))
        self.motor.addImportPath(str(FALSO))
        self.motor.load(QUrl.fromLocalFile(str(ui / "main.qml")))
        assert self.motor.rootObjects(), self.avisos
        self.raiz = self.motor.rootObjects()[0]
        self.exec = next(o for o in self.raiz.findChildren(QObject) if o.metaObject().className().startswith("DataSource"))

    def esperar(self, seg=0.0, ate=None):
        fim = time.monotonic() + (seg or 8)
        while time.monotonic() < fim:
            self.app.processEvents()
            if ate and ate():
                return True
            time.sleep(0.01)
        return ate is None

    def pedidos(self):
        v = self.exec.property("pedidos")
        return v.toVariant() if hasattr(v, "toVariant") else list(v)

    def responder(self, cmd, saida="", codigo=0, erro=""):
        self.exec.newData.emit(cmd, {"stdout": saida, "stderr": erro, "exit code": codigo})
        self.esperar(0.05)

    def achar(self, nome):
        """Objetos com esse objectName, inclusive os criados por Repeater (que só estão na árvore visual)."""
        achados, fila = [], [self.raiz]
        while fila:
            o = fila.pop()
            fila += list(o.childItems()) if hasattr(o, "childItems") else []
            for p in ("contentItem", "header"):
                filho = o.property(p)
                if isinstance(filho, self.QObject):
                    fila.append(filho)
            if o.objectName() == nome and o not in achados:
                achados.append(o)
        return achados

    def abrir(self, sim=True):
        self.raiz.setProperty("expanded", sim)
        self.esperar(0.05)

    def clicar(self, nome):
        self.achar(nome)[0].clicked.emit()
        self.esperar(0.05)


def logica(app, pasta):
    from PyQt6.QtQml import QJSEngine
    motor = QJSEngine()
    mod = motor.importModule(str(pasta / "contents/ui/logica.mjs"))
    assert not mod.isError(), mod.toString()

    def chamar(nome, *args):
        r = mod.property(nome).call([motor.toScriptValue(a) for a in args])
        assert not r.isError(), r.toString()
        return r.toVariant()
    chamar.motor = motor
    return chamar


# ---------------------------------------------------------------- widget GROS

@pytest.fixture
def sistema(app, tmp_path, monkeypatch):
    (tmp_path / "run").mkdir()
    sessao = tmp_path / "sessao"
    (sessao / "gros").mkdir(parents=True)
    sessao.chmod(0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(sessao))
    (tmp_path / "run/gros").mkdir()
    (tmp_path / "run/gros/modo").write_text("normal\n")
    (sessao / "gros/modo").write_text("normal\n")
    w = Widget(app, SISTEMA, tmp_path, {'"/run/gros/modo"': f'"{tmp_path}/run/gros/modo"'})
    w.marca, w.marca_sessao = tmp_path / "run/gros/modo", sessao / "gros/modo"
    return w


def test_indicador_acende_em_ate_2_s_sem_abrir_processo(sistema):
    from PyQt6.QtGui import QColor
    luz = sistema.achar("indicadorRos")[0]
    sistema.esperar(0.3)
    assert sistema.raiz.property("modo") == "normal" and not luz.property("visible")
    sistema.marca.write_text("ros uid=1000\n")
    t = time.monotonic()
    assert sistema.esperar(2.0, lambda: luz.property("visible")), "a luz do Modo ROS não acendeu em 2 s"
    assert time.monotonic() - t <= 2.0
    assert luz.property("color") == QColor("#000002")            # highlightColor: o âmbar do tema
    sistema.marca.write_text("normal\n")
    assert sistema.esperar(2.0, lambda: not luz.property("visible"))
    assert sistema.pedidos() == [], "com o painel fechado o widget não abre processo"
    assert sistema.avisos == []


def test_vale_a_marca_mais_forte_e_a_que_falta_nao_enche_o_journal(sistema):
    sistema.marca_sessao.write_text("ros\n")                     # quem não é do grupo sudo só grava esta
    assert sistema.esperar(2.5, lambda: sistema.raiz.property("modo") == "ros")
    sistema.marca_sessao.unlink()
    assert sistema.esperar(2.5, lambda: sistema.raiz.property("modo") == "normal")
    sistema.esperar(3.5)
    assert len(sistema.avisos) <= 1, sistema.avisos


def test_painel_do_widget_gros(sistema):
    sistema.abrir()
    assert sistema.pedidos() == ["/usr/bin/gros theme status", "/usr/bin/gros svc status --json"]
    sistema.responder("/usr/bin/gros theme status", "modo: light\ntema global: org.gros.claro\n")
    assert [sistema.achar(f"tema-{m}")[0].property("checked") for m in ("dark", "light", "auto")] == [False, True, False]
    sistema.responder("/usr/bin/gros svc status --json", json.dumps({"servicos": [
        {"nome": "postgres", "ativo": True, "habilitado": False, "escopo": "sistema"},
        {"nome": "node-red", "ativo": False, "habilitado": False, "escopo": "usuario"},
        {"nome": "x; rm -rf ~", "ativo": False, "habilitado": False, "escopo": "usuario"}]}))
    assert not sistema.achar("servico-x; rm -rf ~")
    sistema.clicar("servico-postgres")
    sistema.clicar("servico-node-red")
    sistema.clicar("tema-dark")
    sistema.clicar("botaoModo")
    assert sistema.pedidos()[2:] == ["/usr/bin/pkexec /usr/bin/gros svc stop postgres", "/usr/bin/gros svc start node-red",
                                     "/usr/bin/gros theme dark", "/usr/bin/gros mode ros --notificar"]
    assert sistema.raiz.property("ocupado")
    for cmd in sistema.pedidos()[2:]:
        sistema.responder(cmd)
    assert not sistema.raiz.property("ocupado")
    sistema.marca.write_text("ros uid=1\n")
    assert sistema.esperar(2.5, lambda: sistema.raiz.property("ros"))
    sistema.clicar("botaoModo")
    assert sistema.pedidos()[-1] == "/usr/bin/gros mode normal --notificar"
    sistema.responder(sistema.pedidos()[-1], codigo=1, erro="aviso: a\ngros: parte não voltou")
    assert sistema.achar("aviso")[0].property("text") == "gros: parte não voltou"


def test_servicos_sem_o_svc_status_json(sistema):
    """Com um `gros svc` que não responde o --json, o widget pergunta ao systemd pelos serviços que o gros conhece."""
    sistema.abrir()
    sistema.responder("/usr/bin/gros svc status --json", "", 2, "usage: gros svc …")
    reserva = sistema.pedidos()[-1]
    assert reserva.startswith("/usr/bin/systemctl show ")
    blocos = ["LoadState=loaded\nActiveState=inactive", "LoadState=not-found\nActiveState=inactive",
              "LoadState=loaded\nActiveState=active", "LoadState=loaded\nActiveState=active",
              "LoadState=not-found\nActiveState=inactive", "LoadState=not-found\nActiveState=inactive"]
    sistema.responder(reserva, "\n\n".join(blocos) + "\n")
    assert sistema.achar("servico-postgres")[0].property("text") == "Ligar"
    assert sistema.achar("servico-docker")[0].property("text") == "Parar"
    assert not sistema.achar("servico-mysql")


def test_reserva_dos_servicos_bate_com_o_gros_svc():
    tabela = RAIZ / "packages/gros-core/raiz/usr/share/gros/servicos.tsv"      # a do gros svc (ADR 0025)
    linhas = [l.split("\t") for l in tabela.read_text(encoding="utf-8").splitlines() if l.strip() and l[0] != "#"]
    conhece = {(nome, unidade) for unidade, escopo, _, nome, *_ in linhas if escopo == "sistema"}
    js = (SISTEMA / "contents/ui/logica.mjs").read_text(encoding="utf-8")
    pares = dict(re.findall(r'\["([a-z0-9-]+)", "([a-z0-9@.-]+\.service)"\]', js))
    assert pares and set(pares.items()) <= conhece


def test_logica_do_widget_gros(app):
    f = logica(app, SISTEMA)
    assert f("modoDasMarcas", ["normal\n", "dev\n"]) == "dev"
    assert f("modoDasMarcas", ["ros uid=1000\n", "dev\n"]) == "ros"
    assert f("modoDasMarcas", ["", "lixo ros"]) == "normal"
    assert f("temaDoStatus", "modo: auto (o Plasma troca sozinho: …)\n") == "auto"
    assert f("temaDoStatus", "modo: outro (tema de fora do GROS)\n") == ""
    assert f("servicosDoJson", "não é json") is None and f("servicosDoJson", "{}") is None
    pk = "/usr/bin/pkexec /usr/bin/gros svc start docker"
    assert f("falha", pk, 126, "Request dismissed") == ""          # a pessoa fechou a janela de senha
    assert f("falha", pk, 127, "sh: pkexec: not found").endswith("gros svc start docker")
    assert f("falha", "/usr/bin/gros theme dark", 0, "aviso") == ""


# ---------------------------------------------------------------- widget do agente

ESTADO = "/usr/bin/gros agent status json"


@pytest.fixture
def agente(app, tmp_path):
    for d in ("etc", "reg", "run"):
        (tmp_path / d).mkdir()
    (tmp_path / "etc/agent.level").write_text("3")
    (tmp_path / "reg/1000.jsonl").write_text("{}\n")
    (tmp_path / "run/modo").write_text("normal\n")
    w = Widget(app, AGENTE, tmp_path, {
        "file:///etc/gros": f"file://{tmp_path}/etc", "file:///var/log/gros/agent/registro": f"file://{tmp_path}/reg",
        "file:///run/gros/": f"file://{tmp_path}/run/", "interval: 60000": "interval: 300"})
    w.tmp = tmp_path
    return w


def resposta(**k):
    return json.dumps(dict({"parado": False, "nivel": 2, "nome_nivel": "autônomo supervisionado", "plano": "pro",
                            "pendencias": [], "ultimas_acoes": [], "avisos": []}, **k))


def linha(agente):
    with open(agente.tmp / "reg/1000.jsonl", "a") as f:
        f.write('{"tipo": "mudanca"}\n')


def test_fechado_e_parado_nao_abre_processo(agente):
    assert agente.esperar(8, lambda: agente.pedidos() == [ESTADO])  # uma vez, depois do login
    agente.responder(ESTADO, resposta())
    agente.esperar(1.5)                                             # umas 5 rondas sem nada novo
    assert agente.pedidos() == [ESTADO]
    linha(agente)
    assert agente.esperar(8, lambda: len(agente.pedidos()) == 2)    # o registro cresceu: uma consulta
    agente.responder(ESTADO, resposta())
    agente.esperar(1)
    assert len(agente.pedidos()) == 2
    assert agente.avisos == []


def test_em_modo_ros_fechado_nunca_consulta(agente):
    (agente.tmp / "run/modo").write_text("ros uid=1000\n")
    agente.esperar(1.2)
    linha(agente)
    agente.esperar(1.2)
    assert agente.pedidos() == []
    (agente.tmp / "run/modo").write_text("normal\n")
    assert agente.esperar(8, lambda: agente.pedidos() == [ESTADO])  # saiu do modo: põe em dia


def test_emergencia_aparece_na_hora_sem_consulta(agente):
    from PyQt6.QtGui import QColor
    agente.esperar(0.2)
    antes = agente.pedidos()
    (agente.tmp / "etc/agent.disabled").touch()
    assert agente.esperar(3, lambda: agente.raiz.property("parado"))
    assert agente.achar("iconeDoAgente")[0].property("color") == QColor("#000005")
    assert "PARADO" in agente.raiz.property("toolTipSubText")
    assert set(agente.pedidos()) <= {ESTADO, *antes}
    (agente.tmp / "etc/agent.disabled").unlink()
    assert agente.esperar(3, lambda: not agente.raiz.property("parado"))


def test_pendencias_em_laranja_com_botoes_por_id(agente):
    from PyQt6.QtGui import QColor
    agente.abrir()
    por_id = next(p for p in agente.pedidos() if "pendencias.py" in p)
    ruins = {"id": "a; rm -rf ~", "resumo": "id forjado"}
    agente.responder(ESTADO, resposta(pendencias=[{"id": "68a1b2c3ffee", "resumo": "<b>sudo</b> touch /boot/x"}, ruins],
                                      remote={"estado": "caído", "motivo": "sem rede"}))
    icone = agente.achar("iconeDoAgente")[0]
    assert icone.property("color") == QColor("#000004")              # neutralTextColor: o laranja do tema
    assert icone.property("source") == "dialog-warning-symbolic"     # a cor não é o único sinal
    assert agente.achar("remoto")[0].property("text") == "Remote Control: caído (sem rede)"
    agente.responder(por_id, codigo=1)                               # gros sem o agent/pendencias.py
    assert not [b for b in agente.achar("liberar") if b.parentItem().property("visible")]
    agente.responder(por_id, codigo=0)
    linhas = [b for b in agente.achar("liberar") if b.parentItem().property("visible")]
    assert len(linhas) == 1, "id que não é só letra e número não vira botão"
    linhas[0].clicked.emit()
    next(b for b in agente.achar("dispensar") if b.parentItem().property("visible")).clicked.emit()
    assert agente.pedidos()[-2:] == ["/usr/bin/konsole --hold -e /usr/bin/gros agent liberar 68a1b2c3ffee",
                                     "/usr/bin/gros agent resolver 68a1b2c3ffee"]


def test_logica_do_widget_do_agente(app):
    f = logica(app, AGENTE)
    assert f("textoRemoto", True) == "Remote Control: ligado"
    assert f("textoRemoto", {"ligado": False}) == "Remote Control: desligado"
    assert f("textoRemoto", {"estado": "esperando", "motivo": "falta o login"}) == "Remote Control: ligado, esperando (falta o login)"
    assert f("textoRemoto", {"outra": 1}) == "" and f("textoRemoto", None) == ""
    assert f("estadoDoJson", "[]") is None and f("estadoDoJson", "gros: erro") is None
    assert f("estadoDoJson", '{"nivel": 1, "pendencias": null}')["pendencias"] == []
    assert f("comandoLiberar", "--help") == "" and f("comandoDispensar", "$(id)") == ""


# ---------------------------------------------------------------- contratos

@pytest.mark.parametrize("pasta", [SISTEMA, AGENTE])
def test_id_do_layout_e_o_do_pacote(pasta):
    md = json.loads((pasta / "metadata.json").read_text(encoding="utf-8"))
    assert md["KPlugin"]["Id"] == pasta.name and md["KPackageStructure"] == "Plasma/Applet"
    assert f'"{pasta.name}"' in (RAIZ / "theme/modelos/lnf/layout.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("pasta", [SISTEMA, AGENTE])
def test_cor_so_do_tema_e_texto_de_fora_sem_html(pasta):
    qml = (pasta / "contents/ui/main.qml").read_text(encoding="utf-8")
    assert not re.search(r'color:[^\n]*"[#a-z]', qml), "cor escrita no QML: use Kirigami.Theme"
    for bloco in re.findall(r"PlasmaComponents\.Label \{(.*?)\n\s*\}", qml, re.S):
        if "neutralTextColor" in bloco or re.search(r"color: [^\n]*\bhighlightColor", bloco):
            pytest.fail("laranja e âmbar não são cor de letra (contraste no tema claro)")
        if "modelData" in bloco or "chamada.texto" in bloco or "raiz.aviso" in bloco:
            assert "textFormat: Text.PlainText" in bloco, bloco


def test_contraste_das_cores_que_os_widgets_usam():
    for modo, t in gerar.ler_tokens(RAIZ / "distro.conf")["temas"].items():
        assert gerar.contraste(t["texto_sobre_primaria"], t["primaria"]) >= 4.5, modo    # Modo ROS: letra sobre âmbar
        for fundo in ("fundo", "secundaria"):
            assert gerar.contraste(t["destaque"], t[fundo]) >= 3, (modo, fundo)          # agente: ícone e faixa


def test_sombra_pequena():
    import configparser
    cp = configparser.ConfigParser()
    cp.optionxform = str
    cp.read(RAIZ / "packages/gros-desktop/raiz/etc/xdg/breezerc", encoding="utf-8")
    assert cp["Common"]["ShadowSize"] == "ShadowSmall"
