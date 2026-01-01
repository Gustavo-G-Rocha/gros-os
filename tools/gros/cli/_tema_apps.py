#!/usr/bin/python3 -I
"""Leva o tema em uso para o RViz, o Gazebo e o Konsole (ADR 0028). Começa com _ : não é subcomando do gros.

    _tema_apps.py rviz ORIGEM DESTINO    copia o .rviz com o fundo e a grade do tema
    _tema_apps.py rviz-padrao            prepara o ~/.rviz2/default.rviz de quem nunca salvou o dele
    _tema_apps.py gz DESTINO             grava o gui.config do tema; sai 3 sem gravar se o usuário salvou o dele no Gazebo
    _tema_apps.py seguir                 Konsole (inclusive janelas abertas) no tema em uso; chamado pelo gros-tema-apps.path

As cores vêm do tema.json gerado pelo theme/aplicativos.py (pacote gros-theme). Só biblioteca padrão.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time

TEMA = "/usr/share/gros/tema"
ESQUEMAS = {"GrosDark": "escuro", "GrosLight": "claro"}
MARCA_RVIZ = "# GROS: segue o tema do sistema enquanto esta linha existir; salvar no RViz tira a linha e o arquivo passa a ser seu.\n"


def pasta_tema():
    return os.environ.get("GROS_TEMA") or TEMA


def _pasta_xdg(variavel, padrao):
    """A especificação XDG manda ignorar caminho relativo (um "$HOME/.config" que ninguém expandiu, por exemplo)."""
    valor = os.environ.get(variavel) or ""
    return valor if os.path.isabs(valor) else os.path.expanduser(padrao)


def config_usuario():
    return _pasta_xdg("XDG_CONFIG_HOME", "~/.config")


def dados_usuario():
    return _pasta_xdg("XDG_DATA_HOME", "~/.local/share")


def ler(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def gravar(caminho, texto):
    """Arquivo inteiro ou nada: quem estiver abrindo o programa agora nunca lê pela metade."""
    pasta = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(pasta, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=pasta, prefix=".gros-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(temp, caminho)
    except BaseException:
        os.unlink(temp)
        raise


# ------------------------------------------------------------------ que tema está em uso

def valor_kde(grupo, chave, arquivo="kdeglobals"):
    """Primeiro valor na ordem do Plasma: o do usuário, o do tema global (kdedefaults), o do sistema."""
    etc = os.environ.get("GROS_XDG_SISTEMA") or "/etc/xdg"
    for pasta in (config_usuario(), os.path.join(config_usuario(), "kdedefaults"), etc):
        secao = None
        for linha in (ler(os.path.join(pasta, arquivo)) or "").splitlines():
            linha = linha.strip()
            if linha.startswith("[") and linha.endswith("]"):
                secao = linha[1:-1]
            elif secao == grupo and "=" in linha and not linha.startswith("#"):
                k, _, v = linha.partition("=")
                if k.strip() == chave and v.strip():
                    return v.strip()
    return None


def modo():
    """'escuro' ou 'claro'. Num esquema de cor de fora do GROS, decide pelo fundo das janelas."""
    esquema = valor_kde("General", "ColorScheme")
    if esquema in ESQUEMAS:
        return ESQUEMAS[esquema]
    try:
        r, g, b = (int(c) for c in (valor_kde("Colors:Window", "BackgroundNormal") or "").split(",")[:3])
        return "claro" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 127 else "escuro"
    except ValueError:
        return "escuro"


def cores(m=None):
    """Cores do tema em uso, ou None sem o gros-theme (aí ninguém troca nada)."""
    try:
        return json.loads(ler(os.path.join(pasta_tema(), "tema.json")) or "{}").get(m or modo())
    except ValueError:
        return None


def do_ros(*partes):
    return os.path.join(os.environ.get("GROS_ROS_RAIZ") or "/opt/ros", os.environ.get("ROS_DISTRO") or "lyrical", *partes)


def rgb(cor):
    return tuple(int(cor[i:i + 2], 16) for i in (1, 3, 5))


# ------------------------------------------------------------------ RViz

GRADE = re.compile(r"^\s*(?:- )?Class: rviz_default_plugins/Grid\s*$")


def _bloco(linhas, i):
    """(início, fim, coluna) do bloco YAML de que a linha i é uma das chaves. A coluna conta o "- " do item de lista."""
    coluna = len(re.match(r"^ *(?:- )?", linhas[i]).group())

    def comeca(linha):
        return re.match(r"^ {%d}- " % (coluna - 2), linha) if coluna >= 2 else None

    def dentro(linha):
        return not linha.strip() or len(linha) - len(linha.lstrip(" ")) >= coluna
    ini, fim = i, i + 1
    while ini > 0 and not comeca(linhas[ini]) and (comeca(linhas[ini - 1]) or dentro(linhas[ini - 1])):
        ini -= 1
    while fim < len(linhas) and dentro(linhas[fim]):
        fim += 1
    while not linhas[fim - 1].strip():
        fim -= 1
    return ini, fim, coluna


def _por_chave(linhas, i, chave, valor):
    """Troca (ou acrescenta no fim) `chave` no bloco YAML da linha i."""
    ini, fim, coluna = _bloco(linhas, i)
    for j in range(ini, fim):
        m = re.match(r"^ *(?:- )?(?=" + re.escape(chave) + ":)", linhas[j])
        if m and len(m.group()) == coluna:
            linhas[j] = f"{m.group()}{chave}: {valor}"
            return
    linhas.insert(fim, f"{' ' * coluna}{chave}: {valor}")


def rviz_no_tema(texto, c):
    """O mesmo .rviz com o fundo (Global Options) e a cor das grades do tema. O resto não muda."""
    linhas = texto.splitlines()
    fundo, grade = ("; ".join(map(str, rgb(c[k]))) for k in ("fundo", "texto_secundario"))
    for i in range(len(linhas) - 1, -1, -1):         # de baixo para cima: acrescentar linha não desloca o que falta ver
        if GRADE.match(linhas[i]):
            _por_chave(linhas, i, "Color", grade)
        elif re.match(r"^ *Global Options:\s*$", linhas[i]) and i + 1 < len(linhas):
            _por_chave(linhas, i + 1, "Background Color", fundo)
    return "\n".join(linhas) + "\n"


def rviz(origem, destino):
    """Copia o .rviz já no tema e devolve o caminho a abrir: o destino, ou a origem se não deu."""
    texto, c = ler(origem), cores()
    if texto is None or not c:
        return origem
    try:
        gravar(destino, rviz_no_tema(texto, c))
    except OSError:
        return origem
    return destino


def rviz_padrao():
    """O RViz aberto pelo menu lê e salva o ~/.rviz2/default.rviz. Enquanto o usuário não salva o dele, o arquivo é
    nosso (tem a marca na primeira linha) e é refeito no tema em uso; o RViz não guarda comentário ao salvar."""
    meu = os.path.expanduser("~/.rviz2/default.rviz")
    atual = ler(meu)
    if os.path.lexists(meu) and not (atual or "").startswith(MARCA_RVIZ):
        return
    base, c = ler(do_ros("share", "rviz_common", "default.rviz")), cores()
    if base and c:
        gravar(meu, MARCA_RVIZ + rviz_no_tema(base, c))


# ------------------------------------------------------------------ Gazebo

DE_NOVO = re.compile(r'(<dialog name="quick_start" show_again=")(\w+)(")')


def gz_no_tema(xml, m, c):
    """O gui.config instalado com as nossas cores na janela. As peças dela não mudam, e o fundo da cena é do mundo aberto."""
    estilo = {"material_theme": "Dark" if m == "escuro" else "Light", "material_primary": c["primaria"], "material_accent": c["contorno"]}
    for lado in ("light", "dark"):
        estilo.update({f"toolbar_color_{lado}": c["cartao"], f"toolbar_text_color_{lado}": c["texto"],
                       f"plugin_toolbar_color_{lado}": c["secundaria"], f"plugin_toolbar_text_color_{lado}": c["texto"]})
    atributos = "".join(f'\n    {k}="{v}"' for k, v in estilo.items())
    return re.sub(r"<style\b[^>]*/>", f"<style{atributos}\n  />", xml, count=1)


def gz(destino):
    """Grava em `destino` o gui.config do tema e devolve o caminho. None se o usuário salvou o dele no Gazebo (a cópia
    que o Gazebo faz sozinho na primeira vez é igual à instalada e não conta) ou se falta o Gazebo ou o gros-theme."""
    padrao, m = ler(do_ros("opt", "gz_sim_vendor", "share", "gz", "gz-sim", "gui", "gui.config")), modo()
    c = cores(m)
    if not padrao or not c:
        return None
    vistos = [ler(p) for p in glob.glob(os.path.expanduser("~/.gz/sim/*/gui.config"))]
    if any(v is not None and DE_NOVO.sub("", v) != DE_NOVO.sub("", padrao) for v in vistos):
        return None
    novo = gz_no_tema(padrao, m, c)
    # "não mostrar de novo" da tela inicial fica gravado no arquivo em uso: passa para o próximo
    if any(d and d.group(2) == "false" for d in (DE_NOVO.search(v or "") for v in [*vistos, ler(destino)])):
        novo = DE_NOVO.sub(r"\g<1>false\g<3>", novo)
    try:
        gravar(destino, novo)
    except OSError:
        return None
    return destino


# ------------------------------------------------------------------ Konsole

FIXO = {"escuro": "GROS Escuro", "claro": "GROS Claro"}      # perfis que não seguem o tema (theme/gerar.py)
COM_TERMINAL = re.compile(r"org\.kde\.(konsole|yakuake|dolphin|kate|kdevelop)(-\d+)?")


def busctl(*args):
    """Saída do busctl da sessão, ou "" se não deu (programa fechou no meio, sem D-Bus)."""
    try:
        r = subprocess.run(["busctl", "--user", "--timeout=5", *args], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def perfis_que_seguem():
    """{arquivo: nome} dos perfis do Konsole (os do GROS e os do usuário) que usam o esquema de cor GROS."""
    pastas = [dados_usuario(), *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    textos = {}
    for arq in (a for p in pastas if p for a in glob.glob(os.path.join(p, "konsole", "*.profile"))):
        textos.setdefault(os.path.basename(arq), ler(arq) or "")          # o do usuário vence o do pacote
    nomes = {arq: re.search(r"^Name=(.+)$", texto, re.M) for arq, texto in textos.items()
             if re.search(r"^ColorScheme=GROS$", texto, re.M)}
    return {arq: nome.group(1).strip() for arq, nome in nomes.items() if nome}


def argumentos_de(pid):
    return (ler(f"/proc/{pid}/cmdline") or "").split("\0")[1:]


def perfil_de_quem_abriu_com_comando(pid, seguem):
    """`konsole -e comando` roda num perfil oculto, sem nome: vale o que foi pedido na linha de comando, ou o padrão."""
    args = argumentos_de(pid)
    args = args[:args.index("-e")] if "-e" in args else args
    if any(re.match(r"-p|--builtin-profile", a) for a in args):
        return None                                  # aparência escolhida na hora (-p ColorScheme=...): fica
    pedido = next((v for a, v in zip(args, args[1:]) if a == "--profile"), None)
    pedido = pedido or next((a.partition("=")[2] for a in args if a.startswith("--profile=")), None)
    pedido = pedido or valor_kde("Desktop Entry", "DefaultProfile", "konsolerc") or ""
    return seguem.get(os.path.basename(pedido).removesuffix(".profile") + ".profile")


def konsole_reler(m):
    """Faz as janelas abertas lerem de novo o esquema GROS. O Konsole guarda o esquema enquanto algum terminal o usa:
    põe todos no perfil fixo do tema novo (mesma cor, ninguém vê) e depois cada um de volta no seu."""
    seguem = perfis_que_seguem()
    donos = dict(linha.split()[:2] for linha in busctl("--no-legend", "--acquired", "list").splitlines() if len(linha.split()) > 1)
    for servico, pid in sorted(d for d in donos.items() if COM_TERMINAL.fullmatch(d[0])):
        sessoes = []
        # só /Sessions: o `busctl tree` percorre o programa todo e sai com erro se um objeto qualquer não responder
        xml = busctl("call", servico, "/Sessions", "org.freedesktop.DBus.Introspectable", "Introspect")
        for caminho in (f"/Sessions/{n}" for n in re.findall(r'<node name=\\?"(\d+)', xml)):
            r = re.fullmatch(r's "(.*)"\s*', busctl("call", servico, caminho, "org.kde.konsole.Session", "profile"))
            nome = r and (r.group(1) or perfil_de_quem_abriu_com_comando(pid, seguem))
            if nome in seguem.values():
                sessoes.append((caminho, nome))
        for perfil in (lambda _: FIXO[m], lambda nome: nome):
            for caminho, nome in sessoes:
                busctl("call", servico, caminho, "org.kde.konsole.Session", "setProfile", "s", perfil(nome))


def seguir(espera=1.0):
    """Troca o esquema GROS do usuário pelo do tema em uso. Sem nada a trocar, sai sem tocar em nada."""
    meu = os.path.join(dados_usuario(), "konsole", "GROS.colorscheme")
    for _ in range(5):                               # o tema pode virar de novo enquanto troca
        time.sleep(espera)                           # o Plasma grava o kdeglobals várias vezes seguidas
        m, atual = modo(), ler(meu)
        if atual is not None and not atual.startswith("# GERADO por theme/gerar.py"):
            return                                   # o usuário editou o esquema no Konsole: é dele
        novo = ler(os.path.join(pasta_tema(), "konsole", "GROS-claro.colorscheme")) if m == "claro" else None
        if novo == atual:
            return
        if novo is None:
            os.unlink(meu)                           # sem o do usuário vale o do pacote, que é o escuro
        else:
            gravar(meu, novo)
        konsole_reler(m)


def main(argv):
    comandos = {"rviz": 2, "rviz-padrao": 0, "gz": 1, "seguir": 0}
    if not argv or comandos.get(argv[0]) != len(argv) - 1:
        print(__doc__, file=sys.stderr)
        return 2
    if argv[0] == "rviz":
        return 0 if rviz(argv[1], argv[2]) == argv[2] else 3
    if argv[0] == "gz":
        return 0 if gz(argv[1]) else 3
    {"rviz-padrao": rviz_padrao, "seguir": seguir}[argv[0]]()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
