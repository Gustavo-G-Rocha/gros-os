"""O que o assistente sabe da máquina. Sem Qt e sem efeito colateral: só lê.

Tudo recebe `raiz` (padrão "/") para os testes montarem um /proc, /sys e /dev de mentira.
Credenciais: o assistente só confere se o arquivo de login EXISTE (os.path.exists); nunca abre.
"""
from __future__ import annotations

import configparser
import functools
import glob
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

from . import tema

LIB = os.environ.get("GROS_LIB", "/usr/lib/gros")
AJUDANTE_NIVEL = os.path.join(LIB, "boas-vindas", "aplicar-nivel")
AJUDANTE_BAIXAR = os.path.join(LIB, "boas-vindas", "baixar-nivel")
AJUDANTE_ROTINAS = os.path.join(LIB, "boas-vindas", "aplicar-rotinas")
DEFINIR_NIVEL = os.path.join(LIB, "agent", "definir-nivel")
DIAGNOSTICO = "gros-agent-diagnostico@.service"          # modelo; há um no sistema e outro no usuário
# Rotinas de SISTEMA do gros-agent (ADR 0012) que o ajudante aplicar-rotinas desliga/religa. Lista fixa: é a
# mesma do ajudante (tests/test_boas_vindas.py confere os três lados: aqui, o ajudante e o pacote gros-agent).
ROTINAS_SISTEMA = ("gros-agent-saude-diaria.timer", "gros-agent-atualizacao-semanal.timer",
                   "gros-agent-revisao-da-distro.timer", DIAGNOSTICO)
INSTALADOR_DESKTOP = "/usr/share/applications/gros-instalar.desktop"
PASTA_OPERADOR = "/var/lib/gros/agent/trabalho"


def _ler(caminho: str) -> str:
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _j(raiz: str, caminho: str) -> str:
    return os.path.join(raiz, caminho.lstrip("/"))


def pasta_config() -> str:
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


# ------------------------------------------------------------------ sessão ao vivo

def ao_vivo(raiz: str = "/") -> bool:
    """Sessão ao vivo do casper (ISO): 'boot=casper' na linha do kernel ou a mídia montada em /cdrom.
    No sistema instalado nenhum dos dois existe (o Calamares tira /cdrom e o casper.conf do alvo)."""
    if "boot=casper" in _ler(_j(raiz, "/proc/cmdline")).split():
        return True
    return os.path.isdir(_j(raiz, "/cdrom/casper"))


# ------------------------------------------------------------------ comandos

def comando_gros() -> list[str] | None:
    """Como chamar a CLI gros: instalada, ou a do repositório (desenvolvimento e testes)."""
    if os.environ.get("GROS_CLI"):
        return os.environ["GROS_CLI"].split()
    if shutil.which("gros"):
        return ["gros"]
    if tema.REPO and (tema.REPO / "tools" / "gros" / "gros").is_file():
        import sys
        return [sys.executable, str(tema.REPO / "tools" / "gros" / "gros")]
    return None


def terminal(comando: list[str], *, segurar: bool = True, pasta: str | None = None) -> list[str] | None:
    """argv que abre um terminal rodando `comando` (Konsole; senão o terminal padrão do sistema)."""
    if shutil.which("konsole"):
        argv = ["konsole"]
        if pasta:
            argv += ["--workdir", pasta]
        if segurar:
            argv.append("--hold")
        return argv + ["-e", *comando]
    if shutil.which("x-terminal-emulator"):
        return ["x-terminal-emulator", "-e", *comando]
    return None


def comando_instalador(desktop: str = INSTALADOR_DESKTOP) -> list[str] | None:
    """Exec= do atalho 'Instalar o GROS' da ISO (fonte única do comando que abre o Calamares)."""
    import shlex
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        if not cp.read(desktop, encoding="utf-8"):
            return None
        exec_ = cp["Desktop Entry"]["Exec"]
    except (configparser.Error, KeyError):
        return None
    argv = [a for a in shlex.split(exec_) if not re.match(r"^%[fFuUdDnNickvm]$", a)]
    return argv or None


# ------------------------------------------------------------------ estado atual

def nivel_atual() -> int:
    try:
        n = int(_ler(os.path.join(os.environ.get("GROS_ETC", "/etc/gros"), "agent.level")).strip())
        return n if n in (0, 1, 2, 3) else 0
    except ValueError:
        return 0


def e_dono() -> bool:
    """Esta conta administra o computador? É a mesma conta do portão (agent/ganchos.py, e_dono): gente no grupo sudo.
    O nível 2 ou 3 e o Remote Control são só dela."""
    try:
        import grp
        import pwd
        eu, g = pwd.getpwuid(os.getuid()), grp.getgrnam("sudo")
    except (ImportError, KeyError, AttributeError):
        return sys.platform == "win32"
    return 1000 <= eu.pw_uid < 60000 and (eu.pw_name in g.gr_mem or eu.pw_gid == g.gr_gid)


def aviso_de_fabrica() -> str:
    """O nivel-de-fabrica não conseguiu ligar o 3 e disse por quê ("" = nada a dizer)."""
    pasta = os.environ.get("GROS_VAR_AGENTE", "/var/lib/gros/agent")
    return " ".join(_ler(os.path.join(pasta, "nivel-aviso")).split())


def remote_ligado(raiz: str = "/") -> bool:
    """O Remote Control sobe sozinho nesta conta? A mesma conta do `gros agent remote status` (agent/remoto.py): a unidade
    ligada, por link do sistema (de fábrica) ou de ~/.config, sem máscara, e autorizada pela escolha do dono ou, sem ela, pela
    marca de fábrica (ADR 0029)."""
    meu, geral = os.path.join(pasta_config(), "systemd/user"), _j(raiz, "/etc/systemd/user")
    u = "gros-remote.service"
    if any(mascarada(os.path.join(p, u)) for p in (meu, geral)):
        return False
    if not any(os.path.lexists(os.path.join(p, "default.target.wants", u)) for p in (meu, geral)):
        return False
    escolha = os.path.join(os.environ.get("GROS_ESTADO_AGENTE") or os.path.expanduser("~/.local/state/gros/agent"), "remoto")
    if os.path.lexists(escolha):
        return _ler(escolha).strip() == "ligado"
    var = os.environ.get("GROS_VAR_AGENTE") or _j(raiz, "/var/lib/gros/agent")
    return bool({"*", str(getattr(os, "getuid", int)())} & set(_ler(os.path.join(var, "remoto-de-fabrica")).split()))


def no_grupo_agente() -> bool:
    """O usuário está no grupo gros-agent (o que a regra de sudo dos níveis 2 e 3 libera)? Lê o cadastro
    (/etc/group), não os grupos desta sessão: quem acabou de entrar só precisa sair e entrar de novo."""
    try:
        import grp
        import pwd
        eu, g = pwd.getpwuid(os.getuid()), grp.getgrnam("gros-agent")
    except (ImportError, KeyError, AttributeError):
        return False
    return eu.pw_name in g.gr_mem or eu.pw_gid == g.gr_gid


def sudo_intermediario() -> bool:
    """O intermediário do sudo está ligado (ADR 0012, seções 7 e 10)? Só com ele o ajudante de nível põe alguém no
    gros-agent: sem ele a regra do grupo daria sudo sem senha por baixo do piso, e o sudo do Claude pede a senha."""
    return os.path.exists(os.path.join(os.environ.get("GROS_ETC", "/etc/gros"), "sudo-intermediario"))


def git_config(chave: str) -> str:
    if not shutil.which("git"):
        return ""
    try:
        r = subprocess.run(["git", "config", "--global", "--get", chave], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def nome_do_usuario() -> str:
    """Nome completo do passwd (campo GECOS), para sugerir no git."""
    try:
        import pwd
        gecos = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
        return gecos
    except (ImportError, KeyError, AttributeError):
        return ""


def gh_logado(home: str | None = None) -> bool:
    # só a existência do arquivo; o conteúdo (token) nunca é lido
    base = os.environ.get("GH_CONFIG_DIR") or os.path.join(home or os.path.expanduser("~"), ".config", "gh")
    return os.path.exists(os.path.join(base, "hosts.yml"))


def claude_logado(home: str | None = None) -> bool:
    # só a existência do arquivo; o conteúdo (credencial) nunca é lido
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home or os.path.expanduser("~"), ".claude")
    return os.path.exists(os.path.join(base, ".credentials.json"))


def ros_env() -> dict:
    """O mesmo arquivo que `gros ros` grava."""
    v = {"ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "ROS_DOMAIN_ID": "0"}
    for linha in _ler(os.path.join(pasta_config(), "gros", "ros.env")).splitlines():
        if "=" in linha and not linha.startswith("#"):
            k, val = linha.strip().split("=", 1)
            v[k] = val
    return v


def mascarada(caminho: str) -> bool:
    """`systemctl mask` = link para /dev/null no diretório de configuração."""
    try:
        return os.path.islink(caminho) and os.readlink(caminho) == "/dev/null"
    except OSError:
        return False


def rotinas_usuario(raiz: str = "/") -> dict[str, bool]:
    """Unidades de USUÁRIO das rotinas que o gros-agent liga por link do pacote (*.wants em /usr/lib/systemd/user,
    packages/gros-agent/montar) -> True se o usuário desligou (mask em ~/.config/systemd/user ou global).
    `systemctl --user disable` não desfaz link do pacote: desligar de verdade é mask (ADR 0015).
    Mais o DIAGNOSTICO, que não tem link: quem o chama é o OnFailure= das unidades gros-*."""
    achados = set()
    for d in ("/usr/lib/systemd/user", "/etc/systemd/user"):
        for c in glob.glob(_j(raiz, d) + "/*.wants/gros-agent-*"):
            achados.add(os.path.basename(c))
    if os.path.exists(_j(raiz, "/usr/lib/systemd/user/" + DIAGNOSTICO)):
        achados.add(DIAGNOSTICO)
    meu = os.path.join(pasta_config(), "systemd", "user")
    return {u: mascarada(os.path.join(meu, u)) or mascarada(_j(raiz, "/etc/systemd/user/" + u)) for u in sorted(achados)}


def rotinas_sistema(raiz: str = "/") -> dict[str, bool]:
    """Rotinas de SISTEMA instaladas (lista fixa do ajudante) -> True se estão desligadas (mask em /etc/systemd/system)."""
    return {u: mascarada(_j(raiz, "/etc/systemd/system/" + u)) for u in ROTINAS_SISTEMA
            if os.path.exists(_j(raiz, "/usr/lib/systemd/system/" + u))}


def pacote_instalado(nome: str) -> bool:
    if not shutil.which("dpkg-query"):
        return False
    try:
        r = subprocess.run(["dpkg-query", "-W", "-f=${Status}", nome], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() == "install ok installed"
    except (OSError, subprocess.TimeoutExpired):
        return False


# ------------------------------------------------------------------ hardware

@functools.cache
def tabela_usb():
    """O _usb.py da CLI gros (o gros-core é dependência): a mesma tabela do `gros doctor` e do gros-mcp (ADR 0035)."""
    arq = os.path.join(LIB, "cli", "_usb.py")
    if not os.path.isfile(arq) and tema.REPO:
        arq = str(tema.REPO / "tools" / "gros" / "cli" / "_usb.py")
    spec = importlib.util.spec_from_file_location("gros_usb", arq)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


TITULO_USB = {"gros-extra-perifericos": "Mouse, teclado, luzes e controles", "gros-extra-radio": "Rádio por software"}
GPU_FABRICANTE = {"10de": "NVIDIA", "8086": "Intel", "1002": "AMD", "1af4": "virtual (virtio)",
                  "15ad": "virtual (VMware)", "80ee": "virtual (VirtualBox)", "1234": "virtual (QEMU)"}


@dataclass
class Hardware:
    ram_gb: float = 0.0
    threads: int = 0
    avx2: bool = True
    gpus: list[str] = field(default_factory=list)          # fabricantes
    usb: set[tuple[str, str]] = field(default_factory=set)  # (idVendor, idProduct)
    cameras: list[str] = field(default_factory=list)
    seriais: list[str] = field(default_factory=list)
    joysticks: list[str] = field(default_factory=list)
    virtual: str = ""                                       # nome do hipervisor, se for VM


def varrer(raiz: str = "/") -> Hardware:
    hw = Hardware()
    m = re.search(r"^MemTotal:\s+(\d+)", _ler(_j(raiz, "/proc/meminfo")), re.M)
    hw.ram_gb = int(m.group(1)) / 1048576 if m else 0.0
    cpu = _ler(_j(raiz, "/proc/cpuinfo"))
    hw.threads = len(re.findall(r"^processor\s*:", cpu, re.M))
    flags = next((l for l in cpu.splitlines() if l.startswith("flags")), None)
    hw.avx2 = True if flags is None else (" avx2" in flags)
    for d in sorted(glob.glob(_j(raiz, "/sys/bus/pci/devices") + "/*")):
        if _ler(os.path.join(d, "class")).strip().startswith("0x03"):
            v = _ler(os.path.join(d, "vendor")).strip().lower().removeprefix("0x")
            hw.gpus.append(GPU_FABRICANTE.get(v, v))
    for d in glob.glob(_j(raiz, "/sys/bus/usb/devices") + "/*"):
        v, p = _ler(os.path.join(d, "idVendor")).strip().lower(), _ler(os.path.join(d, "idProduct")).strip().lower()
        if v:
            hw.usb.add((v, p))
    hw.cameras = sorted(os.path.basename(c) for c in glob.glob(_j(raiz, "/sys/class/video4linux") + "/video*"))
    hw.seriais = sorted(os.path.basename(c) for c in glob.glob(_j(raiz, "/dev") + "/tty[UA][SC][BM]*"))
    hw.joysticks = sorted(os.path.basename(c) for c in glob.glob(_j(raiz, "/dev/input") + "/js*"))
    dmi = " ".join(_ler(_j(raiz, f"/sys/class/dmi/id/{k}")).strip() for k in ("sys_vendor", "product_name"))
    for chave, nome in (("VirtualBox", "VirtualBox"), ("innotek", "VirtualBox"), ("QEMU", "QEMU/KVM"),
                        ("KVM", "QEMU/KVM"), ("VMware", "VMware"), ("Microsoft Corporation Virtual", "Hyper-V")):
        if chave in dmi:
            hw.virtual = nome
            break
    return hw


def perfil_sugerido(hw: Hardware) -> tuple[str, str]:
    """('fraca'|'normal', motivo). Plano 9.6: o note B (8 GB, sem AVX2) é a máquina modesta de referência."""
    motivos = []
    if hw.ram_gb and hw.ram_gb < 7.5:
        motivos.append(f"{hw.ram_gb:.1f} GB de RAM")
    if not hw.avx2:
        motivos.append("processador sem AVX2")
    if hw.threads and hw.threads <= 4:
        motivos.append(f"{hw.threads} threads")
    if motivos:
        return "fraca", ", ".join(motivos)
    return "normal", (f"{hw.ram_gb:.0f} GB de RAM" if hw.ram_gb else "sem limitação encontrada")


@dataclass
class Sugestao:
    chave: str
    titulo: str
    motivo: str
    pacote: str = ""             # gros-* para `gros install`; vazio = só informação ou comando
    comando: list[str] = field(default_factory=list)   # comando de leitura para abrir no terminal


def sugestoes(hw: Hardware, instalado=pacote_instalado, ros_instalado: bool | None = None) -> list[Sugestao]:
    out: list[Sugestao] = []
    usb = dict(tabela_usb().sugestoes(hw.usb, lambda p: False))          # pacote -> aparelhos ligados que ele atende
    placas = hw.seriais + usb.pop("gros-embedded", [])
    if placas and not instalado("gros-embedded"):
        out.append(Sugestao("embedded", "Placas e serial (gros-embedded)",
                            "encontrado: " + ", ".join(placas), pacote="gros-embedded"))
    drivers = (["câmera " + ", ".join(hw.cameras)] if hw.cameras else []) + usb.pop("gros-robot-drivers", []) \
        + (["controle " + ", ".join(hw.joysticks)] if hw.joysticks else [])
    if drivers and not instalado("gros-robot-drivers"):
        out.append(Sugestao("drivers", "Drivers de robô (gros-robot-drivers)",
                            "encontrado: " + "; ".join(drivers), pacote="gros-robot-drivers"))
    for pacote, nomes in usb.items():
        if not instalado(pacote):
            out.append(Sugestao(pacote.removeprefix("gros-extra-"), f"{TITULO_USB.get(pacote, 'Programas')} ({pacote})",
                                "encontrado: " + ", ".join(nomes), pacote=pacote))
    if ros_instalado is None:
        ros_instalado = bool(glob.glob("/opt/ros/*/setup.bash"))
    if not ros_instalado and not instalado("gros-ros"):
        out.append(Sugestao("ros", "ROS 2 (gros-ros)", "o ROS 2 não está instalado", pacote="gros-ros"))
    if "NVIDIA" in hw.gpus:
        # ADR 0014: o driver do GROS é o gros-hw-nvidia (driver aberto, módulos assinados pela Canonical). Nunca
        # sugerir `ubuntu-drivers install`: ele pode trocar o ramo e arrancar o gros-hw-nvidia junto.
        if instalado("gros-hw-nvidia"):
            out.append(Sugestao("nvidia", "Driver da NVIDIA (já instalado)",
                                "o GROS já traz o driver, com módulos abertos assinados; confira o estado da placa",
                                comando=(comando_gros() or ["gros"]) + ["hw", "gpu", "--nao-gravar"]))
        else:
            out.append(Sugestao("nvidia", "Driver da NVIDIA (gros-hw-nvidia)",
                                "placa NVIDIA sem o driver do GROS (módulos assinados, funciona com Secure Boot)",
                                pacote="gros-hw-nvidia"))
    p, motivo = perfil_sugerido(hw)
    if p == "fraca":
        out.append(Sugestao("fraca", "Máquina modesta", f"{motivo}: use o perfil Modesta (passo 1) e a edição Lite"))
    if hw.virtual:
        out.append(Sugestao("vm", f"Máquina virtual ({hw.virtual})", "drivers de hardware real não fazem falta aqui"))
    return out


# ------------------------------------------------------------------ gros doctor

RE_DOCTOR = re.compile(r"^\[(?P<e>ok   |AVISO|FALHA|     )\] (?P<t>.+?)\s{2,}(?P<d>.*)$")
ESTADO_DOCTOR = {"ok   ": "ok", "AVISO": "aviso", "FALHA": "falha", "     ": "info"}


def ler_doctor(texto: str) -> list[tuple[str, str, str]]:
    """Linhas do `gros doctor` -> (estado, título, detalhe). Linha que não casa vira 'info'."""
    out = []
    for linha in texto.splitlines():
        if not linha.strip():
            continue
        m = RE_DOCTOR.match(linha)
        if m:
            out.append((ESTADO_DOCTOR[m.group("e")], m.group("t").strip(), m.group("d").strip()))
        elif linha.startswith("[") and "] " in linha:
            e, resto = linha[1:].split("] ", 1)
            out.append((ESTADO_DOCTOR.get(e, "info"), resto.strip(), ""))
        else:
            out.append(("info", linha.strip(), ""))
    return out


def rodar_doctor() -> list[tuple[str, str, str]] | None:
    g = comando_gros()
    if not g:
        return None
    try:
        r = subprocess.run(g + ["doctor"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ler_doctor(r.stdout) or None
