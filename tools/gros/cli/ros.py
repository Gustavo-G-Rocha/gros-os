"""gros ros: ambiente do ROS 2 e workspaces (comando da casa: ver "comandos da casa" em tools/gros/gros).

Plano 3.3, 4.3 e 7.3; ADR 0010 e 0031 (terminal, novo e build). Padrões em /etc/gros/ros.conf; escolhas do usuário em
~/.config/gros/ros.env.
"""
import argparse
import configparser
import os
import sys
from shlex import quote

gros = None      # o módulo principal, posto pelo carregador

ROS_PADRAO = {"ambiente": {"descoberta": "local", "dominio": "0", "rmw": ""},
              "qt": {"plataforma": "xcb", "alcance": "terminal"}}
DESCOBERTA = {"local": "LOCALHOST", "lan": "SUBNET"}
DOMINIO_SEGURO = 101          # documentação do ROS 2: 0..101 não colide com portas efêmeras no Linux
DOMINIO_MAX = 232


def _config_usuario():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def ros_distro():
    return gros.conf()["distro"].get("ros", "lyrical") if gros.conf().has_section("distro") else "lyrical"


def ros_conf():
    """/etc/gros/ros.conf com ~/.config/gros/ros.conf por cima (o do usuário vence)."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_dict(ROS_PADRAO)
    cp.read([os.path.join(gros.ETC, "ros.conf"), os.path.join(_config_usuario(), "gros", "ros.conf")], encoding="utf-8")
    return cp


def arquivo_ros_env():
    return os.path.join(_config_usuario(), "gros", "ros.env")


def ler_ros_env_usuario():
    """Só o que o usuário escolheu (gros ros net|domain, ou à mão). Linha com chave inválida é ignorada."""
    import re
    v = {}
    try:
        with open(arquivo_ros_env(), encoding="utf-8") as f:
            for linha in f:
                linha = linha.strip()
                if "=" in linha and not linha.startswith("#"):
                    k, val = (x.strip() for x in linha.split("=", 1))
                    if re.fullmatch(r"[A-Z_][A-Z0-9_]*", k):
                        v[k] = val
    except OSError:
        pass
    return v


def ler_ros_env():
    """Ambiente ROS efetivo: padrões do ros.conf + escolhas do usuário."""
    c = ros_conf()["ambiente"]
    v = {"ROS_AUTOMATIC_DISCOVERY_RANGE": DESCOBERTA.get(c.get("descoberta", "local").strip(), "LOCALHOST"),
         "ROS_DOMAIN_ID": c.get("dominio", "0").strip() or "0"}
    if c.get("rmw", "").strip():
        v["RMW_IMPLEMENTATION"] = c["rmw"].strip()
    v.update(ler_ros_env_usuario())
    return v


def gravar_ros_env(v):
    os.makedirs(os.path.dirname(arquivo_ros_env()), exist_ok=True)
    with open(arquivo_ros_env(), "w", encoding="utf-8") as f:
        f.write("# gerado por `gros ros` — vence o /etc/gros/ros.conf\n"
                + "".join(f"{k}={val}\n" for k, val in sorted(v.items())))


def jobs_pela_ram():
    """-j para compilar sem derrubar a sessão: ~2 GB livres por job de C++ do ROS (plano 7.3)."""
    livre = 0
    try:
        with open("/proc/meminfo") as f:
            livre = next((int(l.split()[1]) for l in f if l.startswith("MemAvailable:")), 0) * 1024
    except (OSError, ValueError):
        pass
    return max(1, min(os.cpu_count() or 1, livre // (2 * 2**30)))


def ros_variaveis():
    """Variáveis do perfil ROS (plano 7.3) como (fixas, se_vazias); as 'se_vazias' respeitam valor já definido."""
    casa = os.path.expanduser("~")
    fixas = ler_ros_env()
    fixas["RCUTILS_COLORIZED_OUTPUT"] = "1"
    rmw = fixas.get("RMW_IMPLEMENTATION")
    prefixo = os.path.join(gros.ROS_RAIZ, ros_distro())
    if rmw and os.path.isdir(prefixo) and not os.path.exists(os.path.join(prefixo, "lib", f"lib{rmw}.so")):
        print(f"gros: {rmw} não está instalado; fica o RMW padrão do ROS", file=sys.stderr)
        del fixas["RMW_IMPLEMENTATION"]
    se_vazias = {"ROS_LOG_DIR": os.path.join(casa, ".local", "state", "ros", "log"),
                 "CCACHE_DIR": os.path.join(casa, ".cache", "ccache"),
                 "MAKEFLAGS": f"-j{jobs_pela_ram()}"}
    return fixas, se_vazias


def ros_qt():
    """(plataforma, alcance) do Qt numa sessão Wayland (plano 3.3)."""
    q = ros_conf()["qt"]
    plat = q.get("plataforma", "xcb").strip()
    alcance = q.get("alcance", "terminal").strip()
    return (plat if plat in ("xcb", "wayland") else ""), (alcance if alcance in ("wrappers", "terminal") else "terminal")


def texto_do_ambiente(workspace=None):
    """O shell (bash) de eval "$(gros ros on [workspace])"."""
    ros = ros_distro()
    setup = os.path.join(gros.ROS_RAIZ, ros, "setup.bash")
    if not os.path.exists(setup):
        gros.erro(f"ROS 2 {ros} não está instalado (gros install ros).")
    fixas, se_vazias = ros_variaveis()
    linhas = [f"source {quote(setup)}"] + [f"export {k}={quote(val)}" for k, val in sorted(fixas.items())]
    # para o wrapper do colcon saber que este -j é nosso, e não do usuário
    linhas.append(f"[ -n \"${{MAKEFLAGS:-}}\" ] || export GROS_MAKEFLAGS={quote(se_vazias['MAKEFLAGS'])}")
    for k, val in sorted(se_vazias.items()):
        linhas.append(f'export {k}="${{{k}:-{val}}}"' if quote(val) == val else f"export {k}=${{{k}:-{quote(val)}}}")
    if workspace:
        ws = os.path.abspath(os.path.expanduser(workspace))
        local = os.path.join(ws, "install", "setup.bash")
        if os.path.exists(local):
            linhas.append(f"source {quote(local)}")
        else:
            linhas.append(f"echo {quote(f'gros: {ws} ainda não foi compilado (colcon build)')} >&2")
    plat, alcance = ros_qt()
    if plat and alcance == "terminal":
        precisa = '[ -n "${WAYLAND_DISPLAY:-}" ]' + (' && [ -n "${DISPLAY:-}" ]' if plat == "xcb" else "")
        linhas.append(f'if {precisa} && [ -z "${{QT_QPA_PLATFORM:-}}" ]; then export QT_QPA_PLATFORM={plat}; fi')
    if os.path.isdir(gros.ROS_BIN):
        # wrappers à frente de /opt/ros/<distro>/bin, que o setup.bash acabou de pôr na frente
        # (uma vez só, mesmo com eval repetido)
        linhas.append(f"_gros_b={quote(gros.ROS_BIN)}; _gros_p=\":$PATH:\"; "
                      'while [[ $_gros_p == *":$_gros_b:"* ]]; do _gros_p="${_gros_p//":$_gros_b:"/:}"; done; '
                      '_gros_p="${_gros_p#:}"; export PATH="$_gros_b:${_gros_p%:}"; unset _gros_p _gros_b')
    linhas.append("export GROS_ROS=1")
    return "\n".join(linhas) + "\n"


def abrir_terminal(workspace):
    """Troca este processo por um bash com o ambiente carregado, o mesmo do perfil GROS ROS do Konsole."""
    rc = os.path.join(gros.ajuste("GROS_SHARE", "/usr/share/gros"), "ros", "bashrc-ros")
    if not os.path.exists(rc):
        gros.erro('sem o gros-desktop, carregue neste terminal com: eval "$(gros ros on)"')
    env = dict(os.environ)
    if workspace:
        env["GROS_ROS_WS"] = os.path.abspath(os.path.expanduser(workspace))
    print(f"gros: terminal com o ROS 2 {ros_distro()}; `exit` volta ao de antes", file=sys.stderr)
    sys.stdout.flush()
    os.execvpe("bash", ["bash", "--rcfile", rc, "-i"], env)


def _ws():
    return gros.carregar_modulo(os.path.join(os.path.dirname(os.path.realpath(__file__)), "_ros_ws.py"))


def cmd_ros(a):
    a.valor = a.valores[0] if a.valores else None
    if len(a.valores) > 1 and a.acao != "build":
        gros.erro(f"gros ros {a.acao}: argumento a mais: {a.valores[1]}", 2)
    ros = ros_distro()
    instalado = os.path.isdir(os.path.join(gros.ROS_RAIZ, ros))
    usuario = ler_ros_env_usuario()
    v = ler_ros_env()
    if a.acao == "status":
        plat, alcance = ros_qt()
        faixa = v.get("ROS_AUTOMATIC_DISCOVERY_RANGE", "?")
        escolha = lambda k: " (sua escolha)" if k in usuario else ""   # noqa: E731
        print(f"ROS 2 {ros}: {'instalado' if instalado else 'NÃO instalado (gros install ros)'}")
        print("descoberta: " + {"LOCALHOST": "só esta máquina", "SUBNET": "rede local"}.get(faixa, faixa)
              + escolha("ROS_AUTOMATIC_DISCOVERY_RANGE"))
        print(f"domínio: {v.get('ROS_DOMAIN_ID', '?')}{escolha('ROS_DOMAIN_ID')}")
        print(f"RMW: {v.get('RMW_IMPLEMENTATION') or 'padrão do ROS (rmw_fastrtps_cpp)'}")
        onde = "nos wrappers e no terminal ROS" if alcance == "terminal" else "só nos wrappers"
        print("Qt sob Wayland: " + {"xcb": f"XWayland (xcb), {onde}", "wayland": f"nativo, {onde}"}.get(plat, "sem ajuste"))
        wr = [n for n in ("rviz2", "gz", "rqt") if os.path.exists(os.path.join(gros.ROS_BIN, n))]
        print(f"wrappers: {gros.ROS_BIN} ({', '.join(wr)})" if wr else "wrappers: não instalados (vêm no gros-desktop)")
        for k, val in sorted(v.items()):
            print(f"{k}={val}")
    elif a.acao == "net":
        if a.valor is None:
            faixa = v.get("ROS_AUTOMATIC_DISCOVERY_RANGE")
            print({"LOCALHOST": "local", "SUBNET": "lan"}.get(faixa, faixa))
            return
        if a.valor not in DESCOBERTA:
            gros.erro("uso: gros ros net local|lan")
        usuario["ROS_AUTOMATIC_DISCOVERY_RANGE"] = DESCOBERTA[a.valor]
        gravar_ros_env(usuario)
        print(f"descoberta DDS: {'só nesta máquina' if a.valor == 'local' else 'rede local'} "
              '(vale para terminais novos; neste: eval "$(gros ros on)")')
    elif a.acao == "domain":
        if a.valor is None:
            print(v.get("ROS_DOMAIN_ID"))
            return
        if not a.valor.isdecimal() or not 0 <= int(a.valor) <= DOMINIO_MAX:
            gros.erro(f"uso: gros ros domain <0..{DOMINIO_MAX}>  (de 0 a {DOMINIO_SEGURO} é o mais seguro)")
        usuario["ROS_DOMAIN_ID"] = str(int(a.valor))
        gravar_ros_env(usuario)
        if int(a.valor) > DOMINIO_SEGURO:
            print(f"gros: aviso: acima de {DOMINIO_SEGURO} o DDS pode colidir com portas efêmeras do Linux "
                  "(documentação do ROS 2 sobre ROS_DOMAIN_ID)", file=sys.stderr)
        print(f'ROS_DOMAIN_ID={int(a.valor)} (vale para terminais novos; neste: eval "$(gros ros on)")')
    elif a.acao == "on":
        texto = texto_do_ambiente(a.valor)
        if sys.stdin.isatty() and sys.stdout.isatty():
            abrir_terminal(a.valor)          # digitado à mão: imprimir os exports não mudaria nada no terminal
        print(texto, end="")
    elif a.acao == "novo":
        _ws().novo(gros, a.valor, a.json)
    elif a.acao == "build":
        _ws().build(gros, a.valores, a.json, "" if os.environ.get("GROS_ROS") else texto_do_ambiente())


def registrar(sub, gros):
    p = sub.add_parser("ros", help="ambiente ROS 2 e workspaces", formatter_class=argparse.RawDescriptionHelpFormatter,
                       description="on [workspace]                 terminal com o ROS (ou eval \"$(gros ros on)\")\n"
                                   "net local|lan                  descoberta só nesta máquina ou na rede\n"
                                   "domain <0..232>                ROS_DOMAIN_ID\n"
                                   "novo <nome>                    cria ~/ros_ws/<nome>\n"
                                   "build [workspace] [pacotes]    compila e resume\n"
                                   "status                         mostra as escolhas")
    p.add_argument("acao", choices=["on", "net", "domain", "status", "novo", "build"])
    p.add_argument("valores", nargs="*", metavar="valor")
    p.add_argument("--json", action="store_true", help="novo e build: resultado em JSON (para o agente)")
    p.set_defaults(f=cmd_ros)
    return ["ros"]
