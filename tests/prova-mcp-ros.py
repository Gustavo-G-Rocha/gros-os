#!/usr/bin/env python3
"""As ferramentas de ROS do gros-mcp com o ROS, o Nav2 e o systemd de verdade: `gros sim` nível 0, defeitos de propósito e bag.

    flock /srv/gros-lab/sim.lock python3 tests/prova-mcp-ros.py          (usuário comum, com systemd --user; ~8 min)
    python3 tests/prova-mcp-ros.py build                                 só workspace e compilação (precisa do ADR 0031)

Não entra no `make teste`. Domínio próprio e só esta máquina. Usa ~/gros-prova-mcp e ~/ros-bags/gros-prova-mcp*, e apaga no fim.
Com o gros-mcp instalado, GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp confere o instalado em vez do repositório.
"""
import atexit
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tests"))
from mcp_cliente import Cliente  # noqa: E402

DOMINIO = "93"
CASA = Path.home() / "gros-prova-mcp"
SETUP = "/opt/ros/lyrical/setup.bash"
UPSTREAM = "/opt/ros/lyrical/share/nav2_bringup/params/nav2_params.yaml"
falhas, filhos = [], []

tmp = Path(tempfile.mkdtemp(prefix="gros-prova-"))
(tmp / "gros").write_text(f'#!/bin/sh\nexport GROS_ROS_BIN={RAIZ}/packages/gros-desktop/raiz/usr/lib/gros/ros/bin\nexec python3 {RAIZ}/tools/gros/gros "$@"\n')
(tmp / "gros").chmod(0o755)
(tmp / "etc").mkdir()                                # nível e registro só desta prova: nada em /etc nem no histórico de quem roda
(tmp / "etc" / "agent.level").write_text("2\n")
shutil.copy(RAIZ / "distro.conf", tmp / "etc")
ENV = {**{k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}, "ROS_DOMAIN_ID": DOMINIO,
       "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "PATH": f"{tmp}:/usr/bin:/bin", "XDG_STATE_HOME": str(tmp / "estado"),
       "GROS_ETC": str(tmp / "etc"), "GROS_ESTADO": str(tmp / "var"), "GROS_ESTADO_AGENTE": str(tmp / "agente"),
       "GROS_REGISTRO_DIR": str(tmp / "registro"), "GROS_REGISTRO_SOCK": str(tmp / "sem.sock"), "GROS_ETC_GIT": str(tmp / "sem"),
       "CLAUDE_CODE_SESSION_ID": "prova", "GROS_PASTA_OPERADOR": os.getcwd(), "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
cli = Cliente(env=ENV)


def confere(nome, certo, visto=""):
    print(f"  {'ok   ' if certo else 'FALHA'} {nome}" + (f"\n        vi: {str(visto)[:1500]}" if not certo else ""), flush=True)
    if not certo:
        falhas.append(nome)


def usar(ferramenta, /, erro=False, **a):
    r = cli.chamar(ferramenta, a, timeout=170)
    if r.get("isError") and not erro:
        raise SystemExit(f"FALHA: {ferramenta} {a}: {r['content'][0]['text'][:2000]}")
    return r.get("structuredContent") or r["content"][0]["text"]


def ros(codigo):
    """Um nó de Python que fica de pé até ser morto: é o defeito plantado."""
    p = subprocess.Popen(["bash", "-c", f". {SETUP}; exec python3 -c \"$1\"", "x", "import rclpy, time\nfrom rclpy.qos import *\nrclpy.init()\n" + codigo],
                         env=ENV, start_new_session=True, stdout=subprocess.DEVNULL)
    filhos.append(p)
    return p


def matar(p):
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def nossos():
    """Processos deste domínio que ainda estão de pé."""
    achados = []
    for pasta in glob.glob("/proc/[0-9]*"):
        try:
            if f"ROS_DOMAIN_ID={DOMINIO}\0".encode() in Path(pasta, "environ").read_bytes():
                linha = Path(pasta, "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
                if int(pasta[6:]) not in (os.getpid(), cli.p.pid) and "ros2cli.daemon" not in linha and "ros2-daemon" not in linha and linha:
                    achados.append((int(pasta[6:]), linha[:160]))
        except OSError:
            continue
    return achados


def limpar():
    for p in filhos:
        matar(p)
    for nome in ("sim", "bench", "build", "bag-gravar", "bag-reproduzir"):
        subprocess.run(["systemctl", "--user", "stop", f"gros-tarefa-{nome}.service"], capture_output=True)
    subprocess.run(["bash", "-c", f". {SETUP}; ros2 daemon stop"], env=ENV, capture_output=True)
    cli.fechar()
    for p in (tmp, CASA, *glob.glob(str(Path.home() / "ros-bags" / "gros-prova-mcp*"))):
        shutil.rmtree(p, ignore_errors=True)


def exame():
    t = time.monotonic()
    d = usar("ros_diagnostico")
    return d, time.monotonic() - t


def ruins(d, *fora):
    return [i for i in d["itens"] if i["estado"] != "ok" and i["item"] not in ("maquina", "dds", *fora)]


def acusa(d, item, diz, conserta):
    return any(i["estado"] == "falha" and i["item"] == item and diz in i["detalhe"] and conserta in i.get("conserto", "") for i in d["itens"])


PACOTE = """<package format="3"><name>{n}</name><version>0.0.1</version><description>x</description>
<maintainer email="a@exemplo.com">a</maintainer><license>MIT</license><buildtool_depend>ament_cmake</buildtool_depend>
<export><build_type>ament_cmake</build_type></export></package>"""
CMAKE = "cmake_minimum_required(VERSION 3.20)\nproject({n} CXX)\nfind_package(ament_cmake REQUIRED)\nadd_executable({n} m.cpp)\nament_package()\n"


def escopos():
    return subprocess.run(["systemctl", "--user", "list-units", "--no-legend", "gros-colcon-*"], env=ENV, capture_output=True, text=True).stdout


def compilar():
    nome = "gros-prova-mcp"
    ws = Path.home() / "ros_ws" / nome
    if ws.exists():
        raise SystemExit(f"{ws} já existe: não é meu para apagar")
    print(">> criar e compilar workspace", flush=True)
    e = usar("ros_workspace_criar", nome=nome)
    atexit.register(shutil.rmtree, ws, ignore_errors=True)
    confere("criou o workspace com git", e["git"] and (ws / "src").is_dir() and (ws / ".git").is_dir(), e)
    r = usar("ros_workspace_criar", erro=True, nome=nome)
    confere("não mexe no que já existe", "já existe" in str(r), r)
    for n, codigo in (("bom", "int main(){}"), ("ruim", "int main(){ return nada; }")):
        (ws / "src" / n).mkdir()
        for arq, texto in (("package.xml", PACOTE), ("CMakeLists.txt", CMAKE)):
            (ws / "src" / n / arq).write_text(texto.format(n=n))
        (ws / "src" / n / "m.cpp").write_text(codigo)

    def terminar():
        for _ in range(8):
            e = usar("ros_build", acao="estado", esperar=50)
            if not e["rodando"]:
                return e
        return e
    usar("ros_build", acao="iniciar", workspace=nome, pacotes=["bom"])
    e = terminar()
    confere("compila um pacote", e.get("ok") is True and e.get("pacotes_ok") == ["bom"], e)
    usar("ros_build", acao="iniciar", workspace=nome)
    e = terminar()
    confere("diz qual falhou e a linha do erro", e.get("ok") is False and [f["pacote"] for f in e.get("falhos", [])] == ["ruim"] and "nada" in str(e["falhos"][0]["erro"]), e)
    (ws / "src" / "ruim" / "CMakeLists.txt").write_text(CMAKE.format(n="ruim") + 'execute_process(COMMAND sleep 120)\n')
    usar("ros_build", acao="iniciar", workspace=nome, pacotes=["ruim"])
    for _ in range(30):
        time.sleep(1)
        if escopos():
            break
    antes = escopos()
    time.sleep(3)
    e = usar("ros_build", acao="parar")
    time.sleep(2)
    dormindo = subprocess.run(["pgrep", "-u", str(os.getuid()), "-fx", "sleep 120"], capture_output=True, text=True).stdout
    confere("parar alcança o escopo do colcon", e["estado"] == "parada" and "gros-colcon-" in antes and not escopos() and not dormindo, (e, antes, escopos(), dormindo))


def fim():
    print(f"\nRESULTADO: {'tudo certo' if not falhas else str(len(falhas)) + ' falha(s): ' + '; '.join(falhas)}")
    return bool(falhas)


def main():
    if nossos():
        raise SystemExit(f"já há processos no domínio {DOMINIO}: {nossos()}")
    atexit.register(limpar)
    cli.iniciar()
    if sys.argv[1:] not in ([], ["simulacao"], ["build"]):
        raise SystemExit("partes: simulacao (padrão) ou build")
    if sys.argv[1:] == ["build"]:
        compilar()
        return fim()
    CASA.mkdir()

    print(">> sem nada rodando", flush=True)
    d, _ = exame()
    confere("diz que não há nó e manda subir a simulação", acusa(d, "nos", "nenhum nó", "ros_sim"), d)

    print(">> simulação de pé", flush=True)
    usar("ros_sim", acao="iniciar", nivel=0, perfil="lite", minutos=20)
    for _ in range(10):
        e = usar("ros_sim", acao="estado", esperar=50)
        if e["pronta"] or not e["rodando"]:
            break
    confere("ficou pronta", e["pronta"] and e["rodando"], e)
    time.sleep(8)
    d, quanto = exame()
    print("       ", d["veredito"], f"em {quanto:.0f} s;", json.dumps([i["detalhe"] for i in d["itens"]], ensure_ascii=False)[:1500], "carga", os.getloadavg()[0], flush=True)
    confere("tudo ok no robô sadio (fora a máquina)", not ruins(d), ruins(d))
    confere("cabe em 30 s", quanto < 30, quanto)
    t = usar("ros_tf_checar")
    confere("map, odom, base_link e o laser fecham", t["fecha"] and t["ilhas"] == 1 and len(t["cadeia"]) == 4, t)
    r = usar("ros_sim", erro=True, acao="iniciar")
    confere("não liga a segunda", "já está rodando" in str(r) or "já há uma simulação" in str(r), r)

    print(">> defeitos de propósito", flush=True)
    r = usar("ros_param_escrever", no="/controller_server", parametro="use_sim_time", valor="false")
    confere("ros_param_escrever muda o nó vivo e diz o de antes", (r["antes"], r["depois"]) == (True, False), r)
    d, _ = exame()
    confere("use_sim_time errado", acusa(d, "relogio", "/controller_server", "no=/controller_server parametro=use_sim_time valor=true"), ruins(d))
    usar("ros_param_escrever", no="/controller_server", parametro="use_sim_time", valor="true")
    confere("o conserto sugerido resolve", not ruins(exame()[0]), "")
    p = usar("ros_param_ler", no="/controller_server", parametros=["use_sim_time", "controller_frequency"])
    confere("ros_param_ler no nó vivo", p["parametros"].get("use_sim_time") is True and "controller_frequency" in p["parametros"], p)

    n = ros("n = rclpy.create_node('assinante_exigente')\nfrom sensor_msgs.msg import LaserScan\n"
            "n.create_subscription(LaserScan, '/scan', print, QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))\nrclpy.spin(n)")
    time.sleep(3)
    d, _ = exame()
    confere("QoS que não casa", acusa(d, "qos", "/scan: /assinante_exigente", "transient_local"), ruins(d))
    matar(n)

    n = ros("n = rclpy.create_node('estatico_a_mais')\nfrom tf2_msgs.msg import TFMessage\nfrom geometry_msgs.msg import TransformStamped\n"
            "t = TransformStamped()\nt.header.frame_id, t.child_frame_id = 'outro', 'base_link'\nt.transform.rotation.w = 1.0\n"
            "p = n.create_publisher(TFMessage, '/tf_static', QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))\n"
            "p.publish(TFMessage(transforms=[t]))\nrclpy.spin(n)")
    time.sleep(3)
    d, t = exame()[0], usar("ros_tf_checar")
    confere("quadro com dois pais", acusa(d, "tf", "base_link tem 2 pais", "desligue um dos dois"), ruins(d))
    confere("ros_tf_checar diz quais", "outro" in t.get("dois_pais", {}).get("base_link", []), t)
    matar(n)

    n = ros("n = rclpy.create_node('evita_colisao')\nfrom sensor_msgs.msg import LaserScan\n"
            "n.create_subscription(LaserScan, '/scan_frente', print, 1)\nrclpy.spin(n)")
    time.sleep(3)
    d, _ = exame()
    confere("sensor sem driver", acusa(d, "dados", "ninguém publica /scan_frente", "driver"), ruins(d))
    matar(n)

    simulador = [pid for pid, linha in nossos() if "loopback" in linha and "ros2 launch" not in linha]
    for pid in simulador:
        os.kill(pid, signal.SIGSTOP)
    time.sleep(1)
    d, _ = exame()
    for pid in simulador:
        os.kill(pid, signal.SIGCONT)
    confere("/scan calado (simulador congelado)", bool(simulador) and any(i["item"] == "dados" and i["estado"] == "falha" and "/scan" in i["detalhe"] for i in d["itens"]),
            (simulador, ruins(d), nossos()))

    print(">> gravar", flush=True)
    usar("ros_bag", acao="gravar", nome="gros-prova-mcp", topicos=["/scan", "/tf", "/cmd_vel", "/odom"], segundos=8)
    time.sleep(16)
    g = usar("ros_bag", acao="estado")["gravar"]
    confere("para sozinha no tempo, com o bag fechado", g.get("parou_por") == "tempo" and g.get("completo") is True, g)
    usar("ros_bag", acao="gravar", nome="gros-prova-mcp-2", tudo=True, segundos=600)
    time.sleep(6)
    g = usar("ros_bag", acao="parar")["gravar"]
    confere("parar fecha o bag", g.get("parou_por") == "parada" and g.get("completo") is True, g)

    print(">> parar", flush=True)
    e = usar("ros_sim", acao="parar")
    time.sleep(2)
    confere("parou e não sobrou processo", e["estado"] == "parada" and not nossos(), (e, nossos()))

    print(">> reproduzir", flush=True)
    b = next(x for x in usar("ros_bag", acao="listar")["bags"] if x["nome"] == "gros-prova-mcp")
    confere("listar lê o que há dentro", b["completo"] and b["segundos"] > 3 and {t["topico"] for t in b["topicos"]} >= {"/scan", "/tf"}, b)
    e = usar("ros_bag", acao="reproduzir", nome="gros-prova-mcp", repetir=True, segundos=60)
    time.sleep(3)
    vistos = usar("ros_grafo")
    confere("toca o /scan e deixa o /cmd_vel de fora", e["rodando"] and "/cmd_vel" in e.get("ficaram_de_fora", []) and "/scan" in json.dumps(vistos), (e, vistos))
    r = usar("ros_bag", erro=True, acao="reproduzir", nome="gros-prova-mcp", comandos=True)
    confere("com os comandos, sem a tela do dono não toca", "não reproduzi" in str(r), r)
    usar("ros_bag", acao="parar")
    time.sleep(2)
    confere("não sobrou processo do bag", not nossos(), nossos())

    print(">> perfil num arquivo do usuário, e o robô anda com ele", flush=True)
    shutil.copy(UPSTREAM, CASA / "nav2.yaml")
    r = usar("ros_nav2_perfil", acao="aplicar", arquivo=str(CASA / "nav2.yaml"), perfil="lite")
    print("       ", len(r["mudancas"]), "mudanças; avisos:", r.get("avisos"), flush=True)
    s = subprocess.run([str(tmp / "gros"), "sim", "tb3", "--level", "0", "--params", str(CASA / "nav2.yaml"), "--meta", "-0.55", "-0.5", "--tempo", "240"],
                       env=ENV, capture_output=True, text=True, timeout=600)
    confere("chega à meta com o arquivo que a ferramenta escreveu", s.returncode == 0 and "CHEGOU" in s.stdout, (s.stdout + s.stderr)[-1500:])

    print(">> com meta", flush=True)
    for vez in range(3):
        usar("ros_sim", acao="iniciar", nivel=0, perfil="lite", meta="-0.55 -0.5")
        for _ in range(8):
            e = usar("ros_sim", acao="estado", esperar=50)
            if not e["rodando"]:
                break
        print(f"        vez {vez + 1}: {e.get('resultado')} ({e.get('detalhe')})", flush=True)
        if e.get("resultado") == "CHEGOU":
            break
    confere("ros_sim devolve CHEGOU", e.get("resultado") == "CHEGOU", e)
    time.sleep(2)
    confere("e não sobra processo", not nossos(), nossos())
    return fim()


if __name__ == "__main__":
    sys.exit(main())
