#!/usr/bin/env python3
"""Lado de dentro da VM do testar-rotinas.py: roda como root, só biblioteca padrão. Não serve para mais nada.

    rotinas_dentro.py preparar USUARIO        repositório local, teste de fumaça de mentira, timers sem sorteio, NTP fora
    rotinas_dentro.py rodada '{"nome": …}'    uma rodada: oferta de pacotes, pulo do relógio, espera dos timers, fatos
    rotinas_dentro.py limpar                  desfaz o que o preparar fez e religa o NTP

Quem dispara as rotinas é sempre o timer delas: aqui só se anda com o relógio até 3 s antes da hora marcada.
O resultado sai em JSON numa pasta em /run, porque a serial mistura mensagens do kernel com a saída.
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

BASE = os.environ.get("TESTE_ROTINAS_BASE", "")              # só o pytest usa: raiz de mentira
REPO = BASE + "/srv/teste-rotinas"
RUN = BASE + "/run/teste-rotinas"
FUMACA = BASE + "/usr/lib/gros/rotinas/fumaca.d/90-teste-rotinas"
APT_CONF = BASE + "/etc/apt/apt.conf.d/99teste-rotinas"
REGISTROS = BASE + "/var/log/gros/agent/registro/*.jsonl"
SINAL = "/usr/share/teste-rotinas-fumaca/estado"
MINUTOS = {"saude-diaria": 15, "atualizacao-semanal": 30}
CLAUDE = BASE + "/usr/bin/claude"            # o caminho que as rotinas usam; se já houver um, o falso é montado por cima
FALSO = RUN + "/claude"
PEDIDO_IA = RUN + "/ia.json"                 # {"modo": …}: o que o Claude de mentira faz nesta rodada
LOG_IA = RUN + "/claude.log"
MINUTO_HIGIENE = 20                          # o do timer de usuário gros-agent-higiene-ros
PACOTES = {                    # nome -> (versão instalada antes, versão oferecida, postinst da oferecida, sinal dentro dela)
    "teste-rotinas-bom": ("1", "2", "exit 0", "ok"),
    "teste-rotinas-postinst": ("1", "2", "echo 'postinst quebrado de proposito' >&2; exit 1", "ok"),
    "teste-rotinas-fumaca": ("1", "2", "exit 0", "quebrado"),
}

# Fala o mesmo protocolo do Claude Code (stream-json na entrada e na saída). Roda como o dono, sem rede e sem login.
CLAUDE_FALSO = r'''#!/usr/bin/python3 -I
# do testar-rotinas
import json, os, sys, time
modo = json.load(open("PEDIDO"))["modo"]
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    entrou = modo != "sem-login"
    print(json.dumps({"loggedIn": entrou, "authMethod": "claude.ai" if entrou else "none"}))
    sys.exit(0 if entrou else 1)
open("LOG", "a").write(json.dumps({"modo": modo, "uid": os.getuid(), "conversa": "--input-format" in args,
                                   "ferramentas": args[args.index("--tools") + 1] if "--tools" in args else None}) + "\n")
def fim(texto, erro=False):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": erro, "result": texto, "total_cost_usd": 0.01, "num_turns": 1}), flush=True)
if modo == "sem-login":
    sys.stdin.readline() if "--input-format" in args else None
    fim("Not logged in · Please run /login", True); sys.exit(1)
if "--input-format" not in args:
    fim("Explicação de teste."); sys.exit(0)
todos = {"etapa": "atualizar", "pacotes": "todos"}
relatorio = {"etapa": "relatorio", "texto": "Relatório de teste do Claude de mentira."}
roteiro = {"boa": [todos, relatorio],
           "quebra": [todos, {"etapa": "segurar", "pacotes": ["teste-rotinas-fumaca"], "motivo": "quebra o teste"}, todos, relatorio],
           "erra": ["Claro! Vou atualizar.", "rm -rf /"], "demora": [], "sem-internet": []}[modo]
for linha in sys.stdin:
    if modo == "sem-internet":
        fim("API Error: Connection error.", True); continue
    if not roteiro:
        time.sleep(3600)
    passo = roteiro.pop(0)
    fim(passo if isinstance(passo, str) else json.dumps(passo))
'''


def sh(*args, tempo=900, **kw):
    return subprocess.run(args, capture_output=True, text=True, timeout=tempo, **kw)


def escrever(arq, texto, modo=0o644):
    os.makedirs(os.path.dirname(arq), exist_ok=True)
    with open(arq, "w", encoding="utf-8") as f:
        f.write(texto)
    os.chmod(arq, modo)


def montar_deb(nome, versao, postinst, sinal, destino):
    d = f"{RUN}/deb/{nome}-{versao}"
    escrever(f"{d}/DEBIAN/control", f"Package: {nome}\nVersion: {versao}\nArchitecture: all\nMaintainer: laboratorio <x@localhost>\n"
             "Description: pacote de mentira do testar-rotinas\n")
    escrever(f"{d}/DEBIAN/postinst", f"#!/bin/sh\n{postinst}\n", 0o755)
    escrever(f"{d}/usr/share/{nome}/estado", sinal + "\n")
    os.makedirs(destino, exist_ok=True)
    arq = f"{destino}/{nome}_{versao}_all.deb"
    r = sh("dpkg-deb", "--root-owner-group", "-b", d, arq)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return arq


def indice(debs, repo):
    """O arquivo Packages, sem depender do dpkg-dev nem do apt-utils (a Lite não tem)."""
    blocos = []
    for arq in debs:
        with open(arq, "rb") as f:
            dados = f.read()
        controle = sh("dpkg-deb", "-f", arq).stdout.strip()
        blocos.append(f"{controle}\nFilename: ./{os.path.relpath(arq, repo)}\nSize: {len(dados)}\n"
                      f"SHA256: {hashlib.sha256(dados).hexdigest()}\n")
    return "\n".join(blocos)


def oferecer(quais, sem_rede=False):
    """O apt desta VM passa a ver só este repositório: a rodada mede a rotina, não as atualizações do Ubuntu do dia."""
    debs = []
    for nome, versao in quais.items():
        _, _, postinst, sinal = PACOTES[nome]
        debs.append(montar_deb(nome, versao, postinst, sinal, REPO + "/pool"))
    escrever(REPO + "/Packages", indice(debs, REPO))
    fonte = "http://127.0.0.1:9/teste ./" if sem_rede else f"file:{REPO} ./"
    escrever(REPO + "/partes/teste.list", f"deb [trusted=yes] {fonte}\n")


def usuario():
    with open(RUN + "/usuario", encoding="utf-8") as f:
        return f.read().strip()


def do_usuario(*args):
    nome = usuario()
    uid = sh("id", "-u", nome).stdout.strip()
    return sh("runuser", "-u", nome, "--", "env", f"XDG_RUNTIME_DIR=/run/user/{uid}", *args)


def preparar(nome):
    for u in ("virtualbox-guest-utils", "vboxadd-service", "vboxservice"):      # acertariam o relógio pelo do PC
        sh("systemctl", "stop", u)
    sh("timedatectl", "set-ntp", "false")
    escrever(RUN + "/usuario", nome + "\n")
    escrever(APT_CONF, f'Dir::Etc::sourcelist "/dev/null";\nDir::Etc::sourceparts "{REPO}/partes";\n')
    debs = [montar_deb(n, antes, "exit 0", "ok", RUN + "/base") for n, (antes, *_) in PACOTES.items()]
    r = sh("dpkg", "-i", *debs)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    escrever(FUMACA, f"#!/bin/sh\n# do testar-rotinas\ngrep -qx ok {SINAL} || {{ echo 'o pacote de teste quebrou'; exit 1; }}\n", 0o755)
    for rotina in MINUTOS:
        escrever(f"{BASE}/run/systemd/system/gros-agent-{rotina}.timer.d/50-teste.conf", "[Timer]\nRandomizedDelaySec=0\nAccuracySec=1s\n")
    falsificar_claude()
    escrever(f"{BASE}/run/systemd/user/gros-agent-higiene-ros.timer.d/50-teste.conf", "[Timer]\nRandomizedDelaySec=0\nAccuracySec=1s\n")
    do_usuario("systemctl", "--user", "daemon-reload")
    do_usuario("systemctl", "--user", "restart", "gros-agent-higiene-ros.timer")
    # a contagem começa do zero: as rotinas podem ter rodado desde a instalação
    for arq in glob.glob(BASE + "/var/log/gros/agent/execucoes/*.json"):
        os.unlink(arq)
    sh("systemctl", "daemon-reload")
    r = sh("systemctl", "restart", *[f"gros-agent-{x}.timer" for x in MINUTOS])
    return {"timers": r.returncode == 0, "erro": r.stderr[-400:], "snapper": sh("snapper", "-c", "root", "list").returncode == 0}


def falsificar_claude():
    """Sem login de verdade em VM nenhuma: quem atende no /usr/bin/claude é o de mentira, no modo que a rodada pedir."""
    combinar_ia("sem-login")
    escrever(LOG_IA, "", 0o666)
    texto = CLAUDE_FALSO.replace("PEDIDO", PEDIDO_IA).replace("LOG", LOG_IA)
    if BASE or not os.path.exists(CLAUDE):
        escrever(CLAUDE, texto, 0o755)
        return
    escrever(FALSO, texto, 0o755)
    r = sh("mount", "--bind", FALSO, os.path.realpath(CLAUDE))
    if r.returncode != 0:
        raise RuntimeError("não consegui pôr o Claude de mentira: " + r.stderr)


def combinar_ia(modo):
    escrever(PEDIDO_IA, json.dumps({"modo": modo}))


def conversas():
    try:
        with open(LOG_IA, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def do_dono():
    """As rotinas do dono com o PC na tela de login (13B). A serial do roteiro também é um login; por isso o que vale é a
    ordem: o systemd do dono subiu antes da primeira sessão dele."""
    nome = usuario()
    uid = sh("id", "-u", nome).stdout.strip()

    def segundos(*args):
        v = sh(*args).stdout.strip()
        return int(v) / 1e6 if v.isdigit() else None
    subiu = segundos("systemctl", "show", f"user@{uid}.service", "-P", "ActiveEnterTimestampMonotonic")
    logins = []
    for linha in sh("loginctl", "list-sessions", "--no-legend").stdout.splitlines():
        s = linha.split()[0]
        p = dict(x.split("=", 1) for x in sh("loginctl", "show-session", s, "-p", "Name", "-p", "Class", "-p", "TimestampMonotonic")
                 .stdout.splitlines() if "=" in x)
        if p.get("Name") == nome and p.get("Class") == "user" and p.get("TimestampMonotonic", "").isdigit():
            logins.append(int(p["TimestampMonotonic"]) / 1e6)

    def unidade(u, campo):
        return do_usuario("systemctl", "--user", "show", "-P", campo, u).stdout.strip()
    try:
        with open(f"{BASE}/home/{nome}/.local/state/gros/rotinas/execucoes/higiene-ros.json", encoding="utf-8") as f:
            completa = json.load(f).get("completa")
    except (OSError, ValueError):
        completa = None
    return {"linger": sh("loginctl", "show-user", nome, "-P", "Linger").stdout.strip(), "subiu_s": subiu, "logins_s": sorted(logins),
            "area_de_trabalho": unidade("graphical-session.target", "ActiveState"), "higiene_completa": completa,
            "remoto_rodou": unidade("gros-remote.service", "ExecMainStartTimestamp"),
            "extensoes_rodou": unidade("gros-vscode-extensoes.service", "ExecMainStartTimestamp"),
            "falhas": [l.split()[0] for l in do_usuario("systemctl", "--user", "--failed", "--no-legend", "--plain").stdout.splitlines() if l.split()],
            "no_ar": [l.split()[0] for l in do_usuario("systemctl", "--user", "list-units", "--state=active", "--no-legend", "--plain",
                                                       "--type=service,timer,path").stdout.splitlines() if l.split()]}


def registros():
    out = []
    for arq in glob.glob(REGISTROS):
        with open(arq, encoding="utf-8", errors="replace") as f:
            for linha in f:
                try:
                    r = json.loads(linha)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("tipo") == "rotina":
                    out.append(r)
    return out


def ir_para(quando):
    r = sh("date", "-s", quando.strftime("%Y-%m-%d %H:%M:%S"))
    if r.returncode != 0:
        raise RuntimeError("não consegui mudar o relógio: " + r.stderr)


def alvo(agora, dias, hora, minuto):
    """3 s antes de hora:minuto, `dias` dias depois de hoje."""
    d = (agora + timedelta(days=dias)).replace(hour=hora, minute=minuto, second=0, microsecond=0)
    return d - timedelta(seconds=3)


def esperar_servico(unidade, teto=3000, rodar=sh):
    """Depois da hora do timer: espera a unidade terminar (ela pode ser pulada na hora pelo ExecCondition)."""
    time.sleep(0.1 if BASE else 8)
    fim = time.monotonic() + teto
    while time.monotonic() < fim:
        if rodar("systemctl", *(["--user"] if rodar is do_usuario else []), "is-active", unidade).stdout.strip() not in ("active", "activating", "deactivating"):
            return True
        time.sleep(3)
    return False


def fatos():
    v = {}
    for nome in PACOTES:
        r = sh("dpkg-query", "-W", "-f", "${Version} ${db:Status-Status}", nome)
        v[nome] = r.stdout.strip()
    return {"versoes": v, "dpkg_audit": sh("dpkg", "--audit").stdout.strip()[:400],
            "fumaca": sh(FUMACA).returncode,
            "falhas": [l.split()[0] for l in sh("systemctl", "--failed", "--no-legend", "--plain").stdout.splitlines()
                       if l.split() and l.split()[0].startswith("gros-")],
            "data": datetime.now().isoformat(timespec="minutes")}


def rodada(p):
    """p: {nome, dias, hora, oferta: {pacote: versão}, sem_rede, mensageiro, ia: modo do Claude de mentira, dono: confere
    também as rotinas do dono}"""
    antes, falou = {r.get("id") for r in registros()}, len(conversas())
    combinar_ia(p.get("ia", "sem-login"))
    inicio = None
    if "oferta" in p or p.get("sem_rede"):
        oferecer(p.get("oferta", {}), p.get("sem_rede", False))
    if p.get("sem_rede"):
        sh("nmcli", "networking", "off")
    terminou = {}
    try:
        for i, rotina in enumerate(sorted(MINUTOS, key=MINUTOS.get)):
            ir_para(alvo(datetime.now(), p.get("dias", 1) if i == 0 else 0, p.get("hora", 2), MINUTOS[rotina]))
            terminou[rotina] = esperar_servico(f"gros-agent-{rotina}.service")
            if i == 0 and p.get("dono"):
                ir_para(alvo(datetime.now(), 0, p.get("hora", 2), MINUTO_HIGIENE))
                inicio = time.time()
                terminou["higiene-ros"] = esperar_servico("gros-agent-higiene-ros.service", rodar=do_usuario)
        if p.get("mensageiro"):
            do_usuario("systemctl", "--user", "start", "gros-agent-mensageiro.service")
    finally:
        if p.get("sem_rede"):
            sh("nmcli", "networking", "on")
    novos = [{k: r.get(k) for k in ("rotina", "nivel", "resumo", "ts", "pedir_ia", "relatorio")} for r in registros()
             if r.get("id") not in antes]
    # os registros do mensageiro ficam no arquivo do uid dele; registros() já lê todos
    extra = {"dono": {**do_dono(), "inicio": inicio}} if p.get("dono") else {}
    return {"nome": p["nome"], "terminou": terminou, "registros": novos, "conversas": conversas()[falou:], **extra, **fatos()}


def limpar():
    for arq in (APT_CONF, FUMACA):
        if os.path.exists(arq):
            os.unlink(arq)
    if not BASE:
        sh("umount", os.path.realpath(CLAUDE))                               # sem montagem, só reclama
    if os.path.isfile(CLAUDE) and "do testar-rotinas" in open(CLAUDE, encoding="utf-8", errors="replace").read(200):
        os.unlink(CLAUDE)
    sh("dpkg", "--purge", *PACOTES)
    for rotina in MINUTOS:
        sh("rm", "-rf", f"{BASE}/run/systemd/system/gros-agent-{rotina}.timer.d")
    sh("rm", "-rf", REPO, RUN + "/deb", RUN + "/base", f"{BASE}/run/systemd/user/gros-agent-higiene-ros.timer.d")
    sh("systemctl", "daemon-reload")
    sh("systemctl", "restart", *[f"gros-agent-{x}.timer" for x in MINUTOS])
    do_usuario("systemctl", "--user", "daemon-reload")
    sh("timedatectl", "set-ntp", "true")
    return {"limpo": True}


def main():
    acao, saida = sys.argv[1], sys.argv[3]
    try:
        feito = {"preparar": lambda: preparar(sys.argv[2]), "rodada": lambda: rodada(json.loads(sys.argv[2])),
                 "limpar": limpar}[acao]()
    except Exception as e:  # noqa: BLE001 — quem lê é o roteiro, do outro lado da serial
        feito = {"quebrou": f"{type(e).__name__}: {e}"}
    escrever(saida + ".novo", json.dumps(feito, ensure_ascii=False))
    os.replace(saida + ".novo", saida)
    return 1 if "quebrou" in feito else 0


if __name__ == "__main__":
    sys.exit(main())
