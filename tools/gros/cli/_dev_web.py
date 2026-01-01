"""gros dev web preparar|status: Node por projeto, pnpm, Angular CLI e Node-RED (ADR 0047).

Os programas vêm no gros-dev-web. O que falta é por conta: o mise só troca a versão do Node ao entrar num projeto se o
terminal o chamar, e isso é uma linha no ~/.bashrc. `preparar` a põe; quem não roda continua com o Node do sistema.
"""
import json
import os
import subprocess
import sys

gros = None
MARCA = "# gros dev web: versões por projeto (mise)"
BLOCO = f"""
{MARCA}. Para desligar, apague esta linha e a de baixo.
if [ -x /usr/bin/mise ]; then eval "$(/usr/bin/mise activate bash)"; fi
"""
# (nome, comando, package.json com a versão ou None para perguntar ao próprio programa)
PROGRAMAS = (("Node do sistema", "node", None), ("npm", "npm", None),
             ("pnpm", "pnpm", "npm/node_modules/pnpm/package.json"),
             ("Angular CLI", "ng", "npm/node_modules/@angular/cli/package.json"),
             ("Node-RED", "node-red", "node-red/node_modules/node-red/package.json"), ("mise", "mise", None))


def caminho(comando):
    return os.path.join(gros.ajuste("GROS_BIN", "/usr/bin"), comando)


def rodar(*args):
    """Saída do programa do sistema, ou "" se ele falhou."""
    try:
        r = gros.rodar([caminho(args[0]), *args[1:]], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def versao(comando, arquivo):
    """A versão instalada, ou "" se o programa falta."""
    if not os.access(caminho(comando), os.X_OK):
        return ""
    if arquivo:
        try:
            with open(os.path.join(gros.ajuste("GROS_OPT", "/opt/gros"), arquivo), encoding="utf-8") as f:
                return json.load(f)["version"]
        except (OSError, ValueError, KeyError):
            return ""
    return (rodar(comando, "--version").split() or [""])[0].lstrip("v")


def bashrc():
    return os.path.join(os.path.expanduser("~"), ".bashrc")


def ligado():
    """OSError se o ~/.bashrc existe e não dá para ler."""
    try:
        with open(bashrc(), encoding="utf-8", errors="replace") as f:
            return any(linha.startswith(MARCA) for linha in f)
    except FileNotFoundError:
        return False


def node_daqui():
    """O Node que o projeto desta pasta fixa: (versão, arquivo, instalado) ou None."""
    try:
        achados = json.loads(rodar("mise", "ls", "--current", "--json", "node") or "[]")
        n = next(x for x in achados if x.get("source"))
        return n["version"], n["source"].get("path", "?"), n.get("installed", False)
    except (ValueError, StopIteration, KeyError, AttributeError, TypeError):
        return None


def cmd(a):
    if a.acao == "preparar" and os.geteuid() == 0:
        gros.erro("isto muda a conta de quem roda: rode sem sudo")
    versoes = {nome: versao(comando, arquivo) for nome, comando, arquivo in PROGRAMAS}
    falta = [n for n, v in versoes.items() if not v]
    if a.acao == "preparar":
        if falta:
            gros.erro(f"falta {', '.join(falta)}. Rode antes: gros install gros-dev-web")
        try:
            if ligado():
                print("já estava ligado nesta conta")
                return
            with open(bashrc(), "a", encoding="utf-8") as f:
                f.write(BLOCO)
        except OSError as e:
            gros.erro(f"não consegui ler ou escrever o ~/.bashrc: {e.strerror}")
        print("pronto: em cada terminal novo, o Node segue o que o projeto fixa (.nvmrc, .node-version ou mise.toml).\n"
              "Para fixar uma versão, na pasta do projeto: mise use node@24")
        return
    for nome, v in versoes.items():
        print(f"{nome:<16} {v or 'FALTA'}")
    try:
        troca = "ligada nesta conta" if ligado() else "desligada (ligar: gros dev web preparar)"
    except OSError as e:
        troca = f"não sei: não consegui ler o ~/.bashrc: {e.strerror}"
    print(f"{'Troca por pasta':<16} {troca}")
    daqui = node_daqui() if versoes["mise"] else None
    if daqui:
        print(f"{'Node desta pasta':<16} {daqui[0]}, por causa de {daqui[1]}"
              + ("" if daqui[2] else " (ainda não baixado: mise install)"))
    sys.exit(1 if falta else 0)


def registrar(sub, principal):
    global gros
    gros = principal
    p = sub.add_parser("web", help="versão do Node por projeto, pnpm, Angular CLI e Node-RED")
    p.add_argument("acao", choices=["preparar", "status"])
    p.set_defaults(f=cmd)
    return ["web"]
