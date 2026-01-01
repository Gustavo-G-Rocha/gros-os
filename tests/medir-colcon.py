#!/usr/bin/env python3
"""Mede o wrapper do colcon com quatro pacotes do navigation2 (ADR 0031). Roda na forja; não faz parte do `make teste`.

    tests/medir-colcon.py compilar DIR   baixa o navigation2 na tag instalada e compila três vezes: com o wrapper (ccache
                                         vazio), com o wrapper (ccache cheio) e sem ele, com o mesmo teto de memória
    tests/medir-colcon.py simular DIR    com o tempo e a RAM de cada arquivo medidos acima, calcula 4, 8 e 16 GB

O `compilar` leva de minutos a horas: rode com `flock /srv/gros-lab/pesado.lock` e em segundo plano.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WRAPPER = RAIZ / "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/colcon"
PACOTES = ["nav2_costmap_2d", "nav2_controller", "nav2_planner", "nav2_mppi_controller"]
DEPOIS_DE = {p: "nav2_costmap_2d" for p in PACOTES[1:]}
ROS = "/opt/ros/lyrical"
MAQUINAS = [(4, 4), (8, 4), (16, 12)]       # (GB livres, CPUs)


def wrapper():
    spec = importlib.util.spec_from_loader("colcon_gros", importlib.machinery.SourceFileLoader("colcon_gros", str(WRAPPER)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def lancador(args):
    """Fica no lugar do ccache: anota segundos e RAM máxima de cada compilação e chama o ccache."""
    t = time.time()
    codigo = subprocess.call(["ccache", *args])
    fonte = next((a for a in args if a.endswith((".cpp", ".c", ".cc"))), None)
    if fonte and "-c" in args:
        with open(os.environ["MEDIR_SAIDA"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"fonte": fonte, "s": round(time.time() - t, 2),
                                "kb": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss}) + "\n")
    return codigo


def fontes(d):
    versao = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "ros-lyrical-navigation2"], check=True, capture_output=True,
                            text=True).stdout.split("-")[0]
    if not (d / "src/navigation2").exists():
        subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", versao, "https://github.com/ros-navigation/navigation2",
                        str(d / "src/navigation2")], check=True)
    return versao


def rodada(d, nome, comando, env, teto):
    for p in ("build", "install", "log"):
        shutil.rmtree(d / p, ignore_errors=True)
    env = dict(env, GROS_COLCON_RELATORIO=str(d / f"{nome}.rel"))
    Path(env["GROS_COLCON_RELATORIO"]).unlink(missing_ok=True)
    args = ["build", "--packages-select", *PACOTES, "--cmake-args", "-DBUILD_TESTING=OFF"]
    if teto:         # sem o wrapper, o mesmo teto por fora: a forja é de todos
        env["GROS_COLCON_DENTRO"] = json.dumps(teto)
        comando = ["systemd-run", "--user", "--scope", "-q", "--collect", f"--unit=gros-colcon-medida-{os.getpid()}", "-p",
                   f"MemoryMax={teto['teto']}", "-p", f"MemorySwapMax={teto['teto_swap']}", "-p", "OOMPolicy=continue", "--",
                   sys.executable, str(WRAPPER), "--gros-rodar", *comando]
    t = time.time()
    r = subprocess.run(["bash", "-c", f'source {ROS}/setup.bash; exec "$@"', "medir", *comando, *args], cwd=d, env=env)
    rel = json.loads(Path(env["GROS_COLCON_RELATORIO"]).read_text())
    return {"rodada": nome, "codigo": r.returncode, "s": round(time.time() - t), "carga": os.getloadavg()[2],
            **{k: rel.get(k) for k in ("livre", "pacotes", "tarefas", "teto", "pico", "mortos", "ok", "nao_compilados")},
            "falhos": [f["pacote"] for f in rel["falhos"]]}


def compilar(d):
    d.mkdir(parents=True, exist_ok=True)
    versao = fontes(d)
    shutil.rmtree(d / "ccache", ignore_errors=True)
    (d / "arquivos.jsonl").unlink(missing_ok=True)
    limpo = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "GROS_MAKEFLAGS")}
    limpo["CCACHE_DIR"] = str(d / "ccache")
    launcher = d / "lancador"
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} {Path(__file__).resolve()} lancador "$@"\n')
    launcher.chmod(0o755)
    medido = dict(limpo, CMAKE_CXX_COMPILER_LAUNCHER=str(launcher), MEDIR_SAIDA=str(d / "arquivos.jsonl"))
    res = [rodada(d, "com o wrapper", [sys.executable, str(WRAPPER)], medido, None),
           rodada(d, "com o wrapper, ccache cheio", [sys.executable, str(WRAPPER)], limpo, None)]
    # o de antes: `gros ros on` exportava MAKEFLAGS=-jN pela RAM livre e o colcon abria um pacote por CPU
    m = wrapper()
    total, livre = m.memoria()
    maximo, troca = m.tetos(total, livre)
    n = max(1, min(m.cpus(), livre // m.RAM_POR_TAREFA))
    res.append(rodada(d, "sem o wrapper", ["/usr/bin/colcon"], dict(limpo, MAKEFLAGS=f"-j{n}"),
                      {"livre": livre, "pacotes": m.cpus(), "tarefas": n, "teto": maximo, "teto_swap": troca}))
    (d / "rodadas.json").write_text(json.dumps({"versao": versao, "rodadas": res}, ensure_ascii=False, indent=1))
    for r in res:
        print(json.dumps(r, ensure_ascii=False))


def escalonar(arquivos, pacotes, tarefas, cpus):
    """(segundos, pico em KB, compilações ao mesmo tempo): cada arquivo gasta a RAM máxima dele o tempo todo e a CPU é
    repartida por igual quando há mais compilações que CPUs. Configuração e ligação ficam de fora."""
    fila = {p: [dict(a) for a in arquivos if a["pacote"] == p] for p in PACOTES}
    abertos, prontos, rodando, agora, pico, maior = [], set(), [], 0.0, 0, 0
    while len(prontos) < len(PACOTES):
        for p in PACOTES:
            if p not in prontos and p not in abertos and len(abertos) < pacotes and DEPOIS_DE.get(p) in (None, *prontos):
                abertos.append(p)
        for p in abertos:
            while fila[p] and sum(a["pacote"] == p for a in rodando) < tarefas:
                rodando.append(fila[p].pop(0))
        pico, maior = max(pico, sum(a["kb"] for a in rodando)), max(maior, len(rodando))
        ritmo = min(1, cpus / len(rodando))
        passo = min(a["s"] for a in rodando)
        agora += passo / ritmo
        for a in rodando:
            a["s"] -= passo
        rodando = [a for a in rodando if a["s"] > 1e-9]
        for p in [p for p in abertos if not fila[p] and not any(a["pacote"] == p for a in rodando)]:
            abertos.remove(p)
            prontos.add(p)
    return agora, pico, maior


def simular(d):
    arquivos = []
    for linha in (d / "arquivos.jsonl").read_text().splitlines():
        a = json.loads(linha)
        m = re.search(r"/navigation2/(\w+)/", a["fonte"])
        if m and m.group(1) in PACOTES:
            arquivos.append(dict(a, pacote=m.group(1)))
    pesados = sorted((a["kb"] for a in arquivos), reverse=True)
    print(f"{len(arquivos)} arquivos; RAM por compilação: maior {pesados[0] / 1048576:.2f} GB, "
          f"mediana {pesados[len(pesados) // 2] / 1048576:.2f} GB\n")
    print("| RAM livre, CPUs | | pacotes × tarefas | compilações juntas | pico | tempo |\n|---|---|---|---|---|---|")
    m = wrapper()
    for g, cpus in MAQUINAS:
        n = max(1, min(cpus, g * m.GB // m.RAM_POR_TAREFA))
        for nome, (p, t) in (("sem", (cpus, n)), ("com", m.dividir(n))):
            s, pico, juntas = escalonar(arquivos, p, t, cpus)
            print(f"| {g} GB, {cpus} | {nome} | {p} × {t} | {juntas} | {pico / 1048576:.1f} GB | {s / 60:.1f} min |")


if __name__ == "__main__":
    if sys.argv[1:2] == ["lancador"]:
        sys.exit(lancador(sys.argv[2:]))
    if len(sys.argv) != 3 or sys.argv[1] not in ("compilar", "simular"):
        sys.exit(__doc__)
    {"compilar": compilar, "simular": simular}[sys.argv[1]](Path(sys.argv[2]).resolve())
