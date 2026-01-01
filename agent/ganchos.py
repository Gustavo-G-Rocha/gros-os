"""Utilidades comuns aos hooks do Claude Code no GROS (agent/hooks/*, ADR 0012).

Formato de entrada e saída de cada evento conferido em https://code.claude.com/docs/en/hooks.md
(baixado em 22/11/2026). Regras que valem para todos:
  * a entrada é um objeto JSON na entrada padrão;
  * a saída é UM objeto JSON na saída padrão (ou nada), com código 0;
  * hook do GROS nunca imprime outra coisa na saída padrão (quebraria o JSON).

Os hooks rodam com o ambiente da sessão do usuário, que o agente consegue preparar (~/.local/bin na frente
do PATH, ~/.profile, ~/.config/environment.d). Por isso (achado 14 da junção; ADR 0012, "Junção"):
  * todo hook e ajudante começa com `#!/usr/bin/python3 -I` (sem site-packages do usuário nem PYTHONPATH);
  * todo hook chama fixar_path() antes de rodar qualquer programa (kdialog, sudo, etckeeper, notify-send…);
  * os ajustes de teste GROS_* que trocam comando, trava ou registro só valem FORA do pacote (ajuste()):
    rodando de /usr/lib/gros, ficam os padrões.
Somente biblioteca padrão.
"""
from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
import sys
import time

PATH_SEGURO = "/usr/sbin:/usr/bin:/sbin:/bin"


def instalado(caminho: str) -> bool:
    """O arquivo é o do pacote (/usr/lib/gros/…)? Aí é produção: ajustes de teste não valem."""
    return os.path.realpath(caminho).startswith("/usr/lib/gros/")


PRODUCAO = instalado(__file__)


def ajuste(nome: str, padrao: str) -> str:
    """Ajuste de teste por variável de ambiente (GROS_*). Em produção devolve sempre o padrão."""
    if PRODUCAO:
        return padrao
    return os.environ.get(nome) or padrao


def fixar_path() -> None:
    """PATH fixo e saneado: um kdialog/sudo/etckeeper falso em ~/.local/bin não é achado."""
    os.environ["PATH"] = PATH_SEGURO


# do ambiente da sessão, só o que um diálogo precisa para aparecer; nada que o faça carregar código (LD_*,
# QT_PLUGIN_PATH, QT_QPA_PLATFORM_PLUGIN_PATH, XDG_DATA_DIRS…)
AMBIENTE_DA_TELA = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP",
                    "KDE_FULL_SESSION", "KDE_SESSION_VERSION", "DBUS_SESSION_BUS_ADDRESS", "HOME", "USER", "LOGNAME", "LANG",
                    "LANGUAGE", "LC_ALL", "LC_MESSAGES", "XCURSOR_THEME", "XCURSOR_SIZE", "QT_FONT_DPI", "QT_SCALE_FACTOR")


def ambiente_da_tela() -> dict:
    """Ambiente do kdialog da aprovação: a resposta dele vale como decisão do dono."""
    return dict({k: os.environ[k] for k in AMBIENTE_DA_TELA if k in os.environ}, PATH=PATH_SEGURO)


def programa_do_sistema(caminho: str) -> bool:
    """O programa (e cada pasta até a raiz) é do root e ninguém mais escreve nele? Só assim a resposta dele
    vale como decisão do dono (o kdialog da aprovação na tela; revisão do WP 07)."""
    try:
        real = os.path.realpath(caminho)
        st = os.stat(real)
        if not (os.path.isfile(real) and os.access(real, os.X_OK)):
            return False
        partes = [real]
        d = os.path.dirname(real)
        while True:
            partes.append(d)
            if d == "/":
                break
            d = os.path.dirname(d)
        for p in partes:
            st = os.stat(p)
            if st.st_uid != 0 or st.st_mode & 0o022:
                return False
        return True
    except OSError:
        return False


ETC = ajuste("GROS_ETC", "/etc/gros")
# sessão do Claude aberta aqui é Operador; em qualquer outra pasta, Dev (perfil.py, ADR 0020). O tmpfiles.d a cria.
PASTA_OPERADOR = ajuste("GROS_PASTA_OPERADOR", "/var/lib/gros/agent/trabalho")


def ajudante(nome: str) -> str:
    """Programa do lado do root que mora ao lado deste módulo; em teste, o do GROS_LIB ganha, se existir."""
    do_lib = os.path.join(ajuste("GROS_LIB", "/usr/lib/gros"), "agent", nome)
    return do_lib if os.path.exists(do_lib) else os.path.join(os.path.dirname(os.path.realpath(__file__)), nome)


# estado por sessão (marca e número do último snapshot do portão, resumo): só em teste vem do GROS_ESTADO
# e, instalado, a pasta do logind ganha do XDG_RUNTIME_DIR (senão 'XDG_RUNTIME_DIR=/tmp/x claude' trocaria a marca)
_SESSAO = f"/run/user/{os.getuid()}"
ESTADO = ajuste("GROS_ESTADO", os.path.join(_SESSAO if os.path.isdir(_SESSAO) else os.environ.get("XDG_RUNTIME_DIR") or _SESSAO, "gros"))
NOMES_NIVEL = {0: "desligado", 1: "consulta", 2: "autônomo supervisionado", 3: "controle total (com piso fixo)"}


def ler_entrada() -> dict:
    dados = json.load(sys.stdin)
    if not isinstance(dados, dict):
        raise ValueError("entrada do hook não é um objeto JSON")
    return dados


def sair(saida: dict | None = None) -> None:
    """Imprime a saída (se houver) e termina com 0 — o único jeito certo de um hook do GROS acabar."""
    if saida:
        json.dump(saida, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)


def nivel_da_maquina() -> int:
    try:
        with open(os.path.join(ETC, "agent.level"), encoding="utf-8") as f:
            n = int(f.read().strip())
        return n if 0 <= n <= 3 else 0
    except (OSError, ValueError):
        return 0


def e_dono(uid: int | None = None) -> bool:
    """Dono é gente (uid 1000 a 59999) no grupo sudo, que é quem pode mudar o nível. Convidado, conta de sistema e quem
    só usa o computador não são. Vale o cadastro, não os grupos da sessão."""
    if not PRODUCAO:
        return os.environ.get("GROS_DONO") != "0"
    import grp
    import pwd
    uid = os.getuid() if uid is None else uid
    if not 1000 <= uid < 60000:
        return False
    try:
        eu, g = pwd.getpwuid(uid), grp.getgrnam("sudo")
    except KeyError:
        return False
    return eu.pw_name in g.gr_mem or eu.pw_gid == g.gr_gid


def nivel() -> int:
    """O nível que vale para quem está rodando: o da máquina para o dono e para o root (rotinas); para as outras contas,
    no máximo o 1."""
    n = nivel_da_maquina()
    return n if n < 2 or os.getuid() == 0 or e_dono() else 1


def parado() -> bool:
    return os.path.exists(os.path.join(ETC, "agent.disabled"))


def conf() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#",))
    try:
        cp.read(os.path.join(ETC, "agent.conf"), encoding="utf-8")
    except (OSError, configparser.Error):
        pass
    return cp


def conf_valor(secao: str, chave: str, padrao: str = "") -> str:
    try:
        return conf().get(secao, chave, fallback=padrao).strip()
    except configparser.Error:
        return padrao


def conf_lista(secao: str, chave: str, padrao: str = "") -> list[str]:
    return [x.strip() for x in conf_valor(secao, chave, padrao).replace(";", ",").split(",") if x.strip()]


def pasta_da_quarentena() -> str:
    """Pasta do usuário em que o subagente leitor pode ler arquivos ([quarentena] pasta; ADR 0032)."""
    p = conf_valor("quarentena", "pasta") or "~/.cache/gros/quarentena"
    return os.path.normpath(os.path.expanduser(p))        # sem barra no fim: islink("x/") segue o link


def em_rotina() -> str:
    """Nome da rotina quando a sessão foi aberta por uma rotina agendada (ninguém na frente da tela)."""
    return os.environ.get("GROS_ROTINA", "").strip()


def sessao_grafica() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def ler_script(caminho: str) -> str | None:
    """Conteúdo de um script citado num comando, para o classificador; None = não dá para ler."""
    try:
        if not os.path.isfile(caminho) or os.path.getsize(caminho) > 256 * 1024:
            return None
        with open(caminho, encoding="utf-8", errors="strict") as f:
            return f.read()
    except (OSError, ValueError):
        return None


def contexto_git(cwd: str) -> tuple:
    """(ramo atual, o remoto é o gros-os?), com None no que não deu para saber."""
    def git(*args):
        try:
            r = subprocess.run(["/usr/bin/git", "-C", cwd, *args], capture_output=True, text=True, timeout=3)
            return r.stdout.strip() if r.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    remotos = git("remote", "-v")
    return git("rev-parse", "--abbrev-ref", "HEAD"), None if remotos is None else "gros-os" in remotos


def classificar_chamada(ferramenta: str, entrada, cwd: str) -> tuple[str, str]:
    """(classe, motivo) de uma chamada. O portão decide por aqui e a janela de aprovação explica por aqui: os dois
    leem os scripts e o git do mesmo jeito, e por isso dizem a mesma coisa."""
    from classificar import Ctx, classificar
    ramo, repo_gros = contexto_git(cwd) if ferramenta in ("Bash", "Monitor") else (None, None)
    return classificar(ferramenta, entrada, Ctx(home=os.path.expanduser("~"), cwd=cwd, ramo=ramo, repo_gros=repo_gros,
                                                ler=ler_script))


def ids_vistos(assunto: str, sessao) -> tuple[str, set]:
    """(arquivo, ids) do que um hook já contou desta sessão (resumo, fechamento)."""
    nome = "".join(c for c in str(sessao) if c.isalnum() or c in "-_")[:80]
    caminho = os.path.join(ESTADO, assunto, f"{nome}.json")
    try:
        with open(caminho, encoding="utf-8") as f:
            return caminho, set(json.load(f))
    except (OSError, ValueError, TypeError):
        return caminho, set()


def guardar_ids(caminho: str, ids: set) -> None:
    try:
        os.makedirs(os.path.dirname(caminho), mode=0o700, exist_ok=True)
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(sorted(ids)[-500:], f)
    except OSError:
        pass


def marcar_avisado(sessao) -> None:
    """O dono acabou de ser avisado de um pedido desta sessão (aprovacao-na-tela)."""
    guardar_ids(ids_vistos("avisado", sessao)[0], set())


def avisado_ha_pouco(sessao, segundos: int = 30) -> bool:
    try:
        return 0 <= time.time() - os.path.getmtime(ids_vistos("avisado", sessao)[0]) < segundos
    except OSError:
        return False


def alvo_de(ferramenta: str, entrada) -> str:
    if not isinstance(entrada, dict):
        return ""
    for k in ("command", "file_path", "notebook_path", "path", "url", "pattern", "subagent_type"):
        v = entrada.get(k)
        if isinstance(v, str) and v:
            return v
    try:
        return json.dumps(entrada, sort_keys=True, ensure_ascii=False)[:300]
    except (TypeError, ValueError):
        return ""


def notificar(titulo: str, corpo: str, urgencia: str = "normal", icone: str = "dialog-information") -> bool:
    """Notificação do desktop (plano 5.8). Sem sessão gráfica ou sem notify-send, não faz nada.
    True só se a notificação chegou (notify-send saiu com 0); o mensageiro guarda o aviso que não chegou."""
    cmd = ajuste("GROS_NOTIFY_CMD", "")
    if cmd:
        args = cmd.split()
    else:
        if not sessao_grafica() and not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return False
        notify = shutil.which("notify-send", path=PATH_SEGURO if PRODUCAO else None)   # None: o PATH do processo
        if not notify:
            return False
        args = [notify, "--app-name=GROS", f"--icon={icone}", f"--urgency={urgencia}"]
    try:
        return subprocess.run(args + [titulo, corpo[:900]], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
