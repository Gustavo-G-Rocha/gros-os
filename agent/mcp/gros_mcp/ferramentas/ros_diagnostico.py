"""ROS 2: o que está errado agora (ros_diagnostico) e a árvore de TF (ros_tf_checar). Tudo leitura; decisões no ADR 0034.

ros_ajudantes/coletar.py escuta o grafo e devolve números; daqui para baixo é só julgamento, em funções puras: os testes
passam dados inventados, sem ROS.
"""
from __future__ import annotations

import os
import re

from .. import config
from ..registro import ferramenta, inteiro, lista, texto
from . import _comum as c
from . import _ros as r
from . import ros

GRAVIDADE = {"falha": 0, "aviso": 1, "ok": 2}
ATRASO_TF_S = 1.0             # acima disso o Nav2 já descarta sensor (o transform_tolerance dele vai de 0,1 a 1 s)
OUTRO_RELOGIO_S = 60          # diferença que não é atraso: é outro relógio
SEM_HORA = re.compile(r"_|launch_ros_\d+$")
HZ_MINIMO = {"/scan": 3.0, "/odom": 5.0, "/tf": 5.0}
RELOGIO_NO_NO = "ros_param_escrever no={no} parametro=use_sim_time valor={valor} conserta agora; para ficar, use_sim_time:={valor} no launch ou no YAML"


def item(nome: str, estado: str, detalhe: str, conserto: str = "") -> dict:
    return {"item": nome, "estado": estado, "detalhe": detalhe, **({"conserto": conserto} if conserto else {})}


def alguns(nomes, n: int = 6) -> str:
    nomes = list(nomes)
    return ", ".join(nomes[:n]) + (f" e mais {len(nomes) - n}" if len(nomes) > n else "")


# ---------------------------------------------------------------- TF

def ultimo(quadro: str) -> str:
    return quadro.rsplit("/", 1)[-1]


def avaliar_tf(tf: list[dict], quadros: list[str], laser: list[str], relogio_vivo: bool) -> tuple[list[dict], dict]:
    """(itens, resumo). `quadros` são os que têm de estar na mesma árvore, do mais alto para o mais baixo; `laser`, os
    frame_id que os LaserScan trazem."""
    pais: dict[str, set] = {}
    for t in tf:
        pais.setdefault(t["filho"], set()).add(t["pai"])
    todos = sorted({*pais, *(t["pai"] for t in tf)})
    if not todos:
        return [item("tf", "falha", "ninguém publica /tf nem /tf_static",
                     "suba o robot_state_publisher com o URDF do robô e quem publica odom -> base_link")], {"quadros": 0}
    itens = []

    dois = {f: sorted(p) for f, p in pais.items() if len(p) > 1}
    for f, p in sorted(dois.items()):
        itens.append(item("tf", "falha", f"o quadro {f} tem {len(p)} pais: {alguns(p)}; a posição dele pula de um para o outro",
                          f"só um nó pode publicar a transformação de {f}: desligue um dos dois (publish_tf, tf_broadcast ou o "
                          "static_transform_publisher a mais)"))

    def raiz(q):
        vistos = [q]
        while pais.get(vistos[-1]):
            acima = min(pais[vistos[-1]])
            if acima in vistos:
                return min(vistos[vistos.index(acima):]), vistos[vistos.index(acima):]
            vistos.append(acima)
        return vistos[-1], None
    ilhas: dict[str, list] = {}
    lacos = set()
    for q in todos:
        topo, laco = raiz(q)
        ilhas.setdefault(topo, []).append(q)
        if laco:
            lacos.add(tuple(sorted(laco)))
    for laco in sorted(lacos):
        itens.append(item("tf", "falha", f"laço na árvore: {' -> '.join(laco)} -> {laco[0]}",
                          "um deles está publicado ao contrário (pai e filho trocados)"))

    def achar(q):
        return next((x for x in todos if x == q), None) or next((x for x in todos if ultimo(x) == q), None)
    papeis = {q: achar(q) for q in quadros}
    cadeia = [(q, papeis[q]) for q in quadros if papeis[q]] + [("laser", q) for q in laser if q in todos]
    faltam = [q for q in quadros if not papeis[q]] + [q for q in laser if q not in todos]
    topos = {nome_q: raiz(q)[0] for nome_q, q in cadeia}
    fecha = not faltam and len(set(topos.values())) <= 1 and not lacos
    quem = {"map": "a localização (AMCL ou SLAM) publica map -> odom: ela está rodando e recebeu a pose inicial?",
            "odom": "a odometria do robô publica odom -> base_link: o driver da base está rodando?"}
    if faltam:
        itens.append(item("tf", "falha", f"não existe(m) na árvore: {alguns(faltam)}",
                          quem.get(faltam[0], "confira o nome do quadro no URDF e no frame_id do sensor (maiúscula e barra contam)")))
    if len(set(topos.values())) > 1:
        # a quebra é entre o último que ainda está na primeira ilha e o primeiro que não está
        i = next(i for i in range(1, len(cadeia)) if topos[cadeia[i][0]] != topos[cadeia[i - 1][0]])
        acima, abaixo = cadeia[i - 1][1], cadeia[i][1]
        itens.append(item("tf", "falha", f"a árvore está partida entre {acima} e {abaixo}: {len(ilhas)} ilhas",
                          quem.get(cadeia[i - 1][0], f"falta quem publique o caminho de {acima} até {abaixo}: confira o robot_state_publisher e o URDF")))
    elif len(ilhas) > 1 and not lacos:
        soltos = [t for t in ilhas if not any(q in ilhas[t] for _, q in cadeia)]
        itens.append(item("tf", "aviso", f"há quadros soltos do robô: {alguns(soltos)}", "se algum nó usa esses quadros, falta a transformação até o robô"))

    for t in tf:
        if t["fixo"]:
            continue
        nome = f"{t['pai']} -> {t['filho']}"
        atraso = t.get("atraso_simulado_s") if relogio_vivo and "atraso_simulado_s" in t else t.get("atraso_parede_s")
        if atraso is None:
            continue
        if abs(atraso) > OUTRO_RELOGIO_S:
            itens.append(item("tf", "falha", f"{nome} vem com a hora de outro relógio ({abs(atraso):.0f} s de diferença)",
                              "quem publica está com use_sim_time diferente do resto" if relogio_vivo else
                              "a hora de quem publica está errada: em outra máquina, acerte o relógio (chrony); se era simulação, falta o /clock"))
        elif atraso > ATRASO_TF_S:
            itens.append(item("tf", "aviso", f"{nome} chega {atraso:.1f} s atrasada", "CPU disputada ou rede ruim: veja sistema_processos"))
        elif t.get("calado_ha_s", 0) > 2:
            itens.append(item("tf", "aviso", f"{nome} parou de chegar há {t['calado_ha_s']:.0f} s", "o nó que publica travou ou caiu"))
    resumo = {"quadros": len(todos), "ilhas": len(ilhas), "fecha": fecha, "cadeia": [q for _, q in cadeia],
              **({"faltam": faltam} if faltam else {}), **({"dois_pais": dois} if dois else {})}
    if not itens:
        itens.append(item("tf", "ok", " e ".join([", ".join(q for _, q in cadeia[:-1]), cadeia[-1][1]]) + " na mesma árvore"
                          if len(cadeia) > 1 else f"{len(todos)} quadros numa árvore só"))
    return itens, resumo


# ---------------------------------------------------------------- relógio, QoS, frequência, Nav2

def julgar_relogio(d: dict) -> list[dict]:
    clock = d["topicos"].get("/clock") or {}
    donos, sabem = clock.get("publicam") or [], [n for n in d["nos"] if n["use_sim_time"] is not None]
    ligados, desligados = [n["nome"] for n in sabem if n["use_sim_time"]], [n["nome"] for n in sabem if not n["use_sim_time"]]
    if not donos and not d["relogio"]["n"]:
        if ligados:
            return [item("relogio", "falha", f"ninguém publica /clock e {len(ligados)} nó(s) esperam por ele, parados no tempo zero: {alguns(ligados)}",
                         "no robô de verdade, use_sim_time tem de ser false: " + RELOGIO_NO_NO.format(no=ligados[0], valor="false"))]
        return [item("relogio", "ok", "relógio da máquina (sem simulação)")]
    itens = []
    if clock.get("publicadores", 1) > 1:
        itens.append(item("relogio", "falha", f"{clock['publicadores']} nós publicam /clock ({alguns(donos)}): o tempo pula",
                          "há duas simulações, ou um bag tocando com relógio junto da simulação: pare uma"))
    if not d["relogio"]["n"]:
        itens.append(item("relogio", "falha", f"{alguns(donos)} anuncia o /clock, mas ele não anda", "a simulação está em pausa ou travou"))
    # o simulador é a fonte do tempo, e o nó do ros2 launch e os escondidos (_ros2cli_…) não olham a hora: neles tanto faz
    errados = [n for n in desligados if n not in donos and not SEM_HORA.match(ultimo(n))]
    if errados:
        itens.append(item("relogio", "falha", f"há simulação (/clock) e {len(errados)} nó(s) usam o relógio da máquina: {alguns(errados)}",
                          RELOGIO_NO_NO.format(no=errados[0], valor="true")))
    if d["relogio"].get("voltas_no_tempo"):
        itens.append(item("relogio", "aviso", "o /clock andou para trás", "a simulação ou o bag recomeçou: reinicie o Nav2 e o RViz"))
    fator = d["relogio"].get("fator")
    if fator is not None and fator < 0.7:
        itens.append(item("relogio", "aviso", f"a simulação anda a {fator:.2f} do tempo real", "máquina sobrecarregada: perfil lite, nível menor em ros_sim, ou feche programas"))
    return itens or [item("relogio", "ok", f"/clock de {alguns(donos)}, seguido por {len(ligados)} nó(s)" + (f"; {fator:.2f} do tempo real" if fator else ""))]


def julgar_qos(d: dict) -> list[dict]:
    consertos = {
        "reliability": "o assinante exige RELIABLE e o publicador só oferece BEST_EFFORT: no assinante use o perfil de sensor "
                       "(rclcpp::SensorDataQoS() ou qos_profile_sensor_data)",
        "durability": "o assinante exige TRANSIENT_LOCAL e o publicador é VOLATILE: publique com transient_local (é o de mapa e "
                      "/tf_static) ou peça volatile no assinante"}
    itens = []
    for topico, t in sorted(d["topicos"].items()):
        for x in t["incompativeis"][:3]:
            itens.append(item("qos", "falha", f"{topico}: {x['assina']} nunca recebe o que {x['publica']} publica ({' e '.join(x['politicas']) or 'outra regra'})",
                              "; e ".join(consertos[k] for k in x["politicas"]) or x["motivo"]))
    return itens or [item("qos", "ok", "todo assinante consegue ouvir quem publica")]


def julgar_dados(d: dict) -> list[dict]:
    itens = []
    for topico, t in sorted(d["topicos"].items()):
        tipo = t["tipos"][0].rsplit("/", 1)[-1]
        if tipo not in ("LaserScan", "Odometry", "TFMessage") or topico == "/tf_static":
            continue
        curto = {"LaserScan": "/scan", "Odometry": "/odom", "TFMessage": "/tf"}[tipo]
        # o /tf_static e o /tf são assinados até por quem não precisa; sem publicador, quem fala é o item tf
        if not t["publicadores"]:
            if curto != "/tf" and t["assinam"]:
                itens.append(item("dados", "falha", f"ninguém publica {topico}, e {alguns(t['assinam'], 3)} espera(m) por ele",
                                  "o driver do sensor não está rodando, ou publica com outro nome (ros_grafo mostra os tópicos; "
                                  "ros2 run … --ros-args -r acerta o nome)"))
        elif not t.get("n"):
            itens.append(item("dados", "falha", f"{topico} tem publicador ({alguns(t['publicam'], 3)}) e nenhuma mensagem em {d['segundos']:.0f} s",
                              "o nó está de pé sem dado: cabo, porta serial ou IP do sensor; na simulação, ela está em pausa"))
        elif t.get("hz") and t["hz"] < HZ_MINIMO[curto]:
            itens.append(item("dados", "aviso", f"{topico} a {t['hz']:.1f} Hz (esperado: {HZ_MINIMO[curto]:.0f} ou mais)",
                              "CPU disputada ou sensor mal configurado: veja sistema_processos"))
        else:
            itens.append(item("dados", "ok", f"{topico} a {t['hz']:.1f} Hz" if t.get("hz") else f"{topico} chegando"))
    for topico, t in sorted(d["topicos"].items()):
        if topico.endswith("cmd_vel") and t.get("n") is not None:
            if not t["assinam"] and t["publicadores"]:
                itens.append(item("dados", "falha", f"ninguém obedece a {topico}", "o driver da base não está rodando ou escuta outro nome"))
            else:
                itens.append(item("dados", "ok", f"{topico} a {t['hz']:.1f} Hz" if t.get("hz") else f"{topico} quieto (o robô está parado)"))
    return itens


def julgar_nav2(d: dict) -> list[dict]:
    # o bt_navigator cria um nó interno por navegador, que só responde enquanto há meta: quem diz se está bem é o próprio bt_navigator
    com_vida = [n for n in d["nos"] if n["tem_vida"] and not n["nome"].endswith("_rclcpp_node")]
    itens = []
    parados = [n for n in com_vida if n["estado"] not in ("active", None)]
    mudos = [n["nome"] for n in com_vida if n["estado"] is None]
    if parados:
        itens.append(item("nav2", "falha", "nó(s) que não estão ativos: " + alguns(f"{n['nome']} ({n['estado']})" for n in parados),
                          "veja por quê no log do launch; depois: ros2 lifecycle set <nó> configure e activate, ou suba o Nav2 de novo (autostart:=true)"))
    if mudos:
        itens.append(item("nav2", "aviso", f"não respondeu(ram) em que estado está(ão): {alguns(mudos)}", "travado ou sem CPU: veja sistema_processos"))
    if com_vida and not itens:
        itens.append(item("nav2", "ok", f"{len(com_vida)} nós com ciclo de vida, todos ativos"))
    mapas = {t: v for t, v in d["topicos"].items() if t.endswith("costmap/costmap") and v["publicadores"]}
    vazios = [t for t, v in sorted(mapas.items()) if not v.get("n")]
    if vazios:
        itens.append(item("costmap", "falha", f"sem nenhum mapa publicado: {alguns(vazios)}",
                          "o costmap só publica depois de ter TF até o robô e, no global, o mapa: resolva primeiro os itens de tf e nav2"))
    elif mapas:
        itens.append(item("costmap", "ok", f"{alguns(sorted(mapas))} publicando"))
    for quem in ("controller_server", "planner_server"):
        if any(ultimo(n["nome"]) == quem for n in com_vida) and not any(t.endswith({"c": "local", "p": "global"}[quem[0]] + "_costmap/costmap") for t in mapas):
            itens.append(item("costmap", "falha", f"o {quem} está de pé e o costmap dele não", "o nó não terminou de configurar: veja o log do launch"))
    return itens


def julgar_nos(d: dict) -> list[dict]:
    repetidos = [n["nome"] for n in d["nos"] if n["iguais"] > 1]
    if repetidos:
        return [item("nos", "aviso", f"nome repetido: {alguns(repetidos)}", "dois nós com o mesmo nome se atrapalham nos parâmetros e "
                     "serviços: pare a cópia esquecida ou use um namespace")]
    return [item("nos", "ok", f"{len(d['nos'])} nós")]


# ---------------------------------------------------------------- a máquina: DDS, processos, RAM

VARIAVEIS = ("ROS_DOMAIN_ID", "RMW_IMPLEMENTATION", "ROS_AUTOMATIC_DISCOVERY_RANGE", "ROS_LOCALHOST_ONLY")


def processos_ros() -> list[dict]:
    """As variáveis de descoberta de cada processo do usuário que carregou o ROS (só essas: o resto do ambiente não sai daqui)."""
    lista_p = []
    for pasta in r.processos_do_usuario():
        try:
            with open(pasta + "/environ", "rb") as f:
                env = dict(x.split("=", 1) for x in f.read().decode("utf-8", "replace").split("\0") if "=" in x)
            if "AMENT_PREFIX_PATH" not in env:
                continue
            with open(pasta + "/maps", encoding="utf-8", errors="replace") as f:
                if "librcl.so" not in f.read():
                    continue
            nome = c.ler(pasta + "/comm", 100) or "?"
        except OSError:
            continue
        lista_p.append({"processo": f"{nome.strip()} ({os.path.basename(pasta)})", **{k: env.get(k, "") for k in VARIAVEIS}})
    return lista_p


def julgar_rede(processos: list[dict], nossas: dict) -> list[dict]:
    """Domínio, RMW e alcance: quem difere não se vê, e nenhum programa avisa."""
    def grupos(campo, padrao):
        g: dict[str, list] = {}
        for p in processos:
            g.setdefault(p[campo] or padrao, []).append(p["processo"])
        return g
    itens = []
    dominios, rmws = grupos("ROS_DOMAIN_ID", "0"), grupos("RMW_IMPLEMENTATION", "rmw_fastrtps_cpp")
    nosso = nossas.get("ROS_DOMAIN_ID", "0")
    if len(dominios) > 1:
        itens.append(item("rede", "falha", "nós em domínios diferentes não se veem: " + "; ".join(f"{k}: {alguns(v, 3)}" for k, v in sorted(dominios.items())),
                          f"abra todos os terminais pelo perfil GROS ROS, ou `gros ros domain {nosso}` e reinicie os nós"))
    elif dominios and nosso not in dominios:
        itens.append(item("rede", "falha", f"os nós estão no domínio {next(iter(dominios))} e esta sessão no {nosso}: por isso não aparecem aqui",
                          f"gros ros domain {next(iter(dominios))} (e reabra a sessão)"))
    if len(rmws) > 1:
        itens.append(item("rede", "falha", "nós com RMW diferente não conversam direito: " + "; ".join(f"{k}: {alguns(v, 3)}" for k, v in sorted(rmws.items())),
                          "deixe um só em ~/.config/gros/ros.conf ([ambiente] rmw) e reinicie os nós"))
    alcances = grupos("ROS_AUTOMATIC_DISCOVERY_RANGE", "SUBNET")
    if "OFF" in alcances:
        itens.append(item("rede", "aviso", f"descoberta desligada em: {alguns(alcances['OFF'], 3)}", "gros ros net local (ou lan) e reinicie esses nós"))
    elif len(alcances) > 1:
        itens.append(item("rede", "aviso", "parte dos nós só é vista nesta máquina: " + alguns(alcances.get("LOCALHOST", []), 3),
                          "se é para a rede ver, gros ros net lan e reinicie esses nós; se é a simulação, está certo"))
    antigos = [p["processo"] for p in processos if p["ROS_LOCALHOST_ONLY"]]
    if antigos:
        itens.append(item("rede", "aviso", f"ROS_LOCALHOST_ONLY está definida em: {alguns(antigos, 3)}", "variável aposentada, que passa por cima do "
                          "`gros ros net`: tire do ~/.bashrc"))
    if not itens and processos:
        itens.append(item("rede", "ok", f"domínio {next(iter(dominios))}, {next(iter(rmws))}, {next(iter(alcances))} em {len(processos)} processo(s)"))
    return itens


def julgar_sysctl() -> list[dict]:
    """Os limites de rede que o gros-ros põe para o DDS contra os que valem agora."""
    conf = c.chave_valor(c.ler(config.var("GROS_SYSCTL_ROS", "/etc/sysctl.d/60-gros-ros.conf")) or "")
    raiz, ruins, pedidos = config.var("GROS_PROC_SYS", "/proc/sys"), [], 0
    for k, quer in conf.items():
        if k.startswith("#") or not quer.isdigit():
            continue
        tem = c.ler_int(os.path.join(raiz, *k.split(".")))
        pedidos += tem is not None
        # tempo de fragmento: menor é melhor; o resto é limite, maior serve
        if tem is not None and (tem > int(quer) if k.endswith("ipfrag_time") else tem < int(quer)):
            ruins.append(f"{k} = {tem} (o GROS pede {quer})")
    if ruins:
        return [item("dds", "aviso", "rede do kernel fora do ajuste do ROS, e mensagem grande (nuvem de pontos, imagem) se perde: " + "; ".join(ruins),
                     "sudo sysctl --system; se voltar, outro arquivo de /etc/sysctl.d passa por cima")]
    return [item("dds", "ok", "limites de rede do ROS valendo")] if pedidos else []


def julgar_maquina(mem: dict, carga: float, nucleos: int) -> list[dict]:
    livre, total = mem.get("MemAvailable", 0) / 1024, mem.get("MemTotal", 0) / 1024
    itens = []
    if total and livre < max(500, total * 0.08):
        itens.append(item("maquina", "aviso", f"só {livre:.0f} MB de RAM livres", "feche programas, ou perfil lite e nível menor na simulação"))
    if carga > 1.5 * nucleos:
        itens.append(item("maquina", "aviso", f"CPU disputada: carga {carga:.1f} em {nucleos} núcleos", "é a causa comum de TF atrasado e meta "
                          "abortada: veja sistema_processos; gros mode ros pausa o que não é do robô"))
    return itens or [item("maquina", "ok", f"{livre:.0f} MB de RAM livres, carga {carga:.1f} em {nucleos} núcleos")]


ORDEM = ["nos", "relogio", "rede", "qos", "tf", "nav2", "dados", "costmap", "dds", "maquina"]     # causa antes de consequência


def em_ordem(itens: list[dict]) -> list[dict]:
    return sorted(itens, key=lambda i: (GRAVIDADE[i["estado"]], ORDEM.index(i["item"])))


def tem_localizacao(d: dict) -> bool:
    return any(ultimo(n["nome"]) in ("amcl", "slam_toolbox", "planner_server", "bt_navigator", "map_server") for n in d["nos"])


def julgar(d: dict) -> list[dict]:
    """Os itens que saem do grafo. Sem ninguém rodando, só isso é dito."""
    if not d["nos"]:
        return [item("nos", "falha", "nenhum nó do ROS rodando neste domínio", "suba o robô ou a simulação (ros_sim acao=iniciar); se já "
                     "subiu, veja o item rede")]
    laser = [t["quadros"][0].lstrip("/") for t in d["topicos"].values() if t["tipos"][0].endswith("LaserScan") and t.get("quadros")]
    itens = julgar_nos(d) + julgar_relogio(d) + julgar_qos(d) + julgar_dados(d) + julgar_nav2(d)
    # um punhado de nós sem robô (talker, driver sozinho) não tem árvore, e não precisa
    odometria = any(t["tipos"][0].endswith("Odometry") for t in d["topicos"].values())
    if d["tf"] or odometria or tem_localizacao(d):
        quadros = (["map"] if tem_localizacao(d) else []) + (["odom"] if odometria or tem_localizacao(d) else []) + ["base_link"]
        itens += avaliar_tf(d["tf"], quadros, sorted(set(laser)), d["relogio"]["n"] > 0)[0]
    return itens


# ---------------------------------------------------------------- as ferramentas

@ferramenta("ros_diagnostico", "Diagnóstico do ROS 2",
            "Exame do ROS que está rodando, do mais grave para o mais leve, com o conserto de cada item: relógio de simulação e "
            "use_sim_time, domínio e RMW, QoS que não casa, árvore de TF, /scan /odom /cmd_vel, nós do Nav2 e costmaps, ajuste do "
            "kernel para o DDS, RAM e CPU. Comece por aqui quando algo do ROS não funciona. Leva de 10 a 30 s.", "leitura",
            {"segundos": inteiro("Quanto tempo escutar.", 3, 12, 6)}, timeout=60)
def ros_diagnostico(a, ctx):
    r.exigir_ros()
    maquina = julgar_maquina({k: int(v.split()[0]) for k, v in c.chave_valor(c.ler("/proc/meminfo") or "", ":").items() if v.split()},
                             os.getloadavg()[0], os.cpu_count() or 1)         # antes de o próprio exame ocupar a CPU
    rede = julgar_rede(processos_ros(), ros.escolhas_ros())
    d = r.ajudante(ctx, "coletar", {"segundos": a["segundos"]}, timeout=45)
    itens = em_ordem(julgar(d) + rede + julgar_sysctl() + maquina)
    falhas, avisos = (sum(i["estado"] == e for i in itens) for e in ("falha", "aviso"))
    return {"veredito": "tudo ok" if not falhas and not avisos else f"{falhas} falha(s) e {avisos} aviso(s)", "itens": itens}


@ferramenta("ros_tf_checar", "Conferir a árvore de TF",
            "Árvore de transformações: quadro com dois pais, ilhas, laços, atraso, e se map, odom, base_link e o laser fecham numa "
            "árvore só. Devolve cada ligação com frequência e atraso.", "leitura",
            {"quadros": lista("Os que têm de estar na mesma árvore, de cima para baixo (padrão: map, odom, base_link; o do laser entra sozinho).",
                              texto("Quadro.", r"^[A-Za-z_][A-Za-z0-9_/.-]*$", maximo=100), 1, 10),
             "segundos": inteiro("Quanto tempo escutar.", 2, 15, 5)}, timeout=60)
def ros_tf_checar(a, ctx):
    r.exigir_ros()
    d = r.ajudante(ctx, "coletar", {"segundos": a["segundos"], "so_tf": True}, timeout=45)
    laser = sorted({t["quadros"][0].lstrip("/") for t in d["topicos"].values() if t["tipos"][0].endswith("LaserScan") and t.get("quadros")})
    vivo = d["relogio"]["n"] > 0
    itens, resumo = avaliar_tf(d["tf"], a.get("quadros") or ["map", "odom", "base_link"], laser, vivo)
    ligacoes = []
    for t in d["tf"][:200]:
        atraso = t.get("atraso_simulado_s", t.get("atraso_parede_s")) if vivo else t.get("atraso_parede_s")
        ligacoes.append({"pai": t["pai"], "filho": t["filho"], **({"fixa": True} if t["fixo"] else {"hz": t.get("hz"), "atraso_s": atraso})})
    return {**resumo, "laser": laser, "itens": em_ordem(itens), "ligacoes": ligacoes,
            "publicam": sorted({n for k in ("/tf", "/tf_static") for n in (d["topicos"].get(k) or {}).get("publicam", [])})}
