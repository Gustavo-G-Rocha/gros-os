"""Um Kubuntu de mentira para o tests/test_instalar.py: faz o papel de apt-get, snap, snapper... com o estado num JSON
(e os pacotes num texto, que o kubuntu_falso.sh também lê). Cada programa é um atalho que chama este arquivo com o nome
dele na frente.

    kubuntu_falso.py PROGRAMA ARGUMENTOS...        (variáveis FALSO = pasta do estado, GROS_RAIZ = raiz de mentira)
"""
import json
import os
import re
import shutil
import subprocess
import sys

PASTA, RAIZ = os.environ["FALSO"], os.environ["GROS_RAIZ"]
ARQ = os.path.join(PASTA, "estado.json")
prog, args = sys.argv[1], sys.argv[2:]
with open(ARQ, encoding="utf-8") as f:
    E = json.load(f)
with open(os.path.join(PASTA, "pacotes"), encoding="utf-8") as f:
    P = dict(linha.split() for linha in f)
with open(os.path.join(PASTA, "chamadas"), "a", encoding="utf-8") as f:
    f.write(" ".join([prog, *args]).replace("\n", " ") + "\n")


def sair(cod=0, texto=""):
    with open(ARQ, "w", encoding="utf-8") as f:
        json.dump(E, f)
    with open(os.path.join(PASTA, "pacotes"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{n} {v}\n" for n, v in P.items())
    if texto:
        print(texto)
    sys.exit(cod)


def planejar(nomes):
    linhas = []
    for n in nomes:
        if n.endswith("-"):
            if n[:-1] in P:
                linhas.append(f"Purg {n[:-1]} [{P[n[:-1]]}]")
            continue
        if n not in E["candidatos"]:
            sair(100, f"E: Unable to locate package {n}")
        nova, velha = E["candidatos"][n], P.get(n)
        if velha != nova:
            linhas.append(f"Inst {n} " + (f"[{velha}] " if velha else "") + f"({nova} GROS:resolute [amd64])")
            linhas += E["junto"].get(n, [])
    return linhas


def aplicar(linhas):
    for linha in linhas:
        acao, nome, resto = linha.split(" ", 2)
        if acao == "Inst":
            P[nome] = re.search(r"\((\S+)", resto).group(1)
        else:
            P.pop(nome, None)


def apt():
    limpos, i = [], 0
    while i < len(args):
        if args[i] == "-o":
            i += 2
            continue
        limpos.append(args[i])
        i += 1
    verbo = next(a for a in limpos if not a.startswith("-"))
    nomes = [a for a in limpos[limpos.index(verbo) + 1:] if not a.startswith("-")]
    if verbo == "update":
        sair(E["update"], "Err:1 http://archive.ubuntu.com resolute" if E["update"] else "")
    if verbo == "autoremove":
        sair(0, "\n".join(f"Remv {p} [1]" for p in E["orfaos"] + (E["orfaos_novos"] if "gros-lite" in P else [])))
    if verbo == "purge":
        aplicar(planejar([n + "-" for n in nomes]))
    if verbo == "install":
        linhas = planejar(nomes)
        if "-s" in limpos:
            sair(0, "\n".join(linhas))
        if "--assume-no" in limpos:
            sair(1, f"Need to get {E['baixa']} of archives.\nAfter this operation, 7,300 MB of additional disk space will be used.\nAbort.")
        if "--download-only" in limpos:
            sair(E["baixar"], "E: Failed to fetch" if E["baixar"] else "")
        aplicar(linhas)
        if "gros-lite" in P:
            shutil.copytree(os.path.join(PASTA, "chega-com-o-gros"), RAIZ, dirs_exist_ok=True)
    sair()


def snap():
    S = E["snaps"]
    if args[0] == "list" and S:
        sair(0, "Name Version Rev Tracking Publisher Notes\n" + "\n".join(f"{n} 1 1 latest x {nota}" for n, nota in S.items()))
    if args[0] == "remove":
        nome = args[-1]
        if nome in E["snap_preso"] or (S[nome] != "-" and "-" in S.values()):
            sair(1, f"error: cannot remove {nome}")
        del S[nome]
        shutil.rmtree(os.path.join(RAIZ, "home/ana/snap", nome), ignore_errors=True)       # como o de verdade
    sair()


def snapper():
    resto = [a for a in args if a not in ("--no-dbus", "-c", "root")]
    if resto[0] == "create-config":
        os.makedirs(os.path.join(RAIZ, "etc/snapper/configs"), exist_ok=True)
        open(os.path.join(RAIZ, "etc/snapper/configs/root"), "w").close()
        sair(E["snapper"])
    if resto[0] == "create":
        E["snapshots"].append(resto[resto.index("--description") + 1])
        sair(0, str(len(E["snapshots"])))
    sair(0, "number | description\n-------+----\n" + "\n".join(f"{i} | {d}" for i, d in enumerate(["current", *E["snapshots"]])))


def flatpak():
    if args[0] == "remote-ls":
        sair(0, "org.exemplo.Um\t100.0\u00a0MB\t1.5\u00a0GB\norg.exemplo.Outro\t9.0\u00a0GB\t9.0\u00a0GB")
    sair()


def gros():
    if args[1] == "list":
        sair(0, "\n".join(f"flatpak  FALTA      {a}  (gros-lite)" for a in E["apps"]) or "nenhum metapacote instalado pede Flatpak ou pipx.")
    E["apps"] = []
    sair()


if prog == "runuser":
    sair_com = args[args.index("env") + 1:]
    amb = dict(a.split("=", 1) for a in sair_com[:3])
    sys.exit(subprocess.run(["bash", "-c", 'exec "$@"', "x", *sair_com[3:]], env={**os.environ, **amb}).returncode)
RESPOSTAS = {"apt-get": apt, "snap": snap, "snapper": snapper, "flatpak": flatpak, "gros": gros}
SIMPLES = {"apt-cache": "Package: nvidia\nModaliases: nvidia(pci:v000010DEd00001F82sv*sd*bc03sc*i*)",
           "modinfo": "Canonical Ltd. Kernel Module Signing"}
if prog in RESPOSTAS:
    RESPOSTAS[prog]()
sair(0, SIMPLES.get(prog, ""))
