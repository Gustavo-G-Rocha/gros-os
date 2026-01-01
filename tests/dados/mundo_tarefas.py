#!/usr/bin/python3 -IS
"""Um Ubuntu de mentira para testar as tarefas (tests/test_tarefas.py): um programa só, com o nome de cada comando.

systemctl liga os serviços de verdade (o ExecStart da unidade, com /etc e /var trocados pela raiz de teste); apt e
dpkg guardam os pacotes num JSON e escrevem o history.log. MUNDO = pasta da raiz; estado em MUNDO/.estado.json.
"""
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

R = Path(__file__).resolve().parent.parent          # .../raiz/bin/<comando>
EST = R / ".estado.json"
E = json.loads(EST.read_text())
eu, args = Path(sys.argv[0]).name, sys.argv[1:]
UNIDADES = R / "etc/systemd/system"


def salvar():
    EST.write_text(json.dumps(E))


def sai(texto="", cod=0):
    if texto:
        print(texto)
    salvar()
    sys.exit(cod)


# ---------------------------------------------------------------- systemd

def traduzir(texto):
    return re.sub(r"(?<![\w.}])/(etc|var|usr/local)/", lambda m: f"{R}/{m.group(1)}/", texto)


def vivo(u):
    s = E["servicos"].get(u, {})
    if s.get("oneshot"):
        return s["ok"]
    try:
        return bool(s.get("pid")) and Path(f"/proc/{s['pid']}/stat").read_text().split(") ")[1][0] != "Z"
    except OSError:
        return False


def parar(u):
    if vivo(u) and E["servicos"][u].get("pid"):
        os.killpg(E["servicos"][u]["pid"], signal.SIGKILL)
    E["servicos"].pop(u, None)


def ligar(u):
    import subprocess                       # só aqui: estes comandos são chamados centenas de vezes
    parar(u)
    texto = (UNIDADES / u).read_text()
    cmd = traduzir(re.search(r"^ExecStart=(.*)$", texto, re.M).group(1)).split()
    if cmd[0].startswith(str(R)):                                     # o script também fala em /etc e /var
        copia = R / ".rodando" / u
        copia.parent.mkdir(exist_ok=True)
        copia.write_text(traduzir(Path(cmd[0]).read_text()))
        cmd = ["sh", str(copia), *cmd[1:]]
    with open(R / f".log-{u}", "ab") as log:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    if "Type=oneshot" in texto:
        E["servicos"][u] = {"oneshot": True, "ok": p.wait() == 0}
        return
    E["servicos"][u] = {"pid": p.pid, "tentou": True}
    time.sleep(0.4)
    p.poll()


def systemctl():
    a = [x for i, x in enumerate(args) if not x.startswith("-") and (i == 0 or args[i - 1] != "-p")]
    verbo, unidades = a[0], [x if "." in x else x + ".service" for x in a[1:]]
    u = unidades[0] if unidades else ""
    ligada = u in E["ligadas"]
    falhou = u in E["servicos"] and not vivo(u)
    if verbo == "is-active":
        sai(cod=0 if vivo(u) else 3)
    if verbo == "is-failed":
        sai(cod=0 if falhou else 1)
    if verbo == "is-enabled":
        sai(cod=0 if ligada else 1)
    if verbo == "cat":
        sai((UNIDADES / u).read_text())
    if verbo == "show":
        if not (UNIDADES / u).exists():
            sai("LoadState=not-found")
        sai(f"Id={u}\nDescription=Algo\nLoadState=loaded\nActiveState={'active' if vivo(u) else 'failed' if falhou else 'inactive'}\n"
            f"UnitFileState={'enabled' if ligada else 'disabled'}")
    if verbo == "list-units":
        for x in sorted(E["servicos"]):
            if vivo(x) and "--state=failed" not in args:
                print(f"{x} loaded active running Algo")
            elif not vivo(x):
                print(f"{x} loaded failed failed Algo")
        sai()
    if verbo in ("enable", "disable"):
        E["ligadas"] = sorted(set(E["ligadas"]) - {u} | ({u} if verbo == "enable" else set()))
        if "--now" in args:
            ligar(u) if verbo == "enable" else parar(u)
    elif verbo in ("start", "restart"):
        ligar(u)
    elif verbo in ("stop", "reset-failed"):
        parar(u)
    sai()


def journalctl():
    if "json" in args:
        sai()
    u = next((x.split("=")[1] for x in args if x.startswith("--unit=")), "")
    log = R / f".log-{u}"
    sai(log.read_text() if log.exists() else "")


def systemd_analyze():
    if args[0] == "time":
        sai("Startup finished in 3.0s (kernel) + 50.0s (userspace) = 53.0s \ngraphical.target reached after 50.0s in userspace.")
    sai("\n".join(f"41.0s {u}" for u, s in E["servicos"].items() if s.get("oneshot")) + "\n 2.0s ssh.service")


# ---------------------------------------------------------------- pacotes

def indice():
    p = R / "srv/repo-oficina/Packages"
    return {"robo-oficina": re.search(r"^Version: (.*)$", p.read_text(), re.M).group(1)} if p.exists() else {}


def apt_get():
    a = [x for i, x in enumerate(args) if not x.startswith("-") and (i == 0 or args[i - 1] != "-o")]
    verbo, nomes, seco = a[0], a[1:], "-s" in args
    P, L = E["pacotes"], E["listas"]
    if verbo == "update":
        L.update(indice())
        sai()
    if verbo == "install":
        faltam = [n for n in nomes if n not in L]
        if faltam:
            print(f"E: Unable to locate package {faltam[0]}", file=sys.stderr)
            sai(cod=100)
        entram = [x for n in nomes for x in [n, *E["depende"].get(n, [])] if x not in P]
        saem, sobem = [], []
    elif verbo in ("remove", "purge"):
        entram, saem, sobem = [], [n for n in nomes if n in P], []
    else:
        entram, saem, sobem = [], [], [n for n in P if n in L and L[n] != P[n]]
    for n in entram:
        print(f"Inst {n} ({L.get(n, '1')} Ubuntu:26.04/resolute [amd64])")
    for n in sobem:
        print(f"Inst {n} [{P[n]}] ({L[n]} local [all])")
    for n in saem:
        print(f"Remv {n} [{P[n]}]")
    if seco:
        sai()
    agora = time.strftime("%Y-%m-%d  %H:%M:%S")
    bloco = f"\nStart-Date: {agora}\nCommandline: apt-get {verbo} {' '.join(nomes)}\n"
    if entram:
        bloco += "Install: " + ", ".join(f"{n}:amd64 ({L.get(n, '1')})" for n in entram) + "\n"
    if sobem:
        bloco += "Upgrade: " + ", ".join(f"{n}:amd64 ({P[n]}, {L[n]})" for n in sobem) + "\n"
    if saem:
        bloco += "Remove: " + ", ".join(f"{n}:amd64 ({P[n]})" for n in saem) + "\n"
    if entram or sobem or saem:
        with open(R / "var/log/apt/history.log", "a") as f:
            f.write(bloco + f"End-Date: {agora}\n")
    P.update({n: L.get(n, "1") for n in entram + sobem})
    for n in saem:
        P.pop(n)
        (R / "bin" / n).unlink(missing_ok=True)
    if "htop" in entram:
        (R / "bin/htop").write_text("#!/bin/sh\necho 'htop 3.4.1'\n")
        (R / "bin/htop").chmod(0o755)
    sai()


def apt_cache():
    for n in [x for x in args[1:] if x != "--"]:
        print(f"{n}:\n  Installed: {E['pacotes'].get(n, '(none)')}\n  Candidate: {E['listas'].get(n, '(none)')}", flush=True)
        time.sleep(0.1)                     # como o de verdade, escreve aos poucos: quem fecha o cano cedo dá SIGPIPE
        print("  Version table:", flush=True)
    sai()


def apt():
    for n, v in E["pacotes"].items():
        if E["listas"].get(n, v) != v:
            print(f"{n}/local {E['listas'][n]} all [upgradable from: {v}]")
    sai()


def dpkg_query():
    if "Version" in args[2]:
        sai(E["pacotes"].get(args[3], ""), 0 if args[3] in E["pacotes"] else 1)
    if len(args) > 3:
        sai("ii " if args[3] in E["pacotes"] else "", 0 if args[3] in E["pacotes"] else 1)
    sai("\n".join(f"ii  {n}" for n in E["pacotes"]) + "\nrc  pacote-velho")


# ---------------------------------------------------------------- USB, tema, snapshots, gros

def modprobe():
    if "cp210x" in args and E["usb"]:
        porta = R / "dev/ttyUSB0"
        porta.unlink(missing_ok=True)
        if "-r" not in args:
            porta.parent.mkdir(exist_ok=True)
            porta.write_bytes((R / ".quadros").read_bytes())
    sai()


def systemd_run():
    E["usb"] = True
    sai()


def gros():
    if args[:1] == ["theme"]:
        E["tema"] = {"dark": "GrosDark", "light": "GrosLight"}[args[1]]
        E["auto"] = "false" if E["tema_fixo"] else "true"
        sai()
    os.execv(sys.executable, [sys.executable, os.environ["GROS_REPO"] + "/tools/gros/gros", *args])


def kreadconfig6():
    sai(E["auto"] if "AutomaticLookAndFeel" in args else E["tema"] if "ColorScheme" in args else "x")


def snapper():
    sai("number\n" + "\n".join(str(n) for n in range(E["snaps"] + 1)))


def snapshot_falso():
    if E["sem_snapshot"]:
        sai(cod=1)
    E["snaps"] += 1
    sai(str(E["snaps"]))


def sudo():
    a = [x for x in args]
    while a and a[0].startswith("-"):
        if a.pop(0) == "--":
            break
    while a and re.match(r"^\w+=", a[0]):
        a.pop(0)
    if not a:
        sys.exit(0)
    os.execvp(a[0], a)


def lsusb():
    sai("Bus 001 Device 002: ID 10c4:ea60 Silicon Labs" if E["usb"] else "", 0 if E["usb"] else 1)


COMANDOS = {"systemctl": systemctl, "journalctl": journalctl, "systemd-analyze": systemd_analyze, "apt-get": apt_get, "apt": apt,
            "apt-cache": apt_cache, "dpkg-query": dpkg_query, "dpkg": sai, "modprobe": modprobe, "modinfo": sai, "gros": gros,
            "systemd-run": systemd_run, "kreadconfig6": kreadconfig6, "snapper": snapper, "snapshot-falso": snapshot_falso,
            "sudo": sudo, "lsusb": lsusb, "udevadm": lambda: sai("ID_VENDOR_ID=10c4"), "logger": sai}
if __name__ == "__main__":
    COMANDOS[eu]()
