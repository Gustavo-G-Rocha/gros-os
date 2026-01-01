#!/usr/bin/env python3
"""Freio do dual-boot: para a instalação ANTES de qualquer gravação se um Windows fosse perdido (ADR 0022).

O Calamares 3.3.14 não esconde "Apagar disco" e não entrega o plano de partições aos módulos Python. Ele o
escreve no próprio registro (session.log): o mapa das partições ao montar o resumo, e
a lista de tarefas logo antes de começar a primeira, que é este módulo. O plano sai de lá.

  - sem partição do Windows no PC: segue, sem depender do registro;
  - partição NTFS, ReFS ou BitLocker que sumiria ou seria formatada, ou a partição EFI do mesmo disco: para;
  - há Windows e o plano não foi lido: para também (na dúvida, não grava);
  - o plano mexe no Windows sem apagar (encolher), ou a raiz não é btrfs: pergunta antes.
"""
import glob
import json
import os
import re
import subprocess

try:
    import libcalamares
except ImportError:          # fora do instalador (testes)
    libcalamares = None

EFI = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
# tipos GPT de disco dinâmico e de espaço de armazenamento: o Windows neles não tem assinatura de NTFS
TIPOS_WINDOWS = {"5808c8aa-7e8f-42e0-85d2-e1e90434cfb3", "af9b60a0-1431-4f62-bc68-3311714a69ad",
                 "e75caf8f-f680-4cee-afa3-b001e56efc2d"}
FS_WINDOWS = {"ntfs", "refs", "bitlocker"}
ASSINATURAS = (b"NTFS    ", b"-FVE-FS-", b"ReFS\0")          # no byte 3 da partição

SAIDA = ("Nada foi gravado. Para instalar ao lado do Windows, abra o instalador de novo, escolha \"Substituir uma "
         "partição\" e clique no espaço livre (abra o espaço antes, no próprio Windows, em \"Diminuir volume\"). "
         "Se a ideia é mesmo apagar o Windows, apague a partição dele antes no Gerenciador de partições do KDE e "
         "comece de novo.")


def pretty_name():
    return "Conferindo se algum Windows seria apagado"


# ------------------------------------------------------------------------------------------ o que há no PC

def assinatura(caminho):
    try:
        with open(caminho, "rb") as f:
            return f.read(11)[3:]
    except OSError:
        return b""


def partes_a_proteger(lsblk, ler=assinatura):
    """[{path, disco, tipo, rotulo, tamanho}] do Windows, mais a partição EFI dos discos que têm Windows."""
    partes = [(no, no["pkname"]) for no in lsblk["blockdevices"] if no["type"] == "part"]

    def parte(no, disco, tipo):
        return {"path": no["path"], "disco": disco, "tipo": tipo, "tamanho": int(no.get("size") or 0),
                "rotulo": no.get("label") or no.get("partlabel") or ""}
    achadas = []
    for no, disco in partes:
        fs = (no.get("fstype") or "").lower()
        if fs in FS_WINDOWS or (no.get("parttype") or "").lower() in TIPOS_WINDOWS \
                or ler(no["path"]).startswith(ASSINATURAS):
            achadas.append(parte(no, disco, "windows"))
    discos = {p["disco"] for p in achadas}
    return achadas + [parte(no, disco, "efi") for no, disco in partes
                      if disco in discos and (no.get("parttype") or "").lower() == EFI]


def lsblk():
    # --list: sem árvore, uma entrada por partição; PKNAME com -p é o caminho do disco dela
    r = subprocess.run(["lsblk", "-J", "-b", "-p", "--list", "-o",
                        "PATH,PKNAME,TYPE,FSTYPE,PARTTYPE,LABEL,PARTLABEL,SIZE"],
                       capture_output=True, text=True, timeout=60, check=True)
    return json.loads(r.stdout)


# ------------------------------------------------------------------------------------------ o que vai mudar

def ler_plano(texto):
    """{"discos", "partes": [{path, fs, mountPoint, claimed}], "tarefas": [nome]} da última execução do
    instalador que está no registro, ou None se faltar o mapa ou a lista de tarefas."""
    sessao = texto.rsplit("=== START CALAMARES", 1)[-1]
    inicio = list(re.finditer(r"There are \d+ jobs, total weight", sessao))
    if not inicio:
        return None
    antes, depois = sessao[:inicio[-1].start()], sessao[inicio[-1].end():]
    tarefas = re.findall(r"\bJob \d+ (.*?) \+wt ", depois)
    if "Building partition information map" not in antes or not tarefas:
        return None
    mapa = antes.rsplit("Building partition information map", 1)[1]
    discos, partes = [], []
    for linha in mapa.splitlines():
        m = re.search(r'\bpartitions on "?(/dev/[^"\s]+)', linha)
        if m:
            discos.append(m.group(1))
            continue
        m = re.search(r'\bmapping for "([^"]*)"', linha)          # vazio: partição nova ou espaço livre
        if m:
            partes.append({"path": m.group(1)})
            continue
        m = re.match(r'\s*(mountPoint|fs|claimed)[\s:]+"([^"]*)"\s*$', linha)
        if m and partes:
            partes[-1][m.group(1)] = m.group(2)
    # cada partição do mapa traz as três linhas; se não trouxe, o formato mudou e não dá para confiar
    if not discos or not partes or any(k not in p for p in partes for k in ("mountPoint", "fs", "claimed")):
        return None
    return {"discos": discos, "partes": partes, "tarefas": tarefas}


def registro():
    """Texto do registro desta execução. O módulo roda dentro do Calamares, que está com o arquivo aberto: o
    caminho sai de lá, porque a pasta muda com o HOME que o sudo deixou passar."""
    for fd in glob.glob("/proc/self/fd/*"):
        try:
            caminho = os.readlink(fd)
        except OSError:
            continue
        if caminho.endswith("/session.log"):
            with open(caminho, encoding="utf-8", errors="replace") as f:
                return f.read()
    return ""


def cita(tarefas, caminho):
    return any(re.search(r"(?<![\w/])" + re.escape(caminho) + r"(?!\w)", t) for t in tarefas)


def julgar(plano, protegidas):
    """(perdidas, mexidas): o que sumiria ou seria formatado, e o que mudaria sem ser apagado."""
    perdidas, mexidas = [], []
    for p in protegidas:
        if p["disco"] not in plano["discos"]:          # o instalador nem vê este disco (o pendrive da ISO, por ex.)
            if cita(plano["tarefas"], p["path"]) or cita(plano["tarefas"], p["disco"]):
                perdidas.append(p)
            continue
        no_plano = [x for x in plano["partes"] if x["path"] == p["path"]]
        if not no_plano or any(x["claimed"] != "false" for x in no_plano):
            perdidas.append(p)
        elif p["tipo"] == "windows" and cita(plano["tarefas"], p["path"]):
            mexidas.append(p)
    return perdidas, mexidas


def nome(p):
    tam = f"{p['tamanho'] / 1e9:.0f} GB" if p["tamanho"] >= 1e9 else f"{p['tamanho'] / 1e6:.0f} MB"
    que = "partição EFI, que inicia o Windows" if p["tipo"] == "efi" else p["rotulo"] or "Windows"
    return f"{p['path']} ({que}, {tam})"


# ------------------------------------------------------------------------------------------ passo do instalador

def perguntar(texto):
    """True continua, False cancela, None não deu para perguntar."""
    try:
        r = subprocess.run(["kdialog", "--title", "Instalar o GROS", "--warningcontinuecancel", texto],
                           capture_output=True, text=True)
    except OSError as e:
        libcalamares.utils.warning(f"gros_freio: sem kdialog ({e})")
        return None
    libcalamares.utils.debug(f"gros_freio: kdialog devolveu {r.returncode} {r.stderr.strip()[-300:]}")
    return {0: True, 1: False, 2: False}.get(r.returncode)


def run():
    aviso = libcalamares.utils.warning
    try:
        protegidas = partes_a_proteger(lsblk())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        aviso(f"gros_freio: {e!r}")
        return ("A instalação parou: não deu para examinar os discos",
                "O instalador não conseguiu conferir se há um Windows neste computador, então não começou. "
                "Nada foi gravado. Reinicie pelo pendrive e tente de novo.")
    try:
        plano = ler_plano(registro())
    except OSError as e:
        aviso(f"gros_freio: {e}")
        plano = None
    libcalamares.utils.debug(f"gros_freio: protegidas={[p['path'] for p in protegidas]} plano={plano}")

    if protegidas:
        if plano is None:
            return ("A instalação parou: há um Windows neste computador",
                    "O instalador não conseguiu conferir se estas partições seriam apagadas: "
                    + "; ".join(map(nome, protegidas)) + ". " + SAIDA)
        perdidas, mexidas = julgar(plano, protegidas)
        if perdidas:
            return ("A instalação parou para não apagar o Windows",
                    "Do jeito que foi pedido, seria apagado: " + "; ".join(map(nome, perdidas)) + ". " + SAIDA)
        if mexidas and perguntar(
                "O instalador vai mudar o tamanho desta partição do Windows: " + "; ".join(map(nome, mexidas))
                + ".\n\nO caminho seguro é cancelar e encolher pelo próprio Windows, em \"Diminuir volume\". "
                  "Continue só se você tem cópia dos seus arquivos.") is not True:
            return ("A instalação foi cancelada antes de mexer no Windows",
                    "A partição do Windows continua como estava. " + SAIDA)
    if plano is None:
        aviso("gros_freio: plano não lido e nenhum Windows no PC; segue")
        return None
    raiz = [x["fs"] for x in plano["partes"] if x["mountPoint"] == "/"]
    # "luks": criptografada e o mapa não disse o que vai dentro; "Formatar o disco" só põe btrfs
    if raiz and not raiz[0].startswith(("btrfs", "luks")) and perguntar(
            f"A partição do sistema vai ser {raiz[0]}, não btrfs. O GROS instala, mas sem volta atrás: não haverá "
            "snapshots antes de cada atualização nem o menu \"Snapshots do GROS\" se o sistema não iniciar.\n\n"
            "Continuar mesmo assim?") is False:
        return ("A instalação foi cancelada",
                "Nada foi gravado. Abra o instalador de novo e escolha btrfs para a partição do sistema (/).")
    return None
