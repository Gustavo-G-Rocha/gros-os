#!/usr/bin/env python3
"""Instalado não é rodando, e atualização de segurança só com o PC ocioso (ADR 0025; critério 8), num GROS em VM.

    python lab/vbox/testar-servicos.py --vivo ISO [--ram 4096 --cpus 2]     # na sessão ao vivo: só o que o boot deixou no ar
    python lab/vbox/instalar-iso.py ISO --nome inst --manter --ram 4096 --cpus 2
    python lab/vbox/testar-servicos.py inst [--manter] [--minutos 60]       # no instalado: tudo

No instalado a VM reinicia, mede memória parada e tempo de boot, acorda cada soquete, liga o Modo ROS e vê a atualização ser
pulada, e no fim instala de verdade as correções de segurança pendentes. Precisa de internet. Leva de 25 min a 1 hora.
O que roda lá dentro é o servicos_dentro.py, o mesmo da `sudo make fumaca-servicos`.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import time
from pathlib import Path

from roteiro import AQUI, Parou, Roteiro, criar_vm, vm

_spec = importlib.util.spec_from_file_location("testar_perfis", AQUI / "testar-perfis.py")
testar_perfis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(testar_perfis)
USUARIO, SENHA, mandar = testar_perfis.USUARIO, testar_perfis.SENHA, testar_perfis.mandar
PASTA = "/var/tmp/prova-servicos"
PARES = "snapper -c root list --columns description | grep -c unattended-upgrade"


def raiz(comando: str, senha: str) -> str:
    return f"echo '{senha}' | sudo -S -p '' sh -c \"{comando}\""


def rodar(r: Roteiro, senha: str, usuario: str, acao: str, minutos: int, extra: str = "") -> str:
    """Roda o servicos_dentro.py em segundo plano, espera a linha FIM e anota cada resultado no relatório."""
    log = f"{PASTA}/{acao}.txt"
    r.sh(f"rm -f {log}", 60)
    r.sh(raiz(f"setsid nohup python3 {PASTA}/servicos_dentro.py {acao} {usuario} {extra} > {log} 2>&1 < /dev/null &", senha), 60)
    r.marco(f"{acao}: começou dentro da VM (até {minutos} min)")
    acabou = r.esperar_ate(f"grep -q '^FIM: ' {log}", minutos * 60, 15)
    saida = r.sh(f"cat {log}", 120)[1]
    for resultado, nome in re.findall(r"^ *(ok|FALHA) +(.+?)\r?$", saida, re.M):
        r.anotar(nome, resultado == "ok", "" if resultado == "ok" else saida)
    for linha in re.findall(r"^(?:MEDIDA| *-- ) *(.+?)\r?$", saida, re.M):
        r.marco(linha)
    r.anotar(f"{acao}: foi até o fim, sem falha", acabou and "FIM: tudo certo" in saida, saida)
    return saida


def preparar(r: Roteiro) -> None:
    r.sh(f"mkdir -p {PASTA}", 60)
    mandar(r, AQUI / "servicos_dentro.py", f"{PASTA}/servicos_dentro.py")


def instalado(r: Roteiro, minutos: int) -> None:
    preparar(r)
    rodar(r, SENHA, USUARIO, "medir", 15)
    antes = r.sh(raiz(PARES, SENHA), 60)[1]
    rodar(r, SENHA, USUARIO, "provar", minutos + 50, f"--minutos {minutos}")
    depois = r.sh(raiz(PARES, SENHA), 60)[1]
    n = [int(x) for x in (re.findall(r"^\d+", antes, re.M) or ["-1"])[-1:] + (re.findall(r"^\d+", depois, re.M) or ["-1"])[-1:]]
    r.anotar("a rodada automática gastou no máximo um par de snapshots", n[0] >= 0 and n[1] - n[0] in (0, 2), f"antes {antes}\ndepois {depois}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nome", nargs="?", help="VM já instalada pelo instalar-iso.py --manter")
    ap.add_argument("--vivo", metavar="ISO", type=Path, help="em vez disso, dá boot nesta ISO e confere a sessão ao vivo")
    ap.add_argument("--manter", action="store_true", help="não destrói a VM no fim")
    ap.add_argument("--minutos", type=int, default=60, help="quanto esperar pela instalação das correções")
    ap.add_argument("--ram", type=int, default=4096)
    ap.add_argument("--cpus", type=int, default=2)
    ap.set_defaults(perfil="a-normal", firmware="uefi", secureboot=False)
    a = ap.parse_args()
    if bool(a.nome) == bool(a.vivo):
        ap.error("diga a VM instalada ou --vivo ISO")
    if a.vivo and not a.vivo.is_file():
        ap.error(f"não achei a ISO {a.vivo}")
    r = Roteiro(f"Serviços e atualização automática — {a.nome or a.vivo.name}", a.nome or "servicos-vivo")
    try:
        if a.vivo:
            criar_vm(r, a.vivo, a)
            r.boot_ao_vivo()
            r.esperar_plasma("gros")
            preparar(r)
            rodar(r, "", "gros", "boot", 10)
        else:
            r.girar_serial()
            if vm("estado", r.nome).stdout.strip() == "running":
                vm("desligar", r.nome, "--forcar", checar=False)
                time.sleep(3)
            vm("ligar", r.nome)
            r.entrar_pela_serial(USUARIO, SENHA)
            instalado(r, a.minutos)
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
