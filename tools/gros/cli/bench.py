"""gros bench — a prova (plano mestre 7.6; decisões no ADR 0009).

    gros bench                                   # perfil lite, Gazebo sem janela (nível 2), 120 s
    gros bench --perfil padrao --duracao 90 --saida padrao.json
    gros bench --comparar antes.json             # roda e mostra deltas contra um JSON antigo
    gros bench --comparar antes.json --atual depois.json   # só compara, sem rodar nada
    gros bench --rmw zenoh                       # troca o RMW só nesta rodada
    gros bench --ocioso                          # não simula: mede o computador parado (_ocioso.py)

Cenário fixo: TurtleBot 3 no tb3_sandbox, sequência de metas repetida até acabar o tempo.
Grava JSON com RAM ociosa, RAM/CPU por processo, fator de tempo real, ciclos perdidos do controlador,
tempo até a primeira meta aceita, disco e zram. Regressão = piorou mais de 10% (e mais que o ruído).

A simulação do bench nunca sai desta máquina, mesmo com `gros ros net lan` (cenário fixo; um robô de verdade no mesmo
domínio obedeceria ao /cmd_vel dela).

Saída: 0 ok · 1 o bench falhou (nenhuma meta, processo morreu) · 2 uso · 4 sem ROS · 5 regressão (inclui comparar com
um JSON de bench que falhou ou que perdeu uma métrica) · 6 com --ocioso, a máquina não está parada · 143/129 encerrado por kill ou pelo fechamento do terminal.
"""
import importlib.util
import json
import os
import re
import sys
import threading
import time

FORMATO = 1
REGRESSAO = 5
LIMITE = 0.10

# (caminho no JSON, melhor quando, ruído absoluto abaixo do qual não se marca regressão, unidade)
METRICAS = [
    ("resultados.ram_ociosa_mb", "menor", 30, "MB"),
    ("resultados.ram_sistema_pico_mb", "menor", 50, "MB"),
    ("resultados.total.pss_medio_mb", "menor", 30, "MB"),
    ("resultados.total.rss_pico_mb", "menor", 50, "MB"),
    ("resultados.total.cpu_medio_pct", "menor", 5, "% de 1 núcleo"),
    ("resultados.fator_tempo_real", "maior", 0.02, "×"),
    # CPU gasta por segundo SIMULADO: com a máquina saturada o Gazebo desacelera, e a CPU por segundo de relógio
    # fica parecida entre perfis; o custo de verdade aparece aqui (derivada: cpu_medio_pct ÷ fator_tempo_real)
    ("resultados.total.cpu_por_segundo_simulado_pct", "menor", 10, "% de 1 núcleo"),
    ("resultados.ciclos_perdidos.por_minuto", "menor", 2, "/min"),
    ("resultados.tempo_ate_nav2_ativo_s", "menor", 2, "s"),
    ("resultados.tempo_ate_primeira_meta_aceita_s", "menor", 2, "s"),
    ("resultados.metas.taxa_sucesso", "maior", 0.05, ""),
    ("resultados.metas.tempo_medio_s", "menor", 1, "s"),
    # só swap em disco: até 22/12/2026 contava também o zram, que é RAM comprimida e não falta de memória
    ("resultados.swap_pico_mb", "menor", 20, "MB"),
]

# as do --ocioso, que não tem simulação
METRICAS_OCIOSO = [
    ("resultados.ram_ociosa_mb", "menor", 30, "MB"),
    ("resultados.swap_disco_mb", "menor", 20, "MB"),
    ("resultados.agente_processos", "menor", 0, ""),
    ("resultados.boot.ate_o_plasma_s", "menor", 3, "s"),
]


# --rmw: nome na linha de comando → pacote do ROS
RMW = {"fastrtps": "rmw_fastrtps_cpp", "cyclonedds": "rmw_cyclonedds_cpp", "zenoh": "rmw_zenoh_cpp"}
RMW_PADRAO = "rmw_fastrtps_cpp"                  # o do ROS 2 Lyrical quando RMW_IMPLEMENTATION está vazia


def _modulo(nome, arquivo):
    """Um .py desta pasta, carregado uma vez só."""
    if nome not in sys.modules:
        spec = importlib.util.spec_from_file_location(nome, os.path.join(os.path.dirname(os.path.realpath(__file__)), arquivo))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[nome] = mod
        spec.loader.exec_module(mod)
    return sys.modules[nome]


def lib():
    return _modulo("gros_cli__simlib", "_simlib.py")


def parado():
    return _modulo("gros_cli__ocioso", "_ocioso.py")


# ------------------------------------------------------------------ comparação (pura, testável)

def valor(d, caminho):
    if caminho == "resultados.total.cpu_por_segundo_simulado_pct":
        cpu, rtf = valor(d, "resultados.total.cpu_medio_pct"), valor(d, "resultados.fator_tempo_real")
        return round(cpu / rtf, 1) if cpu is not None and rtf else None
    for parte in caminho.split("."):
        if not isinstance(d, dict) or parte not in d:
            return None
        d = d[parte]
    return d if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def metricas_de(dados):
    """As métricas fixas + CPU e PSS médios de cada processo presente."""
    if dados.get("tipo") == "ocioso":
        return list(METRICAS_OCIOSO)
    lista = list(METRICAS)
    for nome in sorted((dados.get("resultados") or {}).get("processos") or {}):
        lista.append((f"resultados.processos.{nome}.cpu_medio_pct", "menor", 5, "% de 1 núcleo"))
        lista.append((f"resultados.processos.{nome}.pss_medio_mb", "menor", 20, "MB"))
    return lista


def _valor_processo(d, caminho):
    # nomes de processo podem ter ponto ("gz sim (servidor)" não tem, mas "x.py" teria): trata o meio como chave única
    m = re.match(r"resultados\.processos\.(.+)\.(cpu_medio_pct|pss_medio_mb)$", caminho)
    if not m:
        return valor(d, caminho)
    p = ((d.get("resultados") or {}).get("processos") or {}).get(m.group(1)) or {}
    v = p.get(m.group(2))
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def comparar(base, atual, limite=LIMITE):
    """Devolve linhas {metrica, base, atual, delta, delta_pct, melhor, unidade, regressao}."""
    vistas, linhas, fixas = set(), [], {m[0] for m in METRICAS + METRICAS_OCIOSO}
    trocou_nivel = any(campo == "nivel" for campo, _, _ in cenario_diferente(base, atual))
    for caminho, melhor, ruido, unidade in metricas_de(base) + metricas_de(atual):
        if caminho in vistas:
            continue
        vistas.add(caminho)
        b, a = _valor_processo(base, caminho), _valor_processo(atual, caminho)
        if b is None and a is None:
            continue
        linha = {"metrica": caminho.replace("resultados.", ""), "base": b, "atual": a, "delta": None,
                 "delta_pct": None, "melhor": melhor, "unidade": unidade, "regressao": False, "sumiu": False}
        if b is not None and a is None and caminho in fixas and not (caminho in SO_GAZEBO and trocou_nivel):
            # a base mediu e o atual não: é o que acontece quando o Nav2 não subiu ou nenhuma meta chegou
            linha["regressao"] = linha["sumiu"] = True
        if b is not None and a is not None:
            delta = a - b
            linha["delta"] = round(delta, 3)
            if b != 0:
                linha["delta_pct"] = round(100.0 * delta / abs(b), 1)
            pior = delta > 0 if melhor == "menor" else delta < 0
            relativo = abs(delta) / abs(b) > limite if b != 0 else True
            linha["regressao"] = bool(pior and relativo and abs(delta) > ruido)
        linhas.append(linha)
    return linhas


# medidas pelo relógio do Gazebo: no nível 0 não existem
SO_GAZEBO = {"resultados.fator_tempo_real", "resultados.total.cpu_por_segundo_simulado_pct"}

# o que precisa ser igual para o antes/depois valer (o render padrão do bench segue o gpu.env do `gros hw gpu`)
CENARIO_COMPARAVEL = ("tipo", "nivel", "perfil", "controlador", "render", "mapa", "intra_processo", "duracao_s", "rmw",
                      "modo", "perfil_boot", "espera_s")
MAQUINA_COMPARAVEL = ("cpu", "threads")
SEM_REGISTRO = "não registrado"


def cenario_diferente(base, atual):
    """[(campo, base, atual)] do cenário e da máquina que mudaram entre os dois JSON. Campo que só um dos dois
    gravou (JSON antigo) aparece como "não registrado": não dá para garantir que era igual."""
    dif = []
    for secao, campos in (("cenario", CENARIO_COMPARAVEL), ("maquina", MAQUINA_COMPARAVEL)):
        b, a = base.get(secao) or {}, atual.get(secao) or {}
        for k in campos:
            if k not in b and k not in a:
                continue
            vb, va = (_valor_cenario(k, d[k]) if k in d else SEM_REGISTRO for d in (b, a))
            if vb != va:
                dif.append((k, vb, va))
    return dif


def _valor_cenario(campo, v):
    if campo == "mapa":                          # o caminho muda entre o pacote e o repositório: vale o arquivo
        return re.split(r"[/\\]", v)[-1] if v else "padrão do Nav2"
    return v


def aviso_cenario(base, atual):
    dif = cenario_diferente(base, atual)
    if dif:
        print("gros: AVISO: os dois JSON não são do mesmo cenário (" + ", ".join(f"{k} {b} → {a}" for k, b, a in dif)
              + "): a comparação não é um antes/depois. Para fixar: --perfil/--render/--duracao, na mesma máquina.",
              file=sys.stderr)


def falhas(dados):
    """Por que este JSON não vale como medida (lista vazia = vale)."""
    r = dados.get("resultados") or {}
    motivos = []
    if r.get("erro"):
        motivos.append(str(r["erro"]))
    if r.get("processos_que_morreram"):
        motivos.append(f"{len(r['processos_que_morreram'])} processo(s) morreram")
    if (r.get("metas") or {}).get("alcancadas") == 0:
        motivos.append("nenhuma meta alcançada")
    return motivos


def julgar(base, atual, linhas):
    """Código de saída da comparação, com o motivo no stderr quando não é só número pior: 1 = a base não serve,
    5 = regressão ou o bench atual falhou, 0 = passou."""
    ruim = falhas(atual)
    if ruim:
        print("gros: o bench atual FALHOU (" + "; ".join(ruim) + "): conta como regressão, não como melhora", file=sys.stderr)
        return REGRESSAO
    if falhas(base):
        print("gros: a base é de um bench que falhou (" + "; ".join(falhas(base)) + "): não serve de referência", file=sys.stderr)
        return 1
    return REGRESSAO if any(l["regressao"] for l in linhas) else 0


def boot_diferente(base, atual):
    """[(campo, base, atual)] do que mudou na linha do kernel entre os dois JSON; [] se um deles não guarda isso."""
    b, a = ((d.get("maquina") or {}).get("boot") for d in (base, atual))
    if not isinstance(b, dict) or not isinstance(a, dict):
        return []
    return [(k, b.get(k), a.get(k)) for k in ("perfil", "video", "preempt") if b.get(k) != a.get(k)]


def informar_boot(base, atual):
    """Comparar boots diferentes é o uso normal da entrada "baixa latência" (regra 3): informa, não avisa."""
    dif = boot_diferente(base, atual)
    if dif:
        print("os dois JSON vêm de boots diferentes: "
              + ", ".join(f"{k} {b or 'padrão'} → {a or 'padrão'}" for k, b, a in dif))


def formatar(linhas, nome_base="base", nome_atual="atual"):
    def num(v):
        return "—" if v is None else (f"{v:.3g}" if isinstance(v, float) and abs(v) < 10 else f"{v:,.0f}".replace(",", "."))
    largura = max([len(l["metrica"]) for l in linhas] + [10])
    saida = [f"{'métrica':<{largura}}  {nome_base:>10}  {nome_atual:>10}  {'delta':>9}"]
    for l in linhas:
        pct = "" if l["delta_pct"] is None else f"{l['delta_pct']:+.1f}%"
        marca = "  ← SUMIU (a base tinha)" if l.get("sumiu") else "  ← REGRESSÃO" if l["regressao"] else ""
        saida.append(f"{l['metrica']:<{largura}}  {num(l['base']):>10}  {num(l['atual']):>10}  {pct:>9}{marca}")
    regs = [l for l in linhas if l["regressao"]]
    saida.append(f"{len(regs)} regressão(ões) acima de {LIMITE:.0%}" if regs else f"nenhuma regressão acima de {LIMITE:.0%}")
    return "\n".join(saida)


def carregar(arq):
    with open(arq, encoding="utf-8") as f:
        dados = json.load(f)
    if not isinstance(dados, dict) or dados.get("formato") != FORMATO:
        raise ValueError(f"{arq}: não é um JSON do gros bench (formato {FORMATO})")
    return dados


# ------------------------------------------------------------------ medição (/proc, sem psutil)

def nome_processo(cmdline, comm):
    if not cmdline:
        return comm
    exe = os.path.basename(cmdline[0])
    resto = cmdline[1:]
    if (exe.startswith("python") or exe.startswith("ruby")) and resto:
        exe, resto = os.path.basename(resto[0]), resto[1:]
    if exe == "gz" or exe.startswith("gz-sim"):
        base = "gz sim"
        if exe == "gz" and resto:
            base, resto = f"gz {resto[0]}", resto[1:]
        tipo = "servidor" if "-s" in resto else "janela" if "-g" in resto else "servidor+janela"
        return f"{base} ({tipo})"
    if exe == "ros2" and resto:
        return f"ros2 {resto[0]}"
    no = next((c.split(":=", 1)[1] for c in cmdline if c.startswith("__node:=")), None)
    return f"{exe} [{no}]" if no else exe


class Amostrador(threading.Thread):
    """A cada segundo: CPU, RSS e PSS de cada processo das sessões da simulação, e a RAM do sistema."""

    def __init__(self, sessao, intervalo=1.0):
        super().__init__(daemon=True)
        self.sessao, self.intervalo = sessao, intervalo
        self.tck = os.sysconf("SC_CLK_TCK")
        self.parar = threading.Event()
        self.anterior = {}                       # pid → ticks
        self.amostras = []                       # [{nome: {cpu, rss, pss}}]
        self.sistema = []                        # [(ram_mb, zram_mb, swap_em_disco_mb, carga_1min)]
        self.marca = None                        # arquivo que o ajudante cria quando o Nav2 fica ativo

    def ler(self, pid):
        with open(f"/proc/{pid}/stat") as f:
            s = f.read()
        comm = s[s.index("(") + 1:s.rindex(")")]
        campos = s.rsplit(")", 1)[1].split()
        ticks = int(campos[11]) + int(campos[12])
        rss = int(campos[21]) * os.sysconf("SC_PAGE_SIZE") / 2**20
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = [c.decode(errors="replace") for c in f.read().split(b"\0") if c]
        pss = None
        try:
            with open(f"/proc/{pid}/smaps_rollup") as f:
                for linha in f:
                    if linha.startswith("Pss:"):
                        pss = int(linha.split()[1]) / 1024
                        break
        except OSError:
            pass
        return nome_processo(cmd, comm), ticks, rss, pss

    def run(self):
        ultimo = time.monotonic()
        while not self.parar.wait(self.intervalo):
            agora = time.monotonic()
            dt = max(agora - ultimo, 1e-3)
            ultimo = agora
            por_nome = {}
            for pid in self.sessao.pids():
                try:
                    nome, ticks, rss, pss = self.ler(pid)
                except (OSError, ValueError, IndexError):
                    continue
                cpu = 0.0
                if pid in self.anterior:
                    cpu = 100.0 * (ticks - self.anterior[pid]) / self.tck / dt
                self.anterior[pid] = ticks
                p = por_nome.setdefault(nome, {"cpu": 0.0, "rss": 0.0, "pss": 0.0, "pids": 0})
                p["cpu"] += cpu
                p["rss"] += rss
                p["pss"] += pss if pss is not None else rss
                p["pids"] += 1
            if self.marca is None or os.path.exists(self.marca):
                self.amostras.append(por_nome)
                self.sistema.append((parado().ram_em_uso_mb(), *parado().swap_em_uso(), os.getloadavg()[0]))

    def resumo(self):
        nomes = sorted({n for a in self.amostras for n in a})
        n = max(len(self.amostras), 1)
        procs = {}
        for nome in nomes:
            serie = [a.get(nome) for a in self.amostras]
            vivos = [s for s in serie if s]
            procs[nome] = {
                "pids": max(s["pids"] for s in vivos),
                "cpu_medio_pct": round(sum(s["cpu"] for s in vivos) / n, 1),
                "cpu_pico_pct": round(max(s["cpu"] for s in vivos), 1),
                "rss_medio_mb": round(sum(s["rss"] for s in vivos) / len(vivos), 1),
                "rss_pico_mb": round(max(s["rss"] for s in vivos), 1),
                "pss_medio_mb": round(sum(s["pss"] for s in vivos) / len(vivos), 1),
            }
        if not any(self.amostras):               # o Nav2 não subiu: sem medida é null, não zero
            return {}, dict.fromkeys(("cpu_medio_pct", "cpu_pico_pct", "cpu_medio_pct_da_maquina", "rss_pico_mb",
                                      "pss_medio_mb", "pss_pico_mb")) | {"amostras": 0}
        tot = [{k: sum(s[k] for s in a.values()) for k in ("cpu", "rss", "pss")} for a in self.amostras]
        total = {
            "cpu_medio_pct": round(sum(t["cpu"] for t in tot) / len(tot), 1),
            "cpu_pico_pct": round(max(t["cpu"] for t in tot), 1),
            "cpu_medio_pct_da_maquina": round(sum(t["cpu"] for t in tot) / len(tot) / (os.cpu_count() or 1), 1),
            "rss_pico_mb": round(max(t["rss"] for t in tot), 1),
            "pss_medio_mb": round(sum(t["pss"] for t in tot) / len(tot), 1),
            "pss_pico_mb": round(max(t["pss"] for t in tot), 1),
            "amostras": len(self.amostras),
        }
        return dict(sorted(procs.items(), key=lambda kv: -kv[1]["pss_medio_mb"])), total


def boot_do_kernel(cmdline=None):
    """Entrada do GRUB em que a máquina subiu (gros.perfil=, gros.video=) e o preempt= pedido; None = padrão do kernel."""
    if cmdline is None:
        try:
            with open("/proc/cmdline", encoding="utf-8", errors="replace") as f:
                cmdline = f.read()
        except OSError:
            cmdline = ""
    v = lib().hw().perfil_de_boot(cmdline)
    preempt = [p.partition("=")[2] for p in cmdline.split() if p.startswith("preempt=")]
    return {"perfil": v.get("perfil"), "video": v.get("video"), "preempt": preempt[-1] if preempt else None}


def maquina():
    return {**parado().maquina(), "boot": boot_do_kernel()}


def disco(pasta):
    st = os.statvfs("/")
    logs = 0
    for raiz, _, arqs in os.walk(pasta):
        for a in arqs:
            try:
                logs += os.path.getsize(os.path.join(raiz, a))
            except OSError:
                pass
    return {"raiz_usado_gb": round((st.f_blocks - st.f_bfree) * st.f_frsize / 2**30, 1),
            "raiz_livre_gb": round(st.f_bavail * st.f_frsize / 2**30, 1), "logs_desta_medida_mb": round(logs / 2**20, 1)}


def contexto(gros):
    """Em que estado a máquina foi medida: o modo do `gros mode` e a entrada do GRUB (hw.perfil_de_boot)."""
    try:
        with open(f"{parado().PROC}/cmdline", encoding="utf-8") as f:
            linha = f.read()
    except OSError:
        linha = ""
    modo = _modulo("gros_cli_mode_bench", "mode.py").modo_atual()
    return {"modo": modo, "perfil_boot": _modulo("gros_cli_hw_bench", "hw.py").perfil_de_boot(linha).get("perfil", "normal")}


# ------------------------------------------------------------------ comando

def registrar(sub, gros):
    L = lib()
    # allow_abbrev=False: só "--saida" e "--saida=" gravam o JSON (o portão confere o destino; ADR 0003)
    p = sub.add_parser("bench", help="mede RAM, CPU e tempo real num cenário fixo (plano 7.6)",
                       description="Cenário fixo: TurtleBot 3, sequência de metas. Grava JSON e compara com outro.",
                       allow_abbrev=False)
    p.add_argument("--perfil", choices=L.PERFIS, default="lite",
                   help="lite (padrão) ou padrao. Cenário fixo: ao contrário do gros sim, não segue o perfil da "
                        "máquina das Boas-vindas, para os números se compararem")
    p.add_argument("--level", "--nivel", type=int, choices=(0, 2), default=2, dest="level",
                   help="0 = loopback sem física · 2 = Gazebo sem janela (padrão)")
    p.add_argument("--duracao", type=float, default=120.0, metavar="S", help="segundos de navegação (padrão 120)")
    p.add_argument("--saida", metavar="ARQ", help="onde gravar o JSON (padrão: ~/.local/state/gros/bench/)")
    p.add_argument("--comparar", metavar="ARQ", help="JSON antigo para comparar (marca regressão > 10%%)")
    p.add_argument("--atual", metavar="ARQ", help="com --comparar: compara dois JSON sem rodar nada")
    p.add_argument("--params", metavar="ARQ", help="nav2_params.yaml próprio (substitui o do perfil)")
    p.add_argument("--render", choices=L.RENDER, default="auto")
    p.add_argument("--intra-processo", choices=("auto", "sim", "nao"), default="auto")
    p.add_argument("--rmw", choices=tuple(RMW), help="middleware do ROS só nesta rodada (padrão: o do `gros ros`)")
    p.add_argument("--ocioso", action="store_true",
                   help="não simula: espera a área de trabalho assentar e mede RAM, processos, swap e boot")
    p.add_argument("--espera", type=float, default=None, metavar="S",
                   help="com --ocioso: segundos de área de trabalho antes de medir (padrão 60)")
    p.add_argument("--nota", default="", help="texto livre gravado no JSON")
    p.set_defaults(f=lambda a: sys.exit(executar(a, gros)))
    return ["bench"]


def args_do_sim(a):
    """O cenário fixo do bench nos argumentos do `gros sim`. O perfil vai sempre explícito (o bench não segue o
    perfil da máquina, ADR 0009); render auto = o gpu.env do `gros hw gpu`, como no sim."""
    import argparse
    return argparse.Namespace(robo="tb3", level=a.level, perfil=a.perfil, gui=False, params=a.params, render=a.render,
                              intra_processo=a.intra_processo)


def so_comparar(a):
    try:
        base, atual = carregar(a.comparar), carregar(a.atual)
    except (OSError, ValueError) as e:
        print(f"gros: {e}", file=sys.stderr)
        return 2
    aviso_cenario(base, atual)
    informar_boot(base, atual)
    linhas = comparar(base, atual)
    print(formatar(linhas, os.path.basename(a.comparar)[:10], os.path.basename(a.atual)[:10]))
    return julgar(base, atual, linhas)


def executar(a, gros):
    L = lib()
    try:
        sys.stdout.reconfigure(line_buffering=True)     # mensagens na ordem certa mesmo em pipe/log
    except (AttributeError, ValueError):
        pass
    if a.atual and not a.comparar:
        print("gros: --atual só vale junto com --comparar", file=sys.stderr)
        return 2
    if a.comparar and a.atual:
        return so_comparar(a)
    base = None
    if a.comparar:
        try:
            base = carregar(a.comparar)
        except (OSError, ValueError) as e:
            print(f"gros: {e}", file=sys.stderr)
            return 2
    if a.espera is not None and not a.ocioso:
        print("gros: --espera só vale junto com --ocioso", file=sys.stderr)
        return 2
    if a.ocioso:
        return medir_parado(a, gros, base)
    if a.duracao < 30:
        print("gros: --duracao mínima é 30 s", file=sys.stderr)
        return 2

    sim = _sim()
    try:
        plano = sim.montar_plano(args_do_sim(a), gros)
    except L.ErroPlano as e:
        print(f"gros: {e}", file=sys.stderr)
        return e.codigo
    if os.geteuid() == 0:
        # o bench mede a sessão do usuário; como root, o --saida gravaria por cima de qualquer arquivo do sistema
        print("gros: o gros bench mede a sua sessão: rode sem sudo (como root ele não grava nada)", file=sys.stderr)
        return 2
    print(f"gros bench: {sim.resumo(plano)} · {a.duracao:g} s de navegação")
    for av in plano["avisos"]:
        print(f"gros: AVISO: {av}")
    with L.tratar_sinais():
        try:
            return medir(a, gros, plano, base)
        except L.ErroPlano as e:
            print(f"gros: {e}", file=sys.stderr)
            return e.codigo
        except KeyboardInterrupt as e:                   # a simulação já foi desligada (ou nem subiu)
            print("\ngros bench: interrompido.")
            return L.codigo_do_sinal(e) or 1


def medir_parado(a, gros, base):
    O = parado()                                         # noqa: E741
    if os.geteuid() == 0:
        print("gros: o gros bench mede a sua sessão: rode sem sudo (como root ele não grava nada)", file=sys.stderr)
        return 2
    try:
        dados = O.medir(O.ESPERA if a.espera is None else a.espera, contexto=contexto(gros), nota=a.nota)
    except O.NaoDa as e:
        print(f"gros: {e}", file=sys.stderr)
        return e.codigo
    except KeyboardInterrupt:
        print("\ngros bench: interrompido.")
        return 1
    dados["gros"] = _versao(gros)
    saida = a.saida or os.path.join(lib().pasta_execucao("bench") + "-ocioso.json")
    O.gravar(dados, saida)
    print(O.resumo(dados))
    print(f"gros bench: JSON em {saida}")
    if base is None:
        return 0
    aviso_cenario(base, dados)
    linhas = comparar(base, dados)
    print(formatar(linhas, os.path.basename(a.comparar)[:10], "agora"))
    return julgar(base, dados, linhas)


# O Zenoh só conecta os nós por um roteador. O do bench fica numa porta própria e só nesta máquina: o de fábrica escuta a
# rede toda, e na porta dele pode haver o de um robô de verdade
PORTA_ZENOH = 17447


def preparar_rmw(nome, env):
    """Põe o RMW pedido no ambiente da rodada. Devolve o comando do roteador, se ele precisa de um."""
    pacote = RMW[nome]
    if not lib().tem_rmw(env, pacote):
        raise lib().ErroPlano(f"o {pacote} não está instalado (ros-lyrical-{pacote.replace('_', '-')})", lib().SEM_ROS)
    env["RMW_IMPLEMENTATION"] = pacote
    if nome != "zenoh":
        return None
    env["ZENOH_CONFIG_OVERRIDE"] = f'connect/endpoints=["tcp/127.0.0.1:{PORTA_ZENOH}"]'
    return ["env", f'ZENOH_CONFIG_OVERRIDE=listen/endpoints=["tcp/127.0.0.1:{PORTA_ZENOH}"]', "ros2", "run", "rmw_zenoh_cpp",
            "rmw_zenohd"]


def esperar_porta(porta, prazo=20):
    import socket
    fim = time.monotonic() + prazo
    while time.monotonic() < fim:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", porta)) == 0:
                return
        time.sleep(0.3)
    raise lib().ErroPlano(f"o roteador do Zenoh não abriu a porta {porta} em {prazo} s")


def medir(a, gros, plano, base):
    L, sim = lib(), _sim()
    pasta = L.pasta_execucao("bench")
    env = L.preparar_env(gros, plano, pasta)
    roteador = preparar_rmw(a.rmw, env) if a.rmw else None

    print("gros bench: medindo a RAM ociosa (5 s)…")
    amostras = []
    for _ in range(5):
        amostras.append(parado().ram_em_uso_mb())
        time.sleep(1)
    ram_ociosa = sorted(amostras)[len(amostras) // 2]
    carga_antes = round(os.getloadavg()[0], 2)

    sessao = L.Sessao(plano, env, pasta)
    amostrador = Amostrador(sessao)
    metas = [(x, y, 0.0) for x, y in L.METAS_BENCH]
    res = {}
    try:
        if roteador:                                     # na sessão: o custo dele conta e ele é desligado junto
            sessao._abrir(roteador, os.path.join(pasta, "roteador.log"))
            esperar_porta(PORTA_ZENOH)
        t0 = sessao.iniciar()
        amostrador.marca = os.path.join(pasta, "nav2_ativo")   # só mede depois do Nav2 ativo
        amostrador.start()
        _, res = L.rodar_metas(env, pasta, plano["pose0"], metas, tempo_total=a.duracao, repetir=True, t0=t0,
                               localizador=plano["localizador"], prazo_meta=120, contar_apos_nav2=True, sessao=sessao)
    except KeyboardInterrupt:
        print("\ngros bench: desligando a simulação…")
        raise
    finally:
        amostrador.parar.set()
        sessao.parar()
    amostrador.join(timeout=5)
    mortos = L.problemas_no_log(sessao.log_launch, sessao.ate_parar) + L.problemas_gz(sessao.log_gz, sessao.ate_parar_gz)
    procs, total = amostrador.resumo()
    lista = res.get("metas") or []
    concluidas = [m for m in lista if m.get("resultado") != "INTERROMPIDA"]
    chegou = [m for m in concluidas if m.get("resultado") == "CHEGOU"]
    navegando = sum(m.get("duracao_s") or 0 for m in lista)
    marca = os.path.join(pasta, "nav2_ativo")
    desde = os.path.getmtime(marca) if os.path.exists(marca) else None      # só os ciclos perdidos navegando
    perdidos = L.contar(sessao.log_launch, "missed its desired rate", desde=desde, ate=sessao.ate_parar)
    freq = L.frequencia_controlador(plano["params"])
    ram, na_zram, swap, carga = zip(*amostrador.sistema) if amostrador.sistema else ((), (), (), ())
    rtf = res.get("fator_tempo_real") if plano["gz"] else None
    if rtf and total["cpu_medio_pct"] is not None:
        total["cpu_por_segundo_simulado_pct"] = round(total["cpu_medio_pct"] / rtf, 1)
    from datetime import datetime, timezone
    dados = {
        "formato": FORMATO,
        "gros": _versao(gros),
        "data": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "maquina": maquina(),
        "cenario": {
            "robo": "tb3", "mundo": plano["gz"]["mundo_xacro"] if plano["gz"] else "tb3_sandbox (mapa, loopback)",
            "nivel": plano["nivel"], "perfil": plano["perfil"], "controlador": plano["controlador"],
            "params": plano["params"], "render": plano["gz"]["render"] if plano["gz"] else None,
            "render_origem": plano["gz"]["render_origem"] if plano["gz"] else None,
            "mapa": plano["launch_args"].get("map"),           # None = o mapa padrão do nav2_bringup
            "composicao": plano["launch_args"]["use_composition"] == "True",
            "intra_processo": plano["launch_args"]["use_intra_process_comms"] == "True",
            "metas": [list(m[:2]) for m in metas], "duracao_s": a.duracao, "avisos": plano["avisos"],
            "rmw": env.get("RMW_IMPLEMENTATION") or RMW_PADRAO, "sessao": parado().sessao(parado().processos()),
            "edicao": parado().edicao(), **contexto(gros),
        },
        "resultados": {
            "ram_ociosa_mb": round(ram_ociosa),
            "carga_antes": carga_antes,             # load average de 1 min: mostra se a máquina estava ocupada
            "ram_sistema_media_mb": round(sum(ram) / len(ram)) if ram else None,        # null = não mediu
            "ram_sistema_pico_mb": round(max(ram)) if ram else None,
            "swap_pico_mb": round(max(swap), 1) if swap else None,                      # em disco
            "zram_pico_mb": round(max(na_zram), 1) if na_zram else None,
            "carga_media_durante": round(sum(carga) / len(carga), 2) if carga else None,
            "total": total,
            "processos": procs,
            "fator_tempo_real": rtf,
            "fator_tempo_real_relogio": res.get("relogio"),
            "ciclos_perdidos": {
                "contagem": perdidos, "frequencia_controlador_hz": freq, "segundos_navegando": round(navegando, 1),
                "por_minuto": round(60.0 * perdidos / navegando, 2) if navegando else None,
                "taxa_pct": round(100.0 * perdidos / (navegando * freq), 2) if navegando and freq else None,
            },
            "tempo_ate_nav2_ativo_s": res.get("nav2_ativo_s"),
            "tempo_ate_primeira_meta_aceita_s": res.get("primeira_meta_aceita_s"),
            "metas": {
                "tentadas": len(concluidas), "alcancadas": len(chegou), "falhas": len(concluidas) - len(chegou),
                "taxa_sucesso": round(len(chegou) / len(concluidas), 3) if concluidas else None,
                "tempo_medio_s": round(sum(m["duracao_s"] for m in chegou) / len(chegou), 2) if chegou else None,
                "lista": lista,
            },
            "disco": disco(pasta),
            "zram": parado().zram(),
            "boot": parado().boot(),
            "processos_que_morreram": mortos,
            "erro": res.get("erro"),
        },
        "nota": a.nota,
        "logs": pasta,
    }
    saida = a.saida or os.path.join(os.path.dirname(pasta), f"bench-{os.path.basename(pasta)}-{plano['perfil']}.json")
    os.makedirs(os.path.dirname(os.path.abspath(saida)), exist_ok=True)
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.write("\n")
    r = dados["resultados"]
    num = lambda v: "—" if v is None else f"{v:.0f}"  # noqa: E731
    print(f"gros bench: metas {r['metas']['alcancadas']}/{r['metas']['tentadas']} · RAM ociosa {r['ram_ociosa_mb']} MB · "
          f"PSS da simulação {num(total['pss_medio_mb'])} MB · CPU {num(total['cpu_medio_pct'])}% de 1 núcleo · "
          f"tempo real {r['fator_tempo_real'] if r['fator_tempo_real'] is not None else '—'} · ciclos perdidos {perdidos}")
    print(f"gros bench: JSON em {saida}")
    codigo = 0
    if mortos or not chegou:
        for m in mortos:
            print(f"gros: processo morreu: {m}", file=sys.stderr)
        print(f"gros bench: FALHOU ({'; '.join(falhas(dados))})", file=sys.stderr)
        codigo = 1
    if base is not None:
        aviso_cenario(base, dados)
        informar_boot(base, dados)
        linhas = comparar(base, dados)
        print(formatar(linhas, os.path.basename(a.comparar)[:10], "agora"))
        codigo = codigo or julgar(base, dados, linhas)
    return codigo


def _sim():
    return _modulo("gros_cli_sim_bench", "sim.py")


def _versao(gros):
    c = gros.conf()
    return c["distro"].get("versao", "?") if c.has_section("distro") else "?"
