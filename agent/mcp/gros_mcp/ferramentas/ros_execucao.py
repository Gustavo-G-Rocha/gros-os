"""ROS 2: o que roda por minutos (simulação, medição, compilação, gravação) e a criação de workspace. ADR 0034.

Tudo que demora é ctx.tarefa(): a ferramenta responde na hora, o systemd do usuário segura o processo com teto de memória, e
parar derruba tudo. Quem simula, mede e compila é o `gros`; aqui só se escolhe argumento e se lê o resultado.
"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re
import shutil

from .. import config, executar
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, lista, texto
from . import _comum as c
from . import _ros as r
from . import ros

ESPERAR = inteiro("Com acao=estado: espera até tantos segundos por novidade antes de responder.", 0, r.ESPERA_MAX_S, 0)
# o Gazebo com o Nav2 passa de metade de 8 GB na subida; o teto é para ele morrer antes de a sessão ficar sem RAM
MEMORIA_SIM = {0: "50%", 1: "50%", 2: "70%", 3: "70%"}


def sem_saida(e: dict) -> dict:
    """O estado da tarefa sem as linhas de log: quando deu certo, elas só gastam contexto."""
    return {k: v for k, v in e.items() if k != "saida"}


# ---------------------------------------------------------------- simulação

def ler_sim(e: dict) -> dict:
    """O que o `gros sim` disse até agora: se está pronto e, com meta, se chegou."""
    log = r.texto_do_log(e)
    chegou = re.search(r"^gros sim: CHEGOU à meta .*$", log, re.M)
    nao = re.search(r"^gros sim: NÃO chegou à meta .*$", log, re.M)
    pronto = re.search(r"^gros sim: rodando\.", log, re.M)
    res = {"pronta": bool(pronto or chegou)}
    if "--meta" in (e.get("comando") or ""):
        res["resultado"] = "CHEGOU" if chegou else "NÃO CHEGOU" if nao or not e["rodando"] else "a caminho"
        if chegou or nao:
            res["detalhe"] = (chegou or nao).group(0).removeprefix("gros sim: ")
    problemas = [l for l in log.splitlines() if re.match(r"gros: (AVISO|processo)|gros sim: (o Nav2 não ficou|a simulação terminou sozinha)", l)]
    return {**res, **({"avisos": [c.cortar(p, 300) for p in problemas[:8]]} if problemas else {})}


@ferramenta("ros_sim", "Simulação do TurtleBot",
            "Liga, acompanha e desliga a simulação do GROS com Nav2, uma por vez. Níveis: 0 sem física (o mais leve), 1 simulador 2D, "
            "2 Gazebo sem janela, 3 Gazebo com janela. Com 'meta', manda o robô até lá e o estado diz CHEGOU ou NÃO CHEGOU; sem "
            "'meta', fica ligada até acao=parar ou acabar o tempo. Só esta máquina enxerga a simulação.", "outro",
            {"acao": texto("O que fazer.", enum=["iniciar", "estado", "parar"]),
             "robo": texto("Robô.", enum=["tb3", "tb4"], default="tb3"),
             "nivel": inteiro("Nível de custo.", 0, 3, 0),
             "perfil": texto("Perfil do Nav2 (sem isto, o da máquina).", enum=["lite", "padrao"]),
             "meta": texto("Destino no mapa em metros, 'X Y' (ex.: '0.5 1.8').", r"^-?\d{1,3}(\.\d{1,3})? -?\d{1,3}(\.\d{1,3})?$", maximo=20),
             "janela": booleano("Abrir o RViz na tela."),
             "minutos": inteiro("Prazo: para chegar à meta (padrão 5) ou para desligar sozinha (padrão 30).", 1, 240),
             "esperar": ESPERAR}, ["acao"], timeout=70)
def ros_sim(a, ctx):
    if a["acao"] == "estado":
        e = r.esperar(ctx, "sim", a["esperar"], lambda e: ler_sim(e)["pronta"] and "--meta" not in (e.get("comando") or ""))
        lido = ler_sim(e) if e.get("log") else {}
        return {**(sem_saida(e) if lido.get("pronta") else e), **lido}
    if a["acao"] == "parar":
        return sem_saida(ctx.tarefa("parar", "sim"))
    r.exigir_ros()
    r.exigir_simulacao_parada("só cabe uma por vez")
    if (a["janela"] or a["nivel"] == 3) and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ErroFerramenta("janela e nível 3 precisam da tela, e esta sessão não tem uma: use o nível 0 ou 2 sem janela")
    tempo = 60 * (a.get("minutos") or (5 if a.get("meta") else 30))
    cmd = ["gros", "sim", a["robo"], "--level", str(a["nivel"]), "--tempo", str(tempo)]
    cmd += ["--perfil", a["perfil"]] if a.get("perfil") else []
    cmd += ["--meta", *a["meta"].split()] if a.get("meta") else []
    cmd += ["--gui"] if a["janela"] else []
    e = ctx.tarefa("iniciar", "sim", cmd, memoria=MEMORIA_SIM[a["nivel"]], limite_s=2 * tempo + 600, env=r.env_da_tarefa())
    return {**e, "acompanhar": "ros_sim acao=estado esperar=45 (o Nav2 leva de 20 s a 2 min para subir)",
            "resumo": f"simulação do {a['robo']} no nível {a['nivel']}" + (f" até ({a['meta']})" if a.get("meta") else "")}


# ---------------------------------------------------------------- bench

def pasta_do_bench() -> str:
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "gros", "bench")


def medidas() -> list[tuple[str, dict]]:
    """Os JSON do gros bench que dá para ler, do mais novo para o mais velho."""
    achadas = []
    for arq in sorted(glob.glob(os.path.join(pasta_do_bench(), "bench-*.json")), key=os.path.getmtime, reverse=True)[:60]:
        try:
            achadas.append((arq, r.modulo_do_gros("bench").carregar(arq)))
        except (OSError, ValueError):
            continue
    return achadas


def o_que_mudou(base: dict, atual: dict) -> list[dict]:
    """As métricas que mudaram mais que o ruído e que 10%, para melhor ou para pior: a régua do `gros bench --comparar`."""
    b = r.modulo_do_gros("bench")
    ruido = {m[0].replace("resultados.", ""): m[2] for m in b.metricas_de(base) + b.metricas_de(atual)}
    mudou = []
    for l in b.comparar(base, atual):
        if l["sumiu"]:
            mudou.append({"metrica": l["metrica"], "antes": l["base"], "agora": None, "ficou": "pior: não foi medida"})
        elif l["delta"] is not None and abs(l["delta"]) > ruido[l["metrica"]] and (not l["base"] or abs(l["delta"] / l["base"]) > b.LIMITE):
            melhor = (l["delta"] < 0) == (l["melhor"] == "menor")
            mudou.append({"metrica": l["metrica"], "antes": l["base"], "agora": l["atual"], "unidade": l["unidade"],
                          "mudou_pct": l["delta_pct"], "ficou": "melhor" if melhor else "pior"})
    return mudou


def ler_bench(e: dict) -> dict:
    """A medida desta rodada e o que mudou desde a última que serve de comparação."""
    b, todas = r.modulo_do_gros("bench"), medidas()
    inicio = datetime.datetime.fromisoformat(e["inicio"]).timestamp() if e.get("inicio") else 0
    if not todas or os.path.getmtime(todas[0][0]) < inicio - 1:
        return {"medida": None, "motivo": "esta rodada não gravou medida: veja a saída"}
    arq, atual = todas[0]
    res, ruim = atual["resultados"], b.falhas(atual)
    total = res.get("total") or {}
    medida = {"json": c.curto(arq), "data": atual.get("data"), "cenario": {k: (atual.get("cenario") or {}).get(k) for k in ("perfil", "nivel", "controlador", "render", "duracao_s")},
              "metas": {k: (res.get("metas") or {}).get(k) for k in ("alcancadas", "tentadas")}, "cpu_medio_pct": total.get("cpu_medio_pct"),
              "ram_mb": total.get("pss_medio_mb"), "fator_tempo_real": res.get("fator_tempo_real"), "ciclos_perdidos": (res.get("ciclos_perdidos") or {}).get("contagem"),
              "carga_durante": res.get("carga_media_durante")}
    if ruim:
        return {"medida": medida, "falhou": ruim}
    base = next(((x, d) for x, d in todas[1:] if not b.falhas(d) and not b.cenario_diferente(d, atual)), None)
    if base is None:
        return {"medida": medida, "comparacao": "primeira medida deste cenário nesta máquina: não há com o que comparar"}
    mudou, boot = o_que_mudou(base[1], atual), b.boot_diferente(base[1], atual)
    return {"medida": medida, "comparada_com": {"json": c.curto(base[0]), "data": base[1].get("data"), "nota": base[1].get("nota") or None},
            "mudou": mudou, "comparacao": f"{len(mudou)} métrica(s) mudaram além do ruído" if mudou else "nada mudou além do ruído",
            **({"boot_diferente": [f"{k}: {x or 'padrão'} -> {y or 'padrão'}" for k, x, y in boot]} if boot else {})}


@ferramenta("ros_bench", "Medir a simulação",
            "Roda o cenário fixo do gros bench (TurtleBot 3, sequência de metas) e compara com a última medida do mesmo cenário nesta "
            "máquina: devolve só o que mudou além do ruído. É o antes e depois de qualquer otimização. Leva alguns minutos e não "
            "convive com outra simulação.", "outro",
            {"acao": texto("O que fazer.", enum=["iniciar", "estado", "parar"]),
             "perfil": texto("Perfil.", enum=["lite", "padrao"], default="lite"),
             "nivel": {"type": "integer", "enum": [0, 2], "default": 2, "description": "0 sem física, 2 Gazebo sem janela."},
             "duracao": inteiro("Segundos de navegação medidos.", 30, 600, 120),
             "nota": texto("O que mudou desde a última medida (fica gravado nela).", r"^[^-].*$", maximo=200),
             "esperar": ESPERAR}, ["acao"], timeout=70)
def ros_bench(a, ctx):
    if a["acao"] == "estado":
        e = r.esperar(ctx, "bench", a["esperar"])
        if e["rodando"]:
            return e
        lido = ler_bench(e) if e["estado"] in ("terminou", "falhou", "nunca_rodou") else {}
        return {**(sem_saida(e) if lido.get("medida") and not lido.get("falhou") else e), **lido}
    if a["acao"] == "parar":
        return sem_saida(ctx.tarefa("parar", "bench"))
    r.exigir_ros()
    r.exigir_simulacao_parada("ela estragaria a medida")
    cmd = ["gros", "bench", "--perfil", a["perfil"], "--level", str(a["nivel"]), "--duracao", str(a["duracao"])]
    cmd += ["--nota", a["nota"]] if a.get("nota") else []
    e = ctx.tarefa("iniciar", "bench", cmd, memoria=MEMORIA_SIM[a["nivel"]], limite_s=a["duracao"] + 900, env=r.env_da_tarefa())
    return {**e, "acompanhar": "ros_bench acao=estado esperar=50", "resumo": f"medindo o perfil {a['perfil']} no nível {a['nivel']}"}


# ---------------------------------------------------------------- workspace e compilação

def json_do_gros(texto_saida: str) -> dict | None:
    """A última linha que é um objeto JSON: antes dela vêm os avisos."""
    for linha in reversed(texto_saida.splitlines()):
        if linha.startswith("{"):
            try:
                d = json.loads(linha)
            except ValueError:
                continue
            if isinstance(d, dict):
                return d
    return None


@ferramenta("ros_workspace_criar", "Criar workspace do ROS",
            "Cria ~/ros_ws/<nome> com src/, CLAUDE.md, .envrc, .gitignore, padrões do colcon e git (gros ros novo). Nunca mexe numa "
            "pasta que já existe.", "outro", {"nome": texto("Nome do workspace.", r.NOME, maximo=64)}, ["nome"], timeout=30)
def ros_workspace_criar(a, ctx):
    s = ctx.mudar(["gros", "ros", "novo", a["nome"], "--json"])
    d = json_do_gros(s.out)
    if not s.ok or not d or not d.get("ok"):
        raise ErroFerramenta(f"não criei o workspace: {s.resumo_erro()}")
    return {"workspace": c.curto(d["workspace"]), "git": d.get("git"), "compilar": f"ros_build acao=iniciar workspace={a['nome']}",
            "resumo": f"workspace {c.curto(d['workspace'])} criado"}


def achar_workspace(nome: str) -> str:
    """O caminho de um workspace da lista do ros_ambiente, pelo nome da pasta ou pelo ~/caminho."""
    todos = [w["caminho"] for w in ros.workspaces()]
    certos = [w for w in todos if w == nome.rstrip("/")] or [w for w in todos if os.path.basename(w) == nome]
    if len(certos) != 1:
        raise ErroFerramenta(f"não achei o workspace {nome}; há: {', '.join(todos) or 'nenhum (ros_workspace_criar cria)'}")
    return os.path.expanduser(certos[0])


def parar_escopos(ctx) -> None:
    """O colcon do GROS compila num escopo próprio do systemd (ADR 0031), fora da tarefa: parar a tarefa não o alcança. Só os
    que saíram daqui, que levam a marca do gros-mcp no ambiente; a compilação do dono num terminal continua."""
    s = ctx.rodar(["systemctl", "--user", "list-units", "--no-legend", "--plain", "gros-colcon-*.scope"], timeout=10)
    marca = "=".join(executar.MARCA).encode()
    for pid in re.findall(r"^gros-colcon-(\d+)\.scope", s.out, re.M):
        try:
            with open(os.path.join(config.var("GROS_PROC", "/proc"), pid, "environ"), "rb") as f:
                nosso = marca in f.read().split(b"\0")
        except OSError:
            continue
        if nosso:
            ctx.mudar(["systemctl", "--user", "stop", f"gros-colcon-{pid}.scope"], timeout=20)


@ferramenta("ros_build", "Compilar workspace",
            "Compila um workspace com o colcon do GROS (tarefas pela RAM livre, teto de memória) e devolve os pacotes que passaram, os "
            "que falharam e as primeiras linhas de cada erro.", "outro",
            {"acao": texto("O que fazer.", enum=["iniciar", "estado", "parar"]),
             "workspace": texto("Nome em ~/ros_ws ou o caminho que o ros_ambiente mostra.", r"^(~/)?[A-Za-z][A-Za-z0-9_/-]*$", maximo=200),
             "pacotes": lista("Só estes e o que eles precisam (padrão: todos).", texto("Pacote.", r"^[A-Za-z][A-Za-z0-9_-]*$", maximo=100), 1, 50),
             "esperar": ESPERAR}, ["acao"], timeout=70)
def ros_build(a, ctx):
    if a["acao"] == "estado":
        e = r.esperar(ctx, "build", a["esperar"])
        d = None if e["rodando"] or not e.get("log") else json_do_gros(r.texto_do_log(e))
        if not d:
            return e
        return {**sem_saida(e), **{k: d.get(k) for k in ("ok", "workspace", "segundos", "pacotes_ok", "falhos", "nao_compilados", "avisos", "log")}}
    if a["acao"] == "parar":
        e = ctx.tarefa("parar", "build")
        parar_escopos(ctx)
        return sem_saida(e)
    if not a.get("workspace"):
        raise ErroFerramenta("diga o workspace (ros_ambiente lista os que existem)")
    ws = achar_workspace(a["workspace"])
    e = ctx.tarefa("iniciar", "build", ["gros", "ros", "build", ws, *a.get("pacotes", []), "--json"], limite_s=4 * 3600, pasta=ws, env=r.env_da_tarefa())
    return {**e, "acompanhar": "ros_build acao=estado esperar=50", "resumo": f"compilando {c.curto(ws)}"}


# ---------------------------------------------------------------- bags

SOBRA_MB = 2048               # espaço que a gravação nunca ocupa
# tópicos que fazem o robô se mexer: tocar um bag não pode dirigir um robô ligado nesta máquina
TIPOS_DE_COMANDO = re.compile(r"/(Twist|TwistStamped|AckermannDrive|AckermannDriveStamped|JointTrajectory|JointJog|JointGroupVelocityCommand)$")
NOME_DE_COMANDO = re.compile(r"(cmd_vel|/commands?$|/joint_trajectory$)")


def pasta_dos_bags() -> str:
    return os.path.join(os.path.expanduser("~"), "ros-bags")


def ler_bag(pasta: str) -> dict:
    """O que o metadata.yaml diz do bag (sem PyYAML: o formato é gerado pelo rosbag2)."""
    meta = c.ler(os.path.join(pasta, "metadata.yaml"), 5_000_000)
    mb = round(sum(os.path.getsize(p) for p in glob.glob(os.path.join(glob.escape(pasta), "*")) if os.path.isfile(p)) / 2**20, 1)
    if meta is None:
        return {"nome": os.path.basename(pasta), "mb": mb, "completo": False}
    dur = re.search(r"^  duration:\s*\n\s+nanoseconds: (\d+)", meta, re.M)
    total = re.search(r"^  message_count: (\d+)", meta, re.M)
    topicos = [{"topico": n.strip("'\""), "tipo": t.strip("'\"")} for n, t in re.findall(r"^\s+name: (\S+)\n\s+type: (\S+)", meta, re.M)]
    return {"nome": os.path.basename(pasta), "mb": mb, "completo": True, "segundos": round(int(dur.group(1)) / 1e9, 1) if dur else None,
            "mensagens": int(total.group(1)) if total else None, "topicos": topicos}


def bags() -> list[str]:
    return sorted((p for p in glob.glob(os.path.join(glob.escape(pasta_dos_bags()), "*")) if os.path.isdir(p) and not os.path.islink(p)),
                  key=os.path.getmtime, reverse=True)


def gravar(a, ctx) -> dict:
    if not a.get("topicos") and not a["tudo"]:
        raise ErroFerramenta("diga os tópicos a gravar (ros_grafo lista), ou tudo=true")
    env = r.env_da_tarefa(com_ros=True)
    pasta = os.path.join(pasta_dos_bags(), a.get("nome") or datetime.datetime.now().strftime("bag-%Y%m%d-%H%M%S"))
    if os.path.lexists(pasta):
        raise ErroFerramenta(f"já existe {c.curto(pasta)}: escolha outro nome")
    livre = shutil.disk_usage(os.path.expanduser("~")).free // 2**20
    if livre < a["limite_mb"] + SOBRA_MB:
        raise ErroFerramenta(f"só há {livre} MB livres, e a gravação pode ocupar {a['limite_mb']} MB deixando {SOBRA_MB} de sobra: "
                             "diminua limite_mb ou libere espaço")
    topicos = [] if a["tudo"] else ["/" + t.lstrip("/") for t in a["topicos"]]
    ctx.antes_de_mudar(f"cria {c.curto(pasta)}")
    os.makedirs(pasta_dos_bags(), exist_ok=True)
    e = ctx.tarefa("iniciar", "bag-gravar", ["python3", "-I", os.path.join(r.AJUDANTES, "gravar_bag.py"), pasta, "--mb", str(a["limite_mb"]), "--segundos", str(a["segundos"]),
                                             "--sobra-mb", str(SOBRA_MB), *(["--tudo"] if a["tudo"] else topicos)],
                   memoria="1G", limite_s=a["segundos"] + 120, env=env)
    return {**e, "bag": c.curto(pasta), "para_sozinha_em": f"{a['segundos']} s ou {a['limite_mb']} MB", "resumo": f"gravando em {c.curto(pasta)}"}


def reproduzir(a, ctx) -> dict:
    if not a.get("nome"):
        raise ErroFerramenta("diga o nome do bag (acao=listar mostra)")
    pasta = os.path.join(pasta_dos_bags(), a["nome"])
    if pasta not in bags():
        raise ErroFerramenta(f"não há o bag {a['nome']} em ~/ros-bags (acao=listar mostra)")
    bag = ler_bag(pasta)
    if not bag["completo"]:
        raise ErroFerramenta(f"{a['nome']} não foi fechado direito: conserte com  ros2 bag reindex {c.curto(pasta)}")
    r.exigir_simulacao_parada("os tópicos dela se misturariam com os do bag")
    comandos = [t["topico"] for t in bag["topicos"] if TIPOS_DE_COMANDO.search(t["tipo"]) or NOME_DE_COMANDO.search(t["topico"])]
    if a["comandos"] and comandos:
        if not ctx.confirmar("Reproduzir comandos de movimento?", f"O bag {a['nome']} tem {', '.join(comandos)}. Se houver um robô de verdade "
                             "ligado nesta máquina, ele vai se mexer. Para parar: feche o robô ou peça para parar o bag.", a["nome"]):
            raise ErroFerramenta(f"não reproduzi: {ctx.resposta}")
        comandos = []
    toca = [t["topico"] for t in bag["topicos"] if t["topico"] not in comandos]
    if not toca:
        raise ErroFerramenta(f"o bag só tem comandos de movimento ({', '.join(comandos)}): com comandos=true eu pergunto ao dono")
    env = r.so_nesta_maquina(r.env_da_tarefa(com_ros=True))
    cmd = ["ros2", "bag", "play", pasta, "--disable-keyboard-controls", *(["--clock"] if a["relogio"] else []), *(["--loop"] if a["repetir"] else []),
           "--topics", *toca]
    limite = a["segundos"] if a["repetir"] else int(bag["segundos"] or 0) + 60
    e = ctx.tarefa("iniciar", "bag-reproduzir", cmd, memoria="1G", limite_s=limite, env=env)
    return {**e, "topicos": toca, **({"ficaram_de_fora": comandos, "por_que": "comandam movimento"} if comandos else {}),
            "resumo": f"reproduzindo {a['nome']} só nesta máquina"}


@ferramenta("ros_bag", "Gravar e reproduzir bags",
            "Grava tópicos em mcap em ~/ros-bags, sempre com limite de tempo, tamanho e espaço livre; lista; e reproduz só nesta "
            "máquina, sem os tópicos que movem o robô (cmd_vel e parecidos), a não ser com comandos=true e o ok do dono na tela.", "outro",
            {"acao": texto("O que fazer.", enum=["gravar", "reproduzir", "estado", "parar", "listar"]),
             "nome": texto("Nome do bag (gravar: opcional).", r.NOME, maximo=64),
             "topicos": lista("Tópicos a gravar.", texto("Tópico.", c.TOPICO_ROS, maximo=200), 1, 60),
             "tudo": booleano("Gravar todos os tópicos."),
             "limite_mb": inteiro("Tamanho máximo.", 10, 20480, 2048),
             "segundos": inteiro("Tempo máximo de gravação, ou de reprodução repetida.", 5, 3600, 300),
             "relogio": booleano("Reproduzir publicando o /clock do bag (para nós com use_sim_time)."),
             "repetir": booleano("Reproduzir em laço até o tempo máximo."),
             "comandos": booleano("Reproduzir também o que move o robô: pergunta ao dono.")}, ["acao"], timeout=150)
def ros_bag(a, ctx):
    if a["acao"] == "listar":
        todos = [ler_bag(p) for p in bags()[:50]]
        livre = shutil.disk_usage(os.path.expanduser("~")).free
        return {"pasta": "~/ros-bags", "bags": todos, "total_mb": round(sum(b["mb"] for b in todos), 1), "livre_gb": c.gb(livre, True)}
    if a["acao"] in ("estado", "parar"):
        res = {}
        for nome in ("bag-gravar", "bag-reproduzir"):
            e = r.estado_da_tarefa(ctx, nome, 8)
            if a["acao"] == "parar" and e["rodando"]:
                e = ctx.tarefa("parar", nome)
            fim = json_do_gros(r.texto_do_log(e)) if nome == "bag-gravar" and not e["rodando"] and e.get("log") else None
            res[nome.split("-")[1]] = {**(sem_saida(e) if fim else e), **(fim or {})}
        rodavam = [k for k, e in res.items() if e["estado"] == "parada"]
        return {**res, **({"resumo": "bag parado"} if a["acao"] == "parar" and rodavam else {})}
    r.exigir_ros()
    return gravar(a, ctx) if a["acao"] == "gravar" else reproduzir(a, ctx)
