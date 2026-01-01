"""gros-boas-vindas com tela, sem monitor (QT_QPA_PLATFORM=offscreen). Pula se não houver PyQt6 (CI sem Qt).

Nada aqui executa de verdade: as ações vão para um executor falso, e o ~/.config é um diretório temporário.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tools" / "boas-vindas"))
sys.path.insert(0, str(RAIZ / "theme"))

from boasvindas import ambiente, janela, logica, textos  # noqa: E402

import gerar  # noqa: E402


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    saida = tmp_path_factory.mktemp("tema")
    gerar.gerar(RAIZ / "distro.conf", saida)
    os.environ["GROS_COLOR_SCHEMES"] = str(saida / "color-schemes")
    os.environ["GROS_KDEGLOBALS"] = str(saida / "xdg" / "kdeglobals")
    os.environ["GROS_MARCA"] = str(saida / "raiz/usr/share/gros/marca")
    a = QApplication.instance() or QApplication([])
    yield a


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    return tmp_path / "cfg"


class Executor:
    def __init__(self, rc=0, out="", err=""):
        self.rc, self.out, self.err = rc, out, err
        self.rodados, self.abertos = [], []

    def rodar(self, argv, **kw):
        self.rodados.append(argv)
        return subprocess.CompletedProcess(argv, self.rc, self.out, self.err)

    def abrir(self, argv, **kw):
        self.abertos.append(argv)

    @property
    def kw(self):
        return {"rodar": self.rodar, "abrir": self.abrir}


def assistente(app, ex, **kw):
    s = logica.Situacao(nivel=1, ros={"ROS_DOMAIN_ID": "0", "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST"},
                        gros=["gros"], pkexec=True)
    return janela.Assistente(app, modo_tema="escuro", escolhas=kw.pop("escolhas", logica.Escolhas(ros_dominio=42)),
                             situacao=lambda: s, executar_kw=ex.kw, em_fundo=False, captura=True,
                             hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[("ok", "base", "teste")],
                             sugestoes=[], **kw)


def test_capturas_de_todas_as_telas_nos_dois_temas(app, tmp_path, casa):
    salvos = janela.capturar(tmp_path / "png")
    nomes = sorted(p.name for p in salvos)
    esperado = 2 * (len(textos.PASSOS) + 3)                    # início, 8 passos, fim, ao vivo × 2 temas
    assert len(salvos) == esperado, nomes
    for p in salvos:
        tam = p.stat().st_size
        assert 5_000 < tam < 200_000, (p.name, tam)            # < 200 KB cada (pedido do pacote de trabalho)
        img = QImage(str(p))
        assert img.width() >= 700 and img.height() >= 380
        cores = {img.pixel(x, y) for x in range(0, img.width(), 23) for y in range(0, img.height(), 23)}
        assert len(cores) > 4, p.name                          # não é uma tela lisa
    # os dois temas são diferentes de verdade (fundo)
    e, c = QImage(str(tmp_path / "png" / "00-inicio-escuro.png")), QImage(str(tmp_path / "png" / "00-inicio-claro.png"))
    assert e.pixel(e.width() - 5, 5) != c.pixel(c.width() - 5, 5)
    assert not (casa / "gros").exists()                        # capturar não grava nada do usuário


def _cores(rotulo):
    img = rotulo.grab().toImage()
    return {img.pixelColor(x, y).name().upper() for x in range(img.width()) for y in range(img.height())}


def test_texto_que_nao_cabe_e_apontado(app, capsys, casa, monkeypatch, tmp_path):
    """É o que a fumaça procura nas capturas, com as fontes de verdade."""
    monkeypatch.setattr(textos, "NIVEL_LIGADO", "palavra " * 400)
    janela.capturar(tmp_path / "png", temas=("escuro",))
    assert "CORTADO em 04-nivel-escuro: " in capsys.readouterr().out


def test_marca_e_a_onca_e_troca_com_o_tema(app, casa):
    """O alto da janela mostra o nome com a onça: osso no tema escuro, tinta e placa no claro. A prévia do passo 1 troca na hora."""
    temas = gerar.ler_tokens(RAIZ / "distro.conf")["temas"]
    osso, tinta, ambar = temas["escuro"]["texto"].upper(), temas["claro"]["texto"].upper(), temas["escuro"]["primaria"].upper()
    if b"svg" not in [bytes(f) for f in janela.QImageReader.supportedImageFormats()]:
        pytest.skip("sem o leitor de SVG do Qt (qt6-svg-plugins)")
    janela.aplicar_tema(app, "escuro")
    j = assistente(app, Executor())
    j.show()
    m = j.findChild(janela.Marca)
    assert m.objectName() == "marcaImagem" and m.accessibleName() == "GROS"
    assert {osso, ambar} <= _cores(m) and tinta not in _cores(m)
    janela.aplicar_tema(app, "claro")
    app.processEvents()
    assert {tinta, ambar, temas["escuro"]["fundo"].upper()} <= _cores(m) and osso not in _cores(m)
    assert m.width() <= 100 and j.width() == janela.TAMANHO[0]                # cabe ao lado de "boas-vindas"
    j.close()
    janela.aplicar_tema(app, "escuro")


def test_sem_o_arquivo_da_marca_fica_o_texto(app, casa, monkeypatch):
    monkeypatch.setattr(janela.tema, "arquivo_marca", lambda modo: None)
    m = janela.Marca(32)
    assert m.text() == "GROS" and m.objectName() == "marca" and m.pixmap().isNull()


@pytest.mark.parametrize("modo", ["escuro", "claro"])
def test_aviso_da_nuvem_vem_antes_do_botao_de_login(app, casa, tmp_path, monkeypatch, modo):
    claude = tmp_path / "claude"                                              # com o Claude instalado a página é a mais cheia
    claude.write_text("#!/bin/sh\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    janela.aplicar_tema(app, modo)
    j = assistente(app, Executor())
    j.ir(3)
    j.show()
    for _ in range(3):
        app.processEvents()
    assert j.chave == "claude" and j.b_claude.isEnabled() and j.cl_explica.isVisibleTo(j)

    def faixa(w):
        y = w.mapTo(j, w.rect().topLeft()).y()
        return y, y + w.height()
    botao = faixa(j.b_claude)
    for rotulo, texto in ((j.cl_nuvem, textos.CLAUDE_NUVEM), (j.cl_cuidado, textos.CLAUDE_NUVEM_CUIDADO)):
        assert rotulo.isVisibleTo(j) and rotulo.text() == texto
        assert faixa(rotulo)[1] <= botao[0]
        assert rotulo.height() >= rotulo.heightForWidth(rotulo.width())       # texto inteiro, sem cortar linha
    assert botao[1] <= j.height()                                             # e o botão continua na tela
    j.close()


def test_nivel3_so_avanca_com_aceite_e_pede_senha(app, casa):
    ex = Executor(out="nível de autonomia do agente: 3\ngrupo gros-agent: ana adicionado (vale a partir do próximo login)\n")
    j = assistente(app, ex)
    j.ir(4)
    assert j.chave == "nivel" and j.e.nivel == 3
    assert not j.b_avancar.isEnabled()                         # sem "li e aceito"
    j.c_aceite.setChecked(True)
    assert j.b_avancar.isEnabled()
    j.avancar()
    assert ex.rodados == [["pkexec", ambiente.AJUDANTE_NIVEL, "3"]]
    assert j.chave == "remoto"
    j.ir(9)
    assert j.fim_grupo.isVisibleTo(j) and "nível 3" in j.fim_grupo.text()


def test_o_3_de_fabrica_ja_vem_ligado_e_baixa_com_um_clique(app, casa):
    ex = Executor()
    s = logica.Situacao(nivel=3, gros=["gros"], remote=True)

    def rodar(argv, **kw):                                         # a máquina de verdade muda quando o ajudante roda
        s.nivel = int(argv[-1]) if argv[-2:-1] == [ambiente.AJUDANTE_BAIXAR] else s.nivel
        return ex.rodar(argv, **kw)
    j = janela.Assistente(app, modo_tema="escuro", situacao=lambda: s, executar_kw={"rodar": rodar, "abrir": ex.abrir},
                          em_fundo=False, captura=True, hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])
    j.ir(4)
    assert j.op_nivel[3].radio.isChecked() and "já está ligado" in j.subtitulo.text()
    assert j.nv_ligado.isVisibleTo(j) and j.b_baixar.isVisibleTo(j) and not j.c_aceite.isVisibleTo(j) and j.b_avancar.isEnabled()
    j.b_baixar.click()
    assert ex.rodados == [["pkexec", ambiente.AJUDANTE_BAIXAR, "1"]]
    assert j.chave == "nivel" and j.op_nivel[1].radio.isChecked() and j.status.text() == textos.NIVEL_BAIXOU
    assert not j.b_baixar.isVisibleTo(j) and "já está ligado" not in j.subtitulo.text()
    j.op_nivel[3].radio.setChecked(True)                           # voltar ao 3 é subir: aceite e senha
    assert j.c_aceite.isVisibleTo(j) and not j.b_avancar.isEnabled()
    j.op_nivel[1].radio.setChecked(True)
    j.avancar()
    assert j.chave == "remoto" and len(ex.rodados) == 1


def test_fechar_sem_concluir_avisa_o_nivel_uma_vez(app, casa, monkeypatch):
    ex = Executor()
    j = assistente(app, ex)
    j.captura = False
    botoes = []

    class Caixa:
        ButtonRole = janela.QMessageBox.ButtonRole

        def __init__(self, *_): self.b = []
        def setWindowTitle(self, _): pass
        def setText(self, _): pass
        def addButton(self, t, _): self.b.append(t); return t
        def exec(self): botoes.append(self.b)
        def clickedButton(self): return textos.SAIR_NUNCA
    monkeypatch.setattr(janela, "QMessageBox", Caixa)
    assert j.close() and botoes
    assert [a[0] for a in ex.rodados] == ["notify-send"] and logica.ja_rodou()


def test_outra_conta_nao_mexe_no_nivel(app, casa):
    s = logica.Situacao(nivel=3, gros=["gros"], remote=True, dono=False)
    j = janela.Assistente(app, modo_tema="escuro", situacao=lambda: s, executar_kw=Executor().kw, em_fundo=False, captura=True,
                          hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])
    j.ir(4)
    assert not j.op_nivel[1].isEnabled() and not j.b_baixar.isVisibleTo(j) and textos.NIVEL_OUTRA_CONTA in j.nv_nota.text()
    j.ir(5)
    assert not j.c_remote.isEnabled() and j.rm_nota.text() == textos.REMOTO_OUTRA_CONTA


def test_escolher_nivel_2_esconde_o_aceite(app, casa):
    ex = Executor()
    j = assistente(app, ex)
    j.ir(4)
    j.op_nivel[2].radio.setChecked(True)
    assert j.e.nivel == 2 and not j.c_aceite.isVisibleTo(j) and j.b_avancar.isEnabled()
    j.avancar()
    assert ex.rodados == [["pkexec", ambiente.AJUDANTE_NIVEL, "2"]]


def test_senha_cancelada_fica_na_pagina_e_deixa_seguir(app, casa):
    ex = Executor(rc=126)
    j = assistente(app, ex, escolhas=logica.Escolhas(nivel=0))        # baixar também pode ser recusado
    j.ir(4)
    j.avancar()
    assert j.chave == "nivel" and j._falhou
    assert "nada foi trocado" in j.status.text()
    assert j.b_avancar.text() == textos.SEGUIR_ASSIM and j.b_tentar.isVisibleTo(j)
    j.avancar()                                                # segue sem reaplicar
    assert j.chave == "remoto" and len(ex.rodados) == 1
    j.ir(9)
    assert any(estado == "falhou" for _, estado, _ in j.resumo())


def test_fechar_enquanto_aplica_espera_o_pedido_de_senha(app, casa):
    """O X durante "Aplicando…" deixava um processo sem janela preso ao diálogo do polkit (até 600 s)."""
    import threading
    import time
    solto, chamados = threading.Event(), []

    def pkexec_esperando(argv, **kw):
        chamados.append(argv)
        solto.wait(20)
        return subprocess.CompletedProcess(argv, 126, "", "")
    s = logica.Situacao(nivel=1, gros=["gros"])
    j = janela.Assistente(app, modo_tema="escuro", escolhas=logica.Escolhas(nivel=2), situacao=lambda: s, em_fundo=True,
                          executar_kw={"rodar": pkexec_esperando}, captura=True,
                          hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])

    def ate(cond):
        fim = time.monotonic() + 10
        while not cond() and time.monotonic() < fim:
            app.processEvents()
            time.sleep(0.01)
        assert cond()
    try:
        j.show()
        j.ir(4)
        j.avancar()
        ate(lambda: chamados)
        assert not j.close() and j.isVisible()                     # não fecha com o pkexec na tela
        assert j.status.text() == textos.FECHAR_APLICANDO
        # nem deixa mudar a escolha e avançar por cima do pedido em andamento
        assert not j.pilha.isEnabled()
        j.op_nivel[0].radio.setChecked(True)
        assert not j.b_avancar.isEnabled()
        j.avancar()
        j.pular()
        assert len(chamados) == 1 and j.indice == 4
        j.op_nivel[2].radio.setChecked(True)
    finally:
        solto.set()
    ate(lambda: j._falhou)                                         # senha cancelada: o resultado aparece
    assert "nada foi trocado" in j.status.text()
    assert j.pilha.isEnabled() and j.b_avancar.isEnabled()
    assert j.close() and not j.isVisible()
    j._pool.shutdown(wait=True)


def test_nivel_ja_valendo_mas_sem_o_grupo_avisa_e_pede_senha(app, casa):
    ex = Executor(out="grupo gros-agent: ana adicionado (vale a partir do próximo login)\n")
    s = logica.Situacao(nivel=3, gros=["gros"], intermediario=True)
    j = janela.Assistente(app, modo_tema="escuro", escolhas=logica.Escolhas(aceite_nivel3=True), situacao=lambda: s,
                          executar_kw=ex.kw, em_fundo=False, captura=True,
                          hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])
    j.ir(4)
    assert textos.NIVEL_FALTA_GRUPO in j.nv_nota.text()
    j.op_nivel[1].radio.setChecked(True)
    assert textos.NIVEL_DESCER in j.nv_nota.text()
    j.op_nivel[3].radio.setChecked(True)
    j.avancar()
    assert ex.rodados == [["pkexec", ambiente.AJUDANTE_NIVEL, "3"]]
    j.ir(9)
    assert j.fim_grupo.isVisibleTo(j)


def test_pular_nao_aplica_e_aparece_no_resumo(app, casa):
    ex = Executor()
    j = assistente(app, ex)
    j.ir(6)
    j.pular()
    assert ex.rodados == [] and j.chave == "backup"
    assert ("ROS 2", "pulado", textos.ESTADOS["pulado"]) in j.resumo()


def test_ros_aplica_pela_cli_gros(app, casa):
    ex = Executor()
    j = assistente(app, ex)
    j.ir(6)
    j.c_dominio.setValue(77)
    j.op_alcance["lan"].radio.setChecked(True)
    j.avancar()
    assert ex.rodados == [["gros", "ros", "domain", "77"], ["gros", "ros", "net", "lan"]]
    assert (casa / "gros" / "preferencias.conf").read_text(encoding="utf-8").count("domain_id = 77") == 1


def test_trocar_o_tema_muda_a_janela_na_hora(app, casa):
    ex = Executor()
    j = assistente(app, ex)
    j.ir(1)
    janela.aplicar_tema(app, "escuro")
    escuro = app.styleSheet()
    j.op_tema["claro"].radio.setChecked(True)
    assert app.styleSheet() != escuro and j.e.tema == "claro"
    j.op_tema["escuro"].radio.setChecked(True)
    assert app.styleSheet() == escuro


def test_concluir_grava_a_marca(app, casa):
    ex = Executor()
    j = assistente(app, ex)
    j.captura = False                                          # concluir de verdade (num diretório temporário)
    j.ir(9)
    j.avancar()
    assert j.concluido and logica.ja_rodou()
    assert "concluído" in (casa / "gros" / "boas-vindas.feito").read_text(encoding="utf-8")


def test_parte_sempre_do_que_vale_na_maquina(app, casa):
    """Também na primeira vez: máquina que ficou no 2 (atualizada, ou o dono baixou antes) não é empurrada para o 3."""
    s = logica.Situacao(nivel=2, ros={"ROS_DOMAIN_ID": "17", "ROS_AUTOMATIC_DISCOVERY_RANGE": "SUBNET"}, gros=["gros"])

    def abrir():
        return janela.Assistente(app, modo_tema="escuro", situacao=lambda: s, em_fundo=False, captura=True,
                                 hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])
    j = abrir()
    assert j.e.nivel == 2 and not j.e.remote
    assert j.e.ros_dominio == 17 and j.e.ros_alcance == "lan"  # ROS já configurado não é sorteado de novo
    logica.gravar_preferencias({"backup": {"modo": "nuvem"}, "tema": {"modo": "claro"}})
    logica.marcar_feito("teste")
    s.tema = "claro"                                           # o `gros theme light` que o "Claro" rodou
    j = abrir()
    assert j.e.nivel == 2 and j.e.backup == "nuvem" and j.e.tema == "claro"


def test_reabrir_mostra_o_remote_control_da_maquina(app, casa):
    """Ligado por `gros agent remote on` com "nao" guardado: a caixa vem marcada, e "Avançar" não o desliga."""
    logica.gravar_preferencias({"agente": {"remote_control": "nao"}})
    s = logica.Situacao(nivel=1, gros=["gros"], remote=True)
    ex = Executor()
    j = janela.Assistente(app, modo_tema="escuro", situacao=lambda: s, executar_kw=ex.kw, em_fundo=False, captura=True,
                          hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])
    j.ir(5)
    assert j.chave == "remoto" and j.c_remote.isChecked()
    j.avancar()
    assert ex.rodados == [] and ex.abertos == []


def test_reabrir_parte_do_tema_e_das_rotinas_da_maquina(app, casa):
    """ADR 0015: tema e rotinas valem pela máquina; a preferência só registra. "Escuro" e "rotinas: nao" guardados,
    mas depois o dono rodou `gros theme auto` e religou as rotinas à mão: reabrir e "Avançar" não desfaz isso."""
    logica.gravar_preferencias({"tema": {"modo": "escuro"}, "agente": {"rotinas": "nao"}})
    logica.marcar_feito("teste")
    usr = {u: False for u in ("gros-agent-higiene-ros.timer", "gros-agent-mensageiro.path")}
    s = logica.Situacao(nivel=1, ros={"ROS_DOMAIN_ID": "5", "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST"},
                        gros=["gros"], tema="auto", rotinas_usuario=usr,
                        rotinas_sistema={u: False for u in ambiente.ROTINAS_SISTEMA})
    ex = Executor()

    def abrir():
        return janela.Assistente(app, modo_tema="escuro", situacao=lambda: s, executar_kw=ex.kw, em_fundo=False,
                                 captura=True, hardware=ambiente.Hardware(ram_gb=16, threads=8), doctor=[], sugestoes=[])
    j = abrir()
    assert j.e.tema == "auto" and j.op_tema["auto"].radio.isChecked()
    assert j.e.rotinas and j.c_rotinas.isChecked()
    j.ir(1)
    j.avancar()
    j.ir(5)
    j.avancar()
    assert ex.rodados == []                                    # nem `gros theme dark`, nem mask, nem senha
    rotulos = [x.text() for x in j.findChildren(QLabel)]
    assert textos.ROTINAS_AVISOS in rotulos and textos.ROTINAS_MEIO_A_MEIO not in rotulos
    j.close()
    # desligadas à mão uma a uma: a máquina não responde por uma caixa só -> vale a preferência, e a tela avisa
    s.rotinas_usuario["gros-agent-higiene-ros.timer"] = True
    logica.gravar_preferencias({"agente": {"rotinas": "nao"}})
    j = abrir()
    assert not j.e.rotinas and not j.c_rotinas.isChecked()
    assert textos.ROTINAS_MEIO_A_MEIO in [x.text() for x in j.findChildren(QLabel)]
    j.close()


def test_tela_ao_vivo_instala_e_fecha(app):
    abertos = []
    v = janela.AoVivo(app, abrir=lambda argv, **kw: abertos.append(argv), instalador=["sudo", "-E", "/usr/bin/calamares"])
    v.show()
    v.b_instalar.click()
    assert abertos == [["sudo", "-E", "/usr/bin/calamares"]] and not v.isVisible()
    sem = janela.AoVivo(app, instalador=[])
    assert not sem.b_instalar.isEnabled() and sem.status.text() == textos.VIVO_SEM_INSTALADOR


# ------------------------------------------------------------------ o Plasma troca o tema com a janela aberta (ADR 0052)

def plasma_troca(casa, esquema):
    (casa / "kdedefaults").mkdir(parents=True, exist_ok=True)
    (casa / "kdedefaults" / "kdeglobals").write_text(f"[General]\nColorScheme={esquema}\n", encoding="utf-8")


def cor_da_janela(app):
    return app.palette().color(app.palette().ColorRole.Window).name().upper()


@pytest.mark.parametrize("abrir", [lambda app: assistente(app, Executor()),
                                   lambda app: janela.AoVivo(app, modo_tema="escuro", instalador=[])], ids=["assistente", "ao-vivo"])
def test_janela_aberta_acompanha_a_virada_do_dia(app, casa, abrir):
    from boasvindas import tema
    plasma_troca(casa, "GrosDark")
    janela.aplicar_tema(app, "escuro")
    escuro = app.styleSheet()
    w = abrir(app)
    s = janela.SegueOTema(w)
    s.conferir()
    assert app.styleSheet() == escuro
    plasma_troca(casa, "GrosLight")
    s.conferir()
    assert app.styleSheet() != escuro and cor_da_janela(app) == tema.cores("claro")["fundo"]
    # com esta propriedade o plasma-integration pinta a barra de título com o mesmo esquema e não troca a paleta por cima
    assert app.property("KDE_COLOR_SCHEME_PATH").endswith("GrosLight.colors")
    plasma_troca(casa, "GrosDark")
    s.conferir()
    assert app.styleSheet() == escuro
    w.close()


def test_previa_escolhida_a_mao_fica_na_virada(app, casa):
    plasma_troca(casa, "GrosDark")
    j = assistente(app, Executor())
    s = janela.SegueOTema(j)
    j.op_tema["escuro"].radio.setChecked(True)
    escuro = app.styleSheet()
    plasma_troca(casa, "GrosLight")
    s.conferir()
    assert app.styleSheet() == escuro
    j.op_tema["auto"].radio.setChecked(True)                   # de volta ao automático: a cor que vale agora
    assert app.styleSheet() != escuro
    j.close()


@pytest.mark.skipif(not shutil.which("dbus-run-session") or not shutil.which("dbus-send"), reason="precisa do dbus")
def test_o_sinal_do_plasma_chega_pelo_dbus_e_parada_nao_acorda(app, casa):
    """Processo à parte, com barramento próprio: o aviso é o mesmo que o plasma-apply-lookandfeel e o kded mandam."""
    plasma_troca(casa, "GrosDark")
    programa = f"""
import subprocess, sys
sys.path.insert(0, {str(RAIZ / 'tools' / 'boas-vindas')!r})
from pathlib import Path
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from boasvindas import janela
app = QApplication([])
janela.aplicar_tema(app, "escuro")
w = janela.AoVivo(app, modo_tema="escuro", instalador=[])
s = janela.SegueOTema(w)
padroes = Path({str(casa / 'kdedefaults' / 'kdeglobals')!r})
def avisar(tipo):
    subprocess.run(["dbus-send", "--session", "--type=signal", "/KGlobalSettings", "org.kde.KGlobalSettings.notifyChange",
                    f"int32:{{tipo}}", "int32:0"], check=True)
def trocar():
    print("parado:", not any(t.isActive() for t in w.findChildren(QTimer)))
    padroes.write_text("[General]\\nColorScheme=GrosLight\\n")
    avisar(1)                                                  # aviso de fonte: não é com a janela
    QTimer.singleShot(600, lambda: (print("fonte:", w.modo_tema), avisar(0)))
QTimer.singleShot(1000, trocar)
QTimer.singleShot(3000, lambda: (print("paleta:", w.modo_tema), app.quit()))
app.exec()
"""
    r = subprocess.run(["dbus-run-session", "--", sys.executable, "-c", programa], capture_output=True, text=True, timeout=60)
    assert r.stdout.splitlines() == ["parado: True", "fonte: escuro", "paleta: claro"], r.stdout + r.stderr
