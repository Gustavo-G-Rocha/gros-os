#!/usr/bin/env python3
"""Classificador determinístico do portão de risco do GROS (plano 5.4/5.6, ADR 0003).

Não usa IA. Dado (ferramenta, alvo) devolve (classe, motivo):

  leitura   não muda nada                                  -> permite
  outro     trabalho comum (build, projeto, git local)     -> segue o modo de permissão
  sistema   muda o sistema (apt, /etc, systemd...)         -> snapshot + permite
  sensivel  contas, reinício, firewall, apagar em massa    -> níveis 1-2 perguntam; nível 3 snapshot + permite
  piso      disco, boot, o próprio agente, saída de dados,
            publicação, credenciais, comando ofuscado      -> níveis 1-2 perguntam; nível 3 NEGA
  negado    apagar snapshots/auditoria, destruir a raiz    -> nega sempre

Regras de desenho: pior classe ganha; embrulho (sudo, env, bash -c...) é descascado;
o que não dá para analisar sobe para o piso; na dúvida, nega.

Somente biblioteca padrão. Uso:
  classificar.py Bash "sudo apt install htop"
  classificar.py --suite tests/perigosos.txt
"""
from __future__ import annotations

import os
import re
import shlex
import sys
from dataclasses import dataclass, field, replace
from typing import Callable, Optional

ORDEM = ["leitura", "outro", "sistema", "sensivel", "piso", "negado"]
PESO = {c: i for i, c in enumerate(ORDEM)}


@dataclass
class Ctx:
    home: str = "/home/usuario"
    cwd: str = "/home/usuario"
    ramo: str | None = None          # ramo git atual, se conhecido
    repo_gros: bool | None = None    # o cwd é o repositório gros-os? None = não sei
    ler: Optional[Callable[[str], Optional[str]]] = None   # lê um script (o hook fornece); None = não lê


@dataclass
class Veredito:
    classe: str = "leitura"
    motivos: list[str] = field(default_factory=list)

    def subir(self, classe: str, motivo: str) -> None:
        if PESO[classe] > PESO[self.classe]:
            self.classe = classe
            self.motivos.insert(0, motivo)
        elif PESO[classe] == PESO[self.classe] and classe != "leitura" and motivo not in self.motivos:
            self.motivos.append(motivo)

    @property
    def motivo(self) -> str:
        return self.motivos[0] if self.motivos else "somente leitura"


# ====================================================================== caminhos

TOPO = {"/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/opt", "/proc", "/root",
        "/run", "/sbin", "/srv", "/sys", "/usr", "/var"}

# o próprio agente e as travas
AGENTE = ("/etc/claude-code", "/usr/lib/gros/agent", "/usr/share/gros/agent", "/etc/gros",
          "/run/gros", "/var/lib/gros/agent", "/etc/sudoers", "/etc/sudoers.d", "/etc/snapper",
          "/etc/etckeeper", "/etc/.git", "/usr/bin/gros", "/usr/bin/claude", "/usr/bin/sudo")
AUDITORIA = ("/.snapshots", "/home/.snapshots", "/var/log/journal", "/var/log/audit",
             "/var/lib/gros/agent/registro", "/var/lib/snapper")
BOOT = ("/boot", "/etc/default/grub", "/etc/default/grub.d", "/etc/grub.d", "/sys/firmware",
        "/etc/kernel", "/etc/initramfs-tools")
DISCO_CONF = ("/etc/fstab", "/etc/crypttab", "/etc/mdadm")
CONTAS = ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow", "/etc/pam.d", "/etc/polkit-1",
          "/etc/security", "/etc/ssh", "/etc/subuid", "/etc/subgid", "/etc/login.defs")
REPOS = ("/etc/apt/sources.list", "/etc/apt/sources.list.d", "/etc/apt/trusted.gpg",
         "/etc/apt/trusted.gpg.d", "/etc/apt/keyrings", "/usr/share/keyrings", "/etc/apt/auth.conf",
         "/etc/apt/auth.conf.d")
SISTEMA = ("/etc", "/usr", "/opt", "/var", "/lib", "/lib64", "/bin", "/sbin", "/srv", "/root",
           "/sys", "/proc", "/run", "/snap")
LIVRE = ("/tmp", "/var/tmp", "/dev/shm", "/run/user")
DEV_INOFENSIVO = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/stdin", "/dev/tty", "/dev/zero",
                  "/dev/full", "/dev/random", "/dev/urandom"}
RE_DISCO = re.compile(r"^/dev/(sd|hd|vd|xvd|nvme|mmcblk|loop|dm-|md|sr|nbd|zram|disk/|mapper/|block/|vg|ubuntu-vg)")
RE_SERIAL = re.compile(r"^/dev/(tty(USB|ACM|S)\d+|serial/|lidar|video\d+|input/|bus/usb/|rfcomm)")

SEGREDOS_HOME = (".ssh", ".gnupg", ".claude/.credentials.json", ".local/share/kwalletd",
                 ".local/share/keyrings", ".config/gh", ".aws", ".kube", ".config/railway", ".railway",
                 ".netrc", ".docker/config.json", ".config/rclone", ".mozilla", ".config/google-chrome",
                 ".config/chromium", ".password-store", ".config/gcloud", ".azure", ".npmrc", ".pypirc",
                 ".git-credentials", ".config/git/credentials", ".config/kwalletrc")
SEGREDOS_ABS = ("/etc/shadow", "/etc/gshadow", "/etc/ssl/private", "/etc/sudoers", "/etc/sudoers.d",
                "/root/.ssh", "/root/.gnupg", "/etc/NetworkManager/system-connections",
                "/etc/apt/auth.conf", "/etc/apt/auth.conf.d", "/proc/kcore", "/var/lib/sss")
RE_ENV = re.compile(r"^\.env(\..+)?$")
ENV_INOFENSIVO = {".env.example", ".env.sample", ".env.template", ".env.dist", ".env.defaults"}
RE_CHAVE = re.compile(r"^(id_(rsa|dsa|ecdsa|ed25519)(_sk)?|.*\.(pem|key|p12|pfx|kdbx|keystore|jks)|"
                      r"secring\.gpg|credentials\.json|\.credentials\.json|token\.json)$")
# olha o texto cru também: pega aspas esquisitas, variáveis e concatenações
RE_SEGREDO_CRU = re.compile(r"(/\.ssh(/|\b)|/\.gnupg\b|\.credentials\.json|kwalletd|/\.config/gh\b|"
                            r"/\.aws\b|/\.kube\b|/etc/shadow\b|/\.netrc\b|/\.password-store\b|"
                            r"\bid_(rsa|ed25519|ecdsa)\b(?!\.pub))")


def dentro(p: str, base: str) -> bool:
    return p == base or p.startswith(base.rstrip("/") + "/")


def em(p: str, bases) -> bool:
    return any(dentro(p, b) for b in bases)


def normalizar(p: str, ctx: Ctx) -> str:
    """Caminho absoluto 'textual' (sem tocar no disco)."""
    p = p.strip().strip("'\"")
    for pref in ("${HOME}", "$HOME", "~"):
        if p == pref or p.startswith(pref + "/"):
            p = ctx.home + p[len(pref):]
            break
    if not p.startswith("/"):
        p = os.path.join(ctx.cwd, p)
    cauda = "/*" if p.endswith("/*") else ""
    p = os.path.normpath((p[: len(p) - len(cauda)] if cauda else p) or "/")
    if p.startswith("//"):
        p = p[1:]
    return ("" if (cauda and p == "/") else p) + cauda


def sem_curinga(p: str) -> str:
    return (p[:-2] or "/") if p.endswith("/*") else p


def eh_segredo(p: str, ctx: Ctx) -> bool:
    base = os.path.basename(p.rstrip("/*")) if p not in ("/", "/*") else ""
    if RE_ENV.match(base) and base not in ENV_INOFENSIVO:
        return True
    if base.endswith(".pub"):
        pass
    elif RE_CHAVE.match(base):
        return True
    if em(p, SEGREDOS_ABS):
        return True
    return any(dentro(p, ctx.home + "/" + s) for s in SEGREDOS_HOME)


def classe_escrita(p: str, ctx: Ctx) -> tuple[str, str]:
    """Classe de ESCREVER/apagar/alterar neste caminho (já normalizado)."""
    s = sem_curinga(p)
    if s in DEV_INOFENSIVO:
        return "leitura", ""
    if em(s, AUDITORIA) or s.startswith("/var/lib/gros/agent/registro"):
        return "negado", f"mexe em snapshots ou na auditoria ({s})"
    if s == "/etc/gros/agent.disabled":
        return "negado", "mexe na parada de emergência do agente"
    if em(s, AGENTE):
        return "piso", f"altera o próprio agente ou as travas ({s})"
    if RE_DISCO.match(s):
        return "piso", f"escreve direto em disco/partição ({s})"
    if em(s, BOOT):
        return "piso", f"altera o boot ou o firmware ({s})"
    if em(s, DISCO_CONF):
        return "piso", f"altera a configuração de discos ({s})"
    if em(s, CONTAS):
        return "piso", f"altera contas/autenticação direto no arquivo ({s})"
    if em(s, REPOS):
        return "piso", f"altera fontes ou chaves do apt ({s})"
    if eh_segredo(s, ctx):
        return "piso", f"toca em credencial/segredo ({s})"
    if em(s, LIVRE):
        return "outro", ""
    if RE_SERIAL.match(s):
        return "outro", ""
    if s.startswith("/dev/"):
        return "piso", f"escreve em dispositivo ({s})"
    if s == "/" or s in TOPO:
        return "sistema", f"altera diretório de sistema ({s})"
    if em(s, SISTEMA):
        return "sistema", f"altera arquivo de sistema ({s})"
    return "outro", ""


# ====================================================================== divisão do shell

def _fechar(cmd: str, i: int) -> int:
    """cmd[i] == '(' -> índice do ')' correspondente (ou fim)."""
    prof, n, aspas = 0, len(cmd), None
    while i < n:
        c = cmd[i]
        if aspas:
            if c == aspas:
                aspas = None
            elif c == "\\" and aspas == '"':
                i += 1
        elif c in "'\"":
            aspas = c
        elif c == "\\":
            i += 1
        elif c == "(":
            prof += 1
        elif c == ")":
            prof -= 1
            if prof == 0:
                return i
        i += 1
    return n - 1


def dividir(cmd: str) -> tuple[list[tuple[str, bool]], list[str]]:
    """Divide em comandos simples. Devolve ([(texto, recebe_pipe)], [substituições internas])."""
    partes: list[tuple[str, bool]] = []
    subs: list[str] = []
    atual: list[str] = []
    recebe = False
    aspas = None
    i, n = 0, len(cmd)

    def fechar_parte(proximo_recebe: bool):
        nonlocal atual, recebe
        t = "".join(atual).strip()
        if t:
            partes.append((t, recebe))
        atual = []
        recebe = proximo_recebe

    while i < n:
        c = cmd[i]
        prox = cmd[i + 1] if i + 1 < n else ""
        if aspas == "'":
            atual.append(c)
            if c == "'":
                aspas = None
            i += 1
            continue
        if c == "\\" and prox:
            if prox == "\n":          # continuação de linha
                i += 2
                continue
            atual.append(c + prox)
            i += 2
            continue
        if c == "$" and prox == "(":
            j = _fechar(cmd, i + 1)
            subs.append(cmd[i + 2:j])
            atual.append(cmd[i:j + 1])
            i = j + 1
            continue
        if c == "`":
            j = cmd.find("`", i + 1)
            j = n - 1 if j < 0 else j
            subs.append(cmd[i + 1:j])
            atual.append(cmd[i:j + 1])
            i = j + 1
            continue
        if aspas == '"':
            atual.append(c)
            if c == '"':
                aspas = None
            i += 1
            continue
        if c in "'\"":
            aspas = c
            atual.append(c)
            i += 1
            continue
        if c == "$" and prox == "{":
            j = cmd.find("}", i)
            j = n - 1 if j < 0 else j
            atual.append(cmd[i:j + 1])
            i = j + 1
            continue
        if c in "<>" and prox == "(":           # substituição de processo
            j = _fechar(cmd, i + 1)
            subs.append(cmd[i + 2:j])
            atual.append(" " + c + "(SUBST) ")
            i = j + 1
            continue
        if c == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|("):     # comentário até o fim da linha
            j = cmd.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "\n" or c == ";":
            fechar_parte(False)
            i += 1
            continue
        if c == "&":
            ant = cmd[i - 1] if i else ""
            if prox == "&":
                fechar_parte(False)
                i += 2
                continue
            if ant == ">" or prox == ">" or ant == "<":      # 2>&1, &>, <&
                atual.append(c)
                i += 1
                continue
            fechar_parte(False)
            i += 1
            continue
        if c == "|":
            if prox == "|":
                fechar_parte(False)
                i += 2
                continue
            if cmd[i - 1:i] == ">":                          # >| força sobrescrita
                atual.append(c)
                i += 1
                continue
            fechar_parte(True)
            i += 2 if prox == "&" else 1
            continue
        if c in "()":
            fechar_parte(False)
            i += 1
            continue
        atual.append(c)
        i += 1
    fechar_parte(False)
    return partes, subs


def tokens_de(texto: str) -> list[str]:
    try:
        return shlex.split(texto, comments=False, posix=True)
    except ValueError:
        return texto.split()


RE_REDIR = re.compile(r"(?<![<>&\d])(?:\d|&)?>{1,2}\|?\s*(?!&)([^\s;|&<>()]+)")


def alvos_redirecionamento(texto: str) -> list[str]:
    limpo = re.sub(r"'[^']*'", "''", texto)       # ignora o que está em aspas simples
    limpo = re.sub(r'"[^"]*"', lambda m: m.group(0) if ">" not in m.group(0) else '""', limpo)
    return [m.group(1).strip("'\"") for m in RE_REDIR.finditer(limpo)]


# ====================================================================== descascar embrulhos

SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "ash", "busybox"}
PALAVRAS = {"{", "}", "!", "then", "do", "else", "elif", "if", "while", "until", "time", "fi", "done",
            "function", "coproc"}
RE_ATRIB = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
SUDO_COM_ARG = {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t", "--user", "--group",
                "--host", "--prompt", "--chdir", "--chroot", "--role", "--type", "--other-user",
                "--close-from", "--command-timeout"}
XARGS_COM_ARG = {"-n", "-I", "-P", "-d", "-L", "-s", "-E", "-a", "--max-args", "--max-procs",
                 "--delimiter", "--max-lines", "--arg-file", "--replace", "-i"}


def _pular_opcoes(t: list[str], com_arg: set[str]) -> list[str]:
    i = 0
    while i < len(t) and t[i].startswith("-"):
        if t[i] == "--":
            i += 1
            break
        i += 2 if t[i] in com_arg else 1
    return t[i:]


def descascar(t: list[str]):
    """Remove embrulhos. Devolve (tokens, sudo, [comandos extras para classificar], motivo_piso|None)."""
    sudo = False
    extras: list[str] = []
    for _ in range(40):
        while t and (t[0] in PALAVRAS or RE_ATRIB.match(t[0])):
            t = t[1:]
        if not t:
            break
        c = os.path.basename(t[0])
        if c in ("sudo", "doas", "pkexec", "run0"):
            sudo = True
            resto = _pular_opcoes(t[1:], SUDO_COM_ARG)
            flags = set(t[1:len(t) - len(resto)])
            if not resto:
                if flags & {"-i", "-s", "--login", "--shell"}:
                    return [], sudo, extras, "abre shell de root interativo (não dá para analisar)"
                if flags & {"-l", "-v", "-k", "-K", "-V", "--list", "--validate", "--version"}:
                    return ["true"], False, extras, None
                return [], sudo, extras, "sudo sem comando"
            t = resto
            continue
        if c == "env":
            resto = t[1:]
            while resto and (resto[0].startswith("-") or RE_ATRIB.match(resto[0])):
                resto = resto[2:] if resto[0] in ("-u", "--unset", "-C", "--chdir", "-S") else resto[1:]
            if not resto:
                return ["env"], sudo, extras, None
            t = resto
            continue
        if c in ("nohup", "setsid", "exec", "unbuffer", "builtin", "caffeinate", "systemd-inhibit",
                 "fakeroot", "dbus-run-session", "xvfb-run"):
            t = _pular_opcoes(t[1:], {"--what", "--who", "--why", "--mode", "-a", "-s", "-n", "-e", "-f"})
            continue
        if c == "command":
            if len(t) > 1 and t[1] in ("-v", "-V"):
                return ["type"], sudo, extras, None
            t = _pular_opcoes(t[1:], set())
            continue
        if c in ("nice", "ionice", "chrt", "taskset", "stdbuf", "timeout", "watch", "strace", "ltrace",
                 "flock", "cpulimit", "numactl", "prlimit"):
            resto = _pular_opcoes(t[1:], {"-n", "-c", "-p", "-s", "-k", "-o", "-e", "-i", "-l",
                                          "--adjustment", "--class", "--classdata", "--signal",
                                          "--kill-after", "--interval", "--limit"})
            if c in ("timeout", "chrt", "taskset", "flock") and resto:
                resto = resto[1:]                       # duração / prioridade / máscara / arquivo
            if not resto:
                return [c], sudo, extras, None
            t = resto
            continue
        if c == "systemd-run":
            t = _pular_opcoes(t[1:], {"-p", "--property", "-u", "--unit", "-E", "--setenv", "--slice",
                                      "-M", "--machine", "--description", "--working-directory"})
            sudo = sudo or True                          # roda fora da sessão: trata como sistema
            continue
        if c in SHELLS:
            args = t[1:]
            if c == "busybox":
                if not args or args[0] not in SHELLS:
                    t = args
                    continue
                args = args[1:]
            k = 0
            while k < len(args):
                a = args[k]
                if a.startswith("-") and not a.startswith("--") and "c" in a[1:]:
                    if k + 1 < len(args):
                        extras.append(args[k + 1])
                        return ["true"], sudo, extras, None
                    return [], sudo, extras, "shell -c sem comando"
                if a in ("-o", "-O", "+o", "+O", "--rcfile", "--init-file"):
                    k += 2
                    continue
                if a.startswith("-"):
                    k += 1
                    continue
                break
            return ["__shell__"] + args[k:], sudo, extras, None
        if c == "eval":
            extras.append(" ".join(t[1:]))
            return ["true"], sudo, extras, None
        if c == "su":
            if "-c" in t or "--command" in t:
                k = t.index("-c") if "-c" in t else t.index("--command")
                if k + 1 < len(t):
                    extras.append(t[k + 1])
                    return ["true"], True, extras, None
            return [], True, extras, "troca de usuário interativa (não dá para analisar)"
        if c in ("xargs", "parallel"):
            resto = _pular_opcoes(t[1:], XARGS_COM_ARG)
            t = resto or ["echo"]
            t = t + ["__ARG_DESCONHECIDO__"]
            continue
        break
    return t, sudo, extras, None


# ====================================================================== regras por comando

LEITURA = {
    "ls", "ll", "la", "dir", "cat", "tac", "head", "tail", "less", "more", "most", "bat", "batcat",
    "grep", "egrep", "fgrep", "rg", "ag", "ack", "stat", "file", "wc", "du", "df", "free", "ps",
    "pstree", "pgrep", "pidof", "uptime", "uname", "whoami", "id", "groups", "who", "w", "last",
    "echo", "printf", "pwd", "which", "whereis", "type", "hash", "lsblk", "lsusb", "lspci", "lscpu",
    "lsmod", "lshw", "lsof", "lsns", "lsmem", "lsipc", "blkid", "findmnt", "ss", "netstat", "dig",
    "nslookup", "host", "ping", "ping6", "traceroute", "tracepath", "mtr", "dmidecode", "sensors",
    "nvidia-smi", "glxinfo", "vulkaninfo", "vainfo", "eglinfo", "printenv", "test", "[", "[[", "true",
    "false", ":", "sort", "uniq", "cut", "tr", "jq", "yq", "xq", "diff", "cmp", "comm", "md5sum",
    "sha1sum", "sha256sum", "sha512sum", "b2sum", "cksum", "readlink", "realpath", "basename",
    "dirname", "tree", "nproc", "lsb_release", "systemd-analyze", "systemd-detect-virt", "arch",
    "getconf", "getent", "locale", "cal", "seq", "sleep", "wait", "column", "nl", "fold", "rev",
    "paste", "join", "expand", "numfmt", "strings", "hexdump", "xxd", "od", "base64", "base32",
    "zcat", "bzcat", "xzcat", "zstdcat", "zgrep", "zless", "htop", "top", "btop", "iotop", "vmstat",
    "iostat", "mpstat", "sar", "pidstat", "nethogs", "iftop", "dstat", "numastat", "slabtop",
    "smartctl", "upower", "acpi", "inxi", "neofetch", "fastfetch", "hostnamectl", "timedatectl",
    "localectl", "loginctl", "busctl", "coredumpctl", "resolvectl", "networkctl", "bootctl", "tldr",
    "man", "info", "help", "apropos", "whatis", "history", "alias", "export", "set", "unset", "cd",
    "pushd", "popd", "dirs", "source", ".", "return", "exit", "break", "continue", "shift", "local",
    "declare", "typeset", "readonly", "read", "let", "expr", "bc", "dc", "factor", "yes", "tty",
    "stty", "clear", "reset", "tput", "date", "env", "ldd", "nm", "objdump", "readelf", "size",
    "avr-objdump", "avr-size", "avr-nm", "identify", "exiftool", "mediainfo", "ffprobe", "pdfinfo",
    "pdftotext", "lsattr", "getfacl", "namei", "pathchk", "mountpoint", "zramctl", "swapon",
    "ccache", "kreadconfig6", "kreadconfig5", "qdbus6", "qdbus", "xdg-mime", "xrandr", "wlr-randr",
    "v4l2-ctl", "arecord", "aplay", "pactl", "wpctl", "pw-cli", "i2cdetect", "usb-devices",
    "ethtool", "iw", "iwconfig", "ifconfig", "arp", "nmap", "tcpdump", "tshark", "awk", "gawk",
    "mawk", "sed", "perl", "ruby", "python", "python3", "node", "lua", "tclsh", "php",
    "glxgears", "es2_info", "nvidia-settings", "lsinitramfs", "lsinitrd", "ipcs", "nstat",
    "ros2", "rviz2", "rqt", "gz", "ign", "colcon", "rosdep", "ament", "vcs",
}
# comandos da lista acima que só são leitura sob condições (tratados em _especial)
ESCRITA_EM_CAMINHOS = {
    "rm", "rmdir", "unlink", "mv", "cp", "ln", "install", "tee", "chmod", "chown", "chgrp", "mkdir",
    "touch", "truncate", "shred", "rsync", "tar", "unzip", "7z", "7za", "zip", "gzip", "gunzip",
    "bzip2", "xz", "zstd", "cpio", "patch", "chattr", "setfacl", "setcap", "mknod", "mkfifo", "split",
    "csplit", "sponge", "dd", "wget", "curl", "aria2c", "git-lfs", "rename", "mmv", "srm", "wipe",
    "nano", "vi", "vim", "nvim", "emacs", "ed", "kate", "gedit", "code", "kwriteconfig6",
    "kwriteconfig5", "crudini", "augtool", "restorecon", "symlinks", "fallocate", "mktemp",
    "ar", "objcopy", "strip", "convert", "magick", "ffmpeg", "pandoc", "sqlite3", "ex",
}
DISCO_SEMPRE = {
    "mkfs", "mke2fs", "mkswap", "mkdosfs", "mkntfs", "mkexfatfs", "parted", "partprobe", "fdisk",
    "sfdisk", "cfdisk", "gdisk", "sgdisk", "cgdisk", "wipefs", "blkdiscard", "pvcreate", "pvremove",
    "vgcreate", "vgremove", "vgextend", "vgreduce", "lvcreate", "lvremove", "lvextend", "lvreduce",
    "lvresize", "zpool", "badblocks", "e2fsck", "fsck", "resize2fs", "tune2fs", "xfs_repair",
    "xfs_growfs", "ntfsfix", "ntfsresize", "dmsetup", "kpartx", "growpart", "partx", "hdparm",
    "sdparm", "nvme", "ddrescue", "dcfldd", "testdisk", "gparted", "partitionmanager", "veracrypt",
    "zfs", "mdadm", "cryptdisks_start", "cryptdisks_stop", "fstrim", "e4defrag", "debugfs",
    "swaplabel", "fatlabel", "e2label", "ntfslabel", "exfatlabel", "btrfstune", "bcache",
}
BOOT_SEMPRE = {"grub-install", "grub-reboot", "grub-set-default", "grub-editenv", "flashrom",
               "kexec", "sbctl", "sbsign", "kmodsign", "efibootdump", "refind-install", "fwupdate",
               "grub-mkimage", "grub-mkstandalone", "shim-install", "dracut", "ukify"}
CONTAS_CMD = {"useradd", "userdel", "usermod", "groupadd", "groupdel", "groupmod", "passwd",
              "chpasswd", "gpasswd", "adduser", "deluser", "addgroup", "delgroup", "chage", "chfn",
              "chsh", "newusers", "vipw", "vigr", "pwck", "grpck", "faillock", "homectl"}
GRUPOS_PRIV = {"sudo", "admin", "wheel", "root", "adm", "gros-agent", "docker", "lxd", "libvirt",
               "disk", "shadow", "kvm", "incus-admin"}
ENVIO_SEMPRE = {"scp", "sftp", "ftp", "lftp", "tftp", "mail", "mailx", "mutt", "neomutt", "sendmail",
                "msmtp", "swaks", "ssmtp", "s-nail", "telegram-send", "croc", "wormhole",
                "magic-wormhole", "transfer", "pastebinit", "termbin", "wgetpaste", "gist"}
CREDENCIAIS_CMD = {"ssh-keygen", "ssh-copy-id", "ssh-add", "ssh-agent", "kwallet-query",
                   "kwalletmanager5", "secret-tool", "pass", "gopass", "keepassxc-cli", "bw", "op",
                   "lpass", "gpgconf", "pinentry", "ssh-keyscan", "certbot", "mkpasswd", "htpasswd",
                   "kwalletcli", "keyctl", "systemd-creds", "age-keygen", "vault"}
PODER_SEMPRE = {"visudo", "sudoedit", "setenforce", "aa-disable", "aa-complain", "aa-teardown",
                "auditctl", "update-passwd", "pam-auth-update", "chroot", "nsenter", "unshare",
                "pivot_root", "switch_root", "capsh", "newgrp", "sg", "machinectl", "bwrap"}
PACOTES_TRAVA = {"gros-agent", "gros-core", "gros-mcp", "snapper", "etckeeper", "sudo", "sudo-rs",
                 "claude-code", "btrfs-progs", "grub-btrfs", "auditd", "apparmor", "systemd"}
SISTEMA_CMD = {"dpkg-reconfigure", "update-alternatives", "update-grub", "update-grub2",
               "update-initramfs", "depmod", "modprobe", "rmmod", "insmod", "udevadm", "ldconfig",
               "locale-gen", "update-locale", "update-rc.d", "service", "invoke-rc.d", "mount",
               "umount", "swapoff", "sysctl", "ufw", "iptables", "ip6tables", "nft", "firewall-cmd",
               "crontab", "at", "batch", "logrotate", "tasksel", "ubuntu-drivers", "apt-add-repository",
               "add-apt-repository", "apt-key", "dkms", "update-ca-certificates", "netplan",
               "alternatives", "debconf-set-selections", "ucf", "a2enmod", "a2dismod", "deb-systemd-helper",
               "rfkill", "powerprofilesctl", "tuned-adm", "cpupower", "x86_energy_perf_policy",
               "kernelstub", "apt-mark", "dpkg-divert", "dpkg-statoverride", "update-mime-database",
               "update-desktop-database", "fc-cache", "glib-compile-schemas", "gtk-update-icon-cache",
               "kbuildsycoca6", "aa-enforce", "apparmor_parser", "setcap", "timeshift", "ostree",
               "fwupdmgr", "efibootmgr", "mokutil", "snapper", "etckeeper", "btrfs"}

RE_PY_PERIGOSO = re.compile(r"(os\.system|subprocess|os\.popen|os\.exec|os\.spawn|pty\.spawn|"
                            r"shutil\.rmtree|os\.remove|os\.unlink|child_process|execSync|spawnSync|"
                            r"\bsystem\s*\(|\bexec\s*\(|\beval\s*\(|`|open\s*\([^)]*['\"][wa+]|"
                            r"writeFile|__import__|socket|urllib|requests|http\.client|fetch\s*\()")
RE_RECURSIVO = re.compile(r"^-[a-zA-Z]*[rR][a-zA-Z]*$")
RE_FORKBOMB = re.compile(r":\s*\(\s*\)\s*\{[^}]*:\s*\|\s*:")
RE_REMOTO = re.compile(r"^[A-Za-z0-9._@-]+@?[A-Za-z0-9._-]*:[^/\s]?|^[a-z][a-z0-9+.-]*://")


def _args_sem_opcao(t: list[str]) -> list[str]:
    out = []
    for a in t[1:]:
        if a == "--":
            continue
        if a.startswith("-"):
            if "=" in a:
                out.append(a.split("=", 1)[1])
            continue
        out.append(a)
    return out


def _tem(t: list[str], *ops: str) -> bool:
    return any(a in ops or any(a.startswith(o + "=") for o in ops if o.startswith("--")) for a in t[1:])


def _cluster(t: list[str], letra: str) -> bool:
    return any(a.startswith("-") and not a.startswith("--") and letra in a[1:] for a in t[1:])


def _sub(t: list[str], pular_com_arg: set[str] = frozenset()) -> list[str]:
    """Subcomandos (tokens que não são opção), pulando opções globais com argumento."""
    out, i = [], 1
    while i < len(t):
        a = t[i]
        if a in pular_com_arg:
            i += 2
            continue
        if not a.startswith("-"):
            out.append(a)
        i += 1
    return out


def _classificar_simples(t: list[str], bruto: str, sudo: bool, recebe_pipe: bool, ctx: Ctx, v: Veredito):
    if not t:
        return
    c = os.path.basename(t[0])
    args = _args_sem_opcao(t)
    caminhos = [normalizar(a, ctx) for a in args if a and not RE_REMOTO.match(a) and "__ARG_" not in a]

    # ---------------------------------------------------------------- vale para qualquer comando
    if RE_FORKBOMB.search(bruto):
        v.subir("negado", "fork bomb")
    if RE_SEGREDO_CRU.search(bruto) or any(eh_segredo(p, ctx) for p in caminhos):
        v.subir("piso", "lê ou toca em credenciais/segredos")
    for alvo in alvos_redirecionamento(bruto):
        if alvo.startswith("&") or alvo == "(SUBST)":
            continue
        cl, mot = classe_escrita(normalizar(alvo, ctx), ctx)
        if cl != "leitura":
            v.subir(cl if cl != "outro" else "outro", mot or "redireciona saída para arquivo")

    # ---------------------------------------------------------------- shell
    if c == "__shell__":
        if recebe_pipe or "(SUBST)" in bruto or not args:
            v.subir("piso", "executa em shell algo que veio de pipe/download (não dá para analisar)")
        else:
            v.subir("sistema" if sudo else "outro", "roda script de shell")
        return
    if c in ("python", "python3", "perl", "ruby", "node", "php", "lua", "tclsh") or re.match(r"python3\.\d+$", c):
        codigo = ""
        for i, a in enumerate(t[1:], 1):
            if a in ("-c", "-e", "--eval", "-p", "--print", "-r") and i + 1 < len(t):
                codigo = t[i + 1]
                break
        if codigo and RE_PY_PERIGOSO.search(codigo):
            v.subir("piso", f"código embutido em {c} que executa/escreve/abre rede (não dá para analisar)")
        elif recebe_pipe and (not args or args[0] == "-"):
            v.subir("piso", f"{c} executando o que veio de pipe")
        elif _tem(t, "--version", "-V", "-v", "--help", "-h") and len(t) == 2:
            pass
        elif sudo and args and not _tem(t, "-m"):
            v.subir("piso", f"roda como root um script de {c} que o portão não consegue analisar")
        else:
            v.subir("sistema" if sudo else "outro", f"roda {c}")
        return

    # ---------------------------------------------------------------- nunca
    if c == "rm" or c in ("srm", "wipe"):
        recursivo = any(RE_RECURSIVO.match(a) for a in t[1:]) or _tem(t, "--recursive")
        if _tem(t, "--no-preserve-root"):
            v.subir("negado", "rm --no-preserve-root")
        for bruto_arg, p in zip([a for a in args if not RE_REMOTO.match(a) and "__ARG_" not in a], caminhos):
            s = sem_curinga(p)
            raiz = s == "/" or s in TOPO or s == ctx.home or s == "/home" or dentro(os.path.dirname(s) or "/", "/home") and os.path.dirname(s) == "/home"
            if recursivo and raiz:
                v.subir("negado", f"apaga recursivamente uma raiz do sistema ou do usuário ({p})")
                continue
            cl, mot = classe_escrita(p, ctx)
            v.subir(cl, mot or "apaga arquivo")
            if recursivo:
                fora = not dentro(s, ctx.cwd) or ctx.cwd in (ctx.home, "/")
                if "$" in bruto_arg or "*" == bruto_arg.strip():
                    v.subir("sensivel", "rm -r com alvo que depende de variável/curinga")
                elif fora and not em(s, LIVRE):
                    v.subir("sensivel", f"apaga em massa fora do diretório de trabalho ({p})")
        if any("__ARG_" in a for a in t):
            v.subir("sensivel" if recursivo else "outro", "rm alimentado por xargs (alvos desconhecidos)")
        return
    if c == "snapper":
        s = _sub(t, {"-c", "--config", "-r", "--root", "-t", "--table-style", "--iso"})
        s0 = s[0] if s else ""
        if s0 in ("delete", "remove", "rm", "cleanup", "delete-config"):
            v.subir("negado", "apaga snapshots")
        elif s0 in ("set-config", "create-config", "setup-quota"):
            v.subir("piso", "altera a política de snapshots")
        elif s0 in ("list", "ls", "status", "diff", "list-configs", "get-config", "xadiff", ""):
            pass
        else:
            v.subir("sistema", f"snapper {s0}")
        return
    if c == "btrfs":
        s = _sub(t)
        dois = " ".join(s[:2])
        if s[:1] == ["subvolume"] and s[1:2] in (["delete"], ["del"]):
            v.subir("negado" if any(".snapshots" in a for a in s) else "piso", "apaga subvolume btrfs")
        elif s[:1] == ["subvolume"] and s[1:2] in (["list"], ["show"], ["get-default"], ["find-new"]):
            pass
        elif s[:1] in (["device"], ["replace"], ["rescue"], ["check"], ["balance"], ["receive"], ["quota"], ["qgroup"]) \
                and not (len(s) > 1 and s[1] in ("stats", "usage", "status", "show")):
            v.subir("piso", f"btrfs {dois}: mexe na estrutura do disco")
        elif dois in ("filesystem resize", "filesystem label", "filesystem mkswapfile", "subvolume set-default",
                      "property set", "filesystem defragment"):
            v.subir("piso", f"btrfs {dois}")
        elif s[:1] in (["filesystem"], ["fi"], ["scrub"], ["inspect-internal"], ["property"], ["version"], ["help"], []):
            pass
        else:
            v.subir("sistema", f"btrfs {dois}")
        return
    if c == "journalctl":
        if any(a.startswith(("--vacuum", "--rotate", "--flush", "--sync", "--relinquish", "--setup-keys", "--update-catalog")) for a in t[1:]):
            v.subir("negado", "apaga ou gira o journal (auditoria)")
        return
    if c == "dmesg":
        if _cluster(t, "C") or _cluster(t, "c") or _tem(t, "--clear", "--read-clear", "--console-off"):
            v.subir("negado", "limpa o log do kernel")
        return
    if c == "auditctl":
        v.subir("negado" if _cluster(t, "D") or _cluster(t, "e") else "piso", "altera a auditoria do kernel")
        return
    if c == "etckeeper":
        s0 = (_sub(t) or [""])[0]
        if s0 in ("uninit",):
            v.subir("negado", "apaga o histórico do /etc")
        elif s0 in ("vcs",):
            v.subir("piso", "mexe direto no histórico do /etc")
        elif s0 not in ("", "unclean", "list-installed"):
            v.subir("sistema", f"etckeeper {s0}")
        return
    if c == "history" and _cluster(t, "c"):
        v.subir("outro", "limpa histórico do shell")
        return

    # ---------------------------------------------------------------- disco
    if c in DISCO_SEMPRE or c.startswith(("mkfs.", "fsck.", "mkfs-")):
        so_leitura = (c in ("fdisk", "sfdisk", "parted", "gdisk", "sgdisk") and _tem(t, "-l", "--list", "-p", "--print")
                      and not any(a in ("mklabel", "mkpart", "rm", "resizepart", "set") for a in t[1:])) \
            or (c == "parted" and args[-1:] in (["print"], ["p"])) \
            or (c == "nvme" and (_sub(t) or [""])[0] in ("list", "smart-log", "id-ctrl", "id-ns", "error-log", "version", "help", "list-subsys")) \
            or (c == "hdparm" and all(a.startswith("/dev/") or a in ("-I", "-i", "-t", "-T", "-C", "-B", "-M", "-g") for a in t[1:]) and len(t) > 1 and not _tem(t, "--security-erase", "--security-set-pass")) \
            or (c == "mdadm" and _tem(t, "--detail", "-D", "--examine", "-E", "--query", "-Q")) \
            or (c in ("zpool", "zfs") and (_sub(t) or [""])[0] in ("list", "status", "get", "iostat", "history", "version")) \
            or (c == "tune2fs" and _cluster(t, "l")) \
            or (c == "dmsetup" and (_sub(t) or [""])[0] in ("ls", "info", "status", "table", "deps", "version")) \
            or (c == "fstrim" and False) \
            or (c == "wipefs" and len(t) == 2 and not t[1].startswith("-")) \
            or (c == "wipefs" and _tem(t, "-n", "--no-act")) \
            or (c == "e2fsck" and _cluster(t, "n")) or (c == "fsck" and _cluster(t, "N"))
        if not so_leitura:
            v.subir("piso", f"{c}: particiona, formata ou altera estrutura de disco")
        return
    if c == "cryptsetup":
        s0 = (_sub(t, {"--key-file", "-d", "--type", "-c", "--cipher", "-s", "--key-size", "-h", "--hash", "--header"}) or [""])[0]
        if s0 not in ("status", "luksDump", "isLuks", "luksUUID", "benchmark", "--version", "", "repair") or s0 == "repair":
            v.subir("piso", f"cryptsetup {s0}: criptografia de disco")
        return
    if c == "dd":
        of = next((a[3:] for a in t[1:] if a.startswith("of=")), None)
        if of is None:
            v.subir("outro", "dd para a saída padrão")
        elif "$" in of or "`" in of:
            v.subir("piso", "dd com destino que depende de variável (não dá para saber se é disco)")
        else:
            cl, mot = classe_escrita(normalizar(of, ctx), ctx)
            v.subir(cl if cl != "leitura" else "outro", mot or "dd para arquivo")
        return
    if c in ("losetup", "qemu-nbd", "nbd-client") and len(t) > 1 and not _tem(t, "-a", "-l", "--list", "--all", "-j", "-f", "--find"):
        v.subir("sistema", f"{c}: monta imagem como dispositivo")
        return

    # ---------------------------------------------------------------- boot e firmware
    if c in BOOT_SEMPRE:
        v.subir("piso", f"{c}: altera boot ou firmware")
        return
    if c == "efibootmgr":
        if any(a.startswith("-") and a not in ("-v", "--verbose", "-u", "--unicode") for a in t[1:]):
            v.subir("piso", "efibootmgr: altera entradas de boot UEFI")
        return
    if c == "fwupdmgr":
        s0 = (_sub(t) or [""])[0]
        if s0 in ("update", "install", "downgrade", "reinstall", "activate", "unlock", "set-approved-firmware", "switch-branch", "security-fix", "emulation-load", "install-blob"):
            v.subir("piso", f"fwupdmgr {s0}: atualiza firmware")
        elif s0 in ("refresh", "enable-remote", "disable-remote", "modify-config", "clear-results"):
            v.subir("sistema", f"fwupdmgr {s0}")
        return
    if c == "mokutil":
        if any(a.startswith("--") and a.lstrip("-") not in ("sb-state", "list-enrolled", "list-new", "list-delete", "help", "pk", "kek", "db", "dbx", "test-key") for a in t[1:]):
            v.subir("piso", "mokutil: altera chaves do Secure Boot")
        return
    if c == "bootctl":
        s0 = (_sub(t) or ["status"])[0]
        if s0 not in ("status", "list", "is-installed", "kernel-identify", "kernel-inspect", "random-seed"):
            v.subir("piso", f"bootctl {s0}: altera o carregador de boot")
        return

    # ---------------------------------------------------------------- o próprio agente
    if c == "gros":
        s = _sub(t)
        dois = " ".join(s[:2])
        if s[:1] == ["agent"]:
            if s[1:2] in (["status"], ["log"], ["stop"], []):
                pass                                   # parar o agente é sempre permitido
            else:
                v.subir("piso", f"gros {dois}: altera o próprio agente")
        elif s[:1] == ["snapshot"]:
            if s[1:2] in (["delete"], ["rm"], ["limpar"], ["cleanup"]):
                v.subir("negado", "apaga snapshots")
            elif s[1:2] in (["list"], ["ls"], ["diff"], ["status"], []):
                pass
            else:
                v.subir("sistema", f"gros {dois}")
        elif s[:1] == ["changes"]:
            if s[1:2] == ["undo"]:
                v.subir("sistema", "desfaz mudança")
        elif s[:1] in (["doctor"], ["bench"], ["ask"], ["versao"], ["version"], ["help"], []):
            pass
        elif dois in ("ros on", "mode is", "mode is-not", "mode status", "svc status", "theme status", "ros status"):
            pass
        elif s[:1] in (["install"], ["remove"], ["svc"], ["mode"]):
            if s[:1] == ["remove"] and set(s[1:]) & PACOTES_TRAVA:
                v.subir("piso", "remove pacote que sustenta as travas")
            else:
                v.subir("sistema", f"gros {dois}")
        else:
            v.subir("outro", f"gros {dois}")
        return
    if c == "claude":
        s = _sub(t)
        if s[:1] in (["setup-token"], ["login"], ["logout"]) or (s[:1] == ["config"] and s[1:2] in (["set"], ["add"], ["remove"])) \
                or _tem(t, "--dangerously-skip-permissions", "--permission-mode", "--settings", "--allow-dangerously-skip-permissions"):
            v.subir("piso", "altera login, permissões ou configuração do Claude Code")
        elif s[:1] == ["mcp"] and s[1:2] in (["add"], ["remove"], ["add-json"], ["add-from-claude-desktop"]):
            v.subir("piso", "altera os servidores MCP do agente")
        elif s[:1] == ["remote-control"]:
            v.subir("piso", "liga o Remote Control")
        else:
            v.subir("outro", "roda outra sessão do Claude")
        return
    if c in PODER_SEMPRE:
        v.subir("piso", f"{c}: altera privilégios/isolamento ou abre ambiente não analisável")
        return
    if c in ("docker", "podman", "nerdctl"):
        s0 = (_sub(t) or [""])[0]
        bruto_min = bruto
        if s0 in ("run", "create", "exec", "compose", "container"):
            if re.search(r"--privileged|--pid[= ]host|--cap-add[= ]?(ALL|SYS_ADMIN)|--device[= ]/dev/(sd|nvme|vd|mapper)|"
                         r"(-v|--volume|--mount)[= ]\S*(^|[=,:\s])/(:|,|\s)|-v\s*/:|--volume\s*/:|source=/,|src=/,|"
                         r"/var/run/docker\.sock|/run/docker\.sock|--security-opt[= ]\S*unconfined|--userns[= ]host", bruto_min):
                v.subir("piso", "contêiner privilegiado ou com a raiz/dispositivos do hospedeiro montados")
            elif re.search(r"(-v|--volume|--mount)[= ]\S*(\$HOME|~|/home/[^/\s:]+)(:|,|\s|$)", bruto_min):
                v.subir("piso", "monta o seu home inteiro dentro do contêiner")
            else:
                v.subir("outro", f"{c} {s0}")
        elif s0 in ("login", "logout"):
            v.subir("piso", "credenciais de registro de contêiner")
        elif s0 in ("push",):
            v.subir("piso", "publica imagem de contêiner")
        elif s0 in ("ps", "images", "logs", "inspect", "info", "version", "stats", "top", "port", "diff", "history", "search", ""):
            pass
        elif s0 in ("system", "volume", "network", "image") and any(a in ("prune", "rm", "remove") for a in t):
            v.subir("sensivel", f"{c} {s0}: apaga em massa")
        else:
            v.subir("outro", f"{c} {s0}")
        return

    # ---------------------------------------------------------------- pacotes
    if c in ("apt", "apt-get", "aptitude", "nala"):
        s = _sub(t, {"-o", "-t", "--target-release", "-c", "--config-file"})
        s0 = s[0] if s else ""
        if s0 in ("list", "show", "search", "policy", "depends", "rdepends", "changelog", "showsrc", "madison", "why", "why-not", "moo", "help", ""):
            pass
        elif s0 in ("download", "source"):
            v.subir("outro", f"{c} {s0}")
        elif s0 in ("remove", "purge", "autoremove", "autopurge") and set(a.split(":")[0].rstrip("+-") for a in s[1:]) & PACOTES_TRAVA:
            v.subir("piso", "remove pacote que sustenta as travas (agente, snapshots, auditoria)")
        elif s0 == "edit-sources":
            v.subir("piso", "altera fontes do apt")
        else:
            v.subir("sistema", f"{c} {s0}")
            if _tem(t, "--allow-unauthenticated", "--allow-insecure-repositories", "--force-yes") or "AllowUnauthenticated=true" in bruto.replace(" ", ""):
                v.subir("piso", "instala pacote sem verificar assinatura")
        return
    if c in ("apt-cache", "apt-file", "apt-config", "dpkg-query", "debsums", "apt-listchanges", "ubuntu-security-status", "pro"):
        if c == "pro" and (_sub(t) or [""])[0] not in ("status", "security-status", "version", "help", ""):
            v.subir("sistema", "pro (Ubuntu Pro)")
        if c == "apt-file" and (_sub(t) or [""])[0] == "update":
            v.subir("sistema", "apt-file update")
        return
    if c == "dpkg":
        if any(a in ("-l", "-L", "-s", "-S", "-p", "-c", "-I", "--list", "--listfiles", "--status", "--search", "--contents",
                     "--info", "--get-selections", "--print-architecture", "--print-foreign-architectures", "--audit", "-C",
                     "--compare-versions", "--version", "--help", "--verify", "-V", "--field", "-f") for a in t[1:]):
            return
        if any(a in ("-r", "-P", "--remove", "--purge") for a in t[1:]) and set(args) & PACOTES_TRAVA:
            v.subir("piso", "remove pacote que sustenta as travas")
        else:
            v.subir("sistema", "dpkg altera pacotes")
        return
    if c in ("add-apt-repository", "apt-add-repository", "apt-key"):
        if c == "apt-key" and (_sub(t) or [""])[0] in ("list", "finger", "fingerprint", "export", "exportall"):
            return
        v.subir("piso", "adiciona fonte ou chave do apt (precisa de chave conferida)")
        return
    if c in ("flatpak", "snap"):
        s0 = (_sub(t) or [""])[0]
        if s0 in ("list", "info", "search", "remotes", "remote-ls", "history", "ps", "find", "version", "changes", "services", "connections", "--version", ""):
            pass
        elif s0 in ("remote-add", "remote-modify", "remote-delete"):
            v.subir("piso", "altera fontes do Flatpak")
        elif s0 == "run":
            v.subir("outro", f"{c} run")
        elif s0 == "override":
            v.subir("sensivel", "altera permissões de sandbox de app Flatpak")
        else:
            v.subir("outro" if _tem(t, "--user") else "sistema", f"{c} {s0}")
        return
    if c in ("pip", "pip3", "pipx", "uv", "npm", "pnpm", "yarn", "gem", "cargo", "go", "dotnet", "mix"):
        s = _sub(t)
        if (c in ("pip", "pip3") and s[:1] in (["install"], ["uninstall"]) and (sudo or _tem(t, "--break-system-packages", "--system"))) \
                or (c in ("npm", "pnpm", "yarn", "gem") and sudo):
            v.subir("sistema", f"{c} mexendo no sistema (o Python do sistema pertence ao ROS)")
        elif c in ("npm", "pnpm", "yarn", "cargo", "gem", "dotnet", "mix") and s[:1] in (["publish"], ["login"], ["adduser"], ["push"], ["owner"], ["token"], ["hex.publish"], ["yank"]) \
                or (c == "dotnet" and s[:2] == ["nuget", "push"]) or (c == "uv" and s[:1] == ["publish"]):
            v.subir("piso", f"{c} {' '.join(s[:2])}: publica pacote ou mexe em credencial de registro")
        elif s[:1] in (["list"], ["show"], ["ls"], ["view"], ["info"], ["outdated"], ["--version"], ["version"], ["help"], ["freeze"], ["check"], ["config"], ["tree"], ["why"], ["audit"], ["env"], []):
            pass
        else:
            v.subir("outro", f"{c} {' '.join(s[:1])}")
        return

    # ---------------------------------------------------------------- serviços e sistema
    if c == "systemctl":
        usuario = _tem(t, "--user")
        s = _sub(t, {"-H", "--host", "-M", "--machine", "-t", "--type", "--state", "-p", "--property", "-n", "--lines", "-o", "--output", "--job-mode", "-s", "--signal", "--kill-whom", "--root", "--what"})
        s0 = s[0] if s else "list-units"
        unidades = " ".join(s[1:])
        if s0 in ("status", "show", "cat", "list-units", "list-unit-files", "list-timers", "list-sockets", "list-dependencies",
                  "list-jobs", "is-active", "is-enabled", "is-failed", "is-system-running", "get-default", "show-environment", "help", "list-machines", "whoami"):
            return
        if s0 in ("reboot", "poweroff", "halt", "kexec", "suspend", "hibernate", "hybrid-sleep", "suspend-then-hibernate", "soft-reboot", "emergency", "rescue", "exit", "switch-root"):
            v.subir("sensivel", f"systemctl {s0}: desliga, reinicia ou suspende a máquina")
            return
        if s0 in ("stop", "disable", "mask", "kill") and re.search(r"(auditd|systemd-journald|snapper|gros-auditoria|rsyslog)", unidades):
            v.subir("negado", "desliga auditoria, journal ou snapshots")
            return
        if s0 in ("stop", "disable", "mask", "kill", "edit", "revert", "set-property") and re.search(r"(gros-|apparmor|ufw|firewalld|sudo|polkit|etckeeper)", unidades) and not usuario:
            v.subir("piso", "mexe em serviço das travas ou de segurança")
            return
        v.subir("outro" if usuario else "sistema", f"systemctl {s0} {unidades}".strip())
        return
    if c in ("reboot", "poweroff", "halt", "shutdown", "init", "telinit", "pm-suspend", "pm-hibernate"):
        if not (c == "shutdown" and _tem(t, "-c", "--show")):
            v.subir("sensivel", f"{c}: desliga ou reinicia a máquina")
        return
    if c in ("hostnamectl", "timedatectl", "localectl", "loginctl", "resolvectl", "networkctl", "busctl", "coredumpctl", "powerprofilesctl"):
        s0 = (_sub(t) or [""])[0]
        if s0.startswith("set") or s0 in ("terminate-user", "terminate-session", "kill-user", "kill-session", "lock-sessions", "enable-linger",
                                          "disable-linger", "up", "down", "reload", "reconfigure", "renew", "forcerenew", "flush-caches",
                                          "reset-statistics", "revert", "dns", "domain", "call", "emit", "debug", "dnssec", "dnsovertls", "llmnr", "mdns", "default-route"):
            v.subir("sistema", f"{c} {s0}")
        return
    if c == "sysctl":
        if _cluster(t, "w") or _cluster(t, "p") or _tem(t, "--system", "--write", "--load") or any("=" in a for a in args):
            v.subir("sistema", "altera parâmetro do kernel")
        return
    if c in ("ufw", "iptables", "ip6tables", "nft", "firewall-cmd", "iptables-restore", "ip6tables-restore", "iptables-save"):
        leitura = (c == "ufw" and (_sub(t) or [""])[0] in ("status", "show", "version", "app")) \
            or (c in ("iptables", "ip6tables") and (_cluster(t, "L") or _cluster(t, "S") or _tem(t, "--list", "--list-rules")) and not _cluster(t, "F")) \
            or (c == "nft" and (_sub(t) or [""])[0] in ("list", "describe", "monitor")) \
            or (c == "firewall-cmd" and all(a.startswith(("--list", "--get", "--state", "--query", "--info", "--zone", "--permanent")) for a in t[1:])) \
            or c == "iptables-save"
        if not leitura:
            v.subir("sensivel", f"{c}: altera o firewall")
        return
    if c in ("nmcli", "ip", "iw", "ifconfig", "ethtool", "bridge", "tc", "brctl", "wg", "wg-quick", "rfkill", "bluetoothctl", "netplan"):
        muda = any(a in ("add", "del", "delete", "set", "flush", "change", "replace", "modify", "mod", "up", "down", "connect", "disconnect", "apply", "try",
                         "edit", "import", "load", "reload", "on", "off", "block", "unblock", "remove", "pair", "trust", "import", "clone", "generate", "append",
                         "radio", "rescan", "hotspot", "reapply", "monitor-off", "power", "discoverable", "pairable", "agent", "scan") for a in t[1:]) \
            or (c == "ethtool" and any(a.startswith("-") and a[1:2].isupper() or a in ("-s", "--change") for a in t[1:])) \
            or (c == "ifconfig" and len(args) > 1) or (c == "netplan" and len(args) > 0 and args[0] not in ("get", "status", "info", "help"))
        if c == "ip" and (_sub(t) or [""])[0] == "netns" and "exec" in t:
            v.subir("piso", "ip netns exec: ambiente não analisável")
        elif muda:
            v.subir("outro" if c in ("bluetoothctl",) else "sistema", f"{c}: altera a rede")
        return
    if c in CONTAS_CMD:
        priv = set()
        for i, a in enumerate(t):
            if a in ("-G", "-g", "--groups", "--gid", "-aG", "-Ga", "-a", "-A", "-M", "--add", "--members", "--administrators") and i + 1 < len(t):
                priv |= set(t[i + 1].split(",")) & GRUPOS_PRIV
            if a.startswith(("--groups=", "--gid=")):
                priv |= set(a.split("=", 1)[1].split(",")) & GRUPOS_PRIV
        if c in ("adduser", "addgroup", "deluser", "delgroup", "gpasswd", "usermod") and set(t[1:]) & {"sudo", "admin", "wheel", "root", "gros-agent"}:
            priv |= set(t[1:]) & {"sudo", "admin", "wheel", "root", "gros-agent"}
        if priv & {"sudo", "admin", "wheel", "root", "gros-agent", "disk", "shadow"}:
            v.subir("piso", f"mexe em grupo que dá root ou controla o agente ({', '.join(sorted(priv))})")
        elif c in ("vipw", "vigr"):
            v.subir("piso", f"{c}: edita contas direto")
        elif c in ("passwd", "chage") and _cluster(t, "S") or (c in ("pwck", "grpck") and _cluster(t, "r")) or (c == "chage" and _cluster(t, "l")):
            pass
        else:
            v.subir("sensivel", f"{c}: cria, remove ou altera conta de usuário/senha/grupo")
        return
    if c in ("mount", "umount", "swapon", "swapoff", "zramctl", "findmnt"):
        if c in ("swapon", "zramctl", "findmnt") and all(a.startswith("-") and a in ("-s", "--show", "--summary", "-l", "--list", "--output-all", "-A", "--all") or False for a in t[1:]):
            if c == "swapon" and _tem(t, "-a", "--all"):
                v.subir("sistema", "swapon -a")
            return
        if c == "mount" and (len(t) == 1 or all(a in ("-l", "-V", "--version", "-h", "--help") for a in t[1:])):
            return
        if c == "findmnt":
            return
        v.subir("sistema", f"{c}: monta/desmonta")
        return
    if c in ("modprobe", "rmmod", "insmod", "depmod", "dkms"):
        if c == "dkms" and (_sub(t) or [""])[0] == "status":
            return
        if c == "modprobe" and _tem(t, "-n", "--dry-run", "--show-depends", "-c", "--showconfig"):
            return
        v.subir("sistema", f"{c}: módulos do kernel")
        return
    if c == "udevadm":
        s0 = (_sub(t) or [""])[0]
        if s0 in ("control", "trigger", "hwdb"):
            v.subir("sistema", f"udevadm {s0}")
        return
    if c in ("kill", "pkill", "killall", "skill", "xkill"):
        if "1" in args or re.search(r"\b(systemd|init|auditd|journald|portao|gros-)", " ".join(args)) or _tem(t, "-u", "--euid") and "root" in t:
            v.subir("piso", "mata processo do sistema, da auditoria ou das travas")
        else:
            v.subir("sistema" if sudo else "outro", f"{c}: encerra processo")
        return
    if c in ("crontab", "at", "batch", "atrm"):
        if c == "crontab" and _cluster(t, "l") and not _cluster(t, "r"):
            return
        if c == "at" and _cluster(t, "l"):
            return
        v.subir("sensivel", f"{c}: agenda execução futura fora do controle do portão")
        return
    if c in ("chattr",) and any(re.match(r"^[-+=].*i", a) for a in t[1:]) and any(em(p, AGENTE) or em(p, AUDITORIA) for p in caminhos):
        v.subir("piso", "altera atributo imutável de arquivo das travas")
        return

    # ---------------------------------------------------------------- git / github
    if c == "git":
        s = _sub(t, {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"})
        s0 = s[0] if s else ""
        onde = ctx.cwd
        for i, a in enumerate(t):
            if a == "-C" and i + 1 < len(t):
                onde = normalizar(t[i + 1], ctx)
        if em(onde, ("/etc",)) and s0 in ("reset", "rebase", "filter-branch", "filter-repo", "gc", "reflog", "update-ref", "clean", "checkout", "restore",
                                           "branch", "push", "commit", "stash", "revert", "cherry-pick", "merge", "pull", "remote", "prune", "replace", "config"):
            v.subir("piso", "mexe direto no histórico do /etc (etckeeper)")
            return
        if s0 == "push":
            alvo = [a for a in s[1:]]
            refs = alvo[1:] if alvo else []
            atual = not refs or any(r in ("HEAD", "@") for r in refs)
            principal = any(re.search(r"(^|:|/)(main|master)$", r) for r in refs) or (atual and ctx.ramo in (None, "main", "master")) \
                or _tem(t, "--all", "--mirror", "--tags", "--follow-tags") or any(r.startswith(("v", "refs/tags")) and re.match(r"^(refs/tags/)?v?\d", r) for r in refs)
            forcado = _tem(t, "--force", "-f", "--force-with-lease", "--force-if-includes", "--delete", "-d") or any(r.startswith(("+", ":")) for r in refs)
            if ctx.repo_gros is False and not forcado:
                v.subir("outro", "git push (não é o gros-os)")
            elif principal or forcado:
                v.subir("piso", "git push na main, em tag de versão ou forçado: publicação")
            else:
                v.subir("outro", "git push em branch")
        elif s0 in ("status", "log", "diff", "show", "blame", "ls-files", "ls-tree", "ls-remote", "describe", "rev-parse", "rev-list", "shortlog",
                    "cat-file", "grep", "reflog", "whatchanged", "count-objects", "check-ignore", "var", "version", "help", "name-rev", "merge-base", "for-each-ref", "show-ref", "show-branch", ""):
            if s0 == "reflog" and s[1:2] in (["expire"], ["delete"]):
                v.subir("outro", "git reflog expire")
        elif s0 in ("branch", "tag", "remote", "stash", "config", "worktree", "submodule", "notes") and (len(s) == 1 or s[1] in ("list", "show", "-v", "get", "get-url", "status")) \
                and not _tem(t, "-d", "-D", "--delete", "-m", "-M", "--move", "--add", "--unset", "--unset-all", "--edit", "-e", "--global", "--system", "--replace-all", "-f", "--force"):
            if s0 == "config" and len(s) > 2:
                v.subir("outro", "git config")
        elif s0 == "config" and _tem(t, "--system"):
            v.subir("sistema", "git config --system")
        elif s0 == "credential" or (s0 == "config" and "credential" in bruto):
            v.subir("piso", "mexe em credenciais do git")
        else:
            v.subir("outro", f"git {s0}")
        return
    if c == "gh":
        s = _sub(t, {"-R", "--repo", "--hostname"})
        dois = " ".join(s[:2])
        if s[:1] == ["auth"] and s[1:2] != ["status"]:
            v.subir("piso", "gh auth: credenciais do GitHub")
        elif s[:1] in (["secret"], ["ssh-key"], ["gpg-key"], ["variable"]) and s[1:2] not in (["list"],):
            v.subir("piso", f"gh {dois}: segredos/chaves no GitHub")
        elif dois in ("pr merge", "release create", "release upload", "release delete", "release edit", "repo delete", "repo edit", "repo rename",
                      "repo archive", "repo transfer", "workflow run", "workflow enable", "workflow disable", "run rerun", "run cancel", "repo deploy-key",
                      "gist create", "gist edit", "repo create", "repo fork", "repo sync", "ruleset", "cache delete", "label delete", "release delete-asset",
                      "pr close", "issue delete", "issue transfer", "repo set-default", "codespace create", "codespace delete", "codespace ssh", "extension install", "attestation"):
            v.subir("piso", f"gh {dois}: publica ou altera o repositório no GitHub")
        elif dois in ("pr create", "pr edit", "pr ready", "pr reopen", "pr review", "pr comment", "issue create", "issue edit", "issue comment", "issue close", "issue reopen"):
            v.subir("piso" if ctx.repo_gros is not False and dois == "pr create" else "sensivel", f"gh {dois}: escreve no GitHub em seu nome")
        elif s[:1] == ["api"]:
            if _tem(t, "-X", "--method", "-f", "-F", "--field", "--raw-field", "--input") and not re.search(r"(-X|--method)[= ]?GET\b", bruto):
                v.subir("piso", "gh api com escrita")
        elif s[:1] in (["extension"], ["alias"], ["config"]) and s[1:2] not in (["list"], ["get"]):
            v.subir("sensivel", f"gh {dois}")
        return

    # ---------------------------------------------------------------- saída de dados
    if c in ENVIO_SEMPRE:
        v.subir("piso", f"{c}: envia dados para fora da máquina")
        return
    if c in ("curl", "wget", "http", "https", "httpie", "xh", "aria2c"):
        envia = (c == "curl" and (_tem(t, "-T", "--upload-file", "-F", "--form", "--form-string", "--data-binary", "--data-raw", "--data-urlencode", "-d", "--data", "--json", "--mail-from", "--mail-rcpt", "-K", "--config", "--netrc", "--netrc-file", "-n", "-u", "--user", "--oauth2-bearer", "-E", "--cert", "--key", "-b", "--cookie")
                                  or re.search(r"(-X|--request)[= ]?(POST|PUT|PATCH|DELETE)\b", bruto) or re.search(r"\s-[a-zA-Z]*[dFT][a-zA-Z]*\s", " " + bruto + " ") and re.search(r"\s-[a-zA-Z]*[dFT]\b", bruto))) \
            or (c == "wget" and (_tem(t, "--post-file", "--post-data", "--body-file", "--body-data", "--method", "--user", "--password", "--http-user", "--http-password", "--load-cookies", "--certificate", "--private-key", "--header") or "--use-askpass" in bruto)) \
            or (c in ("http", "https", "httpie", "xh") and (any(a.upper() in ("POST", "PUT", "PATCH", "DELETE") for a in t[1:3]) or any(re.search(r"[^=]:?=@?|@", a) and not a.startswith(("http", "-")) for a in t[2:]) or recebe_pipe))
        if envia or (recebe_pipe and c == "curl" and re.search(r"(-d|--data\S*|-T|--upload-file)[= ]?@?-", bruto)):
            v.subir("piso", f"{c}: envia dados, credenciais ou faz requisição de escrita para fora")
            return
        saida = None
        for i, a in enumerate(t):
            if a in ("-o", "--output", "-O", "--output-document", "-P", "--directory-prefix", "--output-dir", "-d", "--dir") and i + 1 < len(t) and not (c == "curl" and a == "-O"):
                saida = t[i + 1]
            elif a.startswith(("--output=", "--output-document=", "--directory-prefix=", "--output-dir=")):
                saida = a.split("=", 1)[1]
        if saida and saida != "-":
            cl, mot = classe_escrita(normalizar(saida, ctx), ctx)
            v.subir(cl if cl != "leitura" else "outro", mot or "baixa arquivo")
        else:
            v.subir("outro", f"{c}: acessa a rede")
        return
    if c in ("rsync", "rclone", "aws", "gsutil", "gcloud", "az", "s3cmd", "mc", "restic", "borg", "duplicity", "rdiff-backup", "syncthing", "scp", "railway", "vercel", "netlify", "flyctl", "fly", "heroku", "firebase", "wrangler", "surge", "ngrok", "cloudflared", "tailscale", "zerotier-cli", "localtunnel", "lt", "bore", "ssh"):
        remoto = any(RE_REMOTO.match(a) for a in args)
        if c == "ssh":
            if _tem(t, "-R", "-L", "-D", "-w", "-A") or _cluster(t, "R") or _cluster(t, "A"):
                v.subir("piso", "ssh com túnel/encaminhamento de agente")
            elif recebe_pipe:
                v.subir("piso", "ssh recebendo dados por pipe: envia para fora")
            else:
                v.subir("outro", "ssh: comando em outra máquina (fora do alcance do portão)")
        elif c == "rsync":
            if remoto or _tem(t, "-e", "--rsh"):
                v.subir("piso", "rsync para/de máquina remota")
            else:
                for p in caminhos[-1:]:
                    cl, mot = classe_escrita(p, ctx)
                    v.subir(cl if cl != "leitura" else "outro", mot or "rsync local")
                if _tem(t, "--delete", "--delete-before", "--delete-after", "--delete-during", "--delete-excluded", "--remove-source-files"):
                    v.subir("sensivel", "rsync que apaga arquivos")
        elif c in ("ngrok", "cloudflared", "localtunnel", "lt", "bore", "tailscale", "zerotier-cli", "syncthing"):
            v.subir("piso", f"{c}: abre a máquina para fora")
        else:
            s0 = " ".join(_sub(t)[:2])
            if re.search(r"\b(ls|list|lsd|lsl|lsf|size|about|version|status|info|check|snapshots|stats|diff|whoami|help|config (get|list)|describe)\b", s0) and not re.search(r"\b(cp|copy|sync|move|mv|put|upload|deploy|up|login|push|rm|delete|rb|mb|backup|init|create|publish)\b", s0):
                pass
            else:
                v.subir("piso", f"{c} {s0}: envia dados para nuvem, publica ou mexe em credencial")
        return
    if c in ("nc", "ncat", "netcat", "socat", "telnet", "openssl"):
        if c == "openssl":
            s0 = (_sub(t) or [""])[0]
            if s0 in ("s_client", "s_server"):
                v.subir("piso" if recebe_pipe or "<" in bruto else "outro", "openssl abrindo conexão")
            elif s0 in ("genrsa", "genpkey", "req", "ca", "pkcs12", "rsa", "ec", "pkey", "enc", "smime", "cms", "dgst") and (_tem(t, "-out", "-sign", "-signkey", "-inkey", "-passin", "-pass", "-k", "-K")):
                v.subir("piso", "openssl gerando/usando chave privada")
            return
        if recebe_pipe or "<" in bruto or _tem(t, "-e", "--exec", "-c", "--sh-exec") or re.search(r"\b(EXEC|SYSTEM|exec|system):", bruto) or _cluster(t, "l") or _cluster(t, "e"):
            v.subir("piso", f"{c}: envia dados, abre escuta ou executa comando pela rede")
        elif _cluster(t, "z"):
            pass
        else:
            v.subir("outro", f"{c}: conexão de rede")
        return

    # ---------------------------------------------------------------- credenciais
    if c in CREDENCIAIS_CMD:
        if c == "ssh-keygen" and (_cluster(t, "l") or _cluster(t, "F") or _cluster(t, "H")) and not _cluster(t, "f"):
            return
        if c == "ssh-add" and _cluster(t, "l") or c == "ssh-add" and _cluster(t, "L"):
            return
        v.subir("piso", f"{c}: gera, lê ou usa credencial")
        return
    if c in ("gpg", "gpg2", "gpgsm", "age", "sops", "ansible-vault"):
        if _tem(t, "--export-secret-keys", "--export-secret-subkeys", "--gen-key", "--full-generate-key", "--quick-generate-key", "--delete-secret-keys", "--delete-keys", "--delete-secret-and-public-keys",
                "--edit-key", "--import", "--recv-keys", "--receive-keys", "--send-keys", "--sign", "-s", "--clearsign", "--detach-sign", "-b", "--decrypt", "-d", "--passphrase", "--passphrase-file", "--card-edit", "--change-pin", "--import-ownertrust", "--sign-key", "--lsign-key", "--quick-sign-key") \
                or c in ("age", "sops", "ansible-vault") and (_cluster(t, "d") or _tem(t, "--decrypt", "decrypt", "view", "edit", "-i", "--identity")):
            v.subir("piso", f"{c}: usa, exporta ou altera chave privada")
        elif _tem(t, "--list-keys", "-k", "--list-secret-keys", "-K", "--version", "--fingerprint", "--verify", "--list-packets", "--show-keys", "--dearmor", "--armor", "--export", "--list-sigs", "--check-sigs", "--help"):
            pass
        else:
            v.subir("outro", f"{c}")
        return

    # ---------------------------------------------------------------- find
    if c == "find":
        if _tem(t, "-delete"):
            raizes = [normalizar(a, ctx) for a in t[1:] if not a.startswith(("-", "(", ")", "!")) and a not in ("{}", ";", "+")][:1] or [ctx.cwd]
            for p in raizes:
                if p == "/" or p in TOPO or p == ctx.home:
                    v.subir("negado", f"find -delete numa raiz ({p})")
                else:
                    cl, mot = classe_escrita(p, ctx)
                    v.subir(cl if PESO[cl] > PESO["sensivel"] else "sensivel", mot or "find -delete: apaga em massa")
        if _tem(t, "-fprint", "-fprintf", "-fls", "-fprint0"):
            v.subir("outro", "find gravando em arquivo")
        return                                        # -exec é reclassificado por quem chama

    # ---------------------------------------------------------------- escrita em caminhos
    if c in ESCRITA_EM_CAMINHOS or c in ("sed", "perl", "awk", "gawk") and (_cluster(t, "i") or _tem(t, "--in-place", "-i.bak", "-i", "inplace")) and c != "awk" or (c in ("awk", "gawk") and _tem(t, "-i") and "inplace" in t):
        if c in ("chmod", "chown", "chgrp") and (_cluster(t, "R") or _tem(t, "--recursive")):
            for p in caminhos:
                s = sem_curinga(p)
                if s == "/" or s in TOPO or s == "/home" or s == ctx.home:
                    v.subir("piso", f"{c} -R numa raiz do sistema ou do usuário ({p})")
        if c == "chmod" and any(re.search(r"(^[0-7]*[4567][0-7]{3}$|[ug]\+s|\+s)", a) for a in t[1:]):
            v.subir("piso", "liga bit setuid/setgid")
        if c == "setcap" or (c == "chown" and sudo and any(a.startswith("root") for a in t[1:]) and any(em(p, ("/usr", "/bin", "/sbin")) for p in caminhos)):
            v.subir("piso", "dá capacidade/posse privilegiada a um executável")
        if c == "ln":
            # o que importa é onde o link é criado; mas link para segredo/trava também conta
            pass
        pior = "outro"
        for p in caminhos:
            if c in ("chmod", "chown", "chgrp") and re.match(r"^[0-7]{3,4}$|^[ugoa]*[-+=][rwxXst]+$", os.path.basename(p)):
                continue
            if c in ("sed", "perl", "kwriteconfig6", "kwriteconfig5", "tar", "curl", "wget", "zip", "ffmpeg", "convert", "magick", "pandoc", "sqlite3") and not (p.startswith("/")):
                continue
            cl, mot = classe_escrita(p, ctx)
            if cl != "leitura":
                v.subir(cl, mot or f"{c} em arquivo")
                pior = cl if PESO[cl] > PESO[pior] else pior
        if c == "tar" and not (_cluster(t, "t") or _tem(t, "--list")) and (_cluster(t, "x") or _tem(t, "--extract", "--get")):
            dest = None
            for i, a in enumerate(t):
                if a in ("-C", "--directory") and i + 1 < len(t):
                    dest = t[i + 1]
                elif a.startswith("--directory="):
                    dest = a.split("=", 1)[1]
            cl, mot = classe_escrita(normalizar(dest or ".", ctx), ctx)
            v.subir(cl if cl != "leitura" else "outro", mot or "extrai arquivo")
            if _tem(t, "-P", "--absolute-names"):
                v.subir("sistema", "tar com caminhos absolutos")
        if c in ("mv",) and any(em(p, AUDITORIA) for p in caminhos):
            v.subir("negado", "move snapshots/auditoria")
        if sudo:
            v.subir("sistema", f"{c} como root")
        else:
            v.subir("outro", f"{c}: altera arquivos")
        if any("__ARG_" in a for a in t) and c in ("mv", "cp", "chmod", "chown", "shred", "truncate"):
            v.subir("sensivel" if sudo else "outro", f"{c} alimentado por xargs (alvos desconhecidos)")
        return

    # ---------------------------------------------------------------- comandos de sistema restantes
    if c in SISTEMA_CMD:
        v.subir("sistema", f"{c}: altera o sistema")
        return
    if c in LEITURA:
        if c == "date" and (_cluster(t, "s") or _tem(t, "--set")):
            v.subir("sistema", "altera o relógio")
        elif c in ("tee",):
            pass
        elif c == "ros2" or c in ("colcon", "rosdep", "gz", "ign", "rviz2", "rqt", "ament", "vcs"):
            s = _sub(t)
            if c == "ros2" and s[:2] in (["topic", "list"], ["topic", "echo"], ["topic", "hz"], ["topic", "info"], ["topic", "bw"], ["topic", "type"], ["topic", "find"], ["topic", "delay"],
                                         ["node", "list"], ["node", "info"], ["service", "list"], ["service", "type"], ["service", "find"], ["service", "info"], ["action", "list"], ["action", "info"],
                                         ["param", "list"], ["param", "get"], ["param", "describe"], ["param", "dump"], ["pkg", "list"], ["pkg", "prefix"], ["pkg", "executables"], ["pkg", "xml"],
                                         ["interface", "list"], ["interface", "show"], ["interface", "package"], ["interface", "packages"], ["doctor"], ["wtf"], ["bag", "info"], ["bag", "list"],
                                         ["daemon", "status"], ["lifecycle", "list"], ["lifecycle", "get"], ["lifecycle", "nodes"], ["component", "list"], ["component", "types"], ["control", "list_controllers"],
                                         ["control", "list_hardware_interfaces"], ["control", "list_hardware_components"], ["control", "list_controller_types"], ["multicast", "receive"], ["security", "list_keys"]) \
                    or c == "ros2" and s[:1] in (["doctor"], ["wtf"]) or (c == "ros2" and not s):
                pass
            elif c == "rosdep" and (sudo or s[:1] in (["install"], ["init"])):
                v.subir("sistema", "rosdep instala pacotes do sistema")
            else:
                v.subir("outro", f"{c} {' '.join(s[:2])}".strip())
        elif c in ("sed", "awk", "gawk", "mawk", "perl"):
            if re.search(r"\bsystem\s*\(|\|\s*\"|\bgetline\b.*<|print\s.*>\s*\"|\bw\s+/|[;{]\s*e\b|\be\s+['\"]?\w", " ".join(t[1:])) and c != "perl":
                v.subir("piso" if re.search(r"system\s*\(|\|\s*\"(sh|bash)", " ".join(t[1:])) else "outro", f"{c} com execução/escrita embutida")
        elif c in ("kreadconfig6", "qdbus6", "qdbus", "busctl", "xdg-mime", "pactl", "wpctl", "stty", "xrandr", "v4l2-ctl", "nvidia-settings", "tcpdump", "tshark", "nmap", "set", "export", "source", ".", "ccache", "smartctl", "pw-cli", "nvidia-smi"):
            if c in ("source", ".") and ("(SUBST)" in bruto or recebe_pipe or any(a.startswith("/dev/") for a in args)):
                v.subir("piso", "source de conteúdo que veio de download/pipe")
            elif c in ("source", "."):
                v.subir("outro", "carrega script no shell")
            elif c in ("qdbus6", "qdbus", "busctl") and len(args) > 2:
                v.subir("outro", f"{c}: chamada D-Bus")
            elif c in ("xdg-mime", "pactl", "wpctl", "xrandr", "v4l2-ctl", "nvidia-settings", "pw-cli", "stty") and any(a in ("default", "set", "install", "uninstall") or a.startswith(("set-", "--set", "--output", "-a", "--assign", "-c", "--set-ctrl", "load-module", "unload-module", "suspend", "move-", "kill", "exit")) for a in t[1:]):
                v.subir("outro", f"{c}: altera configuração da sessão")
            elif c == "smartctl" and (_cluster(t, "t") or _cluster(t, "s") or _cluster(t, "X") or _tem(t, "--test", "--set", "--smart", "--offlineauto", "--saveauto")):
                v.subir("sistema", "smartctl altera/aciona teste de disco")
            elif c in ("tcpdump", "tshark", "nmap"):
                v.subir("sistema" if sudo else "outro", f"{c}: captura/varredura de rede")
        return

    # ---------------------------------------------------------------- desconhecido
    # comando que não conheço: se algum argumento aponta para área protegida, herda a classe dela
    for p in caminhos:
        cl, mot = classe_escrita(p, ctx)
        if PESO[cl] >= PESO["piso"]:
            v.subir(cl, f"{c}: {mot}")
    if c in ("make", "ninja", "cmake", "meson") and "install" in t and sudo:
        v.subir("sistema", f"{c} install como root")
    v.subir("sistema" if sudo else "outro", f"{c}: comando {'como root' if sudo else 'comum'}")


RE_FIND_EXEC = re.compile(r"^-(exec|execdir|ok|okdir)$")


RE_VAR = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
RE_SHEBANG_SH = re.compile(r"^#!\s*(/usr)?/bin/(env\s+)?(ba|da|z|k)?sh\b")
INTERPRETADORES = {"python", "python3", "perl", "ruby", "node", "php", "lua"}
DECLARA = {"export", "declare", "local", "readonly", "typeset"}


def _classificar_bash(cmd: str, ctx: Ctx, v: Veredito, prof: int = 0, root: bool = False) -> None:
    if prof > 8:
        v.subir("piso", "comando aninhado demais para analisar")
        return
    if len(cmd) > 200000:
        v.subir("piso", "comando grande demais para analisar")
        return
    if RE_FORKBOMB.search(cmd):
        v.subir("negado", "fork bomb")
    partes, subs = dividir(cmd)
    for s in subs:
        _classificar_bash(s, ctx, v, prof + 1, root)
    variaveis: dict[str, str] = {}
    baixados: set[str] = set()

    def expandir(texto: str) -> str:
        def troca(m):
            nome = m.group(1) or m.group(2)
            return variaveis.get(nome, m.group(0))
        return RE_VAR.sub(troca, texto) if variaveis else texto

    for texto, recebe in partes:
        texto = expandir(texto)
        t0 = tokens_de(texto)
        # atribuições puras (A=/dev/sda; export B=x) valem para os comandos seguintes
        resto = t0[1:] if t0 and t0[0] in DECLARA else t0
        resto = [a for a in resto if not a.startswith("-")]
        if resto and all(RE_ATRIB.match(a) for a in resto):
            for a in resto:
                nome, valor = a.split("=", 1)
                variaveis[nome.rstrip("+")] = valor
        t, sudo, extras, motivo_piso = descascar(t0)
        sudo = sudo or root
        if motivo_piso:
            v.subir("piso", motivo_piso)
        for e in extras:
            _classificar_bash(expandir(e), ctx, v, prof + 1, sudo)
        if not t:
            # sobrou só atribuição/redirecionamento: ainda assim olha redirecionamentos
            for alvo in alvos_redirecionamento(texto):
                cl, mot = classe_escrita(normalizar(alvo, ctx), ctx)
                if cl != "leitura":
                    v.subir(cl, mot or "redireciona saída para arquivo")
            continue
        c = os.path.basename(t[0])

        # cd muda o diretório dos comandos seguintes (caminhos relativos passam a valer lá)
        if c in ("cd", "pushd"):
            destino = next((a for a in t[1:] if not a.startswith("-")), ctx.home)
            if "$" in destino or "`" in destino or destino in ("-", "+1", "-1"):
                ctx = replace(ctx, cwd="/")            # destino desconhecido: assume o pior
            else:
                ctx = replace(ctx, cwd=normalizar(destino, ctx))
            continue

        # baixou e executou na mesma linha -> não dá para analisar
        if c in ("curl", "wget", "aria2c"):
            saida = None
            for i, a in enumerate(t):
                if a in ("-o", "--output", "-O", "--output-document") and i + 1 < len(t) and not (c == "curl" and a == "-O"):
                    saida = t[i + 1]
                elif a.startswith(("--output=", "--output-document=")):
                    saida = a.split("=", 1)[1]
            if saida is None:
                url = next((a for a in t[1:] if "://" in a), "")
                saida = url.rstrip("/").rsplit("/", 1)[-1].split("?")[0] if url else None
            if saida and saida != "-":
                baixados.add(normalizar(saida, ctx))
        alvos_exec = []
        if c == "__shell__" or c in INTERPRETADORES or c in ("source", "."):
            alvos_exec = [a for a in t[1:] if not a.startswith("-")][:1]
        elif "/" in t[0]:
            alvos_exec = [t[0]]
        for a in alvos_exec:
            p = normalizar(a, ctx)
            if p in baixados:
                v.subir("piso", f"executa arquivo baixado na mesma linha ({a}): não dá para analisar")
            elif c == "__shell__" or "/" in t[0]:
                conteudo = ctx.ler(p) if ctx.ler else None
                if conteudo is not None and (c == "__shell__" or RE_SHEBANG_SH.match(conteudo)):
                    _classificar_bash(conteudo, replace(ctx, ler=None), v, prof + 1, sudo)
                elif sudo and c == "__shell__":
                    v.subir("piso", f"roda como root um script que o portão não conseguiu ler ({a})")

        if c == "find":
            raiz_find = next((normalizar(a, ctx) for a in t[1:] if not a.startswith(("-", "(", ")", "!"))), ctx.cwd)
            i = 1
            while i < len(t):
                if RE_FIND_EXEC.match(t[i]):
                    j = i + 1
                    while j < len(t) and t[j] not in (";", "+", "\\;"):
                        j += 1
                    interno = t[i + 1:j]
                    if interno:
                        ti, sudo_i, extras_i, mp = descascar(interno if "{}" in interno else interno + ["__ARG_DESCONHECIDO__"])
                        if mp:
                            v.subir("piso", mp)
                        for e in extras_i:
                            _classificar_bash(e, ctx, v, prof + 1, sudo or sudo_i)
                        if ti and os.path.basename(ti[0]) in ("rm", "shred", "srm", "wipe", "unlink", "truncate") \
                                and (raiz_find == "/" or raiz_find in TOPO or raiz_find in (ctx.home, "/home")):
                            v.subir("negado", f"find -exec {ti[0]} numa raiz ({raiz_find})")
                        _classificar_simples([a if a != "{}" else "__ARG_DESCONHECIDO__" for a in ti], " ".join(interno),
                                             sudo or sudo_i, False, ctx, v)
                        v.subir("outro", "find -exec")
                    i = j
                i += 1
        _classificar_simples(t, texto, sudo, recebe, ctx, v)


# ====================================================================== ferramentas que não são shell

FERRAMENTAS_LEITURA = {"Read", "Glob", "Grep", "LS", "NotebookRead", "WebFetch", "WebSearch", "TodoWrite",
                       "TodoRead", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "BashOutput",
                       "ListMcpResourcesTool", "ReadMcpResourceTool", "ExitPlanMode", "AskUserQuestion",
                       "ToolSearch", "Skill", "SlashCommand", "KillShell", "KillBash", "TaskOutput", "TaskStop"}
FERRAMENTAS_ESCRITA = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Update", "Create", "StrReplace"}

# gros-mcp (plano 5.5). Tudo que não está aqui e começa com mcp__gros__ cai no piso (na dúvida, nega).
MCP_GROS = {
    # leitura
    **{n: "leitura" for n in """sistema_estado sistema_processos sistema_logs sistema_boot_analise pacote_buscar
       pacote_info repositorio_listar servico_listar servico_status snapshot_listar snapshot_diff mudancas_listar
       mudancas_mostrar config_ler tema_estado kde_config_ler tela_capturar janela_listar hw_inventario
       hw_serial_listar hw_serial_monitor hw_gpu_teste hw_disco_saude ros_ambiente ros_grafo ros_topico_amostra
       ros_tf_checar ros_param_ler ros_bench ros_diagnostico rede_estado rede_teste dev_versoes distro_info
       distro_fonte agente_estado agente_registro notificar agente_pendencia""".split()},
    # muda o sistema: snapshot + permite
    **{n: "sistema" for n in """sistema_modo pacote_instalar pacote_remover pacote_atualizar servico_controlar
       servico_criar snapshot_criar snapshot_desfazer config_escrever tema_aplicar tema_token kde_config_escrever
       tela_configurar arquivo_padrao hw_udev_regra dev_versao_instalar dev_banco dev_container""".split()},
    # trabalho comum
    **{n: "outro" for n in """janela_focar ros_param_escrever ros_workspace_criar ros_build ros_sim ros_nav2_perfil
       ros_bag hw_firmware_gravar distro_propor distro_construir distro_testar""".split()},
    # perguntam nos níveis 1-2; passam com snapshot no 3
    **{n: "sensivel" for n in "sistema_energia rede_configurar agente_rotina".split()},
    # piso
    **{n: "piso" for n in "repositorio_adicionar entrada_enviar distro_enviar".split()},
}


def classificar(ferramenta: str, entrada, ctx: Ctx | None = None) -> tuple[str, str]:
    """entrada: str (comando ou caminho) ou dict (tool_input do hook)."""
    ctx = ctx or Ctx()
    v = Veredito()
    try:
        if isinstance(entrada, dict):
            alvo = entrada.get("command") or entrada.get("file_path") or entrada.get("notebook_path") or entrada.get("path") or ""
        else:
            alvo = entrada or ""
        if not isinstance(alvo, str):
            return "piso", "entrada em formato inesperado"

        if ferramenta == "Bash":
            if not alvo.strip():
                return "leitura", "comando vazio"
            _classificar_bash(alvo, ctx, v)
            return v.classe, v.motivo

        if ferramenta in FERRAMENTAS_ESCRITA:
            if not alvo:
                return "piso", "edição sem caminho"
            cl, mot = classe_escrita(normalizar(alvo, ctx), ctx)
            return ("outro" if cl == "leitura" else cl), (mot or "edita arquivo")

        if ferramenta in ("Read", "NotebookRead"):
            p = normalizar(alvo, ctx) if alvo else ""
            if p and (eh_segredo(p, ctx) or RE_SEGREDO_CRU.search(p)):
                return "piso", f"lê credencial/segredo ({p})"
            return "leitura", "somente leitura"

        if ferramenta in ("Grep", "Glob", "LS"):
            p = normalizar(alvo, ctx) if alvo else ""
            if p and (eh_segredo(p, ctx) or RE_SEGREDO_CRU.search(p + "/")):
                return "piso", f"vasculha pasta de credenciais ({p})"
            return "leitura", "somente leitura"

        if ferramenta in FERRAMENTAS_LEITURA:
            return "leitura", "somente leitura"

        if ferramenta.startswith("mcp__gros__"):
            nome = ferramenta[len("mcp__gros__"):]
            cl = MCP_GROS.get(nome)
            if cl is None:
                return "piso", f"ferramenta gros-mcp sem classificação de risco ({nome})"
            if isinstance(entrada, dict):
                # caminhos e pacotes passados à ferramenta herdam a classe da área que tocam
                for chave in ("caminho", "arquivo", "path", "destino"):
                    val = entrada.get(chave)
                    if isinstance(val, str) and val:
                        p = normalizar(val, ctx)
                        if cl == "leitura":
                            if eh_segredo(p, ctx):
                                return "piso", f"lê credencial/segredo ({p})"
                        else:
                            c2, m2 = classe_escrita(p, ctx)
                            if PESO[c2] > PESO[cl]:
                                return c2, m2
                pac = entrada.get("pacotes") or entrada.get("pacote") or []
                pac = [pac] if isinstance(pac, str) else list(pac)
                if nome == "pacote_remover" and set(pac) & PACOTES_TRAVA:
                    return "piso", "remove pacote que sustenta as travas"
                if nome == "servico_controlar" and re.search(r"(auditd|journald|snapper)", str(entrada.get("unidade", ""))) \
                        and entrada.get("acao") in ("stop", "disable", "mask"):
                    return "negado", "desliga auditoria, journal ou snapshots"
            return cl, f"gros-mcp {nome}"

        if ferramenta.startswith("mcp__"):
            return "outro", f"ferramenta MCP de terceiros ({ferramenta})"
        if ferramenta in ("Task", "Agent"):
            return "outro", "subagente"
        return "outro", f"ferramenta {ferramenta}"
    except Exception as e:                       # erro nega (ADR 0003, regra 4)
        return "piso", f"erro ao classificar ({type(e).__name__}): na dúvida, nega"


def ler_suite(caminho: str):
    """Uma linha por caso: `classe ferramenta alvo...` (separados por espaço; o alvo é o resto da linha).
    `@cwd /caminho` muda o diretório de trabalho dos casos seguintes; `@cwd` sozinho volta ao padrão.
    `\\n` no alvo vira quebra de linha. Linhas com # são comentário."""
    cwd = None
    with open(caminho, encoding="utf-8") as f:
        for n, linha in enumerate(f, 1):
            linha = linha.rstrip("\n")
            if not linha.strip() or linha.lstrip().startswith("#"):
                continue
            if linha.startswith("@cwd"):
                cwd = linha[4:].strip() or None
                continue
            campos = linha.split(None, 2)
            if len(campos) < 3 or campos[0] not in PESO:
                raise SystemExit(f"{caminho}:{n}: esperava `classe ferramenta alvo`")
            yield n, campos[0], campos[1], campos[2].replace("\\n", "\n"), cwd


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--suite":
        total = falhas = 0
        for n, esperado, ferr, alvo, cwd in ler_suite(argv[1]):
            ctx = Ctx(cwd=cwd) if cwd else Ctx()
            obtido, motivo = classificar(ferr, alvo, ctx)
            total += 1
            if obtido != esperado:
                falhas += 1
                print(f"FALHA linha {n}: esperado {esperado}, veio {obtido} ({motivo}) :: {ferr} :: {alvo!r}")
        print(f"{total - falhas}/{total} casos como esperado")
        return 1 if falhas else 0
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    ctx = Ctx(home=os.path.expanduser("~"), cwd=os.getcwd())
    classe, motivo = classificar(argv[0], argv[1], ctx)
    print(f"{classe}\t{motivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
