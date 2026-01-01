#!/usr/bin/env python3
"""Galeria automática: abre e fotografa as telas do GROS numa VM, nos dois temas (plano 6.8; ADR 0042).

    python lab/vbox/galeria.py --vm NOME --saida PASTA [--iso ARQ] [--temas escuro,claro] [--telas a,b] [--comparar]

NOME é uma VM já instalada pelo instalar-iso.py --manter. Para cada tema: tela de login, entra digitando a senha,
`gros theme`, e abre cada tela. O instalador só existe na sessão ao vivo: no fim a VM é desligada e uma segunda,
<NOME>-vivo, dá boot na ISO (padrão: a mais nova da edição em GROS_LAB/iso), sem instalar nada, e é apagada.

Em PASTA ficam <tela>-<tema>.png (menos de 300 KB cada), LEIA-ME.md (o que o Gustavo responde), telas.json (estado e
máscaras, lido pelo theme/comparar.py) e resultado.json. Sai 0 se todas as telas saíram; programa que só vem na
Full sai "não se aplica" na Lite. Com --comparar, também precisa bater com a galeria aprovada, se já houver uma.

Mexe na VM: relógio parado em 10:10, timers parados, dois pacotes de exemplo do GTK. Relógio, timers e tela de login
voltam no fim; para usar a VM em outro teste, volte o snapshot dela.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import importlib.util
import json
import shlex
import subprocess
import sys
import time
import zlib
from pathlib import Path
from typing import NamedTuple

import roteiro
from roteiro import SESSAO, Parou, Roteiro

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parents[1]
sys.path.insert(0, str(REPO / "theme"))
import comparar  # noqa: E402
import imagem  # noqa: E402


def _modulo(nome: str, arquivo: Path):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


instalar_iso = _modulo("instalar_iso", AQUI / "instalar-iso.py")
indice = _modulo("galeria_identidade", REPO / "theme" / "galeria.py")

APROVADAS = REPO / "docs" / "evidencias" / "galeria-vm"      # <edição>-AAAA-MM-DD/; só entra com o ok do Gustavo
RESOLUCAO = (1280, 800)                                       # a que o vmsvga dá sem Guest Additions
JANELA = (60, 30, 1160, 690)                                  # x, y, largura, altura: não encosta no painel
HORA = "2027-01-15 10:10:00"
TEMAS = {"escuro": "dark", "claro": "light"}
GUEST = "/tmp/gros-galeria"
UNIDADE = "gros-galeria-tela"
ERROS = (RuntimeError, ValueError, OSError, subprocess.SubprocessError)      # o que uma tela pode dar sem parar as outras

# [x, y, largura, altura]; negativo conta da direita ou de baixo. Medidas do relógio: capturas de VM de 23/11/2026.
RELOGIO = (-125, -56, 125, 56)


class Tela(NamedTuple):
    id: str
    titulo: str
    olhar: str
    como: str = "janela"            # janela | login | mesa | lancador | widget | bloqueio | instalador
    abrir: str = ""                 # programa, como o menu chama
    janela: str = ""                # expressão procurada em "classe|nome|título" da janela
    espera: float = 4               # segundos antes de começar a conferir se a tela parou de mudar
    mascaras: tuple = (RELOGIO,)
    digitar: str = ""               # digitado na janela depois de pronta
    pacote_full: str = ""           # vem na Full; na Lite a tela não se aplica
    centro: bool = False            # diálogo: fica do tamanho dele, no meio


def konsole(ident: str, nome: str, perfil: str, olhar: str, **k) -> Tela:
    return Tela(f"konsole-{ident}", f"Konsole — perfil {nome}", olhar, abrir=f"konsole --profile '{perfil}'",
                janela=r"^[^|]*konsole", digitar=f"clear; cat {GUEST}/cores.txt\n", **k)


TELAS = [
    Tela("login", "Tela de login (SDDM)", "Marca, campo de senha em foco, botão âmbar. No claro, a variante clara do "
         "tema do login (o padrão do GROS é a escura).", como="login", espera=8, mascaras=((510, 250, 260, 118),)),
    Tela("area-de-trabalho", "Área de trabalho", "Papel de parede, painel flutuante de 40 px, ícones do painel, widget do "
         "agente e relógio.", como="mesa", espera=6),
    Tela("lancador", "Lançador de aplicativos", "Marca no botão, favoritos do GROS, item escolhido em âmbar.",
         como="lancador", espera=4),
    Tela("dolphin", "Dolphin (arquivos)", "Pastas em âmbar, ícones por tipo, barra lateral.",
         abrir=f"dolphin --new-window {GUEST}/Exemplos", janela=r"^[^|]*dolphin"),
    konsole("padrao", "Padrão", "GROS", "As 16 cores do terminal legíveis no fundo, fonte JetBrains Mono."),
    konsole("ros", "ROS", "GROS ROS", "Prompt [ros:…] em âmbar.", espera=10),
    Tela("konsole-claude", "Konsole — perfil Claude", "Cores e aba do perfil. O texto é de exemplo: o Claude Code em si "
         "pede login.", abrir=f"konsole --profile 'GROS Claude' -e sh -c 'cat {GUEST}/cores.txt; sleep 1d'",
         janela=r"^[^|]*konsole"),
    konsole("embarcados", "Embarcados", "GROS Embarcados", "Cores e aba do perfil."),
    Tela("configuracoes", "Configurações do sistema", "Item escolhido, botões e texto secundário.",
         abrir="systemsettings kcm_colors", janela=r"systemsettings", espera=8),
    Tela("rviz", "RViz", "Fundo e grade da cena, painéis do Qt na cor do tema.", abrir="/usr/lib/gros/ros/bin/rviz2",
         janela=r"rviz", espera=20, mascaras=(RELOGIO, (60, 640, 1160, 80))),
    Tela("gazebo", "Gazebo", "Barra e painéis do Gazebo ao lado do resto do sistema.",
         abrir="/usr/lib/gros/ros/bin/gz sim shapes.sdf", janela=r"gz.sim|gazebo", espera=45,
         mascaras=(RELOGIO, (60, 640, 1160, 80))),
    Tela("vscode", "VS Code", "Tema do editor, realce do código, barra lateral.", abrir=f"code --new-window {GUEST}/exemplo.py",
         janela=r"^code|visual studio code", espera=25, pacote_full="code"),
    Tela("libreoffice", "LibreOffice Writer", "Ícones e barras legíveis, página branca nos dois temas.",
         abrir="libreoffice --writer --norestore --nologo", janela=r"libreoffice|soffice", espera=20,
         pacote_full="libreoffice-writer"),
    Tela("firefox", "Firefox", "Abas, barra de endereço e menu na cor do tema.",
         abrir=f"firefox --no-remote --profile {GUEST}/perfil-firefox file://{GUEST}/pagina.html", janela=r"firefox", espera=15),
    Tela("kate", "Kate", "Realce do código, linha atual, números de linha.", abrir=f"kate --new {GUEST}/exemplo.py",
         janela=r"^[^|]*kate", espera=6),
    Tela("gtk3", "Aplicativo GTK 3 (mostruário)", "Botões, abas e seleção parecidos com os do KDE. Não vem no GROS: é o "
         "mostruário do próprio GTK.", abrir="gtk3-widget-factory", janela=r"widget.?factory", espera=6),
    Tela("gtk4", "Aplicativo GTK 4 (mostruário)", "O mesmo, em GTK 4.", abrir="gtk4-widget-factory",
         janela=r"widget.?factory", espera=6),
    Tela("boas-vindas", "Boas-vindas", "Primeiro passo do assistente. As outras estão em docs/evidencias/boas-vindas.",
         abrir="gros-boas-vindas --instalado", janela=r"boas-vindas", espera=8, centro=True),
    Tela("widget-do-agente", "Widget do agente", "Aberto pelo painel: estado, nível, pendências e o botão de emergência.",
         como="widget", espera=8),
    Tela("aprovacao", "Diálogo de aprovação", "O pedido é falso (instalar o htop) e nada roda. O texto diz o que é, por "
         "que pergunta e como desfazer?",
         abrir=f"sh -c '/usr/lib/gros/agent/hooks/aprovacao-na-tela < {GUEST}/pedido.json > {GUEST}/decisao.json'",
         janela=r"kdialog|o Claude pede", centro=True),
    Tela("bloqueio", "Tela de bloqueio", "É a do Breeze com as cores do GROS.", como="bloqueio", espera=5,
         mascaras=((340, 60, 600, 260),)),
    Tela("instalador", "Instalador (sessão ao vivo)", "Só a primeira página; a barra lateral é escura nos dois temas.",
         como="instalador", janela=r"calamares|instalador", espera=10, centro=True),
]

CODIGO = '''"""Anda até a parede e para."""
import rclpy
from rclpy.node import Node

DISTANCIA_M = 0.45


class Parada(Node):
    def __init__(self) -> None:
        super().__init__("parada")
        self.perto = False      # vira True a menos de 45 cm

    def ao_ler(self, leitura) -> None:
        if min(leitura.ranges) < DISTANCIA_M and not self.perto:
            self.perto = True
            self.get_logger().warning(f"parede a {min(leitura.ranges):.2f} m")
'''
PAGINA = '''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="color-scheme" content="light dark">
<title>Página de exemplo</title><body style="font-family: sans-serif; margin: 3em; max-width: 40em">
<h1>Página de exemplo</h1><p>Texto comum com um <a href="#a">link</a>, um campo e um botão.</p>
<p><input value="campo de texto"> <button>Enviar</button> <label><input type="checkbox" checked> marcado</label></p></html>
'''
# perfil descartável: sem as telas de primeira vez da Mozilla. O tema do GROS entra pela configuração do sistema.
FIREFOX = "\n".join(f'user_pref("{k}", {v});' for k, v in {
    "browser.aboutwelcome.enabled": "false", "browser.shell.checkDefaultBrowser": "false",
    "browser.startup.homepage_override.mstone": '"ignore"', "datareporting.policy.dataSubmissionEnabled": "false",
    "termsofuse.bypassNotification": "true", "browser.sessionstore.resume_from_crash": "false",
    "app.normandy.enabled": "false"}.items()) + "\n"
PEDIDO = {"session_id": "galeria", "cwd": "/tmp", "permission_mode": "default", "hook_event_name": "PermissionRequest",
          "tool_name": "Bash", "tool_input": {"command": "sudo apt-get install -y htop", "description": "Instala o htop"}}


def cores() -> str:
    nomes = "preto vermelho verde amarelo azul magenta ciano branco".split()
    linhas = [f"\x1b[3{i}m{n:12s}\x1b[0m \x1b[1;9{i}m{n + ' forte':16s}\x1b[0m \x1b[4{i}m{'':10s}\x1b[0m \x1b[10{i}m{'':10s}\x1b[0m"
              for i, n in enumerate(nomes)]
    return "\n".join(["GROS: as 16 cores do terminal", "", *linhas, "", "Texto comum, \x1b[1mnegrito\x1b[0m, "
                      "\x1b[4msublinhado\x1b[0m, \x1b[7minvertido\x1b[0m: ação, coração, 0O 1lI", ""])


def arquivos_do_convidado() -> dict[str, str]:
    exemplos = {f"Exemplos/{n}": "" for n in ("mapa.pgm", "robo.urdf", "corrida.mcap", "relatorio.pdf", "notas.md",
                                             "sensor.csv", "foto.png", "firmware.ino", "Pacotes/leia.txt", "Mapas/leia.txt")}
    return {**exemplos, "convidado.py": (AQUI / "galeria_convidado.py").read_text(encoding="utf-8"), "cores.txt": cores(),
            "exemplo.py": CODIGO, "pagina.html": PAGINA, "perfil-firefox/user.js": FIREFOX,
            "pedido.json": json.dumps(PEDIDO, ensure_ascii=False)}


def par(res: tuple[int, str]) -> str:
    cod, saida = res
    if cod != 0:
        raise RuntimeError(saida[-400:] or f"saiu com código {cod}")
    return saida


class Galeria:
    """Uma VM ligada, com alguém na serial, tirando telas para a pasta de saída."""

    def __init__(self, r: Roteiro, saida: Path, senha: str):
        self.r, self.saida, self.senha = r, saida, senha
        self.mesa: imagem.Imagem | None = None         # a área de trabalho vazia do tema atual

    # ---- comandos na VM
    def root(self, comando: str, tempo: float = 120) -> tuple[int, str]:
        # -S: o sudo esquece a senha em 15 min e a galeria demora mais que isso
        return self.r.sh(f"echo {shlex.quote(self.senha)} | sudo -S -p '' sh -c {shlex.quote(comando)}", tempo)

    def sessao(self, comando: str, tempo: float = 120) -> tuple[int, str]:
        return self.r.sh(f"{SESSAO}; {comando}", tempo)

    def acertar_relogio(self) -> None:
        par(self.root(f"date -s '{HORA}'"))

    def mandar_arquivos(self) -> None:
        """Os arquivos de exemplo e o convidado.py, pela serial (a VM não enxerga pasta nenhuma do PC)."""
        dados = json.dumps(arquivos_do_convidado(), ensure_ascii=False).encode()
        texto, soma = base64.b64encode(zlib.compress(dados, 9)).decode(), hashlib.sha256(dados).hexdigest()
        abrir = ("import base64,hashlib,json,pathlib,sys,zlib; d=zlib.decompress(base64.b64decode(open(sys.argv[1]+'.b64').read())); "
                 "assert hashlib.sha256(d).hexdigest()==sys.argv[2]; "
                 "[(p.parent.mkdir(parents=True,exist_ok=True),p.write_text(t,encoding='utf-8')) for n,t in json.loads(d).items() "
                 "for p in [pathlib.Path(sys.argv[1],n)]]")
        for tentativa in (1, 2):
            par(self.r.sh(f"rm -rf {GUEST} {GUEST}.b64; mkdir -p {GUEST}"))
            for i in range(0, len(texto), 800):
                par(self.r.sh(f"printf %s '{texto[i:i + 800]}' >> {GUEST}.b64"))
            cod, saida = self.r.sh(f"python3 -c {shlex.quote(abrir)} {GUEST} {soma}")
            if cod == 0:
                return
        raise Parou(f"os arquivos de exemplo não chegaram inteiros na VM: {saida[-300:]}")

    def preparar(self) -> None:
        self.mandar_arquivos()
        # antes de mexer no relógio: o apt recusa índice com data do futuro
        cod, saida = self.root("command -v gtk3-widget-factory && command -v gtk4-widget-factory && "
                               "python3 -c 'import dbus, gi' || { apt-get update -qq; "
                               "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "
                               "gtk-3-examples gtk-4-examples python3-dbus python3-gi; }", 900)
        self.r.anotar("mostruários do GTK e python3-dbus na VM", cod == 0, saida, obrigatoria=False)
        self.root("timedatectl set-ntp false; systemctl stop '*.timer'")
        self.r.sh("systemctl --user stop '*.timer'; mkdir -p ~/.config/gros; touch ~/.config/gros/boas-vindas.feito; "
                  "kwriteconfig6 --file kscreenlockerrc --group Daemon --key Autolock false; "
                  "for k in DimDisplayWhenIdle TurnOffDisplayWhenIdle; do "
                  "kwriteconfig6 --file powerdevilrc --group AC --group Display --key $k false; done")
        self.acertar_relogio()

    def arrumar_a_volta(self) -> None:
        self.root("rm -f /usr/share/sddm/themes/gros/theme.conf.user; timedatectl set-ntp true; "
                  "systemctl start timers.target")
        self.r.sh("systemctl --user start timers.target; true")

    # ---- tirar
    def foto(self) -> imagem.Imagem:
        arq = self.r.pasta / "agora.png"
        if arq.exists():
            arq.unlink()                               # captura que falha não pode reaproveitar a anterior
        roteiro.vm("tela", self.r.nome, str(arq))
        img = imagem.ler(arq)
        if (img.w, img.h) != RESOLUCAO:
            raise RuntimeError(f"a tela da VM está em {img.w}x{img.h}, e a galeria é em {RESOLUCAO[0]}x{RESOLUCAO[1]}")
        return img

    def esperar_parar(self, tela: Tela, tempo: float = 90) -> imagem.Imagem:
        """Fotografa até duas fotos seguidas saírem iguais (fora das máscaras; cursor piscando não conta)."""
        self.acertar_relogio()
        time.sleep(tela.espera)
        antes, fim = self.foto(), time.time() + tempo
        while True:
            time.sleep(2)
            agora = self.foto()
            if comparar.comparar_imagens(antes, agora, tela.mascaras).pixels <= comparar.AREA:
                return agora
            if time.time() > fim:
                raise RuntimeError(f"a tela não parou de mudar em {tempo:.0f} s")
            antes = agora

    def conferir(self, tela: Tela, img: imagem.Imagem, em=None) -> None:
        """Foto da área de trabalho vazia ou de uma janela ainda em branco não vale como a tela pedida."""
        if self.mesa and tela.como not in ("login", "mesa"):
            passo, n = img.w * 3, 0
            for y in range(0, img.h, 8):               # uma linha em oito basta para saber se algo abriu
                a, b = self.mesa.rgb[y * passo:(y + 1) * passo], img.rgb[y * passo:(y + 1) * passo]
                n += 0 if a == b else sum(a[i:i + 3] != b[i:i + 3] for i in range(0, passo, 3))
            if n * 8 < img.w * img.h // 100:           # 1% da tela; o relógio inteiro não chega a isso
                raise RuntimeError("nada abriu: a tela é a área de trabalho vazia")
        if em:
            x0, y0, x1, y1 = comparar.retangulo([max(0, int(em[0])), max(0, int(em[1])) + 40, int(em[2]), int(em[3]) - 40],
                                                img.w, img.h)              # 40: sem a barra de título
            vistas = {img.rgb[i:i + 3] for y in range(y0, y1, 2)
                      for i in range((y * img.w + x0) * 3, (y * img.w + x1) * 3, 3)}
            if len(vistas) < 12:
                raise RuntimeError(f"a janela abriu mas não desenhou ({len(vistas)} cores dentro dela)")

    def guardar(self, tela: Tela, tema: str) -> None:
        nome = f"{tela.id}-{tema}.png"
        n = imagem.caber(self.r.pasta / "agora.png", self.saida / nome)
        self.r.linhas.append(f"\n![{tela.titulo}, {tema}]({(self.saida / nome).as_posix()})\n")
        self.r.marco(f"{nome} ({n // 1024} KB)")

    def achar_janela(self, tela: Tela, tempo: float = 120) -> list[float]:
        em = "" if tela.centro else f" --em {','.join(map(str, JANELA))}"
        cod, saida = self.sessao(f"python3 {GUEST}/convidado.py janela {shlex.quote(tela.janela)}{em} --tempo {tempo:.0f}",
                                 tempo + 60)
        if cod != 0:
            _, log = self.r.sh(f"journalctl --user -u {UNIDADE} -n 15 --no-pager -o cat", 60)
            raise RuntimeError(f"{saida[-300:]}\n{log[-600:]}")
        return json.loads(saida.splitlines()[-1])["em"]

    def abrir(self, comando: str) -> None:
        """Num serviço passageiro da sessão: fechar é parar o serviço, com tudo que o programa tiver aberto junto."""
        self.fechar()
        par(self.sessao(f"systemd-run --user --quiet --collect --unit {UNIDADE} --working-directory={GUEST} "
                        f"--property=TimeoutStopSec=10 -- {comando}"))

    def fechar(self) -> None:
        self.r.sh(f"systemctl --user stop {UNIDADE} 2>/dev/null; systemctl --user reset-failed {UNIDADE} 2>/dev/null; true", 60)

    def tirar(self, tela: Tela, tema: str) -> None:
        getattr(self, f"tela_{tela.como}")(tela, tema)

    # ---- um jeito por tipo de tela
    def tela_janela(self, tela: Tela, tema: str) -> None:
        try:
            self.abrir(tela.abrir)
            em = self.achar_janela(tela)
            if tela.digitar:
                self.esperar_parar(tela)
                self.r.digitar(tela.digitar)
            img = self.esperar_parar(tela)
            self.conferir(tela, img, em)
            self.guardar(tela, tema)
        finally:
            self.fechar()
        if tela.id == "aprovacao" and "allow" in self.r.sh(f"cat {GUEST}/decisao.json")[1]:
            raise RuntimeError("o diálogo de aprovação respondeu 'permitir' sem ninguém clicar")

    def tela_mesa(self, tela: Tela, tema: str) -> None:
        self.mesa = self.esperar_parar(tela)
        self.guardar(tela, tema)

    def tela_lancador(self, tela: Tela, tema: str) -> None:
        self.r.tecla("meta")
        try:
            self.conferir(tela, self.esperar_parar(tela))
            self.guardar(tela, tema)
        finally:
            self.r.tecla("esc")

    def tela_widget(self, tela: Tela, tema: str) -> None:
        par(self.sessao(f"python3 {GUEST}/convidado.py popup org.gros.agente"))
        try:
            self.conferir(tela, self.esperar_parar(tela))
            self.guardar(tela, tema)
        finally:
            self.r.tecla("esc")

    def tela_bloqueio(self, tela: Tela, tema: str) -> None:
        par(self.root("loginctl lock-sessions"))
        try:
            if not self.r.esperar_ate("pgrep -f '[k]screenlocker_greet' >/dev/null", 30, 2):
                raise RuntimeError("a tela não bloqueou")
            time.sleep(3)
            self.r.tecla("shift")                      # qualquer tecla mostra o campo da senha
            self.conferir(tela, self.esperar_parar(tela))
            self.guardar(tela, tema)
        finally:
            self.root("loginctl unlock-sessions")
            self.r.esperar_ate("! pgrep -f '[k]screenlocker_greet' >/dev/null", 30, 2)

    def tela_login(self, tela: Tela, tema: str) -> None:
        self.guardar(tela, tema)                       # a foto é a que o entrar() acabou de tirar

    def tela_instalador(self, tela: Tela, tema: str) -> None:
        self.sessao("(setsid kstart --application gros-instalar >/tmp/kstart.log 2>&1 &); true", 60)
        try:
            em = self.achar_janela(tela)
            self.conferir(tela, self.esperar_parar(tela), em)
            self.guardar(tela, tema)
        finally:
            self.root("pkill -x calamares; true")
            self.r.esperar_ate("! pgrep -x calamares >/dev/null", 30, 2)

    # ---- entrar e trocar de tema
    def ir_para_o_login(self, tema: str) -> None:
        plasma = "pgrep -u $(id -un) -x plasmashell >/dev/null"
        if self.r.sh(plasma)[0] == 0:
            self.sessao("qdbus6 org.kde.Shutdown /Shutdown org.kde.Shutdown.logout")
            if not self.r.esperar_ate(f"! {plasma}", 60, 3):
                self.r.marco("a sessão não saiu sozinha em 60 s; parando à força")
                self.r.sh("systemctl --user stop graphical-session.target plasma-workspace.target; pkill -x plasmashell; true")
        par(self.root(f"printf '[General]\\nvariante={tema}\\n' > /usr/share/sddm/themes/gros/theme.conf.user; "
                      "systemctl restart sddm"))
        if not self.r.esperar_ate("pgrep -f '[s]ddm-greeter' >/dev/null", 120, 3):
            raise Parou("a tela de login não apareceu")

    def entrar(self) -> None:
        self.r.digitar(self.senha)
        self.r.tecla("enter")
        if not self.r.esperar_plasma(instalar_iso.USUARIO, 300):
            raise Parou("o login pela tela não chegou na área de trabalho")
        time.sleep(25)

    def aplicar_tema(self, tema: str) -> None:
        cod, saida = self.sessao(f"gros theme {TEMAS[tema]} && "
                                 "{ plasma-apply-wallpaperimage /usr/share/wallpapers/GROS; true; }")
        if cod != 0:
            raise Parou(f"gros theme {TEMAS[tema]} falhou: {saida[-300:]}")
        time.sleep(8)


class Rodada:
    """As telas pedidas e o que aconteceu com cada uma."""

    def __init__(self, telas: list[Tela], temas: list[str]):
        self.itens = {(t.id, tema): {"arquivo": f"{t.id}-{tema}.png", "tela": t.id, "tema": tema, "estado": "falhou",
                                     "motivo": "a galeria parou antes desta tela", "mascaras": [list(m) for m in t.mascaras]}
                      for tema in temas for t in telas}

    def marcar(self, tela: Tela, tema: str, estado: str, motivo: str = "") -> None:
        self.itens[tela.id, tema].update(estado=estado, motivo=motivo)

    def tentar(self, g: Galeria, tela: Tela, tema: str) -> None:
        try:
            g.tirar(tela, tema)
            self.marcar(tela, tema, "ok")
        except Parou:
            raise
        except ERROS as e:
            self.marcar(tela, tema, "falhou", str(e).strip()[-900:])
            g.r.marco(f"{tela.id}-{tema}: FALHOU: {str(e).strip()[:300]}")
            g.r.captura(f"falhou-{tela.id}-{tema}")
            (g.saida / f"{tela.id}-{tema}.png").unlink(missing_ok=True)

    def com(self, estado: str) -> list[dict]:
        return [i for i in self.itens.values() if i["estado"] == estado]


def ligar_e_entrar(r: Roteiro) -> None:
    if roteiro.vm("estado", r.nome).stdout.strip() == "running":
        if r.sh("true", 30)[0] == 0:
            return
        roteiro.vm("desligar", r.nome, "--forcar", checar=False)
        time.sleep(3)
    r.girar_serial()
    roteiro.vm("ligar", r.nome)
    r.entrar_pela_serial(instalar_iso.USUARIO, instalar_iso.SENHA, 420)


def edicao_da_vm(r: Roteiro) -> str:
    return "full" if r.sh("dpkg-query -W -f='${Status}\\n' gros-full 2>/dev/null | grep -q 'ok installed'")[0] == 0 else "lite"


def telas_do_instalado(r: Roteiro, rodada: Rodada, telas: list[Tela], temas: list[str], saida: Path, edicao: str) -> None:
    g = Galeria(r, saida, instalar_iso.SENHA)
    g.preparar()
    try:
        for tema in temas:
            r.marco(f"tema {tema}")
            g.mesa = None
            g.ir_para_o_login(tema)
            login = next((t for t in telas if t.como == "login"), None)
            try:
                g.esperar_parar(login or TELAS[0])
            except ERROS as e:
                r.marco(f"tela de login: {e}")
                if login:
                    rodada.marcar(login, tema, "falhou", str(e))
            else:
                if login:
                    rodada.tentar(g, login, tema)
            g.entrar()
            g.aplicar_tema(tema)
            g.mesa = g.esperar_parar(next(t for t in TELAS if t.como == "mesa"))
            for t in telas:
                if t.como == "login":
                    continue
                if t.pacote_full and edicao == "lite" and r.sh(f"dpkg -s {t.pacote_full} >/dev/null 2>&1")[0] != 0:
                    rodada.marcar(t, tema, "nao_se_aplica", f"{t.pacote_full} só vem na edição Full")
                    continue
                rodada.tentar(g, t, tema)
    finally:
        g.fechar()
        g.arrumar_a_volta()


def telas_ao_vivo(vm: str, iso: Path, rodada: Rodada, telas: list[Tela], temas: list[str], saida: Path) -> Roteiro:
    r = Roteiro(f"Galeria na sessão ao vivo — {iso.name}", f"{vm}-vivo")
    try:
        roteiro.criar_vm(r, iso, argparse.Namespace(perfil="a-normal", firmware="uefi", secureboot=False, ram=4096, cpus=2))
        r.boot_ao_vivo()
        if not r.esperar_plasma("gros"):
            raise Parou("a área de trabalho ao vivo não subiu")
        time.sleep(30)
        r.sh("pkill -f '[g]ros-boas-vindas'; true")
        g = Galeria(r, saida, "")
        g.mandar_arquivos()
        g.root("timedatectl set-ntp false")
        for tema in temas:
            g.aplicar_tema(tema)
            g.mesa = g.esperar_parar(next(t for t in TELAS if t.como == "mesa"))
            for t in telas:
                rodada.tentar(g, t, tema)
    finally:
        r.captura("final")
        r.ok = all(rodada.itens[t.id, tema]["estado"] == "ok" for t in telas for tema in temas)
        r.relatorio()
        roteiro.vm("destruir", r.nome, checar=False)
    return r


def iso_mais_nova(edicao: str) -> Path | None:
    isos = sorted((roteiro.LAB / "iso").glob(f"gros-{edicao}-*.iso"), key=lambda p: p.stat().st_mtime)
    return isos[-1] if isos else None


def aprovada(edicao: str) -> Path | None:
    pastas = sorted(APROVADAS.glob(f"{edicao}-????-??-??"))
    return pastas[-1] if pastas else None


def escrever_indice(saida: Path, rodada: Rodada, telas: list[Tela], temas: list[str], cabecalho: str) -> None:
    linhas = ["# Galeria do GROS rodando em VM — para aprovar", "", cabecalho, "", indice.RESPONDA]
    for tema in temas:
        linhas += ["", f"## Tema {tema}", "", *indice.CABECALHO]
        for t in telas:
            i = rodada.itens[t.id, tema]
            if i["estado"] == "ok":
                linhas.append(indice.linha(i["arquivo"], t.titulo, "captura", t.olhar))
        for estado, frase in (("falhou", "Não saíram"), ("nao_se_aplica", "Não se aplicam a esta edição")):
            itens = [i for i in rodada.com(estado) if i["tema"] == tema]
            if itens:
                linhas += ["", f"**{frase}:**", "", *(f"- {i['tela']}: {' '.join(i['motivo'].split())[:300]}" for i in itens)]
        linhas += ["", f"### As telas do tema {tema}", ""]
        linhas += [f"**{t.titulo}**\n\n![{t.titulo}, {tema}]({rodada.itens[t.id, tema]['arquivo']})\n" for t in telas
                   if rodada.itens[t.id, tema]["estado"] == "ok"]
    (saida / "LEIA-ME.md").write_text("\n".join(linhas).rstrip() + "\n", encoding="utf-8", newline="\n")


def main(argv=None) -> int:
    ids = [t.id for t in TELAS]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM gros-lab-* já instalada")
    ap.add_argument("--saida", required=True, type=Path)
    ap.add_argument("--iso", type=Path, help="ISO para a tela do instalador (padrão: a mais nova da edição)")
    ap.add_argument("--temas", default=",".join(TEMAS))
    ap.add_argument("--telas", default=",".join(ids), help="só estas: " + ", ".join(ids))
    ap.add_argument("--comparar", action="store_true", help="reprova também se mudou em relação à galeria aprovada")
    a = ap.parse_args(argv)
    temas, pedidas = a.temas.split(","), a.telas.split(",")
    if errado := [x for x in temas if x not in TEMAS] + [x for x in pedidas if x not in ids]:
        ap.error("não conheço: " + ", ".join(errado))
    saida = a.saida.resolve()
    if saida == APROVADAS or APROVADAS in saida.parents:
        ap.error("a pasta das galerias aprovadas só muda com o ok do Gustavo (ADR 0042): escolha outra --saida")
    saida.mkdir(parents=True, exist_ok=True)
    telas = [t for t in TELAS if t.id in pedidas]
    rodada = Rodada(telas, temas)
    for i in rodada.itens.values():
        (saida / i["arquivo"]).unlink(missing_ok=True)      # foto de outra rodada não pode passar por desta

    inicio, falhas = dt.datetime.now().astimezone(), []
    r = Roteiro(f"Galeria em VM — {a.vm}", a.vm)
    relatorios, edicao, iso = [r.pasta / "relatorio.md"], None, a.iso
    try:
        ligar_e_entrar(r)
        edicao = edicao_da_vm(r)
        iso = a.iso or iso_mais_nova(edicao)
        no_disco = [t for t in telas if t.como != "instalador"]
        ao_vivo = [t for t in telas if t.como == "instalador"]
        if no_disco:
            telas_do_instalado(r, rodada, no_disco, temas, saida, edicao)
        if ao_vivo:
            if not iso or not iso.exists():
                raise Parou(f"sem ISO da edição {edicao} para a tela do instalador (use --iso)")
            # uma VM por vez (a RAM do PC não dá para as duas). O botão de desligar abriria a tela de sair do Plasma
            r.sh(f"echo {shlex.quote(instalar_iso.SENHA)} | sudo -S -p '' systemctl --no-block poweroff", 30)
            roteiro.vm("desligar", r.nome)
            relatorios.append(telas_ao_vivo(a.vm, iso.resolve(), rodada, ao_vivo, temas, saida).pasta / "relatorio.md")
    except (Parou, *ERROS) as e:
        falhas.append(str(e).strip()[-600:])
        r.marco(f"interrompido: {e}")

    ruins, fora = rodada.com("falhou"), rodada.com("nao_se_aplica")
    if ruins:
        falhas.append("não saíram: " + ", ".join(i["arquivo"] for i in ruins))
    versao = indice.gerar.ler_tokens(REPO / "distro.conf")["distro"]["versao"]
    (saida / "telas.json").write_text(json.dumps({"edicao": edicao, "resolucao": RESOLUCAO, "versao": versao,
                                                  "telas": list(rodada.itens.values())}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    base = aprovada(edicao) if edicao else None
    linhas = []
    if base:
        nomes = {i["arquivo"] for i in rodada.itens.values()}
        linhas = [x for x in comparar.comparar_pastas(base, saida, saida / "diferencas") if x["arquivo"] in nomes]
    mudaram = [x["arquivo"] for x in comparar.reprovadas(linhas)]
    if mudaram:
        print(f"diferente da aprovada ({base.name}): " + ", ".join(mudaram))
        if a.comparar:
            falhas.append(f"mudaram desde a aprovada ({base.name}): " + ", ".join(mudaram))
    elif a.comparar and not base:
        print("sem galeria aprovada: nada foi comparado")
    fim = dt.datetime.now().astimezone()
    escrever_indice(saida, rodada, telas, temas, f"Tirada por `lab/vbox/galeria.py` em {fim:%d/%m/%Y}, VM `{a.vm}`, "
                    f"edição {edicao or '?'}, versão {versao}, instalador da ISO `{iso.name if iso else '?'}`.")
    r.ok = not falhas
    for i in rodada.itens.values():
        r.anotar(i["arquivo"], i["estado"] == "ok", i["motivo"], obrigatoria=i["estado"] != "nao_se_aplica")
    r.relatorio()
    (saida / "resultado.json").write_text(json.dumps({
        "caso": "galeria", "passou": not falhas, "inicio": inicio.isoformat(timespec="seconds"),
        "fim": fim.isoformat(timespec="seconds"), "vm": a.vm, "iso": iso.name if iso else None,
        "numeros": {"telas": len(rodada.itens), "sairam": len(rodada.com("ok")), "nao_se_aplica": len(fora),
                    "falharam": len(ruins), "comparadas": len(linhas), "mudaram": len(mudaram)},
        "evidencias": [str(p) for p in (saida / "LEIA-ME.md", saida / "telas.json", *relatorios)]
        + [str(saida / i["arquivo"]) for i in rodada.com("ok")] + [x["diferenca"] for x in linhas if x["diferenca"]],
        "falha": "; ".join(falhas) or None}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
