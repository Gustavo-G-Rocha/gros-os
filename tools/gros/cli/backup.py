"""gros backup — cópia da pasta pessoal para um disco externo ou para a nuvem (plano 8.7; decisões no ADR 0044).

    gros backup                               o mesmo que "gros backup status"
    gros backup configurar disco PASTA        escolhe o disco: uma pasta nele, com ele ligado
    gros backup configurar nuvem [REMOTO:]    escolhe a nuvem: um remoto que você criou com `rclone config`
    gros backup configurar guardar DIAS       por quanto tempo guardar versões antigas (90)
    gros backup configurar depois             nenhum backup
    gros backup agora                         copia agora o que mudou
    gros backup ligar | desligar              uma cópia por dia, sozinho (fora do Modo ROS e da bateria)
    gros backup status [--conferir]           última cópia, tamanho, se está inteira; --conferir relê tudo
    gros backup restaurar                     lista as versões
    gros backup restaurar O_QUE [DIA]         traz de volta um arquivo ou uma pasta; pergunta antes de sobrescrever

O disco é reconhecido pelo UUID e só é usado se já estiver montado: nada aqui formata, particiona ou monta. Senha e
conta de nuvem ficam com o rclone; o GROS não pede, não lê e não guarda. O motor está em _backuplib.py.
"""
import argparse
import configparser
import contextlib
import glob
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.realpath(__file__))
SNAPPER_HOME = "/etc/snapper/configs/home"         # a configuração `home` do snapper (k18), se existir
SNAPSHOTS_HOME = "/home/.snapshots"
POR_UUID = "/dev/disk/by-uuid"
ENERGIA = "/sys/class/power_supply"
TIMER = "gros-backup.timer"

GUARDAR_DIAS = 90
INTERVALO_S = 20 * 3600                            # o timer passa de hora em hora; a cópia é uma por dia
AVISO_DIAS = 3                                     # ligado e sem cópia há mais que isto: avisa
AVISO_DIAS_MANUAL = 14                             # sem o timer, quem copia é o dono: mais folga
CONFERIR_DIAS = 30                                 # o modo sozinho relê tudo uma vez por mês


def _modulo(nome):
    chave = f"gros_cli_{nome}"
    if chave not in sys.modules:
        spec = importlib.util.spec_from_file_location(chave, os.path.join(AQUI, nome + ".py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[chave] = mod
        try:
            spec.loader.exec_module(mod)
        except BaseException:
            del sys.modules[chave]
            raise
    return sys.modules[chave]


def lib():
    return _modulo("_backuplib")


# ---------------------------------------------------------------- pastas, preferências e estado

def casa():
    return os.path.abspath(os.path.expanduser("~"))


def _xdg(variavel, padrao, *partes):
    return os.path.join(os.environ.get(variavel) or os.path.join(casa(), padrao), "gros", *partes)


def arquivo_preferencias():
    return _xdg("XDG_CONFIG_HOME", ".config", "preferencias.conf")


def arquivo_excluir():
    return _xdg("XDG_CONFIG_HOME", ".config", "backup-excluir.txt")


def pasta_estado(criar=True):
    d = _xdg("XDG_STATE_HOME", os.path.join(".local", "state"), "backup")
    if criar:
        os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def pasta_dados():
    if AQUI.startswith("/usr/lib/gros/"):
        return "/usr/share/gros/backup"
    return os.path.join(AQUI, "..", "..", "..", "packages", "gros-core", "raiz", "usr", "share", "gros", "backup")


def ler_config():
    """A seção [backup] do preferencias.conf (contrato com o gros-boas-vindas, ADR 0015)."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(arquivo_preferencias(), encoding="utf-8")
    except configparser.Error as e:
        raise lib().Problema(f"não entendi {arquivo_preferencias()}: {e}") from e
    return dict(cp["backup"]) if cp.has_section("backup") else {}


def gravar_config(valores):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(arquivo_preferencias(), encoding="utf-8")
    if not cp.has_section("backup"):
        cp.add_section("backup")
    for k, v in valores.items():
        cp["backup"][k] = str(v)
    os.makedirs(os.path.dirname(arquivo_preferencias()), exist_ok=True)
    tmp = arquivo_preferencias() + ".novo"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("# Escolhas do assistente de boas-vindas e do gros backup. Pode editar à mão.\n")
        cp.write(f)
    os.replace(tmp, arquivo_preferencias())


def ler_estado():
    try:
        with open(os.path.join(pasta_estado(criar=False), "estado.json"), encoding="utf-8") as f:
            e = json.load(f)
        return e if isinstance(e, dict) else {}
    except (OSError, ValueError):
        return {}


def estado_de(cfg):
    """O estado do destino configurado. Trocou de disco ou de remoto: o que se sabia era do antigo, começa do zero."""
    alvo = f"{cfg.get('uuid')}:{cfg.get('pasta')}" if cfg.get("modo") == "disco" else cfg.get("remoto", "")
    est = ler_estado()
    return est if est.get("alvo") == alvo else {"alvo": alvo, "desde": time.time(), "avisado_em": est.get("avisado_em", 0)}


def gravar_estado(e):
    arq = os.path.join(pasta_estado(), "estado.json")
    with open(arq + ".novo", "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=True, indent=1)
    os.replace(arq + ".novo", arq)


@contextlib.contextmanager
def trava():
    import fcntl
    with open(os.path.join(pasta_estado(), "trava"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise lib().Problema("já há uma cópia ou restauração em andamento.") from None
        yield


# ---------------------------------------------------------------- disco: do UUID para a pasta

def montagens():
    try:
        r = subprocess.run(["findmnt", "-J", "-l", "-o", "TARGET,SOURCE,FSTYPE,UUID,LABEL,FSROOT,OPTIONS"],
                           capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout).get("filesystems", []) if r.stdout.strip() else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def montagem_de(pasta, lista):
    pasta = os.path.realpath(pasta)
    dentro = [m for m in lista if pasta == m["target"] or pasta.startswith(m["target"].rstrip("/") + "/")]
    return max(dentro, key=lambda m: len(m["target"]), default=None)      # empate: vale a montagem de cima (a última)


def discos_fisicos(fonte):
    fonte = (fonte or "").partition("[")[0]                               # btrfs: /dev/sda2[/@home]
    try:
        r = subprocess.run(["lsblk", "-nslo", "NAME,TYPE", fonte], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {x.split()[0] for x in r.stdout.splitlines() if x.split()[1:] == ["disk"]}


def vincular_disco(pasta):
    """Acha o disco em que a pasta está e devolve (o que guardar na configuração, avisos)."""
    L = lib()
    pasta = os.path.abspath(os.path.expanduser(pasta))
    if not os.path.isdir(pasta):
        raise L.Problema(f"a pasta {pasta} não existe. Ligue o disco, abra-o no Dolphin e escolha uma pasta dele.")
    lista = montagens()
    m, mh = montagem_de(pasta, lista), montagem_de(casa(), lista)
    if not m or m["target"] == "/" or (mh and (m["target"] == mh["target"] or (m.get("uuid") and m["uuid"] == mh.get("uuid")))):
        raise L.Problema(f"{pasta} está no mesmo disco da sua pasta pessoal: se ele quebrar, a cópia vai junto. "
                         "Escolha uma pasta num disco externo.")
    if not m.get("uuid"):
        raise L.Problema(f"{pasta} não está num disco que dê para reconhecer depois (sem UUID; pasta de rede?).")
    if "ro" in (m.get("options") or "").split(","):
        raise L.Problema("esse disco está montado só para leitura.")
    avisos = []
    if mh and discos_fisicos(m["source"]) & discos_fisicos(mh["source"]):
        avisos.append("é outra partição do mesmo disco físico: protege de erro seu, não de disco quebrado.")
    if m["fstype"] in L.FS_WINDOWS:
        avisos.append(f"o disco está formatado para o Windows ({m['fstype']}): funciona, e o GROS guarda permissões e nomes "
                      "especiais no índice." + (" Arquivo de mais de 4 GB não cabe em FAT32." if m["fstype"] in L.FS_FAT else ""))
    avisos.append("a cópia não é cifrada: quem pegar o disco lê tudo, inclusive chaves e senhas guardadas.")
    return {"modo": "disco", "destino": pasta, "vinculo": pasta, "uuid": m["uuid"], "raiz": m.get("fsroot") or "/",
            "pasta": os.path.relpath(os.path.realpath(pasta), m["target"]), "rotulo": m.get("label") or "sem nome"}, avisos


def base_da_copia(pasta):
    """Onde fica a cópia desta máquina dentro da pasta escolhida. Apontar direto para a cópia de outra máquina
    (…/gros-backup/usuario@maquina) também vale: é assim que se restaura depois de reinstalar."""
    if re.search(r"(^|[/:])gros-backup/[^/]+@[^/]+$", pasta):
        return pasta
    quem = f"{os.path.basename(casa())}@{os.uname().nodename if hasattr(os, 'uname') else 'maquina'}"
    return f"{pasta.rstrip('/')}{'' if pasta.endswith(':') else '/'}gros-backup/{quem}"


def abrir_disco(cfg):
    L = lib()
    nome = f'"{cfg.get("rotulo", "?")}"'
    achados = [m for m in montagens() if m.get("uuid") == cfg["uuid"] and (m.get("fsroot") or "/") == cfg.get("raiz", "/")]
    if not achados:
        if os.path.exists(os.path.join(POR_UUID, cfg["uuid"])):
            raise L.DestinoAusente(f"o disco de backup {nome} está ligado, mas não montado: clique nele no Dolphin.")
        raise L.DestinoAusente(f"o disco de backup {nome} não está ligado.")
    m = achados[0]
    if "ro" in (m.get("options") or "").split(","):
        raise L.Problema(f"o disco de backup {nome} está montado só para leitura. Ele pode estar com defeito ou ter sido "
                         "retirado sem ejetar no Windows.")
    pasta = os.path.normpath(os.path.join(m["target"], cfg.get("pasta", ".")))
    return L.Disco(base_da_copia(pasta), m["fstype"])


# ---------------------------------------------------------------- nuvem

def remotos():
    try:
        r = subprocess.run(["rclone", "--ask-password=false", "listremotes"], capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise lib().Problema("o rclone não está instalado. Para instalar: gros install files") from None
    except subprocess.TimeoutExpired:
        raise lib().Problema("o rclone não respondeu.") from None
    if r.returncode != 0:
        raise lib().Problema("o rclone não abriu a configuração dele (ela tem senha?). O GROS não pede essa senha.")
    return [x.strip() for x in r.stdout.splitlines() if x.strip().endswith(":")]


def abrir_nuvem(cfg):
    L = lib()
    base = base_da_copia(cfg["remoto"])
    cache = _xdg("XDG_CACHE_HOME", ".cache", "backup", hashlib.sha256(base.encode()).hexdigest()[:16])
    return L.Nuvem(base, cache)


def abrir_destino(cfg):
    """O destino configurado. Disco escolhido no assistente e ainda não reconhecido é reconhecido aqui."""
    L = lib()
    modo = cfg.get("modo", "depois")
    if modo == "disco" and cfg.get("destino"):
        if not cfg.get("uuid") or cfg.get("vinculo") != cfg["destino"]:
            achado, _ = vincular_disco(cfg["destino"])
            gravar_config(achado)
            cfg.update(achado)
        return abrir_disco(cfg)
    if modo == "nuvem" and cfg.get("remoto"):
        return abrir_nuvem(cfg)
    if modo == "nuvem":
        raise L.Problema("falta dizer qual remoto da nuvem usar: gros backup configurar nuvem")
    raise L.Problema("nenhum backup configurado. Veja: gros backup configurar")


def dias_guardados(cfg):
    try:
        return max(1, int(cfg.get("guardar_dias", GUARDAR_DIAS)))
    except ValueError:
        return GUARDAR_DIAS


# ---------------------------------------------------------------- o que copiar

def regras(modo):
    """Exclusões do pacote + as do usuário. Sem as listas não há cópia: na nuvem, iria segredo."""
    L = lib()

    def linhas(arq):
        with open(arq, encoding="utf-8") as f:
            return [x.strip() for x in f]
    try:
        gerais = linhas(os.path.join(pasta_dados(), "excluir.txt"))
        segredos = linhas(os.path.join(pasta_dados(), "excluir-nuvem.txt")) if modo == "nuvem" else []
    except OSError as e:
        raise L.Problema(f"faltam as listas do que não copiar ({e.filename}). Reinstale o gros-core.") from e
    try:
        minhas = linhas(arquivo_excluir())
    except FileNotFoundError:
        minhas = []
    except (OSError, UnicodeDecodeError) as e:
        raise L.Problema(f"não consigo ler {arquivo_excluir()}: {e}") from e
    cancelar = {x[1:].strip() for x in minhas if x.startswith("!")}
    comuns = L.Regras([x for x in gerais if x not in cancelar] + [x for x in minhas if not x.startswith("!")])
    if modo != "nuvem":
        return comuns
    return _Duas(comuns, L.Regras(segredos, sem_caixa=True))


class _Duas:
    def __init__(self, *listas):
        self.listas = listas

    def fora(self, *a):
        return any(r.fora(*a) for r in self.listas)

    def fora_pelo_conteudo(self, *a):
        return any(r.fora_pelo_conteudo(*a) for r in self.listas)


def origem_da_copia():
    """(pasta a ler, "snapshot" | "viva"). Um snapshot do /home não muda no meio da cópia (banco, perfil de navegador)."""
    aqui = casa()
    if os.path.exists(SNAPPER_HOME) and aqui.startswith("/home/"):
        try:
            r = subprocess.run(["snapper", "-c", "home", "create", "--type", "single", "--cleanup-algorithm", "number",
                                "--description", "gros backup", "--print-number"],
                               capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            n = r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            n = ""
        if n.isdigit():
            pasta = os.path.join(SNAPSHOTS_HOME, n, "snapshot", os.path.relpath(aqui, "/home"))
            if os.access(pasta, os.R_OK | os.X_OK):
                return pasta, "snapshot"
    return aqui, "viva"


def na_bateria():
    """True só se há adaptador de tomada e nenhum está ligado (computador de mesa não tem nenhum)."""
    tomadas = []
    for d in glob.glob(os.path.join(ENERGIA, "*")):
        try:
            with open(os.path.join(d, "type")) as f:
                if f.read().strip() != "Mains":
                    continue
            with open(os.path.join(d, "online")) as f:
                tomadas.append(f.read().strip() == "1")
        except OSError:
            continue
    return bool(tomadas) and not any(tomadas)


def vigia(sozinho):
    """Função chamada o tempo todo durante a cópia. No modo sozinho, para se o Modo ROS ligou ou a tomada saiu."""
    if not sozinho:
        return lambda: None
    prox = [time.monotonic() + 15]

    def parar():
        if time.monotonic() < prox[0]:
            return
        prox[0] = time.monotonic() + 15
        if _modulo("mode").modo_atual() == "ros":
            raise lib().Interrompida("o Modo ROS ligou")
        if na_bateria():
            raise lib().Interrompida("saiu da tomada")
    return parar


# ---------------------------------------------------------------- textos

def dias_desde(quando, agora=None):
    return ((time.time() if agora is None else agora) - quando) / 86400


def ha_quanto(quando):
    d = int(dias_desde(quando))
    data = time.strftime("%d/%m/%Y %H:%M", time.localtime(quando))
    return data + (" (menos de um dia)" if d < 1 else f" (há {d} dia{'s' if d > 1 else ''})")


def data_do_id(ident):
    return f"{ident[8:10]}/{ident[5:7]}/{ident[:4]} {ident[11:13]}:{ident[13:15]}"


def nome_do_destino(cfg):
    if cfg.get("modo") == "disco":
        return f"disco externo \"{cfg.get('rotulo', '?')}\"" if cfg.get("uuid") else f"disco externo ({cfg.get('destino') or 'sem pasta'})"
    return f"nuvem ({cfg.get('remoto') or 'sem remoto'})"


def listar_falhas(falhas, limite=10):
    for p in sorted(falhas)[:limite]:
        print(f"  {_imprimivel(p)}: {falhas[p]}")
    if len(falhas) > limite:
        print(f"  … e mais {len(falhas) - limite}")


def _imprimivel(p):
    return "".join(c if c.isprintable() else "?" for c in p)


def progresso(total=None):
    """Mostra o andamento num terminal; fora dele, nada."""
    if not sys.stderr.isatty():
        return lambda n: None
    soma, prox = [0], [time.monotonic() + 2]

    def andou(n):
        soma[0] += n
        if time.monotonic() >= prox[0]:
            prox[0] = time.monotonic() + 2
            print(f"\r  {lib().humano(soma[0])} ", end="", file=sys.stderr, flush=True)
    return andou


# ---------------------------------------------------------------- ações

def fazer_copia(cfg, sozinho=False):
    """Copia e atualiza o estado. Devolve o resultado do motor."""
    L, parar = lib(), vigia(sozinho)
    destino = abrir_destino(cfg)
    est = estado_de(cfg)
    exclui = regras(cfg["modo"])
    leia = ""
    with contextlib.suppress(OSError), open(os.path.join(pasta_dados(), "LEIA-ME.txt"), encoding="utf-8") as f:
        leia = f.read()
    pular = {m["target"] for m in montagens()}
    origem, tipo = origem_da_copia()
    if tipo == "viva" and not sozinho:
        print("copiando da pasta em uso: para uma cópia fiel, feche navegador, máquinas virtuais e bancos de dados.")

    def sumico(sumiram, total):
        if sozinho or not sys.stdin.isatty():
            return False
        return perguntar(f"{sumiram} dos {total} arquivos da última cópia não existem mais na sua pasta. As versões antigas "
                         "ficam guardadas. Continuar? Digite SIM: ") == "SIM"
    r = L.copiar(destino, origem, exclui, dias=dias_guardados(cfg), refazer=set(est.get("refazer", [])), pular=pular,
                 cabecalho={"origem": tipo}, leia_me=leia, tmp=pasta_estado(), confirma_sumico=sumico, parar=parar,
                 andou=progresso(), dizer=(lambda t: None) if sozinho else print)
    ids = destino.indices()
    est.update(ultima_ok=time.time(), versao=r["id"], arquivos=r["arquivos"], bytes=r["bytes"], ocupa=destino.tamanho(),
               livre=destino.livre(), versoes=len(ids), primeira=ids[0] if ids else None, origem=tipo, erro="",
               refazer=[], falhas=dict(sorted(r["falhas"].items())[:50]),
               n_falhas=len(r["falhas"]))
    if r["estragados"]:
        est["conferida"] = {"quando": time.time(), "conferidos": 0, "problemas": len(r["estragados"]),
                            "exemplos": [f"índice da versão {i} estragado" for i in r["estragados"][:5]]}
    gravar_estado(est)
    return r


def conferir_tudo(cfg, sozinho=False):
    L = lib()
    destino = abrir_destino(cfg)
    r = L.conferir(destino, vigia(sozinho), progresso())
    est = estado_de(cfg)
    est["conferida"] = {"quando": time.time(), "conferidos": r["conferidos"], "so_tamanho": r["so_tamanho"],
                        "problemas": len(r["problemas"]),
                        "exemplos": [f"{_imprimivel(p) or 'índice'} (versão de {data_do_id(i)}): {m}" for i, p, m in r["problemas"][:5]]}
    est["refazer"] = r["refazer"][:10000]
    gravar_estado(est)
    return r


def avisar(texto):
    """Notificação do desktop, no máximo uma por dia."""
    est = ler_estado()
    if dias_desde(est.get("avisado_em", 0)) < 1:
        return False
    est["avisado_em"] = time.time()
    gravar_estado(est)
    print(f"gros backup: {texto}", file=sys.stderr)
    return _modulo("mode").notificar("Backup do GROS", texto)


def cmd_agora(a):
    L, cfg = lib(), ler_config()
    if not a.sozinho:
        with trava():
            r = fazer_copia(cfg)
        if r["nova"]:
            print(f"pronto: versão de {data_do_id(r['id'])} · {r['copiados']} arquivos copiados "
                  f"({L.humano(r['copiados_bytes'])}), {r['tirados']} tirados · ao todo {r['arquivos']} arquivos, {L.humano(r['bytes'])}")
        else:
            print(f"nada mudou desde a versão de {data_do_id(r['id'])}.")
        if r["falhas"]:
            print(f"{len(r['falhas'])} não foram copiados:")
            listar_falhas(r["falhas"])
        return 0
    return copia_sozinha(cfg)


def copia_sozinha(cfg):
    """O que o timer roda. Silencioso quando não há o que fazer; disco ausente só vira aviso depois de dias."""
    L, est = lib(), estado_de(cfg)
    if cfg.get("modo", "depois") not in ("disco", "nuvem"):
        return 0
    if 0 <= time.time() - est.get("ultima_ok", 0) < INTERVALO_S:
        return 0
    gravar_estado(est)                                 # nunca copiou: os dias sem cópia contam do "desde" gravado agora
    try:
        with trava():
            r = fazer_copia(cfg, sozinho=True)
            print(f"cópia feita: versão {r['id']}, {r['copiados']} arquivos, {len(r['falhas'])} falhas")
            if dias_desde((ler_estado().get("conferida") or {}).get("quando", 0)) >= CONFERIR_DIAS:
                c = conferir_tudo(cfg, sozinho=True)
                if c["problemas"]:
                    avisar(f"{len(c['problemas'])} arquivos da cópia estão estragados. O disco pode estar com defeito: gros backup status")
        return 0
    except L.Interrompida as e:
        print(f"parei no meio: {e}. A próxima cópia continua daqui.")
        return 0
    except L.DestinoAusente as e:
        print(e)
        d = int(dias_desde(est.get("ultima_ok") or est["desde"]))
        if d >= AVISO_DIAS:
            avisar((f"Faz {d} dias sem cópia dos seus arquivos: " if est.get("ultima_ok") else "Seus arquivos ainda não têm cópia: ") + str(e))
        return 0
    except L.Problema as e:
        est = ler_estado()
        est["erro"] = str(e)
        gravar_estado(est)
        avisar(f"A cópia dos seus arquivos falhou: {e}")
        return 1


def cmd_configurar(a):
    L = lib()
    que, resto = (a.o_que or ["ver"])[0], (a.o_que or [""])[1:]
    if que == "disco" and len(resto) == 1:
        try:
            valores, avisos = vincular_disco(resto[0])
        except L.Problema:
            cfg = ler_config()                         # o disco de sempre, hoje desligado: a escolha já vale
            if cfg.get("uuid") and cfg.get("vinculo") == os.path.abspath(os.path.expanduser(resto[0])) and not os.path.isdir(cfg["vinculo"]):
                gravar_config({"modo": "disco", "destino": cfg["vinculo"]})
                print(f"backup: {nome_do_destino({**cfg, 'modo': 'disco'})}. Ele não está ligado agora.")
                return 0
            raise
        gravar_config(valores)
        print(f"backup: {nome_do_destino(valores)}, pasta {valores['destino']}")
        for x in avisos:
            print(f"  atenção: {x}")
        outras = sorted(x for x in glob.glob(os.path.join(glob.escape(valores["destino"]), "gros-backup", "*@*"))
                        if x != base_da_copia(valores["destino"]))
        for x in outras:
            print(f"  há a cópia de outra máquina ou usuário em {x}; para usá-la: gros backup configurar disco {shlex.quote(x)}")
    elif que == "nuvem" and len(resto) <= 1:
        tem = remotos()
        if not resto:
            print("Remotos do rclone: " + (", ".join(tem) or "nenhum. Crie um no terminal, com a sua conta: rclone config"))
            if tem:
                print(f"Para usar: gros backup configurar nuvem {tem[0]}")
            return 0
        nome, doispontos, pasta = resto[0].partition(":")
        if not doispontos or nome + ":" not in tem:
            raise L.Problema(f"não há remoto \"{nome}:\" no rclone. Os que existem: {', '.join(tem) or 'nenhum (rclone config)'}")
        gravar_config({"modo": "nuvem", "destino": "", "remoto": f"{nome}:{pasta.rstrip('/')}"})
        print(f"backup: nuvem, em {base_da_copia(f'{nome}:' + pasta.rstrip('/'))}")
        print("  chaves, senhas, perfis de navegador, .env e credenciais não vão para a nuvem "
              f"(lista em {os.path.normpath(os.path.join(pasta_dados(), 'excluir-nuvem.txt'))}).")
        print("  o resto vai sem cifra do GROS; para cifrar, crie no rclone um remoto do tipo crypt e use-o aqui.")
    elif que == "guardar" and len(resto) == 1 and resto[0].isdigit() and int(resto[0]) >= 1:
        gravar_config({"guardar_dias": int(resto[0])})
        print(f"versões antigas ficam guardadas por {int(resto[0])} dias.")
        return 0
    elif que == "depois" and not resto:
        gravar_config({"modo": "depois"})
        print("nenhum backup. O que já foi copiado continua no destino.")
        return 0
    else:
        cfg = ler_config()
        print("backup: " + (nome_do_destino(cfg) if cfg.get("modo") in ("disco", "nuvem") else "nenhum")
              + f" · versões guardadas por {dias_guardados(cfg)} dias")
        print("  gros backup configurar disco PASTA       uma pasta no disco externo, com ele ligado\n"
              "  gros backup configurar nuvem [REMOTO:]   um remoto criado com `rclone config`\n"
              "  gros backup configurar guardar DIAS      por quanto tempo guardar versões antigas\n"
              "  gros backup configurar depois            nenhum backup\n"
              f"  o que fica de fora: {os.path.normpath(os.path.join(pasta_dados(), 'excluir.txt'))} e o seu {arquivo_excluir()}")
        return 0 if que == "ver" else 2
    gravar_estado(estado_de(ler_config()))
    print("Copiar agora: gros backup agora · Copiar sozinho, uma vez por dia: gros backup ligar")
    return 0


def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))


def timer_ligado():
    return _systemctl("is-enabled", TIMER).stdout.strip() == "enabled"


def cmd_ligar(_a):
    L, cfg = lib(), ler_config()
    try:
        abrir_destino(cfg)
    except L.DestinoAusente:
        pass                                           # disco conhecido e desligado: o timer espera por ele
    r = _systemctl("enable", "--now", TIMER)
    if r.returncode != 0:
        raise L.Problema(f"não consegui ligar a cópia diária: {r.stderr.strip() or 'systemctl falhou'}")
    print(f"ligado: uma cópia por dia para {nome_do_destino(cfg)}, fora do Modo ROS e da bateria.")
    return 0


def cmd_desligar(_a):
    r = _systemctl("disable", "--now", TIMER)
    if r.returncode != 0:
        raise lib().Problema(f"não consegui desligar: {r.stderr.strip() or 'systemctl falhou'}")
    print("desligado: agora só copia com `gros backup agora`. As cópias feitas continuam no destino.")
    return 0


def frase_inteira(conf):
    if not conf:
        return "ainda não conferida (gros backup status --conferir)"
    quando = time.strftime("%d/%m/%Y", time.localtime(conf["quando"]))
    if conf["problemas"]:
        return f"NÃO: {conf['problemas']} problema(s) em {quando}"
    so = conf.get("so_tamanho", 0)
    return f"sim, {conf['conferidos']} arquivos relidos em {quando}" + (f" ({so} só pelo tamanho)" if so else "")


def cmd_status(a):
    L, cfg = lib(), ler_config()
    conferiu = None
    if a.conferir:
        with trava():
            conferiu = conferir_tudo(cfg)
    est, ligado = estado_de(cfg), timer_ligado()
    configurado = cfg.get("modo") in ("disco", "nuvem")
    if a.json:
        print(json.dumps({"modo": cfg.get("modo", "depois"), "sozinho": ligado, **est}, ensure_ascii=False))
        return 1 if conferiu and conferiu["problemas"] else 0
    if not configurado:
        print("backup: nenhum. Os snapshots protegem o sistema, não os seus arquivos.\n  Para configurar: gros backup configurar")
        return 0
    situacao = ""
    if cfg["modo"] == "disco" and cfg.get("uuid") and cfg.get("vinculo") == cfg.get("destino"):
        try:
            abrir_disco(cfg)
            situacao = " · ligado"
        except L.Problema as e:
            situacao = f" · {e}"
    print(f"backup: {nome_do_destino(cfg)}{situacao}")
    print("sozinho: " + ("ligado, uma cópia por dia" if ligado else "desligado (gros backup ligar)"))
    if not est.get("ultima_ok"):
        print("última cópia: nenhuma ainda (gros backup agora)")
    else:
        print(f"última cópia: {ha_quanto(est['ultima_ok'])} · {est['arquivos']} arquivos, {L.humano(est['bytes'])}")
        print(f"ocupa: {L.humano(est['ocupa'])} em {est['versoes']} versão(ões) desde {data_do_id(est['primeira'])}"
              + (f" · livre no destino: {L.humano(est['livre'])}" if est.get("livre") is not None else ""))
        print(f"inteira: {frase_inteira(est.get('conferida'))}")
        for x in (est.get("conferida") or {}).get("exemplos", []):
            print(f"  {x}")
        if est.get("refazer"):
            print("  a próxima cópia refaz os que ainda existem na sua pasta.")
        if est.get("n_falhas"):
            print(f"não copiados na última vez: {est['n_falhas']}")
            listar_falhas(est.get("falhas", {}))
    if est.get("erro"):
        print(f"último erro: {est['erro']}")
    return 1 if conferiu and conferiu["problemas"] else 0


# ---------------------------------------------------------------- restaurar

def perguntar(texto):
    try:
        return input(texto).strip()
    except EOFError:
        return ""


def escolher_versao(ids, dia):
    """A última versão até o dia (ou até a hora) pedido: 2026-12-20, "2026-12-20 14:30" ou o nome da versão."""
    digitos = re.sub(r"\D", "", dia)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}([ _T]\d{2}[:h]?(\d{2}([:]?\d{2})?)?)?", dia) or len(digitos) % 2:
        raise lib().Problema(f"não entendi o dia \"{dia}\". Exemplos: 2026-12-20 ou 2026-12-20_1430")
    ate = [i for i in ids if re.sub(r"\D", "", i)[:len(digitos)] <= digitos]
    if not ate:
        raise lib().Problema(f"não há versão até {dia}. A mais antiga é de {data_do_id(ids[0])}.")
    return ate[-1]


def candidatos(o_que):
    """Caminhos relativos à pasta pessoal que o pedido pode querer dizer (daqui, e depois a partir da pasta pessoal)."""
    aqui, out = casa(), []
    for abs_ in (os.path.abspath(os.path.expanduser(o_que)), os.path.normpath(os.path.join(aqui, os.path.expanduser(o_que)))):
        if abs_ == aqui:
            out.append("")
        elif abs_.startswith(aqui.rstrip(os.sep) + os.sep):
            out.append(os.path.relpath(abs_, aqui).replace(os.sep, "/"))
    if not out:
        raise lib().Problema(f"{o_que} está fora da sua pasta pessoal; a cópia só tem o que está nela.")
    return list(dict.fromkeys(out))


def nome_ao_lado(alvo, ident, eh_pasta):
    """~/projetos/robo -> "~/projetos/robo (cópia de 2026-12-20 1430)", sem pisar em nada."""
    marca = f"(cópia de {ident[:10]} {ident[11:15]})"
    if not alvo:
        base, ext = os.path.join(casa(), "Pasta pessoal " + marca), ""
    elif eh_pasta:
        base, ext = f"{os.path.join(casa(), alvo)} {marca}", ""
    else:
        raiz, ext = os.path.splitext(os.path.join(casa(), alvo))
        base = f"{raiz} {marca}"
    n, final = 2, base + ext
    while os.path.lexists(final):
        final, n = f"{base} {n}{ext}", n + 1
    return final


def cmd_restaurar(a):
    L, cfg = lib(), ler_config()
    if len(a.pedido) > 2:
        raise L.Problema("uso: gros backup restaurar O_QUE [DIA]. Nome com espaço vai entre aspas.")
    destino = abrir_destino(cfg)
    ids = destino.indices()
    if not ids:
        raise L.Problema("ainda não há nenhuma cópia nesse destino.")
    if not a.pedido:
        for i in ids:
            try:
                cab, _ = L.ler_indice(destino.abrir_indice(i), so_cabecalho=True)
                print(f"{i}   {cab.get('arquivos', '?')} arquivos, {L.humano(cab.get('bytes', 0))}")
            except L.DestinoAusente:
                raise
            except L.Problema as e:
                print(f"{i}   {e}")
        print("Para trazer de volta: gros backup restaurar O_QUE [DIA]     ex.: gros backup restaurar ~/Documentos " + ids[-1][:10])
        return 0
    with trava():
        return _restaurar(L, destino, ids, a)


def _restaurar(L, destino, ids, a):
    cands = candidatos(a.pedido[0])
    # sem dia, a versão mais nova que tenha o arquivo: quem restaura quase sempre acabou de apagar
    procurar = [escolher_versao(ids, a.pedido[1])] if len(a.pedido) == 2 else list(reversed(ids))
    achado = None
    for ident in procurar:
        try:
            _, entradas = L.ler_indice(destino.abrir_indice(ident))
        except L.DestinoAusente:
            raise
        except L.Problema as e:
            if len(a.pedido) == 2:
                raise
            print(f"pulei a versão de {data_do_id(ident)}: {e}", file=sys.stderr)
            continue
        alvo = next((c for c in cands if not c or c in entradas), None)
        if alvo is not None:
            achado = ident, alvo, L.recorte(entradas, alvo)
            break
    if not achado:
        raise L.Problema(f"{a.pedido[0]} não está " + (f"na versão de {data_do_id(procurar[0])}." if len(a.pedido) == 2 else "em nenhuma versão."))
    ident, alvo, pedido = achado
    raiz = casa()
    arquivos = sum(e["t"] == "f" for e in pedido.values())
    print(f"versão de {data_do_id(ident)}: {arquivos} arquivo(s), {L.humano(sum(e.get('n', 0) for e in pedido.values()))}")
    ao_lado = a.ao_lado
    batem = [] if ao_lado else L.conflitos(pedido, raiz)
    if batem:
        print(f"{len(batem)} já existe(m) hoje com outro conteúdo:")
        for p in batem[:5]:
            print(f"  {_imprimivel(p)}")
        if len(batem) > 5:
            print(f"  … e mais {len(batem) - 5}")
        if not sys.stdin.isatty():
            raise L.Problema("não sobrescrevo sem perguntar. Use --ao-lado para pôr a cópia numa pasta ao lado, ou rode num terminal.")
        r = perguntar("[l] pôr a cópia ao lado (recomendado)  [s] sobrescrever  [Enter] cancelar: ").lower()
        if r == "l":
            ao_lado = True
        elif r != "s":
            print("cancelado: nada foi mudado.")
            return 1
    if ao_lado:
        eh_pasta = not alvo or pedido[alvo]["t"] == "d"
        final = nome_ao_lado(alvo, ident, eh_pasta)
        corte = len(alvo) + 1 if alvo else 0
        novo = {}
        for p, e in pedido.items():                    # tira o caminho até o alvo; o nome guardado continua o de antes
            e = {**e, "g": L.guardado(p, e)}
            if p == alvo:
                if not eh_pasta:
                    novo[os.path.basename(final)] = e
            else:
                novo[p[corte:]] = e
        pedido = novo
        raiz = final if eh_pasta else os.path.dirname(final)
        os.makedirs(raiz, exist_ok=True)
        if eh_pasta:
            os.chmod(raiz, 0o700)
    feitos, falhas = L.restaurar(destino, ident, pedido, raiz, tmp=pasta_estado(), andou=progresso())
    onde = (final if ao_lado else os.path.join(casa(), alvo)).rstrip("/")
    print(f"restaurado: {feitos} em {onde}")
    if falhas:
        print(f"{len(falhas)} não voltaram:")
        listar_falhas(falhas)
        return 1
    return 0


# ---------------------------------------------------------------- doctor

def checagem_backup():
    """Linha do `gros doctor`: só configuração e estado, nunca acorda o disco nem a rede."""
    cfg = ler_config()
    est = estado_de(cfg)
    if cfg.get("modo") not in ("disco", "nuvem"):
        yield "info", "backup", "nenhum: seus arquivos não têm cópia (gros backup configurar)"
        return
    if not est.get("ultima_ok"):
        yield "aviso", "backup", f"{nome_do_destino(cfg)}: nenhuma cópia ainda (gros backup agora)"
        return
    dias, limite = int(dias_desde(est["ultima_ok"])), AVISO_DIAS if timer_ligado() else AVISO_DIAS_MANUAL
    problemas = (est.get("conferida") or {}).get("problemas", 0)
    texto = f"{nome_do_destino(cfg)}, última cópia {ha_quanto(est['ultima_ok'])}"
    if problemas:
        yield "aviso", "backup", f"{texto} · {problemas} arquivo(s) da cópia com problema (gros backup status)"
    elif dias >= limite:
        yield "aviso", "backup", texto + (f" · {est['erro']}" if est.get("erro") else " · ligue o disco ou rode: gros backup agora")
    elif est.get("n_falhas"):
        yield "aviso", "backup", f"{texto} · {est['n_falhas']} arquivo(s) não copiados (gros backup status)"
    else:
        yield "ok", "backup", texto


# ---------------------------------------------------------------- registro

def registrar(sub, gros):
    p = sub.add_parser("backup", help="cópia da pasta pessoal para disco externo ou nuvem",
                       description=__doc__.split("\n\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="backup_cmd", metavar="configurar|agora|ligar|desligar|status|restaurar")

    def acao(nome, func, ajuda):
        q = s.add_parser(nome, help=ajuda)

        def rodar(a):
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                gros.erro("rode o gros backup como o seu usuário, sem sudo: a pasta pessoal do root não é a sua.")
            try:
                sys.exit(func(a))
            except lib().Problema as e:
                gros.erro(str(e))
            except KeyboardInterrupt:
                gros.erro("interrompido. O que já foi copiado vale; a próxima cópia continua daqui.", 130)
        q.set_defaults(f=rodar)
        return q
    q = acao("configurar", cmd_configurar, "escolhe o disco ou a nuvem")
    q.add_argument("o_que", nargs="*", metavar="disco PASTA | nuvem REMOTO: | guardar DIAS | depois")
    q = acao("agora", cmd_agora, "copia agora o que mudou")
    q.add_argument("--sozinho", action="store_true", help="modo do timer: no máximo uma por dia, sem perguntar nada")
    acao("ligar", cmd_ligar, "uma cópia por dia, sozinho")
    acao("desligar", cmd_desligar, "para de copiar sozinho")
    q = acao("status", cmd_status, "última cópia, tamanho e se está inteira")
    q.add_argument("--conferir", action="store_true", help="relê tudo o que está guardado e confere o sha256 (demora)")
    q.add_argument("--json", action="store_true")
    q = acao("restaurar", cmd_restaurar, "traz de volta um arquivo ou uma pasta")
    q.add_argument("pedido", nargs="*", metavar="O_QUE [DIA]")
    q.add_argument("--ao-lado", action="store_true", help="põe a cópia ao lado, sem mexer no que existe")
    p.set_defaults(f=lambda a: s.choices["status"].get_default("f")(argparse.Namespace(conferir=False, json=False)))
    extras = gros.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagem_backup not in extras:
        extras.append(checagem_backup)
    return ["backup"]
