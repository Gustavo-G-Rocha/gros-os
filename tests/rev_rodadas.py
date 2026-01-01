#!/usr/bin/env python3
"""Conferência: as rodadas novas do roteiro da VM (rotinas_dentro.py de verdade) com systemd, timers e relógio de verdade."""
import importlib.util, json, os, sys, time, glob, subprocess
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "lab/vbox"))
def carregar(nome, arq):
    s = importlib.util.spec_from_file_location(nome, arq); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
ia = carregar("com_ia", RAIZ / "tests/atualizacao-com-ia.py")
d = carregar("rotinas_dentro", RAIZ / "lab/vbox/rotinas_dentro.py")
r = carregar("testar_rotinas", RAIZ / "lab/vbox/testar-rotinas.py")
sh = ia.sh
mono, real = time.monotonic(), time.time()
for n in sh("getent", "group", "sudo").stdout.strip().split(":")[-1].split(","):
    sh("gpasswd", "-d", n, "sudo")
sh("sed", "-i", "/^XDG_/d", "/etc/environment")
sh("useradd", "-m", "-s", "/bin/bash", "-G", "sudo", "dona")
ia.instalar()
sh("loginctl", "enable-linger", "dona"); time.sleep(5)
print("linger:", sh("loginctl", "show-user", "dona", "-P", "Linger", "-P", "State").stdout.split())
for arq in glob.glob("/usr/lib/gros/rotinas/fumaca.d/*"): os.unlink(arq)
d.escrever("/usr/bin/snapper", ia.SNAPPER, 0o755); d.escrever("/etc/snapper/configs/root", "")
por = {p["nome"]: p for p in r.RODADAS}
try:
    print("preparar:", d.preparar("dona"))
    for nome in sys.argv[1].split(","):
        f = {"nome": nome, **d.rodada(por[nome])}
        print(f"\n=== rodada {nome}  (relógio: {time.strftime('%d/%m %H:%M:%S')})")
        for desc, ok, _ in r.avaliar(f): print("  ok   " if ok else "  FALHA", desc)
        print("  registros:", [(x["rotina"], x["nivel"], x["resumo"], x["ts"]) for x in f["registros"]])
        if "dono" in f:
            q = f["dono"]; print("  dono:", {k: q[k] for k in ("linger", "subiu_s", "logins_s", "area_de_trabalho", "falhas")})
            for k in ("inicio", "higiene_completa"): print("   ", k, q[k] and time.strftime("%d/%m %H:%M:%S", time.localtime(q[k])))
        for a in glob.glob("/var/log/gros/agent/execucoes/atual*.json"): print("  execucao:", open(a).read()[:400])
finally:
    sh("date", "-s", "@%d" % (real + time.monotonic() - mono))
    print("\njournal da higiene:"); print(sh("journalctl", "_SYSTEMD_USER_UNIT=gros-agent-higiene-ros.service", "-n", "30", "--no-pager", "-o", "short").stdout[-2500:])
    print("journal da atualizacao:"); print(sh("sh", "-c", "journalctl -u gros-agent-atualizacao-semanal.service --no-pager -o short | grep -iE 'pulada|Started|Finished|Skipped|RESULTADO|não rodou' | tail -30").stdout[-3500:])
