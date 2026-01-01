#!/usr/bin/env python3
"""Discos e rede DENTRO da VM de teste, para o caso-discos.py (que traz e chama, como root).

    discos.py fs TIPO USUARIO | apfs USUARIO | luks USUARIO | bitlocker USUARIO | rede PROTOCOLO USUARIO | limpar

A resposta é a última linha: @@{"situacao": "passou" | "falhou" | "falta", "detalhe": ..., "falta": ...}.
Disco é sempre um ARQUIVO em /var/tmp/k38/discos. Quem monta é o udisks, pedido pelo usuário na sessão gráfica dele, sem
senha: o mesmo caminho do Dolphin. Só o que o udisks não faz (criar a imagem, dar a pasta ao usuário) é feito como root.
"""
import hashlib
import json
import os
import pwd
import re
import shutil
import socket
import sys
import tarfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from desktop import na_sessao, rodar  # noqa: E402

TRAB = "/var/tmp/k38/discos"
SENHA_DISCO = "senha-de-laboratorio"          # só dos volumes criados aqui
NOME = "Relatório de ação.txt"                 # acento e espaço: onde montagem mal configurada quebra

# tipo -> (tamanho em MB, comando que formata o arquivo, a raiz nasce do root?)
FS = {
    "ntfs": (64, ["mkfs.ntfs", "-F", "-Q", "-L", "K38"], False),
    "exfat": (64, ["mkfs.exfat", "-L", "K38"], False),
    "fat": (64, ["mkfs.vfat", "-F", "32", "-n", "K38"], False),
    "hfs+": (64, ["mkfs.hfsplus", "-v", "K38"], False),
    "ext4": (64, ["mkfs.ext4", "-q", "-F", "-L", "K38"], True),
    "btrfs": (256, ["mkfs.btrfs", "-q", "-f", "-L", "K38"], True),
    "xfs": (320, ["mkfs.xfs", "-q", "-f", "-L", "K38"], True),
    "f2fs": (128, ["mkfs.f2fs", "-q", "-f", "-l", "K38"], True),
    "udf": (64, ["mkudffs", "--utf8", "--label=K38", "--blocksize=512", "--media-type=hd"], True),
}
# imagem de teste do próprio cryptsetup (tests/bitlk-images), do pacote fonte do Ubuntu, conferido pelo apt
BITLOCKER = ("bitlk-aes-xts-128", "anaconda", "674e3a976927fd62f3fc26df2c695cac75b8d364e3b45393717efa971f16db0f")


class Falhou(Exception):
    pass


class Falta(Exception):
    """A VM não tem a ferramenta (edição, rede)."""


def fazer(args, tempo=120, entrada=None):
    cod, out, err = rodar(args, tempo, entrada)
    if cod == 127:
        raise Falta(args[0])
    if cod != 0:
        raise Falhou(f"{' '.join(args)[:200]} -> {cod}: {(out + err).strip()[-500:]}")
    return out


def pelo_usuario(usuario, *args, tempo=120):
    cod, out, err = na_sessao(usuario, list(args), tempo)
    if cod != 0:
        raise Falhou(f"[{usuario}] {' '.join(args)[:200]} -> {cod}: {(out + err).strip()[-500:]}")
    return out


def tem(programa):
    if not shutil.which(programa, path="/usr/sbin:/usr/bin:/sbin:/bin:" + os.environ.get("PATH", "")):
        raise Falta(programa)


def imagem(nome, mb):
    os.makedirs(TRAB, exist_ok=True)
    os.chmod(TRAB, 0o755)
    arq = f"{TRAB}/{nome}.img"
    if os.path.exists(arq):
        os.unlink(arq)
    with open(arq, "wb") as f:
        f.truncate(mb << 20)
    return arq


def dar_ao_usuario(origem, usuario, opcoes="loop"):
    """Nos sistemas de arquivos com dono, a raiz nasce do root; quem formata pelo Gerenciador de partições faz o mesmo."""
    ponto = f"{TRAB}/ponto"
    os.makedirs(ponto, exist_ok=True)
    fazer(["mount", "-o", opcoes, origem, ponto])
    try:
        u = pwd.getpwnam(usuario)
        os.chown(ponto, u.pw_uid, u.pw_gid)
    finally:
        fazer(["umount", ponto])


# ---------------------------------------------------------------- udisks, como o Dolphin

class Volume:
    """Uma imagem em arquivo ligada pelo udisks. Solta tudo na saída, mesmo se algo falhar no meio."""

    def __init__(self, usuario, arq, leitura=False):
        self.u = usuario
        u = pwd.getpwnam(usuario)
        os.chown(arq, u.pw_uid, u.pw_gid)
        saida = pelo_usuario(usuario, "udisksctl", "loop-setup", "--no-user-interaction", "-f", arq, *(["-r"] if leitura else []))
        achado = re.search(r"/dev/loop\d+", saida)
        if not achado:
            raise Falhou(f"o udisks não disse em qual loop ligou: {saida}")
        self.disp = self.loop = achado[0]
        self.aberto = False
        rodar(["udevadm", "settle", "--timeout=15"])
        time.sleep(1)

    def abrir(self, senha):
        chave = f"{TRAB}/chave"
        with open(chave, "w") as f:
            f.write(senha)
        os.chmod(chave, 0o644)
        saida = pelo_usuario(self.u, "udisksctl", "unlock", "--no-user-interaction", "-b", self.loop, "--key-file", chave)
        achado = re.search(r"/dev/dm-\d+|/dev/mapper/[\w.-]+", saida)
        if not achado:
            raise Falhou(f"o udisks não disse onde abriu: {saida}")
        self.disp, self.aberto = achado[0], True
        rodar(["udevadm", "settle", "--timeout=15"])
        time.sleep(1)

    def montar(self):
        saida = pelo_usuario(self.u, "udisksctl", "mount", "--no-user-interaction", "-b", self.disp)
        achado = re.search(r" at (/.+?)\.?$", saida.strip(), re.M)
        if not achado:
            raise Falhou(f"o udisks não disse onde montou: {saida}")
        return achado[1]

    def desmontar(self):
        pelo_usuario(self.u, "udisksctl", "unmount", "--no-user-interaction", "-b", self.disp)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for args in ([["unmount", "-b", self.disp]] + ([["lock", "-b", self.loop]] if self.aberto else [])
                     + [["loop-delete", "-b", self.loop]]):
            na_sessao(self.u, ["udisksctl", args[0], "--no-user-interaction", *args[1:]], 60)


def gravar_e_reler(v, usuario):
    """Grava como o usuário, desmonta, monta de novo e compara: o que está no cache não conta como gravado."""
    ponto = v.montar()
    tipo = fazer(["findmnt", "-no", "FSTYPE,OPTIONS", ponto]).strip()
    dados = os.urandom(300_000)
    origem = f"{TRAB}/origem.bin"
    with open(origem, "wb") as f:
        f.write(dados)
    pelo_usuario(usuario, "cp", "--no-preserve=all", origem, f"{ponto}/{NOME}")
    v.desmontar()
    ponto = v.montar()
    with open(f"{ponto}/{NOME}", "rb") as f:
        lido = f.read()
    v.desmontar()
    if hashlib.sha256(lido).digest() != hashlib.sha256(dados).digest():
        raise Falhou("o que foi relido não é o que foi gravado")
    return tipo


# ---------------------------------------------------------------- ações

def fs(tipo, usuario):
    mb, cmd, do_root = FS[tipo]
    tem(cmd[0])
    arq = imagem(tipo.replace("+", "plus"), mb)
    fazer([*cmd, arq])
    if do_root:
        dar_ao_usuario(arq, usuario)
    with Volume(usuario, arq) as v:
        return gravar_e_reler(v, usuario)


def luks(usuario):
    tem("cryptsetup")
    arq = imagem("luks", 64)
    chave = f"{TRAB}/chave-luks"
    with open(chave, "w") as f:
        f.write(SENHA_DISCO)
    # iterações no mínimo: o que se prova é abrir pelo udisks, não a força da senha
    fazer(["cryptsetup", "luksFormat", "--batch-mode", "--pbkdf", "pbkdf2", "--pbkdf-force-iterations", "1000", arq, chave])
    fazer(["cryptsetup", "open", "--key-file", chave, arq, "k38-luks"])
    try:
        fazer(["mkfs.ext4", "-q", "-F", "-L", "K38", "/dev/mapper/k38-luks"])
        dar_ao_usuario("/dev/mapper/k38-luks", usuario, "rw")
    finally:
        fazer(["cryptsetup", "close", "k38-luks"])
    with Volume(usuario, arq) as v:
        v.abrir(SENHA_DISCO)
        return gravar_e_reler(v, usuario)


def baixar_bitlocker():
    """Tira a imagem de exemplo do pacote fonte cryptsetup, com listas e cache próprios: não mexe no apt da VM."""
    nome, _, _ = BITLOCKER
    destino = f"{TRAB}/{nome}.img"
    if os.path.exists(destino):
        return destino
    d = f"{TRAB}/fonte"
    os.makedirs(f"{d}/listas/partial", exist_ok=True)
    os.makedirs(f"{d}/cache/archives/partial", exist_ok=True)
    with open("/etc/os-release", encoding="utf-8") as f:
        base = re.search(r"^UBUNTU_CODENAME=(\w+)", f.read(), re.M)
    with open(f"{d}/fonte.sources", "w") as f:
        f.write(f"Types: deb-src\nURIs: http://archive.ubuntu.com/ubuntu/\nSuites: {base[1] if base else 'resolute'}\n"
                "Components: main\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n")
    op = ["-o", f"Dir::Etc::sourcelist={d}/fonte.sources", "-o", "Dir::Etc::sourceparts=/dev/null",
          "-o", f"Dir::State::lists={d}/listas", "-o", f"Dir::Cache={d}/cache", "-o", "APT::Sandbox::User="]
    aqui = os.getcwd()
    os.chdir(d)
    try:
        for args in (["update"], ["source", "--download-only", "cryptsetup"]):
            cod, out, err = rodar(["apt-get", *op, *args], 600)
            if cod != 0:
                raise Falta(f"imagem de exemplo (apt-get {args[0]}: {(out + err).strip()[-200:]})")
        orig = next(a for a in os.listdir(d) if ".orig.tar." in a and not a.endswith(".asc"))
        with tarfile.open(orig) as t:
            interno = next(m for m in t if m.name.endswith("/tests/bitlk-images.tar.xz"))
            with tarfile.open(fileobj=t.extractfile(interno)) as t2, open(destino + ".tmp", "wb") as f:
                shutil.copyfileobj(t2.extractfile(next(m for m in t2 if m.name.endswith(f"/{nome}.img"))), f)
        os.replace(destino + ".tmp", destino)
    finally:
        os.chdir(aqui)
        shutil.rmtree(d, ignore_errors=True)
    return destino


def bitlocker(usuario):
    tem("cryptsetup")
    _, senha, soma = BITLOCKER
    with Volume(usuario, baixar_bitlocker(), leitura=True) as v:
        v.abrir(senha)
        h = hashlib.sha256()
        with open(v.disp, "rb") as f:
            while bloco := f.read(1 << 20):
                h.update(bloco)
        if h.hexdigest() != soma:
            raise Falhou("abriu, mas o conteúdo decifrado não é o esperado")
        # montar não dá: o NTFS de dentro das imagens do cryptsetup vem estragado de propósito (nem o ntfs-3g abre)
        return "aberto pelo udisks; o conteúdo decifrado confere inteiro (o exemplo não traz um NTFS montável)"


def apfs(usuario):
    """O udisks não monta APFS: a leitura é pelo fsapfsmount (FUSE), que não tem escrita."""
    for p in ("mkapfs", "fsapfsinfo", "fsapfsmount"):
        tem(p)
    arq = imagem("apfs", 128)
    fazer(["mkapfs", "-L", "K38APFS", arq])
    u = pwd.getpwnam(usuario)
    os.chown(arq, u.pw_uid, u.pw_gid)
    if "K38APFS" not in pelo_usuario(usuario, "fsapfsinfo", arq):
        raise Falhou("o fsapfsinfo não leu o nome do volume")
    ponto = f"{TRAB}/ponto-apfs"
    os.makedirs(ponto, exist_ok=True)
    os.chown(ponto, u.pw_uid, u.pw_gid)
    # o fsapfsmount do Ubuntu 26.04 é compilado sem FUSE: diz isso e sai, antes de montar qualquer coisa
    _, out, err = na_sessao(usuario, ["fsapfsmount", arq, "/nao-existe"], 60)
    if "No sub system to mount" in out + err:
        raise Falhou("o nome do volume foi lido, mas o fsapfsmount deste Ubuntu foi compilado sem FUSE e não monta nada")
    # tudo num comando só: o FUSE é um processo e morreria com a unidade que o abriu
    saida = pelo_usuario(usuario, "bash", "-c",
                         'fsapfsmount "$1" "$2" >&2 || exit 9; sleep 1; findmnt -no FSTYPE "$2"; ls -A "$2"; '
                         'touch "$2/x" 2>/dev/null && echo GRAVOU; fusermount3 -u "$2" || fusermount -u "$2"', "-", arq, ponto)
    if "fuse" not in saida or "GRAVOU" in saida:
        raise Falhou(f"montagem fora do esperado: {saida}")
    return "volume vazio criado aqui: nome lido, montado e só leitura (arquivo de um Mac de verdade não foi testado)"


# ---------------------------------------------------------------- rede: servidores só em 127.0.0.1

# o que tem de existir e o pacote que traz. O rclone do Ubuntu é compilado sem "serve ftp"
PACOTES = {"smb": ("smbd", "samba"), "nfs": ("exportfs", "nfs-kernel-server"), "sftp": ("rclone", "rclone"),
           "ftp": ("/usr/lib/python3/dist-packages/pyftpdlib", "python3-pyftpdlib"), "webdav": ("rclone", "rclone")}
PUBLICO = "/srv/k38-rede"
SMB = """[global]
interfaces = lo
bind interfaces only = yes
map to guest = Bad User
server role = standalone server
private dir = {t}
lock directory = {t}
state directory = {t}
cache directory = {t}
pid directory = {t}
ncalrpc dir = {t}/rpc
log file = {t}/log
[publico]
path = {p}
guest ok = yes
read only = yes
"""


def servir(unidade, porta, *cmd):
    """Sobe o servidor e espera a porta responder."""
    rodar(["systemctl", "stop", unidade])
    fazer(["systemd-run", "--quiet", "--collect", f"--unit={unidade}", "--setenv=HOME=/root", *cmd])
    fim = time.monotonic() + 90
    while time.monotonic() < fim:
        try:
            socket.create_connection(("127.0.0.1", porta), 5).close()
            return
        except OSError:
            time.sleep(1)
    raise Falhou(f"o servidor de teste {cmd[0]} não abriu a porta {porta}: "
                 + rodar(["journalctl", "-u", unidade, "-n", "8", "-o", "cat"])[1])


def rede(proto, usuario):
    programa, pacote = PACOTES[proto]
    if not os.path.exists(programa) and not shutil.which(programa, path="/usr/sbin:/usr/bin"):
        rodar(["apt-get", "-o", "DPkg::Lock::Timeout=300", "update", "-qq"], 600)
        cod, _, err = rodar(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=300", "install",
                             "-y", "-qq", "--no-install-recommends", pacote], 900)
        if cod != 0:
            raise Falta(f"servidor de teste {pacote} (apt: {err.strip()[-200:]})")
    os.makedirs(PUBLICO, exist_ok=True)
    texto = f"lido por {proto} em {time.time_ns()}\n"
    with open(f"{PUBLICO}/ola.txt", "w") as f:
        f.write(texto)
    os.chmod(PUBLICO, 0o755)
    unidade = f"k38-{proto}"
    try:
        if proto == "smb":
            rodar(["systemctl", "stop", "smbd", "nmbd"])
            t = "/var/tmp/k38/samba"
            os.makedirs(f"{t}/rpc", exist_ok=True)
            with open(f"{t}/smb.conf", "w") as f:
                f.write(SMB.format(t=t, p=PUBLICO))
            servir(unidade, 445, "smbd", "--foreground", "--no-process-group", "-s", f"{t}/smb.conf")
            url = "smb://127.0.0.1/publico/ola.txt"
        elif proto == "nfs":
            fazer(["systemctl", "start", "nfs-server"])
            # insecure: o KIO é um programa comum e sai por porta alta
            fazer(["exportfs", "-o", "ro,insecure,no_subtree_check,fsid=38", f"127.0.0.1:{PUBLICO}"])
            url = f"nfs://127.0.0.1{PUBLICO}/ola.txt"
        else:
            porta = {"sftp": 23822, "ftp": 23821, "webdav": 23880}[proto]
            if proto == "ftp":                     # sem -w ele é só leitura
                servir(unidade, porta, "python3", "-m", "pyftpdlib", "-i", "127.0.0.1", "-p", str(porta), "-d", PUBLICO,
                       "-u", "lab", "-P", SENHA_DISCO)
            else:
                servir(unidade, porta, "rclone", "serve", proto, PUBLICO, "--read-only", "--addr", f"127.0.0.1:{porta}",
                       "--user", "lab", "--pass", SENHA_DISCO)
            if proto == "sftp":                    # o Dolphin perguntaria se confia na máquina; aqui já se confia
                pelo_usuario(usuario, "bash", "-c", 'mkdir -p -m 700 ~/.ssh; ssh-keyscan -p "$1" 127.0.0.1 >> ~/.ssh/known_hosts 2>/dev/null',
                             "-", str(porta))
            url = f"{proto}://lab:{SENHA_DISCO}@127.0.0.1:{porta}/ola.txt"
        cod, out, err = na_sessao(usuario, ["kioclient", "--noninteractive", "cat", url], 180)
        if cod == 127:
            raise Falhou("não há kioclient (kde-cli-tools)")
        if out != texto:
            raise Falhou(f"kioclient cat -> {cod}: {(out + err).strip()[-400:]}")
        return f"kioclient leu {proto}://"
    finally:
        if proto == "nfs":
            rodar(["exportfs", "-u", f"127.0.0.1:{PUBLICO}"])
            rodar(["systemctl", "stop", "nfs-server"])
        else:
            rodar(["systemctl", "stop", unidade])


def limpar():
    shutil.rmtree(TRAB, ignore_errors=True)
    shutil.rmtree(PUBLICO, ignore_errors=True)
    sobras = [x for x in rodar(["losetup", "-ln", "-O", "NAME,BACK-FILE"])[1].splitlines() if TRAB in x]
    if sobras:
        raise Falhou(f"loop preso: {sobras}")
    return "sem sobras"


ACOES = {"fs": fs, "luks": luks, "bitlocker": bitlocker, "apfs": apfs, "rede": rede, "limpar": limpar}


def main(argv):
    if not argv or argv[0] not in ACOES:
        print("uso: discos.py <" + "|".join(ACOES) + "> [argumentos]", file=sys.stderr)
        return 2
    try:
        r = {"situacao": "passou", "detalhe": ACOES[argv[0]](*argv[1:])}
    except Falta as e:
        r = {"situacao": "falta", "falta": str(e), "detalhe": f"não há {e} nesta VM"}
    except (Falhou, OSError) as e:
        r = {"situacao": "falhou", "detalhe": str(e)}
    print("@@" + json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
