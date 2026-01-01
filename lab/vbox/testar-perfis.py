#!/usr/bin/env python3
"""Perfis Operador e Dev do Claude (ADR 0020) num GROS instalado em VM: a pasta do Operador nascida no boot, o login do
Plasma, o AppArmor do kernel da ISO e o isolamento do Claude Code. Sem login do Claude (API de mentira, dentro da VM).

    python lab/vbox/instalar-iso.py ISO --nome inst --manter     # primeiro: a VM instalada
    python lab/vbox/testar-perfis.py inst [--manter]
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import importlib.util
import re
import sys
import time
from pathlib import Path

from roteiro import Parou, Roteiro, vm

_spec = importlib.util.spec_from_file_location("instalar_iso", Path(__file__).with_name("instalar-iso.py"))
instalar_iso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(instalar_iso)
USUARIO, SENHA = instalar_iso.USUARIO, instalar_iso.SENHA
PROVA = Path(__file__).resolve().parents[2] / "tests" / "perfis-claude-code.py"
PASTA = "/var/lib/gros/agent/trabalho"

CHECAGENS = [
    ("a pasta do Operador nasceu no boot, root:sudo 3770", f"stat -c %U:%G:%a {PASTA} | grep -x root:sudo:3770", True),
    ("o usuário entra na pasta", f"cd {PASTA} && touch x && rm x", True),
    ("a conta criada pelo instalador já tem o isolamento", "grep -c strictAllowlist ~/.claude/settings.json", True),
    ("o login do Plasma passou pelo padrao-dev", "ls -l ~/.local/state/gros/perfil-dev", True),
    ("AppArmor ligado, e o bwrap do Ubuntu como veio", "aa-enabled && ! test -e /etc/apparmor.d/local/bwrap-userns-restrict", True),
    ("o claude abre no perfil que o boot carregou",
     "sh -c 'claude --version >/dev/null & sleep 0.05; cat /proc/$!/attr/apparmor/current' | grep '^gros-claude '", True),
    ("gros doctor: isolamento de pé", "gros doctor | grep 'isolamento do Claude' | tee /dev/stderr | grep -q 'gravam só'", True),
]


def mandar(r: Roteiro, arquivo: Path, destino: str) -> None:
    """Leva um arquivo pela serial, em pedaços que cabem numa linha do terminal, e confere o resumo."""
    dados = arquivo.read_bytes().replace(b"\r\n", b"\n")
    texto = base64.b64encode(gzip.compress(dados, 9)).decode()
    for _ in range(3):
        r.sh(f": > {destino}.b64", 60)
        for i in range(0, len(texto), 1500):
            r.sh(f"printf %s {texto[i:i + 1500]} >> {destino}.b64", 60)
        cod, _saida = r.sh(f"base64 -d {destino}.b64 | gunzip > {destino} && echo '{hashlib.sha256(dados).hexdigest()}  {destino}' | "
                           "sha256sum -c", 60)
        if cod == 0:
            return
    raise Parou(f"não consegui copiar {arquivo.name} para a VM")


def entrar(r: Roteiro) -> None:
    r.girar_serial()
    if vm("estado", r.nome).stdout.strip() == "running":
        vm("desligar", r.nome, "--forcar", checar=False)
        time.sleep(3)
    vm("ligar", r.nome)
    r.entrar_pela_serial(USUARIO, SENHA)
    r.sh(f"echo '{SENHA}' | sudo -S -v 2>/dev/null; true", 60)
    r.esperar_ate("pgrep -f sddm-greeter >/dev/null", 180)
    time.sleep(10)
    r.digitar(SENHA)
    r.tecla("enter")
    if not r.esperar_plasma(USUARIO, 300):
        raise Parou("a sessão do Plasma não abriu")
    r.esperar_ate("test -e ~/.local/state/gros/perfil-dev", 90)


def provar(r: Roteiro) -> None:
    mandar(r, PROVA, "/tmp/perfis.py")
    cod, saida = r.sh(f"echo '{SENHA}' | sudo -S -p '' python3 /tmp/perfis.py --maquina-descartavel --instalado 2>&1", 900)
    for resultado, nome in re.findall(r"^ *(ok|FALHA) +(.+?)\r?$", saida, re.M):
        r.anotar(nome, resultado == "ok", "" if resultado == "ok" else saida)
    r.anotar("a prova foi até o fim", cod == 0 and "tudo certo" in saida, saida)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nome", help="VM já instalada pelo instalar-iso.py --manter")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
    a = ap.parse_args()
    r = Roteiro(f"Perfis do Claude — {a.nome}", a.nome)
    try:
        entrar(r)
        r.checar(CHECAGENS)
        provar(r)
    except Parou as e:
        r.marco(f"interrompido: {e}")
        r.ok = False
    finally:
        r.captura("final")
        r.relatorio()
        if not a.manter:
            vm("destruir", r.nome, checar=False)
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
