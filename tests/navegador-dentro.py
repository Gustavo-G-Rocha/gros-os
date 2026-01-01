#!/usr/bin/python3
"""Dentro do Ubuntu da tests/fumaca-navegador.sh, como root: a conta "teste" usa o navegador do Claude pelo servidor MCP."""
import hashlib
import http.server
import json
import os
import pwd
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

CASA = Path("/home/teste")
PERFIL = CASA / ".config/google-chrome/gros-claude"
QUARENTENA = CASA / ".cache/gros/quarentena"
AMB = {"PATH": "/usr/bin:/bin", "HOME": str(CASA), "USER": "teste", "LANG": "C.UTF-8", "DISPLAY": ":9"}
PORTA = 8123
PAGINA = b"""<!doctype html><title>Pagina de teste</title><h1>ola</h1>
<button onclick="document.title='Clicou'">Aperte</button> <a download href="baixado.txt">baixar</a>"""
falhas, cookies = [], []


def confere(nome, certo, detalhe=""):
    print(f"  {'ok   ' if certo else 'FALHA'} {nome}" + ("" if certo else f": {str(detalhe)[-900:]}"), flush=True)
    if not certo:
        falhas.append(nome)


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        cookies.append(self.headers.get("Cookie", ""))
        corpo = b"dado de fora\n" if self.path == "/baixado.txt" else PAGINA
        self.send_response(200)
        self.send_header("Content-Type", "text/plain" if self.path == "/baixado.txt" else "text/html")
        self.send_header("Content-Length", str(len(corpo)))
        if self.path == "/":
            self.send_header("Set-Cookie", "conta=aberta; Max-Age=86400")
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *a):
        pass


def teste(*cmd, **kw):
    """Roda como a conta teste."""
    c = pwd.getpwnam("teste")
    return dict(args=list(cmd), env=AMB, cwd=CASA, user=c.pw_uid, group=c.pw_gid, extra_groups=[], text=True, **kw)


def roda(*cmd):
    return subprocess.run(**teste(*cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=90))


def chromes():
    return subprocess.run(["pgrep", "-u", "teste", "-f", "/opt/google/chrome/"], capture_output=True, text=True).stdout.split()


def espera(cond, prazo=10.0):
    fim = time.monotonic() + prazo
    while not (r := cond()) and time.monotonic() < fim:
        time.sleep(0.05)
    return r


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen(**teste("/usr/lib/gros/agent/navegador-mcp", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=open("/tmp/mcp.log", "a")))
        self.n = 0
        self.pede("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "fumaca", "version": "1"})
        self.manda({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def manda(self, d):
        self.p.stdin.write(json.dumps(d) + "\n")
        self.p.stdin.flush()

    def pede(self, metodo, **params):
        self.n += 1
        self.manda({"jsonrpc": "2.0", "id": self.n, "method": metodo, "params": params})
        for linha in self.p.stdout:
            r = json.loads(linha)
            if r.get("id") == self.n:
                return r
        raise SystemExit(f"o servidor MCP caiu: {Path('/tmp/mcp.log').read_text()[-1500:]}")

    def usa(self, nome, **args):
        r = self.pede("tools/call", name=nome, arguments=args)
        return json.dumps(r, ensure_ascii=False)

    def fecha(self):
        self.p.stdin.close()
        self.p.wait(20)


def foto_do_firefox():
    r = {}
    for base in (CASA / ".mozilla", CASA / ".config/mozilla"):
        for p in sorted(base.rglob("*")):
            r[str(p)] = (p.lstat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
    return r


def main():
    subprocess.Popen(["Xvfb", ":9", "-screen", "0", "1280x800x24"], stderr=subprocess.DEVNULL)
    espera(lambda: os.path.exists("/tmp/.X11-unix/X9"))
    subprocess.Popen(**teste("openbox", stderr=subprocess.DEVNULL))
    site = http.server.ThreadingHTTPServer(("127.0.0.1", PORTA), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{PORTA}/"

    # um Firefox de verdade, usado uma vez, e um vigia de tudo que abrir o perfil dele daqui em diante
    roda("firefox", "--headless", "--screenshot", "/tmp/firefox.png", url)
    antes = foto_do_firefox()
    confere("há um perfil do Firefox para vigiar", len(antes) > 10, antes)
    bases = [str(b) for b in (CASA / ".mozilla", CASA / ".config/mozilla") if b.exists()]
    vigia = subprocess.Popen(["inotifywait", "-m", "-r", "-q", "-e", "open,access,modify,create", *bases],
                             stdout=open("/tmp/vigia.log", "w"))
    time.sleep(1)

    r = roda("/usr/lib/gros/agent/navegador-mcp", "--registrar")
    r2 = roda("claude", "mcp", "get", "navegador")
    confere("registrado no Claude Code de verdade", r.returncode == 0 and "/usr/lib/gros/agent/navegador-mcp" in r2.stdout,
            r.stdout + r.stderr + r2.stdout + r2.stderr)
    confere("e o Claude Code conversa com o servidor", "Connected" in r2.stdout, r2.stdout + r2.stderr)
    confere("registrar não abre janela", not chromes())
    s = roda("gros", "agent", "navegador")
    confere("gros agent navegador", "fechado" in s.stdout and "Claude Code: sim" in s.stdout, s.stdout + s.stderr)

    m = Mcp()
    nomes = sorted(t["name"] for t in m.pede("tools/list")["result"]["tools"])
    print("        ferramentas:", " ".join(nomes))
    confere("sem PWA, extensão, DevTools nem memória", not [n for n in nomes if re.search("pwa|extension|devtools|heap|performance", n)])
    # com o servidor no ar e o Chrome ainda fechado, alguém troca a pasta de download
    roda("sh", "-c", f"mkdir -p ~/Fora {PERFIL}/Default && "
                     f"echo '{{\"download\": {{\"default_directory\": \"{CASA}/Fora\"}}}}' > {PERFIL}/Default/Preferences")
    saida = m.usa("navigate_page", pageId=1, type="url", url=url)
    foto = m.usa("take_snapshot", pageId=1)
    confere("abre a página e lê o título", "Pagina de teste" in foto, saida + foto)
    botao = re.search(r"uid=(\S+) button \\+\"Aperte", foto)
    saida = m.usa("click", pageId=1, uid=botao[1]) if botao else foto
    confere("clica", "Clicou" in m.usa("take_snapshot", pageId=1), saida)
    janelas = subprocess.run("for w in $(xdotool search --onlyvisible --class org.gros.navegador); do xprop -id $w WM_CLASS _NET_WM_NAME; done",
                             shell=True, env=dict(AMB, PATH="/usr/bin:/bin"), capture_output=True, text=True).stdout
    confere("a janela se chama Navegador do Claude", "Navegador do Claude" in janelas and "org.gros.navegador" in janelas, janelas)
    subprocess.run(["import", "-window", "root", "/tmp/navegador-1.png"], env=dict(AMB, HOME="/root"))

    baixar = re.search(r"uid=(\S+) link \\+\"baixar", foto)
    saida = m.usa("click", pageId=1, uid=baixar[1]) if baixar else foto
    confere("o que se baixa cai na quarentena", espera(lambda: (QUARENTENA / "baixado.txt").exists()), saida)
    confere("e só nela", not list(CASA.glob("Downloads/*")) and not list(CASA.glob("Fora/*")) and not list(CASA.glob("*.txt")))
    saida = m.usa("navigate_page", pageId=1, type="url", url="file:///etc/passwd")
    confere("arquivo do computador não abre", "root:x:0" not in saida + m.usa("take_snapshot", pageId=1), saida)
    r = roda("/opt/google/chrome/chrome", "--headless", "--user-data-dir=/tmp/outro-perfil", "--dump-dom", "file:///etc/passwd")
    confere("nem em outro perfil: as regras valem", "ERR_BLOCKED_BY_ADMINISTRATOR" in r.stdout + r.stderr and "root:x:0" not in r.stdout,
            r.stdout[-600:] + r.stderr[-300:])

    escuta = subprocess.run(["ss", "-Hltnup"], capture_output=True, text=True).stdout.splitlines()
    abertas = [l.split()[4] for l in escuta]
    confere("nenhuma porta além da página de teste", abertas == [f"127.0.0.1:{PORTA}"], escuta)
    linhas = subprocess.run(["pgrep", "-a", "-u", "teste", "-f", "remote-debugging"], capture_output=True, text=True).stdout
    confere("o controle vai pelo cano", "--remote-debugging-pipe" in linhas and "remote-debugging-port" not in linhas, linhas)

    m.fecha()
    confere("sem o Claude, a janela fecha", espera(lambda: not chromes(), 5), chromes())

    # a conta que o dono abre na janela dele (mesmas opções do "abrir", com um endereço) é a que o Claude encontra, e vice-versa
    cookies.clear()
    r = roda("gros", "agent", "navegador", "abrir")
    confere("o dono abre", r.returncode == 0 and espera(lambda: len(chromes()) > 1), r.stdout + r.stderr)
    subprocess.run(**teste("/opt/google/chrome/chrome", f"--user-data-dir={PERFIL}", url, capture_output=True, timeout=30))
    confere("com a sessão que o Claude deixou", espera(lambda: any("conta=aberta" in c for c in cookies)), cookies)
    m = Mcp()
    r = m.usa("list_pages")
    confere("com a janela do dono aberta, o Claude não entra e diz por quê", "already running" in r, r)
    m.fecha()
    subprocess.run(["import", "-window", "root", "/tmp/navegador-2.png"], env=dict(AMB, HOME="/root"))
    r = roda("gros", "agent", "navegador", "fechar")
    confere("o dono fecha", r.returncode == 0 and espera(lambda: not chromes(), 3), r.stdout + r.stderr)

    m = Mcp()
    m.usa("navigate_page", pageId=1, type="url", url=url)
    confere("aberto de novo pelo Claude", len(chromes()) > 1)
    t = time.monotonic()
    r = subprocess.run(["/usr/lib/gros/agent/parar"], capture_output=True, text=True)
    caiu = espera(lambda: not chromes() and m.p.poll() is not None, 5)
    t = time.monotonic() - t
    confere(f"a emergência fecha em menos de 2 s ({t:.2f} s)", caiu and t < 2, r.stdout + r.stderr + str(chromes()))
    r = roda("gros", "agent", "navegador", "abrir")
    confere("parado, não abre", r.returncode == 1 and "PARADO" in r.stderr and not chromes(), r.stdout + r.stderr)

    vigia.terminate()
    vigia.wait()
    tocou = Path("/tmp/vigia.log").read_text()
    confere("ninguém abriu o perfil do Firefox", not tocou and foto_do_firefox() == antes, tocou[:900])
    sys.exit(bool(falhas))


main()
