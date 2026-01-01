"""gros claude e gros ask: o Claude no perfil Operador (ADR 0020). O perfil vem da pasta em que a sessão abre."""
import json
import os
import subprocess

gros = None      # o módulo principal, posto pelo carregador


def _operador():
    """(pasta do Operador, argumentos do claude que valem para ele); sai com a explicação se não der para abrir."""
    if os.geteuid() == 0:
        gros.erro("abra o Claude com o seu usuário, sem sudo: como root os níveis e o piso não protegem nada.")
    if os.path.exists(os.path.join(gros.ETC, "agent.disabled")):
        gros.erro("o agente está em parada de emergência. Para voltar: gros agent start")
    if gros.nivel_agente() == 0:
        gros.erro("o agente está desligado (nível 0). Para ligar: gros agent level 1")
    if not gros.tem("claude"):
        gros.erro("o Claude Code não está instalado (o GROS funciona sem ele). Para instalar: gros install claude")
    ajustes = gros.ajuste("GROS_OPERADOR_JSON", "/usr/share/gros/agent/perfis/operador.json")
    pasta = gros.ajuste("GROS_PASTA_OPERADOR", "/var/lib/gros/agent/trabalho")
    if not os.path.isfile(ajustes):
        gros.erro("falta o pacote gros-agent, que traz as travas do Claude. Para instalar: gros install agent")
    try:
        os.chdir(pasta)
    except FileNotFoundError:
        gros.erro(f"falta a pasta do Operador ({pasta}). Para criar: sudo systemd-tmpfiles --create gros-agent.conf")
    except PermissionError:
        gros.erro("só quem administra o PC (grupo sudo) abre o Operador. Se o seu usuário acabou de entrar no grupo, "
                  "saia da sessão e entre de novo.")
    return ["--settings", ajustes]


def _texto(palavras):
    """O pedido como UM argumento. Uma palavra só ganha um espaço no fim: 'claude -- update' rodaria o subcomando."""
    texto = " ".join(palavras)
    return [] if not texto.strip() else ["--", texto + " " * (len(texto.split()) == 1 and texto == texto.strip())]


def cmd_claude(a):
    ajustes, pedido = _operador(), _texto(a.pedido)
    os.execvp("claude", ["claude", *ajustes, *(["--continue"] if a.continuar else []), *pedido])


def cmd_ask(a):
    pergunta = _texto(a.pergunta)
    if not pergunta:
        gros.erro("uso: gros ask 'pergunta'")
    os.execvp("claude", ["claude", "-p", *_operador(), *pergunta])


def _isolamento_ligado():
    try:
        with open(os.path.expanduser("~/.claude/settings.json"), encoding="utf-8") as f:
            return json.load(f)["sandbox"]["enabled"] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def checagens_perfil():
    """`gros doctor`: o isolamento do perfil Dev funciona para este usuário?"""
    if os.geteuid() == 0 or not gros.tem("claude") or os.environ.get("SANDBOX_RUNTIME"):      # de dentro dele não dá para ver
        return
    nome = "isolamento do Claude"
    falta = [p for p in ("bwrap", "socat") if not gros.tem(p)]
    if falta:
        yield ("aviso", nome, f"falta {' e '.join(falta)}: o Claude não abre nos seus projetos. Rode: gros install claude")
        return
    # o Claude cria outro namespace dentro do bwrap: é ele que o AppArmor do Ubuntu nega, com o bwrap sozinho passando
    try:
        r = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--unshare-user", "--unshare-pid",
                            "--unshare-net", "unshare", "--user", "--map-root-user", "true"], capture_output=True, text=True, timeout=10)
        erro = (r.stderr.strip().splitlines() or [f"código {r.returncode}"])[-1] if r.returncode else ""
    except (OSError, subprocess.SubprocessError) as e:
        erro = type(e).__name__
    if erro:
        yield ("aviso", nome, f"não roda para o seu usuário ({erro[:120]}): nos seus projetos os comandos do Claude falham. "
                              "Costuma ser o AppArmor: sudo dpkg-reconfigure gros-agent")
    elif not _isolamento_ligado():
        yield ("aviso", nome, "desligado no seu ~/.claude/settings.json. Para ligar: /usr/lib/gros/agent/padrao-dev")
    else:
        yield ("ok", nome, "comandos do Claude gravam só na pasta do projeto")


def registrar(sub, gros):
    p = sub.add_parser("claude", help="abre o Claude no perfil Operador")
    p.add_argument("pedido", nargs="*", help="o que pedir ao abrir (opcional)")
    p.add_argument("--continuar", action="store_true", help="retoma a última conversa do Operador")
    p.set_defaults(f=cmd_claude)
    p = sub.add_parser("ask", help="pergunta única ao Claude")
    p.add_argument("pergunta", nargs="+")
    p.set_defaults(f=cmd_ask)
    extras = gros.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if not any(getattr(e, "__name__", "") == "checagens_perfil" for e in extras):
        extras.append(checagens_perfil)
    return ["claude", "ask"]
