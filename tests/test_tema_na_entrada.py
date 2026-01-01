"""O tema da hora na entrada da sessão (ADR 0052): o script que o startplasma lê antes do kwin e o horário fixo do KNightTime.

O kreadconfig6 e o kwriteconfig6 aqui são funções do shell; o KConfig, o startplasma, o kwin e o kded de verdade ficam para a
fumaça (tests/tema-na-entrada-chroot.sh).
"""
import configparser
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
XDG = RAIZ / "packages/gros-theme/raiz/etc/xdg"
SCRIPT = XDG / "plasma-workspace/env/10-gros-tema.sh"
SH = shutil.which("dash") or shutil.which("sh")
pytestmark = pytest.mark.skipif(not SH, reason="precisa de sh")

# valor vazio na pasta do usuário = chave que não existe lá: vale a do sistema
FALSOS = r'''
kreadconfig6() { if [ -s "./usuario/$2.$4.$6" ]; then cat "./usuario/$2.$4.$6"; else cat "./sistema/$2.$4.$6" 2>/dev/null; fi; }
kwriteconfig6() {
    [ ! -e ./usuario/so-leitura ] || return 2
    if [ "$7" = --delete ]; then echo "apagou $6" >> ./usuario/feito; : > "./usuario/$2.$4.$6"
    else echo "$6=$7" >> ./usuario/feito; echo "$7" > "./usuario/$2.$4.$6"; fi
}
timeout() { echo "usou o timeout" >> ./usuario/feito; shift; "$@"; }      # 0,1 s por chamada no uutils
date() { echo "$HORA"; }
'''


def ini(arq):
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    cp.read_string(arq.read_text(encoding="utf-8"))
    return cp


@pytest.fixture
def casa(tmp_path):
    """O que o /etc/xdg do GROS diz (o knighttimerc é o do pacote) e a pasta do usuário, vazia."""
    (tmp_path / "usuario").mkdir()
    (tmp_path / "sistema").mkdir()
    cp = ini(XDG / "knighttimerc")
    chaves = {f"knighttimerc.{s}.{k}": v for s in cp.sections() for k, v in cp[s].items()}
    chaves.update({"kdeglobals.KDE.AutomaticLookAndFeel": "true", "kdeglobals.KDE.DefaultLightLookAndFeel": "org.gros.claro",
                   "kdeglobals.KDE.DefaultDarkLookAndFeel": "org.gros.escuro", "kdeglobals.KDE.LookAndFeelPackage": "org.gros.escuro"})
    for k, v in chaves.items():
        (tmp_path / "sistema" / k).write_text(v + "\n", newline="\n")
    return tmp_path


def usuario(casa, **chaves):
    for k, v in chaves.items():
        (casa / "usuario" / k.replace("__", ".")).write_text(v + "\n", newline="\n")


def entrar(casa, corpo):
    texto = f"HOME=./usuario\nunset XDG_STATE_HOME\n{FALSOS}\n{corpo}\n"
    r = subprocess.run([SH, "-s"], input=texto.encode(), cwd=casa, capture_output=True, timeout=300)
    return r.returncode, r.stdout.decode(), r.stderr.decode()


def temas(casa, horas):
    """{hora: 'claro' ou 'escuro'}, uma entrada por hora, no mesmo shell."""
    cod, saida, err = entrar(casa, f"for HORA in {' '.join(horas)}; do . '{SCRIPT.as_posix()}'\n"
                                   'echo "$HORA $(kreadconfig6 --file kdeglobals --group KDE --key LookAndFeelPackage)"; done')
    assert cod == 0 and not err, err
    return {x.split()[0]: x.split()[1].removeprefix("org.gros.") for x in saida.splitlines()}


def feito(casa):
    arq = casa / "usuario" / "feito"
    return arq.read_text(encoding="utf-8").splitlines() if arq.exists() else []


# ------------------------------------------------------------------ a regra

def plasma_66(agora, nascer, por, dura):
    """O tema que o lookandfeelautoswitcher 6.6 escolhe: forecast(), closestCycle(), previousTransition() e test() do
    KNightTime 6.6.5 (kdarklightschedule.cpp), transcritos."""
    def hms(x):
        h, m, s = map(int, x.split(":"))
        return h * 3600 + m * 60 + s
    meia = ((hms(por) - hms(nascer)) % 86400) // 2
    zero = agora.replace(hour=0, minute=0, second=0)
    ciclos = []
    for dia in range(-1, 7):
        meio = zero + timedelta(days=dia, seconds=(hms(nascer) + meia) % 86400)
        manha, tarde = meio - timedelta(seconds=meia), meio + timedelta(seconds=meia)
        ciclos.append((meio, manha, manha + timedelta(seconds=dura), tarde, tarde + timedelta(seconds=dura)))

    def comecou(inicio):
        return (inicio - agora).total_seconds() <= 60
    i = min(range(len(ciclos)), key=lambda k: abs(ciclos[k][0] - agora))
    for _, manha, fim_manha, tarde, fim_tarde in (ciclos[i], ciclos[i - 1]):
        if comecou(tarde):
            return "escuro" if comecou(fim_tarde) else "claro"
        if comecou(manha):
            return "claro" if comecou(fim_manha) else "escuro"
    raise AssertionError("sem transição anterior")


def horas_de_teste(*viradas):
    dia = datetime(2026, 12, 22)
    perto = [datetime.combine(dia, datetime.strptime(v, "%H:%M:%S").time()) + timedelta(seconds=s)
             for v in viradas for s in (-61, -1, 0, 1, 60)]
    return sorted({x.strftime("%H:%M:%S") for x in [dia + timedelta(minutes=30 * n) for n in range(48)] + perto})


@pytest.mark.parametrize("nascer,por,dura,viradas", [
    ("06:00:00", "18:00:00", 1800, ("06:29:00", "18:29:00")),            # o do GROS
    ("07:15:00", "19:40:00", 3600, ("08:14:00", "20:39:00")),            # horário que a pessoa escolheu
    ("05:00:00", "23:45:00", 1800, ("05:29:00", "00:14:00")),            # anoitece depois da meia-noite
])
def test_o_script_vira_no_mesmo_segundo_que_o_plasma(casa, nascer, por, dura, viradas):
    if nascer != "06:00:00":
        usuario(casa, knighttimerc__Times__SunriseStart=nascer, knighttimerc__Times__SunsetStart=por,
                knighttimerc__Times__TransitionDuration=str(dura))
    horas = horas_de_teste(*viradas)
    veio = temas(casa, horas)
    quer = {h: plasma_66(datetime.strptime("2026-12-22 " + h, "%Y-%m-%d %H:%M:%S"), nascer, por, dura) for h in horas}
    assert veio == quer and set(quer.values()) == {"claro", "escuro"}
    antes = [(datetime.strptime(v, "%H:%M:%S") - timedelta(seconds=1)).strftime("%H:%M:%S") for v in viradas]
    assert [veio[antes[0]], veio[viradas[0]], veio[antes[1]], veio[viradas[1]]] == ["escuro", "claro", "claro", "escuro"]


def test_horario_do_pacote_e_fixo_e_no_formato_do_kconfig():
    cp = ini(XDG / "knighttimerc")
    assert cp["General"]["Source"] == "Times"                            # Location chamaria o GeoClue (KDE 529504)
    # QTime::fromString(Qt::TextDate) só aceita HH:MM:SS
    assert dict(cp["Times"]) == {"SunriseStart": "06:00:00", "SunsetStart": "18:00:00", "TransitionDuration": "1800"}


def test_sem_knighttimerc_vale_o_padrao_do_plasma(casa):
    for f in (casa / "sistema").glob("knighttimerc.*"):
        f.unlink()
    assert temas(casa, ["06:28:59", "06:29:00", "18:28:59", "18:29:00"]) == {
        "06:28:59": "escuro", "06:29:00": "claro", "18:28:59": "claro", "18:29:00": "escuro"}


# ------------------------------------------------------------------ a escolha da pessoa

def test_apaga_o_hash_das_cores(casa):
    """KDE 511740: saiu à noite, voltou de dia. Com o hash velho o startplasma 6.6 deixaria as cores escuras com ícones claros."""
    usuario(casa, kdeglobals__KDE__LookAndFeelPackage="org.gros.escuro", kdeglobals__General__ColorSchemeHash="do-claro")
    assert temas(casa, ["12:00:00"]) == {"12:00:00": "claro"}
    assert feito(casa) == ["apagou ColorSchemeHash", "LookAndFeelPackage=org.gros.claro"]


@pytest.mark.parametrize("valor", ["false", "0"])
def test_quem_fixou_o_tema_nao_e_mexido(casa, valor):
    usuario(casa, kdeglobals__KDE__AutomaticLookAndFeel=valor, kdeglobals__KDE__LookAndFeelPackage="org.gros.escuro",
            kdeglobals__General__ColorSchemeHash="x")
    assert temas(casa, ["12:00:00"]) == {"12:00:00": "escuro"} and feito(casa) == []


def test_quem_escolheu_outros_dois_temas_fica_com_eles(casa):
    usuario(casa, kdeglobals__KDE__DefaultLightLookAndFeel="org.kde.breeze.desktop",
            kdeglobals__KDE__DefaultDarkLookAndFeel="com.exemplo.noite")
    assert temas(casa, ["12:00:00", "22:00:00"]) == {"12:00:00": "org.kde.breeze.desktop", "22:00:00": "com.exemplo.noite"}


@pytest.mark.parametrize("agenda", [False, True])
def test_quem_voltou_para_o_sol(casa, agenda):
    """Com agenda salva o startplasma escolhe por ela; sem agenda vale o padrão do KNightTime."""
    usuario(casa, knighttimerc__General__Source="Location")
    if agenda:
        estado = casa / "usuario/.local/state"
        estado.mkdir(parents=True)
        (estado / "lookandfeelautoswitcherstaterc").write_text("[DarkLightCycle]\nSerializedSchedule=AAAA\n", newline="\n")
    temas(casa, ["12:00:00"])
    assert feito(casa) == ["apagou ColorSchemeHash"] + ([] if agenda else ["LookAndFeelPackage=org.gros.claro"])


# ------------------------------------------------------------------ nunca impede a entrada

@pytest.mark.parametrize("estrago", ["so-leitura", "sem-kconfig", "horario-ruim", "nada"])
def test_o_shell_do_startplasma_segue_inteiro(casa, estrago):
    """O plasma-sourceenv.sh lê os scripts um atrás do outro e entrega o ambiente que sobrar: nada de exit, opção ou variável."""
    if estrago == "so-leitura":
        (casa / "usuario/so-leitura").touch()
    if estrago == "horario-ruim":
        usuario(casa, knighttimerc__Times__SunriseStart="cedo")
    sem = "unset -f kreadconfig6 kwriteconfig6\n" if estrago == "sem-kconfig" else ""
    cod, saida, err = entrar(casa, f"{sem}HORA=12:00:00 opcoes=\nset -eu\nopcoes=$-; set > antes; . '{SCRIPT.as_posix()}'\n"
                                   'set > depois; [ "$opcoes" = "$-" ]; echo seguiu')
    assert (cod, saida, err) == (0, "seguiu\n", "")

    def nomes(arq):
        linhas = (casa / arq).read_text(encoding="utf-8", errors="replace").splitlines()
        return {x.split("=")[0].split(" ")[0] for x in linhas if x.split("=")[0].split(" ")[0].isidentifier()}
    assert "gros_tema_da_hora" not in nomes("depois")
    assert nomes("depois") - nomes("antes") <= {"_", "PIPESTATUS", "BASH_LINENO", "BASH_SOURCE"}


@pytest.mark.skipif(sys.platform == "win32", reason="precisa do sleep do Linux")
def test_gravacao_presa_nao_segura_a_entrada(casa):
    pasta = casa / "bin"
    pasta.mkdir()
    for nome, corpo in (("kreadconfig6", "echo true"), ("kwriteconfig6", "exec sleep 60")):
        (pasta / nome).write_text(f"#!/bin/sh\n{corpo}\n")
        (pasta / nome).chmod(0o755)
    t0 = datetime.now()
    r = subprocess.run([SH, "-c", f"PATH='{pasta}':$PATH; . '{SCRIPT}'; echo seguiu"], capture_output=True, text=True, timeout=30)
    assert r.stdout == "seguiu\n" and (datetime.now() - t0).total_seconds() < 6
