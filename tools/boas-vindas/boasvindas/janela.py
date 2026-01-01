"""Interface do assistente (PyQt6). Toda decisão fica em logica/ambiente; aqui só se desenha e se liga.

Também tem a tela da sessão ao vivo e `capturar()`, que salva uma PNG de cada tela (QT_QPA_PLATFORM=offscreen).
"""
from __future__ import annotations

import concurrent.futures
import os
import subprocess
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, pyqtSlot
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                             QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import ambiente, logica, tema, textos

TAMANHO = (1040, 680)          # cabe no note B (1366×768 com painel); conferido nas capturas
TAMANHO_VIVO = (760, 400)
_PASTA_INDICADORES: str | None = None


# ------------------------------------------------------------------ tema na aplicação

def aplicar_tema(app: QApplication, modo: str) -> dict | None:
    """Paleta + folha de estilo a partir dos arquivos gerados. Sem eles, fica o estilo padrão do Qt."""
    app.setStyle("Fusion")
    t = tema.cores("claro" if modo == "claro" else "escuro")
    if not t:
        app.setStyleSheet("")
        return None
    f, fm = tema.fontes(), tema.forma()
    pal = QPalette()
    papeis = {
        QPalette.ColorRole.Window: t["fundo"], QPalette.ColorRole.WindowText: t["texto"],
        QPalette.ColorRole.Base: t["cartao"], QPalette.ColorRole.AlternateBase: t["secundaria"],
        QPalette.ColorRole.Text: t["texto"], QPalette.ColorRole.Button: t["secundaria"],
        QPalette.ColorRole.ButtonText: t["texto"], QPalette.ColorRole.Highlight: t["primaria"],
        QPalette.ColorRole.HighlightedText: t["texto_sobre_primaria"], QPalette.ColorRole.Link: t["link"],
        QPalette.ColorRole.PlaceholderText: t["texto_secundario"], QPalette.ColorRole.ToolTipBase: t["cartao"],
        QPalette.ColorRole.ToolTipText: t["texto"], QPalette.ColorRole.Mid: t["borda"],
        QPalette.ColorRole.Dark: t["borda"], QPalette.ColorRole.Light: t["cartao"],
    }
    for papel, cor in papeis.items():
        pal.setColor(papel, QColor(cor))
    for papel in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, papel, QColor(t["texto_secundario"]))
    # o plasma-integration lê esta propriedade: não troca a paleta por cima da nossa e pinta a barra de título com ela
    app.setProperty("KDE_COLOR_SCHEME_PATH", t["_arquivo"])
    app.setPalette(pal)
    if f.get("interface"):
        familia, pt = f["interface"]
        app.setFont(QFont(familia, round(pt)))
    app.setStyleSheet(tema.folha_de_estilo(t, f, fm, desenhar_indicadores(t)))
    return t


class SegueOTema(QObject):
    """Avisa a janela (seguir_tema) quando o Plasma troca o esquema de cor: virada do dia, gros theme, Configurações.

    Assina o mesmo sinal do D-Bus que os programas do KDE e só depois relê o esquema: troca feita entre a leitura do main() e a
    assinatura não se perde. Parada, não acorda."""

    def __init__(self, janela: QWidget):
        super().__init__(janela)
        self.janela = janela
        self.relogio = QTimer(self, singleShot=True, interval=200)      # uma troca manda vários avisos seguidos
        self.relogio.timeout.connect(self.conferir)
        try:
            from PyQt6.QtDBus import QDBusConnection
        except ImportError:
            return
        QDBusConnection.sessionBus().connect("", "/KGlobalSettings", "org.kde.KGlobalSettings", "notifyChange", self._avisado)
        self.relogio.start()

    @pyqtSlot(int, int)
    def _avisado(self, tipo: int, _arg: int) -> None:
        if tipo == 0:                                                   # KGlobalSettings::PaletteChanged
            self.relogio.start()

    def conferir(self) -> None:
        modo = tema.modo_atual()
        if modo != self.janela.modo_tema:
            self.janela.seguir_tema(modo)


def desenhar_indicadores(t: dict) -> dict:
    """Caixas e rádios desenhados com as cores do tema (o Fusion deixa a caixa quase invisível no escuro).
    Vão para uma pasta temporária, apagada na saída. Contraste: foco e texto_secundario passam de 3:1
    sobre o cartão nos dois temas (WCAG 1.4.11)."""
    global _PASTA_INDICADORES
    import atexit
    import shutil
    import tempfile
    if _PASTA_INDICADORES is None:
        _PASTA_INDICADORES = tempfile.mkdtemp(prefix="gros-boas-vindas-")
        atexit.register(shutil.rmtree, _PASTA_INDICADORES, True)
    modo = t.get("_modo", "escuro")
    out = {}
    for forma in ("cb", "rb"):
        for marcado in (False, True):
            for desligado in (False, True):
                nome = f"{forma}-{'on' if marcado else 'off'}" + ("-des" if desligado else "")
                borda = QColor(t["borda"] if desligado else (t["foco"] if marcado else t["texto_secundario"]))
                cheio = QColor(t["texto_secundario"] if desligado else t["foco"])
                img = QImage(36, 36, QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(Qt.GlobalColor.transparent)
                p = QPainter(img)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(QPen(borda, 3))
                if forma == "cb":
                    p.setBrush(cheio if marcado else QColor(t["cartao"]))
                    p.drawRoundedRect(3, 3, 30, 30, 7, 7)
                    if marcado:
                        caminho = QPainterPath()
                        caminho.moveTo(10, 18.5)
                        caminho.lineTo(15.5, 24)
                        caminho.lineTo(26, 12)
                        p.setPen(QPen(QColor(t["fundo"]), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                      Qt.PenJoinStyle.RoundJoin))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawPath(caminho)
                else:
                    p.setBrush(QColor(t["cartao"]))
                    p.drawEllipse(3, 3, 30, 30)
                    if marcado:
                        p.setPen(Qt.PenStyle.NoPen)
                        p.setBrush(cheio)
                        p.drawEllipse(10, 10, 16, 16)
                p.end()
                caminho_png = os.path.join(_PASTA_INDICADORES, f"{modo}-{nome}.png")
                img.save(caminho_png, "PNG")
                out[nome] = caminho_png
    return out


def repolir(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def lbl(texto: str = "", nome: str = "", quebra: bool = True) -> QLabel:
    r = QLabel(texto)
    if nome:
        r.setObjectName(nome)
    r.setWordWrap(quebra)
    r.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return r


class Marca(QLabel):
    """O nome com a onça, na versão do fundo em uso; troca junto com o tema. Sem o arquivo do gros-theme ou sem o leitor
    de SVG do Qt, fica a etiqueta com o texto."""

    def __init__(self, altura: int):
        super().__init__("GROS")
        self.setObjectName("marca")
        self.setAccessibleName("GROS")
        self._modo = ""
        self._nomes = {m: self._ler(m, altura) for m in ("escuro", "claro")}
        if all(self._nomes.values()):
            self.setObjectName("marcaImagem")           # sai da placa âmbar que a folha de estilo dá à etiqueta
            self._trocar()

    def _ler(self, modo: str, altura: int) -> QPixmap | None:
        arq = tema.arquivo_marca(modo)
        leitor = QImageReader(str(arq or ""))
        tam = leitor.size()
        if not tam.isValid() or not tam.height():
            return None
        escala = self.devicePixelRatioF()
        leitor.setScaledSize(tam * (altura * escala / tam.height()))
        img = leitor.read()
        if img.isNull():
            return None
        img.setDevicePixelRatio(escala)
        return QPixmap.fromImage(img)

    def _trocar(self):
        modo = "escuro" if QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128 else "claro"
        if modo != self._modo:
            self._modo = modo
            self.setPixmap(self._nomes[modo])

    def changeEvent(self, ev):  # noqa: N802 (nome do Qt)
        super().changeEvent(ev)
        if self.objectName() == "marcaImagem" and ev.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._trocar()


def quadro(nome: str = "cartao", margem: int = 16, espaco: int = 8) -> tuple[QFrame, QVBoxLayout]:
    q = QFrame()
    q.setObjectName(nome)
    lay = QVBoxLayout(q)
    lay.setContentsMargins(margem, margem - 2, margem, margem - 2)
    lay.setSpacing(espaco)
    return q, lay


class Opcao(QFrame):
    """Uma opção clicável: botão de rádio + explicação. O quadro inteiro responde ao clique."""

    def __init__(self, titulo: str, explica: str, grupo: QButtonGroup, etiqueta: str = ""):
        super().__init__()
        self.setObjectName("opcao")
        self.setProperty("marcada", "nao")
        self.radio = QRadioButton(titulo)
        self.radio.setStyleSheet("font-weight: 600;")
        grupo.addButton(self.radio)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(2)
        topo = QHBoxLayout()
        topo.setSpacing(8)
        topo.addWidget(self.radio)
        if etiqueta:
            topo.addWidget(lbl(etiqueta, "acento", quebra=False))
        topo.addStretch()
        lay.addLayout(topo)
        if explica:
            d = lbl(explica, "explica")
            d.setContentsMargins(26, 0, 0, 0)
            # sobra de altura (quadros lado a lado) fica no texto, alinhado no topo. Nada de addStretch nem
            # fator de stretch aqui: os dois tornam o quadro "expansível" e ele rouba a altura da página.
            d.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            lay.addWidget(d)
        self.radio.toggled.connect(self._marcar)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, ev):  # noqa: N802 (nome do Qt)
        self.radio.setChecked(True)
        super().mousePressEvent(ev)

    def _marcar(self, ligado: bool):
        self.setProperty("marcada", "sim" if ligado else "nao")
        repolir(self)


def grupo_de_opcoes(itens, atual, ao_escolher, horizontal: bool = False, etiquetas: dict | None = None):
    """itens = [(valor, título, explicação)]. Devolve (widget, {valor: Opcao})."""
    caixa = QWidget()
    lay = QHBoxLayout(caixa) if horizontal else QVBoxLayout(caixa)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    g = QButtonGroup(caixa)
    g.setExclusive(True)
    mapa = {}
    for valor, titulo, explica in itens:
        o = Opcao(titulo, explica, g, (etiquetas or {}).get(valor, ""))
        o.radio.toggled.connect(lambda on, v=valor: on and ao_escolher(v))
        lay.addWidget(o, 1)
        mapa[valor] = o
    if atual in mapa:
        mapa[atual].radio.setChecked(True)
    return caixa, mapa


# ------------------------------------------------------------------ assistente

class Assistente(QWidget):
    """Os 8 passos da Fase 6 do plano, com introdução e resumo final.

    Injeções para teste: escolhas, situacao (callable), executar_kw (rodar/abrir falsos), em_fundo=False
    (executa na hora), hardware/doctor (varredura pronta), captura=True (não pergunta nada ao fechar)."""

    def __init__(self, app: QApplication, *, modo_tema: str | None = None, escolhas: logica.Escolhas | None = None,
                 situacao=None, executar_kw: dict | None = None, em_fundo: bool = True, captura: bool = False,
                 hardware: ambiente.Hardware | None = None, doctor=None, sugestoes=None):
        super().__init__()
        self.app = app
        self.captura = captura
        self.em_fundo = em_fundo
        self.executar_kw = executar_kw or {}
        self._situacao = situacao or logica.situacao_atual
        self.s = self._situacao()
        self.hw = hardware if hardware is not None else ambiente.varrer()
        self._doctor = doctor                       # None = roda quando a página abrir
        self._sugestoes = sugestoes
        self.modo_tema = modo_tema or tema.modo_atual()
        self.e = escolhas or self._escolhas_iniciais()
        self.resultados: dict[str, list[logica.Resultado]] = {}
        self.pulados: set[str] = set()
        self.concluido = False
        self._falhou = False
        self._aplicando = False
        self.indice = 0
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1) if em_fundo else None
        self._vigia = QTimer(self)
        self._vigia.setInterval(2000)
        self._vigia.timeout.connect(self._conferir_logins)

        self.setWindowTitle(textos.TITULO_JANELA)
        self.setWindowIcon(QIcon.fromTheme("start-here-kde"))
        self.resize(*TAMANHO)
        self.setMinimumSize(900, 600)
        self._montar()
        self.ir(0)

    # -------------------------------------------------------------- estado inicial
    def _escolhas_iniciais(self) -> logica.Escolhas:
        """O que já vale na máquina (o nível e o Remote Control de fábrica incluídos) e o que ficou guardado em
        preferencias.conf."""
        e = logica.Escolhas()
        p = logica.ler_preferencias()
        # tema e rotinas partem da MÁQUINA (o escolhido, não a cor do momento); a preferência só quando ela não diz
        e.tema = logica.tema_inicial(self.s, p)
        e.perfil = p.get("maquina", "perfil", fallback=ambiente.perfil_sugerido(self.hw)[0])
        if e.perfil not in ("normal", "fraca"):
            e.perfil = ambiente.perfil_sugerido(self.hw)[0]
        e.git_nome = self.s.git_nome or ambiente.nome_do_usuario()
        e.git_email = self.s.git_email
        if self.s.agente:
            e.nivel = self.s.nivel                      # parte do nível de agora: "Avançar" nunca sobe quem baixou
        dominio = self.s.ros.get("ROS_DOMAIN_ID", "0")
        if dominio.isdigit() and 0 < int(dominio) <= 232:
            e.ros_dominio = int(dominio)                # já escolhido antes: não sorteia outro
        e.ros_alcance = "lan" if self.s.ros.get("ROS_AUTOMATIC_DISCOVERY_RANGE") == "SUBNET" else "local"
        e.remote = self.s.remote                        # a máquina, não a preferência: o dono pode ter usado a CLI
        e.rotinas = logica.rotinas_inicial(self.s, p)
        e.backup = p.get("backup", "modo", fallback="depois")
        if e.backup not in ("depois", "disco", "nuvem"):
            e.backup = "depois"
        e.backup_destino = p.get("backup", "destino", fallback="")
        return e

    # -------------------------------------------------------------- esqueleto
    def _montar(self):
        raiz = QHBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)

        lateral = QFrame()
        lateral.setObjectName("lateral")
        lateral.setFixedWidth(230)
        lat = QVBoxLayout(lateral)
        lat.setContentsMargins(18, 22, 18, 18)
        lat.setSpacing(4)
        marca = QHBoxLayout()
        marca.addWidget(Marca(32))
        marca.addWidget(lbl("boas-vindas", "marcaTexto", quebra=False))
        marca.addStretch()
        lat.addLayout(marca)
        lat.addSpacing(18)
        self.itens_laterais = []
        for i, (_, curto, _, _) in enumerate(textos.PASSOS, 1):
            it = lbl(f"{i}   {curto}", "passo", quebra=False)
            it.setProperty("estado", "")
            lat.addWidget(it)
            self.itens_laterais.append(it)
        lat.addStretch()
        lat.addWidget(lbl("Tudo aqui pode ser mudado depois.", "nota"))
        raiz.addWidget(lateral)

        corpo = QVBoxLayout()
        corpo.setContentsMargins(28, 24, 28, 16)
        corpo.setSpacing(6)
        self.titulo = lbl("", "titulo")
        self.subtitulo = lbl("", "subtitulo")
        corpo.addWidget(self.titulo)
        corpo.addWidget(self.subtitulo)
        corpo.addSpacing(12)
        self.pilha = QStackedWidget()
        corpo.addWidget(self.pilha, 1)

        rodape = QFrame()
        rodape.setObjectName("rodape")
        rl = QHBoxLayout(rodape)
        rl.setContentsMargins(0, 12, 0, 0)
        rl.setSpacing(8)
        self.status = lbl("", "nota")
        self.status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.b_voltar = QPushButton(textos.VOLTAR)
        self.b_tentar = QPushButton(textos.TENTAR_DE_NOVO)
        self.b_pular = QPushButton(textos.PULAR)
        self.b_avancar = QPushButton(textos.AVANCAR)
        self.b_avancar.setObjectName("primario")
        self.b_avancar.setDefault(True)
        for b in (self.b_voltar, self.b_tentar, self.b_pular, self.b_avancar):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        rl.addWidget(self.status, 1)
        rl.addWidget(self.b_voltar)
        rl.addWidget(self.b_tentar)
        rl.addWidget(self.b_pular)
        rl.addWidget(self.b_avancar)
        corpo.addWidget(rodape)
        raiz.addLayout(corpo, 1)

        self.b_voltar.clicked.connect(lambda: self.ir(self.indice - 1))
        self.b_pular.clicked.connect(self.pular)
        self.b_avancar.clicked.connect(self.avancar)
        self.b_tentar.clicked.connect(lambda: self.avancar(forcar_aplicar=True))

        self.paginas = [self._pg_intro(), self._pg_tema(), self._pg_git(), self._pg_claude(), self._pg_nivel(),
                        self._pg_remoto(), self._pg_ros(), self._pg_backup(), self._pg_hardware(), self._pg_fim()]
        for p in self.paginas:
            self.pilha.addWidget(p)

    def _pagina(self, rolar: bool = False) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        if not rolar:
            return w, lay
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(w)
        area.viewport().setAutoFillBackground(False)
        w.setAutoFillBackground(False)
        return area, lay

    # -------------------------------------------------------------- páginas
    def _pg_intro(self):
        w, lay = self._pagina()
        lay.addWidget(lbl(textos.INTRO_TEXTO))
        q, ql = quadro()
        for item in textos.INTRO_ITENS:
            ql.addWidget(lbl("•  " + item))
        lay.addWidget(q)
        lay.addStretch()
        return w

    def _pg_tema(self):
        w, lay = self._pagina()
        lay.addWidget(lbl(textos.TEMA_ROTULO, "rotulo"))
        g, self.op_tema = grupo_de_opcoes(textos.TEMAS, self.e.tema, self._escolher_tema, horizontal=True)
        lay.addWidget(g)
        lay.addSpacing(6)
        lay.addWidget(lbl(textos.PERFIL_ROTULO, "rotulo"))
        g, self.op_perfil = grupo_de_opcoes(textos.PERFIS, self.e.perfil, lambda v: setattr(self.e, "perfil", v),
                                            horizontal=True)
        lay.addWidget(g)
        p, motivo = ambiente.perfil_sugerido(self.hw)
        nome = dict((k, n) for k, n, _ in textos.PERFIS)[p]
        lay.addWidget(lbl(textos.PERFIL_SUGESTAO.format(perfil=nome, motivo=motivo), "acento"))
        lay.addWidget(lbl(textos.PERFIL_NOTA, "nota"))
        lay.addStretch()
        return w

    def _pg_git(self):
        w, lay = self._pagina()
        q, ql = quadro()
        grade = QGridLayout()
        grade.setHorizontalSpacing(12)
        grade.setVerticalSpacing(8)
        self.c_nome = QLineEdit(self.e.git_nome)
        self.c_nome.setPlaceholderText(textos.GIT_NOME_EXEMPLO)
        self.c_email = QLineEdit(self.e.git_email)
        self.c_email.setPlaceholderText(textos.GIT_EMAIL_EXEMPLO)
        self.c_nome.textChanged.connect(lambda t: setattr(self.e, "git_nome", t))
        self.c_email.textChanged.connect(lambda t: (setattr(self.e, "git_email", t), self._atualizar_botoes()))
        grade.addWidget(lbl(textos.GIT_NOME, "rotulo", quebra=False), 0, 0)
        grade.addWidget(self.c_nome, 0, 1)
        grade.addWidget(lbl(textos.GIT_EMAIL, "rotulo", quebra=False), 1, 0)
        grade.addWidget(self.c_email, 1, 1)
        ql.addLayout(grade)
        ql.addWidget(lbl(textos.GIT_DICA, "nota"))
        lay.addWidget(q)

        q, ql = quadro()
        ql.addWidget(lbl(textos.GITHUB_ROTULO, "rotulo"))
        self.gh_estado = lbl("", "explica")
        ql.addWidget(self.gh_estado)
        linha = QHBoxLayout()
        self.b_gh = QPushButton(textos.GITHUB_BOTAO)
        self.b_gh.clicked.connect(lambda: self._abrir(logica.acao_github(), "git"))
        linha.addWidget(self.b_gh)
        linha.addStretch()
        ql.addLayout(linha)
        lay.addWidget(q)
        lay.addStretch()
        return w

    def _pg_claude(self):
        w, lay = self._pagina()
        q, ql = quadro()                                # antes do botão: o dono sabe o que sai da máquina e só então entra
        ql.addWidget(lbl(textos.CLAUDE_NUVEM_TITULO, "rotulo"))
        self.cl_nuvem = lbl(textos.CLAUDE_NUVEM)
        ql.addWidget(self.cl_nuvem)
        self.cl_cuidado = lbl(textos.CLAUDE_NUVEM_CUIDADO, "acento")
        ql.addWidget(self.cl_cuidado)
        lay.addWidget(q)
        q, ql = quadro()
        self.cl_estado = lbl("", "acento")
        ql.addWidget(self.cl_estado)
        self.cl_explica = lbl(textos.CLAUDE_EXPLICA, "explica")
        ql.addWidget(self.cl_explica)
        linha = QHBoxLayout()
        self.b_claude = QPushButton(textos.CLAUDE_BOTAO)
        self.b_claude.clicked.connect(lambda: self._abrir(logica.acao_claude(self.s.gros), "claude"))
        linha.addWidget(self.b_claude)
        linha.addStretch()
        ql.addLayout(linha)
        lay.addWidget(q)
        lay.addWidget(lbl(textos.CLAUDE_PULAR, "nota"))
        lay.addStretch()
        return w

    def _pg_nivel(self):
        w, lay = self._pagina()
        itens = [(n, f"{n} · {textos.NIVEIS[n][0]}", textos.NIVEIS[n][2]) for n in (3, 2, 1, 0)]
        g, self.op_nivel = grupo_de_opcoes(itens, self.e.nivel, self._escolher_nivel, horizontal=True,
                                           etiquetas={3: "padrão"})
        lay.addWidget(g)

        self.risco, rl = quadro("risco", margem=16, espaco=6)
        colunas = QHBoxLayout()
        colunas.setSpacing(22)
        esq = QVBoxLayout()
        esq.setSpacing(5)
        esq.addWidget(lbl(textos.RISCO_TITULO, "rotulo"))
        for _, texto in textos.PISO:
            esq.addWidget(lbl("•  " + texto))
        esq.addWidget(lbl(textos.PISO_LIBERAR, "nota"))
        esq.addStretch()
        dir_ = QVBoxLayout()
        dir_.setSpacing(5)
        dir_.addWidget(lbl(textos.NAO_RESOLVE_TITULO, "rotulo"))
        for texto in textos.NAO_RESOLVE:
            dir_.addWidget(lbl("•  " + texto))
        dir_.addStretch()
        colunas.addLayout(esq, 1)
        colunas.addLayout(dir_, 1)
        self.nv_ligado = lbl(textos.NIVEL_LIGADO)
        rl.addWidget(self.nv_ligado)
        rl.addLayout(colunas)
        self.b_baixar = QPushButton(textos.NIVEL_BAIXAR)
        self.b_baixar.clicked.connect(self.baixar_nivel)
        linha = QHBoxLayout()
        linha.addWidget(lbl(textos.FREIO, "acento"), 1)
        linha.addWidget(self.b_baixar)
        rl.addLayout(linha)
        self.c_aceite = QCheckBox(textos.ACEITE)
        self.c_aceite.setStyleSheet("font-weight: 600;")
        self.c_aceite.setChecked(self.e.aceite_nivel3)
        self.c_aceite.toggled.connect(lambda on: (setattr(self.e, "aceite_nivel3", on), self._atualizar_botoes()))
        rl.addWidget(self.c_aceite)
        for o in self.op_nivel.values():
            o.setEnabled(self.s.dono)
        lay.addWidget(self.risco)
        self.nv_nota = lbl("", "nota")
        lay.addWidget(self.nv_nota)
        lay.addStretch()
        return w

    def _pg_remoto(self):
        w, lay = self._pagina()
        q, ql = quadro()
        ql.addWidget(lbl(textos.REMOTO_ROTULO, "rotulo"))
        ql.addWidget(lbl(textos.REMOTO_TEXTO, "explica"))
        self.c_remote = QCheckBox(textos.REMOTO_CAIXA)
        self.c_remote.setChecked(self.e.remote)
        self.c_remote.toggled.connect(lambda on: setattr(self.e, "remote", on))
        ql.addWidget(self.c_remote)
        self.rm_nota = lbl(textos.REMOTO_DICA, "nota")
        ql.addWidget(self.rm_nota)
        lay.addWidget(q)
        q, ql = quadro()
        ql.addWidget(lbl(textos.ROTINAS_ROTULO, "rotulo"))
        ql.addWidget(lbl(textos.ROTINAS_TEXTO, "explica"))
        self.c_rotinas = QCheckBox(textos.ROTINAS_CAIXA)
        self.c_rotinas.setChecked(self.e.rotinas)
        self.c_rotinas.toggled.connect(lambda on: setattr(self.e, "rotinas", on))
        ql.addWidget(self.c_rotinas)
        if not (self.s.rotinas_usuario or self.s.rotinas_sistema):
            ql.addWidget(lbl(textos.ROTINAS_NAO_INSTALADAS, "nota"))
        else:
            if self.s.rotinas_usuario:
                ql.addWidget(lbl(textos.ROTINAS_AVISOS, "nota"))
            if logica.rotinas_na_maquina(self.s) is None:
                ql.addWidget(lbl(textos.ROTINAS_MEIO_A_MEIO, "nota"))
            if self.s.rotinas_sistema:
                ql.addWidget(lbl(textos.ROTINAS_SENHA if self.s.pkexec else textos.ROTINAS_SEM_PKEXEC, "nota"))
        lay.addWidget(q)
        lay.addStretch()
        return w

    def _pg_ros(self):
        w, lay = self._pagina()
        q, ql = quadro()
        ql.addWidget(lbl(textos.ROS_DOMINIO, "rotulo"))
        ql.addWidget(lbl(textos.ROS_DOMINIO_TEXTO, "explica"))
        linha = QHBoxLayout()
        self.c_dominio = QSpinBox()
        self.c_dominio.setRange(0, 232)            # o mesmo limite do `gros ros domain`; o sorteio fica em 1..101
        self.c_dominio.setValue(self.e.ros_dominio)
        self.c_dominio.setMinimumWidth(110)
        # sem as setas: com a folha de estilo do GROS elas saem quebradas; digita-se, rola-se ou sorteia-se
        self.c_dominio.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.c_dominio.valueChanged.connect(lambda v: setattr(self.e, "ros_dominio", v))
        sortear = QPushButton(textos.ROS_SORTEAR)
        sortear.clicked.connect(lambda: self.c_dominio.setValue(logica.sortear_dominio()))
        linha.addWidget(self.c_dominio)
        linha.addWidget(sortear)
        linha.addStretch()
        ql.addLayout(linha)
        lay.addWidget(q)
        lay.addWidget(lbl(textos.ROS_ALCANCE, "rotulo"))
        g, self.op_alcance = grupo_de_opcoes(textos.ROS_ALCANCES, self.e.ros_alcance,
                                             lambda v: setattr(self.e, "ros_alcance", v), horizontal=True)
        lay.addWidget(g)
        lay.addWidget(lbl(textos.ROS_NOTA, "nota"))
        lay.addStretch()
        return w

    def _pg_backup(self):
        w, lay = self._pagina()
        g, self.op_backup = grupo_de_opcoes(textos.BACKUP_OPCOES, self.e.backup, self._escolher_backup)
        lay.addWidget(g)
        self.bk_extra = QWidget()
        bl = QHBoxLayout(self.bk_extra)
        bl.setContentsMargins(0, 0, 0, 0)
        self.b_pasta = QPushButton(textos.BACKUP_PASTA)
        self.b_pasta.clicked.connect(self._escolher_pasta)
        self.b_rclone = QPushButton(textos.BACKUP_RCLONE)
        self.b_rclone.clicked.connect(lambda: self._abrir(logica.acao_rclone(), "backup"))
        self.bk_rotulo = lbl("", "explica")
        bl.addWidget(self.b_pasta)
        bl.addWidget(self.b_rclone)
        bl.addWidget(self.bk_rotulo, 1)
        lay.addWidget(self.bk_extra)
        lay.addWidget(lbl(textos.BACKUP_NOTA, "nota"))
        lay.addStretch()
        return w

    def _pg_hardware(self):
        w, lay = self._pagina()
        colunas = QHBoxLayout()
        colunas.setSpacing(16)
        q, self.hw_doctor = quadro()
        self.hw_doctor.addWidget(lbl(textos.HW_DOCTOR, "rotulo"))
        self.hw_lista = QGridLayout()
        self.hw_lista.setHorizontalSpacing(10)
        self.hw_lista.setVerticalSpacing(3)
        self.hw_doctor.addLayout(self.hw_lista)
        self.hw_doctor.addStretch()
        colunas.addWidget(q, 3)
        q, self.hw_sug = quadro()
        self.hw_sug.addWidget(lbl(textos.HW_SUGESTOES, "rotulo"))
        colunas.addWidget(q, 2)
        lay.addLayout(colunas, 1)
        self._hw_pronto = False
        self._caixas_pacote: dict[str, QCheckBox] = {}
        return w

    def _pg_fim(self):
        w, self.fim_lay = self._pagina(rolar=True)
        self.fim_lay.addWidget(lbl(textos.FIM_TEXTO, "explica"))
        self.fim_lista = QGridLayout()
        self.fim_lista.setHorizontalSpacing(12)
        self.fim_lista.setVerticalSpacing(4)
        q, ql = quadro()
        ql.addLayout(self.fim_lista)
        self.fim_lay.addWidget(q)
        self.fim_grupo = lbl("", "acento")
        self.fim_lay.addWidget(self.fim_grupo)
        self.fim_lay.addWidget(lbl(textos.FIM_RODAPE, "nota"))
        self.fim_lay.addStretch()
        return w

    # -------------------------------------------------------------- reações
    def _escolher_tema(self, v):
        self.e.tema = v
        # prévia na hora; no automático, a cor que vale agora (a janela abriu com ela)
        aplicar_tema(self.app, v if v in ("escuro", "claro") else self.modo_tema)

    def seguir_tema(self, modo: str) -> None:
        """O Plasma trocou de tema com a janela aberta. Claro ou escuro escolhido aqui é prévia, e fica."""
        self.modo_tema = modo
        self._escolher_tema(self.e.tema)

    def _escolher_nivel(self, n):
        self.e.nivel = n
        if hasattr(self, "risco"):
            ligado = self.s.nivel == 3
            self.c_aceite.setVisible(n == 3 and not ligado and self.s.dono)
            self.nv_ligado.setVisible(ligado and self.s.dono)
            self.b_baixar.setVisible(ligado and self.s.dono)
            if self.chave == "nivel":
                self.subtitulo.setText(textos.NIVEL_LIGADO_SUB if ligado and self.s.dono else textos.PASSOS[3][3])
            self._atualizar_nota_nivel()
        self._atualizar_botoes()

    def baixar_nivel(self):
        """O clique que tira do 3: aplica na hora, sem senha, e fica na página para a pessoa ver que mudou."""
        if self._aplicando:
            return
        self.op_nivel[1].radio.setChecked(True)

        def depois(res):
            self._guardar("nivel", res)
            if any(r.estado == "falhou" for r in res):
                self._mostrar_falhas(res)
            else:
                self.pulados.discard("nivel")
                self._escolher_nivel(self.e.nivel)
                self._status(textos.NIVEL_BAIXOU, "positivo")
        self._executar(logica.acoes("nivel", self.e, self.s), depois)

    def _atualizar_nota_nivel(self):
        self.nv_nota.setText(logica.nota_nivel(self.e, self.s))

    def _escolher_backup(self, v):
        self.e.backup = v
        if hasattr(self, "bk_extra"):
            self._atualizar_backup()

    def _atualizar_backup(self):
        import shutil
        v = self.e.backup
        self.b_pasta.setVisible(v == "disco")
        self.b_rclone.setVisible(v == "nuvem")
        self.b_rclone.setEnabled(bool(shutil.which("rclone")))
        if v == "disco":
            self.bk_rotulo.setText(self.e.backup_destino or textos.BACKUP_SEM_PASTA)
        elif v == "nuvem" and not shutil.which("rclone"):
            self.bk_rotulo.setText(textos.BACKUP_SEM_RCLONE)
        else:
            self.bk_rotulo.setText("")
        self.bk_extra.setVisible(v != "depois")

    def _escolher_pasta(self):
        inicio = "/media" if os.path.isdir("/media") else os.path.expanduser("~")
        p = QFileDialog.getExistingDirectory(self, textos.BACKUP_PASTA_TITULO, inicio)
        if p:
            self.e.backup_destino = p
            self._atualizar_backup()

    def _conferir_logins(self):
        import shutil
        if self.indice == 2:
            if not shutil.which("gh"):
                self.gh_estado.setText(textos.GITHUB_SEM_GH)
                self.b_gh.setEnabled(False)
            else:
                self.gh_estado.setText(textos.GITHUB_JA if ambiente.gh_logado() else textos.GITHUB_EXPLICA)
        elif self.indice == 3:
            tem = shutil.which("claude") is not None
            self.b_claude.setEnabled(tem)
            self.cl_explica.setVisible(tem)
            if not tem:
                self.cl_estado.setText(textos.CLAUDE_SEM)
                self.cl_estado.setVisible(True)
            else:
                self.cl_estado.setText(textos.CLAUDE_JA if ambiente.claude_logado() else "")
                self.cl_estado.setVisible(ambiente.claude_logado())
        elif self.indice == 5:
            logado = ambiente.claude_logado()
            self.c_remote.setEnabled(self.s.dono and (logado or self.s.remote))
            if not self.s.dono:
                self.rm_nota.setText(textos.REMOTO_OUTRA_CONTA)
            elif self.s.remote:
                self.rm_nota.setText(("" if logado else textos.REMOTO_ESPERA) + textos.REMOTO_JA)
            else:
                self.rm_nota.setText(textos.REMOTO_DICA if logado else textos.REMOTO_SEM_LOGIN)

    def _abrir(self, acao: logica.Acao | None, passo: str):
        if acao is None:
            self._status("Nenhum terminal encontrado (Konsole). Rode o comando num terminal.", "negativo")
            return
        r = logica.executar(acao, **self.executar_kw)
        self.resultados.setdefault(passo, []).append(r)
        if r.estado == "aberto":
            self._status("Aberto no terminal. Termine lá e volte aqui.", "nota")
        else:
            self._status(r.mensagem, "negativo")

    # -------------------------------------------------------------- hardware
    def _carregar_hardware(self):
        if self._hw_pronto:
            return
        self._hw_pronto = True
        if self._doctor is None and self.em_fundo:
            self._status(textos.HW_RODANDO, "nota")
            fut = self._pool.submit(ambiente.rodar_doctor)

            def ver():
                if fut.done():
                    t.stop()
                    self._status("", "nota")
                    self._mostrar_hardware(fut.result())
            t = QTimer(self)
            t.timeout.connect(ver)
            t.start(80)
        else:
            self._mostrar_hardware(self._doctor if self._doctor is not None else ambiente.rodar_doctor())

    def _mostrar_hardware(self, linhas):
        cores = {"ok": ("✓", "positivo"), "aviso": ("!", "acento"), "falha": ("✗", "negativo"), "info": ("·", "nota")}
        if not linhas:
            self.hw_lista.addWidget(lbl(textos.HW_SEM_DOCTOR, "nota"), 0, 0, 1, 3)
        for i, (estado, titulo, detalhe) in enumerate(linhas or []):
            simbolo, nome = cores.get(estado, cores["info"])
            self.hw_lista.addWidget(lbl(simbolo, nome, quebra=False), i, 0)
            self.hw_lista.addWidget(lbl(titulo, "rotulo", quebra=False), i, 1)
            self.hw_lista.addWidget(lbl(detalhe, "explica"), i, 2)
        self.hw_lista.setColumnStretch(2, 1)
        sug = self._sugestoes if self._sugestoes is not None else ambiente.sugestoes(self.hw)
        if not sug:
            self.hw_sug.addWidget(lbl(textos.HW_NADA, "explica"))
        for s in sug:
            if s.pacote:
                c = QCheckBox(s.titulo)
                c.setChecked(True)
                c.setStyleSheet("font-weight: 600;")
                self._caixas_pacote[s.pacote] = c
                self.hw_sug.addWidget(c)
            else:
                self.hw_sug.addWidget(lbl(s.titulo, "rotulo"))
            d = lbl(s.motivo, "explica")
            d.setContentsMargins(26 if s.pacote else 0, 0, 0, 0)
            self.hw_sug.addWidget(d)
            if s.comando:
                b = QPushButton("Ver no terminal: " + " ".join(s.comando))
                b.clicked.connect(lambda _, s=s: self._abrir(logica.acao_comando_leitura("hardware", s.titulo, s.comando), "hardware"))
                linha = QHBoxLayout()
                linha.addWidget(b)
                linha.addStretch()
                self.hw_sug.addLayout(linha)
        if self._caixas_pacote:
            b = QPushButton(textos.HW_INSTALAR)
            b.clicked.connect(self._instalar_marcados)
            linha = QHBoxLayout()
            linha.addWidget(b)
            linha.addStretch()
            self.hw_sug.addSpacing(6)
            self.hw_sug.addLayout(linha)
        self.hw_sug.addStretch()

    def _instalar_marcados(self):
        pacotes = [p for p, c in self._caixas_pacote.items() if c.isChecked()]
        if pacotes:
            self._abrir(logica.acao_instalar(pacotes, self.s.gros), "hardware")

    # -------------------------------------------------------------- navegação
    @property
    def chave(self) -> str | None:
        return textos.CHAVES[self.indice - 1] if 1 <= self.indice <= 8 else None

    def ir(self, i: int):
        i = max(0, min(i, len(self.paginas) - 1))
        self.indice = i
        self._falhou = False
        self.pilha.setCurrentIndex(i)
        if i == 0:
            self.titulo.setText(textos.INTRO_TITULO)
            self.subtitulo.setText("")
        elif i == len(self.paginas) - 1:
            self.titulo.setText(textos.FIM_TITULO)
            self.subtitulo.setText("")
            self._preencher_fim()
        else:
            _, _, titulo, sub = textos.PASSOS[i - 1]
            self.titulo.setText(titulo)
            self.subtitulo.setText(sub)
        self.subtitulo.setVisible(bool(self.subtitulo.text()))
        for n, it in enumerate(self.itens_laterais, 1):
            estado = "atual" if n == i else ("feito" if n < i else "")
            if it.property("estado") != estado:
                it.setProperty("estado", estado)
                repolir(it)
        self._status("", "nota")
        if self.chave == "nivel":
            self._escolher_nivel(self.e.nivel)
        if self.chave == "backup":
            self._atualizar_backup()
        if self.chave == "hardware":
            self._carregar_hardware()
        if self.chave in ("git", "claude", "remoto"):
            self._conferir_logins()
            if not self.captura:
                self._vigia.start()
        else:
            self._vigia.stop()
        self._atualizar_botoes()

    def _atualizar_botoes(self):
        if not hasattr(self, "paginas") or self._aplicando:      # montando as páginas, ou com um pedido em andamento
            return
        fim = self.indice == len(self.paginas) - 1
        self.b_voltar.setVisible(0 < self.indice)
        self.b_pular.setVisible(self.chave is not None)
        self.b_tentar.setVisible(self._falhou)
        if self.indice == 0:
            self.b_avancar.setText(textos.COMECAR)
        elif fim:
            self.b_avancar.setText(textos.CONCLUIR)
        else:
            self.b_avancar.setText(textos.SEGUIR_ASSIM if self._falhou else textos.AVANCAR)
        pode, motivo = (True, "") if self.chave is None else logica.pode_avancar(self.chave, self.e, self.s)
        self.b_avancar.setEnabled(pode)
        if not pode:
            self._status(motivo, "acento")
        elif self.status.objectName() == "acento":
            self._status("", "nota")

    def _status(self, texto: str, nome: str = "nota"):
        self.status.setText(texto)
        if self.status.objectName() != nome:
            self.status.setObjectName(nome)
            repolir(self.status)

    def _ocupado(self, sim: bool):
        self._aplicando = sim
        self.pilha.setEnabled(not sim)       # trocar a escolha no meio religava o Avançar e enfileirava outro pedido
        for b in (self.b_voltar, self.b_pular, self.b_avancar, self.b_tentar):
            b.setEnabled(not sim)
        if sim:
            self._status(textos.APLICANDO, "nota")

    def pular(self):
        if self._aplicando:
            return
        if self.chave:
            self.pulados.add(self.chave)
            self.resultados.pop(self.chave, None)
        self.ir(self.indice + 1)

    def avancar(self, forcar_aplicar: bool = False):
        if self._aplicando:
            return
        if self.indice == len(self.paginas) - 1:
            self.concluir()
            return
        chave = self.chave
        if chave is None:
            self.ir(self.indice + 1)
            return
        if self._falhou and not forcar_aplicar:
            self.ir(self.indice + 1)
            return
        pode, motivo = logica.pode_avancar(chave, self.e, self.s)
        if not pode:
            self._status(motivo, "acento")
            return
        self.pulados.discard(chave)
        lista = logica.acoes(chave, self.e, self.s)
        if not lista:
            self.ir(self.indice + 1)
            return
        self._executar(lista, lambda res: self._depois_de_aplicar(chave, res))

    def _executar(self, lista, ao_terminar):
        if not self.em_fundo:
            ao_terminar(logica.executar_todas(lista, **self.executar_kw))
            return
        self._ocupado(True)
        fut = self._pool.submit(logica.executar_todas, lista, **self.executar_kw)

        def ver():
            if fut.done():
                t.stop()
                self._ocupado(False)
                ao_terminar(fut.result())
        t = QTimer(self)
        t.timeout.connect(ver)
        t.start(60)

    def _guardar(self, chave, res):
        """O resultado do passo, e a máquina relida."""
        abertos = [r for r in self.resultados.get(chave, []) if r.acao.tipo == "terminal"]
        self.resultados[chave] = abertos + res
        try:
            self.s = self._situacao()
        except Exception:  # noqa: BLE001 — reler o estado nunca derruba o assistente
            pass

    def _mostrar_falhas(self, res):
        self._falhou = True
        self._atualizar_botoes()
        self._status("; ".join(f"{r.acao.descricao}: {r.mensagem}" for r in res if r.estado == "falhou"), "negativo")

    def _depois_de_aplicar(self, chave, res):
        self._guardar(chave, res)
        if any(r.estado == "falhou" for r in res):
            self._mostrar_falhas(res)
            return
        self.ir(self.indice + 1)

    # -------------------------------------------------------------- fim
    def resumo(self) -> list[tuple[str, str, str]]:
        """[(passo, estado, texto)] — também é o que vai para a marca de 'feito'."""
        out = []
        for chave, curto, _, _ in textos.PASSOS:
            if chave in self.pulados:
                out.append((curto, "pulado", textos.ESTADOS["pulado"]))
                continue
            rs = self.resultados.get(chave, [])
            if not rs:
                out.append((curto, "nada", "sem mudança"))
            for r in rs:
                if r.estado == "pendente":
                    txt = f"{r.acao.descricao} — guardado; {r.mensagem or 'recurso ainda não construído'}"
                elif r.estado == "falhou":
                    txt = f"{r.acao.descricao} — {r.mensagem or textos.ESTADOS['falhou']}"
                else:
                    txt = r.acao.descricao
                out.append((curto, r.estado, txt))
        return out

    def _preencher_fim(self):
        while self.fim_lista.count():
            it = self.fim_lista.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        marcas = {"ok": ("✓", "positivo"), "aberto": ("↗", "acento"), "pendente": ("…", "acento"),
                  "falhou": ("✗", "negativo"), "pulado": ("–", "nota"), "nada": ("·", "nota")}
        anterior = None
        for i, (passo, estado, texto) in enumerate(self.resumo()):
            simbolo, nome = marcas.get(estado, ("·", "nota"))
            self.fim_lista.addWidget(lbl(passo if passo != anterior else "", "rotulo", quebra=False), i, 0)
            self.fim_lista.addWidget(lbl(simbolo, nome, quebra=False), i, 1)
            self.fim_lista.addWidget(lbl(texto + ("  (aberto no terminal)" if estado == "aberto" else ""), "explica"), i, 2)
            anterior = passo
        self.fim_lista.setColumnStretch(2, 1)
        todos = [r for rs in self.resultados.values() for r in rs]
        self.fim_grupo.setVisible(logica.grupo_adicionado(todos))
        self.fim_grupo.setText(textos.NIVEL_GRUPO.format(n=self.e.nivel))

    def concluir(self):
        linhas = [f"{p}: {estado}: {t}" for p, estado, t in self.resumo()]
        if not self.captura:
            try:
                logica.marcar_feito("concluído\n" + "\n".join(linhas))
            except OSError:
                pass
        self.concluido = True
        self.close()

    def closeEvent(self, ev):  # noqa: N802
        if self._aplicando:
            # o pkexec roda numa thread que o Python espera ao sair: fechar agora deixaria um processo sem janela,
            # preso ao pedido de senha por até 10 minutos, e o resultado da troca não apareceria em lugar nenhum
            self._status(textos.FECHAR_APLICANDO, "acento")
            ev.ignore()
            return
        if self.concluido or self.captura:
            ev.accept()
            return
        caixa = QMessageBox(self)
        caixa.setWindowTitle(textos.SAIR_TITULO)
        caixa.setText(textos.SAIR_TEXTO)
        sair = caixa.addButton(textos.SAIR_SIM, QMessageBox.ButtonRole.AcceptRole)
        nunca = caixa.addButton(textos.SAIR_NUNCA, QMessageBox.ButtonRole.DestructiveRole)
        caixa.addButton(textos.SAIR_NAO, QMessageBox.ButtonRole.RejectRole)
        caixa.exec()
        if caixa.clickedButton() in (nunca, sair):      # antes da marca de feito: quem não viu a tela fica sabendo do nível
            logica.avisar_nivel(self.s, self.executar_kw.get("rodar", subprocess.run))
        if caixa.clickedButton() is nunca:
            try:
                logica.marcar_feito("dispensado antes do fim")
            except OSError:
                pass
            ev.accept()
        elif caixa.clickedButton() is sair:
            ev.accept()
        else:
            ev.ignore()


# ------------------------------------------------------------------ sessão ao vivo

class AoVivo(QWidget):
    def __init__(self, app: QApplication, *, modo_tema: str | None = None, abrir=None, instalador: list[str] | None = None):
        super().__init__()
        self.app = app
        self.modo_tema = modo_tema or tema.modo_atual()
        self._abrir = abrir
        self.instalador = instalador if instalador is not None else ambiente.comando_instalador()
        self.setWindowTitle(textos.TITULO_JANELA)
        self.setWindowIcon(QIcon.fromTheme("start-here-kde"))
        self.resize(*TAMANHO_VIVO)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(36, 32, 36, 28)
        lay.setSpacing(12)
        marca = QHBoxLayout()
        marca.addWidget(Marca(40))
        marca.addWidget(lbl("ao vivo", "marcaTexto", quebra=False))
        marca.addStretch()
        lay.addLayout(marca)
        lay.addSpacing(8)
        lay.addWidget(lbl(textos.VIVO_TITULO, "titulo"))
        lay.addWidget(lbl(textos.VIVO_TEXTO))
        lay.addStretch()
        self.status = lbl(textos.VIVO_DICA, "nota")
        lay.addWidget(self.status)
        botoes = QHBoxLayout()
        botoes.addStretch()
        self.b_experimentar = QPushButton(textos.VIVO_EXPERIMENTAR)
        self.b_instalar = QPushButton(textos.VIVO_INSTALAR)
        self.b_instalar.setObjectName("primario")
        self.b_instalar.setDefault(True)
        self.b_instalar.setEnabled(bool(self.instalador))
        if not self.instalador:
            self.status.setText(textos.VIVO_SEM_INSTALADOR)
        botoes.addWidget(self.b_experimentar)
        botoes.addWidget(self.b_instalar)
        lay.addLayout(botoes)
        self.b_experimentar.clicked.connect(self.close)
        self.b_instalar.clicked.connect(self.instalar)
        self.b_instalar.setFocus()

    def seguir_tema(self, modo: str) -> None:
        self.modo_tema = modo
        aplicar_tema(self.app, modo)

    def instalar(self):
        a = logica.Acao("vivo", "instalador", self.instalador or [], tipo="terminal")
        kw = {"abrir": self._abrir} if self._abrir else {}
        r = logica.executar(a, **kw)
        if r.estado == "aberto":
            self.close()
        else:
            self.status.setText(r.mensagem)


# ------------------------------------------------------------------ capturas

def cortados(w: QWidget) -> list[str]:
    """Textos que não cabem no espaço que ganharam (a tela de riscos tem de ser lida inteira)."""
    return [r.text() for r in w.findChildren(QLabel)
            if r.isVisible() and r.wordWrap() and r.text() and r.height() < r.heightForWidth(r.width())]


def capturar(pasta: str | Path, temas=("escuro", "claro")) -> list[Path]:
    """Uma PNG por tela e por tema, sem executar nada (ações vão para um executor falso)."""
    from PyQt6.QtGui import QImage
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    salvos = []

    def salvar(w: QWidget, nome: str):
        w.show()
        for _ in range(3):
            app.processEvents()
        for t in cortados(w):
            print(f"CORTADO em {nome}: {t}")
        img = w.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        destino = pasta / f"{nome}.png"
        img.save(str(destino), "PNG", 9)
        salvos.append(destino)

    def falso_rodar(argv, **_):
        import subprocess
        return subprocess.CompletedProcess(argv, 0, "simulado\n", "")

    for modo in temas:
        aplicar_tema(app, modo)
        s = logica.Situacao(nivel=3, remote=True, ros={"ROS_DOMAIN_ID": "0", "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST"},
                            gros=ambiente.comando_gros(), tema="escuro",
                            # como na máquina instalada (rotinas ligadas): o passo 5 sai com os avisos que o dono vê
                            rotinas_usuario={"gros-agent-mensageiro.path": False},
                            rotinas_sistema={u: False for u in ambiente.ROTINAS_SISTEMA})
        e = logica.Escolhas(tema=modo, ros_dominio=42)
        j = Assistente(app, modo_tema=modo, escolhas=e, situacao=lambda s=s: s, em_fundo=False, captura=True,
                       executar_kw={"rodar": falso_rodar, "abrir": lambda *a, **k: None})
        nomes = ["00-inicio"] + [f"{i:02d}-{c}" for i, c in enumerate(textos.CHAVES, 1)] + ["09-fim"]
        for i, nome in enumerate(nomes):
            if nome == "09-fim":
                # resumo de EXEMPLO: cada ação planejada marcada como feita, sem executar nem gravar nada
                for c in textos.CHAVES:
                    j.resultados[c] = [logica.Resultado(a, "aberto" if a.tipo == "terminal" else "ok")
                                       for a in logica.acoes(c, j.e, j.s)]
                j.pulados = {"backup"}
            j.ir(i)
            aplicar_tema(app, modo)       # a prévia do passo 1 não pode vazar para o outro tema
            salvar(j, f"{nome}-{modo}")
        j.close()
        v = AoVivo(app, instalador=["true"])
        salvar(v, f"ao-vivo-{modo}")
        v.close()
    return salvos
