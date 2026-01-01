"""Tabela-verdade da seção 8.3 (mime/tabela-8.3.tsv), amostras novas e ações de abrir arquivo (ADR 0019).

Só biblioteca padrão. As ações rodam em simulação (GROS_MIME_SIMULAR=1) ou, no Linux, com programas de mentira no PATH.
"""
import csv
import functools
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import sys
import tarfile
import zlib
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "mime"), str(RAIZ / "tests")]
import corpus  # noqa: E402
import formatos as F  # noqa: E402
from test_mime import ACAO, CM, GROS_MIME, NOMES_PERIGOSOS, carregar, desktop  # noqa: E402

TABELA = RAIZ / "mime/tabela-8.3.tsv"
COLUNAS = ["extensao", "tipo", "plano", "gros", "desktop", "motivo", "excecao"]
A = carregar("acao_k27", ACAO)
so_linux = pytest.mark.skipif(os.name == "nt", reason="precisa de executáveis POSIX no PATH")


def linhas_da_tabela() -> list[dict]:
    texto = [l for l in TABELA.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
    return [dict(zip(COLUNAS, l, strict=True)) for l in csv.reader(texto, delimiter="\t", quoting=csv.QUOTE_NONE)]


# ---------------------------------------------------------------- a tabela

@functools.cache
def tipos_e_aplicativos():
    return CM.carregar_tipos(), CM.ler_aplicativos()


def conferir(linhas, padroes, amostras) -> list[str]:
    """O que está errado, uma frase por problema."""
    base, apps = tipos_e_aplicativos()
    ruins, nome_do = [], {}
    for l in linhas:
        e, tipo, exc = l["extensao"], l["tipo"], l["excecao"]
        nome = e if e == "platformio.ini" else "exemplo." + e
        pelo_nome = base.por_nome(nome)
        if not base.existe(tipo):
            ruins.append(f"{e}: o tipo {tipo} não existe")
        if pelo_nome and base.canonico(tipo) not in pelo_nome:
            ruins.append(f"{e}: pelo nome o sistema acha {pelo_nome}, não {tipo}")
        padrao = (padroes.get(tipo) or padroes.get(base.canonico(tipo)) or ["-"])[0]
        if padrao != l["desktop"]:
            ruins.append(f"{e}: o padrão de {tipo} é {padrao}, a tabela diz {l['desktop']}")
        if l["desktop"] != "-" and l["desktop"] not in apps:
            ruins.append(f"{e}: {l['desktop']} sem origem")
        if nome_do.setdefault(l["desktop"], l["gros"]) != l["gros"]:
            ruins.append(f"{e}: {l['desktop']} com dois nomes: {l['gros']} e {nome_do[l['desktop']]}")
        difere = l["plano"].split(" (")[0].casefold() not in l["gros"].casefold() and l["gros"].casefold() not in l["plano"].casefold()
        if difere and not l["motivo"] and not exc.startswith("sem programa: "):
            ruins.append(f"{e}: abre com {l['gros']}, o plano pede {l['plano']} e falta o motivo")
        # amostra: a mesma extensão, ou outra do mesmo tipo (.stp e .step)
        doc = [a for a in amostras if base.canonico(a.mime) == base.canonico(tipo) or (a.arquivo.lower().endswith("." + e.lower()) and tipo in a.tambem)]
        if exc.startswith("sem amostra: "):
            if any(a.arquivo.lower().endswith("." + e.lower()) for a in doc):
                ruins.append(f"{e}: exceção vencida, já há amostra")
        elif exc.startswith("sem programa: "):
            if l["desktop"] not in ("-", "gros-pedir-step.desktop") and not any(a.lacuna for a in doc):
                ruins.append(f"{e}: exceção vencida, já há programa")
        elif exc:
            ruins.append(f"{e}: exceção sem dizer de quê: {exc}")
        elif l["desktop"] == "-":
            ruins.append(f"{e}: sem programa e sem exceção")
        elif not any(not a.lacuna for a in doc):
            ruins.append(f"{e}: sem amostra e sem exceção")
    return ruins


def padroes():
    return CM.ler_mimeapps()[0]["Default Applications"]


def test_tabela_bate_com_padroes_tipos_e_amostras():
    linhas = linhas_da_tabela()
    assert conferir(linhas, padroes(), corpus.AMOSTRAS) == []
    chaves = [(l["extensao"].lower(), l["tipo"]) for l in linhas]
    assert len(chaves) == len(set(chaves)), "linha repetida"


def test_apagar_qualquer_padrao_da_tabela_reprova():
    """O .doc era o caso da auditoria: sem a linha dele no mimeapps.list, o teste antigo dizia "tudo certo"."""
    linhas, todos = linhas_da_tabela(), padroes()
    base = tipos_e_aplicativos()[0]
    usados = {l["tipo"] for l in linhas if l["desktop"] != "-"}
    assert "application/msword" in usados
    for tipo in usados:
        sem = {t: d for t, d in todos.items() if base.canonico(t) != base.canonico(tipo)}
        assert conferir([l for l in linhas if l["tipo"] == tipo], sem, corpus.AMOSTRAS), f"apagar {tipo} passou"


def test_apagar_amostra_ou_excecao_reprova():
    linhas, p, base = linhas_da_tabela(), padroes(), tipos_e_aplicativos()[0]
    for l in linhas:
        if l["excecao"]:
            assert conferir([{**l, "excecao": ""}], p, corpus.AMOSTRAS), l["extensao"]
        else:
            sem = [a for a in corpus.AMOSTRAS if base.canonico(a.mime) != base.canonico(l["tipo"]) and l["tipo"] not in a.tambem]
            assert conferir([l], p, sem), l["extensao"]


def extensoes_do_plano() -> set[str]:
    """As extensões da primeira coluna das tabelas de tipos da 8.3, em minúsculas."""
    plano = (RAIZ / "docs/PLANO_MESTRE_GROS.md").read_text(encoding="utf-8")
    secao = plano.split("\n### 8.3 ", 1)[1].split("\n### ", 1)[0]
    achadas, valendo = set(), False
    for linha in secao.splitlines():
        if not linha.startswith("|"):
            valendo = False
            continue
        celula = linha.split("|")[1].strip()
        if celula in ("Tipos", "O quê"):
            valendo = celula == "Tipos"
            continue
        if valendo:
            achadas |= {x.lower() for x in re.findall(r"`([^`]+)`", celula)}
            achadas |= {x.lower() for x in re.findall(r"\b[A-Za-z0-9]+\b", re.sub(r"`[^`]*`", "", celula))}
    return {x.lstrip(".") for x in achadas}


# palavras das tabelas do plano que não são extensão, e nomes de formato com a extensão deles
OUTRO_NOME = {"geotiff": ["tif"], "gltf": ["gltf"], "midi": ["mid"], "netcdf": ["nc"], "hdf5": ["h5"], "verilog": ["v"], "logisim": ["circ"],
              "simulide": ["sim1", "simu"], "gerber": ["gbr", "gtl"], "excellon": ["drl", "xln"], "altium": ["schdoc", "pcbdoc"], "elevação": ["dem", "hgt"],
              "labplot": ["lml"], "sqlite": ["sqlite", "db"], "code": ["gcode"], "fusion": ["f3d", "f3z"], "elf": ["elf"], "parâmetros": ["yaml"]}
NAO_E_EXTENSAO = set("""ms project imagem digitalizada scanner fontes certificados e chaves captura de tela legendas playlists edição codecs
    magnet g projetos kicad eagle ltspice fritzing netlists spice digital evolution formas onda capturas analisador lógico modelos nuvem pontos dumps
    spss stata origin ros comportamento árvore mapa raw""".split())


def test_tabela_tem_todas_as_extensoes_do_plano():
    tem = {l["extensao"].lower() for l in linhas_da_tabela()}
    faltam = []
    for x in sorted(extensoes_do_plano() - NAO_E_EXTENSAO):
        for e in OUTRO_NOME.get(x, [x]):
            if e not in tem:
                faltam.append(e)
    assert not faltam, f"no plano e fora da tabela: {faltam}"


# ---------------------------------------------------------------- padrões que não podem mudar sem querer

def test_codigo_fonte_e_netlist_abrem_no_kate():
    p = padroes()
    for tipo in ("text/x-csrc", "text/x-c++src", "text/css", "text/javascript", "text/html", "text/x-matlab", "application/x-shellscript",
                 "text/x-spice", "text/x-vhdl"):
        assert p[tipo] == ["org.kde.kate.desktop"], tipo


def test_miniaturas_3d_com_os_nomes_do_26_04():
    base, tipos = CM.carregar_tipos(), set()
    for t in (GROS_MIME / "usr/share/thumbnailers").glob("*.thumbnailer"):
        e = desktop(t)["Thumbnailer Entry"]
        assert e["TryExec"] == "f3d" and e["Exec"].split()[-1] == "%i" and "--output=%o" in e["Exec"], t.name
        tipos |= set(filter(None, e["MimeType"].split(";")))
    assert {"model/step", "model/x-ply", "model/vnd.collada+xml", "model/x-geomview-off"} <= tipos
    assert all(base.canonico(t) == t and base.existe(t) for t in tipos)


# ---------------------------------------------------------------- formatos escritos à mão

def test_ole2_da_mensagem_do_outlook():
    b = F.msg_outlook()
    assert b[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" and len(b) % 512 == 0
    ini_dir = struct.unpack("<I", b[48:52])[0]
    fat = struct.unpack("<128I", b[512:1024])
    diretorio, s = b"", ini_dir
    while s != 0xFFFFFFFE:
        diretorio += b[512 * (s + 1):512 * (s + 2)]
        s = fat[s]
    nomes = [diretorio[i:i + 64].decode("utf-16-le").split("\0")[0] for i in range(0, len(diretorio), 128)]
    assert nomes[0] == "Root Entry" and "__properties_version1.0" in nomes and "__substg1.0_0037001F" in nomes
    assert "Mensagem de teste".encode("utf-16-le") in b


def test_rar_lzh_arj_dmg():
    r = F.rar5([("a.txt", corpus.LEIA)])
    assert r[:8] == b"Rar!\x1a\x07\x01\x00" and r.count(corpus.LEIA) == 1
    pos, tipos = 8, []
    while pos < len(r):
        crc, tam = struct.unpack("<I", r[pos:pos + 4])[0], r[pos + 4]
        assert zlib.crc32(r[pos + 4:pos + 5 + tam]) == crc
        tipos.append(r[pos + 5])
        pos += 5 + tam + (len(corpus.LEIA) if r[pos + 5] == 2 else 0)
    assert tipos == [1, 2, 5]
    z = F.lzh("a.txt", corpus.LEIA)
    assert z[2:7] == b"-lh0-" and z[1] == sum(z[2:2 + z[0]]) & 0xFF and z.endswith(corpus.LEIA + b"\0")
    assert F._crc16_arc(b"123456789") == 0xBB3D and F._crc32c(b"123456789") == 0xE3069283
    a = F.arj("a.txt", corpus.LEIA)
    tam = struct.unpack("<H", a[2:4])[0]
    assert a[:2] == b"\x60\xea" and struct.unpack("<I", a[4 + tam:8 + tam])[0] == zlib.crc32(a[4:4 + tam]) and a.endswith(b"\x60\xea\0\0")
    d = F.dmg(F.img_fat12())
    assert d[-512:-508] == b"koly" and d[int.from_bytes(d[-512 + 0xD8:-512 + 0xE0], "big"):].startswith(b"<?xml")


def test_vhdx_e57_uf2_hgt_elf():
    v = F.vhdx_vazio()
    assert v[:8] == b"vhdxfile" and len(v) == corpus.LIMITES_PROPRIOS["compactados/disco.vhdx"]
    for pos, tam in ((65536, 4096), (131072, 4096), (196608, 65536)):
        bloco = v[pos:pos + tam]
        assert struct.unpack("<I", bloco[4:8])[0] == F._crc32c(bloco[:4] + bytes(4) + bloco[8:])
    e = F.e57([(0.0, 0.0, 0.0), (1.0, 2.0, 3.0)])
    assert e[:8] == b"ASTM-E57" and struct.unpack("<Q", e[16:24])[0] == len(e)
    for i in range(0, len(e), 1024):
        assert struct.unpack(">I", e[i + 1020:i + 1024])[0] == F._crc32c(e[i:i + 1020])
    u = F.uf2()
    assert len(u) == 512 and struct.unpack("<II", u[:8]) == (0x0A324655, 0x9E5D5157) and u[-4:] == struct.pack("<I", 0x0AB16F30)
    assert len(F.hgt()) == 1201 * 1201 * 2 and F.elf64(b"AI\x02")[8:11] == b"AI\x02"


# ---------------------------------------------------------------- ações

NOVAS = ("maquina", "email", "montar", "instalar-deb", "java", "apk", "extrair", "octave", "tabela", "hdf", "rstudio", "platformio",
         "kicad-esquema", "pedir-step")
CABECAS = {"maquina": b"QFI\xfb" + bytes(600)}


def simular(tmp_path, acao, arq, **env):
    e = dict(os.environ, GROS_MIME_SIMULAR="1", DISPLAY="", WAYLAND_DISPLAY="", **env)
    r = subprocess.run([sys.executable, str(ACAO), acao, str(arq)], capture_output=True, text=True, env=e, cwd=tmp_path, encoding="utf-8")
    return r, (json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None)


@pytest.mark.parametrize("nome", [*NOMES_PERIGOSOS, "a,format=raw,file=x.qcow2"])
def test_nome_perigoso_nas_acoes_novas(tmp_path, nome):
    if os.name == "nt" and any(c in nome for c in '*"\n‮'):
        pytest.skip("nome impossível no NTFS")
    arq = tmp_path / nome
    for acao in NOVAS:
        arq.write_bytes(CABECAS.get(acao, b"conteudo de teste\n"))
        real = os.path.realpath(arq)
        r, plano = simular(tmp_path, acao, arq)
        assert r.returncode == 0 and plano, (acao, r.stderr)
        argv = plano["argv"]
        if "-c" in argv:
            assert argv[argv.index("-c") + 1] == A.SCRIPT_ESPERA, acao           # o script é sempre o mesmo texto
        if acao == "maquina":
            unidade = argv[argv.index("-drive") + 1]
            assert unidade == f"file={real.replace(',', ',,')},format=qcow2" and "-snapshot" in argv
            assert argv[argv.index("-nic") + 1] == "none"
        elif acao == "octave":
            assert plano["env"]["GROS_ARQUIVO"] == real and argv[-1] == A.SCRIPT_OCTAVE and not any(real in x for x in argv)
        elif acao in ("kicad-esquema", "pedir-step"):
            assert not any(real in x for x in argv), (acao, argv)
        else:
            assert argv.count(real) == 1 and not any(real in x and x != real for x in argv), (acao, argv)
    assert not (tmp_path / "PWNED").exists() and not Path("PWNED").exists()


def test_disco_de_vm_so_com_formato_conhecido(tmp_path):
    casos = {"disco.vmdk": (F.vmdk_vazio(), "vmdk"), "disco.vhdx": (F.vhdx_vazio(), "vhdx"), "outro.vhd": (b"\0" * 2048 + b"conectix".ljust(512, b"\0"), "vpc"),
             "disco.vdi": (b"<<< QEMU VM Virtual Disk Image >>>".ljust(64, b"\0") + b"\x7f\x10\xda\xbe" + bytes(600), "vdi")}
    for nome, (dados, formato) in casos.items():
        (tmp_path / nome).write_bytes(dados)
        antes = hashlib.sha256(dados).hexdigest()
        r, plano = simular(tmp_path, "maquina", tmp_path / nome)
        assert plano["argv"][-1].endswith(",format=" + formato), (nome, plano)
        assert hashlib.sha256((tmp_path / nome).read_bytes()).hexdigest() == antes
    (tmp_path / "porta.vhd").write_text("entity porta is end entity;\n")          # código VHDL, não disco
    assert simular(tmp_path, "maquina", tmp_path / "porta.vhd")[1]["argv"][0] == "kate"
    (tmp_path / "lixo.qcow2").write_bytes(bytes(5000))                            # nunca deixar o QEMU adivinhar o formato
    r, plano = simular(tmp_path, "maquina", tmp_path / "lixo.qcow2")
    assert r.returncode == 2 and plano is None


def test_ova_le_o_disco_sem_extrair(tmp_path):
    dados = corpus.conteudo(corpus.por_arquivo()["compactados/maquina.ova"])
    (tmp_path / "m.ova").write_bytes(dados)
    _, plano = simular(tmp_path, "maquina", tmp_path / "m.ova")
    unidade = json.loads(plano["argv"][-1].removeprefix("file=json:").replace(",,", ","))
    f = unidade["file"]
    assert unidade["driver"] == "vmdk" and dados[f["offset"]:f["offset"] + f["size"]] == F.vmdk_vazio()
    with tarfile.open(tmp_path / "sem.ova", "w") as t:
        t.addfile(tarfile.TarInfo("nada.txt"), io.BytesIO())
    r, _ = simular(tmp_path, "maquina", tmp_path / "sem.ova")
    assert r.returncode == 2 and "não tem disco" in r.stderr


def test_mbox_vira_uma_mensagem_por_arquivo(tmp_path):
    caixa = tmp_path / "c.mbox"
    caixa.write_bytes(b"From a Mon Nov 23 00:00:00 2026\nSubject: ../../fora $(x)\n\num\n\nFrom b Mon Nov 23 00:00:00 2026\nSubject: dois\n\n2\n\n")
    antes = caixa.read_bytes()
    saida = tmp_path / "s"
    saida.mkdir()
    assert A.separar_mbox(str(caixa), str(saida)) == 2
    nomes = sorted(p.name for p in saida.iterdir())
    assert len(nomes) == 2 and all(re.fullmatch(r"\d{5} [\w .-]*\.eml", n) for n in nomes), nomes
    assert b"\num\n" in (saida / nomes[0]).read_bytes().replace(b"\r\n", b"\n") and caixa.read_bytes() == antes
    assert sorted(p.name for p in tmp_path.iterdir()) == ["c.mbox", "s"]


def ambiente_falso(tmp_path, **programas):
    """PATH só com programas de mentira, que anotam os argumentos em chamadas.txt (um JSON por linha)."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for nome, corpo in programas.items():
        p = bin_ / nome.replace("_", "-").replace("x86-64", "x86_64")
        p.write_text(f"#!{sys.executable}\nimport json, os, sys\nopen({str(tmp_path / 'chamadas.txt')!r}, 'a').write(json.dumps([{p.name!r}, *sys.argv[1:]]) + '\\n')\n" + corpo)
        p.chmod(0o755)
    return dict(os.environ, PATH=str(bin_), HOME=str(tmp_path), XDG_CACHE_HOME=str(tmp_path / "cache"), DISPLAY="", WAYLAND_DISPLAY="")


def rodar_falso(tmp_path, env, acao, arq):
    r = subprocess.run([sys.executable, str(ACAO), acao, str(arq)], capture_output=True, text=True, env=env, cwd=tmp_path, timeout=30)
    f = tmp_path / "chamadas.txt"
    chamadas = [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []
    f.unlink(missing_ok=True)
    return r, chamadas


@so_linux
def test_disco_encadeado_nao_le_arquivo_de_fora(tmp_path):
    pasta = tmp_path / "baixados"
    pasta.mkdir()
    disco, base = pasta / "d.qcow2", pasta / "base.qcow2"
    disco.write_bytes(b"QFI\xfb" + bytes(600))
    base.write_bytes(b"QFI\xfb" + bytes(600))
    fora = tmp_path / "segredo.qcow2"
    fora.write_bytes(b"QFI\xfb" + bytes(600))
    env = ambiente_falso(tmp_path, qemu_img="print(open(sys.argv[-1] + '.info').read())\n", qemu_system_x86_64="")

    def info(arq, **d):
        Path(str(arq) + ".info").write_text(json.dumps(d))
    info(disco)
    r, ch = rodar_falso(tmp_path, env, "maquina", disco)
    assert r.returncode == 0 and [c[0] for c in ch] == ["qemu-img", "qemu-system-x86_64"] and "-f" in ch[0], r.stderr
    info(disco, **{"backing-filename": "base.qcow2"})
    info(base)
    assert rodar_falso(tmp_path, env, "maquina", disco)[0].returncode == 0        # base na mesma pasta: pode
    info(base, **{"backing-filename": str(fora)})                                 # a base da base está fora
    ruins = [{"backing-filename": str(fora)}, {"backing-filename": "nbd://10.0.0.1/x"}, {"backing-filename": "base.qcow2"},
             {"format-specific": {"data": {"data-file": "/etc/passwd"}}}, {"format-specific": {"data": {"extents": [{"filename": "/dev/sda"}]}}}]
    for d in ruins:
        info(disco, **d)
        r, ch = rodar_falso(tmp_path, env, "maquina", disco)
        assert r.returncode == 2 and "depende de outro arquivo" in r.stderr and "qemu-system-x86_64" not in [c[0] for c in ch], (d, r.stderr)


UDISKS = """
sysfs, mi, estado = os.environ['GROS_SYS'], os.environ['GROS_MOUNTINFO'], os.environ['ESTADO']
if sys.argv[1] == 'loop-setup':
    os.makedirs(sysfs + '/block/loop7/loop'); os.makedirs(sysfs + '/block/loop7/loop7p1')
    open(sysfs + '/block/loop7/loop/backing_file', 'w').write(sys.argv[-1] + '\\n')
elif sys.argv[1] == 'mount' and sys.argv[-1] == '/dev/loop7p1' and estado == 'boa':
    open(mi, 'a').write('99 1 7:1 / /media/eu/MEU\\\\040DISCO ro - iso9660 /dev/loop7p1 ro\\n')
"""


@so_linux
@pytest.mark.parametrize("estado", ["boa", "ruim"])
def test_montar_so_leitura_e_solta_o_que_nao_monta(tmp_path, estado):
    iso = tmp_path / "a b.iso"
    iso.write_bytes(F.iso9660("leiame.txt", corpus.LEIA))
    (tmp_path / "mi").write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    env = dict(ambiente_falso(tmp_path, udisksctl=UDISKS, busctl="", dolphin=""), GROS_SYS=str(tmp_path / "sys"),
               GROS_MOUNTINFO=str(tmp_path / "mi"), ESTADO=estado)
    r, ch = rodar_falso(tmp_path, env, "montar", iso)
    assert ch[0] == ["udisksctl", "loop-setup", "--read-only", "--no-user-interaction", "--file", str(iso)]
    if estado == "boa":
        assert r.returncode == 0 and ch[-1] == ["dolphin", "/media/eu/MEU DISCO"], r.stderr
        assert [c for c in ch if c[0] == "busctl"][0][-3:] == ["ba{sv}", "true", "0"]
        r, ch = rodar_falso(tmp_path, env, "montar", iso)                         # já montada: só abre a pasta
        assert ch == [["dolphin", "/media/eu/MEU DISCO"]]
    else:
        assert r.returncode == 2 and ch[-1][:2] == ["udisksctl", "loop-delete"] and "dolphin" not in [c[0] for c in ch]


@so_linux
def test_msg_pst_e_dmg_com_conversores_de_mentira(tmp_path):
    env = ambiente_falso(tmp_path, msgconvert="open(sys.argv[2], 'w').write('x')\n", readpst="open(sys.argv[4] + '/1.eml', 'w'); open(sys.argv[4] + '/2.eml', 'w')\n",
                         xdg_open="", dolphin="", **{"7z": "open([a for a in sys.argv if a.startswith('-o')][0][2:] + '/dentro', 'w')\n"})
    msg, pst, dmg = tmp_path / "-e m.msg", tmp_path / "c.pst", tmp_path / "x.dmg"
    msg.write_bytes(F.msg_outlook())
    pst.write_bytes(b"!BDN" + bytes(600))
    dmg.write_bytes(F.dmg(F.img_fat12()))
    r, ch = rodar_falso(tmp_path, env, "email", msg)
    assert ch[0][0] == "msgconvert" and ch[0][-1] == str(msg) and ch[1][0] == "xdg-open" and ch[1][1].endswith("mensagem.eml"), r.stderr
    r, ch = rodar_falso(tmp_path, env, "email", pst)
    assert ch[0][:4] == ["readpst", "-q", "-e", "-o"] and ch[1][0] == "dolphin", r.stderr
    assert (tmp_path / "cache/gros/email").stat().st_mode & 0o777 == 0o700
    r, ch = rodar_falso(tmp_path, env, "extrair", dmg)
    assert ch[0][-2:] == ["--", str(dmg)] and ch[1][0] == "dolphin" and os.path.isfile(ch[1][1] + "/dentro"), r.stderr
    env["PATH"] = str(tmp_path)                                                   # sem os programas, diz como instalar
    r, _ = rodar_falso(tmp_path, env, "email", msg)
    assert r.returncode == 127 and "gros install files" in r.stderr


@so_linux
def test_instalar_deb_e_jar_perguntam_antes(tmp_path):
    env = ambiente_falso(tmp_path, dpkg_deb="print('pacote\\n1.2\\nall\\nFulano')\n", konsole="", java="",
                         kdialog="sys.exit(int(os.environ['RESPOSTA']))\n")
    deb, jar = tmp_path / "p.deb", tmp_path / "p.jar"
    deb.write_bytes(F.deb_exemplo())
    jar.write_bytes(F.jar())
    for acao, arq, fim in (("instalar-deb", deb, ["sudo", "apt", "install", str(deb)]), ("java", jar, ["java", "-jar", str(jar)])):
        r, ch = rodar_falso(tmp_path, env, acao, arq)                             # sem tela para perguntar: não faz
        assert "konsole" not in [c[0] for c in ch], acao
        r, ch = rodar_falso(tmp_path, dict(env, DISPLAY=":9", RESPOSTA="2"), acao, arq)
        assert "konsole" not in [c[0] for c in ch], acao                          # cancelou
        r, ch = rodar_falso(tmp_path, dict(env, DISPLAY=":9", RESPOSTA="0"), acao, arq)
        assert ch[-1][0] == "konsole" and ch[-1][-len(fim):] == fim, (acao, r.stderr)
        pergunta = [c for c in ch if c[0] == "kdialog"][0][-1]
        assert acao != "instalar-deb" or ('"pacote"' in pergunta and '"1.2"' in pergunta)


# ---------------------------------------------------------------- ORC, USD e exemplos de fora

@pytest.mark.parametrize("nome", NOMES_PERIGOSOS)
def test_orc_vai_como_argumento(tmp_path, nome):
    if os.name == "nt" and any(c in nome for c in '*"\n‮'):
        pytest.skip("nome impossível no NTFS")
    (tmp_path / nome).write_bytes(b"ORC" + bytes(20))
    r, plano = simular(tmp_path, "tabela", tmp_path / nome)
    assert plano["argv"] == [A.PYDATA, "-I", "-c", A.SCRIPT_ORC, os.path.realpath(tmp_path / nome)], r.stderr


@so_linux
def test_orc_vira_copia_em_parquet_e_abre_no_visidata(tmp_path):
    env = ambiente_falso(tmp_path, konsole="", visidata="", python="open(sys.argv[5], 'w').write('PAR1') if os.environ['LE'] == '1' else sys.exit('ruim')\n")
    orc = tmp_path / "a b.orc"
    orc.write_bytes(b"ORC" + bytes(20))
    env = dict(env, GROS_PYDATA=str(tmp_path / "bin/python"), LE="1")
    r, ch = rodar_falso(tmp_path, env, "tabela", orc)
    copia = Path(ch[-1][-1])
    assert ch[0][4] == str(orc) and ch[-1][0] == "konsole" and ch[-1][-2] == "visidata" and copia.name == "a b.orc.parquet", r.stderr
    assert "LocalTabTitleFormat=a b.orc" in ch[-1]           # o nome do original, e nada dele vira opção do Konsole
    assert copia.read_text() == "PAR1" and copia.parent.stat().st_mode & 0o777 == 0o700 and orc.read_bytes() == b"ORC" + bytes(20)
    r, ch = rodar_falso(tmp_path, dict(env, LE="0"), "tabela", orc)
    assert r.returncode == 2 and "não consegui ler" in r.stderr and "konsole" not in [c[0] for c in ch]
    r, ch = rodar_falso(tmp_path, dict(env, GROS_PYDATA=str(tmp_path / "nada")), "tabela", orc)
    assert r.returncode == 127 and "gros dev pydata preparar" in r.stderr and not ch


def test_catalogo_traz_o_que_o_programa_chama_por_baixo():
    """O Ark abre ARJ pelo programa arj, e o Kleopatra sem o scdaemon mostra um autoteste reprovado no lugar do certificado:
    os dois só são sugeridos, então a ISO não os traria."""
    from configparser import ConfigParser
    cp = ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    assert {"ark", "arj", "kleopatra", "scdaemon"} <= set(cp["gros-files"]["depende"].split())


def test_usdz_alinhado_em_64_bytes():
    for nome in ("a.usda", "nome-bem-mais-comprido-do-que-o-outro.usda"):
        b = F.usdz(nome, b"#usda 1.0\n")
        assert b.index(b"#usda 1.0") % 64 == 0 and b[8:10] == b"\0\0", nome


def test_exemplos_de_fora_presos_e_com_licenca():
    """Endereço preso a um commit (ou ao número do raw.pixls.us), sha256 e licença; e só o que não cabe fica fora do pacote."""
    todos = {**corpus.BAIXADOS, **corpus.DE_FORA}
    assert {"documentos/desenho.vsd", "imagem/camera.cr3"} <= set(todos)
    for arquivo, (url, soma, licenca) in todos.items():
        assert re.search(r"/[0-9a-f]{40}/|getfile\.php/\d+/", url) and url.startswith("https://"), arquivo
        assert re.fullmatch(r"[0-9a-f]{64}", soma) and licenca, arquivo
    leia = (corpus.FIXOS / "LEIA-ME.md").read_text(encoding="utf-8")
    for arquivo, (url, soma, licenca) in corpus.BAIXADOS.items():
        assert hashlib.sha256(corpus.ler_fixo(arquivo)).hexdigest() == soma, arquivo
        assert f"| `{arquivo}` | {licenca} | {url} |" in leia, arquivo


def test_exemplo_de_fora_so_entra_com_o_sha256_certo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(corpus, "pastas_de_fora", lambda: [tmp_path])
    monkeypatch.setitem(corpus.DE_FORA, "audio/musica.ape", ("https://x/y", hashlib.sha256(b"MAC ").hexdigest(), "CC0"))
    assert corpus.gerar(tmp_path / "c", ["audio/musica.ape"]) == [] and "corpus.py baixar" in capsys.readouterr().err
    p = tmp_path / corpus.DE_FORA["audio/musica.ape"][1]
    p.write_bytes(b"outra coisa")
    assert corpus.gerar(tmp_path / "c", ["audio/musica.ape"]) == []
    p.write_bytes(b"MAC ")
    assert [x.read_bytes() for x in corpus.gerar(tmp_path / "c", ["audio/musica.ape"])] == [b"MAC "]


def test_pyarrow_da_receita_do_orc_e_o_do_gros_pydata():
    receita = (RAIZ / "mime/receitas.py").read_text(encoding="utf-8")
    versao, soma = re.search(r'pacote="(pyarrow==[\d.]+)", soma="([0-9a-f]{64})"', receita).groups()
    assert f"{versao} --hash=sha256:{soma}" in (RAIZ / "packages/gros-pydata/raiz/usr/share/gros/pydata/trava.txt").read_text(encoding="utf-8")
