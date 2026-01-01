#!/usr/bin/env python3
"""As ferramentas do gros-mcp que mexem no sistema (ADR 0033), num GROS instalado em VM com btrfs, snapper e systemd de
verdade: instalar, ver a mudança, desfazer, escrever em /etc, não desligar sem clique e atualizar o sistema.

    python lab/vbox/instalar-iso.py ISO --nome inst --manter           # primeiro: a VM instalada
    python lab/vbox/testar-mcp-sistema.py inst [--manter] [--minutos 60]

Precisa de internet na VM. Leva de 15 min a 1 hora: a atualização do Ubuntu é de verdade. Sobe o agente da VM para o nível 3.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import time
from pathlib import Path

from roteiro import AQUI, Parou, Roteiro, vm

_spec = importlib.util.spec_from_file_location("testar_perfis", AQUI / "testar-perfis.py")
testar_perfis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(testar_perfis)
USUARIO, SENHA, mandar = testar_perfis.USUARIO, testar_perfis.SENHA, testar_perfis.mandar
CLIENTE = AQUI.parents[1] / "tests" / "mcp_cliente.py"
PASTA, LOG = "/var/tmp/prova-mcp", "/var/tmp/prova-mcp/saida.txt"

CHECAGENS = [
    ("o gros-mcp tem as ferramentas novas", "/usr/lib/gros/mcp/gros-mcp --listar | grep -c -E '^(pacote_atualizar|snapshot_desfazer|config_escrever) ' | grep -x 3", True),
    ("há snapshots (snapper na raiz)", f"echo '{SENHA}' | sudo -S -p '' snapper -c root list | tail -3", True),
    ("o agente está no nível 3", f"echo '{SENHA}' | sudo -S -p '' /usr/lib/gros/agent/definir-nivel 3 && grep -x 3 /etc/gros/agent.level", True),
]


def provar(r: Roteiro, minutos: int) -> None:
    r.sh(f"mkdir -p {PASTA}", 60)
    for arquivo in (CLIENTE, AQUI / "mcp_sistema_dentro.py"):
        mandar(r, arquivo, f"{PASTA}/{arquivo.name}")
    r.sh(f"rm -f {LOG}; GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp setsid nohup python3 {PASTA}/mcp_sistema_dentro.py --maquina-descartavel "
         f"--minutos {minutos} > {LOG} 2>&1 < /dev/null &", 60)
    r.marco(f"a prova começou dentro da VM (até {minutos + 30} min)")
    acabou = r.esperar_ate(f"grep -q '^FIM: ' {LOG}", (minutos + 30) * 60, 20)
    saida = r.sh(f"cat {LOG}", 120)[1]
    for resultado, nome in re.findall(r"^ *(ok|FALHA) +(.+?)\r?$", saida, re.M):
        r.anotar(nome, resultado == "ok", "" if resultado == "ok" else saida)
    r.anotar("a prova foi até o fim, sem falha", acabou and "FIM: tudo certo" in saida, saida)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nome", help="VM já instalada pelo instalar-iso.py --manter")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
    ap.add_argument("--minutos", type=int, default=60, help="quanto esperar pela atualização do sistema")
    a = ap.parse_args()
    r = Roteiro(f"gros-mcp no sistema — {a.nome}", a.nome)
    try:
        r.girar_serial()
        if vm("estado", r.nome).stdout.strip() == "running":
            vm("desligar", r.nome, "--forcar", checar=False)
            time.sleep(3)
        vm("ligar", r.nome)
        r.entrar_pela_serial(USUARIO, SENHA)
        r.checar(CHECAGENS)
        if r.ok:
            provar(r, a.minutos)
    except (Parou, RuntimeError) as e:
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
