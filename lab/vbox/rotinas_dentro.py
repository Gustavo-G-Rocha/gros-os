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
CLAUDE = BASE + "/usr/local/bin/claude"
PACOTES = {                    # nome -> (versão instalada antes, versão oferecida, postinst da oferecida, sinal dentro dela)
    "teste-rotinas-bom": ("1", "2", "exit 0", "ok"),
    "teste-rotinas-postinst": ("1", "2", "echo 'postinst quebrado de proposito' >&2; exit 1", "ok"),
    "teste-rotinas-fumaca": ("1", "2", "exit 0", "quebrado"),
}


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
    if sh("sh", "-c", "command -v claude").returncode != 0:                    # sem Claude Code: um que nunca entrou
        escrever(CLAUDE, "#!/bin/sh\n# do testar-rotinas\n[ \"$1 $2\" = \"auth status\" ] && { echo '{\"loggedIn\": false, "
                 "\"authMethod\": \"none\"}'; exit 1; }\necho \"$*\" >> /var/tmp/teste-rotinas-claude.log; exit 1\n", 0o755)
    # a contagem começa do zero: as rotinas podem ter rodado desde a instalação
    for arq in glob.glob(BASE + "/var/log/gros/agent/execucoes/*.json"):
        os.unlink(arq)
    sh("systemctl", "daemon-reload")
    r = sh("systemctl", "restart", *[f"gros-agent-{x}.timer" for x in MINUTOS])
    return {"timers": r.returncode == 0, "erro": r.stderr[-400:], "snapper": sh("snapper", "-c", "root", "list").returncode == 0}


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


def esperar_servico(unidade, teto=3000):
    """Depois da hora do timer: espera a unidade terminar (ela pode ser pulada na hora pelo ExecCondition)."""
    time.sleep(0.1 if BASE else 8)
    fim = time.monotonic() + teto
    while time.monotonic() < fim:
        if sh("systemctl", "is-active", unidade).stdout.strip() not in ("active", "activating", "deactivating"):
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
    """p: {nome, dias, hora, oferta: {pacote: versão}, sem_rede, mensageiro}"""
    antes = {r.get("id") for r in registros()}
    if "oferta" in p or p.get("sem_rede"):
        oferecer(p.get("oferta", {}), p.get("sem_rede", False))
    if p.get("sem_rede"):
        sh("nmcli", "networking", "off")
    terminou = {}
    try:
        for i, rotina in enumerate(sorted(MINUTOS, key=MINUTOS.get)):
            ir_para(alvo(datetime.now(), p.get("dias", 1) if i == 0 else 0, p.get("hora", 2), MINUTOS[rotina]))
            terminou[rotina] = esperar_servico(f"gros-agent-{rotina}.service")
        if p.get("mensageiro"):
            do_usuario("systemctl", "--user", "start", "gros-agent-mensageiro.service")
    finally:
        if p.get("sem_rede"):
            sh("nmcli", "networking", "on")
    novos = [{k: r.get(k) for k in ("rotina", "nivel", "resumo", "ts", "pedir_ia", "relatorio")} for r in registros()
             if r.get("id") not in antes]
    # os registros do mensageiro ficam no arquivo do uid dele; registros() já lê todos
    return {"nome": p["nome"], "terminou": terminou, "registros": novos, **fatos()}


def limpar():
    for arq in (APT_CONF, FUMACA):
        if os.path.exists(arq):
            os.unlink(arq)
    if os.path.isfile(CLAUDE) and "do testar-rotinas" in open(CLAUDE, encoding="utf-8", errors="replace").read(200):
        os.unlink(CLAUDE)
    sh("dpkg", "--purge", *PACOTES)
    for rotina in MINUTOS:
        sh("rm", "-rf", f"{BASE}/run/systemd/system/gros-agent-{rotina}.timer.d")
    sh("rm", "-rf", REPO, RUN + "/deb", RUN + "/base")
    sh("systemctl", "daemon-reload")
    sh("systemctl", "restart", *[f"gros-agent-{x}.timer" for x in MINUTOS])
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
