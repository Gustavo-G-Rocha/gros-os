"""Tema (contraste, formato) e sanidade dos arquivos que vão nos pacotes."""
import configparser
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "theme"))
sys.path.insert(0, str(RAIZ / "agent"))

import gerar  # noqa: E402


def tokens():
    t = gerar.ler_tokens(RAIZ / "distro.conf")
    for modo, d in t["temas"].items():
        d["_modo"] = modo
    return t


def test_contraste_obrigatorio_passa():
    assert gerar.checar(tokens()) == []


def test_numeros_do_plano_mestre_conferem():
    """Seção 6.2 do plano: os números publicados têm de bater com o cálculo."""
    e, c = tokens()["temas"]["escuro"], tokens()["temas"]["claro"]
    assert round(gerar.contraste(e["texto"], e["fundo"]), 1) == 16.1
    assert round(gerar.contraste(c["texto"], c["fundo"]), 1) == 16.2
    assert round(gerar.contraste(e["primaria"], e["fundo"]), 1) == 11.1
    assert round(gerar.contraste(c["primaria"], c["fundo"]), 2) == 1.55     # âmbar ilegível no claro
    assert round(gerar.contraste(c["destaque"], c["fundo"]), 2) == 4.35
    assert round(gerar.contraste(e["destaque"], e["fundo"]), 1) == 5.4
    assert round(gerar.contraste(c["link"], c["fundo"]), 1) == 5.4


def test_ambar_nunca_e_texto_no_tema_claro():
    c = tokens()["temas"]["claro"]
    esquema = gerar.esquema_kde("GrosLight", c)
    ambar = gerar.kde(c["primaria"])
    for linha in esquema.splitlines():
        if linha.startswith(("ForegroundLink", "ForegroundActive", "ForegroundNormal", "ForegroundVisited",
                             "ForegroundNeutral", "DecorationFocus", "DecorationHover")):
            assert ambar not in linha, linha


def test_terminal_legivel():
    t = tokens()
    for modo in ("escuro", "claro"):
        fundo = t["temas"][modo]["fundo"]
        for i, (normal, intenso) in enumerate(t["temas"][modo]["_terminal"]):
            if i == 0 and modo == "escuro":
                continue            # "preto" sobre fundo preto é o esperado
            assert gerar.contraste(normal, fundo) >= 4.5, (modo, i)
            assert gerar.contraste(intenso, fundo) >= 4.5, (modo, i)


def test_esquemas_gerados_sao_ini_validos(tmp_path):
    gerar.gerar(RAIZ / "distro.conf", tmp_path, identidade_visual=False)
    for nome in ("GrosDark", "GrosLight"):
        cp = configparser.ConfigParser(strict=True)
        cp.optionxform = str
        cp.read(tmp_path / "color-schemes" / f"{nome}.colors", encoding="utf-8")
        assert cp["General"]["ColorScheme"] == nome
        for grupo in ("Colors:Window", "Colors:View", "Colors:Button", "Colors:Selection", "Colors:Tooltip", "Colors:Header", "WM"):
            assert grupo in cp, grupo
        for chave, valor in cp["Colors:Window"].items():
            assert all(0 <= int(x) <= 255 for x in valor.split(",")), (chave, valor)
        k = configparser.ConfigParser()
        k.read(tmp_path / "konsole" / f"{nome}.colorscheme", encoding="utf-8")
        assert {"Background", "Foreground", "Color0", "Color7Intense", "General"} <= set(k.sections())


def test_json_do_claude_code_valido():
    """JSON inválido em managed-settings.d impede o Claude Code de iniciar."""
    arquivos = list((RAIZ / "packages" / "gros-agent" / "raiz").rglob("*.json"))
    assert len(arquivos) >= 4
    for a in arquivos:
        assert isinstance(json.loads(a.read_text(encoding="utf-8")), dict), a


def test_hook_registrado_bloqueia_em_falha():
    base = json.loads((RAIZ / "packages/gros-agent/raiz/etc/claude-code/managed-settings.d/10-gros-base.json").read_text())
    h = base["hooks"]["PreToolUse"][0]["hooks"][0]
    assert h["onFailure"] == "block"
    assert h["command"] == "/usr/lib/gros/agent/hooks/portao-de-risco"


def test_toda_ferramenta_mcp_do_plano_tem_classe():
    from classificar import MCP_GROS, PESO
    assert len(MCP_GROS) >= 60
    assert set(MCP_GROS.values()) <= set(PESO)


def test_cli_basico(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text())
    import os
    env = dict(os.environ, GROS_ETC=str(etc), XDG_CONFIG_HOME=str(tmp_path / "cfg"))
    gros = [sys.executable, str(RAIZ / "tools/gros/gros")]

    r = subprocess.run(gros + ["version"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.startswith("GROS ")
    r = subprocess.run(gros + ["doctor", "--brief"], capture_output=True, text=True, env=env)
    assert r.stdout.startswith("GROS · ")
    r = subprocess.run(gros + ["bench", "--atual", "x.json"], capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "--comparar" in r.stderr          # módulo carregado (não é mais "pendente")
    r = subprocess.run(gros + ["ros", "domain", "42"], capture_output=True, text=True, env=env)
    assert r.returncode == 0
    r = subprocess.run(gros + ["ros", "net", "lan"], capture_output=True, text=True, env=env)
    assert r.returncode == 0
    r = subprocess.run(gros + ["ros", "status"], capture_output=True, text=True, env=env)
    assert "ROS_DOMAIN_ID=42" in r.stdout and "ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET" in r.stdout
    r = subprocess.run(gros + ["ros", "domain", "999"], capture_output=True, text=True, env=env)
    assert r.returncode == 1
    r = subprocess.run(gros + ["agent", "status"], capture_output=True, text=True, env=env)
    assert "nível 0" in r.stdout                       # sem arquivo de nível = desligado


def test_definir_nivel(tmp_path):
    import os
    if os.geteuid() != 0:
        import pytest
        pytest.skip("precisa de root")
    env = dict(os.environ, SUDO_UID="", GROS_ETC=str(tmp_path / "gros"), GROS_ETC_CLAUDE=str(tmp_path / "claude"),
               GROS_SUDOERS_D=str(tmp_path / "sudoers.d"),
               GROS_NIVEIS=str(RAIZ / "packages/gros-agent/raiz/usr/share/gros/agent/niveis"))
    (tmp_path / "sudoers.d").mkdir()
    script = str(RAIZ / "agent" / "definir-nivel")
    nivel_json = tmp_path / "claude" / "managed-settings.d" / "20-gros-nivel.json"
    sudoers = tmp_path / "sudoers.d" / "gros-agent"

    subprocess.run([script, "3"], env=env, check=True, capture_output=True)
    assert (tmp_path / "gros" / "agent.level").read_text().strip() == "3"
    assert json.loads(nivel_json.read_text())["permissions"]["defaultMode"] == "bypassPermissions"
    assert sudoers.exists() and oct(sudoers.stat().st_mode & 0o777) == "0o440"

    subprocess.run([script, "1"], env=env, check=True, capture_output=True)
    assert json.loads(nivel_json.read_text())["permissions"]["defaultMode"] == "default"
    assert not sudoers.exists()                         # nível 1 não deixa sudo sem senha para trás

    subprocess.run([script, "0"], env=env, check=True, capture_output=True)
    assert not nivel_json.exists() and not sudoers.exists()
    assert subprocess.run([script, "7"], env=env, capture_output=True).returncode == 2


def test_definir_nivel_falha_fecha_tudo(tmp_path):
    """Se a troca de nível quebra no meio, o agente fica DESLIGADO — nunca meio solto."""
    import os
    if os.geteuid() != 0:
        import pytest
        pytest.skip("precisa de root")
    env = dict(os.environ, SUDO_UID="", GROS_ETC=str(tmp_path / "gros"), GROS_ETC_CLAUDE=str(tmp_path / "claude"),
               GROS_SUDOERS_D=str(tmp_path / "sudoers.d"), GROS_NIVEIS=str(tmp_path / "modelos"))
    (tmp_path / "sudoers.d").mkdir()
    (tmp_path / "modelos").mkdir()
    (tmp_path / "modelos" / "3.json").write_text("{ isto não é json")
    (tmp_path / "modelos" / "1.json").write_text('{"permissions": {"defaultMode": "default"}}')
    script = str(RAIZ / "agent" / "definir-nivel")
    subprocess.run([script, "1"], env=env, check=True, capture_output=True)

    r = subprocess.run([script, "3"], env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "nível 0" in r.stderr
    assert (tmp_path / "gros" / "agent.level").read_text().strip() == "0"
    assert not (tmp_path / "sudoers.d" / "gros-agent").exists()
    assert not (tmp_path / "claude" / "managed-settings.d" / "20-gros-nivel.json").exists()


def test_metapacotes_geram_control_valido(tmp_path, monkeypatch):
    """Todo metapacote do .ini vira um control bem formado; as edições só citam pacotes que existem."""
    import configparser
    import importlib.util
    spec = importlib.util.spec_from_file_location("gerar_meta", RAIZ / "tools" / "gerar-metapacotes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "SAIDA", tmp_path / "meta")
    nomes = m.gerar(sem_fornecedor=False)
    assert {"gros-lite", "gros-full", "gros-ros", "gros-eng-eletrica", "gros-estatistica"} <= set(nomes)
    reais = {p.parent.name for p in (RAIZ / "packages").glob("*/control")}
    for n in nomes:
        c = (tmp_path / "meta" / n / "control").read_text(encoding="utf-8")
        assert c.startswith(f"Package: {n}\n") and "\nDescription: " in c
        assert all(len(l) <= 100 for l in c.splitlines()), n
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    for edicao in ("gros-lite", "gros-full"):
        for meta in cp[edicao]["metas"].split():
            assert meta in reais or meta in cp.sections(), f"{edicao} cita {meta}, que não existe"
    # ROS só é dependência dura quando há repositório de fornecedor
    com = (tmp_path / "meta" / "gros-ros" / "control").read_text()
    assert "ros-lyrical-navigation2" in com.split("Description:")[0].split("Suggests:")[0]
    m.gerar(sem_fornecedor=True)
    sem = (tmp_path / "meta" / "gros-ros" / "control").read_text()
    assert "ros-lyrical-navigation2" not in sem.split("Suggests:")[0] and "Suggests:" in sem


# ------------------------------------------------------------------ tools/checar-pacotes.py

def _checar_pacotes():
    spec = importlib.util.spec_from_file_location("checar_pacotes", RAIZ / "tools" / "checar-pacotes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_rosdistro_sem_versao_nao_e_pacote_liberado(tmp_path):
    """O rplidar_ros e o plotjuggler_ros têm "release" sem "version" no Lyrical: contavam como liberados."""
    pytest.importorskip("yaml")
    arq = tmp_path / "distribution.yaml"
    arq.write_text("""repositories:
  rplidar_ros:
    release: {url: https://exemplo.invalid/rplidar.git, tags: {release: x}}
    source: {type: git, version: ros2}
  rplidar_driver:
    release: {url: https://exemplo.invalid/driver.git, version: 1.4.2-1}
  navigation2:
    release: {packages: [nav2_bringup, nav2_util], version: 1.5.4-1}
  so_fonte:
    source: {type: git, version: main}
""", encoding="utf-8")
    assert _checar_pacotes().ros_liberados("lyrical", str(arq)) == {"rplidar_driver", "nav2_bringup", "nav2_util"}


def test_pacotes_que_a_iso_instala_direto_tambem_sao_conferidos():
    """Um nome que some do Ubuntu em iso/pacotes-live.txt só aparecia com a ISO já sendo montada."""
    _, archive, _, _ = _checar_pacotes().coletar()
    assert "iso/pacotes-live.txt" in archive["calamares"] and "iso/pacotes-live.txt" in archive["linux-generic"]
    assert not any("#" in n or " " in n for n in archive)
