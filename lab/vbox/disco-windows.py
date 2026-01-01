#!/usr/bin/env python3
"""Disco de ensaio do dual-boot: um arquivo VDI particionado como um PC com Windows 11 (plano 9.7; ADR 0022).

    python3 lab/vbox/disco-windows.py criar SAIDA.vdi [--windows-gb 30] [--livre-gb 120]      # no Linux (forja)
    python  lab/vbox/disco-windows.py anexar VM SAIDA.vdi        # troca o disco VAZIO de uma gros-lab-* por uma cópia
    python  lab/vbox/disco-windows.py conferir DISCO.vdi [--ficha SAIDA.json] [--intacto]     # com a VM desligada

O testar-dual-boot.py faz os três em volta de uma instalação. "conferir" lê também o qcow2 das VMs do QEMU.

O disco tem, na ordem do Windows: EFI (com EFI/Microsoft e a reserva em EFI/Boot), reservada da Microsoft, C:
em NTFS com arquivos conhecidos, o espaço livre e a Recuperação em NTFS. Não há Windows dentro: ele não inicia,
só serve para provar que a instalação não encosta nele.

"criar" grava ao lado a ficha SAIDA.json, com o sha256 de cada partição e de cada arquivo da EFI. "conferir" lê o
disco sem montar nada. Depois de instalar ao lado, a reservada, o C: e a Recuperação têm de estar idênticos, byte a
byte, e os arquivos de EFI/Microsoft também (a EFI ganha EFI/ubuntu, então ela muda). Com --intacto nada pode ter
mudado, nem a tabela: é o que se espera quando o gros_freio barra "Apagar disco".

Só mexe em arquivos: recusa qualquer caminho de dispositivo.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import uuid
import zlib
from pathlib import Path

MB = 1 << 20
SETOR = 512
EFI = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
RESERVADA = "e3c9e316-0b5c-4db8-817d-f92df00215ae"
DADOS = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
RECUPERACAO = "de94bba4-06d1-4d40-a16a-bfd50179d6ac"
LIVRE_NO_VDI = 0xFFFFFFFF          # bloco nunca escrito: lê zeros
PONTEIRO = 0x00FFFFFFFFFFFE00      # no qcow2, os bits da tabela que dizem a posição


def arquivo_comum(caminho: str) -> Path:
    p = Path(caminho)
    if str(caminho).startswith(("/dev/", "\\\\.\\", "//./", "\\\\?\\")) or (p.exists() and not p.is_file()):
        raise SystemExit(f"{caminho}: só trabalho com disco em arquivo, nunca com um dispositivo")
    return p


# ------------------------------------------------------------------------------------------------ VDI e GPT

class Disco:
    """Lê um disco virtual sem montar nada. Cada formato diz, em onde(i), em que ponto do arquivo está o bloco i."""

    def __init__(self, caminho: Path):
        self.f = open(caminho, "rb")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.f.close()

    def pedacos(self, inicio: int, tamanho: int):
        while tamanho:
            i, dentro = divmod(inicio, self.bloco)
            n = min(self.bloco - dentro, tamanho)
            fisico = self.onde(i)
            if fisico is None:
                yield bytes(n)
            else:
                self.f.seek(fisico + dentro)
                b = self.f.read(n)
                yield b + bytes(n - len(b))
            inicio += n
            tamanho -= n

    def ler(self, inicio: int, tamanho: int) -> bytes:
        return b"".join(self.pedacos(inicio, tamanho))

    def sha256(self, inicio: int, tamanho: int) -> str:
        h = hashlib.sha256()
        for b in self.pedacos(inicio, tamanho):
            h.update(b)
        return h.hexdigest()


class Vdi(Disco):
    """O formato do VirtualBox."""

    def __init__(self, caminho: Path):
        super().__init__(caminho)
        cab = self.f.read(0x200).ljust(0x200, b"\0")
        if struct.unpack_from("<I", cab, 0x40)[0] != 0xBEDA107F:
            raise SystemExit(f"{caminho}: não é um VDI")
        if struct.unpack_from("<I", cab, 0x4C)[0] not in (1, 2):
            raise SystemExit(f"{caminho}: é um VDI diferencial (snapshot do VirtualBox); preciso do disco inteiro")
        mapa, self.dados = struct.unpack_from("<II", cab, 0x154)
        self.tamanho, self.bloco = struct.unpack_from("<QI", cab, 0x170)
        n = struct.unpack_from("<I", cab, 0x180)[0]
        self.f.seek(mapa)
        self.mapa = struct.unpack(f"<{n}I", self.f.read(4 * n))

    def onde(self, i: int) -> int | None:
        fisico = self.mapa[i]                          # livre, ou descartado pelo TRIM: None
        return None if fisico >= LIVRE_NO_VDI - 1 else self.dados + fisico * self.bloco


class Qcow2(Disco):
    """O formato do QEMU."""

    def __init__(self, caminho: Path):
        super().__init__(caminho)
        cab = self.f.read(112).ljust(112, b"\0")
        _, versao, base, _, bits, self.tamanho, cifra, n, l1 = struct.unpack_from(">4sIQIIQIIQ", cab)
        estranho = struct.unpack_from(">Q", cab, 72)[0] & ~3 if versao >= 3 else 0      # 1 e 2: só "não foi bem fechado"
        if base or cifra or estranho:
            raise SystemExit(f"{caminho}: qcow2 com base, cifrado ou de um tipo que não sei ler")
        self.bloco = 1 << bits
        self.f.seek(l1)
        self.l1 = struct.unpack(f">{n}Q", self.f.read(8 * n))
        self.l2: tuple[int, tuple] = (-1, ())

    def onde(self, i: int) -> int | None:
        tabela, dentro = divmod(i, self.bloco // 8)
        if self.l2[0] != tabela:
            pos = self.l1[tabela] & PONTEIRO
            self.f.seek(pos)
            self.l2 = tabela, struct.unpack(f">{self.bloco // 8}Q", self.f.read(self.bloco)) if pos else ()
        e = self.l2[1][dentro] if self.l2[1] else 0
        if e >> 62 & 1:
            raise SystemExit("qcow2 comprimido: não sei ler")
        return None if e & 1 or not e & PONTEIRO else e & PONTEIRO


def abrir(caminho: Path) -> Disco:
    with open(caminho, "rb") as f:
        return (Qcow2 if f.read(4) == b"QFI\xfb" else Vdi)(caminho)


def gravar_vdi(cru: Path, saida: Path) -> None:
    """Converte o disco cru em VDI dinâmico, sem gravar os blocos que são só zeros."""
    tamanho = cru.stat().st_size
    n = -(-tamanho // MB)
    inicio_mapa = MB
    dados = inicio_mapa + -(-4 * n // MB) * MB
    mapa, usados, zeros = [LIVRE_NO_VDI] * n, 0, bytes(MB)
    with open(cru, "rb") as e, open(saida, "wb") as s:
        s.seek(dados)
        for i in blocos_com_dados(e, tamanho):
            e.seek(i * MB)
            b = e.read(MB)
            b += bytes(MB - len(b))
            if b != zeros:
                s.write(b)
                mapa[i] = usados
                usados += 1
        s.truncate(dados + usados * MB)
        cab = bytearray(0x1D8)
        cab[:0x40] = b"<<< Oracle VM VirtualBox Disk Image >>>\n".ljust(0x40, b"\0")
        struct.pack_into("<IIIII", cab, 0x40, 0xBEDA107F, 0x00010001, 0x190, 1, 0)
        struct.pack_into("<II", cab, 0x154, inicio_mapa, dados)
        struct.pack_into("<I", cab, 0x168, SETOR)
        struct.pack_into("<QIIII", cab, 0x170, tamanho, MB, 0, n, usados)
        struct.pack_into("<I", cab, 0x1D4, SETOR)          # sem este segundo tamanho de setor o VirtualBox recusa o disco
        cab[0x188:0x198] = uuid.uuid4().bytes_le
        cab[0x198:0x1A8] = uuid.uuid4().bytes_le
        s.seek(0)
        s.write(cab)
        s.seek(inicio_mapa)
        s.write(struct.pack(f"<{n}I", *mapa))


def blocos_com_dados(f, tamanho: int):
    """Números dos blocos de 1 MiB que têm algo no arquivo esparso (os buracos são pulados sem ler)."""
    pos, ultimo = 0, -1
    while pos < tamanho:
        try:
            ini = os.lseek(f.fileno(), pos, os.SEEK_DATA)
        except OSError:                                # daqui em diante é só buraco
            return
        fim = os.lseek(f.fileno(), ini, os.SEEK_HOLE)
        for i in range(max(ini // MB, ultimo + 1), -(-fim // MB)):
            yield i
            ultimo = i
        pos = fim


def ler_gpt(d: Disco) -> list[dict]:
    cab = d.ler(SETOR, SETOR)
    if cab[:8] != b"EFI PART":
        raise SystemExit("o disco não tem tabela GPT")
    lba, n, cada = struct.unpack_from("<QII", cab, 72)
    tab = d.ler(lba * SETOR, n * cada)
    partes = []
    for i in range(n):
        e = tab[i * cada:(i + 1) * cada]
        if e[:16] == bytes(16):
            continue
        ini, fim, atributos = struct.unpack_from("<QQQ", e, 32)
        partes.append({"n": i + 1, "tipo": str(uuid.UUID(bytes_le=e[:16])), "guid": str(uuid.UUID(bytes_le=e[16:32])),
                       "inicio": ini * SETOR, "tamanho": (fim - ini + 1) * SETOR, "atributos": atributos,
                       "nome": e[56:128].decode("utf-16-le").rstrip("\0")})
    return partes


def gravar_gpt(f, tamanho: int, partes: list[dict]) -> None:
    setores = tamanho // SETOR
    entradas = b"".join(
        uuid.UUID(p["tipo"]).bytes_le + uuid.uuid4().bytes_le
        + struct.pack("<QQQ", p["inicio"] // SETOR, (p["inicio"] + p["tamanho"]) // SETOR - 1, p["atributos"])
        + p["nome"].encode("utf-16-le").ljust(72, b"\0") for p in partes).ljust(128 * 128, b"\0")
    disco = uuid.uuid4().bytes_le

    def cabecalho(aqui: int, outro: int, tabela: int) -> bytes:
        c = struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, aqui, outro, 34, setores - 34, disco,
                        tabela, 128, 128, zlib.crc32(entradas))
        return (c[:16] + struct.pack("<I", zlib.crc32(c)) + c[20:]).ljust(SETOR, b"\0")
    mbr = bytearray(SETOR)
    mbr[446:462] = struct.pack("<B3sB3sII", 0, b"\0\2\0", 0xEE, b"\xff\xff\xff", 1, min(setores - 1, 0xFFFFFFFF))
    mbr[510:] = b"\x55\xaa"
    f.seek(0)
    f.write(bytes(mbr) + cabecalho(1, setores - 1, 2) + entradas)
    f.seek((setores - 33) * SETOR)
    f.write(entradas + cabecalho(setores - 1, 1, setores - 33))


# ------------------------------------------------------------------------------------------------ FAT32 (partição EFI)

def arquivos_fat32(b: bytes) -> dict[str, bytes]:
    """{caminho: conteúdo} de uma FAT32 inteira na memória, com os nomes longos."""
    por_setor, por_cluster, reservados, fats = struct.unpack_from("<HBHB", b, 11)
    por_fat, raiz = struct.unpack_from("<I", b, 36)[0], struct.unpack_from("<I", b, 44)[0]
    if b[82:87] != b"FAT32":
        raise SystemExit("a partição EFI não é FAT32")
    tam = por_setor * por_cluster
    inicio = (reservados + fats * por_fat) * por_setor
    fat = struct.unpack_from(f"<{por_fat * por_setor // 4}I", b, reservados * por_setor)

    def cadeia(c: int) -> bytes:
        partes, vistos = [], set()
        while 2 <= (c & 0x0FFFFFFF) < 0x0FFFFFF7 and c not in vistos:
            c &= 0x0FFFFFFF
            vistos.add(c)
            partes.append(b[inicio + (c - 2) * tam:inicio + (c - 1) * tam])
            c = fat[c]
        return b"".join(partes)
    achados: dict[str, bytes] = {}

    def pasta(c: int, prefixo: str) -> None:
        d, longo = cadeia(c), {}
        for i in range(0, len(d), 32):
            e = d[i:i + 32]
            if len(e) < 32 or e[0] == 0:
                break
            if e[0] == 0xE5:
                longo = {}
                continue
            if e[11] == 0x0F:
                longo[e[0] & 0x1F] = e[1:11] + e[14:26] + e[28:32]
                continue
            if longo:
                nome = b"".join(longo[k] for k in sorted(longo)).decode("utf-16-le").split("\0")[0]
            else:
                base, ext = e[:8].decode("cp437").rstrip(), e[8:11].decode("cp437").rstrip()
                base = base.lower() if e[12] & 8 else base
                ext = ext.lower() if e[12] & 16 else ext
                nome = base + ("." + ext if ext else "")
            longo = {}
            if e[11] & 0x08 or nome in (".", ".."):
                continue
            c0 = struct.unpack_from("<H", e, 20)[0] << 16 | struct.unpack_from("<H", e, 26)[0]
            if e[11] & 0x10:
                pasta(c0, prefixo + nome + "/")
            else:
                achados[prefixo + nome] = cadeia(c0)[:struct.unpack_from("<I", e, 28)[0]]
    pasta(raiz, "")
    return achados


def sha_dos_arquivos(d: Disco, efi: dict) -> dict[str, str]:
    return {k: hashlib.sha256(v).hexdigest()
            for k, v in sorted(arquivos_fat32(d.ler(efi["inicio"], efi["tamanho"])).items())}


# ------------------------------------------------------------------------------------------------ criar

def rodar(*cmd: str) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{' '.join(cmd)}\n{r.stdout}{r.stderr}")


def criar(a) -> None:
    saida = arquivo_comum(a.saida)
    faltam = [p for p in ("mkntfs", "ntfscp", "mkfs.vfat", "mmd", "mcopy") if not shutil.which(p)]
    if faltam:
        raise SystemExit(f"faltam {', '.join(faltam)} (no Ubuntu: ntfs-3g, dosfstools, mtools)")
    gb = 1 << 30
    windows, livre = (int(x * 1024) * MB for x in (a.windows_gb, a.livre_gb))
    # (nome, tipo, tamanho, atributos); None é o espaço livre
    plano = [("EFI system partition", EFI, 100 * MB, 1 << 63),
             ("Microsoft reserved partition", RESERVADA, 16 * MB, 1 << 63),
             ("Basic data partition", DADOS, windows, 0),
             (None, "", livre, 0),
             ("Basic data partition", RECUPERACAO, min(gb, windows), 1 << 63 | 1)]
    pos, partes = MB, []
    for nome, tipo, tam, atributos in plano:
        if nome:
            partes.append({"nome": nome, "tipo": tipo, "inicio": pos, "tamanho": tam, "atributos": atributos})
        pos += tam
    efi, _, sistema, recuperacao = partes
    with tempfile.TemporaryDirectory(dir=saida.resolve().parent) as t:
        tmp = Path(t)

        def conteudo(nome: str, tamanho: int) -> str:      # conteúdo conhecido, igual em toda rodada
            (tmp / "c").write_bytes(random.Random(nome).randbytes(tamanho))
            return str(tmp / "c")
        fat = tmp / "efi"
        with open(fat, "wb") as f:
            f.truncate(efi["tamanho"])
        rodar("mkfs.vfat", "-F", "32", "-s", "1", "-n", "SYSTEM", str(fat))
        rodar("mmd", "-i", str(fat), "::/EFI", "::/EFI/Microsoft", "::/EFI/Microsoft/Boot", "::/EFI/Boot")
        for nome, tam in (("EFI/Microsoft/Boot/bootmgfw.efi", 2 * MB), ("EFI/Microsoft/Boot/BCD", 32768),
                          ("EFI/Boot/bootx64.efi", 2 * MB)):
            rodar("mcopy", "-i", str(fat), conteudo(nome, tam), f"::/{nome}")
        imagens = [(efi, fat)]
        for p, rotulo, arquivos in ((sistema, "Windows", (("bootmgr", 65536), ("fotos-da-familia.bin", 8 * MB),
                                                         ("documento importante.docx", 131072))),
                                    (recuperacao, "Recovery", (("winre.wim", 8 * MB),))):
            img = tmp / rotulo
            with open(img, "wb") as f:
                f.truncate(p["tamanho"])
            rodar("mkntfs", "-F", "-Q", "-q", "-L", rotulo, "-p", str(p["inicio"] // SETOR), "-H", "255", "-S", "63",
                  str(img))
            for nome, tam in arquivos:
                rodar("ntfscp", "-f", str(img), conteudo(nome, tam), nome)
            imagens.append((p, img))
        cru = tmp / "disco"
        with open(cru, "wb") as f:
            f.truncate(pos + MB)
            gravar_gpt(f, pos + MB, partes)
            for p, img in imagens:
                with open(img, "rb") as e:
                    for i in blocos_com_dados(e, p["tamanho"]):
                        e.seek(i * MB)
                        f.seek(p["inicio"] + i * MB)
                        f.write(e.read(MB))
        gravar_vdi(cru, saida)
    ficha = fotografar(saida)
    saida.with_suffix(".json").write_text(json.dumps(ficha, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{saida}: {(pos + MB) / gb:.0f} GB virtuais, {saida.stat().st_size / MB:.0f} MB no disco; "
          f"ficha em {saida.with_suffix('.json')}")


def fotografar(disco: Path) -> dict:
    with abrir(disco) as d:
        partes = ler_gpt(d)
        for p in partes:
            p["sha256"] = d.sha256(p["inicio"], p["tamanho"])
        return {"partes": partes, "arquivos_efi": sha_dos_arquivos(d, partes[0])}


# ------------------------------------------------------------------------------------------------ conferir

def conferir(a) -> None:
    disco = arquivo_comum(a.disco)
    ficha = json.loads(Path(a.ficha or disco.with_suffix(".json")).read_text(encoding="utf-8"))
    erros = 0

    def linha(certo: bool, texto: str) -> None:
        nonlocal erros
        erros += not certo
        print(("  ok    " if certo else "  FALHA ") + texto)
    with abrir(disco) as d:
        agora = ler_gpt(d)
        novas = [p for p in agora if p["guid"] not in {q["guid"] for q in ficha["partes"]}]
        efi = None
        for p in ficha["partes"]:
            q = next((x for x in agora if x["guid"] == p["guid"]), None)
            nome = f"partição {p['n']} ({p['nome']}, {p['tamanho'] / MB:.0f} MB)"
            if not q:
                linha(False, f"{nome}: sumiu da tabela")
                continue
            linha(all(q[k] == p[k] for k in ("tipo", "inicio", "tamanho")), f"{nome}: mesmo lugar, tamanho e tipo")
            if p["tipo"] == EFI:
                efi = q
                if not a.intacto:
                    continue
            linha(d.sha256(q["inicio"], q["tamanho"]) == p["sha256"], f"{nome}: sha256 igual")
        if efi and not a.intacto:
            arquivos = sha_dos_arquivos(d, efi)
            for nome, sha in ficha["arquivos_efi"].items():
                if nome.startswith("EFI/Microsoft/"):
                    linha(arquivos.get(nome) == sha, f"{nome}: sha256 igual")
            print("  pastas da partição EFI:", ", ".join(sorted({n.split("/")[1] for n in arquivos if n.count("/") > 1})))
        if a.intacto:
            linha(not novas and len(agora) == len(ficha["partes"]), "nenhuma partição nova")
        else:
            for p in novas:
                print(f"  partição nova: {p['n']} ({p['nome'] or 'sem nome'}, {p['tamanho'] / MB:.0f} MB)")
    print("WINDOWS INTACTO" if not erros else f"WINDOWS MEXIDO: {erros} falha(s)")
    raise SystemExit(1 if erros else 0)


# ------------------------------------------------------------------------------------------------ anexar

def anexar(a) -> None:
    """Troca o disco vazio da VM pelo de ensaio, no VirtualBox ou no QEMU (o mesmo que os roteiros usam)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from roteiro import programa_vm
    spec = importlib.util.spec_from_file_location("vm_do_ensaio", programa_vm())
    vm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vm)
    trocar(vm, arquivo_comum(a.disco), vm.nome_vm(a.vm))


def trocar(vm, disco: Path, n: str) -> None:
    if vm.estado(n) != "poweroff":
        raise SystemExit(f"{n}: a VM tem de existir e estar desligada (está: {vm.estado(n)})")
    pasta, vbox = vm.pasta(n), hasattr(vm, "vb")
    velho = pasta / (f"{n}.vdi" if vbox else "disco.qcow2")
    if (pasta / "windows.json").exists():
        raise SystemExit(f"{n} já está com o disco de ensaio")
    # um disco virtual vazio tem até 3 MB; mais que isso é uma instalação que alguém pode querer
    if velho.exists() and velho.stat().st_size > 16 * MB:
        raise SystemExit(f"{velho} não está vazio: use uma VM recém-criada")
    if vbox:
        novo = pasta / "windows.vdi"
        shutil.copyfile(disco, novo)
        with open(novo, "r+b") as f:                   # o VirtualBox não aceita dois discos com o mesmo UUID
            f.seek(0x188)
            f.write(uuid.uuid4().bytes_le)
        vm.vb("storageattach", n, "--storagectl", "SATA", "--port", "0", "--type", "hdd", "--medium", "none")
        if velho.exists():
            vm.vb("closemedium", "disk", str(velho), "--delete")
        vm.vb("storageattach", n, "--storagectl", "SATA", "--port", "0", "--type", "hdd", "--medium", str(novo),
              "--nonrotational", "on", "--discard", "on")
    else:
        novo = velho                                   # o QEMU acha o disco pelo nome
        vm.qemu_img("convert", "-q", "-f", "vdi", "-O", "qcow2", str(disco), str(novo))
    shutil.copyfile(disco.with_suffix(".json"), pasta / "windows.json")
    print(f"{n}: disco de ensaio em {novo}")


def disco_da_vm(pasta: Path) -> Path:
    """O arquivo que o "anexar" deixou nesta VM."""
    return next(p for p in (pasta / "windows.vdi", pasta / "disco.qcow2") if p.exists())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    c = s.add_parser("criar")
    c.add_argument("saida")
    c.add_argument("--windows-gb", type=float, default=30)
    c.add_argument("--livre-gb", type=float, default=120)
    c.set_defaults(f=criar)
    c = s.add_parser("anexar")
    c.add_argument("vm")
    c.add_argument("disco")
    c.set_defaults(f=anexar)
    c = s.add_parser("conferir")
    c.add_argument("disco")
    c.add_argument("--ficha")
    c.add_argument("--intacto", action="store_true")
    c.set_defaults(f=conferir)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
