"""Comum às rotinas do GROS (plano 5.10 e 5.14, Apêndice E; ADR 0012). Instalado em /usr/lib/gros/rotinas/.

Regras de toda rotina:
  * não roda em parada de emergência (/etc/gros/agent.disabled), em Modo ROS nem na bateria;
  * os timers tentam de hora em hora e condicoes() decide: na janela da madrugada (agent.conf: janela_rotinas),
    uma vez, se está na época; fora dela, só se está vencida (VENCE_H) e a chave recuperar_atrasadas deixa;
    nunca com o PC em uso;
  * roda com prioridade mínima (Nice/IO/CPU nas units);
  * o plano B SEM IA roda sempre; a IA só entra depois, conforme o perfil do plano (pro|max),
    e quem chama o Claude é o mensageiro, como o USUÁRIO (o Claude Code não roda como root);
  * cada execução vira um registro tipo=rotina em mudancas.jsonl e um relatório em
    /var/lib/gros/rotinas/<rotina>/ (rotina de sistema) ou ~/.local/state/gros/rotinas/<rotina>/ (de usuário).

Variáveis para teste: GROS_ETC, GROS_ROTINAS_DIR, GROS_POWER_SUPPLY, GROS_GROS_CMD, GROS_AGENT_DIR, GROS_AGORA (HH:MM),
GROS_PROC.
Só valem rodando do repositório, por usuário comum (T): instaladas ou como root, valem os padrões — senão
'sudo GROS_AGENT_DIR=/tmp/x /usr/lib/gros/rotinas/…' importaria código qualquer como root (revisão do WP 07).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime

AQUI = os.path.dirname(os.path.realpath(__file__))
_TESTE = not AQUI.startswith("/usr/") and os.geteuid() != 0


def T(nome: str, padrao=None):
    """Ajuste de teste por variável de ambiente; instalado ou como root, vale o padrão."""
    return (os.environ.get(nome) or padrao) if _TESTE else padrao


ETC = T("GROS_ETC", "/etc/gros")
LIB = T("GROS_LIB", "/usr/lib/gros")
for _d in (T("GROS_AGENT_DIR", ""), os.path.join(AQUI, "..", "agent"), os.path.join(LIB, "agent"),
           os.path.join(AQUI, "..")):
    if _d and os.path.isfile(os.path.join(_d, "registro.py")):
        sys.path.insert(0, os.path.realpath(_d))
        break

import ganchos  # noqa: E402
import registro  # noqa: E402

SEM_JANELA = {"diagnostico-de-falha"}          # dispara quando algo falha, não tem hora marcada
AGORA = False                                   # principal() põe True quando quem mandou rodar foi o dono (--agora)
EXIT_PULOU = 0                                  # rotina que não roda por condição não é falha da unidade
# a função da rotina devolve isto quando não chegou ao fim por motivo de fora (sem rede, parada no meio): a unidade
# não falha e a rotina continua devendo. Tenta de novo depois de ESPERA_H, não a cada hora.
INCOMPLETA = -1
ESPERA_H = 6

# horas desde a última execução completa: a partir de EPOCA_H a rotina roda na próxima janela; a partir de VENCE_H,
# também de dia. EPOCA_H tem folga para a janela de hoje não perder da de ontem por alguns minutos.
EPOCA_H = {"saude-diaria": 18, "atualizacao-semanal": 6.5 * 24, "higiene-ros": 6.5 * 24, "revisao-da-distro": 6.5 * 24}
VENCE_H = {"saude-diaria": 36, "atualizacao-semanal": 8 * 24, "higiene-ros": 8 * 24, "revisao-da-distro": 8 * 24,
           "tendencia-bench": 40 * 24}
UMA_POR_MES = {"tendencia-bench"}               # na época quando vira o mês
SO_NO_MAX = {"revisao-da-distro"}               # sozinha, só no perfil max; `gros agent run` roda em qualquer um
OCIOSA_MIN = 10                                 # minutos sem teclado nem mouse para o PC contar como parado
CALADOS = ("fora da janela", "ainda não", "só no perfil", "tentou há")   # de hora em hora: não enche o journal


# ---------------------------------------------------------------- configuração

def perfil() -> str:
    p = ganchos.conf_valor("plano", "perfil", "pro").lower()
    return p if p in ("pro", "max") else "pro"


def do_perfil(chave: str, padrao: str = "") -> str:
    return ganchos.conf_valor(perfil(), chave, padrao)


def conf_rotinas(chave: str, padrao: str) -> str:
    return ganchos.conf_valor("rotinas", chave, padrao)


def ia_ligada(rotina: str) -> bool:
    lista = [x.lower() for x in ganchos.conf_lista(perfil(), "rotinas_com_ia", "diagnostico-de-falha")]
    return "todas" in lista or rotina in lista


def quer_ia(rotina: str, problema: bool) -> bool:
    if not ia_ligada(rotina):
        return False
    quando = do_perfil("ia_quando", "problema").lower()
    return quando == "sempre" or problema


# ---------------------------------------------------------------- condições

def _minutos(hhmm: str) -> int:
    h, m = hhmm.strip().split(":")
    return int(h) * 60 + int(m)


def na_janela(agora: datetime | None = None) -> bool:
    texto = do_perfil("janela_rotinas", "02:00-05:00")
    try:
        ini, fim = (_minutos(x) for x in texto.split("-", 1))
    except (ValueError, AttributeError):
        ini, fim = 120, 300
    if T("GROS_AGORA"):
        atual = _minutos(T("GROS_AGORA"))
    else:
        agora = agora or datetime.now()
        atual = agora.hour * 60 + agora.minute
    return ini <= atual < fim if ini <= fim else (atual >= ini or atual < fim)


def na_bateria() -> bool:
    """Bateria = existe bateria e nenhuma fonte externa ligada. Desktop sem bateria = na tomada."""
    base = T("GROS_POWER_SUPPLY", "/sys/class/power_supply")
    tem_bateria, tomada = False, False
    try:
        nomes = os.listdir(base)
    except OSError:
        return False
    for nome in nomes:
        def ler(arq):
            try:
                with open(os.path.join(base, nome, arq)) as f:
                    return f.read().strip()
            except OSError:
                return ""
        tipo = ler("type")
        if tipo == "Battery" and ler("scope") != "Device":
            tem_bateria = True
        elif tipo in ("Mains", "USB", "USB_C", "USB_PD") and ler("online") == "1":
            tomada = True
    return tem_bateria and not tomada


def em_modo_ros() -> bool:
    """`gros mode is-not ros`: 0 = não está; 1 = está. Qualquer outra coisa (subcomando ainda não existe,
    gros ausente) = não está em Modo ROS (combinado com o pacote do Modo ROS)."""
    cmd = gros_cmd("mode", "is-not", "ros")
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 1


# ---------------------------------------------------------------- a última execução

def execucao_arq(rotina: str) -> str:
    """Um arquivo por rotina. O das de sistema fica em /var/log (@log): voltar a raiz por um snapshot não pode
    fazer a atualização que o dono acabou de desfazer parecer atrasada."""
    if os.geteuid() == 0 and not T("GROS_ROTINAS_DIR"):
        base = "/var/log/gros/agent/execucoes"
    else:
        base = os.path.join(pasta_rotinas(), "execucoes")
    return os.path.join(base, rotina + ".json")


def ler_json(caminho: str) -> dict:
    try:
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def gravar_json(caminho: str, dados: dict) -> None:
    os.makedirs(os.path.dirname(caminho), mode=0o755, exist_ok=True)
    tmp = f"{caminho}.{os.getpid()}.novo"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False)
    os.replace(tmp, caminho)


def execucao(rotina: str) -> dict:
    """{desde, completa, tentativa, falhas, motivo, em_dia}: segundos desde a época do Unix, menos falhas e motivo.
    'desde' é quando a rotina foi vista pela 1ª vez: quem nunca rodou vence a partir daí, não na hora da instalação."""
    return ler_json(execucao_arq(rotina))


def anotar_execucao(rotina: str, **campos) -> None:
    try:
        gravar_json(execucao_arq(rotina), {"desde": time.time(), **execucao(rotina), **campos})
    except OSError as e:
        print(f"{rotina}: não consegui guardar a última execução ({e})", file=sys.stderr)


def horas_desde(quando, agora: float | None = None) -> float | None:
    """None: nunca, ou data no futuro (o relógio andou para trás; tratar como 'acabou de rodar' travaria a rotina)."""
    if not isinstance(quando, (int, float)):
        return None
    h = ((agora or time.time()) - quando) / 3600
    return h if h > -1 else None


def na_epoca(rotina: str) -> bool:
    ultima = execucao(rotina).get("completa")
    h = horas_desde(ultima)
    if h is None:
        return True
    if rotina in UMA_POR_MES:
        return time.localtime(ultima)[:2] != time.localtime()[:2]
    return h >= EPOCA_H.get(rotina, 0)


def vencida(rotina: str) -> bool:
    e = execucao(rotina)
    h = horas_desde(e.get("completa"))
    if h is None:
        h = horas_desde(e.get("desde"))
    return h is not None and h >= VENCE_H.get(rotina, float("inf"))


# ---------------------------------------------------------------- o PC está em uso?

def _do_sistema(nome: str) -> str:
    """Instalado, o programa é o do sistema (nunca um de ~/.local/bin); no teste, o do PATH."""
    return nome if _TESTE else "/usr/bin/" + nome


def _sessao_em_uso(terminal: bool = False) -> str | None:
    """Sessão gráfica ativa, destravada e com mexida nos últimos OCIOSA_MIN minutos, segundo o logind.
    terminal: conta também a de texto e a de ssh (o logind mede a parada delas pelo teclado do terminal)."""
    tipos = ("wayland", "x11", "mir", "tty") if terminal else ("wayland", "x11", "mir")
    lista = rodar([_do_sistema("loginctl"), "list-sessions", "--no-legend"], timeout=15)
    for linha in lista.stdout.splitlines():
        if not linha.split():
            continue
        r = rodar([_do_sistema("loginctl"), "show-session", linha.split()[0], "-p", "Class", "-p", "Type", "-p", "Active",
                   "-p", "LockedHint", "-p", "IdleHint", "-p", "IdleSinceHint", "-p", "Name"], timeout=15)
        p = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)
        if p.get("Class") != "user" or p.get("Type") not in tipos or p.get("Active") != "yes" \
                or p.get("LockedHint") == "yes":
            continue
        if p.get("IdleHint") == "yes":
            desde = p.get("IdleSinceHint", "")           # microssegundos; 0 = o logind não sabe desde quando
            if not desde.isdigit() or int(desde) == 0 or time.time() - int(desde) / 1e6 >= OCIOSA_MIN * 60:
                continue
        return f"sessão de {p.get('Name') or '?'} aberta e destravada"
    return None


def _claude_do_dono() -> str | None:
    """Um Claude Code aberto por uma pessoa. Não conta o das próprias rotinas (GROS_ROTINA no ambiente) nem o
    Remote Control, que fica ligado o tempo todo (gros-remote.service) e impediria a manutenção para sempre."""
    proc, eu = T("GROS_PROC", "/proc"), os.geteuid()

    def ler(pid, arq):
        try:
            with open(os.path.join(proc, pid, arq), "rb") as f:
                return f.read()
        except OSError:
            return b""
    try:
        pids = [x for x in os.listdir(proc) if x.isdigit()]
    except OSError:
        return None
    for pid in pids:
        try:
            uid = os.stat(os.path.join(proc, pid)).st_uid
        except OSError:
            continue
        if uid != eu and (eu != 0 or uid < 1000):
            continue
        if ler(pid, "comm").strip() != b"claude" and b"@anthropic-ai/claude-code" not in ler(pid, "cmdline"):
            continue
        if any(v.startswith(b"GROS_ROTINA=") for v in ler(pid, "environ").split(b"\0")) \
                or b"gros-remote" in ler(pid, "cgroup"):
            continue
        return "Claude Code aberto"
    return None


def em_uso() -> str | None:
    """O que mostra que tem gente usando o PC, ou None."""
    return _sessao_em_uso() or _claude_do_dono()


RE_SIMULACAO = re.compile(rb"\bgz sim\b|\bgzserver\b|\bros2 (launch|run|bag)\b|/component_container|\brviz2\b|\bwebots|\bcoppeliaSim|"
                          rb"\bisaac-sim|\bmujoco")
RE_JOGO = re.compile(rb"\bgamescope\b|\bSteamLaunch\b|\bwineserver")


def _jogo_ou_simulacao(simulacao: bool = True) -> str | None:
    """Jogo (Steam, Proton, gamescope) ou simulação do dono aberta. Ela esquenta a máquina e muda a medida mesmo com a
    tela travada e ninguém no teclado."""
    proc = T("GROS_PROC", "/proc")
    try:
        pids = [x for x in os.listdir(proc) if x.isdigit() and int(x) != os.getpid()]
    except OSError:
        return None
    for pid in pids:
        def ler(arq):
            try:
                with open(os.path.join(proc, pid, arq), "rb") as f:
                    return f.read()
            except OSError:
                return b""
        linha = ler("cmdline").replace(b"\0", b" ")
        if RE_JOGO.search(linha) or re.search(rb"(?:^|\0)SteamAppId=[1-9]", ler("environ")):
            return "jogo aberto"
        if simulacao and RE_SIMULACAO.search(linha):
            return "simulação aberta"
    return None


def atrapalha_a_medida(durante: bool = False) -> str | None:
    """O que estraga (ou é estragado por) o gros bench, ou None. durante: com a medida rodando, a simulação é a dela."""
    return em_uso() or _sessao_em_uso(terminal=True) or _jogo_ou_simulacao(simulacao=not durante)


def _atualizacao_rodando() -> bool:
    r = rodar([_do_sistema("systemctl"), "is-active", "gros-agent-atualizacao-semanal.service"], timeout=15)
    return r.stdout.strip() in ("active", "activating")


def condicoes(rotina: str, agora: bool = False, ia: bool = False) -> tuple[bool, str]:
    """agora (gros agent run): só a emergência, o Modo ROS e a bateria seguram.
    ia: o pedido de explicação ao Claude. Só na janela, para não gastar de dia o limite do dono."""
    if ganchos.parado():
        return False, "agente em parada de emergência"
    if em_modo_ros():
        return False, "Modo ROS ligado"
    if na_bateria():
        return False, "na bateria"
    if agora or rotina in SEM_JANELA:
        return True, "ok"
    janela = na_janela()
    fora = f"fora da janela {do_perfil('janela_rotinas', '02:00-05:00')}"
    if ia:
        if not janela:
            return False, fora
    else:
        if rotina in SO_NO_MAX and perfil() != "max":
            return False, "só no perfil max (para rodar agora: gros agent run " + rotina + ")"
        if not na_epoca(rotina):
            return False, "ainda não está na época"
        e = execucao(rotina)
        espera = horas_desde(e.get("tentativa"))
        if e.get("falhas") and espera is not None and espera < ESPERA_H:
            return False, f"tentou há {max(0, espera):.0f} h e não deu; espera {ESPERA_H} h"
        if not janela and (not vencida(rotina)
                           or conf_rotinas("recuperar_atrasadas", "sim").lower() not in ("sim", "yes", "1")):
            return False, fora
    uso = atrapalha_a_medida() if rotina == "tendencia-bench" else em_uso()
    if uso:
        return False, f"PC em uso ({uso})"
    if rotina == "tendencia-bench" and _atualizacao_rodando():
        return False, "atualização do sistema em andamento"
    return True, "ok"


# ---------------------------------------------------------------- utilidades

def rodar(cmd, timeout=600, env=None, entrada=None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=entrada,
                              env=dict(os.environ, **(env or {})))
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, (e.stdout or "") if isinstance(e.stdout, str) else "",
                                           f"tempo esgotado ({timeout} s)")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def gros_cmd(*args) -> list[str]:
    return shlex.split(T("GROS_GROS_CMD", "/usr/bin/gros")) + list(args)


def pasta_rotinas() -> str:
    if T("GROS_ROTINAS_DIR"):
        return T("GROS_ROTINAS_DIR")
    if os.geteuid() == 0:
        return "/var/lib/gros/rotinas"
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "gros", "rotinas")


def dir_relatorios(rotina: str) -> str:
    d = os.path.join(pasta_rotinas(), rotina)
    os.makedirs(d, mode=0o755, exist_ok=True)
    return d


def salvar_relatorio(rotina: str, texto: str, dados: dict | None = None, guardar: int = 30) -> str:
    d = dir_relatorios(rotina)
    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    caminho = os.path.join(d, f"{marca}.txt")
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(texto.rstrip() + "\n")
    if dados is not None:
        with open(os.path.join(d, f"{marca}.json"), "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=1, default=str)
    for link, alvo in (("ultimo.txt", caminho),):
        try:
            tmp = os.path.join(d, link + ".novo")
            if os.path.lexists(tmp):
                os.unlink(tmp)
            os.symlink(os.path.basename(alvo), tmp)
            os.replace(tmp, os.path.join(d, link))
        except OSError:
            pass
    antigos = sorted(x for x in os.listdir(d) if x[:8].isdigit())
    for velho in antigos[: max(0, len(antigos) - 2 * guardar)]:
        try:
            os.unlink(os.path.join(d, velho))
        except OSError:
            pass
    return caminho


def registrar(rotina: str, nivel: str, resumo: str, relatorio: str | None = None, pedir_ia: bool = False, **extra) -> dict:
    """nivel: ok | info | aviso | problema | falhou | critico"""
    reg = {"tipo": "rotina", "origem": "rotina", "rotina": rotina, "nivel": nivel, "resumo": resumo,
           "relatorio": relatorio, "pedir_ia": bool(pedir_ia), "perfil": perfil(), **extra}
    gravado = registro.anotar(reg)
    prioridade = {"ok": 6, "info": 6, "aviso": 5, "problema": 4, "falhou": 3, "critico": 2}.get(nivel, 5)
    registro.journal(f"rotina {rotina}: {nivel}: {resumo}", prioridade, rotina=rotina, nivel=nivel, relatorio=relatorio)
    return gravado


def _pulou(rotina: str, motivo: str) -> None:
    """Guarda o motivo (o gros doctor o mostra quando a rotina atrasa) e põe no journal o que não é a espera normal."""
    if rotina in VENCE_H and execucao(rotina).get("motivo") != motivo:
        anotar_execucao(rotina, motivo=motivo)
    if not motivo.startswith(CALADOS):
        registro.journal(f"rotina {rotina}: pulada ({motivo})", 6, rotina=rotina)


def principal(rotina: str, funcao, argv=None) -> None:
    """Confere as condições, roda a rotina, guarda a execução e sai com o código certo para o systemd.
    --agora (gros agent run): roda fora da janela e com o PC em uso; emergência, Modo ROS e bateria continuam valendo."""
    argv = sys.argv[1:] if argv is None else argv
    global AGORA
    AGORA = agora = "--agora" in argv
    args = [a for a in argv if a != "--agora"]
    ok, motivo = condicoes(rotina, agora=agora)
    if not ok:
        print(f"{rotina}: não rodou ({motivo})")
        _pulou(rotina, motivo)
        sys.exit(EXIT_PULOU)
    guarda = rotina in VENCE_H
    if guarda:
        anotar_execucao(rotina, tentativa=time.time())
    falhas = int(execucao(rotina).get("falhas") or 0) + 1
    try:
        codigo = funcao(args) or 0
    except Exception as e:  # noqa: BLE001
        registrar(rotina, "falhou", f"a rotina quebrou: {type(e).__name__}: {e}")
        if guarda:
            anotar_execucao(rotina, falhas=falhas, motivo=f"quebrou ({type(e).__name__})")
        raise
    if guarda:
        if codigo == INCOMPLETA:
            anotar_execucao(rotina, falhas=falhas)
        else:                                    # chegou ao fim, mesmo com falha: repetir de hora em hora não conserta
            anotar_execucao(rotina, completa=time.time(), falhas=0, motivo="")
    sys.exit(0 if codigo == INCOMPLETA else codigo)


def condicoes_main(argv=None) -> None:
    """Entrada do ExecCondition= das units: 0 = pode rodar; 1 = pula (o systemd não marca falha)."""
    argv = sys.argv[1:] if argv is None else argv
    rotina = argv[0] if argv else "?"
    ok, motivo = condicoes(rotina)
    if not ok:
        print(f"{rotina}: pulada ({motivo})")
        _pulou(rotina, motivo)
    sys.exit(0 if ok else 1)
