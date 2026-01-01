#!/usr/bin/env python3
"""Mede um GROS já instalado numa VM do laboratório (critérios 7 e 8 do Portão, plano 7.6, 7.7 e 9.7; ADR 0026).

    python lab/vbox/instalar-iso.py ISO --nome inst --manter --perfil a-fraco     # primeiro: a VM instalada
    python lab/vbox/medir.py --vm inst --saida PASTA [--perfil a-fraco] [--so ocioso,navegacao] [--niveis 0,1]
    python lab/vbox/medir.py --avaliar PASTA [PASTA ...]        # só a tabela das metas, com o que já foi medido

Blocos (--so; sem ele, os três primeiros):
  ocioso       RAM parada em --boots boots seguidos, no modo normal e no Modo ROS, com o tempo de boot
  navegacao    `gros hw gpu` e `gros sim tb3 --level N --meta 0.5 1.8`; o nível 0 vai três vezes. A tela fica gravada
  bench        `gros bench` nos perfis lite e padrao, --rodadas vezes cada
  rmw          `gros bench --rmw` com Fast DDS, Cyclone DDS e Zenoh, nos níveis 0 e 2, --rodadas vezes cada
  compressao   btrfs com zstd:1 contra sem compressão, em três cargas

A VM é reiniciada, termina desligada, e nela fica o login automático, só para o laboratório. Sai com 0 se tudo rodou e nenhum número piorou
mais de 10% contra o JSON aceito dessa VM (docs/bench/aceitos.json). Meta do plano que não bate aparece na tabela e não
muda a saída: quem decide é o ADR. Grava PASTA/resultado.json, no contrato dos casos do laboratório (lab/noite.ini).
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import importlib.util
import io
import json
import re
import shlex
import statistics
import sys
import tarfile
import threading
import time
from pathlib import Path

import relatorio
from roteiro import SESSAO, Parou, Roteiro, vm

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "tools" / "gros" / "cli"
BENCH = REPO / "docs" / "bench"
USUARIO, SENHA = "teste", "gros-teste-1"            # as do instalar-iso.py: só existem dentro das VMs do laboratório
NA_VM = "/var/tmp/gros-medir"
BLOCOS = ("ocioso", "navegacao", "bench", "rmw", "compressao")
PADRAO = BLOCOS[:3]
NIVEIS = {"a-normal": (0, 1, 2, 3), "a-fraco": (0, 1), "b-simulado": (0, 1)}      # critério 7
VEZES_NIVEL0 = 3                    # ele falha com a CPU disputada (ADR 0009, achado 3): uma vez só não prova
VARIACAO_MAX = 5.0                  # % entre o maior e o menor boot
REGRESSAO = 5


def carregar_bench():
    spec = importlib.util.spec_from_file_location("gros_bench_do_lab", CLI / "bench.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ falar com a VM

def abrir(titulo: str, nome: str, saida: str) -> Roteiro:
    """Um Roteiro que escreve em saida, onde o contrato dos casos manda."""
    r = Roteiro(titulo, nome.removeprefix("gros-lab-"))
    dele, r.pasta = r.pasta, Path(saida).resolve()
    if dele != r.pasta and not any(dele.iterdir()):
        dele.rmdir()
    r.pasta.mkdir(parents=True, exist_ok=True)
    return r


def raiz(comando: str) -> str:
    return f"echo '{SENHA}' | sudo -S -p '' sh -c {shlex.quote(comando)}"


def exigir(r: Roteiro, oque: str, comando: str, tempo: float = 120) -> str:
    cod, saida = r.sh(comando, tempo)
    if cod != 0:
        raise Parou(f"{oque}: saiu {cod}\n{saida[-1500:]}")
    return saida


def mandar(r: Roteiro, arquivos: dict[str, bytes]) -> None:
    """Põe arquivos em NA_VM pela serial, a única porta que existe igual no VirtualBox e no QEMU."""
    pacote = io.BytesIO()
    with tarfile.open(fileobj=pacote, mode="w:gz") as t:
        for nome, dados in arquivos.items():
            item = tarfile.TarInfo(nome)
            item.size, item.mode = len(dados), 0o755
            t.addfile(item, io.BytesIO(dados))
    texto = base64.b64encode(pacote.getvalue()).decode()
    exigir(r, "preparar a pasta na VM", f"mkdir -p {NA_VM} && : > {NA_VM}/pacote.b64")
    # o terminal da VM guarda até 4 KB por linha e o Windows aceita 32 KB por comando
    for i in range(0, len(texto), 20000):
        linhas = re.findall(".{1,1000}", texto[i:i + 20000])
        exigir(r, "mandar arquivo", f"cat >> {NA_VM}/pacote.b64 <<'FIM'\n" + "\n".join(linhas) + "\nFIM")
    soma = hashlib.sha256(pacote.getvalue()).hexdigest()
    exigir(r, "conferir o que chegou", f"cd {NA_VM} && base64 -d pacote.b64 > pacote.tgz && echo '{soma}  pacote.tgz' | "
           "sha256sum -c --quiet && tar -xzf pacote.tgz && rm pacote.b64 pacote.tgz")


def trazer(r: Roteiro, comando: str, tempo: float = 180) -> bytes:
    """O que o comando escreve, byte a byte. Uma mensagem do kernel no meio da serial estraga a cópia: tenta de novo."""
    for _ in range(3):
        cod, saida = r.sh(f"( {comando} ) | gzip -c | base64 -w 1000", tempo)
        linhas = [x.strip() for x in saida.splitlines()]
        try:
            return gzip.decompress(base64.b64decode("".join(x for x in linhas if re.fullmatch(r"[A-Za-z0-9+/=]+", x)), validate=True))
        except (ValueError, EOFError, OSError):
            continue
    raise Parou(f"não consegui trazer da VM ({comando[:80]}): saiu {cod}\n{saida[-400:]}")


def desligar(r: Roteiro) -> None:
    """Por dentro, para nada se perder; o botão de energia, no Plasma, abre uma pergunta na tela."""
    if vm("estado", r.nome, checar=False).stdout.strip() != "running":
        return
    r.sh(raiz("sync; systemctl poweroff"), 20)
    for _ in range(45):
        if vm("estado", r.nome, checar=False).stdout.strip() != "running":
            return
        time.sleep(2)
    vm("desligar", r.nome, "--forcar", checar=False)


def boot(r: Roteiro, tempo: float = 420) -> None:
    """Um boot do zero, até o shell da serial."""
    desligar(r)
    r.girar_serial()
    vm("ligar", r.nome)
    r.entrar_pela_serial(USUARIO, SENHA, tempo)


def entrar_sozinho(r: Roteiro) -> None:
    """Login automático no Plasma (senão o tempo de boot conta quem digita a senha) e sem o assistente do primeiro login."""
    exigir(r, "ligar o login automático", raiz(
        "mkdir -p /etc/sddm.conf.d && printf '[Autologin]\\nUser=%s\\nSession=plasma\\n' " + USUARIO +
        " > /etc/sddm.conf.d/90-laboratorio.conf"))
    r.sh("mkdir -p ~/.config/gros && { [ -e ~/.config/gros/boas-vindas.feito ] || echo laboratório > ~/.config/gros/boas-vindas.feito; }")


# ------------------------------------------------------------------ parado

def ocioso(r: Roteiro, arq: Path, espera: float, contexto: dict) -> dict:
    """Mede agora com o _ocioso.py deste repositório: o mesmo programa no GROS e no Kubuntu."""
    na_vm = f"{NA_VM}/ocioso.json"
    for vez in range(4):
        cod, saida = r.sh(raiz(f"rm -f {na_vm}; python3 {NA_VM}/_ocioso.py --espera {espera:g} --saida {na_vm}"), espera + 120)
        if cod != 6:                                  # 6: um apt ou um cmake de passagem
            break
        r.marco(f"a VM não está parada: {saida[-200:]}")
        time.sleep(30)
    if cod != 0:
        raise Parou(f"a medida do computador parado saiu {cod}: {saida[-600:]}")
    dados = json.loads(trazer(r, f"cat {na_vm}"))
    dados["cenario"].update(contexto)
    dados["nota"] = f"VM {r.nome}"
    arq.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    x = dados["resultados"]
    r.marco(f"{arq.stem}: {x['ram_ociosa_mb']} MB · boot até a área de trabalho {x['boot']['ate_o_plasma_s']} s · "
            f"agente {x['agente_processos']} · carga {x['carga']}")
    return dados


def variacao(valores: list[float]) -> float:
    return round(100 * (max(valores) - min(valores)) / min(valores), 1)


def boots_parados(r: Roteiro, boots: int, espera: float, contexto: dict, modo_ros: bool) -> dict:
    """Os números de `boots` boots seguidos. Com modo_ros, mede de novo no Modo ROS dentro de cada um."""
    normal, ros = [], []
    mandar(r, {"_ocioso.py": (CLI / "_ocioso.py").read_bytes()})
    for n in range(1, boots + 1):
        boot(r)
        if not r.esperar_plasma(USUARIO, 300):
            raise Parou("a área de trabalho não subiu")
        normal.append(ocioso(r, r.pasta / f"ocioso-{n}.json", espera, {**contexto, "modo": "normal"}))
        if modo_ros:
            exigir(r, "entrar no Modo ROS", f"{SESSAO}; gros mode ros", 180)
            time.sleep(30)
            ros.append(ocioso(r, r.pasta / f"ocioso-ros-{n}.json", espera, {**contexto, "modo": "ros"}))
    r.captura("parado")
    ram = [d["resultados"]["ram_ociosa_mb"] for d in normal]
    numeros = {"ram_ociosa_mb": statistics.median(ram), "ram_ociosa_boots_mb": ram, "ram_ociosa_variacao_pct": variacao(ram),
               "agente_processos": max(d["resultados"]["agente_processos"] for d in normal + ros),
               "swap_disco_mb": max(d["resultados"]["swap_disco_mb"] for d in normal + ros),
               "boot_ate_o_plasma_s": [d["resultados"]["boot"]["ate_o_plasma_s"] for d in normal],
               "boot_ate_o_alvo_s": [d["resultados"]["boot"]["ate_o_alvo_s"] for d in normal]}
    if ros:
        ram = [d["resultados"]["ram_ociosa_mb"] for d in ros]
        numeros.update(ram_modo_ros_mb=statistics.median(ram), ram_modo_ros_boots_mb=ram)
    r.anotar(f"RAM parada varia menos de {VARIACAO_MAX:g}% entre os boots", numeros["ram_ociosa_variacao_pct"] < VARIACAO_MAX,
             f"{numeros['ram_ociosa_boots_mb']} MB: {numeros['ram_ociosa_variacao_pct']}%")
    return numeros


# ------------------------------------------------------------------ navegação

class Gravacao(threading.Thread):
    """Captura a tela a cada poucos segundos enquanto o bloco roda. Quadro igual ao anterior não é guardado."""

    def __init__(self, r: Roteiro, rotulo: str, passo: float = 4):
        super().__init__(daemon=True)
        self.r, self.passo, self.pasta, self.fim = r, passo, r.pasta / f"gravacao-{rotulo}", threading.Event()

    def run(self) -> None:
        self.pasta.mkdir(exist_ok=True)
        n, anterior = 0, b""
        while not self.fim.is_set():
            arq = self.pasta / f"{n:03d}.png"
            vm("tela", self.r.nome, str(arq), checar=False)
            if arq.exists():
                atual = arq.read_bytes()
                if atual == anterior:
                    arq.unlink()
                else:
                    anterior, n = atual, n + 1
            self.fim.wait(self.passo)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.fim.set()
        self.join(60)


def com_memoria(comando: str) -> str:
    """Roda o comando e, no fim, escreve a menor RAM disponível que houve enquanto ele rodava."""
    return ("( while :; do awk '/^MemAvailable/{print int($2/1024)}' /proc/meminfo; sleep 1; done > /tmp/gros-livre & p=$!; "
            f"( {comando} ); s=$?; kill $p; echo \"RAM-MINIMA $(sort -n /tmp/gros-livre | head -1)\"; exit $s )")


def guardar_logs(r: Roteiro, tipo: str, rotulo: str) -> None:
    """O registro da última execução do gros sim ou do gros bench."""
    pasta = "~/.local/state/gros/" + tipo
    try:
        dados = trazer(r, f"d=$(ls -d {pasta}/[0-9]*/ | tail -1) && tar -c -C $d --exclude=mundo.sdf --exclude='latest*' .")
        with tarfile.open(fileobj=io.BytesIO(dados)) as t:
            t.extractall(r.pasta / f"logs-{rotulo}", filter="data")
    except (Parou, tarfile.TarError) as e:
        r.marco(f"os logs de {rotulo} não vieram: {str(e)[:200]}")


def navegar(r: Roteiro, gros: str, niveis: list[int]) -> dict:
    numeros, livres = {}, []
    cod, saida = r.sh(f"{SESSAO}; {gros} hw gpu", 120)
    r.anotar("gros hw gpu escolhe o motor do Gazebo", cod == 0, saida)
    for nivel in niveis:
        chegou = []
        vezes = VEZES_NIVEL0 if nivel == 0 else 1
        for vez in range(1, vezes + 1):
            rotulo = f"nivel{nivel}-{vez}"
            with Gravacao(r, rotulo):
                cod, saida = r.sh(com_memoria(f"{SESSAO}; {gros} sim tb3 --level {nivel} --meta 0.5 1.8"), 660)
            # o nível 1 sem o simulador 2D cai para o 0: chegou, mas não no nível pedido
            certo = cod == 0 and "CHEGOU à meta" in saida and "Caindo para o nível" not in saida
            chegou.append(certo)
            if m := re.search(r"RAM-MINIMA (\d+)", saida):
                livres.append((nivel, int(m.group(1))))
            m = re.search(r"CHEGOU à meta .*? em ([\d.]+) s", saida)
            r.marco(f"nível {nivel}, vez {vez}: " + (f"chegou em {m.group(1)} s" if certo and m else "NÃO chegou"))
            r.anotar(f"nível {nivel}, vez {vez}: chega à meta", certo, saida)
            guardar_logs(r, "sim", rotulo)
        numeros[f"nivel{nivel}_chegou"] = f"{sum(chegou)} de {vezes}"
    if n0 := [m for n, m in livres if n == 0]:
        numeros["nivel0_ram_livre_mb"] = min(n0)
    return numeros


# ------------------------------------------------------------------ bench, RMW e compressão

def rodar_bench(r: Roteiro, gros: str, rotulo: str, opcoes: str, duracao: float) -> dict | None:
    """Uma rodada; devolve o JSON se ela valeu."""
    na_vm = f"{NA_VM}/{rotulo}.json"
    cod, saida = r.sh(f"rm -f {na_vm}; mkdir -p {NA_VM}; {gros} bench {opcoes} --duracao {duracao:g} --saida {na_vm} "
                      f"--nota 'VM {r.nome}'", duracao + 420)
    r.anotar(f"gros bench {rotulo}", cod == 0, saida)
    guardar_logs(r, "bench", rotulo)
    if r.sh(f"test -s {na_vm}", 30)[0] != 0:
        return None
    dados = json.loads(trazer(r, f"cat {na_vm}"))
    (r.pasta / f"{rotulo}.json").write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    r.marco(f"{rotulo}: " + (saida.splitlines() or [""])[-1][:200])
    return dados if cod == 0 else None


def valores(lista: list[dict], *caminho: str) -> list[float]:
    v = []
    for d in lista:
        for parte in ("resultados", *caminho):
            d = (d or {}).get(parte)
        if isinstance(d, (int, float)):
            v.append(d)
    return v


def mediana(lista: list[dict], *caminho: str) -> float | None:
    v = valores(lista, *caminho)
    return round(statistics.median(v), 3) if v else None


def bench(r: Roteiro, gros: str, rodadas: int, duracao: float) -> dict:
    numeros = {}
    for perfil in ("lite", "padrao"):
        feitas = [d for n in range(1, rodadas + 1) if (d := rodar_bench(r, gros, f"bench-{perfil}-{n}", f"--perfil {perfil}", duracao))]
        if perfil == "lite" and feitas:
            numeros["nivel2_fator_tempo_real"] = mediana(feitas, "fator_tempo_real")
            numeros["nivel2_swap_disco_mb"] = max(valores(feitas, "swap_pico_mb"), default=None)
        numeros[f"bench_{perfil}"] = {
            "rodadas_boas": f"{len(feitas)} de {rodadas}", "fator_tempo_real": mediana(feitas, "fator_tempo_real"),
            "cpu_por_segundo_simulado_pct": mediana(feitas, "total", "cpu_por_segundo_simulado_pct"),
            "pss_mb": mediana(feitas, "total", "pss_medio_mb"), "ram_pico_mb": mediana(feitas, "ram_sistema_pico_mb")}
    return numeros


def rmw(r: Roteiro, gros: str, rodadas: int, duracao: float) -> dict:
    """Rodadas intercaladas, para a máquina de fora não favorecer um deles."""
    feitas: dict[str, list[dict]] = {}
    for n in range(1, rodadas + 1):
        for nivel in (0, 2):
            for nome in ("fastrtps", "cyclonedds", "zenoh"):
                d = rodar_bench(r, gros, f"rmw-{nome}-n{nivel}-{n}", f"--rmw {nome} --level {nivel}", duracao)
                feitas.setdefault(f"{nome}-n{nivel}", []).extend([d] if d else [])
    return {"rmw": {k: {"rodadas_boas": f"{len(v)} de {rodadas}", "cpu_medio_pct": mediana(v, "total", "cpu_medio_pct"),
                        "fator_tempo_real": mediana(v, "fator_tempo_real"),
                        "cpu_por_segundo_simulado_pct": mediana(v, "total", "cpu_por_segundo_simulado_pct"),
                        "pss_mb": mediana(v, "total", "pss_medio_mb"), "nav2_ativo_s": mediana(v, "tempo_ate_nav2_ativo_s"),
                        "meta_s": mediana(v, "metas", "tempo_medio_s"),
                        "ciclos_perdidos_min": mediana(v, "ciclos_perdidos", "por_minuto")} for k, v in feitas.items()}}


def resumir_compressao(texto: str) -> dict:
    """{"copiar": {"zstd": {"segundos", "cpu_s", "disco_mb"}, "nada": {...}}, ...}, com a média das voltas."""
    soma: dict = {}
    for linha in texto.splitlines():
        if linha.startswith('{"compressao"'):
            x = json.loads(linha)
            soma.setdefault(x["carga"], {}).setdefault(x["compressao"], []).append(x)
    return {c: {m: {k: round(statistics.mean(x[k] for x in v), 2) for k in ("segundos", "cpu_s", "disco_mb")} for m, v in por.items()}
            for c, por in soma.items()}


def compressao(r: Roteiro) -> dict:
    mandar(r, {"compressao.sh": (Path(__file__).parent / "na-vm" / "compressao.sh").read_bytes()})
    cod, saida = r.sh(raiz(f"bash {NA_VM}/compressao.sh /var/lib/libvirt/images"), 1800)
    medido = resumir_compressao(saida)
    r.anotar("zstd:1 contra sem compressão, nas três cargas", cod == 0 and len(medido) == 3, saida)
    return {"compressao": medido}


# ------------------------------------------------------------------ metas e aceitos

def aceitos(perfil: str) -> dict[str, Path]:
    """Os JSON de referência desta VM: {"ocioso", "ocioso-ros", "bench-lite", "bench-padrao", "kubuntu"}."""
    arq = BENCH / "aceitos.json"
    todos = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
    return {tipo: BENCH / nome for tipo, nome in todos.get(perfil, {}).items()}


def comparar_com_kubuntu(numeros: dict, linha_de_base: Path) -> None:
    base = json.loads(linha_de_base.read_text(encoding="utf-8"))["resultados"]["ram_ociosa_mb"]
    for nosso, meta in (("ram_ociosa_mb", "ram_ociosa_abaixo_pct"), ("ram_modo_ros_mb", "ram_modo_ros_abaixo_pct")):
        if nosso in numeros:
            numeros[meta] = round(100 * (base - numeros[nosso]) / base, 1)
    numeros["kubuntu_ram_ociosa_mb"] = base


def do_meio(arqs: list[Path], b) -> tuple[Path, dict] | None:
    """O JSON da rodada do meio, pela RAM parada (ou pela CPU por segundo simulado, no bench). Rodada que falhou não conta."""
    lidos = [(a, d) for a in arqs if not b.falhas(d := json.loads(a.read_text(encoding="utf-8")))]
    chave = "resultados.ram_ociosa_mb" if any(d.get("tipo") == "ocioso" for _, d in lidos) else "resultados.total.cpu_por_segundo_simulado_pct"
    lidos.sort(key=lambda x: b.valor(x[1], chave) or 0)
    return lidos[(len(lidos) - 1) // 2] if lidos else None


def regressoes(pasta: Path, perfil: str) -> tuple[list[str], list[str]]:
    """(o que piorou, avisos) contra os JSON aceitos. Cenário ou máquina diferente não é antes e depois: só avisa."""
    b, piorou, avisos = carregar_bench(), [], []
    for tipo, referencia in aceitos(perfil).items():
        if tipo == "kubuntu":
            continue
        meio = do_meio([a for a in sorted(pasta.glob(f"{tipo}-*.json")) if re.fullmatch(rf"{tipo}-\d+\.json", a.name)], b)
        if not meio:
            continue
        base = b.carregar(referencia)
        dif = b.cenario_diferente(base, meio[1])
        # a RAM parada não depende do processador, e as máquinas do GitHub mudam de um pedido para o outro; o boot depende
        so_ram = tipo.startswith("ocioso") and bool(dif) and {k for k, _, _ in dif} <= {"cpu"}
        if dif and not so_ram:
            avisos.append(f"{meio[0].name} não se compara com {referencia.name}: " + ", ".join(f"{k} {x} → {y}" for k, x, y in dif))
            continue
        piorou += [f"{tipo}: {l['metrica']} {l['base']} → {l['atual']} {l['unidade']}".rstrip()
                   for l in b.comparar(base, meio[1]) if l["regressao"] and not (so_ram and l["metrica"].startswith("boot."))]
    return piorou, avisos


def tabela(numeros: dict) -> str:
    linhas, _ = relatorio.ler_metas(numeros)
    return "\n".join(["| Meta | Valor pedido | Medido | Veredito |", "|---|---|---|---|", *[f"| {' | '.join(m)} |" for m in linhas]])


def avaliar(pastas: list[str]) -> int:
    """Junta o que já foi medido, mostra a tabela e sai com 5 se algo piorou."""
    numeros, piorou, avisos = {}, [], []
    for p in map(Path, pastas):
        res = json.loads((p / "resultado.json").read_text(encoding="utf-8"))
        numeros.update(res["numeros"])
        mais, aviso = regressoes(p, res["numeros"].get("perfil", ""))
        piorou, avisos = piorou + mais, avisos + aviso
        if (k := aceitos(res["numeros"].get("perfil", "")).get("kubuntu")) and k.exists():
            comparar_com_kubuntu(numeros, k)
    print(tabela(numeros))
    for x in avisos:
        print(f"aviso: {x}")
    for x in piorou:
        print(f"PIOROU: {x}")
    return REGRESSAO if piorou else 0


# ------------------------------------------------------------------ o caso

def entregar(r: Roteiro, caso: str, inicio: dt.datetime, iso: str, numeros: dict, falha: str) -> int:
    """O relatório e o resultado.json do contrato (lab/noite.ini)."""
    ruins = [d for d, obrigatoria, passou, _ in r.checagens if obrigatoria and not passou]
    falha = "; ".join(x for x in (falha, *ruins) if x)
    r.ok = not falha
    r.relatorio()
    (r.pasta / "resultado.json").write_text(json.dumps({
        "caso": caso, "passou": r.ok, "inicio": f"{inicio:%Y-%m-%dT%H:%M:%S}", "fim": f"{dt.datetime.now():%Y-%m-%dT%H:%M:%S}",
        "vm": f"gros-lab-{r.nome}", "iso": iso, "numeros": numeros,
        "evidencias": sorted(x.relative_to(r.pasta).as_posix() for x in r.pasta.rglob("*") if x.is_file()), "falha": falha,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if r.ok else 1


def medir(r: Roteiro, a, numeros: dict) -> None:
    blocos = a.so.split(",") if a.so else PADRAO
    boot(r)
    entrar_sozinho(r)
    ram = int(exigir(r, "ler a memória", "awk '/^MemTotal/{print int($2/1024)}' /proc/meminfo").split()[-1])
    numeros.update(perfil=a.perfil or ("a-fraco" if ram < 5000 else "a-normal"), ram_total_mb=ram)
    gros = "gros"
    if a.gros_do_repositorio:
        arqs = {f"gros/cli/{x.name}": x.read_bytes() for x in CLI.glob("*.py")}
        mandar(r, {"gros/gros": (REPO / "tools" / "gros" / "gros").read_bytes(), **arqs})
        gros = f"GROS_CLI_DIR={NA_VM}/gros/cli python3 {NA_VM}/gros/gros"
    numeros["gros"] = "do repositório" if a.gros_do_repositorio else "instalado"
    if "ocioso" in blocos:
        numeros.update(boots_parados(r, a.boots, a.espera, {"perfil_boot": "normal"}, modo_ros=True))
        if a.kubuntu:
            comparar_com_kubuntu(numeros, Path(a.kubuntu))
        elif (k := aceitos(numeros["perfil"]).get("kubuntu")) and k.exists():
            comparar_com_kubuntu(numeros, k)
    else:
        boot(r)                     # a partir daqui a sessão tem de ser a do login automático
    if {"navegacao", "bench", "rmw"} & set(blocos):
        if not r.esperar_plasma(USUARIO, 300):
            raise Parou("a área de trabalho não subiu")
        r.sh(f"{SESSAO}; gros mode normal", 120)
        time.sleep(0 if "ocioso" in blocos else a.espera)
    if "navegacao" in blocos:
        niveis = [int(n) for n in a.niveis.split(",")] if a.niveis else list(NIVEIS[numeros["perfil"]])
        numeros.update(navegar(r, gros, niveis))
        if ram > 5000:              # a meta é "nível 0 em 4 GB": com mais memória o número não diz nada
            numeros.pop("nivel0_ram_livre_mb", None)
    if "bench" in blocos:
        numeros.update(bench(r, gros, a.rodadas, a.duracao))
    if "rmw" in blocos:
        numeros.update(rmw(r, gros, a.rodadas, a.duracao))
    if "compressao" in blocos:
        numeros.update(compressao(r))
    piorou, avisos = regressoes(r.pasta, numeros["perfil"])
    for x in avisos:
        r.marco(f"aviso: {x}")
    r.anotar("nenhum número piorou mais de 10% contra o aceito", not piorou, "\n".join(piorou))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm")
    ap.add_argument("--saida")
    ap.add_argument("--so", help=f"blocos, separados por vírgula: {', '.join(BLOCOS)}")
    ap.add_argument("--perfil", choices=tuple(NIVEIS), help="o da VM em lab/lab.conf (sem ele, sai da RAM: a-fraco ou a-normal)")
    ap.add_argument("--niveis", help="níveis do gros sim, separados por vírgula (padrão: os do critério 7 para o perfil)")
    ap.add_argument("--boots", type=int, default=3)
    ap.add_argument("--espera", type=float, default=60, help="segundos de área de trabalho antes de medir")
    ap.add_argument("--rodadas", type=int, default=3)
    ap.add_argument("--duracao", type=float, default=120, help="segundos de navegação de cada rodada do bench")
    ap.add_argument("--kubuntu", metavar="JSON", help="linha de base (padrão: a aceita para o perfil)")
    ap.add_argument("--iso", default="", help="nome da ISO de onde a VM saiu, para o resultado.json")
    ap.add_argument("--gros-do-repositorio", action="store_true", help="mede com o gros deste commit, e não com o instalado")
    ap.add_argument("--avaliar", nargs="+", metavar="PASTA")
    a = ap.parse_args()
    if a.avaliar:
        return avaliar(a.avaliar)
    if not a.vm or not a.saida:
        ap.error("diga --vm e --saida")
    if errados := set((a.so or "").split(",")) - set(BLOCOS) - {""}:
        ap.error(f"bloco desconhecido: {', '.join(sorted(errados))}")
    inicio, numeros, falha = dt.datetime.now(), {}, ""
    r = abrir(f"Medidas da VM {a.vm}", a.vm, a.saida)
    try:
        medir(r, a, numeros)
    except (Parou, RuntimeError, ValueError, KeyError) as e:
        r.marco(f"interrompido: {e}")
        r.captura("interrompido")
        falha = str(e)[:600]
    r.linhas += ["", "## Metas (plano 7.7)", "", tabela(numeros), "", "## Números", "", "```",
                 json.dumps(numeros, ensure_ascii=False, indent=1), "```"]
    print(tabela(numeros), flush=True)
    desligar(r)                                       # a memória do PC é de uma VM por vez
    return entregar(r, "medir" + (f"-{a.so.replace(',', '-')}" if a.so else ""), inicio, a.iso, numeros, falha)


if __name__ == "__main__":
    sys.exit(main())
