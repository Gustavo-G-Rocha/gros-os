"""gros-mcp de desktop (ADR 0036) com KDE de mentira: foto da tela, janelas, chaves do KDE, aplicativo padrão, monitores, cor
do tema e o `gros changes undo` do que só mexe na conta do usuário. O KWin e o Spectacle de verdade são do
tests/desktop-kwin.sh e da VM (lab/vbox/testar-desktop.py)."""
import base64
import json
import os
import re
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest

from mcp_cliente import Cliente
from test_changes import com_tty
from test_mcp import RAIZ, _escrever, amb, log, mudancas  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")

# kreadconfig6 e kwriteconfig6 sobre um arquivo de verdade; o padrão do sistema fica em $TESTE/xdg
KCONFIG = r'''#!/usr/bin/env python3
import os, re, sys
a, grupos, op = sys.argv[1:], [], {}
pos = []
while a:
    x = a.pop(0)
    if x == "--": pos += a; break
    if x == "--group": grupos.append(a.pop(0))
    elif x in ("--file", "--key", "--default"): op[x] = a.pop(0)
    elif x == "--notify": op[x] = "1"
    else: pos.append(x)
cab = "".join(f"[{g}]" for g in grupos)
def achar(arq):
    atual = None
    for i, l in enumerate(open(arq).read().splitlines() if os.path.exists(arq) else []):
        if l.startswith("["): atual = l
        elif atual == cab and l.split("=")[0] == op["--key"]: return i, l.split("=", 1)[1]
meu = os.path.join(os.environ["XDG_CONFIG_HOME"], op["--file"])
if "kread" in sys.argv[0]:
    r = achar(meu) or achar(os.path.join(os.environ["TESTE"], "xdg", op["--file"]))
    print(r[1] if r else op.get("--default", ""))
else:
    open(os.environ["TESTE"] + "/kwrite.log", "a").write(" ".join(sys.argv[1:]) + "\n")
    if os.environ.get("KWRITE_NADA"): sys.exit(0)
    os.makedirs(os.path.dirname(meu), exist_ok=True)
    ls = open(meu).read().splitlines() if os.path.exists(meu) else []
    r = achar(meu)
    if r: ls[r[0]] = f"{op['--key']}={pos[0]}"
    elif cab in ls: ls.insert(ls.index(cab) + 1, f"{op['--key']}={pos[0]}")
    else: ls += [cab, f"{op['--key']}={pos[0]}"]
    open(meu, "w").write("\n".join(ls) + "\n")
'''
SPECTACLE = r'''echo "$* XDG=$XDG_CONFIG_HOME" >> "$TESTE/spectacle.log"
[ -n "$SPECTACLE_FALHA" ] && { printf '%s\n' "MESA-EGL: warning: egl" "An error occurred while taking a screenshot." \
    "KWin screenshot request failed:" "The process is not authorized to take a screenshot" "Potentially relevant information:" \
    "- Method: CaptureScreen" '- Method specific arguments: "Virtual-0"' >&2; exit 0; }
while [ "$1" != --output ]; do shift; done; cp "$TESTE/tela.png" "$2"; stat -c '%a %n' "$(dirname "$2")" > "$TESTE/pasta.log"'''
BUSCTL = r'''echo "$*" >> "$TESTE/busctl.log"
case "$*" in *GetActive*) [ "$TRAVADA" = erro ] && { echo "Call failed: não existe" >&2; exit 1; }; echo "b ${TRAVADA:-false}" ;; esac'''
KSCREEN = r'''#!/usr/bin/env python3
import json, os, sys
arq = os.environ["TESTE"] + "/telas.json"
d = json.load(open(arq))
if sys.argv[1:] == ["--json"]:
    print(json.dumps(d)); sys.exit()
open(os.environ["TESTE"] + "/kscreen.log", "a").write(" ".join(sys.argv[1:]) + "\n")
if os.environ.get("KSCREEN_FALHA"): sys.exit("setop falhou")
for x in sys.argv[1:]:
    _, nome, op, *v = x.split(".", 3)
    s = next(s for s in d["outputs"] if s["name"] == nome)
    if op in ("enable", "disable"): s["enabled"] = op == "enable"
    if op == "mode": s["currentModeId"] = v[0]
    if op == "scale": s["scale"] = float(".".join(v))
    if op == "position": s["pos"] = dict(zip("xy", map(int, v[0].split(","))))
    if op == "rotation": s["rotation"] = {"none": 1, "normal": 1, "left": 2, "inverted": 4, "right": 8}[v[0]]
    if op == "priority":                          # como o libkscreen: os outros continuam na ordem em que estavam
        s["priority"] = int(v[0])
        for i, o in enumerate(sorted(d["outputs"], key=lambda o: (o["priority"], o is not s)), 1): o["priority"] = i
json.dump(d, open(arq, "w"))
'''
XDG_MIME = r'''echo "$*" >> "$TESTE/xdg-mime.log"; l="$XDG_CONFIG_HOME/mimeapps.list"
de() { sed -n "/^\[Default Applications\]/,/^\[Add/s|^$2=||p" "$1" 2>/dev/null | head -1; }
case "$1" in
  query) r="$(de "$l" "$3")"; [ -n "$r" ] || r="$(de "$TESTE/mimeapps-sistema" "$3")"; echo "$r" ;;
  default) mkdir -p "$XDG_CONFIG_HOME"; [ -f "$l" ] || echo "[Default Applications]" > "$l"
           sed -i "\|^$3=|d" "$l"; sed -i "/^\[Default Applications\]/a $3=$2" "$l" ;;
esac'''
JANELAS = [{"id": "{0b1c2d3e-0000-4000-8000-000000000001}", "titulo": "gros@forja: ~ — Konsole " + "x" * 100, "aplicativo": "org.kde.konsole",
            "area": [0, 0, 800, 600], "monitor": "Virtual-1", "minimizada": False, "ativa": True, "pid": 321},
           {"id": "{0b1c2d3e-0000-4000-8000-000000000002}", "titulo": "token=abcdef0123456789abcdef", "aplicativo": "org.kde.kate",
            "area": [0, 0, 800, 600], "monitor": "Virtual-1", "minimizada": True, "ativa": False, "pid": 322}]
KWIN = f'''import json, os, sys
open(os.environ["TESTE"] + "/kwin.log", "a").write(" ".join(sys.argv[1:]) + "\\n")
j = json.loads({json.dumps(json.dumps(JANELAS))})
if os.environ.get("KWIN_FORA"): sys.exit("não consegui falar com o KWin: ServiceUnknown")
if sys.argv[1] == "listar": print(json.dumps(j))
else:
    alvo = [x for x in j if x["id"] == sys.argv[2]]
    print(json.dumps(dict(achou=bool(alvo), focada=bool(alvo), titulo=alvo[0]["titulo"] if alvo else None, anterior=j[0]["id"])))
'''


def png(largura, altura, cor):
    linhas = b"".join(b"\0" + bytes(c for x in range(largura) for c in cor(x, y)) for y in range(altura))
    pedacos = ((b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(linhas)), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(d)) + n + d + struct.pack(">I", zlib.crc32(n + d)) for n, d in pedacos)


def _py(caminho: Path, corpo: str) -> None:
    caminho.write_text(corpo.replace("#!/usr/bin/env python3", "#!" + sys.executable), encoding="utf-8")
    caminho.chmod(0o755)


def _saida(nome, x, prioridade, ligada=True):
    modos = [(1, 1920, 1080, 60.0), (2, 1920, 1080, 59.94), (3, 1280, 720, 60.0)]
    return {"name": nome, "connected": True, "enabled": ligada, "currentModeId": "1", "pos": {"x": x, "y": 0}, "scale": 1,
            "rotation": 1, "priority": prioridade,
            "modes": [{"id": str(i), "name": f"{l}x{a}@{round(h)}", "size": {"width": l, "height": a}, "refreshRate": h} for i, l, a, h in modos]}


@pytest.fixture
def mesa(amb):
    """amb numa sessão Plasma de mentira."""
    t, env = amb["t"], amb["env"]
    for nome in ("kreadconfig6", "kwriteconfig6"):
        _py(t / "bin" / nome, KCONFIG)
    _py(t / "bin" / "kscreen-doctor", KSCREEN)
    for nome, corpo in {"spectacle": SPECTACLE, "busctl": BUSCTL, "xdg-mime": XDG_MIME,
                        "plasma-apply-colorscheme": 'echo "$*" >> "$TESTE/cores.log"; [ -n "$CORES_FALHA" ] && exit 1\n'
                                                    'kwriteconfig6 --file kdeglobals --group General --key ColorScheme "$1"',
                        "systemd-run": 'echo "$*" >> "$TESTE/guarda.log"; [ -z "$SEM_SYSTEMD" ]',
                        # a janela do dono abre com o ambiente limpo (ganchos.ambiente_da_tela): o que o teste pede vem de um arquivo
                        "kdialog": f'echo "$*" >> "{t}/kdialog.log"; . "{t}/kdialog.conf"; [ -n "$DEMORA" ] && exec sleep "$DEMORA"; exit "${{RESPOSTA:-0}}"'}.items():
        _escrever(t / "bin" / nome, corpo)
    _py(t / "kwin.py", KWIN)
    (t / "tela.png").write_bytes(png(8, 4, lambda x, y: (x * 30, y * 60, 90)))
    (t / "telas.json").write_text(json.dumps({"outputs": [_saida("eDP-1", 0, 1), _saida("HDMI-A-1", 1920, 2)]}))
    dados = t / "dados"
    (dados / "applications" / "kde").mkdir(parents=True)
    (dados / "mime").mkdir()
    (dados / "mime" / "globs2").write_text("# x\n50:model/stl:*.stl\n50:text/x-python:*.py\n40:application/errado:*.stl\n")
    (dados / "mime" / "subclasses").write_text("text/x-python text/x-script\ntext/x-script text/plain\n")
    for ident, mime, extra in (("velho", "model/stl", ""), ("novo", "model/stl;model/3mf", ""), ("editor", "text/plain", ""),
                               ("sumiu", "model/stl", "Hidden=true\n"), ("kde/dentro", "model/stl", "")):
        (dados / "applications" / f"{ident}.desktop").write_text(
            f"[Desktop Entry]\nName={ident.title()}\nName[pt_BR]=Outro\nExec={ident} %f\nMimeType={mime};\n{extra}[Desktop Action x]\nName=y\n")
    (t / "mimeapps-sistema").write_text("[Default Applications]\nmodel/stl=velho.desktop\n[Added Associations]\n")
    (t / "xdg").mkdir()
    (t / "xdg" / "kdeglobals").write_text("[General]\nColorScheme=GrosDark\n[KDE]\nAnimationDurationFactor=0.5\n")
    env.update(WAYLAND_DISPLAY="wayland-9", DBUS_SESSION_BUS_ADDRESS="unix:path=/nada", GROS_KDIALOG=str(t / "bin" / "kdialog"),
               GROS_AJUDANTE_KWIN=str(t / "kwin.py"), XDG_DATA_DIRS=str(dados), XDG_DATA_HOME=str(t / "home" / ".local" / "share"),
               GROS_AGENT_DIR=str(RAIZ / "agent"))
    (t / "run").mkdir(mode=0o700)
    abertos = []

    def abrir(**mais):
        (t / "kdialog.conf").write_text("".join(f"{k}={mais.pop(k)}\n" for k in ("DEMORA", "RESPOSTA") if k in mais))
        c = Cliente(env=dict(env, **mais))
        c.iniciar()
        abertos.append(c)
        return c
    yield {**amb, "abrir": abrir, "config": t / "home" / ".config"}
    for c in abertos:
        c.fechar()


def dados_de(r):
    assert not r["isError"], r["content"][0]["text"]
    return r.get("structuredContent") or json.loads(r["content"][0]["text"])


def erro_de(r):
    assert r["isError"], r
    return r["content"][0]["text"]


def desfazer(mesa, **env):
    """O dono, no terminal, desfaz a última mudança do histórico."""
    ultima = "ag-" + mudancas(mesa)[-1]["id"]
    return com_tty({"env": dict(mesa["env"], **env)}, ["undo", ultima], "SIM\n")


# ====================================================================== foto da tela

def fotos_que_sobraram(mesa):
    return [p for p in (mesa["t"] / "estado").rglob("*") if "foto-" in str(p)]


def test_foto_volta_como_imagem_avisa_o_dono_e_nao_deixa_arquivo(mesa):
    r = mesa["abrir"]().chamar("tela_capturar", {})
    assert dados_de(r)["alvo"] == "tela" and "structuredContent" not in r
    foto = r["content"][1]
    assert foto["type"] == "image" and base64.b64decode(foto["data"]).startswith((b"\x89PNG", b"\xff\xd8\xff"))
    chamada = log(mesa, "spectacle.log")
    assert "--background --nonotify --new-instance --fullscreen --output" in chamada
    assert f"XDG={mesa['t']}/estado/foto-" in chamada                     # o que o dono configurou no Spectacle não entra
    assert log(mesa, "pasta.log").startswith("700 ")
    assert "O Claude viu a sua tela" in log(mesa, "notify.log")
    assert fotos_que_sobraram(mesa) == []


@pytest.mark.parametrize("alvo,opcao", [("janela", "--activewindow"), ("monitor", "--current")])
def test_foto_de_janela_e_de_monitor(mesa, alvo, opcao):
    dados_de(mesa["abrir"]().chamar("tela_capturar", {"alvo": alvo}))
    assert opcao in log(mesa, "spectacle.log")


@pytest.mark.parametrize("env,porque", [({"TRAVADA": "true"}, "bloqueada"), ({"TRAVADA": "erro"}, "na dúvida, não fotografo"),
                                        ({"GROS_ROTINA": "saude-diaria"}, "rotina"), ({"WAYLAND_DISPLAY": ""}, "sessão gráfica")])
def test_foto_recusada_sem_chamar_o_spectacle(mesa, env, porque):
    assert porque in erro_de(mesa["abrir"](**env).chamar("tela_capturar", {}))
    assert log(mesa, "spectacle.log") == "" and log(mesa, "notify.log") == ""


def test_atraso_vem_antes_de_conferir_o_bloqueio(mesa):
    inicio = time.monotonic()
    dados_de(mesa["abrir"]().chamar("tela_capturar", {"atraso_s": 1}))
    assert time.monotonic() - inicio >= 1


def test_foto_que_falha_ou_que_o_dono_nao_soube_nao_sai_daqui(mesa):
    r = mesa["abrir"](SPECTACLE_FALHA="1").chamar("tela_capturar", {})
    assert erro_de(r).endswith("a foto: The process is not authorized to take a screenshot") and log(mesa, "notify.log") == ""
    _escrever(mesa["t"] / "bin" / "notify-send", "exit 1")
    r = mesa["abrir"]().chamar("tela_capturar", {})
    assert "joguei a foto fora" in erro_de(r) and len(r["content"]) == 1
    assert fotos_que_sobraram(mesa) == []


def test_reduzir_de_verdade(tmp_path):
    pytest.importorskip("PyQt6.QtGui")
    from PyQt6.QtGui import QImage
    grande = tmp_path / "g.png"
    grande.write_bytes(png(2000, 500, lambda x, y: (x % 256, y % 256, (x * y) % 256)))
    prog = [sys.executable, str(RAIZ / "agent/mcp/gros_mcp/ferramentas/_reduzir.py"), str(grande), str(tmp_path / "p")]
    r = subprocess.run([*prog, "1600", "9999999"], capture_output=True, text=True)
    assert r.stdout.split() == ["2000", "500", "1600", "400"], r.stderr
    assert (tmp_path / "p").read_bytes().startswith(b"\x89PNG") and QImage(str(tmp_path / "p")).width() == 1600
    subprocess.run([*prog, "1600", "1000"], check=True, capture_output=True)      # não cabe em PNG: vira JPEG
    assert (tmp_path / "p").read_bytes().startswith(b"\xff\xd8\xff")


# ====================================================================== janelas

def test_janela_listar_corta_o_titulo_e_esconde_credencial(mesa):
    d = dados_de(mesa["abrir"]().chamar("janela_listar", {}))
    assert d["total"] == 2 and d["janelas"][0]["aplicativo"] == "org.kde.konsole" and d["janelas"][0]["pid"] == 321
    assert len(d["janelas"][0]["titulo"]) == 80 and "abcdef0123" not in json.dumps(d)
    assert "ServiceUnknown" in erro_de(mesa["abrir"](KWIN_FORA="1").chamar("janela_listar", {}))


def test_janela_focar(mesa):
    c = mesa["abrir"]()
    d = dados_de(c.chamar("janela_focar", {"id": JANELAS[1]["id"]}))
    assert d["anterior"] == JANELAS[0]["id"] and log(mesa, "snaps.log") == ""
    assert "janela_listar" in erro_de(c.chamar("janela_focar", {"id": JANELAS[0]["id"].replace("1}", "9}")}))
    assert "formato inválido" in erro_de(c.chamar("janela_focar", {"id": '"); callDBus("'}))


# ====================================================================== chaves do KDE

ANIMACAO = {"arquivo": "kdeglobals", "grupo": ["KDE"], "chave": "AnimationDurationFactor"}


def test_kde_escrever_e_o_undo_devolve_o_padrao_do_sistema(mesa):
    c = mesa["abrir"]()
    assert dados_de(c.chamar("kde_config_ler", ANIMACAO)) == {"valor": "0.5", "definida": True, "pelo_usuario": False}
    d = dados_de(c.chamar("kde_config_escrever", {**ANIMACAO, "valor": "0", "motivo": "testar"}))
    assert (d["valor"], d["anterior"], d["snapshot"]["estado"]) == ("0", "0.5", "dispensado")
    assert "--notify -- 0" in log(mesa, "kwrite.log")
    m = mudancas(mesa)[-1]
    assert m["anterior"] == {**ANIMACAO, "padrao": True} and m["escopo"] == "usuario"
    cod, out = desfazer(mesa)
    assert cod == 0 and "desfeito" in out, out
    assert dados_de(c.chamar("kde_config_ler", ANIMACAO)) == {"valor": "0.5", "definida": True, "pelo_usuario": False}
    assert "a{saay} 1 KDE 1 23 " in log(mesa, "busctl.log")               # quem está aberto fica sabendo


def test_kde_undo_devolve_o_valor_que_era_do_usuario(mesa):
    mesa["config"].mkdir(exist_ok=True)
    (mesa["config"] / "kwinrc").write_text("[A][B]\nx=de dentro\n[A]\nx=meu valor\ny=1\n")
    c, a = mesa["abrir"](), {"arquivo": "kwinrc", "grupo": ["A"], "chave": "x"}
    dados_de(c.chamar("kde_config_escrever", {**a, "valor": "novo"}))
    assert "org.kde.KWin reconfigure" in log(mesa, "busctl.log")
    # funciona com o agente parado, que é quando o dono mais quer desfazer
    (mesa["etc"] / "agent.disabled").write_text("")
    cod, out = desfazer(mesa)
    assert cod == 0, out
    assert (mesa["config"] / "kwinrc").read_text() == "[A][B]\nx=de dentro\n[A]\nx=meu valor\ny=1\n"


def test_kde_padrao_tira_so_a_linha_certa(mesa):
    mesa["config"].mkdir(exist_ok=True)
    (mesa["config"] / "kdeglobals").write_text("[KDE][X]\nAnimationDurationFactor=9\n[KDE]\nAnimationDurationFactor[$d]\n"
                                               "AnimationDurationFactor=3\nOutra=1\n")
    d = dados_de(mesa["abrir"]().chamar("kde_config_escrever", {**ANIMACAO, "padrao": True}))
    assert (d["anterior"], d["valor"]) == ("3", "0.5")
    texto = (mesa["config"] / "kdeglobals").read_text()
    assert "[KDE][X]\nAnimationDurationFactor=9\n" in texto and "=3" not in texto and "Outra=1" in texto


@pytest.mark.parametrize("muda,porque", [
    ({"arquivo": "../kdeglobals"}, "formato inválido"), ({"arquivo": "/etc/xdg/kdeglobals"}, "formato inválido"),
    ({"arquivo": "sub/kwinrc"}, "formato inválido"), ({"arquivo": "mimeapps.list"}, "formato inválido"),
    ({"arquivo": "kwalletrc"}, "cofre de senhas"), ({"arquivo": "kscreenlockerrc"}, "bloqueio da tela"),
    ({"arquivo": "kglobalshortcutsrc"}, "botão de emergência"), ({"arquivo": "kwinrulesrc"}, "esconderia"),
    ({"arquivo": "plasmanotifyrc"}, "avisos"), ({"arquivo": "krdpserverrc"}, "acesso remoto"),
    ({"chave": "TerminalApplication"}, "executa"), ({"chave": "BrowserApplication"}, "executa"),
    ({"chave": "runCommand"}, "executa"), ({"chave": "Exec"}, "executa"), ({"chave": "scriptPath"}, "executa"),
    ({"arquivo": "kwinrc", "grupo": ["Wayland"], "chave": "InputMethod"}, "executa"),
    ({"arquivo": "kwinrc", "grupo": ["Xwayland"], "chave": "XwaylandEavesdrops"}, "ler o teclado"),
    ({"arquivo": "kwinrc", "grupo": ["Xwayland"], "chave": "XwaylandEisNoPrompt"}, "clicar no lugar do dono"),
    ({"chave": "DefaultProfile"}, "executa"), ({"chave": "proxyPassword"}, "credencial"),
    ({"chave": "Nome[$e]"}, "formato inválido"), ({"grupo": ["KDE][General"]}, "formato inválido"),
    ({"valor": "$(touch /tmp/x)"}, "comando dentro"), ({"valor": "a\nExec=x"}, "caractere de controle")])
def test_kde_recusa_sem_gravar(mesa, muda, porque):
    r = mesa["abrir"]().chamar("kde_config_escrever", {**ANIMACAO, "valor": "1", **muda})
    assert porque in erro_de(r)
    assert log(mesa, "kwrite.log") == "" and mudancas(mesa) == []


def test_kde_nao_segue_link_para_arquivo_protegido(mesa):
    mesa["config"].mkdir(exist_ok=True)
    claude = mesa["t"] / "home" / ".claude"
    claude.mkdir()
    (claude / "settings.json").write_text("{}")
    (mesa["config"] / "meurc").symlink_to(claude / "settings.json")
    assert "não mexo neste arquivo" in erro_de(mesa["abrir"]().chamar("kde_config_escrever", {**ANIMACAO, "arquivo": "meurc", "valor": "1"}))
    assert (claude / "settings.json").read_text() == "{}"


def test_kde_valor_que_nao_pegou_e_valor_que_nao_volta(mesa):
    r = mesa["abrir"](KWRITE_NADA="1").chamar("kde_config_escrever", {**ANIMACAO, "valor": "2"})
    assert "o valor em uso é '0.5'" in erro_de(r)
    (mesa["config"]).mkdir(exist_ok=True)
    (mesa["config"] / "kwinrc").write_text("[A]\nx=" + "y" * 3000 + "\n")
    antes = log(mesa, "kwrite.log")
    r = mesa["abrir"]().chamar("kde_config_escrever", {"arquivo": "kwinrc", "grupo": ["A"], "chave": "x", "valor": "1"})
    assert "não daria para desfazer" in erro_de(r) and log(mesa, "kwrite.log") == antes


def test_kde_ler_nao_entrega_credencial(mesa):
    c = mesa["abrir"]()
    assert "credencial" in erro_de(c.chamar("kde_config_ler", {**ANIMACAO, "chave": "Password"}))
    assert "cofre" in erro_de(c.chamar("kde_config_ler", {**ANIMACAO, "arquivo": "kwalletrc"}))


# ====================================================================== aplicativo padrão

def test_arquivo_padrao_por_extensao_e_undo(mesa):
    c = mesa["abrir"]()
    d = dados_de(c.chamar("arquivo_padrao", {"tipo": ".stl"}))
    assert (d["tipo"], d["atual"]) == ("model/stl", "velho.desktop")
    assert d["abrem"] == ["kde-dentro.desktop", "novo.desktop", "velho.desktop"]           # o Hidden=true não conta
    d = dados_de(c.chamar("arquivo_padrao", {"tipo": "stl", "aplicativo": "novo", "simular": True}))
    assert "passaria de velho.desktop para novo.desktop" in d["resumo"] and mudancas(mesa) == []
    d = dados_de(c.chamar("arquivo_padrao", {"tipo": "model/stl", "aplicativo": "novo.desktop"}))
    assert (d["anterior"], d["atual"], d["nome"]) == ("velho.desktop", "novo.desktop", "Novo")
    assert "default novo.desktop model/stl" in log(mesa, "xdg-mime.log")
    cod, out = desfazer(mesa)
    assert cod == 0, out
    assert "model/stl" not in (mesa["config"] / "mimeapps.list").read_text()               # não havia escolha dele: some a linha
    assert dados_de(c.chamar("arquivo_padrao", {"tipo": ".stl"}))["atual"] == "velho.desktop"


def test_arquivo_padrao_aceita_o_tipo_pai_e_recusa_o_resto(mesa):
    c = mesa["abrir"]()
    dados_de(c.chamar("arquivo_padrao", {"tipo": ".py", "aplicativo": "editor"}))           # text/x-python deriva de text/plain
    assert "não há programa instalado" in erro_de(c.chamar("arquivo_padrao", {"tipo": ".stl", "aplicativo": "inventado"}))
    assert "não há programa instalado" in erro_de(c.chamar("arquivo_padrao", {"tipo": ".stl", "aplicativo": "sumiu"}))
    assert "não declara" in erro_de(c.chamar("arquivo_padrao", {"tipo": ".stl", "aplicativo": "editor"}))
    assert "não conheço a extensão" in erro_de(c.chamar("arquivo_padrao", {"tipo": ".zzz", "aplicativo": "editor"}))
    assert log(mesa, "xdg-mime.log").count("default editor.desktop") == 1


# ====================================================================== monitores

def telas(mesa):
    return {s["name"]: s for s in json.loads((mesa["t"] / "telas.json").read_text())["outputs"]}


def test_tela_lista_sem_mudar(mesa):
    d = dados_de(mesa["abrir"]().chamar("tela_configurar", {}))
    assert d["monitores"][0] == {"saida": "eDP-1", "ligada": True, "modo": "1920x1080@60", "escala_pct": 100, "posicao": "0,0",
                                 "rotacao": "normal", "principal": True, "modos": ["1920x1080@60", "1920x1080@59.94", "1280x720@60"]}
    assert log(mesa, "kscreen.log") == "" and mudancas(mesa) == []


def test_tela_confirmada_fica_e_o_undo_volta(mesa):
    d = dados_de(mesa["abrir"]().chamar("tela_configurar", {"saida": "HDMI-A-1", "modo": "1280x720", "escala_pct": 125, "rotacao": "esquerda"}))
    assert d["monitores"][1]["modo"] == "1280x720@60" and d["monitores"][1]["escala_pct"] == 125
    guarda = log(mesa, "guarda.log")
    assert "--unit=gros-tela-volta --on-active=25" in guarda and "output.HDMI-A-1.mode.1 " in guarda and "--setenv=WAYLAND_DISPLAY" in guarda
    assert "stop gros-tela-volta.timer" in log(mesa, "systemctl.log")
    assert "15 segundos" in log(mesa, "kdialog.log")
    cod, out = desfazer(mesa)
    s = telas(mesa)["HDMI-A-1"]
    assert cod == 0 and (s["currentModeId"], s["scale"], s["rotation"]) == ("1", 1, 1), out


@pytest.mark.parametrize("env", [{"DEMORA": "30", "GROS_APROVACAO_TEMPO_S": "1"}, {"RESPOSTA": "1"}, {"RESPOSTA": "2"}])
def test_tela_volta_sozinha_sem_confirmacao(mesa, env):
    antes = telas(mesa)
    r = mesa["abrir"](**env).chamar("tela_configurar", {"saida": "HDMI-A-1", "modo": "1280x720"})
    assert "a tela voltou ao que era" in erro_de(r)
    assert telas(mesa) == antes and log(mesa, "kscreen.log").count("\n") == 2
    assert mudancas(mesa)[-1]["resultado"] == "falhou"


def test_tela_o_prazo_e_de_15_s_mesmo_com_a_aprovacao_mais_longa(mesa, monkeypatch):
    import ganchos
    from gros_mcp import confirmar
    vistos = []
    monkeypatch.setenv("WAYLAND_DISPLAY", "w")
    monkeypatch.setenv("GROS_KDIALOG", "kdialog")
    monkeypatch.delenv("GROS_ROTINA", raising=False)
    monkeypatch.setattr(ganchos, "conf_valor", lambda *a: "sim")
    monkeypatch.setattr(confirmar.subprocess, "run", lambda *a, **k: vistos.append(k["timeout"]) or subprocess.CompletedProcess(a, 0))
    assert confirmar.perguntar("t", "x", 15) == (True, "") and confirmar.perguntar("t", "x") == (True, "")
    assert vistos == [15, 120]


def test_tela_recusas(mesa):
    c = mesa["abrir"]()
    assert "não anuncia o modo 800x600" in erro_de(c.chamar("tela_configurar", {"saida": "eDP-1", "modo": "800x600"}))
    assert "não anuncia o modo" in erro_de(c.chamar("tela_configurar", {"saida": "eDP-1", "modo": "1920x1080@144"}))
    assert "eDP-1, HDMI-A-1" in erro_de(c.chamar("tela_configurar", {"saida": "DP-9", "modo": "1280x720"}))
    assert "só para isso" in erro_de(c.chamar("tela_configurar", {"saida": "eDP-1", "principal": True, "modo": "1280x720"}))
    assert "rotina" in erro_de(mesa["abrir"](GROS_ROTINA="x").chamar("tela_configurar", {"saida": "eDP-1", "modo": "1280x720"}))
    # sem a volta automática armada, não muda nada
    assert "não mudei nada" in erro_de(mesa["abrir"](SEM_SYSTEMD="1").chamar("tela_configurar", {"saida": "eDP-1", "modo": "1280x720"}))
    assert log(mesa, "kscreen.log") == ""


def test_tela_nunca_desliga_a_ultima(mesa):
    c = mesa["abrir"]()
    dados_de(c.chamar("tela_configurar", {"saida": "HDMI-A-1", "estado": "desligada"}))
    assert not telas(mesa)["HDMI-A-1"]["enabled"]
    assert "última tela" in erro_de(c.chamar("tela_configurar", {"saida": "eDP-1", "estado": "desligada"}))
    assert telas(mesa)["eDP-1"]["enabled"]
    assert "estado=ligada" in erro_de(c.chamar("tela_configurar", {"saida": "HDMI-A-1", "modo": "1280x720"}))
    cod, out = desfazer(mesa)
    assert cod == 0 and telas(mesa)["HDMI-A-1"]["enabled"], out


def test_tela_principal_e_undo(mesa):
    dados_de(mesa["abrir"]().chamar("tela_configurar", {"saida": "HDMI-A-1", "principal": True}))
    assert telas(mesa)["HDMI-A-1"]["priority"] == 1
    assert mudancas(mesa)[-1]["anterior"] == {"saida": "eDP-1", "principal": True}


# ====================================================================== cor do tema

def esquema(mesa, nome="GrosDark"):
    p = mesa["t"] / "home/.local/share/color-schemes" / f"{nome}.colors"
    return p.read_text(encoding="utf-8") if p.exists() else None


def test_tema_token_troca_so_na_conta_e_undo_volta(mesa):
    c = mesa["abrir"]()
    cores = dados_de(c.chamar("tema_token", {"modo": "escuro"}))
    assert cores["cores"]["primaria"] == "#FDB913" and "link" in cores["cores"] and cores["trocadas_nesta_conta"] == {}
    distro = (mesa["etc"] / "distro.conf").read_text(encoding="utf-8")
    d = dados_de(c.chamar("tema_token", {"modo": "escuro", "nome": "primaria", "valor": "#ffcc00"}))
    assert (d["antes"], d["depois"], d["na_tela"]) == ("#FDB913", "#FFCC00", True) and any(":1 (mínimo 7:1)" in x for x in d["contraste"])
    assert not any("VS Code" in x or "terminal" in x for x in d["contraste"])              # estes não mudam por aqui (ADR 0036)
    assert (mesa["etc"] / "distro.conf").read_text(encoding="utf-8") == distro
    assert "[cores.escuro]\nprimaria = #FFCC00\n" in (mesa["config"] / "gros/tokens.ini").read_text(encoding="utf-8")
    assert "255,204,0" in esquema(mesa) and "253,185,19" in esquema(mesa)                  # o link continua o do GROS
    # o Plasma só aplica de novo o mesmo esquema se a anotação sair antes
    assert log(mesa, "kwrite.log").splitlines()[-2:] == [
        "--file kdeglobals --group General --key ColorScheme GrosTrocando", "--file kdeglobals --group General --key ColorScheme GrosDark"]
    assert log(mesa, "cores.log") == "GrosDark\n"
    assert mudancas(mesa)[-1]["anterior"] == {"modo": "escuro", "nome": "primaria", "padrao": True}
    cod, out = desfazer(mesa)
    assert cod == 0 and esquema(mesa) is None and not (mesa["config"] / "gros/tokens.ini").exists(), out


def test_tema_token_recusa_contraste_ruim_e_nome_errado(mesa):
    c = mesa["abrir"]()
    r = erro_de(c.chamar("tema_token", {"modo": "escuro", "nome": "texto", "valor": "#333333"}))
    assert "texto sobre fundo" in r and "Nada foi alterado" in r
    assert "não tem a cor" in erro_de(c.chamar("tema_token", {"modo": "escuro", "nome": "inventada", "valor": "#333333"}))
    d = dados_de(c.chamar("tema_token", {"modo": "claro", "nome": "destaque", "valor": "#A04A28", "simular": True}))
    assert "iria de #B8532B para #A04A28" in d["resumo"]
    assert esquema(mesa) is None and esquema(mesa, "GrosLight") is None and mudancas(mesa) == []


def test_tema_token_do_outro_modo_espera_a_vez(mesa):
    d = dados_de(mesa["abrir"]().chamar("tema_token", {"modo": "claro", "nome": "destaque", "valor": "#A04A28"}))
    assert d["na_tela"] is False and "quando o tema claro entrar" in d["resumo"]
    assert "160,74,40" in esquema(mesa, "GrosLight") and log(mesa, "cores.log") == ""


def test_tema_token_que_o_plasma_nao_aplica_volta_os_arquivos(mesa):
    r = mesa["abrir"](CORES_FALHA="1").chamar("tema_token", {"modo": "escuro", "nome": "primaria", "valor": "#FFCC00"})
    assert "não aplicou" in erro_de(r)
    assert esquema(mesa) is None and not (mesa["config"] / "gros/tokens.ini").exists()
    assert "ColorScheme=GrosDark" in (mesa["config"] / "kdeglobals").read_text()


def test_tema_token_nao_passa_por_cima_do_esquema_do_dono(mesa):
    p = mesa["t"] / "home/.local/share/color-schemes/GrosDark.colors"
    p.parent.mkdir(parents=True)
    p.write_text("[General]\nName=meu\n")
    assert "esquema próprio" in erro_de(mesa["abrir"]().chamar("tema_token", {"modo": "escuro", "nome": "primaria", "valor": "#FFCC00"}))
    assert p.read_text() == "[General]\nName=meu\n"


def test_gerador_vai_no_pacote_do_tema(tmp_path):
    subprocess.run(["bash", str(RAIZ / "packages/gros-theme/montar.d/gerador.sh"), str(tmp_path), str(RAIZ)], check=True)
    d = tmp_path / "usr/lib/gros/theme"
    r = subprocess.run([sys.executable, "-I", "-c", "import importlib.util as i, sys, pathlib; s = i.spec_from_file_location('g', sys.argv[1]);"
                        "m = i.module_from_spec(s); s.loader.exec_module(m); t = m.ler_tokens(pathlib.Path(sys.argv[2]))['temas']['claro'];"
                        "print(m.esquema_kde('GrosLight', {**t, '_modo': 'claro'})[:20])", str(d / "gerar.py"), str(RAIZ / "distro.conf")],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("# GERADO por"), r.stderr


# ====================================================================== desfazer

def test_toda_ferramenta_da_conta_do_usuario_volta_pelo_gros_changes():
    from gros_mcp import registro, servidor
    servidor.carregar()
    texto = (RAIZ / "tools/gros/cli/changes.py").read_text(encoding="utf-8")
    volta = set(re.findall(r'"(\w+)"', re.search(r"VOLTAM_NA_CONTA = \((.*?)\)", texto, re.S).group(1)))
    assert volta == {n for n, f in registro.REGISTRO.items() if f.so_usuario}


def test_tema_aplicar_tambem_volta(mesa):
    dados_de(mesa["abrir"]().chamar("tema_aplicar", {"modo": "claro"}))
    cod, out = desfazer(mesa)
    assert cod == 0 and log(mesa, "gros.log") == "gros theme light\ngros theme dark\n", out


def test_undo_nao_aceita_o_que_o_historico_inventar(mesa):
    """O agente consegue escrever no registro de reserva do usuário: o voltar confere tudo de novo."""
    voltar = str(RAIZ / "agent/mcp/voltar")

    def pelo_terminal(*args):
        mestre, escravo = os.openpty()
        r = subprocess.run([sys.executable, "-I", voltar, *args], stdin=escravo, capture_output=True, text=True, env=mesa["env"], timeout=60)
        os.close(mestre)
        os.close(escravo)
        return r
    assert "não se desfaz por aqui" in pelo_terminal("pacote_remover", '{"pacotes":["htop"]}').stderr
    assert "executa" in pelo_terminal("kde_config_escrever", json.dumps({**ANIMACAO, "chave": "TerminalApplication", "valor": "x"})).stderr
    assert "formato inválido" in pelo_terminal("kde_config_escrever", json.dumps({**ANIMACAO, "arquivo": "../x", "valor": "1"})).stderr
    assert log(mesa, "kwrite.log") == ""
    r = subprocess.run([sys.executable, "-I", voltar, "tema_aplicar", '{"modo":"claro"}'], stdin=subprocess.DEVNULL, env=mesa["env"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and log(mesa, "gros.log") == ""


def test_undo_sem_valor_de_antes_continua_dizendo_que_nao_da(mesa):
    reserva = mesa["t"] / "agente" / "mudancas.jsonl"
    reserva.parent.mkdir(exist_ok=True)
    reserva.write_text(json.dumps({"id": "6b03a1c2ffff", "ts": "2026-12-22T10:00:00-03:00", "tipo": "mudanca", "origem": "agente",
                                   "ferramenta": "mcp__gros__tema_aplicar", "alvo": "{}", "classe": "sistema", "resultado": "ok",
                                   "escopo": "usuario", "anterior": {"modo": None}, "resumo": "tema"}) + "\n")
    cod, out = com_tty({"env": mesa["env"]}, ["undo", "ag-6b03a1c2ffff"], "SIM\n")
    assert cod != 0 and "não dá para desfazer" in out and log(mesa, "gros.log") == ""
