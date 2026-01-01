"""Checagens do ROS e do DDS no `gros doctor` (plano 7.1 e 7.3; ADR 0031). Só leem /proc, /sys e a configuração."""
import os
import re

gros = None
SYSCTL = "/etc/sysctl.d/60-gros-ros.conf"
IFF_UP, IFF_LOOPBACK, IFF_MULTICAST = 0x1, 0x8, 0x1000


def proc():
    return gros.ajuste("GROS_PROC", "/proc")


def ler(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def sysctl_fora():
    """[(nome, valor de agora, valor pedido)] do que o kernel não está usando; None sem o arquivo do GROS."""
    pedidos = re.findall(r"^\s*([\w.]+)\s*=\s*(\d+)\s*$", ler(SYSCTL), re.M)
    if not pedidos:
        return None
    fora = []
    for nome, valor in pedidos:
        agora = ler(os.path.join(proc(), "sys", *nome.split("."))).strip()
        if agora != valor:
            fora.append((nome, agora or "?", valor))
    return fora


def interfaces_com_multicast():
    base = os.path.join(gros.ajuste("GROS_SYS", "/sys"), "class", "net")
    achadas = []
    for nome in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        try:
            flags = int(ler(os.path.join(base, nome, "flags")), 16)
        except ValueError:
            continue
        ligada = ler(os.path.join(base, nome, "operstate")).strip() in ("up", "unknown")
        if ligada and flags & IFF_UP and flags & IFF_MULTICAST and not flags & IFF_LOOPBACK:
            achadas.append(nome)
    return achadas


def checagens_ros():
    fora = sysctl_fora()
    if fora is None:
        yield "aviso", "DDS (kernel)", f"falta {SYSCTL}: mensagem grande (nuvem de pontos, imagem) pode se perder"
    elif fora:
        yield ("aviso", "DDS (kernel)", "; ".join(f"{n} = {a}, devia ser {v}" for n, a, v in fora)
               + " (sudo sysctl --system; se voltar, outro arquivo de /etc/sysctl.d muda depois)")
    else:
        yield "ok", "DDS (kernel)", "buffers de rede ajustados"

    prefixo = os.path.join(gros.ROS_RAIZ, gros.ros_distro())
    if not os.path.isdir(prefixo):
        return
    # o que está no terminal vence o que o `gros ros on` poria
    v = {**gros.ler_ros_env(), **{k: x for k, x in os.environ.items() if k.startswith(("ROS_", "RMW_")) and x}}
    rmw = v.get("RMW_IMPLEMENTATION") or "rmw_fastrtps_cpp"
    if os.path.exists(os.path.join(prefixo, "lib", f"lib{rmw}.so")):
        yield "ok", "DDS (RMW)", rmw
    else:
        yield ("aviso", "DDS (RMW)", f"{rmw} escolhido, mas não instalado (sudo apt install "
               f"ros-{gros.ros_distro()}-{rmw.replace('_', '-')})")

    dominio = v.get("ROS_DOMAIN_ID", "0")
    if not dominio.isdigit() or int(dominio) > gros.DOMINIO_SEGURO:
        yield ("aviso", "DDS (domínio)", f"ROS_DOMAIN_ID={dominio}: use de 0 a {gros.DOMINIO_SEGURO}; acima disso as portas "
               "colidem com as do Linux (gros ros domain <n>)")
    else:
        yield "ok", "DDS (domínio)", dominio

    if "ROS_LOCALHOST_ONLY" in v:
        yield ("aviso", "DDS (alcance)", f"ROS_LOCALHOST_ONLY={v['ROS_LOCALHOST_ONLY']} é a variável antiga e atropela o "
               "`gros ros net`: tire do ~/.bashrc ou do ~/.config/gros/ros.env")
    elif v.get("ROS_AUTOMATIC_DISCOVERY_RANGE") == "SUBNET":
        redes = interfaces_com_multicast()
        if redes:
            yield "ok", "DDS (alcance)", f"rede local, por {', '.join(redes)}"
        else:
            yield ("aviso", "DDS (alcance)", "rede local, mas nenhuma interface ligada aceita multicast: os outros "
                   "computadores não serão achados (gros ros net local, ou ligue a rede)")
    else:
        yield "ok", "DDS (alcance)", v.get("ROS_AUTOMATIC_DISCOVERY_RANGE", "?")


def registrar(sub, principal):
    global gros
    gros = principal
    extras = gros.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagens_ros not in extras:
        extras.append(checagens_ros)
    return []
