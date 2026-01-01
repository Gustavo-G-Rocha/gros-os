"""Sessão Plasma do GROS: o que o SDDM pré-escolhe no primeiro login, quem fica com o Meta+R (ADR 0010) e o Meta+T, a
falta de RAM, o KRunner, o Discover e a pergunta do SSH (ADR 0040; com o Plasma de verdade: tests/sessao-maquina.sh).

Contratos entre pacotes e programas do Plasma 6.6 que só quebram juntos:
  - SDDM 0.21: lê as sessões em ordem alfabética e, sem "[Last] Session" no state.conf, pré-escolhe a
    primeira, que seria a "GROS Sim" (gros-sim.desktop < plasma.desktop). O postinst do gros-desktop semeia
    o state.conf com o caminho ABSOLUTO da sessão Plasma (o SDDM compara o caminho inteiro).
  - kglobalacceld 6.6: abre o kglobalshortcutsrc com KConfig::SimpleConfig (só o do usuário vale); o
    arquivo do GROS vai no /etc/skel para todo usuário novo já nascer com o Meta+R tirado do Spectacle.
"""
import configparser
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
DESKTOP = RAIZ / "packages" / "gros-desktop"
POSTINST = DESKTOP / "postinst"
PLASMA = "/usr/share/wayland-sessions/plasma.desktop"

so_linux = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="precisa de sh (Linux)")


def _rodar_postinst(raiz: Path, *args: str, tmp_path: Path):
    """Roda o postinst de verdade com DPKG_ROOT apontando para uma raiz falsa, e um systemctl falso
    (a parte de desligar serviços na primeira instalação não pode mexer na máquina do teste)."""
    bin_ = tmp_path / "bin-falso"
    bin_.mkdir(exist_ok=True)
    s = bin_ / "systemctl"
    s.write_text("#!/bin/sh\nexit 1\n")
    s.chmod(0o755)
    env = dict(os.environ, DPKG_ROOT=str(raiz), PATH=f"{bin_}:{os.environ['PATH']}")
    return subprocess.run(["sh", str(POSTINST), *args], env=env, capture_output=True, text=True, timeout=30)


def _raiz_com_sessoes(tmp_path: Path) -> Path:
    raiz = tmp_path / "raiz"
    ws = raiz / "usr/share/wayland-sessions"
    ws.mkdir(parents=True)
    (ws / "plasma.desktop").write_text("[Desktop Entry]\nName=Plasma (Wayland)\nExec=startplasma-wayland\n")
    shutil.copy(DESKTOP / "raiz/usr/share/wayland-sessions/gros-sim.desktop", ws / "gros-sim.desktop")
    (raiz / "var/lib/sddm").mkdir(parents=True)
    return raiz


def _indice_pre_escolhido(raiz: Path) -> tuple[list[str], int]:
    """O que o SessionModel do SDDM 0.21 faz: QDir.entryList() (nome, sem caixa) e lastIndex = posição
    da sessão cujo caminho absoluto é igual ao [Last] Session do state.conf; se nenhuma casar, 0."""
    pasta = raiz / "usr/share/wayland-sessions"
    sessoes = sorted((p.name for p in pasta.glob("*.desktop")), key=str.lower)
    estado = raiz / "var/lib/sddm/state.conf"
    ultima = ""
    if estado.exists():
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(estado, encoding="utf-8")
        ultima = cp.get("Last", "Session", fallback="")
    for i, nome in enumerate(sessoes):
        if f"/usr/share/wayland-sessions/{nome}" == ultima:
            return sessoes, i
    return sessoes, 0


@so_linux
def test_sem_estado_o_sddm_escolheria_a_gros_sim(tmp_path):
    """O defeito que o postinst conserta: sem estado, o índice 0 é a GROS Sim."""
    raiz = _raiz_com_sessoes(tmp_path)
    sessoes, i = _indice_pre_escolhido(raiz)
    assert sessoes == ["gros-sim.desktop", "plasma.desktop"] and sessoes[i] == "gros-sim.desktop"


@so_linux
@pytest.mark.parametrize("versao_antiga", ["", "0.0.9"])          # primeira instalação e atualização
def test_postinst_semeia_plasma_como_sessao_padrao(tmp_path, versao_antiga):
    raiz = _raiz_com_sessoes(tmp_path)
    r = _rodar_postinst(raiz, "configure", versao_antiga, tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    estado = raiz / "var/lib/sddm/state.conf"
    assert estado.read_text() == f"[Last]\nSession={PLASMA}\n"
    assert oct(estado.stat().st_mode & 0o777) == "0o644"          # o greeter (usuário sddm) precisa ler
    sessoes, i = _indice_pre_escolhido(raiz)
    assert sessoes[i] == "plasma.desktop"


@so_linux
def test_postinst_nao_desfaz_a_escolha_de_quem_ja_entrou(tmp_path):
    raiz = _raiz_com_sessoes(tmp_path)
    estado = raiz / "var/lib/sddm/state.conf"
    escolha = "[Last]\nSession=/usr/share/wayland-sessions/gros-sim.desktop\nUser=gustavo\n"
    estado.write_text(escolha)
    r = _rodar_postinst(raiz, "configure", "0.0.9", tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    assert estado.read_text() == escolha
    sessoes, i = _indice_pre_escolhido(raiz)
    assert sessoes[i] == "gros-sim.desktop"


@so_linux
def test_postinst_sem_sessao_plasma_nao_inventa_estado(tmp_path):
    raiz = _raiz_com_sessoes(tmp_path)
    (raiz / "usr/share/wayland-sessions/plasma.desktop").unlink()
    r = _rodar_postinst(raiz, "configure", "", tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    assert not (raiz / "var/lib/sddm/state.conf").exists()


def test_sessao_plasma_wayland_e_dependencia():
    """A sessão semeada vem do plasma-session-wayland (no 26.04 o plasma-workspace só a recomenda)."""
    control = (DESKTOP / "control").read_text(encoding="utf-8")
    deps = [d.strip() for d in control.split("Depends:", 1)[1].split("Conflicts:", 1)[0].replace("\n", " ").split(",")]
    assert "plasma-session-wayland" in deps
    assert f"SESSAO_PADRAO={PLASMA}" in POSTINST.read_text(encoding="utf-8")
    # o estado não pode ser arquivo do pacote: o SDDM reescreve a cada login
    assert not (DESKTOP / "raiz/var/lib/sddm").exists()


# ---------------------------------------------------------------- Meta+R

def _kglobal(caminho: Path) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, strict=True, delimiters=("=",))
    cp.optionxform = str
    cp.read(caminho, encoding="utf-8")
    return cp


def test_meta_r_vai_no_skel_e_nao_no_xdg():
    skel = DESKTOP / "raiz/etc/skel/.config/kglobalshortcutsrc"
    assert skel.exists()
    # o kglobalacceld 6.6 não lê o /etc/xdg (SimpleConfig): um arquivo lá daria falsa sensação de conserto
    assert not (DESKTOP / "raiz/etc/xdg/kglobalshortcutsrc").exists()
    cp = _kglobal(skel)
    teclas = cp["services][org.kde.spectacle.desktop"]["RecordRegion"].split("\t")
    assert teclas == ["Meta+Shift+R"]                                  # só o 1º atalho do Spectacle fica
    assert cp["services][gros-modo-ros.desktop"]["_launch"] == "Meta+R"
    modo = configparser.ConfigParser(interpolation=None)
    modo.optionxform = str
    modo.read(DESKTOP / "raiz/usr/share/applications/gros-modo-ros.desktop", encoding="utf-8")
    assert modo["Desktop Entry"]["X-KDE-Shortcuts"] == "Meta+R"


def test_lintian_aceita_o_skel_de_proposito():
    ignorar = (RAIZ / "tests/lintian-ignorar.txt").read_text(encoding="utf-8").split()
    assert "package-contains-file-in-etc-skel" in ignorar


# ---------------------------------------------------------------- Meta+T (ADR 0040)

def test_meta_t_abre_o_konsole_e_sai_do_editor_de_ladrilhos():
    cp = _kglobal(DESKTOP / "raiz/etc/skel/.config/kglobalshortcutsrc")
    assert "Meta+T" in cp["services][org.kde.konsole.desktop"]["_launch"].split("\\t")
    assert cp["kwin"]["Edit Tiles"].split(",")[:2] == ["none", "Meta+T"]       # atalho em uso, padrão do KWin


# ---------------------------------------------------------------- falta de RAM (ADR 0040)

UNIDADES = DESKTOP / "raiz/usr/lib/systemd"


def _unidade(caminho: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cp.optionxform = str
    assert cp.read(UNIDADES / caminho, encoding="utf-8"), caminho
    return cp


def _lista(campo: str) -> set[str]:
    texto = (DESKTOP / "control").read_text(encoding="utf-8").split(f"\n{campo}:", 1)[1]
    linhas = texto.split("\n")
    corpo = [linhas[0]]
    for l in linhas[1:]:
        if not l.startswith(" "):
            break
        corpo.append(l)
    return {d.split("(")[0].strip() for d in ",".join(corpo).split(",") if d.strip()}


def test_oomd_vigia_os_programas_e_nunca_a_sessao():
    assert "systemd-oomd" in _lista("Depends")
    for fatia in ("app", "background"):
        s = _unidade(f"user/{fatia}.slice.d/10-gros-memoria.conf")["Slice"]
        assert s["ManagedOOMSwap"] == s["ManagedOOMMemoryPressure"] == "kill"
    # o Ubuntu manda vigiar a sessão inteira (10-oomd-user-service-defaults.conf): o nosso tem de vir depois e desligar
    assert _unidade("system/user@.service.d/20-gros-memoria.conf")["Service"]["ManagedOOMMemoryPressure"] == "auto"
    assert not (UNIDADES / "user/session.slice.d").exists()
    plasma = _unidade("user/plasma-.service.d/10-gros-memoria.conf")["Service"]
    assert plasma["ManagedOOMPreference"] == "omit" and plasma["OOMPolicy"] == "continue"
    assert int(plasma["OOMScoreAdjust"]) < 200                                 # 200 é o dos programas


def test_limite_do_swap_vem_antes_do_padrao():
    assert 0 < int(_unidade("oomd.conf.d/20-gros.conf")["OOM"]["SwapUsedLimit"].rstrip("%")) < 90


# ---------------------------------------------------------------- KRunner, KWin e Discover (ADR 0040)

# nomes tirados dos pacotes do 26.04 (plasma-workspace, plasma-desktop, powerdevil, plasma-runners-addons,
# plasma-browser-integration, kwin-common; Plasma 6.6.7); o tests/sessao-maquina.sh confere contra os instalados
KRUNNER_LIGADOS = {"calculator", "unitconverter", "krunner_services", "krunner_systemsettings", "krunner_placesrunner", "locations",
                   "krunner_recentdocuments", "krunner_shell", "krunner_sessions", "krunner_powerdevil", "kwin-runner-windows"}
KRUNNER_DESLIGADOS = {"baloosearch", "browserhistory", "browsertabs", "helprunner", "krunner_appstream", "krunner_bookmarksrunner",
                      "krunner_charrunner", "krunner_colors", "krunner_dictionary", "krunner_katesessions", "krunner_keys",
                      "krunner_kill", "krunner_konsoleprofiles", "krunner_kwin", "krunner_plasma-desktop",
                      "krunner_spellcheck", "krunner_webshortcuts", "org.kde.datetime"}


def _xdg(nome: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cp.optionxform = str
    cp.read(DESKTOP / "raiz/etc/xdg" / nome, encoding="utf-8")
    return cp


def test_krunner_so_com_o_util():
    chaves = dict(_xdg("krunnerrc")["Plugins"])
    assert set(chaves.values()) == {"false"}                                   # só o que sai: plugin novo segue ligado
    desligados = {k.removesuffix("Enabled") for k in chaves}
    assert desligados == KRUNNER_DESLIGADOS
    assert not desligados & KRUNNER_LIGADOS
    assert not any("claude" in d for d in desligados)                          # o "claude:" do gros-agent (k30)


def test_kwinrc_sem_chave_morta():
    texto = (DESKTOP / "raiz/etc/xdg/kwinrc").read_text(encoding="utf-8")
    assert "LatencyPolicy" not in texto and "contrastEnabled" not in texto      # sumiram no KWin 6.6


def test_discover_com_flatpak_sem_snap_e_sem_notificador():
    assert {"plasma-discover", "plasma-discover-backend-flatpak"} <= _lista("Depends")
    # são Recommends do plasma-discover: sem o Conflicts o apt os traria junto
    assert {"plasma-discover-notifier", "plasma-discover-backend-snap"} <= _lista("Conflicts")


def _dpkg_divert_falso(tmp_path: Path) -> dict:
    """Um dpkg-divert que faz só o que os scripts usam (--add/--remove com --rename), dentro da raiz falsa."""
    bin_ = tmp_path / "bin-divert"
    bin_.mkdir(exist_ok=True)
    (bin_ / "dpkg-divert").write_text("""#!/bin/sh
[ "$1 $2" = "--package gros-desktop" ] || exit 9; shift 2
acao=$1; [ "$2 $3" = "--rename --divert" ] || exit 9
para=$4; de=$5
case $acao in
    --add)    [ ! -e "$RAIZ$de" ] || mv "$RAIZ$de" "$RAIZ$para" ;;
    --remove) [ ! -e "$RAIZ$para" ] || mv "$RAIZ$para" "$RAIZ$de" ;;
    *) exit 9 ;;
esac
""")
    (bin_ / "dpkg-divert").chmod(0o755)
    return dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", RAIZ=str(tmp_path / "raiz"))


@so_linux
def test_gancho_do_packagekit_sai_na_instalacao_e_volta_na_remocao(tmp_path):
    env = _dpkg_divert_falso(tmp_path)
    pasta = tmp_path / "raiz/etc/apt/apt.conf.d"
    pasta.mkdir(parents=True)
    (pasta / "20packagekit").write_text("gancho")

    def roda(script, *args):
        subprocess.run(["sh", str(DESKTOP / script), *args], env=env, check=True, timeout=30)
    roda("preinst", "install")
    assert [p.name for p in pasta.iterdir()] == ["20packagekit.disabled"]       # terminação que o apt pula calado
    roda("preinst", "upgrade", "0.1.0")                                         # atualizar não desfaz nem quebra
    roda("postrm", "upgrade", "0.2.0")
    assert [p.name for p in pasta.iterdir()] == ["20packagekit.disabled"]
    roda("postrm", "remove")
    assert [p.name for p in pasta.iterdir()] == ["20packagekit"]


def test_apt_so_avisa_o_packagekit_que_ja_esta_de_pe():
    texto = (DESKTOP / "raiz/etc/apt/apt.conf.d/21gros-packagekit").read_text(encoding="utf-8")
    codigo = [l for l in texto.splitlines() if not l.startswith("//")]
    assert len(codigo) == 2 and all('{ "if pgrep -x packagekitd ' in l for l in codigo)
    assert "#clear" not in texto                                               # apagaria o gancho do etckeeper e de outros


# ---------------------------------------------------------------- splash (ADR 0008 e 0040)

def test_um_splash_so_o_do_tema_global():
    """O startplasma grava Engine=KSplashQML em ~/.config/kdedefaults a cada tema com splash, por cima do /etc/xdg."""
    assert not (DESKTOP / "raiz/etc/xdg/ksplashrc").exists()
    gerador = (RAIZ / "theme/identidade.py").read_text(encoding="utf-8")
    assert "[ksplashrc][KSplash]" in gerador and "contents/splash/Splash.qml" in gerador


# ---------------------------------------------------------------- SSH com clique (plano 5.4; ADR 0040)

ASKPASS = DESKTOP / "raiz/usr/lib/gros/ssh-askpass"


def test_ssh_guarda_a_chave_com_confirmacao_e_o_agente_nao_troca_quem_pergunta():
    linhas = [l.split() for l in (DESKTOP / "raiz/etc/ssh/ssh_config.d/50-gros.conf").read_text(encoding="utf-8").splitlines()
              if l.strip() and not l.startswith("#")]
    assert linhas == [["Host", "*"], ["AddKeysToAgent", "confirm"]]
    # na unidade, e não no ambiente: Environment= da unidade vence o `systemctl --user set-environment`
    s = _unidade("user/ssh-agent.service.d/10-gros.conf")["Service"]
    assert s["Environment"] == "SSH_ASKPASS=/usr/lib/gros/ssh-askpass"
    assert "ksshaskpass" in _lista("Depends")


def _askpass(tmp_path, pergunta, gerente="", **amb):
    """Roda o ssh-askpass do GROS com kdialog, ksshaskpass e systemctl falsos; devolve (código, o que abriu)."""
    bin_ = tmp_path / "bin-ask"
    bin_.mkdir(exist_ok=True)
    for nome in ("kdialog", "ksshaskpass"):
        (bin_ / nome).write_text(f'#!/bin/sh\necho "{nome}|$*|$QT_QPA_PLATFORM|$WAYLAND_DISPLAY|$DISPLAY"\nexit ${{SAI:-0}}\n')
    (bin_ / "systemctl").write_text(f"#!/bin/sh\ncat <<'X'\n{gerente}\nX\n")
    for p in bin_.iterdir():
        p.chmod(0o755)
    env = {"PATH": f"{bin_}:/usr/bin:/bin", **amb}
    r = subprocess.run(["sh", str(ASKPASS), pergunta], env=env, capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout.strip()


@so_linux
def test_askpass_confirma_pelo_ksshaskpass_em_wayland_nativo(tmp_path):
    """O Modo ROS põe QT_QPA_PLATFORM=xcb no ambiente: no XWayland, qualquer programa X11 clicaria no "sim"."""
    cod, abriu = _askpass(tmp_path, "Allow use of key x?", "WAYLAND_DISPLAY=wayland-0\nDISPLAY=:1", SSH_ASKPASS_PROMPT="confirm",
                          QT_QPA_PLATFORM="xcb", DISPLAY=":9")
    assert (cod, abriu) == (0, "ksshaskpass|Allow use of key x?|wayland|wayland-0|:1")


@so_linux
def test_askpass_cancelar_e_sem_tela_negam(tmp_path):
    assert _askpass(tmp_path, "Allow?", "DISPLAY=:1", SSH_ASKPASS_PROMPT="confirm", SAI="1")[0] == 1
    assert _askpass(tmp_path, "Allow?", "PATH=/usr/bin", SSH_ASKPASS_PROMPT="confirm") == (1, "")


@so_linux
def test_askpass_nunca_guarda_a_senha_da_chave_na_carteira(tmp_path):
    """O ksshaskpass devolve sozinho a senha guardada no KWallet: qualquer programa usaria a chave sem clique."""
    pergunta = "Enter passphrase for key '/home/ana/.ssh/id_ed25519': "
    cod, abriu = _askpass(tmp_path, pergunta, "WAYLAND_DISPLAY=wayland-0")
    assert cod == 0 and abriu.startswith("kdialog|") and "--password" in abriu and pergunta.strip() in abriu
    # o resto (usuário e senha de git por https, chave nova de servidor) segue no ksshaskpass
    assert _askpass(tmp_path, "Username for 'https://exemplo': ", "WAYLAND_DISPLAY=wayland-0")[1].startswith("ksshaskpass|")


# ---------------------------------------------------------------- gros doctor (ADR 0040)

def _doctor_memoria(monkeypatch, oomd, fatia, *, uid=1000, psi=True):
    import importlib.util
    import types
    spec = importlib.util.spec_from_file_location("doctor_memoria", RAIZ / "tools/gros/cli/doctor_memoria.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    principal = types.SimpleNamespace(saida=lambda cmd: fatia if "--user" in cmd else oomd)
    assert mod.registrar(None, principal) == []
    assert principal.CHECAGENS_EXTRAS == [mod.checagens_memoria]
    monkeypatch.setattr(mod.os.path, "isdir", lambda p: True)
    monkeypatch.setattr(mod.os.path, "exists", lambda p: psi)
    monkeypatch.setattr(mod.os, "geteuid", lambda: uid, raising=False)
    (linha,) = list(mod.checagens_memoria())
    return linha[0], linha[2]


LIGADO = "LoadState=loaded\nActiveState=active"


@pytest.mark.parametrize("oomd, fatia, opcoes, estado, trecho", [
    (LIGADO, "ManagedOOMSwap=kill\nManagedOOMMemoryPressure=kill", {}, "ok", "o Plasma fica de fora"),
    (LIGADO, "ManagedOOMSwap=auto\nManagedOOMMemoryPressure=auto", {}, "aviso", "não vigia os seus programas"),
    (LIGADO, None, {}, "info", "sem sessão"),
    (LIGADO, None, {"uid": 0}, "ok", "ligado"),
    ("LoadState=loaded\nActiveState=inactive", None, {}, "aviso", "parado"),
    ("LoadState=not-found\nActiveState=inactive", None, {}, "aviso", "não instalado"),
    (LIGADO, None, {"psi": False}, "aviso", "psi=1"),
])
def test_doctor_diz_se_ha_protecao(monkeypatch, oomd, fatia, opcoes, estado, trecho):
    achado = _doctor_memoria(monkeypatch, oomd, fatia, **opcoes)
    assert achado[0] == estado and trecho in achado[1]
