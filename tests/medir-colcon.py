#!/usr/bin/env python3
"""Mede o wrapper do colcon com quatro pacotes do navigation2 (ADR 0031). Só em máquina descartável do GitHub: encolhe a
memória da conta do usuário. Quem instala o ROS e chama é o tests/prova-colcon.sh.

    tests/medir-colcon.py medir DIR GB RODADA...   uma máquina de GB, com 1 GB ocupado pela "sessão"; as rodadas:
          com     com o wrapper e o ccache vazio
          cheio   com o wrapper e o ccache da rodada anterior
          sem     o de antes: `gros ros on` com MAKEFLAGS pela RAM livre, um pacote por CPU, sem teto
    tests/medir-colcon.py simular DIR              com o tempo e a RAM de cada arquivo medidos acima, calcula outras máquinas

A máquina de GB é a fatia (slice) do usuário no systemd com MemoryMax=GB e sem swap: o terminal, a "sessão" e a compilação
moram nela, e a falta de memória é a do kernel de verdade. O pico é a memória anônima, sem o cache de disco.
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
GB = 2**30
LIMITE = 2400                               # segundos por rodada
MAQUINAS = [(3, 4), (7, 4), (14, 12)]       # (GB livres, CPUs)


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
    d.mkdir(parents=True, exist_ok=True)
    versao = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "ros-lyrical-navigation2"], check=True, capture_output=True,
                            text=True).stdout.split("-")[0]
    if not (d / "src/navigation2").exists():
        subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", versao, "https://github.com/ros-navigation/navigation2",
                        str(d / "src/navigation2")], check=True)
    return versao


def ler_chaves(arquivo):
    with open(arquivo) as f:
        return {k: int(v) for k, v in (l.split() for l in f)}


class Maquina:
    """A fatia do usuário com GB de memória, uma "sessão" de 1 GB dentro dela e um vigia que anota o pico."""

    def __init__(self, d, gb):
        self.gb, self.d = gb, d
        self.fatia = Path(f"/sys/fs/cgroup/user.slice/user-{os.getuid()}.slice")
        subprocess.run(["sudo", "systemctl", "set-property", "--runtime", self.fatia.name, f"MemoryMax={gb}G", "MemorySwapMax=0"], check=True)
        if int((self.fatia / "memory.max").read_text()) != gb * GB or str(self.fatia.name) in Path("/proc/self/cgroup").read_text():
            sys.exit("a fatia do usuário não ficou com o tamanho pedido, ou este vigia está dentro dela")
        self.proc = d / "proc"
        self.proc.mkdir(exist_ok=True)

    def sessao(self):
        """Liga a "sessão" e devolve o PID dela."""
        subprocess.run(["systemctl", "--user", "stop", "gros-medida-sessao"], capture_output=True)
        subprocess.run(["systemd-run", "--user", "-q", "--collect", "--unit=gros-medida-sessao", sys.executable, "-c",
                        "import os, time; x = os.urandom(2**30); print('pronta', flush=True); time.sleep(1e6)"], check=True)
        limite = time.time() + 60
        while self.usado() < GB and time.time() < limite:
            time.sleep(0.5)
        return self.pid()

    def pid(self):
        return subprocess.run(["systemctl", "--user", "show", "-P", "MainPID", "gros-medida-sessao"], capture_output=True, text=True).stdout.strip()

    def usado(self):
        v = ler_chaves(self.fatia / "memory.stat")
        return v["anon"] + v["shmem"] + v["kernel"]

    def mortos(self):
        return ler_chaves(self.fatia / "memory.events")["oom_kill"]

    def meminfo(self):
        """O /proc/meminfo que esta máquina mostraria; o wrapper lê pelo GROS_PROC. Devolve a memória livre."""
        livre = self.gb * GB - self.usado()
        (self.proc / "meminfo").write_text(f"MemTotal: {self.gb * 2**20} kB\nMemAvailable: {livre // 1024} kB\n")
        return livre


def rodada(m, nome, env):
    d = m.d
    for p in ("build", "install", "log"):
        shutil.rmtree(d / p, ignore_errors=True)
    if nome == "com":
        shutil.rmtree(d / "ccache", ignore_errors=True)
    sessao, mortos, livre = m.sessao(), m.mortos(), m.meminfo()
    g = wrapper()
    n = max(1, min(g.cpus(), livre // g.RAM_POR_TAREFA))
    env = dict(env, GROS_PROC=str(m.proc), GROS_COLCON_RELATORIO=str(d / "relatorio.json"))
    Path(env["GROS_COLCON_RELATORIO"]).unlink(missing_ok=True)
    comando = [str(WRAPPER)]
    if nome == "sem":
        comando = ["/usr/bin/colcon"]
        env["MAKEFLAGS"] = f"-j{n}"
    elif nome == "com":              # mede cada arquivo no caminho
        (d / "arquivos.jsonl").unlink(missing_ok=True)
        env.update(CMAKE_CXX_COMPILER_LAUNCHER=str(d / "lancador"), MEDIR_SAIDA=str(d / "arquivos.jsonl"))
    # o "terminal": um escopo com as opções padrão do systemd, como o da janela do Konsole
    comando = ["systemd-run", "--user", "--scope", "-q", "--collect", "--unit=gros-medida-terminal", "bash", "-c",
               f'source {ROS}/setup.bash; exec "$@"', "medir", *comando, "build", "--packages-select", *PACOTES,
               "--cmake-args", "-DBUILD_TESTING=OFF"]
    pico, passou, t = 0, False, time.time()
    with open(d / f"saida-{nome}.txt", "w") as f:
        p = subprocess.Popen(comando, cwd=d, env=env, stdout=f, stderr=subprocess.STDOUT)
        while p.poll() is None:
            pico = max(pico, m.usado())
            time.sleep(0.2)
            if time.time() - t > LIMITE and not passou:      # sem RAM, a máquina pode ficar relendo o disco para sempre
                passou = True
                subprocess.run(["systemctl", "--user", "kill", "-s", "KILL", "gros-medida-terminal.scope", "gros-colcon-*.scope"])
    r = {"maquina_gb": m.gb, "cpus": g.cpus(), "rodada": nome, "codigo": p.returncode, "s": round(time.time() - t), "livre_gb": round(livre / GB, 1),
         "pico_gb": round(pico / GB, 2), "mortos": m.mortos() - mortos, "passou_do_limite": passou, "sessao_viva": m.pid() == sessao,
         "compilados": [x for x in PACOTES if (d / "install" / x / "share" / x / "package.xml").exists()]}
    if nome != "sem" and Path(env["GROS_COLCON_RELATORIO"]).exists():
        rel = json.loads(Path(env["GROS_COLCON_RELATORIO"]).read_text())
        r.update({k: rel.get(k) for k in ("pacotes", "ao_todo")}, teto_gb=round(rel["teto"] / GB, 2))
    elif nome == "sem":
        r.update(pacotes=g.cpus(), ao_todo=g.cpus() * n)
    print(json.dumps(r, ensure_ascii=False), flush=True)
    if p.returncode:
        print("".join((d / f"saida-{nome}.txt").read_text(errors="replace").splitlines(True)[-40:]))
    return r


def medir(d, gb, nomes):
    fontes(d)
    launcher = d / "lancador"
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} {Path(__file__).resolve()} lancador "$@"\n')
    launcher.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "GROS_MAKEFLAGS")}
    env["CCACHE_DIR"] = str(d / "ccache")
    m = Maquina(d, gb)
    try:
        return [rodada(m, nome, env) for nome in nomes]
    finally:
        subprocess.run(["systemctl", "--user", "stop", "gros-medida-sessao"], capture_output=True)
        subprocess.run(["sudo", "systemctl", "set-property", "--runtime", m.fatia.name, "MemoryMax=infinity", "MemorySwapMax=infinity"])


def escalonar(arquivos, pacotes, tarefas, cpus, fichas=None):
    """(segundos, pico em KB, compilações ao mesmo tempo). Com fichas, cada pacote tem uma tarefa sua e disputa as outras. Cada arquivo gasta a RAM máxima dele o tempo todo e a CPU é
    repartida por igual quando há mais compilações que CPUs. Configuração e ligação ficam de fora."""
    fila = {p: [dict(a) for a in arquivos if a["pacote"] == p] for p in PACOTES}
    abertos, prontos, rodando, agora, pico, maior = [], set(), [], 0.0, 0, 0
    while len(prontos) < len(PACOTES):
        for p in PACOTES:
            if p not in prontos and p not in abertos and len(abertos) < pacotes and DEPOIS_DE.get(p) in (None, *prontos):
                abertos.append(p)
        for p in abertos:
            while fila[p]:
                minhas = sum(a["pacote"] == p for a in rodando)
                if minhas >= tarefas or (fichas is not None and minhas and len(rodando) - len({a["pacote"] for a in rodando}) >= fichas):
                    break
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
        juntos = m.dividir(n)[0]
        for nome, p, t, fichas in (("sem", cpus, n, None), ("divisão fixa", *m.dividir(n), None), ("com", juntos, n, n - juntos)):
            s, pico, juntas = escalonar(arquivos, p, t, cpus, fichas)
            print(f"| {g} GB, {cpus} | {nome} | {p} × {t} | {juntas} | {pico / 1048576:.1f} GB | {s / 60:.1f} min |")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["lancador"]:
        sys.exit(lancador(a[1:]))
    if a[:1] == ["simular"] and len(a) == 2:
        simular(Path(a[1]).resolve())
    elif a[:1] == ["medir"] and len(a) > 3 and set(a[3:]) <= {"com", "cheio", "sem"}:
        if os.environ.get("GITHUB_ACTIONS") != "true":
            sys.exit("só numa máquina do GitHub: isto encolhe a memória da conta do usuário")
        medir(Path(a[1]).resolve(), int(a[2]), a[3:])
    else:
        sys.exit(__doc__)
