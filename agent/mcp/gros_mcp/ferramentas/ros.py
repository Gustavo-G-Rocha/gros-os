"""ROS 2: ambiente, grafo, amostra de tópico (plano 5.5, "ROS"). Tudo leitura. O resto está nos ros_*.py ao lado.

O ambiente do ROS é carregado UMA vez: `bash -c '. "$1" && env -0' _ /opt/ros/<distro>/setup.bash` — o caminho
vai como argumento posicional, nunca dentro do texto do script. Depois, `ros2` roda direto, com argumentos em
lista e sem daemon (--no-daemon: ler o grafo não deixa processo para trás).
Workspaces do usuário NÃO são carregados aqui (carregar = executar código do workspace).
"""
from __future__ import annotations

import configparser
import glob
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .. import config, executar
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, lista, texto
from . import _comum as c

_AMBIENTE: dict[tuple, dict] = {}       # escolhas do usuário -> ambiente já carregado


def distro_ros() -> str:
    return re.sub(r"[^a-z]", "", c.distro().get("ros", "lyrical")) or "lyrical"


def setup_ros() -> str:
    return os.path.join(config.var("GROS_ROS_RAIZ", "/opt/ros"), distro_ros(), "setup.bash")


DESCOBERTA = {"local": "LOCALHOST", "lan": "SUBNET"}
# do ros.env, só o que muda como o ROS fala: LD_PRELOAD, PYTHONPATH ou uma configuração do Zenoh com plugin fariam
# uma leitura executar outro código
RE_VAR_ROS = re.compile(r"^(ROS|RMW)_[A-Z0-9_]+$")
RE_VALOR_ROS = re.compile(r"^[A-Za-z0-9_.,:;/@=+ -]*$")


CAMPOS_CONF = {"descoberta": "ROS_AUTOMATIC_DISCOVERY_RANGE", "dominio": "ROS_DOMAIN_ID", "rmw": "RMW_IMPLEMENTATION"}
SESSAO = "o ambiente desta sessão"


def ros_env_usuario(origem: dict | None = None) -> dict:
    """O ambiente ROS efetivo, na mesma ordem do `gros ros` (tools/gros/cli/ros.py, ler_ros_env): /etc/gros/ros.conf ->
    ~/.config/gros/ros.conf -> ~/.config/gros/ros.env. Um teste compara com o `gros ros status`.
    `origem`, se vier, recebe de que arquivo saiu cada variável."""
    base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "gros")
    origem = {} if origem is None else origem
    origem.update({CAMPOS_CONF["descoberta"]: "padrão do GROS", CAMPOS_CONF["dominio"]: "padrão do GROS"})
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_dict({"ambiente": {"descoberta": "local", "dominio": "0", "rmw": ""}})
    for arquivo in (os.path.join(c.etc(), "ros.conf"), os.path.join(base, "ros.conf")):
        antes = dict(cp["ambiente"])
        try:
            cp.read(arquivo, encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            continue
        so_este = configparser.ConfigParser(interpolation=None)
        so_este.read(arquivo, encoding="utf-8")
        for campo, var in CAMPOS_CONF.items():
            if so_este.has_option("ambiente", campo) and (cp["ambiente"][campo].strip() or antes[campo].strip()):
                origem[var] = c.curto(arquivo)
    amb = cp["ambiente"]
    v = {"ROS_AUTOMATIC_DISCOVERY_RANGE": DESCOBERTA.get(amb["descoberta"].strip(), "LOCALHOST"),
         "ROS_DOMAIN_ID": amb["dominio"].strip() or "0"}
    if amb["rmw"].strip():
        v["RMW_IMPLEMENTATION"] = amb["rmw"].strip()
    for linha in (c.ler(os.path.join(base, "ros.env")) or "").splitlines():
        linha = linha.strip()
        if "=" in linha and not linha.startswith("#"):
            k, val = (x.strip() for x in linha.split("=", 1))
            if RE_VAR_ROS.match(k) and RE_VALOR_ROS.match(val):
                v[k] = val
                origem[k] = c.curto(os.path.join(base, "ros.env"))
    return v


def rmw_instalado(rmw: str) -> bool:
    return bool(re.fullmatch(r"rmw_[a-z0-9_]+", rmw)) and os.path.exists(
        os.path.join(os.path.dirname(setup_ros()), "lib", f"lib{rmw}.so"))


def escolhas_ros(origem: dict | None = None) -> dict:
    """O que vale agora: a configuração e, por cima, o que a sessão já definiu. RMW que não está instalado sai (o
    `gros ros on` faz o mesmo: com ele o ros2 nem abre)."""
    origem = {} if origem is None else origem
    v = ros_env_usuario(origem)
    for k in ("ROS_DOMAIN_ID", "ROS_AUTOMATIC_DISCOVERY_RANGE", "RMW_IMPLEMENTATION", "ROS_STATIC_PEERS"):
        if os.environ.get(k):
            v[k], origem[k] = os.environ[k], SESSAO
    if v.get("RMW_IMPLEMENTATION") and not rmw_instalado(v["RMW_IMPLEMENTATION"]):
        del v["RMW_IMPLEMENTATION"]
    return v


def ambiente_ros() -> dict | None:
    setup = setup_ros()
    if not os.path.isfile(setup):
        return None
    escolhas = escolhas_ros()
    chave = tuple(sorted(escolhas.items()))              # `gros ros domain 5` no meio da sessão recarrega
    if chave in _AMBIENTE:
        return _AMBIENTE[chave]
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AMENT_", "COLCON_", "ROS_", "RMW_", "PYTHON", "BASH_"))}
    # o setup.bash e o ros2 abrem o Python do sistema: sem isto, um usercustomize.py em ~/.local rodaria dentro de uma leitura
    base["PYTHONNOUSERSITE"] = "1"
    base["PATH"] = config.path_confiavel()
    base.update(escolhas)
    r = executar.rodar(["bash", "--norc", "--noprofile", "-c", '. "$1" >/dev/null 2>&1 && env -0', "gros-ros", setup],
                       timeout=30, env_base=base)
    if not r.ok:
        return None
    env = {}
    for par in r.out.split("\0"):
        if "=" in par:
            k, v = par.split("=", 1)
            env[k] = v
    env["PYTHONUNBUFFERED"] = "1"
    env["RCUTILS_COLORIZED_OUTPUT"] = "0"
    _AMBIENTE[chave] = env
    return env


def ros2(ctx, args: list[str], timeout: float = 20) -> executar.Saida:
    env = ambiente_ros()
    if env is None:
        raise ErroFerramenta(f"ROS 2 {distro_ros()} não está instalado nesta máquina (gros install gros-ros).")
    return ctx.rodar(["ros2", *args], timeout=timeout, env_base=env)


def workspaces() -> list[dict]:
    """Os workspaces da pasta pessoal (têm src/): ~/ros_ws/<nome>, ~/<nome>_ws e o próprio ~/ros_ws."""
    home, ws = os.path.expanduser("~"), []
    for cand in sorted(set(glob.glob(os.path.join(home, "ros_ws", "*")) + glob.glob(os.path.join(home, "*_ws"))
                           + glob.glob(os.path.join(home, "ros_ws")))):
        if os.path.isdir(os.path.join(cand, "src")):
            ws.append({"caminho": c.curto(cand), "compilado": os.path.isfile(os.path.join(cand, "install", "setup.bash")),
                       "pacotes_src": len(glob.glob(os.path.join(cand, "src", "**", "package.xml"), recursive=True))})
    return ws


def _sem_ros() -> dict | None:
    if not os.path.isfile(setup_ros()):
        return {"disponivel": False, "motivo": f"ROS 2 {distro_ros()} não está instalado (gros install gros-ros)"}
    return None


@ferramenta("ros_ambiente", "Ambiente ROS 2",
            "Distro do ROS, RMW, ROS_DOMAIN_ID, alcance da descoberta (só esta máquina ou rede) e de que arquivo veio cada "
            "valor; RMWs instalados e workspaces encontrados (compilados ou não).", "leitura")
def ros_ambiente(a, ctx):
    d = distro_ros()
    raiz = os.path.dirname(setup_ros())
    origem = {}
    u = escolhas_ros(origem)
    pedido = os.environ.get("RMW_IMPLEMENTATION") or ros_env_usuario().get("RMW_IMPLEMENTATION")
    rmws = sorted({re.sub(r"^librmw_(.+)\.so$", r"rmw_\1", os.path.basename(p))
                   for p in glob.glob(os.path.join(raiz, "lib", "librmw_*_cpp.so"))
                   if "__" not in os.path.basename(p) and "_shared_" not in os.path.basename(p)})
    alcance = u.get("ROS_AUTOMATIC_DISCOVERY_RANGE")
    return {"distro": d, "instalado": os.path.isfile(setup_ros()), "setup": setup_ros(),
            "rmw": u.get("RMW_IMPLEMENTATION") or "padrão (rmw_fastrtps_cpp)",
            **({"rmw_pedido_mas_ausente": pedido} if pedido and "RMW_IMPLEMENTATION" not in u else {}),
            "rmws_instalados": rmws,
            "dominio": u.get("ROS_DOMAIN_ID"),
            "descoberta": {"valor": alcance, "significa": {"LOCALHOST": "só esta máquina", "SUBNET": "rede local",
                                                           "OFF": "desligada", "SYSTEM_DEFAULT": "padrão do RMW"}.get(alcance or "", "?")},
            "de_onde_veio": {k: origem.get(k, "padrão do ROS") for k in sorted({*u, "RMW_IMPLEMENTATION"})},
            "carregado_nesta_sessao": [p for p in os.environ.get("AMENT_PREFIX_PATH", "").split(":") if p],
            "workspaces": workspaces(), "mudar": "gros ros domain <id> · gros ros net local|lan"}


def _pares(saida: str) -> list[dict]:
    itens = []
    for linha in saida.splitlines():
        m = re.match(r"^(\S+)\s+\[(.+)\]$", linha.strip())
        if m:
            itens.append({"nome": m.group(1), "tipo": m.group(2)})
        elif linha.strip().startswith("/"):
            itens.append({"nome": linha.strip(), "tipo": None})
    return itens


PARTES = ["nos", "topicos", "servicos", "acoes"]
PARTIDA_S = 25      # o ros2 (Python) pode levar vários segundos só para abrir numa máquina carregada


def ros2_fluxo(args: list[str], timeout: float, parar) -> executar.Saida:
    env = ambiente_ros()
    if env is None:
        raise ErroFerramenta(f"ROS 2 {distro_ros()} não está instalado nesta máquina (gros install gros-ros).")
    return executar.rodar_fluxo(["ros2", *args], timeout=timeout, parar=parar, env_base=env)


def _medir_hz(topico: str, segundos: int) -> dict:
    """Mede por `segundos` contados a partir da primeira taxa impressa (a partida do ros2 não conta)."""
    marca = {}

    def parar(texto):
        if "average rate:" in texto:
            marca.setdefault("t0", time.monotonic())
            return time.monotonic() - marca["t0"] >= segundos
        return False
    h = ros2_fluxo(["topic", "hz", "--window", "100", topico], PARTIDA_S + segundos + 5, parar)
    taxas = re.findall(r"average rate: ([\d.]+)", h.out)
    if not taxas:
        return {"hz": None, "hz_motivo": "nenhuma mensagem no período"}
    return {"hz": float(taxas[-1]), "hz_amostras": len(taxas)}


@ferramenta("ros_grafo", "Grafo do ROS 2",
            "Nós, tópicos, serviços e ações em execução (com tipos). Com 'topico': publicadores/assinantes com QoS e, "
            "se pedir, a frequência real medida.", "leitura",
            {"incluir": lista("O que listar (padrão: tudo).", texto("Parte.", enum=PARTES), 1, 4),
             "topico": texto("Detalhar este tópico (ex.: /scan).", c.TOPICO_ROS, maximo=200),
             "medir_hz": booleano("Medir a frequência do 'topico' (leva 'segundos')."),
             "segundos": inteiro("Tempo de descoberta/medição.", 1, 10, 2)}, timeout=90)
def ros_grafo(a, ctx):
    falta = _sem_ros()
    if falta:
        return falta
    incluir = [p for p in PARTES if p in (a.get("incluir") or PARTES)]
    espera = ["--no-daemon", "--spin-time", str(a["segundos"])]
    cmds = {"nos": ["node", "list", *espera], "topicos": ["topic", "list", "-t", *espera],
            "servicos": ["service", "list", "-t", *espera], "acoes": ["action", "list", "-t"]}
    trabalhos = {p: cmds[p] for p in incluir}
    if a.get("topico"):
        trabalhos["_info"] = ["topic", "info", "-v", "--no-daemon", "--spin-time", str(a["segundos"]), a["topico"]]
    ambiente_ros()                                   # carrega uma vez antes de abrir as threads
    with ThreadPoolExecutor(max_workers=len(trabalhos)) as ex:
        saidas = dict(zip(trabalhos, ex.map(lambda cmd: ros2(ctx, cmd, timeout=PARTIDA_S + a["segundos"] + 10),
                                            trabalhos.values())))
    res = {"distro": distro_ros()}
    for parte in incluir:
        r = saidas[parte]
        if not r.ok:
            res[parte] = {"erro": r.resumo_erro(2)}
        else:
            res[parte] = ([l.strip() for l in r.out.splitlines() if l.strip()] if parte == "nos" else _pares(r.out))[:300]
    if a.get("topico"):
        r = saidas["_info"]
        det = {"topico": a["topico"]}
        if r.ok:
            linhas = r.out.splitlines()
            det["tipo"] = next((l.split(":", 1)[1].strip() for l in linhas if l.startswith("Type:")), None)
            det["publicadores"] = next((int(l.split(":")[1]) for l in linhas if l.startswith("Publisher count")), None)
            det["assinantes"] = next((int(l.split(":")[1]) for l in linhas if l.startswith("Subscription count")), None)
            det["qos"] = sorted({c.cortar(l.strip(), 120) for l in linhas
                                 if l.strip().startswith(("Reliability:", "Durability:", "History (Depth):"))})
        else:
            det["erro"] = r.resumo_erro(2)
        if a["medir_hz"]:
            det.update(_medir_hz(a["topico"], a["segundos"]))
        res["detalhe"] = det
    return res


@ferramenta("ros_topico_amostra", "Amostra de tópico",
            "Lê N mensagens de um tópico (ros2 topic echo) com tempo-limite. Por padrão esconde vetores grandes "
            "(ex.: os 'ranges' de um LaserScan).", "leitura",
            {"topico": texto("Tópico (ex.: /odom).", c.TOPICO_ROS, maximo=200),
             "mensagens": inteiro("Quantas mensagens.", 1, 10, 1),
             "segundos": inteiro("Tempo máximo esperando, depois que o ros2 abriu.", 1, 30, 5),
             "vetores": booleano("Mostrar vetores (arrays) também."),
             "tamanho_campo": inteiro("Corta textos/vetores com mais que isso.", 8, 512, 64)}, ["topico"], timeout=90)
def ros_topico_amostra(a, ctx):
    falta = _sem_ros()
    if falta:
        return falta
    args = ["topic", "echo", "--truncate-length", str(a["tamanho_campo"])]
    if not a["vetores"]:
        args.append("--no-arr")
    args.append(a["topico"])
    n = a["mensagens"]
    r = ros2_fluxo(args, PARTIDA_S + a["segundos"],
                   lambda texto: len(re.findall(r"^---\s*$", texto, flags=re.M)) >= n)
    blocos = [b.strip() for b in re.split(r"^---\s*$", r.out, flags=re.M) if b.strip()]
    avisos = [b for b in blocos if b.startswith(("WARNING:", "ERROR:"))]
    msgs = [c.cortar(b, 4000) for b in blocos if b not in avisos][:n]
    res = {"topico": a["topico"], "mensagens": msgs, "recebidas": len(msgs)}
    if avisos:
        res["avisos"] = [c.cortar(x, 300) for x in avisos[:3]]
    if not msgs:
        erro = r.err.strip().splitlines()[-1:] if r.err.strip() else []
        res["motivo"] = c.cortar(erro[0], 300) if erro else \
            f"nenhuma mensagem no tempo pedido ({a['segundos']} s) — o tópico existe? veja ros_grafo"
    return res
