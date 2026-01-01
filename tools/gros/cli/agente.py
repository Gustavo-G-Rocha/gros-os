"""gros agent: operação do agente (comando da casa: ver "comandos da casa" em tools/gros/gros)."""
import importlib
import os
import sys

gros = None      # o módulo principal, posto pelo carregador

# ação -> módulo do gros-agent que a atende com cli(acao, valor) -> código de saída, quando está instalado
_VIZINHO = {"remote": "remoto", "pendencias": "pendencias", "liberar": "pendencias", "resolver": "pendencias",
            "level": "nivel", "navegador": "navegador"}


def _pasta_do_agente(gros):
    """A pasta do operar.py, ou None (sem o gros-agent)."""
    for d in (gros.ajuste("GROS_AGENT_DIR", ""), os.path.join(gros.LIB, "agent"),
              os.path.join(os.path.dirname(os.path.realpath(gros.__file__)), "..", "..", "agent")):
        if d and os.path.isfile(os.path.join(d, "operar.py")):
            return os.path.realpath(d)
    return None


def _tem_vizinho(pasta, nome):
    return bool(pasta) and os.path.isfile(os.path.join(pasta, f"{nome}.py"))


def cmd_agent(a):
    # Instalado ou como root, ETC, LIB, SUDO e GROS_AGENT_DIR não vêm do ambiente (ver TESTE em tools/gros/gros): senão
    # 'GROS_AGENT_DIR=/tmp/x' trocaria o operar.py do botão de emergência, e 'sudo GROS_AGENT_DIR=…' rodaria
    # código qualquer como root (revisão do WP 07; ADR 0012 §10).
    etc, lib, sudo = gros.ETC, gros.LIB, gros.SUDO
    parada = os.path.join(etc, "agent.disabled")
    # operação completa (emergência, plano, rotinas, estado em JSON) vem do gros-agent: /usr/lib/gros/agent/operar.py
    operar = None
    pasta = _pasta_do_agente(gros)
    if pasta:
        sys.path.insert(0, pasta)
        try:
            import operar
        except (Exception, SystemExit) as e:  # noqa: BLE001 — sem o módulo, fica o básico abaixo
            print(f"gros: aviso: operação do agente indisponível ({e})", file=sys.stderr)
            operar = None
    if operar is not None and a.acao in ("status", "stop", "start", "plan", "run"):
        acao = {"status": lambda: operar.status(a.valor), "stop": operar.parar, "start": operar.retomar,
                "plan": lambda: operar.plano(a.valor), "run": lambda: operar.rodar_rotina(a.valor)}[a.acao]
        sys.exit(acao())
    vizinho = _VIZINHO.get(a.acao)
    if vizinho and _tem_vizinho(pasta, vizinho):
        try:
            cli = importlib.import_module(vizinho).cli
        except (Exception, SystemExit) as e:  # noqa: BLE001 — módulo quebrado: vale o de baixo
            print(f"gros: aviso: {vizinho}.py do agente ignorado ({e})", file=sys.stderr)
        else:
            sys.exit(cli(a.acao, a.valor))
    if a.acao == "status":
        if os.path.exists(parada):
            print("agente: PARADO (emergência). Para voltar: gros agent start")
        else:
            n = gros.nivel_agente()
            nomes = {0: "desligado", 1: "consulta", 2: "autônomo supervisionado", 3: "controle total (com piso fixo)"}
            print(f"agente: nível {n} — {nomes.get(n, '?')}")
        print("Claude Code:", gros.saida(["claude", "--version"]) or "não instalado")
    elif a.acao == "stop":
        # botão de emergência: primeiro fecha a porta (portão nega tudo), depois derruba sessões e rotinas
        gros.rodar(["touch", parada] if os.geteuid() == 0 else [sudo, "touch", parada])
        usuario = os.environ.get("SUDO_USER") or os.environ.get("USER") or ""
        if usuario:
            gros.rodar(["pkill", "-TERM", "-u", usuario, "-x", "claude"], capture_output=True)
        gros.rodar(["systemctl", "--user", "stop", "gros-agent-*.timer", "gros-agent-*.service", "gros-remote.service"], capture_output=True)
        if not os.path.exists(parada):              # confere: código 0 de um programa não prova que parou
            gros.erro(f"FALHA: {parada} não existe — o agente NÃO está parado. Rode: sudo /usr/bin/gros agent stop")
        print("agente parado. O portão nega tudo até: gros agent start")
        sys.exit(0)
    elif a.acao == "start":
        if not sys.stdin.isatty():
            gros.erro("'gros agent start' só roda num terminal de verdade, por você.")
        sys.exit(gros.rodar([sudo, "-k", "rm", "-f", parada]).returncode)        # -k: pede a senha (ADR 0012 §10)
    elif a.acao == "level":
        if a.valor not in ("0", "1", "2", "3"):
            gros.erro("uso: gros agent level 0|1|2|3")
        novo, atual = int(a.valor), gros.nivel_agente()
        if novo > atual and not sys.stdin.isatty():
            gros.erro("subir o nível de autonomia só num terminal de verdade, por você.")
        prefixo = [sudo, "-k"] if novo > atual else ([] if os.geteuid() == 0 else [sudo])   # subir pede senha
        sys.exit(gros.rodar([*prefixo, os.path.join(lib, "agent", "definir-nivel"), a.valor]).returncode)
    elif a.acao == "liberar":
        if not a.valor:
            gros.erro('uso: gros agent liberar "<comando exato que o portão negou>"')
        if not sys.stdin.isatty():
            gros.erro("'gros agent liberar' só roda num terminal de verdade, por você.")
        print(f"Vai liberar UMA vez, por 10 minutos, exatamente isto:\n\n    {a.valor}\n")
        if input("Digite SIM para confirmar: ").strip() != "SIM":
            gros.erro("cancelado.")
        sys.exit(gros.rodar([sudo, "-k", "/usr/bin/python3", "-I", os.path.join(lib, "agent", "ficha.py"), "criar", "Bash", a.valor]).returncode)
    elif a.acao == "log":
        sys.exit(gros.rodar(["journalctl", "--no-pager", "-t", "gros-agent", "-n", "200"] + (["--since", "today"] if a.hoje else [])).returncode)
    else:
        gros.pendente(f"agent {a.acao}")


def checagens_agente():
    """`gros doctor`: o grupo do sudo do agente, quando o nível precisa dele."""
    pasta = _pasta_do_agente(gros)
    if not _tem_vizinho(pasta, "nivel"):
        return
    sys.path.insert(0, pasta)
    dito = importlib.import_module("nivel").situacao()
    if dito:
        yield (dito[0], "sudo do agente", dito[1])


def registrar(sub, gros):
    p = sub.add_parser("agent", help="o agente (Claude)")
    acoes = ["status", "start", "stop", "level", "liberar", "log", "run", "remote", "plan"]
    if _tem_vizinho(_pasta_do_agente(gros), "pendencias"):
        acoes += ["pendencias", "resolver"]
    if _tem_vizinho(_pasta_do_agente(gros), "navegador"):          # vem do gros-agent-navegador (só na Full)
        acoes.append("navegador")
    p.add_argument("acao", choices=acoes)
    p.add_argument("valor", nargs="?")
    p.add_argument("--hoje", action="store_true")
    p.set_defaults(f=cmd_agent)
    extras = gros.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagens_agente not in extras:
        extras.append(checagens_agente)
    return ["agent"]
