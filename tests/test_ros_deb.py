"""Receita dos .deb ROS compilados pelo GROS (tools/ros-deb, ADR 0017), regra udev do LiDAR e o campo
"nosso" do metapacotes.ini. Tudo aqui roda sem rede e sem ROS; o build de verdade é teste de forja."""
import configparser
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
ROS_DEB = RAIZ / "tools" / "ros-deb"
REGRA = RAIZ / "packages/gros-core/raiz/usr/lib/udev/rules.d/61-gros-lidar.rules"
GANCHO = RAIZ / "iso/ganchos/repos-50-pacotes-do-gros.sh"


def carregar(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m                      # dataclass precisa do módulo registrado
    spec.loader.exec_module(m)
    return m


rd = carregar("ros_deb_construir", ROS_DEB / "construir.py")


def ros():
    cp = configparser.ConfigParser()
    cp.read(RAIZ / "distro.conf", encoding="utf-8")
    return cp["distro"]["ros"]


def metapacotes():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    return cp


def test_fontes_ini_consistente():
    fontes = rd.ler_fontes()
    assert rd.problemas_das_fontes(fontes) == []
    assert [f.nome for f in fontes][:2] == ["microxrcedds_agent", "micro_ros_agent"]   # dependido antes
    assert {"ldlidar_stl_ros2", "micro_ros_agent"} <= {f.nome for f in fontes}


def test_fontes_ini_reprova_o_que_deve():
    ruim = rd.Fonte(nome="X-y", repo="http://exemplo", commit="master", remendos=["nao/existe.patch"],
                    cmake="-march=native", inc=0, arvore="abc", sugere=["Rviz-2"])
    erros = " ".join(rd.problemas_das_fontes([ruim, ruim]))
    for trecho in ("repetida", "inválido", "https", "SHA completo", "inc", "não existe", "proibida",
                   "sha256 da árvore", "sugere"):
        assert trecho in erros, trecho
    # --arvore serve justamente para descobrir o valor: aí a falta dele não reprova
    assert "sha256 da árvore" not in " ".join(rd.problemas_das_fontes([ruim], exigir_arvore=False))


def test_sha256_da_arvore(tmp_path):
    """O "arvore" do fontes.ini: conteúdo, caminho, bit de execução e link contam; data e ordem de criação não."""
    def montar(raiz, ordem):
        for nome in ordem:
            p = raiz / nome
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(nome.encode())
        (raiz / "vazia").mkdir()
    a, b = tmp_path / "a", tmp_path / "b"
    montar(a, ["x.txt", "src/y.cpp", "package.xml"])
    montar(b, ["package.xml", "src/y.cpp", "x.txt"])
    os.utime(b / "x.txt", (0, 0))
    assert rd.sha256_arvore(a) == rd.sha256_arvore(b)
    assert re.fullmatch(r"[0-9a-f]{64}", rd.sha256_arvore(a))
    (b / "x.txt").write_bytes(b"outro")
    assert rd.sha256_arvore(a) != rd.sha256_arvore(b)
    (b / "x.txt").write_bytes(b"x.txt")
    (b / "src/y.cpp").rename(b / "src/z.cpp")
    assert rd.sha256_arvore(a) != rd.sha256_arvore(b)
    if os.name != "nt":
        (b / "src/z.cpp").rename(b / "src/y.cpp")
        assert rd.sha256_arvore(a) == rd.sha256_arvore(b)
        (b / "x.txt").chmod(0o755)
        assert rd.sha256_arvore(a) != rd.sha256_arvore(b)


def test_ldlidar_declara_o_que_os_launch_usam():
    """Remendo 0005: sem tf2_ros/launch_ros declarados, o launch morre num sistema só com o repositório do ROS."""
    f = {x.nome: x for x in rd.ler_fontes()}["ldlidar_stl_ros2"]
    remendo = "remendos/ldlidar_stl_ros2/0005-package-xml-dependencias-dos-launch.patch"
    assert remendo in f.remendos and f.inc >= 2
    texto = (ROS_DEB / remendo).read_text(encoding="utf-8")
    for dep in ("tf2_ros", "launch_ros", "launch", "ament_index_python"):
        assert f"+  <exec_depend>{dep}</exec_depend>\n" in texto, dep
    assert f.sugere == ["rviz2"]                     # só os viewer_*.launch.py usam: opcional


def test_micro_ros_agent_declara_o_que_o_launch_usa():
    """Sem o remendo, a própria receita recusa o pacote (o launch importa launch e launch_ros)."""
    f = {x.nome: x for x in rd.ler_fontes()}["micro_ros_agent"]
    remendo = "remendos/micro_ros_agent/0001-package-xml-dependencias-do-launch.patch"
    assert remendo in f.remendos and f.inc >= 2
    texto = (ROS_DEB / remendo).read_text(encoding="utf-8")
    for dep in ("launch", "launch_ros"):
        assert f"+  <exec_depend>{dep}</exec_depend>\n" in texto, dep


def test_plotjuggler_abre_db3_avulso():
    """Dois cliques num .db3 dão o arquivo, não o metadata.yaml que o carregador de fábrica exige."""
    f = {x.nome: x for x in rd.ler_fontes()}["plotjuggler_ros"]
    texto = (ROS_DEB / f.remendos[0]).read_text(encoding="utf-8")
    assert '+  _extensions.push_back("db3");\n' in texto and '+    storageOptions.storage_id = "sqlite3";\n' in texto
    assert "+    <exec_depend>rosbag2_storage_sqlite3</exec_depend>\n" in texto


def test_conferencia_dos_launch_files(tmp_path):
    pkg = tmp_path / "meu_driver"
    (pkg / "launch").mkdir(parents=True)
    (pkg / "package.xml").write_text(
        '<package format="3"><name>meu_driver</name><depend>rclcpp</depend>'
        "<exec_depend>launch_ros</exec_depend><exec_depend>python3-yaml</exec_depend></package>", encoding="utf-8")
    (pkg / "launch/a.launch.py").write_text(
        "import os\nimport yaml\nfrom launch import LaunchDescription\nfrom launch_ros.actions import Node\n"
        "Node(package='meu_driver', executable='no')\nNode(package='tf2_ros', executable='static_transform_publisher')\n",
        encoding="utf-8")
    (pkg / "launch/ver.launch.py").write_text(
        "from ament_index_python.packages import get_package_share_directory\n"
        "Node(package=\"rviz2\", executable='rviz2')\n", encoding="utf-8")
    (pkg / "launch/b.launch.xml").write_text('<launch><node pkg="joy" exec="joy_node"/>'
                                             '<include file="$(find-pkg-share nav2_bringup)/x.py"/></launch>',
                                             encoding="utf-8")
    f = rd.Fonte(nome="meu_driver", repo="https://x", commit="0" * 40)
    faltam = rd.launch_sem_dependencia(f, pkg)
    # os, yaml (python3-yaml), launch_ros e o próprio pacote estão cobertos
    assert set(faltam) == {"launch", "tf2_ros", "ament_index_python", "rviz2", "joy", "nav2_bringup"}
    assert faltam["rviz2"] == {"ver.launch.py"}
    f.sugere = ["rviz2"]
    assert "rviz2" not in rd.launch_sem_dependencia(f, pkg)


def test_suggests_no_control_do_bloom():
    control = ("Source: ros-lyrical-x\nMaintainer: A <a@b>\nBuild-Depends: debhelper\n\n"
               "Package: ros-lyrical-x\nArchitecture: any\nDepends: ${shlibs:Depends}, ros-lyrical-tf2-ros\n"
               "Description: X\n")
    assert rd.com_suggests(control, []) == control
    novo = rd.com_suggests(control, ["ros-lyrical-rviz2"])
    assert "ros-lyrical-tf2-ros\nSuggests: ros-lyrical-rviz2\nDescription: X\n" in novo
    with pytest.raises(ValueError):
        rd.com_suggests(novo, ["ros-lyrical-rviz2"])            # já tem
    with pytest.raises(ValueError):
        rd.com_suggests("Source: x\n", ["ros-lyrical-rviz2"])   # formato inesperado


def test_todo_remendo_esta_em_uso_e_tem_cabecalho():
    usados = {r for f in rd.ler_fontes() for r in f.remendos}
    existentes = {str(p.relative_to(ROS_DEB)).replace(os.sep, "/") for p in (ROS_DEB / "remendos").rglob("*.patch")}
    assert existentes == usados, "remendo órfão ou faltando no fontes.ini"
    for r in usados:
        texto = (ROS_DEB / r).read_text(encoding="utf-8")
        assert texto.startswith("Description: ") and "\n---\n" in texto, r      # cabeçalho DEP-3
        assert "\r" not in texto, r


def test_package_xml_nosso_valido():
    import xml.etree.ElementTree as ET
    for f in rd.ler_fontes():
        if f.package_xml:
            raiz = ET.parse(ROS_DEB / f.package_xml).getroot()
            assert raiz.tag == "package" and raiz.get("format") == "3"
            assert raiz.findtext("name") == f.nome
            assert raiz.find("export/build_type") is not None
            m = raiz.find("maintainer")
            assert m.get("email") == "@MANTENEDOR_EMAIL@"        # vem do distro.conf, não fica duplicado


def test_nosso_tem_receita():
    """Todo pacote do campo 'nosso' precisa sair de tools/ros-deb (senão a ISO não acha o .deb)."""
    receitas = {f.deb(ros()) for f in rd.ler_fontes()}
    cp = metapacotes()
    pedidos = {p for s in cp.sections() for p in cp[s].get("nosso", "").split()}
    assert pedidos, "nenhum 'nosso' no metapacotes.ini?"
    recomendados = {p for s in cp.sections() for p in cp[s].get("nosso_recomenda", "").split()}
    assert pedidos | recomendados <= receitas, (pedidos | recomendados) - receitas
    # Depends aqui deixaria o gros-ros sem instalar onde só há o repositório do ROS (ADR 0049)
    assert "ros-lyrical-plotjuggler-ros" in recomendados and not cp["gros-ros"].get("nosso")
    drivers = cp["gros-robot-drivers"]
    assert {"ros-lyrical-ldlidar-stl-ros2", "ros-lyrical-micro-ros-agent"} <= set(drivers["nosso"].split())
    # (o "compilar" ainda lista o usb_cam, sem .deb para resolute — ADR 0007)
    compilar = drivers.get("compilar", "")
    assert "ldlidar" not in compilar and "micro_ros_agent" not in compilar, "LD06/LD19 e micro-ROS agent já têm receita"


def test_nosso_vira_depends_e_suggests_sem_fornecedor(tmp_path, monkeypatch):
    m = carregar("gerar_meta_ros", RAIZ / "tools" / "gerar-metapacotes.py")
    monkeypatch.setattr(m, "SAIDA", tmp_path / "meta")

    def campos(texto):
        depends = re.search(r"^Depends:(.*?)(?=^\S)", texto, re.S | re.M)
        suggests = re.search(r"^Suggests:(.*?)(?=^\S)", texto, re.S | re.M)
        return (depends.group(1) if depends else ""), (suggests.group(1) if suggests else "")

    def recomenda(nome):
        texto = (tmp_path / f"meta/{nome}/control").read_text(encoding="utf-8")
        achado = re.search(r"^Recommends:(.*?)(?=^\S)", texto, re.S | re.M)
        return achado.group(1) if achado else ""

    m.gerar(sem_fornecedor=False)
    assert "ros-lyrical-plotjuggler-ros" in recomenda("gros-ros")
    assert "plotjuggler-ros" not in campos((tmp_path / "meta/gros-ros/control").read_text(encoding="utf-8"))[0]
    dep, sug = campos((tmp_path / "meta/gros-robot-drivers/control").read_text(encoding="utf-8"))
    assert "ros-lyrical-ldlidar-stl-ros2" in dep and "ros-lyrical-micro-ros-agent" in dep and not sug
    m.gerar(sem_fornecedor=True)
    assert not recomenda("gros-ros")
    assert "ros-lyrical-plotjuggler-ros" in campos((tmp_path / "meta/gros-ros/control").read_text(encoding="utf-8"))[1]
    d = tmp_path / "meta/gros-robot-drivers"
    dep, sug = campos((d / "control").read_text(encoding="utf-8"))
    assert "ros-lyrical-ldlidar-stl-ros2" not in dep and "ros-lyrical-ldlidar-stl-ros2" in sug
    pend = (d / "raiz/usr/share/gros/pendentes/gros-robot-drivers.txt").read_text(encoding="utf-8")
    assert "compilado pelo GROS" in pend


def test_flags_de_cpu():
    ubuntu = ("/usr/bin/c++ -DX -g -O2 -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer -flto=auto "
              "-ffat-lto-objects -fstack-protector-strong -fstack-clash-protection -fcf-protection "
              "-std=gnu++20 -o a.o -c a.cpp")
    vistas, ruins, flags = rd.checar_flags(ubuntu + "\ncd /x && /usr/bin/cc -march=x86-64 -mtune=generic -c b.c\n"
                                           "/usr/bin/c++ -o prog a.o b.o -lrclcpp\n")
    assert vistas == 2 and ruins == [] and "-O2" in flags
    for ruim in ("-march=native", "-march=x86-64-v3", "-march=x86-64-v2", "-mtune=native", "-mavx2", "-mavx",
                 "-mfma", "-march=haswell", "-mbmi2"):
        v, r, _ = rd.checar_flags(f"/usr/bin/g++ -O2 {ruim} -c x.cpp")
        assert v == 1 and len(r) == 1, ruim
    assert rd.checar_flags("make[2]: Entering directory\n")[0] == 0
    assert rd.REG_AVX.search("vmovdqu %ymm0,(%rax)") and not rd.REG_AVX.search("movdqu %xmm0,(%rax)")


@pytest.mark.parametrize("instrucao", [
    "vmovdqu %ymm0,(%rax)", "vpaddd %zmm1,%zmm2,%zmm3{%k1}", "vzeroupper",
    "vpbroadcastd %xmm0,%xmm1", "vfmadd231ps %xmm2,%xmm1,%xmm0", "vpsllvd %xmm2,%xmm1,%xmm0",
    "vcvtph2ps %xmm0,%xmm1", "vmovq %xmm0,%rax", "vpxor %xmm0,%xmm0,%xmm0",
    "shlx %rax,%rbx,%rcx", "rorx $0x3,%eax,%edx", "pdep %rax,%rbx,%rcx", "pext %eax,%ebx,%ecx",
    "andn %eax,%ebx,%ecx", "bzhi %eax,%ebx,%ecx", "mulx %rax,%rbx,%rcx", "blsr %eax,%ebx",
    "lzcnt %eax,%eax", "movbe (%rdi),%eax", "movbel %eax,(%rdi)", "lock andn %eax,%ebx,%ecx",
])
def test_binario_reprova_x86_64_v3(instrucao):
    linha = f"  4011a0:\t{instrucao}"
    assert rd.instrucao_proibida(linha), instrucao
    assert rd.instrucoes_proibidas(f"0000000000401000 <f>:\n{linha}\n{linha}\n") \
        == {rd.instrucao_proibida(linha): (2, instrucao)}


@pytest.mark.parametrize("instrucao", [
    "movdqu %xmm0,(%rax)", "pxor %xmm0,%xmm0", "andnps %xmm1,%xmm0", "andnpd %xmm1,%xmm0",
    "pextrw $0x1,%xmm0,%eax", "pshufb %xmm1,%xmm0", "tzcnt %eax,%eax", "rep bsf %eax,%eax",
    "bsr %eax,%eax", "shl %cl,%eax", "ror $0x3,%eax", "mov %rax,%rbx", "movb $0x0,(%rax)",
    "notrack jmp *%rax", "call 401000 <f>", "verw %ax", "nopw 0x0(%rax,%rax,1)",
])
def test_binario_aceita_x86_64_basico(instrucao):
    assert rd.instrucao_proibida(f"  4011a0:\t{instrucao}") == "", instrucao
    assert rd.instrucao_proibida("0000000000401000 <main>:") == ""
    assert rd.instrucao_proibida("Disassembly of section .text:") == ""


def test_injecao_no_debian_rules_do_bloom():
    modelos = [Path(f"/usr/lib/python3/dist-packages/bloom/generators/debian/templates/{t}/rules.em")
               for t in ("ament_cmake", "cmake")]
    # modelo .em do bloom: "$@@" é o escape do empy para "$@"
    textos = [p.read_text().replace("$@@", "$@") for p in modelos if p.is_file()] or [
        "%:\n\tdh $@ -v --buildsystem=cmake\n\noverride_dh_auto_configure:\n\tdh_auto_configure -- \\\n"
        "\t\t-DCMAKE_PREFIX_PATH=\"/opt\" \\\n\t\t$(BUILD_TESTING_ARG)\n"]
    for t in textos:
        novo = rd.ajustar_rules(t)
        assert "$(BUILD_TESTING_ARG) \\\n\t\t$(GROS_CMAKE_ARGS)" in novo
        assert "\tdh $@ --parallel -v" in novo
    with pytest.raises(ValueError):
        rd.ajustar_rules("sem o marcador")
    with pytest.raises(ValueError):
        rd.ajustar_rules("$(BUILD_TESTING_ARG)\n")          # sem a linha do dh


def test_dependencias_de_build_nao_atendidas():
    assert rd.nomes_unmet("debhelper (>= 9.0.0) ros-lyrical-a <!nocheck> b | c d:any") == \
        ["debhelper", "ros-lyrical-a", "b", "d"]


def test_regra_udev_do_lidar():
    texto = REGRA.read_text(encoding="utf-8")
    link = 'ATTRS{idVendor}=="10c4", ATTRS{idProduct}=="ea60", SYMLINK+="ldlidar"'
    assert link in texto
    # decisão nº 25: sem o driver instalado, a regra acaba antes do link
    regras = [l for l in texto.splitlines() if l and not l.startswith("#")]
    so_com_driver = f'TEST!="/opt/ros/{ros()}/share/ldlidar_stl_ros2", GOTO="gros_lidar_fim"'
    assert so_com_driver in regras and regras.index(so_com_driver) < regras.index(link)
    assert "MODE" not in texto.split("LABEL")[0].split("SUBSYSTEM!=")[1]   # permissão fica no 60-gros-serial
    assert 'GOTO="gros_lidar_fim"' in texto and 'LABEL="gros_lidar_fim"' in texto
    # o link da regra é a porta padrão do launch do LD06/LD19 (remendo 0002)
    remendo = (ROS_DEB / "remendos/ldlidar_stl_ros2/0002-launch-porta-como-argumento.patch").read_text(encoding="utf-8")
    assert remendo.count("default_value='/dev/ldlidar'") == 2
    if shutil.which("udevadm"):
        r = subprocess.run(["udevadm", "verify", str(REGRA)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr


DEBS_ROS = ["ros-lyrical-ldlidar-stl-ros2_3.0.0-2resolute_amd64.deb",
            "ros-lyrical-micro-ros-agent_7.0.0-2resolute_amd64.deb",
            "ros-lyrical-plotjuggler-ros_2.3.1-1resolute_amd64.deb",
            "ros-lyrical-microxrcedds-agent_3.0.2-1resolute_amd64.deb"]


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="precisa de bash de Linux")
@pytest.mark.parametrize("edicao,sem_fornecedor,debs,falta", [
    ("full", "0", [], "ros-lyrical-ldlidar-stl-ros2"),
    ("full", "0", DEBS_ROS, ""),
    # o microxrcedds-agent não está em "nosso", mas o micro-ros-agent depende dele: tem de ser exigido
    ("full", "0", DEBS_ROS[:3], "ros-lyrical-microxrcedds-agent"),
    ("full", "1", [], ""),
    # a Lite leva o gros-ros: o plugin do PlotJuggler é recomendado, e o apt o deixaria de fora calado
    ("lite", "0", [], "ros-lyrical-plotjuggler-ros"),
    ("lite", "0", DEBS_ROS, ""),
    ("lite", "1", [], ""),
])
def test_gancho_da_iso_confere_dist(tmp_path, edicao, sem_fornecedor, debs, falta):
    (tmp_path / "packages").mkdir()
    shutil.copy(RAIZ / "packages" / "metapacotes.ini", tmp_path / "packages")
    (tmp_path / "tools" / "ros-deb").mkdir(parents=True)
    shutil.copy(ROS_DEB / "fontes.ini", tmp_path / "tools" / "ros-deb")
    (tmp_path / "dist" / "ros").mkdir(parents=True)
    for d in debs:
        (tmp_path / "dist" / "ros" / d).write_bytes(b"")
    script = f'log() {{ echo "log: $*"; }}; REPO="{tmp_path}"; EDICAO={edicao}; ROS={ros()}; ' \
             f'SEM_FORNECEDOR={sem_fornecedor}; . "{GANCHO}"; echo depois'
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert r.returncode == (1 if falta else 0), r.stdout + r.stderr
    if falta:
        assert falta in r.stderr and "make ros-deb" in r.stderr and "tools/ros-deb/construir.py" in r.stderr
    else:
        assert "depois" in r.stdout


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="precisa de bash de Linux")
def test_gancho_da_iso_confere_a_meta_opcional(tmp_path):
    """gros-robot-drivers entra na Lite como opcional (decisão nº 26): sem o .deb, o apt a deixaria de fora calado."""
    (tmp_path / "packages").mkdir()
    texto = (RAIZ / "packages/metapacotes.ini").read_text(encoding="utf-8")
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(texto)
    cp["gros-lite"]["metas_opcionais"] = "gros-robot-drivers"
    with open(tmp_path / "packages/metapacotes.ini", "w", encoding="utf-8") as f:
        cp.write(f)
    (tmp_path / "tools/ros-deb").mkdir(parents=True)
    shutil.copy(ROS_DEB / "fontes.ini", tmp_path / "tools/ros-deb")
    (tmp_path / "dist").mkdir()
    r = subprocess.run(["bash", "-c", f'log() {{ :; }}; REPO="{tmp_path}"; EDICAO=lite; ROS={ros()}; SEM_FORNECEDOR=0; . "{GANCHO}"'],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "ros-lyrical-ldlidar-stl-ros2" in r.stderr, r.stdout + r.stderr


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="precisa de bash de Linux")
@pytest.mark.parametrize("edicao,chegam", [("lite", ["ros/driver.deb"]), ("full", ["extras/rstudio.deb", "ros/driver.deb"])])
def test_montagem_leva_os_drivers_nas_duas_edicoes(tmp_path, edicao, chegam):
    """Os drivers compilados vão na Lite e na Full; os programas de terceiros, só na Full. O que havia em dist/ sai."""
    repo, artefatos, binarios = tmp_path / "repo", tmp_path / "artefatos", tmp_path / "bin"
    for d in (repo / "forja", repo / "dist/ros", repo / "dist/extras", artefatos / "ros", artefatos / "extras", binarios):
        d.mkdir(parents=True)
    shutil.copy(RAIZ / "forja/montar-iso.sh", repo / "forja")
    for nome, corpo in (("make", "exit 0"), ("git", "exit 0"), ("sudo", "cd dist && ls ros/*.deb extras/*.deb 2>/dev/null; exit 0")):
        (binarios / nome).write_text(f"#!/bin/sh\n{corpo}\n")
        (binarios / nome).chmod(0o755)
    for velho in ("ros/velho.deb", "extras/velho.deb"):
        (repo / "dist" / velho).write_text("")
    (artefatos / "ros/driver.deb").write_text("")
    (artefatos / "extras/rstudio.deb").write_text("")
    env = {**os.environ, "HOME": str(tmp_path), "GROS_ARTEFATOS": str(artefatos), "PATH": f"{binarios}:{os.environ['PATH']}"}
    r = subprocess.run(["bash", str(repo / "forja/montar-iso.sh"), edicao], env=env)
    log = (tmp_path / f"gros-lab/logs/iso-{edicao}.log").read_text()
    assert r.returncode == 0 and sorted(l for l in log.split() if l.endswith(".deb")) == chegam, log


def test_etapa_gros_da_iso_repete_a_conferencia():
    """Quem refaz só a etapa gros (--refazer gros) não passa pelo gancho da etapa repos."""
    texto = (RAIZ / "iso" / "construir.sh").read_text(encoding="utf-8")
    etapa = texto.split("# ---------------------------------------------------------------- gros", 1)[1]
    assert etapa.index('. "$REPO/iso/ganchos/repos-50-pacotes-do-gros.sh"') < etapa.index('apt_instalar "gros-$EDICAO"')


def test_march_padrao_do_gcc():
    """Nas máquinas do GitHub (variante amd64v3) o gcc gera x86-64-v3 sem flag nenhuma no log."""
    ajuda = "  -march=                     \t\t%s\n  Known valid arguments for -march= option:\n    i386 x86-64 x86-64-v3\n"
    assert rd.march_padrao(ajuda % "x86-64-v3") == "x86-64-v3" and rd.march_padrao(ajuda % "x86-64") == "x86-64"
    assert rd.march_padrao("") == ""


@pytest.mark.skipif(not shutil.which("bash") or os.name == "nt", reason="precisa de bash de Linux")
def test_fumaca_compila_so_a_receita_que_falta(tmp_path):
    """dist/ros não vai no git: numa máquina nova a fumaça chama o construir-limpo.sh com o que falta, e só com isso."""
    texto = (ROS_DEB / "testar-instalacao.sh").read_text(encoding="utf-8")
    trecho = texto[texto.index("faltam=()"):texto.index('mkdir -p "$LUGAR"')]
    (tmp_path / "tools/ros-deb").mkdir(parents=True)
    (tmp_path / "dist/ros").mkdir(parents=True)
    shutil.copy(ROS_DEB / "fontes.ini", tmp_path / "tools/ros-deb")
    limpo = tmp_path / "tools/ros-deb/construir-limpo.sh"
    limpo.write_text('#!/bin/sh\necho "compila $* em $GROS_CHROOT_BASE"\nexit "${FALHAR:-0}"\n')
    limpo.chmod(0o755)

    def rodar(**env):
        return subprocess.run(["bash", "-euo", "pipefail", "-c", f'RAIZ="{tmp_path}"; ROS={ros()}; BASE=/b\n{trecho}\necho segue'],
                              capture_output=True, text=True, env={**os.environ, **env})
    receitas = [f.nome for f in rd.ler_fontes()]
    assert f"compila {' '.join(receitas)} em /b\nsegue" in rodar().stdout
    r = rodar(FALHAR="3")
    assert r.returncode == 3 and "segue" not in r.stdout
    for nome in receitas[1:]:
        (tmp_path / f"dist/ros/ros-{ros()}-{nome.replace('_', '-')}_1.0-1_amd64.deb").write_text("")
    assert f"compila {receitas[0]} em /b\nsegue" in rodar().stdout
    (tmp_path / f"dist/ros/ros-{ros()}-{receitas[0].replace('_', '-')}_1.0-1_amd64.deb").write_text("")
    assert rodar().stdout == "segue\n"


def test_makefile_ros_deb():
    texto = (RAIZ / "Makefile").read_text(encoding="utf-8")
    alvo = re.search(r"^ros-deb:\n\t(.*)$", texto, re.M).group(1)
    assert "--isolar-rede" in alvo, "o caminho padrão tem de provar que o build não baixa nada"
    assert re.search(r"^fumaca-ros-deb:\n\ttools/ros-deb/testar-instalacao.sh", texto, re.M)
    assert re.search(r"^ros-deb-limpo:\n\ttools/ros-deb/construir-limpo.sh", texto, re.M)
    assert re.search(r"^ponta-a-ponta-ros-deb:\n\ttools/ros-deb/testar-ponta-a-ponta.sh", texto, re.M)
    # ferramenta permanente não aponta para o diretório de um agente
    assert "ag-12" not in (ROS_DEB / "testar-instalacao.sh").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt" or not shutil.which("gpg"), reason="precisa de bash de Linux e gpg")
@pytest.mark.parametrize("caso", ["certo", "segunda_chave", "outra_chave", "ilegivel", "vazio"])
def test_instalacao_confere_o_chaveiro_do_ros(tmp_path, caso):
    """O chaveiro do ROS tem de ter exatamente a chave esperada; uma segunda chave anexada entraria no apt."""
    origem = RAIZ / "packages/gros-repos/raiz/usr/share"
    share = tmp_path / "packages/gros-repos/raiz/usr/share"
    shutil.copytree(origem, share)
    (tmp_path / "tools/ros-deb").mkdir(parents=True)
    script = shutil.copy2(ROS_DEB / "testar-instalacao.sh", tmp_path / "tools/ros-deb")
    shutil.copy(RAIZ / "distro.conf", tmp_path)
    chave = share / "keyrings/gros-ros.gpg"
    outra = subprocess.run(["gpg", "--homedir", str(tmp_path), "--dearmor", "-o", "-",
                            str(share / "keyrings/gros-microsoft.asc")], capture_output=True, check=True).stdout
    assert outra
    boa = chave.read_bytes()
    chave.write_bytes({"certo": boa, "segunda_chave": boa + outra, "outra_chave": outra,
                       "ilegivel": b"nao e um chaveiro", "vazio": b""}[caso])
    # a base não existe: com o chaveiro certo o script para logo depois, sem tocar em nada
    r = subprocess.run(["bash", script, str(tmp_path / "sem-base"), str(tmp_path / "trab")],
                       capture_output=True, text=True)
    assert r.returncode == 1
    if caso == "certo":
        assert "precisa de root" in r.stderr or "chroot base não encontrado" in r.stderr, r.stderr
    else:
        esperado = "falta " if caso == "vazio" else "chaveiro do ROS inesperado"
        assert esperado in r.stderr and "precisa de root" not in r.stderr, r.stderr
    assert not (tmp_path / "trab").exists()
