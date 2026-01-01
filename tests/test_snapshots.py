"""Snapshots do GROS (WP 08; ADR 0013): instalador, CLI `gros snapshot`, pacote gros-grub-btrfs.

O teste de verdade (disco btrfs em arquivo, primeiro boot, apt, GRUB, volta da raiz) é o
tests/btrfs-snapshots.sh (root). Aqui fica o que roda em qualquer lugar, sem root.
"""
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CAL = RAIZ / "iso" / "calamares"


def carregar_gros():
    caminho = str(RAIZ / "tools" / "gros" / "gros")
    loader = importlib.machinery.SourceFileLoader("gros_cli_teste", caminho)
    spec = importlib.util.spec_from_loader("gros_cli_teste", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def yaml_ou_nada(texto):
    try:
        import yaml
    except ImportError:
        return None
    return yaml.safe_load(texto)


# ---------------------------------------------------------------- instalador (Calamares)

def subvolumes():
    t = (CAL / "modules" / "mount.conf").read_text(encoding="utf-8")
    y = yaml_ou_nada(t)
    if y is not None:
        return [(s["mountPoint"], s["subvolume"]) for s in y["btrfsSubvolumes"]]
    bloco = t.split("btrfsSubvolumes:", 1)[1]
    return re.findall(r"-\s*mountPoint:\s*(\S+)\s*\n\s*subvolume:\s*(\S+)", bloco)


# bancos, Docker, bags e VMs: fora da raiz e sem copy-on-write (ADRs 0013 e 0022)
SEM_COW = {"/@ros-bags": "/srv/ros-bags", "/@vm": "/var/lib/libvirt/images", "/@postgresql": "/var/lib/postgresql",
           "/@mysql": "/var/lib/mysql", "/@docker": "/var/lib/docker", "/@containerd": "/var/lib/containerd"}


def test_subvolumes_do_plano_3_6():
    sv = subvolumes()
    assert sv[0] == ("/", "/@"), "o módulo mount monta na ordem da lista: / tem de vir primeiro"
    assert dict((b, a) for a, b in sv) == {
        "/@": "/", "/@home": "/home", "/@log": "/var/log", "/@cache": "/var/cache",
        "/@snapshots": "/.snapshots", **SEM_COW,
    }


def test_sem_copy_on_write_antes_de_copiar_o_sistema():
    t = (CAL / "settings.conf").read_text(encoding="utf-8")
    assert "config: shellprocess_gros_subvolumes.conf" in t
    exec_ = t.split("- exec:", 1)[1].split("- show:", 1)[0].split()
    exec_ = [x for x in exec_ if x != "-"]
    assert exec_.index("mount") < exec_.index("shellprocess@gros_subvolumes") < exec_.index("unpackfs")
    sp = (CAL / "modules" / "shellprocess_gros_subvolumes.conf").read_text(encoding="utf-8")
    assert set(re.findall(r'"-chattr \+C \$\{ROOT\}(\S+)"', sp)) == set(SEM_COW.values())
    assert "dontChroot: true" in sp


def test_grupos_do_usuario_instalado():
    t = (CAL / "modules" / "users.conf").read_text(encoding="utf-8")
    y = yaml_ou_nada(t)
    if y is not None:
        nomes = {g if isinstance(g, str) else g["name"] for g in y["defaultGroups"]}
    else:
        nomes = set(re.findall(r"^\s*-\s*(?:name:\s*)?([a-z]+)\s*$", t.split("defaultGroups:", 1)[1].split("passwordRequirements", 1)[0], re.M))
    assert {"dialout", "plugdev", "video", "render", "kvm", "sudo"} <= nomes


def test_particao_nao_vem_com_escolha_marcada():
    t = (CAL / "modules" / "partition.conf").read_text(encoding="utf-8")
    assert re.search(r"^initialPartitioningChoice:\s*none\s*$", t, re.M)
    assert re.search(r"^alwaysShowPartitionLabels:\s*true\s*$", t, re.M)
    assert "prompt-install: true" in (CAL / "settings.conf").read_text(encoding="utf-8")


def test_confs_do_calamares_sao_yaml_valido():
    pytest.importorskip("yaml")
    import yaml
    for f in [CAL / "settings.conf", *sorted((CAL / "modules").glob("*.conf"))]:
        assert isinstance(yaml.safe_load(f.read_text(encoding="utf-8")), dict), f.name


def test_usuario_ao_vivo_nos_grupos_de_robotica():
    t = (RAIZ / "iso" / "ganchos" / "vivo-10-grupos-usuario-ao-vivo.sh").read_text(encoding="utf-8")
    grupos = re.search(r'^GRUPOS_VIVO="([^"]+)"', t, re.M).group(1).split()
    assert {"dialout", "plugdev", "video", "render", "kvm"} <= set(grupos)
    assert "passwd/user-default-groups" in t
    assert "exit" not in re.sub(r"#.*", "", t), "gancho é lido com '.': exit derrubaria o construir.sh"


# ---------------------------------------------------------------- CLI gros snapshot

def test_snapshot_iniciado_pela_linha_do_kernel():
    g = carregar_gros()
    f = g.snapshot_iniciado
    assert f("BOOT_IMAGE=/@/boot/vmlinuz root=UUID=x ro rootflags=subvol=@ quiet") is None
    assert f("root=UUID=x rootflags=defaults,noatime,compress=zstd:1,subvol=@snapshots/12/snapshot") == 12
    assert f('root=UUID=x rootflags=subvol="@snapshots/7/snapshot"') == 7
    assert f("root=UUID=x rootflags=subvol=/@snapshots/3/snapshot,noatime") == 3
    assert f("root=UUID=x rootflags=subvol=@snapshots/3/snapshotx") is None
    assert f("") is None


def test_faixa_do_undo():
    g = carregar_gros()
    assert g.faixa_undo("12..13") == "12..13"
    assert g.faixa_undo("12") == "12..0"
    for ruim in ("abc", "1..", "..2", "1;reboot", "-3", "1..2..3"):
        assert g.faixa_undo(ruim) is None


def test_entradas_do_menu_do_grub(tmp_path):
    cfg = tmp_path / "grub-btrfs.cfg"
    cfg.write_text(
        "menuentry '|        Date         |        Snapshot        |  Type  |    Description    |' { echo }\n"
        "submenu '| 2026-11-22 23:10:01 | @snapshots/14/snapshot | post   | apt               |' {\n"
        "    submenu '| 2026-11-22 23:10:01 | @snapshots/14/snapshot | post | apt |' { echo }\n"
        "    menuentry '  \"vmlinuz-7.0.0-44-generic\" & \"initrd.img-7.0.0-44-generic\"' --class snapshots {\n"
        "        linux \"/@snapshots/14/snapshot/boot/vmlinuz-7.0.0-44-generic\" root=UUID=x rootflags=subvol=\"@snapshots/14/snapshot\"\n"
        "    }\n}\n"
        "submenu '| 2026-11-22 22:00:00 | @snapshots/1/snapshot  | single | GROS recém-instalado |' {\n}\n",
        encoding="utf-8")
    g = carregar_gros()
    e = g.entradas_grub(str(cfg))
    assert [n for n, _ in e] == [14, 1]
    assert e[1][1] == "2026-11-22 22:00:00 @snapshots/1/snapshot single GROS recém-instalado"
    assert g.entradas_grub(str(tmp_path / "nao-existe.cfg")) == []


def test_info_xml_do_snapper(tmp_path):
    for n, tipo, desc in ((1, "single", "GROS recém-instalado"), (2, "pre", "apt"), (3, "post", "apt")):
        (tmp_path / str(n)).mkdir()
        (tmp_path / str(n) / "info.xml").write_text(
            f'<?xml version="1.0"?>\n<snapshot>\n  <type>{tipo}</type>\n  <num>{n}</num>\n'
            f'  <date>2026-11-22 23:0{n}:00</date>\n  <description>{desc}</description>\n</snapshot>\n',
            encoding="utf-8")
    (tmp_path / "lixo").mkdir()
    g = carregar_gros()
    infos = g.listar_infos(str(tmp_path))
    assert [(i["num"], i["tipo"], i["descricao"]) for i in infos] == [
        (1, "single", "GROS recém-instalado"), (2, "pre", "apt"), (3, "post", "apt")]
    assert g.ler_info_snapshot(9, str(tmp_path)) is None


def test_gros_snapshot_sem_snapper_explica(tmp_path):
    import os
    env = dict(os.environ, PATH=str(tmp_path), GROS_ETC=str(tmp_path))
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "snapshot", "boot", "3"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "snapper não está instalado" in r.stderr


# ---------------------------------------------------------------- volta da raiz, sem root (btrfs, mount e snapper falsos)

def info_xml(d, n):
    d.mkdir(parents=True, exist_ok=True)
    (d / "info.xml").write_text(f"<?xml version='1.0'?>\n<snapshot><type>single</type><num>{n}</num>"
                                "<date>2026-11-22 23:00:00</date><description>teste</description></snapshot>\n", encoding="utf-8")


def com_modulos(raiz, *versoes):
    for v in versoes:
        (raiz / "usr/lib/modules" / v).mkdir(parents=True)
        (raiz / "usr/lib/modules" / v / "modules.dep").write_text("")


def raiz_falsa(d, marca, kernels=("7.0.0-44-generic",)):
    (d / "etc").mkdir(parents=True)
    (d / "etc/fstab").write_text(marca)
    com_modulos(d, *kernels)
    mod = d / "boot/grub/i386-pc"
    mod.mkdir(parents=True)
    (mod / "normal.mod").write_text(f"grub-install da raiz {marca}")
    (mod / f"so-{marca}.mod").write_text("")
    (d / "boot/grub/grub.cfg").write_text(marca)


@pytest.fixture
def maquina(tmp_path, monkeypatch):
    """Topo de btrfs de mentira: @ (atual) e @snapshots/3 (alvo). Devolve (módulo gros, topo, opções)."""
    g = carregar_gros()
    topo = tmp_path / "topo"
    raiz_falsa(topo / "@", "atual")
    info_xml(topo / "@snapshots/3", 3)
    raiz_falsa(topo / "@snapshots/3/snapshot", "velha")
    op = {"boot_separado": False, "snapshot_falha": False, "criados": []}

    def saida(args):
        if args[0] == "findmnt":
            if args[-1] == g.BOOT:
                return "ext4" if op["boot_separado"] else None
            return {"FSROOT": "/@snapshots", "SOURCE": "/dev/loop9[/@snapshots]"}[args[2]]
        if args[0] == "snapper":
            op["criados"].append(args)
            return "4"
        raise AssertionError(args)

    def rodar(args, **kw):
        rc, err = 0, ""
        if args[:3] == ["btrfs", "subvolume", "snapshot"]:
            if op["snapshot_falha"]:
                rc, err = 1, "No space left on device"
            else:
                shutil.copytree(args[3], args[4], symlinks=True)
        elif args[:3] == ["btrfs", "subvolume", "delete"]:
            shutil.rmtree(args[3])
        else:
            assert args[0] in ("mount", "umount"), args
        return subprocess.CompletedProcess(args, rc, "", err)

    for nome, valor in (("saida", saida), ("rodar", rodar), ("como_root", lambda: None), ("SNAP_TOPO", str(topo)),
                        ("SNAP_DIR", str(topo / "@snapshots")), ("SNAP_LOG", str(tmp_path / "log/snapshots.log")),
                        ("BOOT", str(tmp_path / "boot"))):
        assert hasattr(g, nome), nome
        monkeypatch.setattr(g, nome, valor)
    monkeypatch.setattr(g.os, "sync", lambda: None)              # o de verdade espera o disco da máquina inteira
    monkeypatch.setattr(g.ler_info_snapshot, "__defaults__", (str(topo / "@snapshots"),))
    return g, topo, op


def test_volta_leva_os_modulos_do_grub_da_raiz_atual(maquina):
    """BIOS: o núcleo na MBR é o do último grub-install; com os módulos do snapshot ele para em "symbol not found"."""
    g, topo, _ = maquina
    g.promover_snapshot(3, True, iniciado=False)
    assert (topo / "@/etc/fstab").read_text() == "velha"
    assert (topo / "@/boot/grub/grub.cfg").read_text() == "velha", "só os módulos seguem a raiz atual"
    assert sorted(f.name for f in (topo / "@/boot/grub/i386-pc").iterdir()) == ["normal.mod", "so-atual.mod"]
    assert (topo / "@/boot/grub/i386-pc/normal.mod").read_text() == "grub-install da raiz atual"
    assert (topo / "@snapshots/3/snapshot/boot/grub/i386-pc/normal.mod").read_text() == "grub-install da raiz velha"
    guardadas = list((topo / "@gros-antigos").iterdir())
    assert len(guardadas) == 1 and (guardadas[0] / "etc/fstab").read_text() == "atual"


def test_modulos_do_grub_so_as_pastas_de_plataforma(tmp_path):
    g = carregar_gros()
    for d in ("x86_64-efi", "fonts", "locale"):
        (tmp_path / "de/boot/grub" / d).mkdir(parents=True)
    (tmp_path / "de/boot/grub/x86_64-efi/normal.mod").write_text("x")
    assert g.levar_modulos_grub(str(tmp_path / "de"), str(tmp_path / "para")) == ["x86_64-efi"]
    assert (tmp_path / "para/boot/grub/x86_64-efi/normal.mod").read_text() == "x"
    assert g.levar_modulos_grub(str(tmp_path / "sem-grub"), str(tmp_path / "para")) == []


def test_volta_grava_no_disco_antes_e_depois_da_troca(maquina, monkeypatch):
    """Uma queda de luz logo depois da troca não pode achar os módulos do GRUB pela metade."""
    g, _, _ = maquina
    passos, rename = [], g.os.rename
    monkeypatch.setattr(g.os, "sync", lambda: passos.append("sync"))
    monkeypatch.setattr(g.os, "rename", lambda a, b: (passos.append("rename"), rename(a, b)))
    g.promover_snapshot(3, True, iniciado=False)
    assert passos == ["sync", "rename", "rename", "sync"]


@pytest.mark.parametrize("onde", ["btrfs", "modulos", "troca"])
def test_volta_que_falha_no_meio_nao_toca_na_raiz_atual(maquina, monkeypatch, capsys, onde):
    g, topo, op = maquina
    if onde == "btrfs":
        op["snapshot_falha"] = True
    elif onde == "modulos":
        def sem_espaco(de, para):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(g, "levar_modulos_grub", sem_espaco)
    else:
        verdadeiro = g.os.rename

        def rename(a, b):
            if str(a).endswith(".nova"):
                raise OSError(5, "No space left on device")
            verdadeiro(a, b)
        monkeypatch.setattr(g.os, "rename", rename)
    with pytest.raises(SystemExit) as e:
        g.promover_snapshot(3, True, iniciado=False)
    assert e.value.code == 1
    assert "No space left" in capsys.readouterr().err
    assert (topo / "@/etc/fstab").read_text() == "atual"
    assert list((topo / "@gros-antigos").iterdir()) == [], "não sobra cópia pela metade"


def por_kernel(g, *versoes):
    boot = Path(g.BOOT)
    boot.mkdir()
    for v in versoes:
        (boot / f"vmlinuz-{v}").write_text("")


def test_boot_separado_recusa_kernel_sem_modulos_no_snapshot(maquina, capsys):
    """Instalação com criptografia: /boot não volta junto. O --auto (portão do agente) não basta para passar."""
    g, topo, op = maquina
    op["boot_separado"] = True
    por_kernel(g, "7.0.0-44-generic", "7.0.0-50-generic")
    with pytest.raises(SystemExit) as e:
        g.promover_snapshot(3, True, iniciado=False)
    out, err = capsys.readouterr()
    assert e.value.code == 1 and "7.0.0-50-generic" in err and "--mesmo-sem-modulos" in err
    assert out == "", "quem recusa não anuncia a volta antes"
    assert (topo / "@/etc/fstab").read_text() == "atual" and not op["criados"]
    g.promover_snapshot(3, True, iniciado=False, mesmo_sem_modulos=True)
    assert "escolha o kernel 7.0.0-44-generic" in capsys.readouterr().out
    assert (topo / "@/etc/fstab").read_text() == "velha"


def test_boot_separado_com_os_modulos_no_snapshot_passa(maquina, capsys):
    g, topo, op = maquina
    op["boot_separado"] = True
    por_kernel(g, "7.0.0-44-generic")
    g.promover_snapshot(3, True, iniciado=False)
    assert "o kernel não volta junto" in capsys.readouterr().out
    assert (topo / "@/etc/fstab").read_text() == "velha"


def test_boot_separado_sem_nenhum_kernel_que_sirva_recusa_sempre(maquina, capsys):
    g, topo, op = maquina
    op["boot_separado"] = True
    por_kernel(g, "7.0.0-50-generic")
    with pytest.raises(SystemExit) as e:
        g.promover_snapshot(3, True, iniciado=False, mesmo_sem_modulos=True)
    assert e.value.code == 1 and "nenhum kernel" in capsys.readouterr().err
    assert (topo / "@/etc/fstab").read_text() == "atual"


def test_sugere_o_kernel_mais_novo_pelo_numero(maquina, capsys):
    """7.0.0-14 é mais novo que 7.0.0-9; como texto, o 9 viria depois."""
    g, topo, op = maquina
    op["boot_separado"] = True
    por_kernel(g, "7.0.0-9-generic", "7.0.0-14-generic", "7.0.0-50-generic")
    com_modulos(topo / "@snapshots/3/snapshot", "7.0.0-9-generic", "7.0.0-14-generic")
    with pytest.raises(SystemExit):
        g.promover_snapshot(3, True, iniciado=False)
    assert "escolha o kernel 7.0.0-14-generic" in capsys.readouterr().err


@pytest.fixture
def desfazer(maquina, tmp_path, monkeypatch):
    """"gros snapshot undo <faixa>" com /boot separado. O kernel 44 está em tudo; o 50 chegou entre os snapshots 3 e 4."""
    g, topo, op = maquina
    op["boot_separado"] = True
    raiz_falsa(topo / "@snapshots/4/snapshot", "nova", ("7.0.0-44-generic", "7.0.0-50-generic"))
    com_modulos(topo / "@", "7.0.0-50-generic")
    por_kernel(g, "7.0.0-44-generic", "7.0.0-50-generic")
    feitos = []
    for nome, valor in (("SNAP_ATUAL", str(topo / "@")), ("CMDLINE", str(tmp_path / "nao-ha")), ("exigir_snapper", lambda: None),
                        ("root", lambda args: args),
                        ("rodar", lambda args, **k: feitos.append(args) or subprocess.CompletedProcess(args, 0))):
        assert hasattr(g, nome), nome
        monkeypatch.setattr(g, nome, valor)

    def chama(*args):
        feitos.clear()
        with pytest.raises(SystemExit) as e:
            chamar(g, monkeypatch, "undo", *args)
        return e.value.code, [f[-1] for f in feitos if "undochange" in f]
    return chama, topo, op


@pytest.mark.parametrize("faixa", ["3", "3..4"])
def test_undo_com_boot_separado_nao_apaga_os_modulos_do_kernel_que_fica(desfazer, capsys, faixa):
    chama, _, _ = desfazer
    assert chama(faixa) == (1, [])
    out, err = capsys.readouterr()
    assert out == "" and "7.0.0-50-generic" in err and "--mesmo-sem-modulos" in err
    assert chama(faixa, "--mesmo-sem-modulos")[1] == ["3..0" if faixa == "3" else faixa]
    assert "escolha o kernel 7.0.0-44-generic" in capsys.readouterr().out


def test_undo_com_boot_separado_sem_outro_kernel_recusa_sempre(desfazer, capsys):
    chama, topo, _ = desfazer
    shutil.rmtree(topo / "@/usr/lib/modules/7.0.0-44-generic")
    assert chama("3", "--mesmo-sem-modulos") == (1, [])
    assert "Nenhum outro kernel" in capsys.readouterr().err


def test_undo_que_nao_mexe_em_kernel_segue_direto(desfazer):
    chama, _, op = desfazer
    assert chama("4") == (0, ["4..0"])
    op["boot_separado"] = False                       # sem partição própria, /boot volta junto
    assert chama("3") == (0, ["3..0"])


# ---------------------------------------------------------------- dentro de um snapshot iniciado pelo GRUB

class VirouRoot(Exception):
    pass


@pytest.fixture
def no_snapshot(tmp_path, monkeypatch):
    g = carregar_gros()
    linha = tmp_path / "cmdline"
    linha.write_text("root=UUID=x rootflags=subvol=@snapshots/1/snapshot")
    monkeypatch.setattr(g, "CMDLINE", str(linha))
    monkeypatch.setattr(g, "exigir_snapper", lambda: None)
    monkeypatch.setattr(g, "SNAP_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(g.listar_infos, "__defaults__", (str(tmp_path / "snapshots"),))
    return g


def chamar(g, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["gros", "snapshot", *args])
    g.main()


@pytest.mark.parametrize("args", [("boot", "3"), ("list",)])
def test_vira_root_antes_de_imprimir_o_aviso(no_snapshot, monkeypatch, capsys, args):
    """O sudo recomeça o comando do zero: se o aviso saísse antes, sairia duas vezes. E a lista precisa do
    root para ler /.snapshots (0750) quando o snapper recusa."""
    def vira():
        raise VirouRoot
    monkeypatch.setattr(no_snapshot, "como_root", vira)
    with pytest.raises(VirouRoot):
        chamar(no_snapshot, monkeypatch, *args)
    assert capsys.readouterr().out == ""


def test_lista_vazia_dentro_de_um_snapshot_e_erro(no_snapshot, monkeypatch, capsys):
    monkeypatch.setattr(no_snapshot, "como_root", lambda: None)
    monkeypatch.setattr(no_snapshot, "rodar", lambda args, **kw: subprocess.CompletedProcess(args, 1))
    with pytest.raises(SystemExit) as e:
        chamar(no_snapshot, monkeypatch, "list")
    assert e.value.code == 1 and "não achei nenhum snapshot" in capsys.readouterr().err


def test_sem_gancho_de_teste_no_codigo_de_producao():
    assert "GROS_CMDLINE" not in (RAIZ / "tools/gros/cli/snapshot.py").read_text(encoding="utf-8")


def test_opcao_nova_nao_afrouxa_o_portao():
    """gros snapshot boot/undo com --mesmo-sem-modulos continua no piso, como sem a opção."""
    for c in ("gros snapshot boot 3 --auto --mesmo-sem-modulos", "gros snapshot boot --mesmo-sem-modulos 3",
              "sudo gros snapshot undo --auto --mesmo-sem-modulos"):
        r = subprocess.run([sys.executable, str(RAIZ / "agent/classificar.py"), "Bash", c], capture_output=True, text=True)
        assert r.stdout.split()[:1] == ["piso"], f"{c}: {r.stdout}{r.stderr}"


# ---------------------------------------------------------------- quem tira os snapshots do apt

def sistema_com_ganchos(d, valor):
    for f in ("etc/apt/apt.conf.d/80snapper", "etc/apt/apt.conf.d/80gros-snapper", "etc/gros/snapshots-do-apt",
              "usr/lib/gros/snapper-apt"):
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text("")
    (d / "usr/lib/gros/snapper-apt").chmod(0o755)
    (d / "etc/default").mkdir(exist_ok=True)
    (d / "etc/default/snapper").write_text(f'SNAPPER_CONFIGS="root"\nDISABLE_APT_SNAPSHOT={valor}\n')


def test_doctor_sabe_quem_tira_os_snapshots_do_apt(tmp_path):
    g = carregar_gros()
    sistema_com_ganchos(tmp_path, '"yes"')
    assert g.gancho_do_apt(str(tmp_path)) == "GROS"
    for f in ("usr/lib/gros/snapper-apt", "etc/gros/snapshots-do-apt", "etc/apt/apt.conf.d/80gros-snapper"):
        guardado = (tmp_path / f).rename(tmp_path / "fora")
        assert g.gancho_do_apt(str(tmp_path)) is None, f"sem {f} ninguém tira snapshot"
        guardado.rename(tmp_path / f)
    (tmp_path / "usr/lib/gros/snapper-apt").chmod(0o644)
    assert g.gancho_do_apt(str(tmp_path)) is None
    for valor in ('"no"', '""'):
        sistema_com_ganchos(tmp_path, valor)
        assert g.gancho_do_apt(str(tmp_path)) == "snapper"
    (tmp_path / "etc/default/snapper").unlink()
    assert g.gancho_do_apt(str(tmp_path)) == "snapper"
    (tmp_path / "etc/apt/apt.conf.d/80snapper").unlink()
    assert g.gancho_do_apt(str(tmp_path)) is None


def test_apt_avisa_quando_o_gancho_do_gros_some(tmp_path):
    """gros-core removido (ou snapper-apt quebrado) com o gancho do snapper desligado: o apt diz que ficou sem par."""
    conf = (RAIZ / "packages/gros-core/raiz/etc/apt/apt.conf.d/80gros-snapper").read_text(encoding="utf-8")
    linha = re.search(r'DPkg::Pre-Invoke\s*\{\s*"([^"]*)"', conf).group(1)
    for c in ("/usr/lib/gros/snapper-apt", "/etc/gros/snapshots-do-apt", "/etc/default/snapper"):
        assert c in linha
    linha = linha.replace(" /usr/lib/gros/", f" {tmp_path}/usr/lib/gros/").replace(" /etc/", f" {tmp_path}/etc/")
    roda = lambda: subprocess.run(["sh", "-c", linha], capture_output=True, text=True)  # noqa: E731
    sistema_com_ganchos(tmp_path, '"yes"')
    (tmp_path / "usr/lib/gros/snapper-apt").write_text("#!/bin/sh\n")
    r = roda()
    assert (r.returncode, r.stderr) == (0, "")
    (tmp_path / "usr/lib/gros/snapper-apt").unlink()
    r = roda()
    assert r.returncode == 0 and "apt SEM snapshot" in r.stderr
    sistema_com_ganchos(tmp_path, '"no"')
    (tmp_path / "usr/lib/gros/snapper-apt").unlink()
    r = roda()
    assert (r.returncode, r.stderr) == (0, ""), "o gancho do snapper está ligado: nada a avisar"


def test_purge_do_gros_core_devolve_o_gancho_do_snapper(tmp_path):
    import os
    sistema_com_ganchos(tmp_path, '"yes"')
    script = str(RAIZ / "packages/gros-core/postrm")
    env = dict(os.environ, DPKG_ROOT=str(tmp_path))
    assert subprocess.run(["sh", script, "remove"], env=env).returncode == 0
    assert 'SNAPSHOT="yes"' in (tmp_path / "etc/default/snapper").read_text(), "remove deixa a configuração"
    assert subprocess.run(["sh", script, "purge"], env=env).returncode == 0
    assert (tmp_path / "etc/default/snapper").read_text() == 'SNAPPER_CONFIGS="root"\nDISABLE_APT_SNAPSHOT="no"\n'
    assert not (tmp_path / "etc/gros/snapshots-do-apt").exists()
    assert subprocess.run(["sh", script, "purge"], env=env).returncode == 0


# ---------------------------------------------------------------- pacote gros-grub-btrfs

def test_postinst_desmascara_o_grub_btrfsd_sem_snapper(tmp_path):
    """Remover (o postrm mascara) e reinstalar antes de o snapper existir deixava a unidade mascarada."""
    import os
    if os.path.exists("/etc/snapper/configs/root"):
        pytest.skip("esta máquina tem snapper configurado de verdade")
    log = tmp_path / "log"
    for nome in ("deb-systemd-helper", "systemctl", "update-grub"):
        (tmp_path / nome).write_text(f'#!/bin/sh\necho "{nome} $*" >> {log}\n')
        (tmp_path / nome).chmod(0o755)
    r = subprocess.run(["sh", str(RAIZ / "packages/gros-grub-btrfs/postinst"), "configure"], capture_output=True, text=True,
                       env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"))
    assert r.returncode == 0, r.stderr
    feito = log.read_text().splitlines()
    assert "deb-systemd-helper unmask grub-btrfsd.service" in feito
    assert not [l for l in feito if l.startswith("deb-systemd-helper") and "unmask" not in l], "sem snapper, não liga"


def test_copyright_da_a_autoria_do_upstream():
    t = (RAIZ / "packages/gros-grub-btrfs/montar").read_text(encoding="utf-8")
    assert re.search(r"^Files: \*\nCopyright: Antynea[^\n]*\nLicense: GPL-3$", t, re.M)


def test_receita_do_grub_btrfs_fixada():
    t = (RAIZ / "packages" / "gros-grub-btrfs" / "montar").read_text(encoding="utf-8")
    assert re.search(r"^VERSAO=4\.14$", t, re.M)
    assert re.search(r"^SHA256=[0-9a-f]{64}$", t, re.M)
    assert re.search(r"^B2SUM=[0-9a-f]{128}$", t, re.M)
    assert "refs/tags/v${VERSAO}.tar.gz" in t
    assert 'GRUB_BTRFS_SUBMENUNAME="Snapshots do GROS"' in t
    assert '"@gros-antigos"' in t, "a raiz guardada numa volta atrás não pode virar entrada do GRUB"


@pytest.mark.skipif(not shutil.which("sh"), reason="sem sh")
def test_scripts_de_shell_com_sintaxe_valida():
    scripts = [
        RAIZ / "packages/gros-core/raiz/usr/lib/gros/primeiro-boot",
        RAIZ / "packages/gros-core/raiz/usr/lib/gros/snapper-apt",
        RAIZ / "packages/gros-grub-btrfs/raiz/usr/share/initramfs-tools/scripts/local-bottom/gros-snapshot-overlay",
        RAIZ / "packages/gros-grub-btrfs/raiz/usr/share/initramfs-tools/hooks/gros-snapshot-overlay",
        RAIZ / "packages/gros-grub-btrfs/raiz/usr/lib/dracut/modules.d/90gros-snapshot-overlay/gros-snapshot-overlay.sh",
        RAIZ / "packages/gros-core/postrm",
        RAIZ / "packages/gros-grub-btrfs/postinst",
        RAIZ / "packages/gros-grub-btrfs/prerm",
        RAIZ / "packages/gros-grub-btrfs/postrm",
    ]
    for s in scripts:
        r = subprocess.run(["sh", "-n", str(s)], capture_output=True, text=True)
        assert r.returncode == 0, f"{s.name}: {r.stderr}"
    for s in (RAIZ / "packages/gros-grub-btrfs/montar", RAIZ / "tests/btrfs-snapshots.sh",
              RAIZ / "packages/gros-grub-btrfs/raiz/usr/lib/dracut/modules.d/90gros-snapshot-overlay/module-setup.sh"):
        r = subprocess.run(["bash", "-n", str(s)], capture_output=True, text=True)
        assert r.returncode == 0, f"{s.name}: {r.stderr}"


def test_gancho_do_apt_nunca_derruba_o_apt():
    t = (RAIZ / "packages/gros-core/raiz/etc/apt/apt.conf.d/80gros-snapper").read_text(encoding="utf-8")
    for fase in ("pre", "post"):
        assert f'/usr/lib/gros/snapper-apt {fase} || true' in t
    s = (RAIZ / "packages/gros-core/raiz/usr/lib/gros/snapper-apt").read_text(encoding="utf-8")
    assert s.rstrip().endswith("exit 0")
    assert "DISABLE_APT_SNAPSHOT" in s, "só age com o gancho do pacote desligado (sem par duplicado)"
    p = (RAIZ / "packages/gros-core/raiz/usr/lib/gros/primeiro-boot").read_text(encoding="utf-8")
    assert 'DISABLE_APT_SNAPSHOT="yes"' in p and "/etc/gros/snapshots-do-apt" in p


@pytest.mark.skipif(not shutil.which("sh"), reason="sem sh")
def test_primeiro_boot_reinicia_o_snapperd_que_subiu_antes_da_configuracao(tmp_path):
    """Visto em VM em 22/12/2026: a sessão chamou o snapperd 3 s antes de a configuração existir, e o `gros snapshot list`
    disse que ela não existia até ele sair sozinho. O script de verdade roda aqui com raiz e comandos falsos."""
    raiz, falsos, registro = tmp_path / "raiz", tmp_path / "bin", tmp_path / "registro"
    for d in ("run/systemd/system", "etc/snapper/configs", "etc/default", "boot/grub", "estado"):
        (raiz / d).mkdir(parents=True)
    (raiz / "cmdline").write_text("root=UUID=x ro\n")
    falsos.mkdir()
    comandos = {"findmnt": 'case "$*" in *FSTYPE*) echo btrfs ;; *) exit 1 ;; esac',
                "snapper": f'case "$*" in *create-config*) : > "{raiz.as_posix()}/etc/snapper/configs/$3" ;; esac'}
    for nome in ("findmnt", "snapper", "systemctl", "etckeeper", "update-grub", "logger", "btrfs", "mount", "umount"):
        f = falsos / nome
        f.write_text(f'#!/bin/sh\necho "{nome} $*" >> "{registro.as_posix()}"\n{comandos.get(nome, "exit 0")}\n', newline="\n")
        f.chmod(0o755)
    texto = (RAIZ / "packages/gros-core/raiz/usr/lib/gros/primeiro-boot").read_text(encoding="utf-8")
    texto = texto.replace("/proc/cmdline", "/cmdline")
    texto = re.sub(r"(?<![\w}/.])/(?=(?:run|etc|boot|cmdline|\.snapshots)\b)", f"{raiz.as_posix()}/", texto)
    script = tmp_path / "primeiro-boot"
    script.write_text(texto, encoding="utf-8", newline="\n")
    amb = {**os.environ, "PATH": f"{falsos}{os.pathsep}{os.environ['PATH']}", "GROS_ESTADO": (raiz / "estado").as_posix()}
    r = subprocess.run(["sh", script.as_posix()], capture_output=True, text=True, encoding="utf-8", env=amb)
    assert r.returncode == 0, r.stdout + r.stderr
    linhas = registro.read_text(encoding="utf-8").splitlines()
    onde = {chave: next((i for i, li in enumerate(linhas) if chave in li), None)
            for chave in ("create-config", "set-config", "snapperd.service", "create --description")}
    assert None not in onde.values(), linhas
    assert onde["create-config"] < onde["set-config"] < onde["snapperd.service"] < onde["create --description"], linhas
    assert "try-restart" in linhas[onde["snapperd.service"]], "parado, ele tem de continuar parado"
    # o /home (aqui um btrfs separado) ganha a dele, sem linha do tempo, também antes de o snapperd reler tudo
    da_home = [i for i, li in enumerate(linhas) if li.startswith("snapper --no-dbus -c home ")]
    assert "create-config /home" in linhas[da_home[0]] and da_home[-1] < onde["snapperd.service"], linhas
    assert all(x in linhas[da_home[-1]] for x in ("TIMELINE_CREATE=no", "NUMBER_LIMIT=2-12", "FREE_LIMIT=0.2")), linhas
