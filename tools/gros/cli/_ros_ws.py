"""Workspaces do ROS: `gros ros novo` e `gros ros build` (ADR 0031). Quem carrega é o ros.py."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

NOME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
# no modelo os nomes vêm sem o ponto, para o git e o direnv não os lerem no repositório nem em /usr/share
COM_PONTO = {"envrc": ".envrc", "gitignore": ".gitignore"}


def raiz():
    return os.path.join(os.path.expanduser("~"), "ros_ws")


def pasta_do_modelo(gros):
    aqui = os.path.dirname(os.path.realpath(__file__))
    for p in (os.path.join(gros.ajuste("GROS_SHARE", "/usr/share/gros"), "ros", "modelos", "workspace"),
              os.path.join(aqui, "..", "..", "..", "ros", "modelos", "workspace")):
        if os.path.isdir(p):
            return p
    gros.erro("falta o modelo de workspace (gros install ros-lite)")


def novo(gros, nome, em_json):
    if not nome or not NOME.fullmatch(nome):
        gros.erro("uso: gros ros novo <nome>  (letras, números, _ e -, começando por letra)", 2)
    modelo, ws = pasta_do_modelo(gros), os.path.join(raiz(), nome)
    os.makedirs(raiz(), exist_ok=True)
    try:
        os.mkdir(ws)                         # falha se já houver qualquer coisa com esse nome
    except FileExistsError:
        gros.erro(f"{ws} já existe; não mexi em nada")
    os.mkdir(os.path.join(ws, "src"))
    open(os.path.join(ws, "src", ".gitkeep"), "w").close()       # o git não guarda pasta vazia
    for arq in sorted(os.listdir(modelo)):
        with open(os.path.join(modelo, arq), encoding="utf-8") as f:
            texto = f.read().replace("@NOME@", nome)
        with open(os.path.join(ws, COM_PONTO.get(arq, arq)), "w", encoding="utf-8") as f:
            f.write(texto)
    git = bool(shutil.which("git")) and subprocess.run(["git", "init", "-q", "-b", "main", ws]).returncode == 0
    if em_json:
        print(json.dumps({"ok": True, "workspace": ws, "git": git}, ensure_ascii=False))
        return
    print(f"Workspace criado em {ws}" + ("" if git else " (sem git)"))
    print(f"  pacote novo:  cd {ws}/src && ros2 pkg create --build-type ament_cmake --license Apache-2.0 <pacote>\n"
          f"  compilar:     gros ros build {nome}\n  terminal:     gros ros on {ws}")


def eh_workspace(p):
    return os.path.isdir(os.path.join(p, "src"))


def achar_workspace(gros, args):
    """(workspace, pacotes). O 1º argumento é o workspace se for um caminho ou o nome de um de ~/ros_ws; senão, tudo é
    pacote e vale o workspace da pasta atual."""
    if args:
        p = args[0]
        caminho = os.path.abspath(os.path.expanduser(p)) if "/" in p or p in (".", "..", "~") else os.path.join(raiz(), p)
        if eh_workspace(caminho):
            return caminho, args[1:]
        if "/" in p or p in (".", "..", "~"):
            gros.erro(f"{caminho} não é um workspace (não tem a pasta src)", 2)
    p = os.getcwd()
    while not eh_workspace(p) or p == "/usr":              # /usr/src existe e não é workspace
        if p == os.path.dirname(p):
            gros.erro((f"não achei o workspace {args[0]} em {raiz()}, nem " if args else "não achei ")
                      + "um workspace na pasta atual. Uso: gros ros build [workspace] [pacotes]", 2)
        p = os.path.dirname(p)
    return p, args


def em_modo_ros():
    marcas = (os.path.join(os.environ.get("GROS_RUN", "/run/gros"), "modo"),
              os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/nao-ha"), "gros", "modo"))
    for m in marcas:
        try:
            with open(m) as f:
                if f.read().split()[:1] == ["ros"]:
                    return True
        except OSError:
            pass
    return False


def build(gros, args, em_json, ambiente):
    """ambiente: o texto do `gros ros on`, para quando o terminal ainda não o carregou."""
    ws, pacotes = achar_workspace(gros, args)
    colcon = os.path.join(gros.ROS_BIN, "colcon")
    if not os.path.exists(colcon):
        gros.erro(f"falta {colcon} (gros install desktop)")
    avisos = []

    def avisar(texto):
        avisos.append(texto)
        print(f"gros: {texto}", file=sys.stderr)
    if em_modo_ros():
        avisar("Modo ROS ligado: compilar agora disputa CPU e RAM com a simulação (gros mode normal)")
    cmd = [colcon, "build", "--event-handlers", "summary-", "desktop_notification-"]
    if pacotes:
        cmd += ["--packages-up-to", *pacotes]
    if not os.environ.get("GROS_ROS"):
        cmd = ["bash", "-c", ambiente + '\nexec "$@"', "gros", *cmd]
    inicio = time.time()
    with tempfile.TemporaryDirectory(prefix="gros-build-") as tmp:
        rel = os.path.join(tmp, "relatorio.json")
        env = dict(os.environ, GROS_COLCON_RELATORIO=rel)
        env.pop("GROS_COLCON_DENTRO", None)
        try:
            codigo = subprocess.run(cmd, cwd=ws, env=env, stdout=sys.stderr if em_json else None).returncode
        except KeyboardInterrupt:
            codigo = 130
        try:
            with open(rel, encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            r = {}
    ok, falhos, parados = r.get("ok", []), r.get("falhos", []), r.get("nao_compilados", [])
    vistos = {*ok, *parados, *(f["pacote"] for f in falhos)}
    faltam = [p for p in pacotes if p not in vistos]
    if faltam and codigo == 0:
        codigo = 1
    if faltam:
        avisar(f"não existe neste workspace: {', '.join(faltam)}")
    elif codigo == 0 and not vistos:
        avisar(f"nenhum pacote em {ws}/src")
    res = {"ok": codigo == 0, "codigo": codigo, "workspace": ws, "segundos": round(time.time() - inicio), "pacotes_ok": ok,
           "falhos": falhos, "nao_compilados": parados, "log": r.get("log"), "avisos": avisos,
           "limites": {"pacotes_juntos": r.get("pacotes"), "tarefas_por_pacote": r.get("tarefas"),
                       "tarefas_ao_todo": r.get("ao_todo"), "teto_bytes": r.get("teto"),
                       "pico_bytes": r.get("pico"), "mortos_por_memoria": r.get("mortos", 0)}}
    if em_json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        partes = [f"{len(ok)} ok"]
        partes += [f"{len(falhos)} com erro ({', '.join(f['pacote'] for f in falhos)})"] if falhos else []
        partes += [f"{len(parados)} sem compilar ({', '.join(parados)})"] if parados else []
        print(f"{'Compilou' if codigo == 0 else 'NÃO compilou'}: {', '.join(partes)} em {res['segundos']} s")
    sys.exit(codigo)
