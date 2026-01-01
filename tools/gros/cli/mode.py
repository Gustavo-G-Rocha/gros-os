"""gros mode — Modo ROS, modo dev e modo normal (plano mestre 7.4; ADR 0010).

    gros mode ros [--abrir] [--notificar]   tira do caminho o que disputa CPU, RAM e disco com a simulação
    gros mode dev [--notificar]             versão leve: só indexação, sincronização e energia
    gros mode normal [--quieto]             desfaz exatamente o que foi feito (e só aquilo)
    gros mode alternar [--notificar]        liga/desliga o Modo ROS (atalho Meta+R)
    gros mode status [--json]
    gros mode is-not <modo>                 código 0 se o modo atual NÃO é <modo> (ExecCondition das rotinas)

O que cada modo faz vem de /etc/gros/ros.conf ([modo ros], [modo dev], [modo]), com
~/.config/gros/ros.conf por cima. Cada ação feita é anotada em ~/.local/state/gros/modo.json
(com o valor de antes) assim que acontece; o `normal` lê essa nota e desfaz na ordem inversa.

Marcas do modo atual (as rotinas do agente leem com `gros mode is-not ros`):
  /run/gros/modo              do sistema (criado pelo systemd-tmpfiles, gravável pelo grupo sudo)
  $XDG_RUNTIME_DIR/gros/modo  da sessão do usuário (sempre gravada)

Sem sessão gráfica (SSH, TTY, chroot) as ações do desktop são puladas com aviso; sem systemd de
usuário, as de usuário também. Nada aqui pede senha por conta própria: parar serviço do sistema
passa pelo polkit (janela de senha no Plasma, pergunta no terminal) e, se negado, vira aviso.

Duas trocas não andam juntas (trava em ~/.local/state/gros/modo.lock): ros, dev e normal esperam a outra
terminar; o alternar (Meta+R) é ignorado com aviso.
"""
import configparser
import contextlib
import fcntl
import fnmatch
import glob
import json
import os
import pwd
import re
import subprocess
import sys
import time

MODOS = ("ros", "dev", "normal")
NOME = {"ros": "Modo ROS", "dev": "Modo dev", "normal": "modo normal"}
ORDEM = ("rotinas", "indexador", "kdeconnect", "sincronizacao", "servicos", "efeitos", "animacoes", "energia", "ambiente")
# ações cujo efeito some sozinho ao reiniciar: depois de um boot novo não se desfaz (já voltou)
DE_EXECUCAO = {"rotinas", "indexador", "kdeconnect", "sincronizacao", "servicos", "efeitos", "ambiente"}
PRECISA_SESSAO = {"kdeconnect", "efeitos", "animacoes"}
DE_USUARIO = {"rotinas", "indexador", "kdeconnect", "sincronizacao", "efeitos", "animacoes", "ambiente"}
# só existem como unidade/ambiente do systemd de usuário (indexador e KDE Connect têm plano B por processo;
# efeitos e animações falam com o KWin pelo D-Bus da sessão)
PRECISA_SYSTEMD_USUARIO = {"rotinas", "sincronizacao", "ambiente"}
# quanto ros/dev/normal esperam outra troca de modo terminar: ela pode estar parada na janela de senha do polkit,
# e o próprio systemctl desiste em 180 s
ESPERA_TRAVA_S = 300

PADRAO = {
    "modo ros": {"acoes": " ".join(ORDEM)},
    "modo dev": {"acoes": "indexador sincronizacao energia"},
    "modo": {
        "indexador": "kde-baloo.service tracker-miner-fs-3.service localsearch-3.service",
        "kdeconnect": "app-org.kde.kdeconnect.daemon@autostart.service",
        "sincronizacao": "syncthing.service onedrive.service onedrive@*.service app-*nextcloud*@autostart.service "
                         "app-*Nextcloud*@autostart.service app-*dropbox*@autostart.service "
                         "app-*insync*@autostart.service app-*megasync*@autostart.service",
        "rotinas": "gros-agent-higiene-ros.service gros-agent-tendencia-bench.service",
        "rotinas_sistema": "gros-agent-atualizacao-semanal.service gros-agent-saude-diaria.service "
                           "gros-agent-revisao-da-distro.service",
        "servicos": "postgresql.service postgresql@*.service mysql.service mariadb.service docker.service "
                    "containerd.service mosquitto.service",
        "servicos_usuario": "node-red.service",
        "efeitos": "blur contrast backgroundcontrast slide slidingpopups fadingpopups fade fadedesktop scale squash "
                   "magiclamp maximize glide sheet wobblywindows translucency dimscreen dimminactive morphingpopups "
                   "login logout frozenapp",
        "energia": "performance",
    },
}
# "ocioso" (plano 7.4: bancos e Docker ociosos): porta TCP / pedaço do soquete unix com conexão aberta
OCUPACAO = (
    (("postgresql",), (5432,), (".s.PGSQL.",)),
    (("mysql", "mariadb"), (3306,), ("mysqld.sock",)),
    (("mosquitto",), (1883, 8883), ()),
    (("node-red",), (1880,), ()),
)
KWIN = ("org.kde.KWin", "/Effects", "org.kde.kwin.Effects")
PPD = (("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
       ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"))
NOMES_ACAO = {"rotinas": "rotinas do agente", "indexador": "indexação de arquivos", "kdeconnect": "KDE Connect",
              "sincronizacao": "sincronização", "servicos": "serviços ociosos", "efeitos": "efeitos do KWin",
              "animacoes": "animações", "energia": "perfil de energia", "ambiente": "variáveis do ROS no systemd de usuário"}


# ---------------------------------------------------------------- utilidades

def executar(args, timeout=30, capturar=True):
    """(código, saída, erro). Nunca levanta: comando que falta vira 127."""
    try:
        r = subprocess.run(args, capture_output=capturar, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL if capturar else None)
        return r.returncode, (r.stdout or "") if capturar else "", (r.stderr or "") if capturar else ""
    except FileNotFoundError:
        return 127, "", f"{args[0]}: não encontrado"
    except subprocess.TimeoutExpired:
        return 124, "", "demorou demais"
    except OSError as e:
        return 126, "", str(e)


def tem(cmd):
    import shutil
    return shutil.which(cmd) is not None


def casa():
    return os.path.expanduser("~") if os.geteuid() != 0 else pwd.getpwuid(0).pw_dir


def arquivo_estado():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(casa(), ".local", "state")
    return os.path.join(base, "gros", "modo.json")


def dir_run_sistema():
    return os.environ.get("GROS_RUN", "/run/gros")


def dir_run_usuario():
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base and os.path.isdir(f"/run/user/{os.getuid()}"):
        base = f"/run/user/{os.getuid()}"
    return os.path.join(base, "gros") if base else None


def id_do_boot():
    try:
        with open(os.environ.get("GROS_BOOT_ID", "/proc/sys/kernel/random/boot_id")) as f:
            return f.read().strip()
    except OSError:
        return "?"


def ler_estado():
    try:
        with open(arquivo_estado(), encoding="utf-8") as f:
            e = json.load(f)
        return e if isinstance(e, dict) and e.get("modo") in MODOS else None
    except (OSError, ValueError):
        return None


def gravar_estado(e):
    caminho = arquivo_estado()
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


@contextlib.contextmanager
def trava(espera):
    """Uma troca de modo por vez: sem isto, um 2º Meta+R durante a janela de senha do polkit desfazia o modo pela
    metade e as marcas ficavam dizendo o contrário do sistema. Entrega True se a vez é nossa. O flock some sozinho
    se o processo morrer, e os programas abertos pelo gros não o herdam (o Python abre o arquivo com O_CLOEXEC)."""
    try:
        caminho = os.path.join(os.path.dirname(arquivo_estado()), "modo.lock")
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        f = open(caminho, "w")
    except OSError:                    # pasta pessoal só de leitura: nem a nota seria gravada; segue sem trava
        yield True
        return
    with f:
        fim, avisou = time.monotonic() + espera, False
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= fim:
                    yield False
                    return
            except OSError:            # sistema de arquivos sem flock
                break
            if not avisou:
                print("gros: outra troca de modo está em andamento; esperando ela terminar.", file=sys.stderr, flush=True)
                avisou = True
            time.sleep(0.1)
        yield True


def apagar_estado():
    try:
        os.remove(arquivo_estado())
    except OSError:
        pass


def configuracao(gros):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_dict(PADRAO)
    cfg_usuario = os.environ.get("XDG_CONFIG_HOME") or os.path.join(casa(), ".config")
    cp.read([os.path.join(gros.ETC, "ros.conf"), os.path.join(cfg_usuario, "gros", "ros.conf")], encoding="utf-8")
    return cp


def lista(cp, secao, chave):
    return cp.get(secao, chave, fallback="").split()


# ---------------------------------------------------------------- marcas (/run)

def ler_marca(caminho):
    """Primeira palavra do arquivo, se for um modo conhecido; e o uid de quem gravou (se houver)."""
    try:
        with open(caminho) as f:
            partes = f.read().split()
    except OSError:
        return None, None
    modo = partes[0] if partes and partes[0] in MODOS else None
    uid = next((p[4:] for p in partes[1:] if p.startswith("uid=")), None)
    return modo, uid


def gravar_marcas(modo):
    """Grava as duas marcas. Devolve a lista do que foi gravado (a do sistema pode não ser gravável)."""
    feitas = []
    du = dir_run_usuario()
    if du:
        try:
            os.makedirs(du, mode=0o700, exist_ok=True)
            with open(os.path.join(du, "modo"), "w") as f:
                f.write(modo + "\n")
            feitas.append(os.path.join(du, "modo"))
        except OSError:
            pass
    sistema = os.path.join(dir_run_sistema(), "modo")
    atual, dono = ler_marca(sistema)
    # o "normal" de um usuário não apaga o Modo ROS ligado por outro
    if modo != "normal" or atual in (None, "normal") or dono in (None, str(os.getuid())) or os.geteuid() == 0:
        try:
            with open(sistema, "r+" if os.path.exists(sistema) else "w") as f:
                f.seek(0)
                f.truncate()
                f.write(f"{modo} uid={os.getuid()}\n" if modo != "normal" else "normal\n")
            feitas.append(sistema)
        except OSError:
            pass
    return feitas


def modo_atual():
    """O modo mais 'forte' entre as marcas que este processo enxerga (ros > dev > normal)."""
    vistos = set()
    for caminho in [os.path.join(dir_run_sistema(), "modo")] + ([os.path.join(dir_run_usuario(), "modo")] if dir_run_usuario() else []):
        m, _ = ler_marca(caminho)
        vistos.add(m)
    if os.geteuid() == 0:            # rotina do sistema: enxerga a sessão de todo mundo
        for caminho in glob.glob(os.path.join(os.environ.get("GROS_RUN_USER", "/run/user"), "*", "gros", "modo")):
            vistos.add(ler_marca(caminho)[0])
    return next((m for m in ("ros", "dev") if m in vistos), "normal")


# ---------------------------------------------------------------- contexto

class Contexto:
    def __init__(self, gros, quieto=False):
        self.gros = gros
        self.cp = configuracao(gros)
        self.quieto = quieto
        self.root = os.geteuid() == 0
        self.uid = os.getuid()
        self.linhas = []
        self.avisos = 0
        self.sessao = bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))
        # systemd de usuário: como root (sudo) seria o do root, não o do dono da sessão
        self.usuario_ok = (not self.root) and executar(["systemctl", "--user", "show-environment"], timeout=10)[0] == 0

    def dizer(self, estado, texto):
        if estado == "AVISO":
            self.avisos += 1
        self.linhas.append((estado, texto))
        if not self.quieto or estado == "AVISO":
            sys.stdout.flush()                 # avisos (stderr) saem na ordem certa no meio do resto
            print(f"  {estado:<6} {texto}", file=sys.stderr if estado == "AVISO" else sys.stdout, flush=True)

    def pode(self, acao):
        """None se pode rodar; senão o motivo de pular."""
        if acao in DE_USUARIO and self.root:
            return "rodando como root: só a parte do sistema (rode sem sudo para incluir a sua sessão)"
        if acao in PRECISA_SESSAO and not self.sessao:
            return "sem sessão gráfica"
        if acao in PRECISA_SYSTEMD_USUARIO and not self.usuario_ok:
            return "sem systemd de usuário (sessão sem login gráfico?)"
        return None


# ---------------------------------------------------------------- systemd

def unidades_ativas(padroes, usuario, estados="active"):
    if not padroes:
        return []
    args = ["systemctl"] + (["--user"] if usuario else []) + \
        ["list-units", f"--state={estados}", "--plain", "--no-legend", "--no-pager", "--all", *padroes]
    cod, out, _ = executar(args, timeout=15)
    if cod != 0:
        return []
    vistas = []
    for linha in out.splitlines():
        partes = linha.replace("●", " ").split()
        if partes and any(fnmatch.fnmatchcase(partes[0], p) for p in padroes) and partes[0] not in vistas:
            vistas.append(partes[0])
    return vistas


def systemctl(verbo, unidades, usuario):
    """Para o sistema sem ser root, o polkit pergunta (janela no Plasma, terminal no TTY). Saída fica visível."""
    if not unidades:
        return True
    args = ["systemctl"] + (["--user"] if usuario else []) + [verbo, *unidades]
    interativo = not usuario and not os.geteuid() == 0 and sys.stdin.isatty()
    return executar(args, timeout=180, capturar=not interativo)[0] == 0


def processo_rodando(nome, uid):
    return executar(["pgrep", "-u", str(uid), "-x", nome], timeout=10)[0] == 0


# ---------------------------------------------------------------- ações

RODANDO = "active,activating"           # Type=oneshot (as rotinas) fica em "activating" enquanto trabalha


def ac_rotinas(ctx, acao):
    """Interrompe as rotinas de USUÁRIO em andamento. As próximas nem começam: a marca do modo já foi gravada."""
    rodando = unidades_ativas(lista(ctx.cp, "modo", "rotinas"), usuario=True, estados=RODANDO)
    if rodando:
        if systemctl("stop", rodando, usuario=True):
            # oneshot interrompida fica como "failed" no systemd, e não foi falha
            executar(["systemctl", "--user", "reset-failed", *rodando], timeout=10)
        else:
            ctx.dizer("AVISO", f"rotinas do agente: não consegui parar {', '.join(rodando)}")
            rodando = []
    ctx.dizer("ok", "rotinas do agente pausadas" + (f" (interrompidas: {', '.join(rodando)})" if rodando else ""))
    return {"paradas": []}               # rotina interrompida não é religada: volta no próximo horário do timer


def avisar_rotinas_sistema(ctx):
    """As de SISTEMA (atualização, saúde) que já começaram vão até o fim: parar um apt no meio seria pior."""
    for u in unidades_ativas(lista(ctx.cp, "modo", "rotinas_sistema"), usuario=False, estados=RODANDO):
        ctx.dizer("AVISO", f"rotina do sistema em andamento: {u} (não interrompo; ela termina sozinha)")


def ac_unidades_usuario(ctx, acao):
    """indexador, kdeconnect, sincronizacao: para as unidades de usuário que estiverem rodando."""
    paradas = unidades_ativas(lista(ctx.cp, "modo", acao), usuario=True)
    reg = {"paradas": [], "extra": None}
    if paradas:
        if systemctl("stop", paradas, usuario=True):
            reg["paradas"] = paradas
        else:
            ctx.dizer("AVISO", f"{NOMES_ACAO[acao]}: não consegui parar {', '.join(paradas)}")
    # o que roda fora de unidade (sessão X11, ativação por D-Bus)
    if acao == "indexador" and processo_rodando("baloo_file", ctx.uid) and tem("balooctl6"):
        if executar(["balooctl6", "suspend"])[0] == 0:
            reg["extra"] = "balooctl6"
    if acao == "kdeconnect" and processo_rodando("kdeconnectd", ctx.uid):
        if executar(["pkill", "-u", str(ctx.uid), "-x", "kdeconnectd"])[0] == 0:
            reg["extra"] = "kdeconnectd"
    feito = reg["paradas"] + ([reg["extra"]] if reg["extra"] else [])
    if not feito:
        ctx.dizer("--", f"{NOMES_ACAO[acao]}: nada rodando")
        return None
    ctx.dizer("ok", f"{NOMES_ACAO[acao]} parada: {', '.join(feito)}")
    return reg


def desf_unidades_usuario(ctx, acao, reg):
    ok = True
    if reg.get("paradas"):
        ok = systemctl("start", reg["paradas"], usuario=True)
    if reg.get("extra") == "balooctl6":
        ok = executar(["balooctl6", "resume"])[0] == 0 and ok
    if reg.get("extra") == "kdeconnectd":
        # sem unidade para religar: a ativação por D-Bus sobe o kdeconnectd de novo
        ok = executar(["busctl", "--user", "call", "org.kde.kdeconnect", "/", "org.freedesktop.DBus.Peer", "Ping"],
                      timeout=20)[0] == 0 and ok
    if reg.get("paradas") or reg.get("extra"):
        ctx.dizer("ok" if ok else "AVISO", f"{NOMES_ACAO[acao]}: " + ("religada" if ok else "não consegui religar"))
    return ok


def _conexoes():
    tcp, unix = set(), ""
    cod, out, _ = executar(["ss", "-Htn", "state", "established"], timeout=10)
    if cod == 0:
        for linha in out.splitlines():
            partes = linha.split()
            if len(partes) >= 3:
                try:
                    tcp.add(int(partes[2].rsplit(":", 1)[1]))
                except (IndexError, ValueError):
                    pass
    cod, out, _ = executar(["ss", "-Hxn", "state", "established"], timeout=10)
    if cod == 0:
        unix = out
    return tcp, unix


def ocupado(unidade, conexoes):
    """Motivo para NÃO parar (banco com conexão, Docker com contêiner), ou None."""
    tcp, unix = conexoes
    for prefixos, portas, soquetes in OCUPACAO:
        if unidade.startswith(prefixos):
            if tcp & set(portas) or any(s in unix for s in soquetes):
                return "tem conexão aberta"
    if unidade.startswith(("docker", "containerd")):
        if unidades_ativas(["docker-*.scope"], usuario=False):
            return "tem contêiner rodando"
        cod, out, _ = executar(["docker", "ps", "-q"], timeout=15)
        if cod == 0 and out.strip():
            return "tem contêiner rodando"
    return None


def ac_servicos(ctx, acao):
    """Para o que está ocioso: primeiro os do sistema, que podem esperar a senha do polkit, depois os do usuário."""
    ativos = {usuario: unidades_ativas(lista(ctx.cp, "modo", chave), usuario=usuario)
              for usuario, chave in ((False, "servicos"), (True, "servicos_usuario")) if ctx.usuario_ok or not usuario}
    if not any(ativos.values()):
        ctx.dizer("--", "serviços: nenhum banco, Docker ou Node-RED rodando")
        return None
    conexoes = _conexoes()
    reg = {"paradas": _parar_ociosos(ctx, ativos[False], conexoes, usuario=False),
           "paradas_usuario": _parar_ociosos(ctx, ativos.get(True, []), conexoes, usuario=True)}
    return reg if any(reg.values()) else None


def _parar_ociosos(ctx, ativos, conexoes, usuario):
    """O que foi parado (com os soquetes), para o desfazer religar."""
    parar, mantidos = [], []
    for u in ativos:
        motivo = ocupado(u, conexoes)
        (mantidos.append(f"{u} ({motivo})") if motivo else parar.append(u))
    # o soquete de ativação vai junto, senão o primeiro cliente religa o serviço
    soquetes = unidades_ativas([u[:-len(".service")] + ".socket" for u in parar if u.endswith(".service")], usuario=usuario)
    for m in mantidos:
        ctx.dizer("AVISO", f"mantido: {m}")
    if not parar:
        return []
    if not systemctl("stop", soquetes + parar, usuario=usuario):
        ctx.dizer("AVISO", f"não consegui parar {', '.join(parar)}" + ("" if usuario else " (sem permissão? o polkit pede a senha)"))
        return []
    ctx.dizer("ok", f"serviços parados: {', '.join(parar)}")
    return soquetes + parar


def desf_servicos(ctx, acao, reg):
    tudo = True
    for chave, usuario in (("paradas", False), ("paradas_usuario", True)):
        if reg.get(chave):
            ok = systemctl("start", reg[chave], usuario=usuario)
            ctx.dizer("ok" if ok else "AVISO", f"serviços: {'religados' if ok else 'não consegui religar'} {', '.join(reg[chave])}")
            tudo = tudo and ok
    return tudo


def _kwin_efeitos():
    cod, out, _ = executar(["busctl", "--user", "--json=short", "get-property", *KWIN, "loadedEffects"], timeout=10)
    if cod != 0:
        return None
    try:
        return list(json.loads(out)["data"])
    except (ValueError, KeyError, TypeError):
        return None


def ac_efeitos(ctx, acao):
    carregados = _kwin_efeitos()
    if carregados is None:
        ctx.dizer("AVISO", "efeitos do KWin: o KWin não respondeu no D-Bus")
        return None
    alvo = [e for e in lista(ctx.cp, "modo", "efeitos") if e in carregados]
    feitos = [e for e in alvo if executar(["busctl", "--user", "call", *KWIN, "unloadEffect", "s", e])[0] == 0]
    if not feitos:
        ctx.dizer("--", "efeitos do KWin: nenhum dos pesados estava ligado")
        return None
    ctx.dizer("ok", f"efeitos do KWin desligados: {', '.join(feitos)}")
    return {"descarregados": feitos}


def desf_efeitos(ctx, acao, reg):
    falhas = [e for e in reg.get("descarregados", [])
              if executar(["busctl", "--user", "call", *KWIN, "loadEffect", "s", e])[0] != 0]
    ctx.dizer("ok" if not falhas else "AVISO",
              "efeitos do KWin religados" if not falhas else f"efeitos do KWin: não religuei {', '.join(falhas)}")
    return not falhas


def _kdeglobals_valor(grupo, chave):
    """Lê só o arquivo do usuário (o padrão do sistema em /etc/xdg não conta como 'antes')."""
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(casa(), ".config")
    atual = None
    try:
        with open(os.path.join(cfg, "kdeglobals"), encoding="utf-8") as f:
            for linha in f:
                linha = linha.strip()
                if linha.startswith("["):
                    atual = linha
                elif atual == f"[{grupo}]" and "=" in linha:
                    k, v = linha.split("=", 1)
                    if k.strip().split("[")[0] == chave:
                        return v.strip()
    except OSError:
        pass
    return None


def _kdeglobals_tirar(grupo, chave):
    """Tira a chave do kdeglobals do usuário, mexendo só nas linhas dela."""
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(casa(), ".config")
    caminho = os.path.join(cfg, "kdeglobals")
    try:
        with open(caminho, encoding="utf-8") as f:
            linhas = f.readlines()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    atual, saida = None, []
    for linha in linhas:
        s = linha.strip()
        if s.startswith("["):
            atual = s
        elif atual == f"[{grupo}]" and s.split("=", 1)[0].strip().split("[")[0] == chave:
            continue
        saida.append(linha)
    try:
        with open(caminho + ".tmp", "w", encoding="utf-8") as f:
            f.writelines(saida)
        os.replace(caminho + ".tmp", caminho)
        return True
    except OSError:
        return False


def _kconfig_avisar(arquivo, grupo, chaves):
    """O mesmo sinal do `kwriteconfig6 --notify` (KConfigWatcher): apps abertos releem a chave."""
    args = ["busctl", "--user", "emit", f"/{arquivo}", "org.kde.kconfig.notify", "ConfigChanged", "a{saay}",
            "1", grupo, str(len(chaves))]
    for c in chaves:
        b = c.encode()
        args += [str(len(b)), *map(str, b)]
    return executar(args, timeout=10)[0] == 0


def _kwin_reconfigurar():
    return executar(["busctl", "--user", "call", "org.kde.KWin", "/KWin", "org.kde.KWin", "reconfigure"], timeout=15)[0] == 0


def ac_animacoes(ctx, acao):
    if not tem("kwriteconfig6"):
        ctx.dizer("AVISO", "animações: kwriteconfig6 não encontrado")
        return None
    antes = _kdeglobals_valor("KDE", "AnimationDurationFactor")
    if antes == "0":
        ctx.dizer("--", "animações: já estavam zeradas")
        return None
    if executar(["kwriteconfig6", "--file", "kdeglobals", "--group", "KDE", "--key", "AnimationDurationFactor",
                 "--notify", "0"])[0] != 0:
        ctx.dizer("AVISO", "animações: não consegui gravar no kdeglobals")
        return None
    rec = _kwin_reconfigurar()
    ctx.dizer("ok", "animações zeradas" + ("" if rec else " (o KWin não respondeu; vale nas janelas novas)"))
    return {"antes": antes, "valor": "0"}


def desf_animacoes(ctx, acao, reg):
    atual = _kdeglobals_valor("KDE", "AnimationDurationFactor")
    if atual != reg.get("valor"):
        ctx.dizer("--", "animações: você mudou a velocidade enquanto isso; ficou a sua")
        return True
    if reg.get("antes") is None:
        # não havia a chave no arquivo do usuário: tira a linha. (`kwriteconfig6 --delete` grava
        # "AnimationDurationFactor[$d]", que esconde o padrão do sistema — o 0.5 do gros-theme)
        ok = _kdeglobals_tirar("KDE", "AnimationDurationFactor")
        _kconfig_avisar("kdeglobals", "KDE", ["AnimationDurationFactor"])
    else:
        ok = executar(["kwriteconfig6", "--file", "kdeglobals", "--group", "KDE", "--key", "AnimationDurationFactor",
                       "--notify", reg["antes"]])[0] == 0
    _kwin_reconfigurar()
    ctx.dizer("ok" if ok else "AVISO", "animações de volta" if ok else "animações: não consegui restaurar")
    return ok


class Energia:
    """powerprofilesctl (power-profiles-daemon) ou, sem ele, o mesmo serviço direto pelo D-Bus (tuned-ppd)."""

    def __init__(self):
        self.cli = tem("powerprofilesctl")
        self.dbus = None
        if not self.cli:
            for nome, caminho in PPD:
                if executar(["busctl", "--system", "get-property", nome, caminho, nome, "ActiveProfile"], timeout=10)[0] == 0:
                    self.dbus = (nome, caminho)
                    break

    def disponivel(self):
        return self.cli or self.dbus is not None

    def atual(self):
        if self.cli:
            cod, out, _ = executar(["powerprofilesctl", "get"])
            return out.strip() if cod == 0 else None
        cod, out, _ = executar(["busctl", "--system", "--json=short", "get-property", self.dbus[0], self.dbus[1],
                                self.dbus[0], "ActiveProfile"])
        try:
            return json.loads(out)["data"] if cod == 0 else None
        except (ValueError, KeyError):
            return None

    def perfis(self):
        if self.cli:
            cod, out, _ = executar(["powerprofilesctl", "list"])
            return [l.strip(" *").rstrip(":") for l in out.splitlines()
                    if l.rstrip().endswith(":") and l[:2] in ("* ", "  ") and not l.startswith("    ")] if cod == 0 else []
        cod, out, _ = executar(["busctl", "--system", "--json=short", "get-property", self.dbus[0], self.dbus[1],
                                self.dbus[0], "Profiles"])
        try:
            return [p["Profile"]["data"] for p in json.loads(out)["data"]] if cod == 0 else []
        except (ValueError, KeyError, TypeError):
            return []

    def definir(self, perfil):
        if self.cli:
            return executar(["powerprofilesctl", "set", perfil])[0] == 0
        return executar(["busctl", "--system", "set-property", self.dbus[0], self.dbus[1], self.dbus[0],
                         "ActiveProfile", "s", perfil])[0] == 0


def ac_energia(ctx, acao):
    alvo = ctx.cp.get("modo", "energia", fallback="performance").strip() or "performance"
    en = Energia()
    if not en.disponivel():
        ctx.dizer("AVISO", "perfil de energia: sem power-profiles-daemon/tuned-ppd")
        return None
    antes = en.atual()
    if antes == alvo:
        ctx.dizer("--", f"perfil de energia: já estava em {alvo}")
        return None
    if alvo not in en.perfis():
        ctx.dizer("AVISO", f"perfil de energia: este computador não oferece '{alvo}' (fica {antes or '?'})")
        return None
    if not en.definir(alvo):
        ctx.dizer("AVISO", f"perfil de energia: não consegui trocar para {alvo} (sessão inativa ou sem permissão)")
        return None
    ctx.dizer("ok", f"perfil de energia: {antes} → {alvo}")
    return {"antes": antes, "valor": alvo}


def desf_energia(ctx, acao, reg):
    en = Energia()
    if not en.disponivel():
        ctx.dizer("AVISO", "perfil de energia: sem power-profiles-daemon para voltar")
        return False
    if en.atual() != reg.get("valor"):
        ctx.dizer("--", "perfil de energia: você trocou enquanto isso; ficou o seu")
        return True
    ok = bool(reg.get("antes")) and en.definir(reg["antes"])
    ctx.dizer("ok" if ok else "AVISO", f"perfil de energia: de volta a {reg.get('antes')}" if ok else "perfil de energia: não consegui voltar")
    return ok


def _ambiente_usuario():
    cod, out, _ = executar(["systemctl", "--user", "show-environment"], timeout=10)
    env = {}
    for linha in out.splitlines() if cod == 0 else []:
        if "=" in linha:
            k, v = linha.split("=", 1)
            env[k] = v
    return env


def ac_ambiente(ctx, acao):
    fixas, se_vazias = ctx.gros.ros_variaveis()
    atual = _ambiente_usuario()
    novas = dict(fixas)
    novas.update({k: v for k, v in se_vazias.items() if not atual.get(k)})
    novas["GROS_MODO"] = "ros"
    if executar(["systemctl", "--user", "set-environment", *[f"{k}={v}" for k, v in sorted(novas.items())]])[0] != 0:
        ctx.dizer("AVISO", "variáveis do ROS: o systemd de usuário recusou")
        return None
    # só chega ao que o systemd de usuário inicia (serviços, ativação por D-Bus); app do menu herda o plasmashell
    ctx.dizer("ok", f"variáveis do ROS nos serviços da sessão: domínio {novas.get('ROS_DOMAIN_ID')}, "
                    f"descoberta {novas.get('ROS_AUTOMATIC_DISCOVERY_RANGE')} (no terminal, use o perfil GROS ROS)")
    return {"antes": {k: atual.get(k) for k in novas}, "valor": novas}


def desf_ambiente(ctx, acao, reg):
    atual = _ambiente_usuario()
    tirar, repor = [], []
    for k, v in reg.get("valor", {}).items():
        if atual.get(k) != v:
            continue                       # alguém mudou depois: fica
        antes = reg.get("antes", {}).get(k)
        (tirar.append(k) if antes is None else repor.append(f"{k}={antes}"))
    ok = True
    if tirar:
        ok = executar(["systemctl", "--user", "unset-environment", *tirar])[0] == 0
    if repor:
        ok = executar(["systemctl", "--user", "set-environment", *repor])[0] == 0 and ok
    ctx.dizer("ok" if ok else "AVISO", "variáveis do ROS fora dos serviços da sessão" if ok else "variáveis do ROS: não consegui tirar")
    return ok


APLICAR = {"rotinas": ac_rotinas, "indexador": ac_unidades_usuario, "kdeconnect": ac_unidades_usuario,
           "sincronizacao": ac_unidades_usuario, "servicos": ac_servicos, "efeitos": ac_efeitos,
           "animacoes": ac_animacoes, "energia": ac_energia, "ambiente": ac_ambiente}
DESFAZER = {"rotinas": lambda ctx, acao, reg: True, "indexador": desf_unidades_usuario,
            "kdeconnect": desf_unidades_usuario, "sincronizacao": desf_unidades_usuario, "servicos": desf_servicos,
            "efeitos": desf_efeitos, "animacoes": desf_animacoes, "energia": desf_energia, "ambiente": desf_ambiente}


# ---------------------------------------------------------------- aplicar / desfazer

def desfazer(ctx, estado):
    """Desfaz na ordem inversa. Devolve as entradas que falharam (ficam anotadas para tentar de novo)."""
    outro_boot = estado.get("boot") != id_do_boot()
    falhas = []
    for item in reversed(estado.get("feito", [])):
        acao = item.get("acao")
        if acao not in DESFAZER:
            continue
        if outro_boot and acao in DE_EXECUCAO:
            continue                          # o reinício já desfez
        motivo = ctx.pode(acao)
        if motivo:
            ctx.dizer("AVISO", f"{NOMES_ACAO[acao]}: ficou para depois — {motivo}")
            falhas.append(item)
            continue
        try:
            if not DESFAZER[acao](ctx, acao, item.get("reg") or {}):
                falhas.append(item)
        except Exception as e:  # noqa: BLE001 — uma ação quebrada não impede as outras de voltar
            ctx.dizer("AVISO", f"{NOMES_ACAO[acao]}: erro ao desfazer ({e})")
            falhas.append(item)
    return list(reversed(falhas))


def aplicar(ctx, modo, estado):
    acoes = [a for a in ORDEM if a in lista(ctx.cp, f"modo {modo}", "acoes")]
    for acao in acoes:
        if acao == "rotinas":
            avisar_rotinas_sistema(ctx)
        motivo = ctx.pode(acao)
        if motivo:
            ctx.dizer("--", f"{NOMES_ACAO[acao]}: pulado — {motivo}")
            continue
        try:
            reg = APLICAR[acao](ctx, acao)
        except Exception as e:  # noqa: BLE001
            ctx.dizer("AVISO", f"{NOMES_ACAO[acao]}: erro ({e})")
            continue
        if reg is not None:
            estado["feito"].append({"acao": acao, "reg": reg})
            gravar_estado(estado)                # anotado na hora: se cair no meio, o normal ainda desfaz


def ir_para_normal(ctx, estado):
    falhas = desfazer(ctx, estado) if estado else []
    gravar_marcas("normal")
    if falhas:
        estado["feito"] = falhas
        estado["pendente"] = True
        gravar_estado(estado)
    else:
        apagar_estado()
    return falhas


# ---------------------------------------------------------------- notificação e layout

def notificar(titulo, texto):
    if tem("notify-send"):
        if executar(["notify-send", "--app-name=GROS", "--icon=applications-engineering", titulo, texto], timeout=10)[0] == 0:
            return True
    return executar(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                     "org.freedesktop.Notifications", "Notify", "susssasa{sv}i", "GROS", "0", "applications-engineering",
                     titulo, texto, "0", "0", "5000"], timeout=10)[0] == 0


def rviz_no_tema(origem):
    """Cópia do .rviz com o fundo e a grade do tema em uso (ADR 0028); se não deu, o próprio arquivo."""
    pasta = dir_run_usuario()
    if not pasta:
        return origem
    copia = os.path.join(pasta, "layout.rviz")
    ajudante = os.path.join(os.path.dirname(os.path.realpath(__file__)), "_tema_apps.py")
    return copia if executar([sys.executable, "-I", ajudante, "rviz", origem, copia], timeout=10)[0] == 0 else origem


def abrir_layout(gros):
    """Konsole no perfil ROS com dois painéis + RViz com a tela leve do Nav2 (plano 7.4, item 5). Soltos da sessão."""
    perfis = os.environ.get("GROS_PERFIS") or "/usr/share/gros/ros/perfis"      # o gros instalado apaga a variável
    leve = os.path.join(perfis, "lite", "rviz", "nav2_leve.rviz")
    abertos, terminal = [], None
    for args in (["konsole", "--profile", "GROS-ROS.profile"],
                 [os.path.join(gros.ROS_BIN, "rviz2")] + (["-d", rviz_no_tema(leve)] if os.path.isfile(leve) else [])):
        if tem(args[0]) or os.access(args[0], os.X_OK):
            try:
                p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
                abertos.append(os.path.basename(args[0]))
                terminal = terminal or (p if args[0] == "konsole" else None)
            except OSError:
                pass
    if terminal:
        abertos[0] += " (2 painéis)" if dividir_konsole(terminal) else " (1 painel)"
    return abertos


def dividir_konsole(p, espera=8.0):
    """Abre o segundo painel, lado a lado e no mesmo perfil. Pelo D-Bus porque o --layout do Konsole não aceita perfil:
    os painéis sairiam no perfil padrão, sem o ROS. False se o Konsole não respondeu (fica com um painel só)."""
    def janela(*metodo):
        return executar(["busctl", "--user", "call", f"org.kde.konsole-{p.pid}", "/Windows/1", "org.kde.konsole.Window",
                         *metodo], timeout=3)
    fim = time.monotonic() + espera
    while time.monotonic() < fim:
        rc, texto, _ = janela("viewHierarchy")          # as 1 "(0)[0]": divisor 0 com o painel 0
        painel = re.search(r"\[(\d+)", texto) if rc == 0 else None
        if painel:
            rc, texto, _ = janela("createSplit", "ib", painel.group(1), "true")
            return rc == 0 and "true" in texto
        if p.poll() is not None:                        # entregou o pedido a um Konsole que já estava aberto
            return False
        time.sleep(0.2)
    return False


# ---------------------------------------------------------------- comandos

def resumo(ctx, modo):
    feitos = [t for e, t in ctx.linhas if e == "ok"]
    if modo == "normal":
        return "Tudo voltou como estava." if not ctx.avisos else f"Voltou, com {ctx.avisos} aviso(s): veja `gros mode status`."
    base = f"{len(feitos)} ajuste(s) feitos" + (f", {ctx.avisos} aviso(s)" if ctx.avisos else "")
    return base + ". Meta+R ou `gros mode normal` desfaz."


def trocar(gros, modo, a):
    """modo: ros, dev, normal ou alternar (Meta+R). Tudo que lê ou grava a nota e as marcas acontece dentro da trava."""
    alternar = modo == "alternar"
    try:
        espera = float(os.environ.get("GROS_MODO_ESPERA_S", ESPERA_TRAVA_S))
    except ValueError:
        espera = ESPERA_TRAVA_S
    with trava(0 if alternar else espera) as minha_vez:
        if minha_vez:
            if alternar:
                modo = "normal" if ros_ligado_agora() else "ros"
            return _trocar(gros, modo, a)
    if alternar:
        # esperar a vez e aí alternar desfaria o que a pessoa acabou de pedir: 2 toques seguidos valem 1
        texto = "A troca de modo anterior ainda não terminou. Se houver uma janela de senha aberta, responda nela."
        print(f"gros: {texto}", file=sys.stderr)
        if getattr(a, "notificar", False):
            notificar("Modo ROS: troca em andamento", texto)
    else:
        print(f"gros: a outra troca de modo não terminou em {espera:.0f} s; não mexi em nada.", file=sys.stderr)
    return 1


def _trocar(gros, modo, a):
    estado = ler_estado()
    mesmo_boot = estado is not None and estado.get("boot") == id_do_boot()
    if modo == "normal" and estado is None:      # o caso do login (autostart): nada a desfazer, sai rápido
        gravar_marcas("normal")
        if not getattr(a, "quieto", False):
            print("já está no modo normal.")
        return 0
    ctx = Contexto(gros, quieto=getattr(a, "quieto", False))

    if modo == "normal":
        if not ctx.quieto or not mesmo_boot:
            print(f"{NOME['normal'].capitalize()}: desfazendo o {NOME.get(estado['modo'], estado['modo'])}"
                  + ("" if mesmo_boot else " (que sobrou de antes do reinício)"))
        modo_antes = estado["modo"]
        falhas = ir_para_normal(ctx, estado)
        if getattr(a, "notificar", False):
            notificar(f"{NOME.get(modo_antes, 'Modo ROS')} desligado", resumo(ctx, "normal"))
        if falhas:
            print("gros: parte não voltou; rode `gros mode normal` de novo (o resto está anotado).", file=sys.stderr)
            return 1
        return 0

    if estado is not None and estado["modo"] == modo and mesmo_boot and not estado.get("pendente"):
        gravar_marcas(modo)
        print(f"já está no {NOME[modo]} (desde {estado.get('desde', '?')}).")
        return 0
    herdado = []
    if estado is not None and estado.get("pendente") and mesmo_boot:
        # o normal já rodou e uma parte não voltou (ex.: senha negada para religar o banco). Não adianta insistir
        # para parar de novo em seguida: fica anotada embaixo do modo novo, e o próximo normal desfaz as duas.
        herdado = estado.get("feito", [])
        print("  (parte do modo anterior não tinha voltado; continua anotada e volta no próximo `gros mode normal`)")
    elif estado is not None:                   # outro modo, ou sobra de antes: volta ao normal primeiro
        print(f"Saindo do {NOME.get(estado['modo'], estado['modo'])} antes:")
        if ir_para_normal(ctx, estado):
            print("gros: não consegui desfazer o modo anterior; nada novo foi aplicado.", file=sys.stderr)
            if getattr(a, "notificar", False):
                notificar(f"{NOME[modo]} não ligou", "O modo anterior não voltou por inteiro. Tente de novo ou veja `gros mode status`.")
            return 1
    print(f"{NOME[modo]}:")
    if not ctx.sessao:
        print("  (sem sessão gráfica: as ações do desktop ficam de fora)")
    estado = {"modo": modo, "desde": time.strftime("%d/%m %H:%M"), "boot": id_do_boot(), "uid": ctx.uid, "feito": herdado}
    gravar_estado(estado)
    gravar_marcas(modo)                        # primeiro a marca: rotina nova já não começa
    aplicar(ctx, modo, estado)
    if modo == "ros" and getattr(a, "abrir", False):
        if ctx.sessao:
            abertos = abrir_layout(gros)
            ctx.dizer("ok" if abertos else "AVISO", f"layout: {', '.join(abertos)}" if abertos else "layout: Konsole/RViz não encontrados")
        else:
            ctx.dizer("--", "layout: pulado — sem sessão gráfica")
    print(resumo(ctx, modo))
    if getattr(a, "notificar", False):
        notificar(f"{NOME[modo]} ligado", resumo(ctx, modo))
    return 0


def ros_ligado_agora():
    """Para o Meta+R: Modo ROS ligado NESTE boot. Sobra de antes do reinício e desfazer que ficou pela metade
    (o modo já está normal, falta religar algo) não contam: o Meta+R liga."""
    e = ler_estado() or {}
    return e.get("modo") == "ros" and e.get("boot") == id_do_boot() and not e.get("pendente")


def cmd_status(gros, a):
    estado = ler_estado()
    atual = modo_atual()
    if a.json:
        print(json.dumps({"modo": atual, "estado": estado, "boot_atual": id_do_boot()}, ensure_ascii=False))
        return 0
    if estado is None:
        print(f"modo: {atual}" + ("" if atual == "normal" else " (marcado por outra sessão)"))
        return 0
    sobra = estado.get("boot") != id_do_boot()
    if estado.get("pendente"):
        print(f"modo: {atual} — falta desfazer do {NOME[estado['modo']]} (`gros mode normal` tenta de novo):")
    else:
        print(f"modo: {estado['modo']} desde {estado.get('desde', '?')}"
              + (" — SOBROU de antes do reinício: rode `gros mode normal`" if sobra else ""))
    for item in estado.get("feito", []):
        reg = item.get("reg") or {}
        det = [*(reg.get("paradas") or []), *(reg.get("paradas_usuario") or [])] or reg.get("descarregados") or reg.get("extra") and [reg["extra"]] or \
            ([f"{reg.get('antes') or 'padrão'} → {reg.get('valor')}"] if "antes" in reg and isinstance(reg.get("valor"), str) else [])
        print(f"  {NOMES_ACAO.get(item.get('acao'), item.get('acao'))}" + (f": {', '.join(map(str, det))}" if det else ""))
    return 0


def registrar(sub, gros):
    p = sub.add_parser("mode", help="Modo ROS / dev / normal (plano 7.4)")
    s = p.add_subparsers(dest="modo_cmd", metavar="ros|dev|normal|alternar|status|is-not")
    for modo, ajuda in (("ros", "Modo ROS: tira do caminho o que disputa com a simulação"),
                        ("dev", "modo de desenvolvimento (versão leve)"),
                        ("normal", "desfaz o modo atual")):
        q = s.add_parser(modo, help=ajuda)
        q.add_argument("--notificar", action="store_true", help="avisa por notificação do desktop")
        if modo == "ros":
            q.add_argument("--abrir", action="store_true", help="abre o Konsole do ROS em dois painéis e o RViz leve")
        if modo == "normal":
            q.add_argument("--quieto", action="store_true", help="sem saída quando não há nada a fazer (login)")
        q.set_defaults(f=lambda a, m=modo: sys.exit(trocar(gros, m, a)))
    q = s.add_parser("alternar", aliases=["toggle"], help="liga/desliga o Modo ROS (Meta+R)")
    q.add_argument("--notificar", action="store_true")
    q.set_defaults(f=lambda a: sys.exit(trocar(gros, "alternar", a)))
    q = s.add_parser("status", help="modo atual e o que foi feito")
    q.add_argument("--json", action="store_true")
    q.set_defaults(f=lambda a: sys.exit(cmd_status(gros, a)))
    q = s.add_parser("is-not", help="código 0 se o modo atual não é <modo> (ExecCondition das rotinas)")
    q.add_argument("alvo", choices=MODOS)
    q.set_defaults(f=lambda a: sys.exit(0 if modo_atual() != a.alvo else 1))
    p.set_defaults(f=lambda a: (p.print_help(), sys.exit(2)))
    return ["mode"]
