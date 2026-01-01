"""Operação do agente pelo dono: emergência, retomar, perfil do plano, rotinas e estado (plano 5.4, 5.8, 5.13, 5.14).

Chamado pelo `gros agent stop|start|plan|run|status json` (tools/gros/cli/agente.py), pelo atalho
Meta+Shift+C e pelo widget do Plasma. Instalado em /usr/lib/gros/agent/operar.py (pacote gros-agent).

O lado do root fica em três ajudantes pequenos, também em /usr/lib/gros/agent/:
  parar          cria /etc/gros/agent.disabled, tira o sudo sem senha do agente e para timers/serviços de
                 sistema das rotinas (o polkit deixa a sessão ativa rodar SEM senha: ele só desliga coisas)
  retomar        apaga o arquivo, devolve a regra do sudo do nível e religa os timers habilitados
                 (sudo -k + regra PASSWD do sudoers: pede a senha do dono; ADR 0012 §10)
  definir-plano  troca o perfil pro|max em /etc/gros/agent.conf
Somente biblioteca padrão.
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, AQUI)

import ganchos  # noqa: E402
import registro  # noqa: E402

# Rodando do pacote, o ambiente da sessão (que o agente consegue preparar) não escolhe programa nem ajudante:
# PATH fixo (um "sudo" falso em ~/.local/bin faria o botão de emergência fingir que parou) e GROS_ETC/GROS_LIB
# só valem em teste (ADR 0012, "Junção"). O PATH da sessão fica guardado só para achar o `claude`.
PATH_DA_SESSAO = os.environ.get("PATH", "")
if ganchos.PRODUCAO:
    ganchos.fixar_path()
ETC = ganchos.ajuste("GROS_ETC", "/etc/gros")
LIB = ganchos.ajuste("GROS_LIB", "/usr/lib/gros")
ajudante = ganchos.ajudante
# o Claude Code põe esta marca no ambiente do que roda; quem o agente deixou em segundo plano (nohup, setsid…)
# herda e cai junto na parada de emergência (revisão do WP 07)
MARCA_AGENTE = ganchos.ajuste("GROS_MARCA_AGENTE", "CLAUDECODE=1").encode()
# e esta é do programa que o gros-mcp está rodando agora (agent/mcp/gros_mcp/executar.py); o apt e o flatpak vão sem ela, e o
# que roda como root cai pelo ajudante `parar`
MARCA_MCP = ganchos.ajuste("GROS_MARCA_MCP", "GROS_MCP_PROGRAMA=1").encode()

# rotina -> (onde roda, unidade)
ROTINAS = {
    "saude-diaria": ("sistema", "gros-agent-saude-diaria"),
    "atualizacao-semanal": ("sistema", "gros-agent-atualizacao-semanal"),
    "higiene-ros": ("usuario", "gros-agent-higiene-ros"),
    "tendencia-bench": ("usuario", "gros-agent-tendencia-bench"),
    "revisao-da-distro": ("sistema", "gros-agent-revisao-da-distro"),
}
# O que a parada derruba e a volta religa, por padrão de nome: rotina nova entra sozinha. O lado do sistema está nos
# ajudantes parar e retomar, com os mesmos padrões. O Remote Control cai junto com a espera do
# login (gros-remote.path), senão ela o subiria quando o Claude renovasse o login; o retomar não os religa: voltam no próximo login
# da sessão ou com `gros agent remote on`.
DISPARAM_USUARIO = ["gros-agent-*.timer", "gros-agent-*.path"]
DISPARA_REMOTO = "gros-remote.path"
SERVICOS_USUARIO = ["gros-agent-*.service", "gros-remote.service"]
TAREFAS_MCP = "gros-tarefa-*.service"              # o trabalho longo do gros-mcp (agent/mcp/gros_mcp/tarefas.py)
NOMES_NIVEL = ganchos.NOMES_NIVEL


def _rodar(args, **kw):
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    kw.setdefault("timeout", 60)
    try:
        return subprocess.run(args, **kw)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))


def parado() -> bool:
    return os.path.exists(os.path.join(ETC, "agent.disabled"))


# ---------------------------------------------------------------- emergência

def _usuario_alvo():
    if os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        return os.environ["SUDO_USER"]
    if os.environ.get("PKEXEC_UID", "").isdigit():
        import pwd
        try:
            return pwd.getpwuid(int(os.environ["PKEXEC_UID"])).pw_name
        except KeyError:
            return None
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get("USER")


def _lado_root_parar():
    """Tenta, em ordem: já é root; sudo sem senha; polkit (sessão gráfica ativa, sem senha); sudo com senha."""
    cmd = [ajudante("parar")]
    if os.geteuid() == 0:
        return _rodar(cmd).returncode == 0, "root"
    if _rodar(["sudo", "-n", *cmd], timeout=30).returncode == 0:
        return True, "sudo"
    if shutil.which("pkexec") and (ganchos.sessao_grafica() or os.environ.get("XDG_SESSION_ID")):
        if _rodar(["pkexec", *cmd], timeout=120).returncode == 0:
            return True, "polkit"
    if sys.stdin.isatty():
        if subprocess.run(["sudo", *cmd]).returncode == 0:
            return True, "sudo (senha)"
    return False, None


def _ancestrais() -> set[int]:
    """Este processo e os pais dele: quem chamou 'gros agent stop' de dentro de uma sessão não cai no meio."""
    pids, pid = set(), os.getpid()
    for _ in range(64):
        pids.add(pid)
        try:
            with open(f"/proc/{pid}/status", encoding="utf-8") as f:
                ppid = next((int(x.split()[1]) for x in f if x.startswith("PPid:")), 0)
        except (OSError, ValueError):
            break
        if ppid <= 1:
            break
        pid = ppid
    return pids


def processos_do_agente(uid: int) -> list[int]:
    """PIDs do usuário com a marca do Claude Code ou do gros-mcp no ambiente (inclui o que ficou em segundo plano). Não pega
    quem limpou o ambiente (env -i) nem o que foi para outra unidade do systemd: ver ADR 0012 §10."""
    poupar, achados = _ancestrais(), []
    try:
        nomes = os.listdir("/proc")
    except OSError:
        return []
    for nome in nomes:
        if not nome.isdigit() or int(nome) in poupar:
            continue
        try:
            if os.stat(f"/proc/{nome}").st_uid != uid:
                continue
            with open(f"/proc/{nome}/environ", "rb") as f:
                if {MARCA_AGENTE, MARCA_MCP} & set(f.read().split(bytes(1))):
                    achados.append(int(nome))
        except OSError:
            continue
    return achados


def _sinal(pids, sinal):
    for pid in pids:
        try:
            os.kill(pid, sinal)
        except OSError:
            pass


def _parar_usuario(usuario):
    """Para as unidades de usuário, as sessões do Claude daquele usuário e o que elas deixaram rodando.
    Devolve quantos processos caíram."""
    sc = ["systemctl", "--user"]
    if os.geteuid() == 0 and usuario and usuario != "root":
        sc.append(f"--machine={usuario}@.host")
    # sem esperar: uma tarefa que ignore o sinal leva 5 s para cair, e as sessões do Claude ainda estão de pé
    _rodar([*sc, "stop", "--no-block", TAREFAS_MCP], timeout=10)
    _rodar([*sc, "stop", *DISPARAM_USUARIO, DISPARA_REMOTO], timeout=30)          # primeiro quem dispara, para nada nascer no meio
    rodando = [l.split()[0] for l in _rodar([*sc, "list-units", "--state=active,activating", "--plain", "--no-legend",
                                            *SERVICOS_USUARIO], timeout=30).stdout.splitlines() if l.split()]
    _rodar([*sc, "stop", *SERVICOS_USUARIO], timeout=30)
    if rodando:
        # rotina é Type=oneshot: derrubada no meio fica "failed" e o doctor acusaria uma falha que não houve.
        # Só as que esta parada derrubou: falha de verdade, de antes, continua à vista
        _rodar([*sc, "reset-failed", *rodando], timeout=30)
    if not usuario:
        return 0
    try:
        import pwd
        uid = pwd.getpwnam(usuario).pw_uid
    except (KeyError, ImportError):
        uid = None
    padroes = [["-x", "claude"], ["-f", r"^(\S*/)?claude( |$)"], ["-f", "@anthropic-ai/claude-code"]]
    poupar = {str(p) for p in _ancestrais()}
    antes = set(_rodar(["pgrep", "-u", usuario, "-x", "claude"]).stdout.split() +
                _rodar(["pgrep", "-u", usuario, "-f", "@anthropic-ai/claude-code"]).stdout.split()) - poupar
    filhos = set(processos_do_agente(uid)) if uid is not None else set()
    for p in padroes:
        _rodar(["pkill", "-TERM", "-u", usuario, *p])
    _sinal(filhos, signal.SIGTERM)
    for _ in range(30):                       # até 3 s para fecharem direito
        vivos = [x for x in antes if os.path.exists(f"/proc/{x}")] + [p for p in filhos if os.path.exists(f"/proc/{p}")]
        if not vivos:
            break
        time.sleep(0.1)
    else:
        for p in padroes:
            _rodar(["pkill", "-KILL", "-u", usuario, *p])
        _sinal(filhos, signal.SIGKILL)
    return len(antes | {str(p) for p in filhos})


def parar() -> int:
    """Botão de emergência. Primeiro fecha a porta (o portão passa a negar tudo), depois derruba o resto.
    Só diz PARADO depois de CONFERIR que o agent.disabled existe: o código 0 de um ajudante não prova nada
    (um "sudo" falso que sai com 0 fazia o botão mostrar "Agente PARADO" sem parar; revisão do WP 07)."""
    ok, via = _lado_root_parar()
    fingiu = ok and not parado()
    ok = ok and not fingiu
    usuario = _usuario_alvo()
    sessoes = _parar_usuario(usuario)
    if fingiu:
        msg = (f"FALHA: o ajudante respondeu que parou ({via}), mas {ETC}/agent.disabled NÃO existe: o agente "
               f"NÃO está parado. Processos do Claude encerrados: {sessoes}. Rode num terminal: sudo /usr/bin/gros agent stop")
        registro.journal(f"PARADA DE EMERGÊNCIA NÃO CONFIRMADA ({via}): {ETC}/agent.disabled ausente", 2)
        ganchos.notificar("GROS: parada FALHOU", msg, "critical", "dialog-error")
        print(msg, file=sys.stderr)
        return 1
    if ok:
        registro.anotar({"tipo": "aviso", "origem": "dono", "resumo": f"PARADA DE EMERGÊNCIA acionada ({via})"})
        registro.journal(f"PARADA DE EMERGÊNCIA acionada por {usuario} ({via}); {sessoes} sessão(ões) do Claude encerrada(s)", 4)
        msg = (f"Agente PARADO. O portão nega tudo até 'gros agent start'. "
               f"Processos do Claude encerrados: {sessoes}. Rotinas paradas.")
        ganchos.notificar("GROS: agente parado", msg, "critical", "process-stop")
        print(msg)
        return 0
    msg = (f"NÃO consegui criar {ETC}/agent.disabled (precisa de root). Processos do Claude encerrados: {sessoes}. "
           "Rode num terminal: sudo gros agent stop")
    ganchos.notificar("GROS: parada incompleta", msg, "critical", "dialog-error")
    print(msg, file=sys.stderr)
    return 1


def retomar() -> int:
    if not sys.stdin.isatty():
        print("gros: 'gros agent start' só roda num terminal de verdade, por você.", file=sys.stderr)
        return 1
    cmd = [ajudante("retomar")]
    # -k + a regra PASSWD do sudoers (definir-nivel): pede a senha também a quem está no grupo gros-agent
    r = subprocess.run(cmd if os.geteuid() == 0 else ["sudo", "-k", *cmd])
    if r.returncode != 0:
        return r.returncode
    # a unidade ligada pelo pacote (link em /usr/lib/systemd/user/*.wants) não aparece como "enabled": quem o dono
    # desligou é a "masked", e só ela fica de fora
    lista = _rodar(["systemctl", "--user", "list-unit-files", "--no-legend", "--plain", *DISPARAM_USUARIO]).stdout
    voltam = [l.split()[0] for l in lista.splitlines() if len(l.split()) > 1 and not l.split()[1].startswith("masked")]
    if voltam:
        r = _rodar(["systemctl", "--user", "start", *voltam])
        if r.returncode != 0:
            print(f"gros: aviso: nem toda rotina do usuário religou: {(r.stderr or '').strip()[-300:]}", file=sys.stderr)
    registro.anotar({"tipo": "aviso", "origem": "dono", "resumo": "agente retomado (gros agent start)"})
    print("agente de volta. Nível:", nivel())
    return 0


# ---------------------------------------------------------------- perfil do plano (pro | max)

def nivel() -> int:
    return ganchos.nivel()


def perfil() -> str:
    return ganchos.conf_valor("plano", "perfil", "pro") or "pro"


def plano(valor) -> int:
    atual = perfil()
    if not valor:
        cp = ganchos.conf()
        print(f"perfil: {atual}")
        if cp.has_section(atual):
            for k, v in cp.items(atual):
                print(f"  {k} = {v}")
        print("trocar: gros agent plan pro|max")
        return 0
    if valor not in ("pro", "max"):
        print("gros: uso: gros agent plan pro|max", file=sys.stderr)
        return 2
    if valor == atual:
        print(f"perfil já é {valor}.")
        return 0
    sobe = valor == "max"                      # max gasta mais do plano: só o dono, num terminal, com senha
    if sobe and not sys.stdin.isatty():
        print("gros: subir para o perfil max só num terminal de verdade, por você.", file=sys.stderr)
        return 1
    cmd = [ajudante("definir-plano"), valor]
    if os.geteuid() != 0:
        cmd = (["sudo", "-k"] if sobe else ["sudo"]) + cmd
    r = subprocess.run(cmd)
    if r.returncode == 0:
        registro.anotar({"tipo": "aviso", "origem": "dono", "resumo": f"perfil do plano: {atual} -> {valor}"})
    return r.returncode


# ---------------------------------------------------------------- rotinas na mão

def rodar_rotina(nome) -> int:
    """Roda na hora, mesmo de dia e com o PC em uso. Emergência, Modo ROS e bateria seguram, e a rotina diz qual."""
    if nome not in ROTINAS:
        print(f"gros: rotina desconhecida: {nome}. Conheço: {', '.join(sorted(ROTINAS))}", file=sys.stderr)
        return 2
    if parado():
        print("gros: agente em parada de emergência; rotinas não rodam (gros agent start).", file=sys.stderr)
        return 1
    onde, _ = ROTINAS[nome]
    script = os.path.join(LIB, "rotinas", nome)
    if not os.path.exists(script):
        script = os.path.join(AQUI, "rotinas", nome)
    cmd = [script, "--agora"]
    if onde == "sistema" and os.geteuid() != 0:
        cmd = ["sudo"] + cmd
    return subprocess.run(cmd).returncode


# ---------------------------------------------------------------- estado (gros agent status, widget)

def _rotinas_recentes(registros):
    ultimas = {}
    for r in registros:
        if r.get("tipo") == "rotina" and r.get("rotina"):
            ultimas[r["rotina"]] = {"ts": r.get("ts"), "nivel": r.get("nivel"), "resumo": r.get("resumo")}
    return ultimas


# módulos vizinhos que acrescentam ao estado, quando instalados: estado() -> dict (chaves novas do JSON), avisos() ->
# textos (somam aos avisos do JSON e do widget) e linhas() -> textos (fim do `gros agent status`). Todas são opcionais. O widget
# chama estado() e avisos() a cada 20 s. Moram ao lado deste arquivo ou, os que são das rotinas (gasto), em /usr/lib/gros/rotinas.
VIZINHOS = ("pendencias", "nivel", "gasto", "remoto")
PASTAS_VIZINHOS = (AQUI, os.path.realpath(os.path.join(AQUI, "..", "rotinas")))


def _dos_vizinhos(funcao: str) -> list:
    """O que cada vizinho devolve em funcao(). Ausente fica de fora; quebrado também, com aviso no stderr."""
    out = []
    for nome in VIZINHOS:
        pasta = next((p for p in PASTAS_VIZINHOS if os.path.isfile(os.path.join(p, nome + ".py"))), None)
        if pasta is None:
            continue
        if pasta not in sys.path:
            sys.path.append(pasta)
        try:
            f = getattr(importlib.import_module(nome), funcao, None)
            if f is not None:
                out.append((dict if funcao == "estado" else list)(f()))
        except (Exception, SystemExit) as e:  # noqa: BLE001
            print(f"gros: aviso: {nome}.py do agente ignorado no status ({e})", file=sys.stderr)
    return out


def estado(versao_claude: bool = True) -> dict:
    """versao_claude=False (widget, a cada 20 s): só diz se o Claude Code está instalado, sem rodá-lo."""
    try:
        regs = registro.ler(giros=1)           # widget a cada 20 s: o arquivo atual e o último girado bastam
    except Exception:  # noqa: BLE001
        regs = []
    exe_claude = shutil.which("claude", path=PATH_DA_SESSAO)
    if not exe_claude:
        claude = None
    elif versao_claude:
        claude = _rodar([exe_claude, "--version"], timeout=10).stdout.strip() or "instalado"
    else:
        claude = "instalado"
    n = nivel()
    pend = registro.pendencias(regs)
    acoes = [r for r in regs if r.get("tipo") == "mudanca"]
    e = {
        "parado": parado(),
        "nivel": n,
        "nome_nivel": NOMES_NIVEL.get(n, "?"),
        "plano": perfil(),
        "claude": claude,
        "pendencias": [{"id": p.get("id"), "ts": p.get("ts"), "resumo": p.get("resumo") or p.get("texto") or "?",
                        "origem": p.get("rotina") or p.get("origem")} for p in pend[-10:]][::-1],
        "ultimas_acoes": [{"id": "ag-" + str(r.get("id")), "ts": r.get("ts"), "resumo": r.get("resumo") or "?",
                           "classe": r.get("classe"), "resultado": r.get("resultado")} for r in acoes[-8:]][::-1],
        "rotinas": _rotinas_recentes(regs),
        "avisos": registro.avisos_do_registro(regs) + [a for lista in _dos_vizinhos("avisos") for a in lista],
    }
    for extra in _dos_vizinhos("estado"):
        for k, v in extra.items():
            e.setdefault(k, v)                 # só acrescenta: vizinho não troca "parado" nem "nivel"
    return e


def status(formato=None) -> int:
    e = estado(versao_claude=formato != "json")
    if formato == "json":
        print(json.dumps(e, ensure_ascii=False))
        return 0
    if e["parado"]:
        print("agente: PARADO (emergência). Para voltar: gros agent start")
    else:
        print(f"agente: nível {e['nivel']} — {e['nome_nivel']}")
    print(f"perfil do plano: {e['plano']} (gros agent plan pro|max)")
    print("Claude Code:", e["claude"] or "não instalado")
    for a in e["avisos"]:
        print(f"ATENÇÃO: {a}")
    if e["pendencias"]:
        print(f"pendências ({len(e['pendencias'])}):")
        for p in e["pendencias"][:5]:
            print(f"  [{p['id']}] {p['resumo']}")
    if e["ultimas_acoes"]:
        print("últimas ações:")
        for a in e["ultimas_acoes"][:5]:
            print(f"  {a['id']}  {a['resumo']}" + (" (falhou)" if a.get("resultado") == "falhou" else ""))
    for nome, r in sorted(e["rotinas"].items()):
        print(f"rotina {nome}: {r.get('ts', '?')} — {r.get('nivel', '?')}: {r.get('resumo', '')}")
    for linhas in _dos_vizinhos("linhas"):
        for linha in linhas:
            print(linha)
    return 0
