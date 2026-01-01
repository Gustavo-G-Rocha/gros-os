"""gros claude e gros ask: o Claude no perfil Operador (ADR 0020). O perfil vem da pasta em que a sessão abre."""
import glob
import json
import os
import shutil
import subprocess

gros = None      # o módulo principal, posto pelo carregador


def _attr(pid, nome):
    """O arquivo do kernel com o rótulo do AppArmor de um processo ("current") ou do próximo exec ("exec")."""
    return os.path.join(gros.ajuste("GROS_PROC_ATTR", f"/proc/{pid}/attr/apparmor"), nome)


def _sem_rotulo():
    """O Operador abre sem o perfil gros-claude do AppArmor, que só serve à cerca do Dev (ADR 0020): com ele, o que a sessão
    abre não seria igual ao que você abre num terminal. Vale para o próximo exec deste processo."""
    try:
        with open(_attr("self", "exec"), "w", encoding="ascii") as f:
            f.write("exec unconfined")
    except OSError:
        pass                    # sem AppArmor não há rótulo de que sair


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
    _sem_rotulo()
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


def _erro_da_cerca(*dentro):
    """Roda um comando dentro do bwrap, como o Claude faz; "" se deu certo, senão a última linha do erro."""
    try:
        r = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--unshare-user", "--unshare-pid",
                            "--unshare-net", *dentro], capture_output=True, text=True, timeout=10)
        return (r.stderr.strip().splitlines() or [f"código {r.returncode}"])[-1] if r.returncode else ""
    except (OSError, subprocess.SubprocessError) as e:
        return type(e).__name__


def _claude_liberado():
    """O `claude` do seu PATH abre no perfil do AppArmor que libera a cerca?"""
    p = subprocess.Popen(["claude", "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with open(_attr(p.pid, "current"), encoding="ascii") as f:        # o Popen só volta depois do exec
            return f.read().split(" ")[0] == "gros-claude"
    except OSError:
        return False
    finally:
        p.kill()
        p.wait()


def checagens_perfil():
    """`gros doctor`: o isolamento do perfil Dev funciona para este usuário?"""
    if os.geteuid() == 0 or not gros.tem("claude") or os.environ.get("SANDBOX_RUNTIME"):      # de dentro dele não dá para ver
        return
    nome = "isolamento do Claude"
    falta = [p for p in ("bwrap", "socat") if not gros.tem(p)]
    if falta:
        yield ("aviso", nome, f"falta {' e '.join(falta)}: o Claude não abre nos seus projetos. Rode: gros install claude")
        return
    erro, saida = _erro_da_cerca("true"), "Costuma ser o AppArmor: sudo dpkg-reconfigure gros-agent"
    # o Claude cria outro namespace dentro do bwrap, e o Ubuntu só deixa a quem tem o perfil (ou se não restringir nada)
    if not erro and not _claude_liberado():
        erro = _erro_da_cerca("unshare", "--user", "--map-root-user", "true")
        do_apt, este = gros.ajuste("GROS_CLAUDE", "/usr/bin/claude"), os.path.realpath(shutil.which("claude"))
        if este != do_apt:
            saida = (f"O `claude` que abre aqui é {este}, e a liberação é só do {do_apt}, que vem do apt. Rode: gros install claude, "
                     "e desinstale o outro")
    if erro:
        yield ("aviso", nome, f"não roda para o seu usuário ({erro[:120]}): nos seus projetos os comandos do Claude falham. {saida}")
    elif not _isolamento_ligado():
        yield ("aviso", nome, "desligado no seu ~/.claude/settings.json. Para ligar: /usr/lib/gros/agent/padrao-dev")
    else:
        yield ("ok", nome, "comandos do Claude gravam só na pasta do projeto")
    for quem, onde in (("a extensão do VS Code", "~/.vscode/extensions/anthropic.claude-code-*"),
                       ("o Claude Desktop", "~/.config/Claude/claude-code/*")):
        if glob.glob(os.path.expanduser(onde)):
            yield ("info", nome, f"{quem} traz um claude próprio, sem a liberação: nos projetos, os comandos dele falham. "
                                 "Use o `claude` num terminal")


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
