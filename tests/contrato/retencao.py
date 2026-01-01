#!/usr/bin/python3 -I
"""Prova da versão retida do Claude Code (ADR 0021), com o apt de verdade: roda DENTRO da caixa, como root.

Um servidor http local faz o papel de downloads.claude.ai (a caixa não tem rede) e serve só a lista de versões. As
preferências são as que o gros-repos instalou e uma segunda, gerada pelo mesmo código com o número trocado.
    retencao.py APROVADA PREFERENCIA-COM-A-NOVA
"""
import http.server
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

if not Path("/etc/gros-contrato").exists():
    sys.exit("retencao.py: só dentro da caixa do contrato (mexe no /etc/hosts e no estado do dpkg)")

APROVADA, OUTRA = sys.argv[1], Path(sys.argv[2])
NOVA = "99.0.0-1"                       # a que o fornecedor publicou depois
PREF = Path("/etc/apt/preferences.d/gros-claude-code")
SITE, LISTAS = Path("/tmp/site"), Path("/tmp/listas")
BASE = "claude-code/apt/stable/dists/stable"


def publicar(*versoes):
    d = SITE / BASE / "main/binary-amd64"
    d.mkdir(parents=True, exist_ok=True)
    (d / "Packages").write_text("".join(
        f"Package: {p}\nVersion: {v}\nArchitecture: amd64\nMaintainer: x\nFilename: pool/{p}_{v}.deb\nSize: 1\nSHA256: {'0' * 64}\nDescription: x\n\n"
        for v in versoes for p in ("claude-code", "intruso")))
    (SITE / BASE / "Release").write_text("Origin: Anthropic\nSuite: stable\nCodename: stable\nComponents: main\nArchitectures: amd64\n")


def instalada(versao):
    """Marca o claude-code como instalado (ou não) no estado do dpkg, sem baixar nada."""
    st = Path("/var/lib/dpkg/status")
    blocos = [b for b in st.read_text().split("\n\n") if b.strip() and not b.startswith("Package: claude-code\n")]
    if versao:
        blocos.append(f"Package: claude-code\nStatus: install ok installed\nMaintainer: x\nArchitecture: amd64\nVersion: {versao}\nDescription: x")
    st.write_text("\n\n".join(blocos) + "\n\n")


def candidato(pacote="claude-code"):
    op = ["-o", "Dir::Etc::SourceList=/tmp/fonte.list", "-o", "Dir::Etc::SourceParts=/dev/null", "-o", f"Dir::State::Lists={LISTAS}", "-o", "APT::Sandbox::User=root"]
    shutil.rmtree(LISTAS, ignore_errors=True)             # duas publicações no mesmo segundo: o apt acharia que nada mudou
    (LISTAS / "partial").mkdir(parents=True)
    a = subprocess.run(["/usr/bin/apt-get", *op, "update", "-qq"], capture_output=True, text=True)
    if a.returncode:
        sys.exit(f"retencao.py: apt-get update falhou: {a.stderr[-400:]}")
    t = subprocess.run(["/usr/bin/apt-cache", *op, "policy", pacote], capture_output=True, text=True, check=True).stdout
    return next((l.split(":", 1)[1].strip() for l in t.splitlines() if "Candidate:" in l), "sem candidato").replace("(none)", "sem candidato")


def main():
    SITE.mkdir(exist_ok=True)
    Path("/etc/hosts").write_text("127.0.0.1 localhost downloads.claude.ai\n")
    Path("/tmp/fonte.list").write_text("deb [trusted=yes arch=amd64] http://downloads.claude.ai/claude-code/apt/stable stable main\n")

    class Quieto(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=str(SITE))

        def log_message(self, *_):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 80), Quieto)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    linhas, retida, velha = [], PREF.read_text(), "0.0.1-1"

    def caso(diz, espera, inst=None, pref=retida, versoes=(velha, APROVADA, NOVA), pacote="claude-code"):
        PREF.write_text(pref) if pref else PREF.unlink(missing_ok=True)
        publicar(*versoes)
        instalada(inst)
        obtido = candidato(pacote)
        linhas.append({"diz": diz, "espera": espera, "obtido": obtido, "ok": obtido == espera})
        print(f"  {'ok   ' if obtido == espera else 'FALHA'} {diz}: esperava {espera}, veio {obtido}", flush=True)

    caso("saiu versão maior, máquina nova: a candidata é a aprovada", APROVADA)
    caso("saiu versão maior, aprovada já instalada: fica nela", APROVADA, inst=APROVADA)
    caso("instalada antiga: sobe só até a aprovada", APROVADA, inst=velha)
    caso("trocado o número no distro.conf: a nova vira candidata", NOVA, inst=APROVADA, pref=OUTRA.read_text())
    caso("a aprovada sumiu do repositório, aprovada instalada: não troca", APROVADA, inst=APROVADA, versoes=(velha, NOVA))
    caso("a aprovada sumiu, antiga instalada: não troca", velha, inst=velha, versoes=(velha, NOVA))
    caso("a aprovada sumiu, máquina nova: ainda há candidata", NOVA, versoes=(velha, NOVA))
    caso("urgência: a nova foi instalada pelo número; não volta para trás", NOVA, inst=NOVA)
    caso("outro pacote no mesmo repositório continua barrado", "sem candidato", pacote="intruso")
    caso("contraprova: sem o arquivo de preferências a nova entra sozinha", NOVA, inst=APROVADA, pref=None)
    Path("/contrato/saida").mkdir(parents=True, exist_ok=True)
    Path("/contrato/saida/retencao.json").write_text(json.dumps({"linhas": linhas}, ensure_ascii=False))


main()
