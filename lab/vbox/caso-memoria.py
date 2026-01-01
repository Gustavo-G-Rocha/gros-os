#!/usr/bin/env python3
"""Faltou RAM e a sessão sobrevive (plano 7.7), numa VM a-fraco (2 vCPU, 4 GB) já instalada.

    python lab/vbox/caso-memoria.py --vm NOME --saida PASTA [--so guloso,colcon,colcon-com-sim] [--voltas 1]

guloso          um programa que pede 8 GB num Konsole: morre ele, não a sessão. Espera o k23 (protetor de memória)
colcon          `colcon build` dos quatro pacotes do navigation2 do k20, sem ccache. Espera o k20 (wrapper do colcon)
colcon-com-sim  o mesmo, com `gros sim tb3` aberto em outro Konsole

Prova: os PIDs do plasmashell, do kwin, do XWayland e do SDDM não mudam, vistos por um vigia dentro da VM. Cada
compilação pode levar mais de uma hora. Contrato e opções: desktop_comum.py.
"""
from __future__ import annotations

import sys
import time

from desktop_comum import USUARIO_TELA, Caso, argumentos, executar

BLOCOS = ("guloso", "colcon", "colcon-com-sim")
PACOTES = "nav2_costmap_2d nav2_controller nav2_planner nav2_mppi_controller"     # igual ao na-vm/memoria.py e ao k20
FIM = "/var/tmp/k38/fim-{}.txt"
RAM_MAX_MB = 4300
MORRER_S = 300
PASTA_VM = "/var/tmp/k38"


def no_konsole(c: Caso, unidade: str, linha: str, perfil: str = "GROS-ROS.profile") -> None:
    c.desktop("comando", USUARIO_TELA, f"abrir:{unidade}", "konsole", "--profile", perfil)
    k = c.achar_janela(r"konsole", 90)
    if not k:
        raise RuntimeError("o Konsole não abriu")
    time.sleep(10)
    c.desktop("janela", USUARIO_TELA, k["id"], "ativar")
    time.sleep(1)
    c.digitar(linha)
    c.tecla("enter")


def vigiado(c: Caso, nome: str, fazer) -> dict:
    """Roda fazer() com o vigia ligado e devolve o resumo dele, com o que fazer() devolveu em 'fim'."""
    if not c.na_vm("memoria.py", "vigiar", USUARIO_TELA, "ligar", nome)["ok"]:
        raise RuntimeError("o vigia de memória não ligou")
    try:
        fim = fazer()
    finally:
        c.captura(nome)
        resumo = c.na_vm("memoria.py", "vigiar", USUARIO_TELA, "desligar", nome, tempo=600)
    resumo["fim"] = fim
    c.numeros[nome] = resumo
    return resumo


def esperar_arquivo(c: Caso, arq: str, tempo: float) -> str:
    """O conteúdo do arquivo quando aparecer. Sem RAM a serial pode demorar: não responder não é ter falhado."""
    return c.ate(lambda: c.sh(f"cat {arq} 2>/dev/null", 120)[1].strip(), tempo, 15) or ""


def guloso(c: Caso) -> None:
    c.root(f"rm -f {FIM.format('guloso')}", 60)
    t0 = time.time()

    def fazer():
        no_konsole(c, "guloso", f"python3 {PASTA_VM}/memoria.py comer 8 > {PASTA_VM}/comer.txt", "GROS.profile")
        # o programa some morto sozinho ou junto com o Konsole: os dois servem, desde que a sessão fique
        vivo = f"pgrep -u {USUARIO_TELA} -f 'memoria.py comer' >/dev/null"
        c.ate(lambda: c.sh(vivo, 120)[0] == 0, 30, 2)
        morreu = c.ate(lambda: c.sh(f"! {vivo}", 120)[0] == 0, MORRER_S, 5)
        return "morto" if morreu else "vivo"
    r = vigiado(c, "guloso", fazer)
    r["segundos"] = round(time.time() - t0)
    r["pediu"] = c.sh(f"tail -1 {PASTA_VM}/comer.txt", 60)[1]
    c.root("pkill -9 -f 'memoria.py come[r]'; true", 60)
    dono = "gros-desktop: protetor de memória (k23)"
    c.item("o programa que pede 8 GB é morto", r["fim"] == "morto" and r["pediu"].endswith("MB"), r, dono)
    c.item("a sessão sobrevive ao programa guloso", not r["trocaram"], r, dono)


def compilar(c: Caso, nome: str, ws: str, com_sim: bool) -> None:
    for volta in range(1, c.a.voltas + 1):
        rotulo = f"{nome}-{volta}"
        fim = FIM.format(rotulo)
        c.root(f"rm -rf {fim} {ws}/build {ws}/install {ws}/log", 120)
        c.desktop("matar", USUARIO_TELA, "ros", "janelas")
        if com_sim:
            no_konsole(c, "sim", "gros sim tb3")
            time.sleep(90)

        def fazer():
            no_konsole(c, "colcon", f"cd {ws} && CCACHE_DISABLE=1 colcon build --packages-select {PACOTES}; echo $? > {fim}")
            return esperar_arquivo(c, fim, c.a.tempo_build)
        t0 = time.time()
        r = vigiado(c, rotulo, fazer)
        r["segundos"] = round(time.time() - t0)
        c.item(f"{rotulo}: a sessão sobrevive", not r["trocaram"], r, "wrapper do colcon (k20) e protetor de memória (k23)")
        c.item(f"{rotulo}: a compilação termina bem", r["fim"] == "0", r, "wrapper do colcon (k20)")
    c.desktop("matar", USUARIO_TELA, "ros", "janelas")


def corpo(c: Caso) -> None:
    e = c.na_vm("memoria.py", "estado")
    c.numeros["protecao"] = e
    pronto = {"guloso": e["k23"], "colcon": e["k20"], "colcon-com-sim": e["k20"]}
    rodar = []
    for bloco in BLOCOS:
        if not c.quer(bloco):
            continue
        if c.numeros["ram_mb"] > RAM_MAX_MB:
            c.nao_se_aplica(bloco, f"precisa da a-fraco (4 GB) e esta VM tem {c.numeros['ram_mb']} MB")
        elif not pronto[bloco]:
            pacote, falta = (("k23-memoria-e-sessao", "o sistema instalado não tem protetor de memória") if bloco == "guloso" else
                             ("k20-colcon-e-workspace", "o wrapper do colcon não está instalado"))
            c.nao_se_aplica(bloco, falta, pacote)
        else:
            rodar.append(bloco)
    if not rodar:
        return
    if e["k23"]:
        c.item("o protetor de memória está ligado", bool(e["protetor"]), e, "gros-desktop (k23)")
    c.usuario_novo()
    c.entrar_na_tela()
    ws = None
    for bloco in rodar:
        with c.bloco(bloco):
            if bloco == "guloso":
                guloso(c)
                continue
            if ws is None:
                p = c.na_vm("memoria.py", "preparar", USUARIO_TELA, tempo=1000)
                if not p["ok"]:
                    raise RuntimeError(f"não baixei o navigation2: {p['erro']}")
                ws = p["ws"]
                c.numeros["navigation2"] = p["versao"]
            compilar(c, bloco, ws, bloco == "colcon-com-sim")


if __name__ == "__main__":
    ap = argumentos(__doc__, BLOCOS)
    ap.add_argument("--voltas", type=int, default=1, help="quantas vezes compilar em cada bloco (o k20 pede 3 na aceitação)")
    ap.add_argument("--tempo-build", type=float, default=3 * 3600, help="limite de cada compilação, em segundos")
    sys.exit(executar("memoria", "Caso de VM: falta de memória", ap.parse_args(), corpo))
