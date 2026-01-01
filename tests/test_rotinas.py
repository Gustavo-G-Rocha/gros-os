"""Rotinas do GROS (plano 5.10/5.14; ADR 0012) com comandos falsos: condições, saúde diária, atualização
semanal com rollback, diagnóstico de falha, higiene do ROS, tendência do bench e o mensageiro (IA falsa)."""
import argparse
import configparser
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
ROT = RAIZ / "agent" / "rotinas"
CLI = RAIZ / "tools" / "gros" / "cli"
UNIDADES_USUARIO = RAIZ / "packages" / "gros-agent" / "raiz" / "usr" / "lib" / "systemd" / "user"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="rotinas rodam em Linux")


def falso(caminho: Path, corpo: str) -> str:
    caminho.write_text("#!/bin/sh\n" + corpo + "\n")
    caminho.chmod(0o755)
    return str(caminho)


@pytest.fixture
def amb(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "agent.level").write_text("3\n")
    (etc / "agent.conf").write_text((RAIZ / "packages/gros-agent/raiz/etc/gros/agent.conf").read_text(encoding="utf-8"))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    notif = tmp_path / "notificacoes.log"
    energia = tmp_path / "power"
    energia.mkdir()
    gros = falso(bin_ / "gros", 'case "$1 $2" in "mode is-not") exit 0;; "doctor --brief") echo "GROS · tudo certo";; '
                                '"doctor "*) exit 0;; *) exit 3;; esac')
    env = {
        "PATH": f"{bin_}:/usr/bin:/bin",
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "GROS_ETC": str(etc),
        "GROS_ROTINAS_DIR": str(tmp_path / "relatorios"),
        "GROS_POWER_SUPPLY": str(energia),
        "GROS_GROS_CMD": gros,
        "GROS_AGENT_DIR": str(RAIZ / "agent"),
        "GROS_ESTADO_AGENTE": str(tmp_path / "estado"),
        "GROS_REGISTRO_FORCAR_RESERVA": "1",
        "GROS_JOURNAL": str(tmp_path / "journal.jsonl"),
        "GROS_NOTIFY_CMD": falso(bin_ / "notificar", f'printf "%s\\n" "$@" >> "{notif}"'),
        "GROS_AGORA": "03:10",
        "GROS_MENSAGEIRO_ESTADO": str(tmp_path / "mensageiro.json"),
        "GROS_BENCH_DIR": str(tmp_path / "bench"),
        "GROS_CLI_DIR": str(CLI),                    # o bench.py do repositório, mesmo com um gros-core instalado
        "GROS_PROC": str(tmp_path / "proc"),
        "GROS_BAGS_DIR": str(tmp_path / "srv-ros-bags"),
        "GROS_LIVRE_GB": "50",
    }
    (tmp_path / "proc").mkdir()
    falso(bin_ / "loginctl", "exit 0")               # ninguém na frente do PC; sessao() põe alguém
    return {"tmp": tmp_path, "etc": etc, "bin": bin_, "home": home, "env": env, "notif": notif, "energia": energia}


def rodar(amb, script, *args, extra=None):
    env = dict(amb["env"], **(extra or {}))
    r = subprocess.run([sys.executable, str(ROT / script), *args], capture_output=True, text=True, env=env, timeout=120)
    return r


def registros(amb):
    arq = amb["tmp"] / "estado" / "mudancas.jsonl"
    return [json.loads(l) for l in arq.read_text().splitlines()] if arq.exists() else []


def comum(amb, monkeypatch):
    for k, v in amb["env"].items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(ROT))
    sys.path.insert(0, str(RAIZ / "agent"))
    import importlib
    import ganchos
    importlib.reload(ganchos)
    import _comum
    importlib.reload(_comum)
    return _comum


# ======================================================================== condições e perfil

def test_janela_bateria_modo_ros_e_emergencia(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    assert c.na_janela()
    monkeypatch.setenv("GROS_AGORA", "10:00")
    assert not c.na_janela()
    assert c.condicoes("saude-diaria") == (False, "fora da janela 02:00-05:00")
    assert c.condicoes("saude-diaria", agora=True)[0]                     # --agora pula só a janela
    assert c.condicoes("diagnostico-de-falha")[0]                         # diagnóstico não tem hora
    monkeypatch.setenv("GROS_AGORA", "03:00")
    # bateria: com bateria e sem tomada, não roda; desktop sem bateria, roda
    bat = amb["energia"] / "BAT0"
    bat.mkdir()
    (bat / "type").write_text("Battery\n")
    ac = amb["energia"] / "AC"
    ac.mkdir()
    (ac / "type").write_text("Mains\n")
    (ac / "online").write_text("0\n")
    assert c.na_bateria() and c.condicoes("saude-diaria") == (False, "na bateria")
    (ac / "online").write_text("1\n")
    assert not c.na_bateria()
    # Modo ROS: 1 = ligado; 3 (subcomando ainda não existe) = não está em Modo ROS
    for codigo, esperado in ((0, False), (1, True), (3, False), (2, False)):
        falso(amb["bin"] / f"gros{codigo}", f"exit {codigo}")
        monkeypatch.setenv("GROS_GROS_CMD", str(amb["bin"] / f"gros{codigo}"))
        assert c.em_modo_ros() is esperado, codigo
    monkeypatch.setenv("GROS_GROS_CMD", "/nao/existe/gros")
    assert not c.em_modo_ros()
    (amb["etc"] / "agent.disabled").touch()
    assert c.condicoes("saude-diaria") == (False, "agente em parada de emergência")


def test_janela_que_vira_a_meia_noite(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    conf = (amb["etc"] / "agent.conf").read_text().replace("janela_rotinas = 02:00-05:00", "janela_rotinas = 23:00-02:00", 1)
    (amb["etc"] / "agent.conf").write_text(conf)
    for hora, dentro in (("23:30", True), ("01:59", True), ("02:00", False), ("12:00", False)):
        monkeypatch.setenv("GROS_AGORA", hora)
        assert c.na_janela() is dentro, hora


def test_quer_ia_por_perfil(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    assert c.quer_ia("saude-diaria", True) and not c.quer_ia("saude-diaria", False)
    assert c.quer_ia("diagnostico-de-falha", True)
    assert not c.quer_ia("higiene-ros", True) and not c.quer_ia("tendencia-bench", True)
    conf = (amb["etc"] / "agent.conf").read_text().replace("perfil = pro", "perfil = max", 1)
    (amb["etc"] / "agent.conf").write_text(conf)
    assert c.quer_ia("higiene-ros", False) and c.quer_ia("tendencia-bench", False)


def test_condicoes_script_para_o_execcondition(amb):
    assert rodar(amb, "condicoes", "saude-diaria").returncode == 0
    assert rodar(amb, "condicoes", "saude-diaria", extra={"GROS_AGORA": "14:00"}).returncode == 1
    (amb["etc"] / "agent.disabled").touch()
    assert rodar(amb, "condicoes", "diagnostico-de-falha").returncode == 1


# ======================================================================== saúde diária

def test_saude_diaria_acha_unidade_com_falha_e_pede_ia_no_pro(amb):
    falso(amb["bin"] / "systemctl", 'echo "gros-primeiro-boot.service loaded failed failed GROS primeiro boot"')
    falso(amb["bin"] / "journalctl", 'exit 0')
    falso(amb["bin"] / "smartctl", 'case "$1" in --scan) echo "/dev/sda -d sat # x";; -H) echo "SMART overall-health self-assessment test result: PASSED";; esac')
    r = rodar(amb, "saude-diaria")
    assert r.returncode == 0, r.stderr
    reg = registros(amb)[-1]
    assert reg["tipo"] == "rotina" and reg["rotina"] == "saude-diaria" and reg["nivel"] == "problema"
    assert "gros-primeiro-boot.service" in reg["resumo"] and reg["pedir_ia"] is True
    texto = Path(reg["relatorio"]).read_text()
    assert "SMART /dev/sda: ok" in texto and "quem confere é o mensageiro" in texto


def test_saude_diaria_tudo_certo_nao_pede_ia(amb):
    falso(amb["bin"] / "systemctl", 'exit 0')
    falso(amb["bin"] / "journalctl", 'exit 0')
    r = rodar(amb, "saude-diaria")
    assert r.returncode == 0
    reg = registros(amb)[-1]
    # o disco do laboratório pode estar cheio; o que importa: sem unidade falha, sem pedido de IA à toa
    assert "unidades com falha" not in reg["resumo"]
    assert reg["pedir_ia"] is (reg["nivel"] == "problema")


def test_rotina_fora_da_janela_nao_roda(amb):
    r = rodar(amb, "saude-diaria", extra={"GROS_AGORA": "15:00"})
    assert r.returncode == 0 and "não rodou (fora da janela" in r.stdout
    assert registros(amb) == []


# ======================================================================== atualização semanal

def montar_atualizacao(amb, pacotes=2, upgrade_codigo=0, quebra=None, rollback_codigo=0, antes_quebrado=None):
    """apt-get falso, snapper falso e testes de fumaça falsos. 'quebra': teste que passa a falhar depois do upgrade."""
    t = amb["tmp"]
    log = t / "comandos.log"
    sim = "".join(f"Inst pacote{i} [1.0] (1.1 Ubuntu:26.04/resolute-updates [amd64])\\n" for i in range(pacotes))
    falso(t / "apt-get", f'''echo "apt-get $*" >> "{log}"
case "$*" in
  *" update") exit 0 ;;
  *"-s "*) printf "{sim}" ;;
  *" upgrade") touch "{t}/atualizou"; exit {upgrade_codigo} ;;
esac''')
    numero = t / "numero"
    numero.write_text("6")
    falso(t / "snapper", f'''echo "snapper $*" >> "{log}"
case "$*" in
  *" create "*) n=$(($(cat "{numero}") + 1)); echo $n > "{numero}"; echo $n ;;
  *" undochange "*) rm -f "{t}/atualizou"; exit {rollback_codigo} ;;
esac''')
    fum = t / "fumaca.d"
    fum.mkdir()
    falso(fum / "10-sempre-ok", "exit 0")
    falso(fum / "20-nao-se-aplica", "exit 77")
    if quebra:
        falso(fum / quebra, f'[ -e "{t}/atualizou" ] && {{ echo "quebrou depois do upgrade"; exit 1; }}; exit 0')
    if antes_quebrado:
        falso(fum / antes_quebrado, 'echo "já estava quebrado"; exit 1')
    return {"GROS_APT_CMD": str(t / "apt-get"), "GROS_SNAPPER_CMD": str(t / "snapper"), "GROS_FUMACA_DIR": str(fum)}, log


def test_atualizacao_nada_para_atualizar(amb):
    extra, log = montar_atualizacao(amb, pacotes=0)
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0, r.stderr
    assert "snapper" not in log.read_text() and " upgrade" not in log.read_text().replace("-s -o Debug::NoLocking=1 --with-new-pkgs upgrade", "")
    assert registros(amb)[-1]["resumo"] == "nada para atualizar"


def test_atualizacao_tudo_certo(amb):
    extra, log = montar_atualizacao(amb)
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0, r.stderr
    cmds = log.read_text()
    assert "--type pre" in cmds and "--type post" in cmds and "--pre-number 7" in cmds
    assert "-y -o DPkg::Lock::Timeout=900" in cmds and "undochange" not in cmds
    reg = registros(amb)[-1]
    assert reg["nivel"] == "ok" and "2 pacote(s) atualizado(s)" in reg["resumo"] and reg["pedir_ia"] is False
    assert reg["pre"] == 7 and reg["pos"] == 8


def test_atualizacao_regressao_faz_rollback(amb):
    extra, log = montar_atualizacao(amb, quebra="30-ros")
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0, r.stderr
    assert "undochange 7..8" in log.read_text()
    reg = registros(amb)[-1]
    assert reg["nivel"] == "falhou" and "30-ros" in reg["resumo"] and "rollback automático ok" in reg["resumo"]
    assert reg["pedir_ia"] is True
    assert "REGRESSÃO 30-ros" in Path(reg["relatorio"]).read_text()


def test_atualizacao_o_que_ja_estava_quebrado_nao_derruba(amb):
    extra, log = montar_atualizacao(amb, antes_quebrado="40-ja-quebrado")
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0
    assert "undochange" not in log.read_text() and registros(amb)[-1]["nivel"] == "ok"


def test_atualizacao_teste_instavel_conferido_duas_vezes(amb):
    extra, log = montar_atualizacao(amb)
    cont = amb["tmp"] / "contador"
    cont.write_text("0")
    # passa antes; falha só na 1ª conferência depois do upgrade; passa na 2ª
    falso(Path(extra["GROS_FUMACA_DIR"]) / "50-instavel",
          f'n=$(cat "{cont}"); echo $((n+1)) > "{cont}"; [ "$n" = 1 ] && exit 1; exit 0')
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0
    assert "undochange" not in log.read_text() and registros(amb)[-1]["nivel"] == "ok"


def test_atualizacao_upgrade_que_falha_volta(amb):
    extra, log = montar_atualizacao(amb, upgrade_codigo=100)
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0
    assert "undochange 7..8" in log.read_text()
    assert "o apt upgrade falhou" in registros(amb)[-1]["resumo"]


def test_atualizacao_rollback_que_falha_e_critico(amb):
    extra, log = montar_atualizacao(amb, quebra="30-ros", rollback_codigo=1)
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 1                       # a unidade falha -> OnFailure -> diagnóstico
    reg = registros(amb)[-1]
    assert reg["nivel"] == "critico" and "ROLLBACK FALHOU" in reg["resumo"]


def test_atualizacao_sem_snapshot_nao_instala(amb):
    extra, log = montar_atualizacao(amb)
    del extra["GROS_SNAPPER_CMD"]
    r = rodar(amb, "atualizacao-semanal", extra=dict(extra, PATH=f"{amb['bin']}:/usr/bin:/bin"))
    assert r.returncode == 0
    if Path("/etc/snapper/configs/root").exists():
        pytest.skip("esta máquina tem snapper configurado de verdade")
    assert " -y " not in log.read_text()
    assert "sem snapshot" in registros(amb)[-1]["resumo"]


def test_atualizacao_em_emergencia_nem_comeca(amb):
    extra, log = montar_atualizacao(amb)
    (amb["etc"] / "agent.disabled").touch()
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0 and not log.exists()


# ======================================================================== diagnóstico de falha

def test_diagnostico_acha_causa_e_vira_pendencia(amb):
    falso(amb["bin"] / "systemctl", '''case "$1" in
  show) printf "Result=exit-code\\nExecMainStatus=1\\nNRestarts=0\\n" ;;
  status) echo "× gros-exemplo.service - exemplo"; echo "   Active: failed (Result: exit-code)" ;;
esac''')
    falso(amb["bin"] / "journalctl", 'echo "2026-11-23T03:00:01 gros exemplo[1]: write /var/log/x: No space left on device"')
    r = rodar(amb, "diagnostico-de-falha", "gros-exemplo.service")
    assert r.returncode == 0, r.stderr
    regs = registros(amb)
    rot = [x for x in regs if x["tipo"] == "rotina"][-1]
    pend = [x for x in regs if x["tipo"] == "pendencia"][-1]
    assert "disco cheio" in rot["resumo"] and rot["pedir_ia"] is True and rot["unidade"] == "gros-exemplo.service"
    assert "disco cheio" in pend["resumo"]
    r2 = rodar(amb, "diagnostico-de-falha", "gros-exemplo.service")
    assert "já diagnosticada" in r2.stdout and len(registros(amb)) == len(regs)


def test_diagnostico_recusa_nome_estranho(amb):
    r = rodar(amb, "diagnostico-de-falha", "x; rm -rf /")
    assert r.returncode == 2


# ======================================================================== higiene do ROS

def velho(caminho: Path, dias: int):
    t = time.time() - dias * 86400
    for raiz, dirs, arqs in os.walk(caminho):
        for n in dirs + arqs:
            os.utime(os.path.join(raiz, n), (t, t), follow_symlinks=False)
    os.utime(caminho, (t, t), follow_symlinks=False)


def test_higiene_ros(amb):
    h = amb["home"]
    ws = h / "ros_ws"
    (ws / "src" / "robo").mkdir(parents=True)
    (ws / "src" / "robo" / "package.xml").write_text("<package><name>robo</name></package>")
    for d in ("build/robo", "build/sumiu", "install/sumiu", "install/robo", "install/share", "log/build_2026-10-01", "log/build_hoje"):
        (ws / d).mkdir(parents=True)
        (ws / d / "x").write_text("x" * 100)
    velho(ws / "build" / "sumiu", 60)
    velho(ws / "log" / "build_2026-10-01", 40)
    (ws / "log" / "latest").symlink_to("build_hoje")
    alvo_externo = amb["tmp"] / "nao-apagar"
    alvo_externo.mkdir()
    (alvo_externo / "importante").write_text("!")
    (ws / "log" / "armadilha").symlink_to(alvo_externo)
    os.utime(ws / "log" / "armadilha", (0, 0), follow_symlinks=False)
    rlog = h / ".ros" / "log"
    (rlog / "antigo").mkdir(parents=True)
    (rlog / "antigo" / "a.log").write_text("x")
    velho(rlog / "antigo", 20)
    (rlog / "novo").mkdir()
    bag = h / "bags" / "voo1"
    bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("x")
    with open(bag / "voo1_0.mcap", "wb") as f:
        f.truncate(int(1.2 * 2**30))                 # arquivo esparso: não ocupa disco de verdade
    r = rodar(amb, "higiene-ros")
    assert r.returncode == 0, r.stderr
    assert not (ws / "build" / "sumiu").exists() and (ws / "build" / "robo").exists()
    assert (ws / "install" / "sumiu").exists() and (ws / "install" / "share").exists()
    assert not (ws / "log" / "build_2026-10-01").exists() and (ws / "log" / "build_hoje").exists()
    assert (ws / "log" / "latest").is_symlink() and (alvo_externo / "importante").exists()
    assert not (rlog / "antigo").exists() and (rlog / "novo").exists()
    reg = registros(amb)[-1]
    rel = Path(reg["relatorio"]).read_text()
    assert "install órfão" in rel and "sumiu" in rel and "bag grande" in rel and "voo1" in rel
    assert reg["nivel"] == "aviso" and reg["pedir_ia"] is False         # perfil pro: higiene é só script


def test_higiene_sem_workspace_nao_faz_nada(amb):
    r = rodar(amb, "higiene-ros")
    assert r.returncode == 0 and registros(amb)[-1]["nivel"] == "ok"


# ======================================================================== tendência do bench

def json_bench(nav2=20.0, rtf=0.5, taxa=1.0, cpu=100.0, formato=1, swap=0.0, perdidos=1.8):
    """Um JSON como o que o gros bench grava em --saida (bench.executar): só "formato" no topo; os números
    aninhados em "resultados"."""
    return {
        "formato": formato, "gros": "0.1.0", "data": "2026-12-01T03:31:00-03:00",
        "maquina": {"cpu": "x", "threads": 4, "ram_total_mb": 8000, "avx": True, "avx2": False, "fma": False,
                    "virtualizacao": None, "render_dri": [], "kernel": "7.0"},
        "cenario": {"robo": "tb3", "nivel": 2, "perfil": "lite", "duracao_s": 120.0, "avisos": []},
        "resultados": {
            "ram_ociosa_mb": 900, "carga_antes": 0.3, "ram_sistema_media_mb": 2500, "ram_sistema_pico_mb": 2700,
            "swap_pico_mb": swap, "carga_media_durante": 1.2,
            "total": {"cpu_medio_pct": cpu, "cpu_pico_pct": 180.0, "cpu_medio_pct_da_maquina": 25.0,
                      "rss_pico_mb": 1400.0, "pss_medio_mb": 1100.0, "pss_pico_mb": 1200.0, "amostras": 120,
                      "cpu_por_segundo_simulado_pct": round(cpu / rtf, 1)},
            "processos": {"gz sim (servidor)": {"pids": 1, "cpu_medio_pct": 60.0, "cpu_pico_pct": 90.0,
                                                "rss_medio_mb": 500.0, "rss_pico_mb": 520.0, "pss_medio_mb": 480.0}},
            "fator_tempo_real": rtf, "fator_tempo_real_relogio": rtf,
            "ciclos_perdidos": {"contagem": 3, "frequencia_controlador_hz": 20.0, "segundos_navegando": 100.0,
                                "por_minuto": perdidos, "taxa_pct": 0.15},
            "tempo_ate_nav2_ativo_s": nav2, "tempo_ate_primeira_meta_aceita_s": 25.0,
            "metas": {"tentadas": 4, "alcancadas": 4, "falhas": 0, "taxa_sucesso": taxa, "tempo_medio_s": 25.0,
                      "lista": [{"x": 0.5, "y": 1.8, "resultado": "CHEGOU", "duracao_s": 25.0}]},
            "disco": {"raiz_usado_gb": 20.0, "raiz_livre_gb": 30.0, "logs_desta_medida_mb": 1.0},
            "zram": {"ativo": True, "dispositivos": []}, "boot": {"systemd_analyze": None, "ate_o_alvo_s": None},
            "processos_que_morreram": [], "erro": None,
        },
        "nota": "", "logs": "/tmp/x",
    }


def bench_falso(amb, codigo=0, grava=True):
    """`gros` falso cujo `bench` passa os argumentos pelo parser DE VERDADE (bench.registrar do repositório):
    argumento que o bench não conhece sai com 2, como no gros real. Grava em --saida o JSON que o teste deixou em
    bench-valores.json e imprime texto para gente no stdout, como o bench real."""
    arq = amb["bin"] / "gros-bench"
    arq.write_text(f'''#!{sys.executable}
import argparse, importlib.util, json, shutil, sys
args = sys.argv[1:]
if args[:2] == ["mode", "is-not"]:
    sys.exit(0)
spec = importlib.util.spec_from_file_location("bench_real", {str(CLI / "bench.py")!r})
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
ap = argparse.ArgumentParser(prog="gros")
bench.registrar(ap.add_subparsers(dest="cmd"), None)
a = ap.parse_args(args)
with open({str(amb["tmp"] / "bench-argv.log")!r}, "a") as f:
    f.write(json.dumps(args) + "\\n")
print("gros bench: TB3 · nível 2 · perfil lite · 120 s de navegação")
if {grava!r}:
    shutil.copy({str(amb["tmp"] / "bench-valores.json")!r}, a.saida)
    print("gros bench: JSON em " + a.saida)
sys.exit({codigo})
''')
    arq.chmod(0o755)
    return {"GROS_GROS_CMD": str(arq)}


def valores_bench(amb, dados):
    (amb["tmp"] / "bench-valores.json").write_text(json.dumps(dados))


def carregar_rotina(nome):
    mod_nome = "rotina_" + nome.replace("-", "_")
    loader = SourceFileLoader(mod_nome, str(ROT / nome))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(mod_nome, loader))
    loader.exec_module(mod)
    return mod


def historico(amb):
    arq = amb["tmp"] / "bench" / "historico.jsonl"
    return [json.loads(l) for l in arq.read_text().splitlines()] if arq.exists() else []


def test_tendencia_sem_gros_bench(amb):
    # o gros do fixture sai com 3 ("ainda não foi construído") para tudo
    r = rodar(amb, "tendencia-bench", "--agora")
    reg = registros(amb)[-1]
    assert r.returncode == 0 and reg["nivel"] == "info" and "indisponível" in reg["resumo"]
    assert reg["pedir_ia"] is False and historico(amb) == []


def test_tendencia_acha_piora_no_json_do_bench(amb):
    extra = bench_falso(amb)
    for nav2 in (20.0, 21.0, 19.0):
        valores_bench(amb, json_bench(nav2=nav2))
        r = rodar(amb, "tendencia-bench", "--agora", extra=extra)
        assert r.returncode == 0, r.stderr
        assert registros(amb)[-1]["nivel"] == "ok", registros(amb)[-1]
    # Nav2 demorou 50% mais e metade das metas falhou (pioras); o tempo real subiu 60% (maior é melhor: melhora)
    valores_bench(amb, json_bench(nav2=30.0, rtf=0.8, taxa=0.5))
    assert rodar(amb, "tendencia-bench", "--agora", extra=extra).returncode == 0
    reg = registros(amb)[-1]
    assert reg["nivel"] == "aviso" and reg["pedir_ia"] is False, reg            # perfil pro: tendência é só script
    assert "tempo_ate_nav2_ativo_s +50%" in reg["resumo"] and "metas.taxa_sucesso -50%" in reg["resumo"]
    assert "fator_tempo_real" not in reg["resumo"] and "cpu_por_segundo_simulado" not in reg["resumo"]
    rel = Path(reg["relatorio"]).read_text()
    assert "melhorou  fator_tempo_real" in rel and "melhorou  total.cpu_por_segundo_simulado_pct" in rel
    hist = historico(amb)
    assert len(hist) == 4
    assert hist[-1]["metricas"]["tempo_ate_nav2_ativo_s"] == 30.0 and "formato" not in hist[-1]["metricas"]
    assert hist[0]["metricas"]["total.cpu_medio_pct"] == 100.0
    # o que foi pedido ao bench: --saida num arquivo temporário (que some depois), nunca --json
    for linha in (amb["tmp"] / "bench-argv.log").read_text().splitlines():
        args = json.loads(linha)
        assert args[:2] == ["bench", "--saida"] and "--json" not in args
        assert not Path(args[2]).exists()


def test_tendencia_referencia_zero_conta_acima_do_ruido(amb):
    """Swap e ciclos perdidos são 0 numa máquina saudável: a referência zero não pode esconder a piora (antes, ref 0
    era pulada e o swap/ciclos perdidos nunca eram comparados). Abaixo do ruído do bench (20 MB, 2/min) não avisa."""
    extra = bench_falso(amb)
    for _ in range(3):
        valores_bench(amb, json_bench(swap=0.0, perdidos=0.0))
        assert rodar(amb, "tendencia-bench", "--agora", extra=extra).returncode == 0
    valores_bench(amb, json_bench(swap=10.0, perdidos=1.0))                       # dentro do ruído
    rodar(amb, "tendencia-bench", "--agora", extra=extra)
    assert (registros(amb)[-1]["nivel"], registros(amb)[-1]["resumo"]) == ("ok", "estável")
    valores_bench(amb, json_bench(swap=300.0, perdidos=6.0))
    rodar(amb, "tendencia-bench", "--agora", extra=extra)
    reg = registros(amb)[-1]
    assert reg["nivel"] == "aviso", reg
    assert "swap_pico_mb 0→300" in reg["resumo"] and "ciclos_perdidos.por_minuto 0→6" in reg["resumo"]
    assert "PIOROU    swap_pico_mb: 300 (referência 0, 0→300)" in Path(reg["relatorio"]).read_text()


@pytest.mark.parametrize("codigo,grava,nivel", [
    (3, False, "info"),          # o gros não tem o subcomando
    (4, False, "info"),          # sem ROS ou sem perfis (Lite): não é problema
    (1, True, "problema"),       # o bench rodou e falhou (nenhuma meta, processo morreu)
    (2, False, "problema"),      # argumento recusado: o contrato quebrou
])
def test_tendencia_codigos_de_saida_do_bench(amb, codigo, grava, nivel):
    valores_bench(amb, json_bench())
    assert rodar(amb, "tendencia-bench", "--agora", extra=bench_falso(amb, codigo=codigo, grava=grava)).returncode == 0
    reg = registros(amb)[-1]
    assert reg["nivel"] == nivel, reg
    assert reg["pedir_ia"] is False                                     # perfil pro
    assert historico(amb) == []                                         # medida que falhou não entra na tendência


def test_tendencia_json_em_formato_desconhecido_e_problema(amb):
    valores_bench(amb, json_bench(formato=2))
    rodar(amb, "tendencia-bench", "--agora", extra=bench_falso(amb))
    reg = registros(amb)[-1]
    assert reg["nivel"] == "problema" and "formato" in reg["resumo"] and historico(amb) == []


def test_contrato_tendencia_e_o_bench_de_verdade(amb, monkeypatch):
    """Contrato WP07 × WP04: os argumentos da rotina passam no parser real do gros bench; as métricas e as
    direções que ela usa são as do bench.py (não uma cópia)."""
    comum(amb, monkeypatch)
    rot = carregar_rotina("tendencia-bench")
    bench = rot.carregar_bench()
    assert Path(bench.__file__).resolve() == (CLI / "bench.py").resolve()
    ap = argparse.ArgumentParser(prog="gros")
    bench.registrar(ap.add_subparsers(dest="cmd"), None)
    a = ap.parse_args(rot.argv_bench("/tmp/x/bench.json"))
    assert a.cmd == "bench" and a.saida == "/tmp/x/bench.json" and a.comparar is None and a.atual is None
    with pytest.raises(SystemExit) as e:
        ap.parse_args(["bench", "--json"])                              # o que a rotina pedia antes
    assert e.value.code == 2
    nomes = {rot.nome_metrica(cam) for cam, *_ in bench.METRICAS}
    m = rot.metricas(json_bench(), bench)
    assert set(m) == nomes and {"tempo_ate_nav2_ativo_s", "fator_tempo_real", "metas.taxa_sucesso"} <= set(m)
    regra = rot.regras(bench)
    assert regra["fator_tempo_real"][0] == regra["metas.taxa_sucesso"][0] == "maior"
    assert regra["tempo_ate_nav2_ativo_s"][0] == regra["total.cpu_medio_pct"][0] == "menor"
    with pytest.raises(ValueError):
        rot.metricas({"metricas": {"tempo_boot_s": 20}}, bench)          # o formato inventado de antes


JSON_REAIS_DO_BENCH = sorted(p for p in (RAIZ / "docs" / "bench").glob("*.json")      # os outros são do --ocioso, metas e aceitos
                             if "robo" in json.loads(p.read_text(encoding="utf-8")).get("cenario", {}))


@pytest.mark.skipif(not JSON_REAIS_DO_BENCH, reason="sem JSON de medida real em docs/bench/")
@pytest.mark.parametrize("real", JSON_REAIS_DO_BENCH, ids=lambda p: p.name)
def test_contrato_tendencia_le_o_json_real_do_bench(amb, real):
    """Contrato WP07 × WP04 pelo lado do dado: os JSON de docs/bench/ saíram do gros bench de verdade (forja).
    A rotina, recebendo um deles em --saida, guarda todo número que o próprio bench sabe ler (bench.valor) e
    nenhum outro; a 2ª rodada igual dá "estável" (nada de comparar só o "formato", como antes)."""
    spec = importlib.util.spec_from_file_location("bench_contrato", CLI / "bench.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    dados = json.loads(real.read_text(encoding="utf-8"))
    esperado = {cam[len("resultados."):]: float(bench.valor(dados, cam))
                for cam, *_ in bench.METRICAS if bench.valor(dados, cam) is not None}
    assert {"tempo_ate_nav2_ativo_s", "total.cpu_medio_pct", "ram_ociosa_mb"} <= set(esperado), esperado
    valores_bench(amb, dados)
    extra = bench_falso(amb)
    for resumo in ("primeira medida guardada", "estável"):
        r = rodar(amb, "tendencia-bench", "--agora", extra=extra)
        assert r.returncode == 0, r.stderr
        reg = registros(amb)[-1]
        assert (reg["nivel"], reg["resumo"]) == ("ok", resumo), reg
    hist = historico(amb)
    assert len(hist) == 2 and hist[0]["metricas"] == esperado == hist[1]["metricas"]


def test_contrato_tendencia_contra_o_gros_de_verdade_sem_ros(amb):
    """Ponta a ponta com o CLI real (tools/gros/gros + bench.py): sem o ROS da distro, o bench sai com 4
    (SEM_ROS) e a rotina registra "info". Argumento errado daria 2 ("problema")."""
    (amb["etc"] / "distro.conf").write_text("[distro]\nros = nao-instalado-teste\n")
    gros = falso(amb["bin"] / "gros-real", f'[ "$1 $2" = "mode is-not" ] && exit 0\n'
                                            f'exec "{sys.executable}" "{RAIZ}/tools/gros/gros" "$@"')
    r = rodar(amb, "tendencia-bench", "--agora", extra={"GROS_GROS_CMD": gros, "GROS_LIB": str(amb["tmp"] / "sem-lib")})
    assert r.returncode == 0, r.stderr
    reg = registros(amb)[-1]
    assert reg["nivel"] == "info" and "sem ROS" in reg["resumo"], reg


# ======================================================================== mensageiro

def anotar_rotina(amb, **campos):
    linha = {"id": campos.pop("id"), "ts": campos.pop("ts", time.strftime("%Y-%m-%dT%H:%M:%S-03:00")), "tipo": "rotina",
             "origem": "rotina", **campos}
    arq = amb["tmp"] / "estado" / "mudancas.jsonl"
    arq.parent.mkdir(parents=True, exist_ok=True)
    with open(arq, "a") as f:
        f.write(json.dumps(linha) + "\n")


def claude_falso(amb, codigo=0, texto="Seu disco está quase cheio. Rode: sudo apt clean", login=None, **resultado):
    """O claude.log só tem as chamadas `claude -p`; as de `claude auth status` vão para claude-auth.log."""
    log, auth = amb["tmp"] / "claude.log", amb["tmp"] / "claude-auth.log"
    resposta = amb["tmp"] / "claude-resposta.json"
    resposta.write_text(json.dumps({"type": "result", "subtype": "success", "is_error": codigo != 0, "result": texto, **resultado}))
    login = {"loggedIn": True, "authMethod": "claude.ai", "email": "dono@exemplo.com"} if login is None else login
    (amb["tmp"] / "claude-login.json").write_text(json.dumps(login))
    return falso(amb["bin"] / "claude", f'''if [ "$1 $2" = "auth status" ]; then
    echo "$*" >> "{auth}"; cat "{amb['tmp']}/claude-login.json"; grep -q '"loggedIn": true' "{amb['tmp']}/claude-login.json"; exit $?
fi
printf '%s\\n' "$@" >> "{log}"; pwd >> "{amb['tmp']}/claude-pwd.log"; cat "{resposta}"; exit {codigo}'''), log


def test_mensageiro_avisa_e_chama_ia_so_leitura(amb):
    rel = amb["tmp"] / "rel.txt"
    rel.write_text("disco /: 1 GB livre")
    anotar_rotina(amb, id="aaa1", rotina="saude-diaria", nivel="problema", resumo="pouco espaço em /", relatorio=str(rel),
                  pedir_ia=True)
    anotar_rotina(amb, id="aaa2", rotina="higiene-ros", nivel="ok", resumo="tudo certo", pedir_ia=False)
    cmd, log = claude_falso(amb)
    r = rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert r.returncode == 0, r.stderr
    notif = amb["notif"].read_text()
    assert "saude-diaria — problema" in notif and "higiene-ros" not in notif.split("o Claude explicou")[0]
    args = log.read_text()
    for esperado in ("-p", "--permission-mode", "dontAsk", "--permission-prompts", "none", "Read,Grep,Glob",
                     "--max-turns", "15", "--max-budget-usd", "0.25", "--output-format", "json"):
        assert esperado in args.splitlines(), esperado
    permitidas, negadas = args.split("--allowedTools\n")[1].split("--disallowedTools\n")
    assert "Bash" not in permitidas and "Write" not in permitidas
    assert {"Bash", "Write", "Edit"} <= set(negadas.splitlines())
    ia = [x for x in registros(amb) if x.get("rotina") == "ia:saude-diaria"]
    assert ia and "disco" in ia[-1]["resumo"] and Path(ia[-1]["relatorio"]).read_text().startswith("# saude-diaria")
    # segunda passada: nada de novo, nada de IA de novo
    r = rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert len(log.read_text().split("--output-format")) == 2


def test_mensageiro_fora_da_janela_guarda_o_pedido(amb):
    anotar_rotina(amb, id="bbb1", rotina="saude-diaria", nivel="problema", resumo="x", pedir_ia=True)
    cmd, log = claude_falso(amb)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd, "GROS_AGORA": "09:00"})
    assert not log.exists()
    assert json.loads((amb["tmp"] / "mensageiro.json").read_text())["adiados"] == ["bbb1"]
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd, "GROS_AGORA": "04:45"})
    assert log.exists() and json.loads((amb["tmp"] / "mensageiro.json").read_text())["adiados"] == []


def test_mensageiro_diagnostico_vale_a_qualquer_hora(amb):
    anotar_rotina(amb, id="ccc1", rotina="diagnostico-de-falha", nivel="problema", resumo="x falhou", pedir_ia=True)
    cmd, log = claude_falso(amb)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd, "GROS_AGORA": "15:00"})
    assert log.exists()


def test_mensageiro_limite_atingido_pula_e_registra_sem_repetir(amb):
    anotar_rotina(amb, id="ddd1", rotina="saude-diaria", nivel="problema", resumo="x", pedir_ia=True)
    cmd, log = claude_falso(amb, codigo=1, texto="Claude AI usage limit reached")
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert len(log.read_text().split("--output-format")) == 2           # uma tentativa só
    falhou = [x for x in registros(amb) if x.get("rotina") == "ia:saude-diaria"]
    assert falhou and "limite do plano" in falhou[-1]["resumo"] and "usage limit" in falhou[-1]["resumo"]


def test_mensageiro_teto_diario(amb):
    for i in range(3):
        anotar_rotina(amb, id=f"eee{i}", rotina="diagnostico-de-falha", nivel="problema", resumo=f"x{i}", pedir_ia=True)
    cmd, log = claude_falso(amb)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert len(log.read_text().split("--output-format")) == 3           # teto do pro: 2 por dia
    assert any("teto diário" in x.get("resumo", "") for x in registros(amb))


def test_mensageiro_nivel_0_avisa_sem_ia(amb):
    """Revisão do WP 07 / plano 5.14: 'gros agent level 0' desliga o agente; o aviso sem IA continua."""
    (amb["etc"] / "agent.level").write_text("0\n")
    anotar_rotina(amb, id="fff1", rotina="diagnostico-de-falha", nivel="problema", resumo="x falhou", pedir_ia=True)
    cmd, log = claude_falso(amb)
    r = rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert r.returncode == 0, r.stderr
    assert not log.exists()                                             # nada de 'claude -p'
    assert "diagnostico-de-falha — problema" in amb["notif"].read_text()


def test_atualizacao_nunca_derruba_o_upgrade_e_fumaca_sem_tmp_previsivel():
    """Revisão do WP 07: TimeoutStartSec=2h (e o teto de 90 min do upgrade) podiam matar o dpkg no meio;
    a fumaça do gros doctor gravava /tmp/gros-fumaca-doctor.$$ como root."""
    unidade = (RAIZ / "packages/gros-agent/raiz/usr/lib/systemd/system/gros-agent-atualizacao-semanal.service").read_text()
    assert "TimeoutStartSec=infinity" in unidade and "TimeoutStartSec=2h" not in unidade
    script = (ROT / "atualizacao-semanal").read_text(encoding="utf-8")
    assert '"upgrade"], timeout=None' in script
    doctor = (ROT / "fumaca.d" / "30-gros-doctor").read_text(encoding="utf-8")
    assert "/tmp" not in doctor.split("\n", 3)[3] and "/usr/bin/gros doctor" in doctor


def test_rotinas_instaladas_ou_root_ignoram_variaveis_de_teste(amb, tmp_path):
    """'sudo GROS_AGENT_DIR=/tmp/x /usr/lib/gros/rotinas/…' importaria código qualquer como root."""
    mal = tmp_path / "mal"
    mal.mkdir()
    marca = tmp_path / "importado"
    for nome in ("registro.py", "ganchos.py"):
        (mal / nome).write_text(f"open({str(marca)!r}, 'w').write('sim')\nraise SystemExit(9)\n")
    como_root = ("import os, sys; os.geteuid = lambda: 0; "
                 f"sys.path.insert(0, {str(ROT)!r}); import _comum; print(_comum.gros_cmd('x')[0], _comum.ETC)")
    env = dict(amb["env"], GROS_AGENT_DIR=str(mal))
    r = subprocess.run([sys.executable, "-c", como_root], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and not marca.exists(), r.stdout + r.stderr
    assert r.stdout.split() == ["/usr/bin/gros", "/etc/gros"]


def estado_mensageiro(amb):
    return json.loads((amb["tmp"] / "mensageiro.json").read_text())


def test_mensageiro_aviso_que_nao_chegou_fica_para_depois(amb):
    """Login de manhã antes de o Plasma registrar as notificações: o aviso da madrugada não pode se perder, e o
    pedido de IA não pode se repetir por causa disso."""
    anotar_rotina(amb, id="fff1", rotina="saude-diaria", nivel="critico", resumo="SMART reprovou", pedir_ia=True)
    cmd, log = claude_falso(amb)
    fora = {"GROS_CLAUDE_CMD": cmd, "GROS_AGORA": "09:00"}             # fora da janela: o pedido de IA espera
    for _ in range(2):                                                 # notificação falha (sem servidor)
        r = rodar(amb, "mensageiro", extra=dict(fora, GROS_NOTIFY_CMD="/bin/false"))
        assert r.returncode == 0, r.stderr
        assert estado_mensageiro(amb)["avisos"] == ["fff1"] and estado_mensageiro(amb)["adiados"] == ["fff1"]
    assert not amb["notif"].exists()
    rodar(amb, "mensageiro", extra=fora)                               # a sessão gráfica subiu
    assert amb["notif"].read_text().count("GROS: saude-diaria — critico") == 1
    assert estado_mensageiro(amb)["avisos"] == [] and estado_mensageiro(amb)["adiados"] == ["fff1"]
    rodar(amb, "mensageiro", extra=fora)
    assert amb["notif"].read_text().count("GROS: saude-diaria — critico") == 1     # avisou uma vez só
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})            # na janela: a IA roda uma vez só
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert len(log.read_text().split("--output-format")) == 2
    assert estado_mensageiro(amb)["adiados"] == []


def test_mensageiro_desiste_de_aviso_velho(amb):
    (amb["tmp"] / "mensageiro.json").write_text(json.dumps({"vistos": []}))      # não é a primeira passada
    velho = (datetime.now().astimezone() - timedelta(days=8)).isoformat(timespec="seconds")
    anotar_rotina(amb, id="iii1", ts=velho, rotina="saude-diaria", nivel="problema", resumo="velho")
    anotar_rotina(amb, id="iii2", rotina="saude-diaria", nivel="problema", resumo="novo")
    rodar(amb, "mensageiro", extra={"GROS_NOTIFY_CMD": "/bin/false"})
    assert estado_mensageiro(amb)["avisos"] == ["iii2"]                # GROS Sim: não acumula para sempre


def busctl_falso(amb, falsos):
    """busctl falso: 'b false' (ninguém registrou o org.freedesktop.Notifications) nas `falsos` primeiras
    perguntas e 'b true' depois. notify-send falso grava o aviso. Sem GROS_NOTIFY_CMD: o caminho de verdade."""
    cont = amb["tmp"] / "busctl.n"
    cont.write_text("0")
    falso(amb["bin"] / "busctl", f'''n=$(cat "{cont}"); echo $((n+1)) > "{cont}"
echo "$*" >> "{amb['tmp']}/busctl.log"
if [ "$n" -lt {falsos} ]; then echo "b false"; else echo "b true"; fi''')
    falso(amb["bin"] / "notify-send", f'printf "%s\\n" "$@" >> "{amb["notif"]}"')
    return cont, {"GROS_NOTIFY_CMD": "", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nao/existe/bus"}


def test_mensageiro_espera_o_plasma_registrar_as_notificacoes(amb):
    anotar_rotina(amb, id="ggg1", rotina="atualizacao-semanal", nivel="falhou", resumo="rollback feito")
    cont, extra = busctl_falso(amb, falsos=2)
    r = rodar(amb, "mensageiro", extra=dict(extra, GROS_ESPERA_NOTIFICACOES_S="30"))
    assert r.returncode == 0, r.stderr
    assert cont.read_text().strip() == "3"                             # perguntou até o nome ganhar dono
    assert "--user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus NameHasOwner s " \
           "org.freedesktop.Notifications" in (amb["tmp"] / "busctl.log").read_text()
    notif = amb["notif"].read_text()
    assert "GROS: atualizacao-semanal — falhou" in notif and "--urgency=critical" in notif
    assert estado_mensageiro(amb)["avisos"] == []


def test_mensageiro_sem_servidor_de_notificacoes_guarda_o_aviso(amb):
    anotar_rotina(amb, id="hhh1", rotina="saude-diaria", nivel="critico", resumo="SMART reprovou")
    _, extra = busctl_falso(amb, falsos=10**6)                         # GROS Sim: nunca há servidor
    t0 = time.monotonic()
    r = rodar(amb, "mensageiro", extra=dict(extra, GROS_ESPERA_NOTIFICACOES_S="1"))
    assert r.returncode == 0, r.stderr
    assert 0.9 < time.monotonic() - t0 < 30                            # esperou o prazo, não para sempre
    assert not amb["notif"].exists()                                   # nem tentou o notify-send
    assert estado_mensageiro(amb)["avisos"] == ["hhh1"]
    busctl_falso(amb, falsos=0)                                        # o Plasma subiu
    rodar(amb, "mensageiro", extra=dict(extra, GROS_ESPERA_NOTIFICACOES_S="1"))
    assert "GROS: saude-diaria — critico" in amb["notif"].read_text()
    assert estado_mensageiro(amb)["avisos"] == []


def test_mensageiro_sobe_depois_da_sessao_grafica(tmp_path):
    """No login, o .service só roda depois do graphical-session.target (o Plasma chega nele depois do plasmashell);
    o .path continua no default.target."""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.read(UNIDADES_USUARIO / "gros-agent-mensageiro.service", encoding="utf-8")
    assert {"graphical-session.target", "plasma-plasmashell.service"} <= set(cp["Unit"]["After"].split())
    assert cp["Install"]["WantedBy"].split() == ["graphical-session.target"]
    r = subprocess.run(["bash", str(RAIZ / "packages" / "gros-agent" / "montar"), str(tmp_path), str(RAIZ)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    u = tmp_path / "usr" / "lib" / "systemd" / "user"
    assert (u / "graphical-session.target.wants" / "gros-agent-mensageiro.service").is_symlink()
    assert not (u / "default.target.wants" / "gros-agent-mensageiro.service").exists()
    assert (u / "default.target.wants" / "gros-agent-mensageiro.path").is_symlink()


def test_notificar_so_diz_que_avisou_quando_avisou(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    monkeypatch.setenv("GROS_NOTIFY_CMD", "/bin/false")
    assert c.ganchos.notificar("t", "c") is False
    monkeypatch.setenv("GROS_NOTIFY_CMD", "/bin/true")
    assert c.ganchos.notificar("t", "c") is True


# ======================================================================== quando a rotina roda (k12)

H = 3600


def execucao(amb, rotina):
    arq = amb["tmp"] / "relatorios" / "execucoes" / f"{rotina}.json"
    return json.loads(arq.read_text()) if arq.exists() else {}


def anotar_execucao(amb, rotina, **horas):
    """completa=30 -> terminou há 30 h; falhas e motivo vão como estão."""
    arq = amb["tmp"] / "relatorios" / "execucoes" / f"{rotina}.json"
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps({k: v if k in ("falhas", "motivo") else time.time() - v * H for k, v in horas.items()}))


def sessao(amb, tipo="wayland", ativa="yes", travada="no", parada="no", desde_min=0):
    desde = int((time.time() - desde_min * 60) * 1e6) if parada == "yes" else 0
    falso(amb["bin"] / "loginctl", f'''case "$1" in
  list-sessions) echo "3 1000 dono seat0 1234 user tty2 no -" ;;
  show-session) printf "Name=dono\\nType={tipo}\\nClass=user\\nActive={ativa}\\nIdleHint={parada}\\nIdleSinceHint={desde}\\nLockedHint={travada}\\n" ;;
esac''')


def processo(amb, pid, comm="claude", environ=b"", cgroup="0::/user.slice"):
    d = amb["tmp"] / "proc" / str(pid)
    d.mkdir()
    (d / "comm").write_text(comm + "\n")
    (d / "cmdline").write_bytes(comm.encode() + b"\0")
    (d / "environ").write_bytes(environ)
    (d / "cgroup").write_text(cgroup + "\n")


@pytest.mark.parametrize("rotina,cedo,epoca,atrasada", [
    ("saude-diaria", 12, 23, 37), ("atualizacao-semanal", 6 * 24, 7 * 24, 8 * 24 + 1), ("higiene-ros", 6 * 24, 7 * 24, 8 * 24 + 1)])
def test_na_janela_uma_vez_e_de_dia_so_se_vencida(amb, monkeypatch, rotina, cedo, epoca, atrasada):
    c = comum(amb, monkeypatch)
    for horas, de_noite, de_dia in ((cedo, "ainda não", "ainda não"), (epoca, "ok", "fora da janela"), (atrasada, "ok", "ok")):
        anotar_execucao(amb, rotina, completa=horas)
        for hora, esperado in (("03:10", de_noite), ("15:00", de_dia)):
            monkeypatch.setenv("GROS_AGORA", hora)
            pode, motivo = c.condicoes(rotina)
            assert motivo.startswith(esperado) and pode is (esperado == "ok"), (horas, hora, motivo)
    # a chave do agent.conf desliga só o "de dia"
    conf = amb["etc"] / "agent.conf"
    conf.write_text(conf.read_text().replace("recuperar_atrasadas = sim", "recuperar_atrasadas = nao"))
    assert c.condicoes(rotina)[1].startswith("fora da janela")
    monkeypatch.setenv("GROS_AGORA", "03:10")
    assert c.condicoes(rotina)[0]


def test_bench_uma_vez_por_mes_e_vencido_com_40_dias(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    anotar_execucao(amb, "tendencia-bench", completa=0.1)
    assert c.condicoes("tendencia-bench")[1].startswith("ainda não")
    anotar_execucao(amb, "tendencia-bench", completa=32 * 24)
    assert c.condicoes("tendencia-bench")[0]
    monkeypatch.setenv("GROS_AGORA", "15:00")
    assert c.condicoes("tendencia-bench")[1].startswith("fora da janela")
    anotar_execucao(amb, "tendencia-bench", completa=41 * 24)
    assert c.condicoes("tendencia-bench")[0]
    falso(amb["bin"] / "systemctl", "echo activating")
    assert c.condicoes("tendencia-bench") == (False, "atualização do sistema em andamento")


def test_quem_nunca_rodou_vence_a_partir_da_instalacao(amb, monkeypatch):
    """PC novo: nada de atualizar o sistema na primeira hora de uso; mas quem só liga de dia também é atendido."""
    c = comum(amb, monkeypatch)
    assert rodar(amb, "condicoes", "saude-diaria", extra={"GROS_AGORA": "15:00"}).returncode == 1
    e = execucao(amb, "saude-diaria")
    assert abs(e["desde"] - time.time()) < 60 and "completa" not in e and e["motivo"].startswith("fora da janela")
    anotar_execucao(amb, "saude-diaria", desde=37)
    monkeypatch.setenv("GROS_AGORA", "15:00")
    assert c.condicoes("saude-diaria")[0]
    anotar_execucao(amb, "saude-diaria", completa=-500)               # o relógio andou para trás: não trava para sempre
    monkeypatch.setenv("GROS_AGORA", "03:10")
    assert c.condicoes("saude-diaria")[0]


@pytest.mark.parametrize("como,usa", [
    ({}, True), ({"tipo": "x11"}, True),
    ({"travada": "yes"}, False), ({"ativa": "no"}, False), ({"tipo": "tty"}, False),
    ({"parada": "yes", "desde_min": 3}, True), ({"parada": "yes", "desde_min": 30}, False)])
def test_sessao_grafica_em_uso_segura_a_rotina(amb, monkeypatch, como, usa):
    c = comum(amb, monkeypatch)
    sessao(amb, **como)
    pode, motivo = c.condicoes("saude-diaria")
    assert (pode, "PC em uso" in motivo) == (not usa, usa), motivo
    assert c.condicoes("saude-diaria", agora=True)[0]                 # gros agent run roda assim mesmo
    assert c.condicoes("diagnostico-de-falha")[0]


def test_claude_aberto_conta_como_uso_menos_o_das_rotinas_e_o_remoto(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    processo(amb, 10, comm="bash")
    processo(amb, 11, environ=b"HOME=/x\0GROS_ROTINA=ia-saude-diaria\0")
    processo(amb, 12, cgroup="0::/user.slice/user@1000.service/app.slice/gros-remote.service")
    assert c.em_uso() is None
    processo(amb, 13)
    assert c.condicoes("saude-diaria") == (False, "PC em uso (Claude Code aberto)")


def test_execucao_completa_fica_guardada_e_nao_repete(amb):
    falso(amb["bin"] / "systemctl", "exit 0")
    falso(amb["bin"] / "journalctl", "exit 0")
    r = rodar(amb, "saude-diaria")
    assert r.returncode == 0 and "CONFERIDO" in r.stdout, r.stdout + r.stderr
    assert abs(execucao(amb, "saude-diaria")["completa"] - time.time()) < 60
    r = rodar(amb, "saude-diaria")
    assert "não rodou (ainda não está na época)" in r.stdout and len(registros(amb)) == 1
    assert "CONFERIDO" in rodar(amb, "saude-diaria", "--agora").stdout


def test_vencida_e_ociosa_roda_de_dia_ponta_a_ponta(amb):
    extra, log = montar_atualizacao(amb)
    extra["GROS_AGORA"] = "15:00"
    anotar_execucao(amb, "atualizacao-semanal", completa=9 * 24)
    sessao(amb)
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert "não rodou (PC em uso" in r.stdout and not log.exists()
    sessao(amb, travada="yes")
    assert rodar(amb, "condicoes", "atualizacao-semanal", extra=extra).returncode == 0
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert "2 pacote(s) atualizado(s)" in registros(amb)[-1]["resumo"], r.stdout
    e = execucao(amb, "atualizacao-semanal")
    assert abs(e["completa"] - time.time()) < 60 and abs(e["em_dia"] - time.time()) < 60


def test_rotina_que_quebra_espera_antes_de_tentar_de_novo(amb, monkeypatch):
    c = comum(amb, monkeypatch)
    with pytest.raises(ZeroDivisionError):
        c.principal("saude-diaria", lambda a: 1 / 0, [])
    e = execucao(amb, "saude-diaria")
    assert e["falhas"] == 1 and "completa" not in e and registros(amb)[-1]["nivel"] == "falhou"
    assert c.condicoes("saude-diaria")[1].startswith("tentou há")
    anotar_execucao(amb, "saude-diaria", tentativa=7, falhas=1)
    assert c.condicoes("saude-diaria")[0]


def test_operar_diz_quando_a_rotina_pulou(amb):
    """gros agent run roda na hora; se a bateria segura, a frase aparece."""
    bat = amb["energia"] / "BAT0"
    bat.mkdir()
    (bat / "type").write_text("Battery\n")
    r = rodar(amb, "higiene-ros", "--agora")
    assert "higiene-ros: não rodou (na bateria)" in r.stdout


# ======================================================================== atualização: kernel, retidos, espaço, sem rede (k12)

SIMULACAO_COM_RETIDOS = """Calculating upgrade...
The following NEW packages will be installed:
  linux-image-7.0.0-31-generic
The following packages have been kept back:
  libdrm2 mesa-libgallium
  linux-virtual
The following packages will be upgraded:
  curl
1 upgraded, 1 newly installed, 0 to remove and 3 not upgraded.
Inst curl [8.0] (8.1 Ubuntu:26.04/resolute-updates [amd64])
Inst linux-image-7.0.0-31-generic (7.0.0-31.31 Ubuntu:26.04/resolute-updates [amd64])
"""


def test_atualizacao_leva_pacote_novo_e_lista_os_retidos(amb):
    extra, log = montar_atualizacao(amb)
    (amb["tmp"] / "simulacao").write_text(SIMULACAO_COM_RETIDOS)
    falso(amb["tmp"] / "apt-get", f'''echo "$LC_ALL apt-get $*" >> "{log}"
case "$*" in *"-s "*) cat "{amb['tmp']}/simulacao" ;; esac''')
    assert rodar(amb, "atualizacao-semanal", extra=extra).returncode == 0
    simulou, instalou = [l for l in log.read_text().splitlines() if l.endswith(" upgrade")]
    assert simulou.startswith("C ") and " -s " in simulou and " -y " in instalou
    assert all("--with-new-pkgs" in l for l in (simulou, instalou)) and "remove" not in log.read_text()
    reg = registros(amb)[-1]
    assert "2 pacote(s) atualizado(s)" in reg["resumo"] and "3 retido(s)" in reg["resumo"]
    rel = Path(reg["relatorio"]).read_text()
    assert "retidos pelo apt (não entram sozinhos): libdrm2, linux-virtual, mesa-libgallium" in rel
    assert "linux-image-7.0.0-31-generic" in rel


def test_atualizacao_sem_espaco_nao_comeca(amb):
    extra, log = montar_atualizacao(amb)
    rodar(amb, "atualizacao-semanal", extra=dict(extra, GROS_LIVRE_GB="4.9"))
    assert " -y " not in log.read_text() and "snapper" not in log.read_text()
    reg = registros(amb)[-1]
    assert reg["nivel"] == "aviso" and "4.9 GB livres" in reg["resumo"]
    assert "em_dia" not in execucao(amb, "atualizacao-semanal")


def test_atualizacao_sem_rede_nao_instala_avisa_uma_vez_e_continua_devendo(amb):
    extra, log = montar_atualizacao(amb)
    falso(amb["tmp"] / "apt-get", f'''echo "apt-get $*" >> "{log}"
case "$*" in *" update") echo "Temporary failure resolving"; exit 100 ;; esac''')
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    assert r.returncode == 0 and "upgrade" not in log.read_text()
    e = execucao(amb, "atualizacao-semanal")
    assert e["falhas"] == 1 and "completa" not in e and "em_dia" not in e
    assert "não rodou (tentou há" in rodar(amb, "atualizacao-semanal", extra=extra).stdout
    anotar_execucao(amb, "atualizacao-semanal", desde=20, tentativa=7, falhas=1)
    rodar(amb, "atualizacao-semanal", extra=extra)
    regs = registros(amb)
    assert [x["nivel"] for x in regs] == ["aviso", "info"] and [x["pedir_ia"] for x in regs] == [True, False]
    assert execucao(amb, "atualizacao-semanal")["falhas"] == 2


def test_atualizacao_simulacao_quebrada_nao_vira_nada_para_atualizar(amb):
    extra, log = montar_atualizacao(amb)
    falso(amb["tmp"] / "apt-get", 'case "$*" in *"-s "*) echo "E: unmet dependencies"; exit 100 ;; esac')
    rodar(amb, "atualizacao-semanal", extra=extra)
    reg = registros(amb)[-1]
    assert reg["nivel"] == "problema" and "nada foi instalado" in reg["resumo"]
    assert "em_dia" not in execucao(amb, "atualizacao-semanal")


def test_atualizacao_teste_que_deixa_de_se_aplicar_e_regressao(amb):
    extra, log = montar_atualizacao(amb)
    falso(Path(extra["GROS_FUMACA_DIR"]) / "40-some", f'[ -e "{amb["tmp"]}/atualizou" ] && exit 77; exit 0')
    rodar(amb, "atualizacao-semanal", extra=extra)
    assert "undochange 7..8" in log.read_text() and "40-some" in registros(amb)[-1]["resumo"]


# ======================================================================== testes de fumaça (k12)

def fumaca(amb, nome, **falsos):
    """Roda um teste de fumaça de verdade como usuário comum, com programas falsos na frente do PATH."""
    b = amb["tmp"] / "bin-fumaca"
    b.mkdir(exist_ok=True)
    for prog, corpo in falsos.items():
        falso(b / prog.replace("__", "-"), corpo)
    return subprocess.run(["bash", str(nome)], capture_output=True, text=True, timeout=120,
                          env=dict(amb["env"], PATH=f"{b}:{amb['env']['PATH']}"))


@pytest.fixture
def sim_nivel0(tmp_path):
    """O 45-sim-nivel0 como os dois pacotes o instalam."""
    for pac, gancho in (("gros-ros-lite", "45-fumaca-sim.sh"), ("gros-agent", "50-rotinas.sh")):
        r = subprocess.run(["bash", str(RAIZ / "packages" / pac / "montar.d" / gancho), str(tmp_path / "pac"), str(RAIZ)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    return tmp_path / "pac/usr/lib/gros/rotinas/fumaca.d/45-sim-nivel0"


@pytest.mark.parametrize("codigo,esperado", [(0, 0), (1, 1), (4, 77)])
def test_fumaca_da_simulacao(amb, sim_nivel0, codigo, esperado):
    log = amb["tmp"] / "sim.log"
    r = fumaca(amb, sim_nivel0, gros=f'echo "$* dominio=$ROS_DOMAIN_ID alcance=$ROS_AUTOMATIC_DISCOVERY_RANGE estado=$XDG_STATE_HOME" '
                                     f'>> "{log}"; echo "saída do sim"; exit {codigo}')
    assert r.returncode == esperado, r.stdout + r.stderr
    linha = log.read_text().splitlines()[0]
    assert linha.startswith("sim tb3 --level 0 --meta -0.55 -0.5 ") and "dominio=91 alcance=LOCALHOST" in linha
    assert not Path(linha.strip().split("estado=")[1]).exists()       # os logs da simulação não sobram
    assert ("saída do sim" in r.stdout) is (codigo != 0)
    assert len(log.read_text().splitlines()) == (3 if codigo == 1 else 1)


def test_fumaca_da_simulacao_perdoa_uma_falha_passageira(amb, sim_nivel0):
    marca = amb["tmp"] / "ja-falhou"
    r = fumaca(amb, sim_nivel0, gros=f'[ -e "{marca}" ] && exit 0; touch "{marca}"; exit 1')
    assert r.returncode == 0 and marca.exists(), r.stdout + r.stderr


def test_fumaca_da_simulacao_sem_o_gros_agent(sim_nivel0):
    (sim_nivel0.parent.parent / "_como-dono.sh").unlink()
    assert subprocess.run(["bash", str(sim_nivel0)]).returncode == 77


@pytest.mark.skipif(not Path("/opt/ros/lyrical/setup.bash").exists(), reason="sem o ROS 2")
@pytest.mark.parametrize("saida,passa", [
    ("All 5 checks passed", True),
    ("UserWarning: a newer version\n\nAll 5 checks passed", True),
    ("1/5 check(s) failed\n\nFailed modules: platform", True),         # sem internet
    ("2/5 check(s) failed\n\nFailed modules: platform network", False),
    ("1/5 check(s) failed\n\nFailed modules: middleware", False)])
def test_fumaca_do_ros2_doctor(amb, saida, passa):
    log = amb["tmp"] / "ros.log"
    r = fumaca(amb, ROT / "fumaca.d" / "40-ros2", gros="echo true", python3="exit 0",
               ros2=f'echo "$* dominio=$ROS_DOMAIN_ID" >> "{log}"; [ "$1" = doctor ] && printf "{saida.encode("unicode_escape").decode()}\\n"; exit 0')
    assert (r.returncode == 0) is passa, r.stdout + r.stderr
    assert "doctor --exclude-packages dominio=90" in log.read_text()


@pytest.mark.parametrize("kwin,codigo", [
    ('exec python3 -c "import os,socket,time; s=socket.socket(socket.AF_UNIX); s.bind(os.environ[\'XDG_RUNTIME_DIR\']+\'/gros-fumaca\'); time.sleep(60)"', 0),
    ('echo "sem EGL"; exit 1', 1),
    ('python3 -c "import os,socket; s=socket.socket(socket.AF_UNIX); s.bind(os.environ[\'XDG_RUNTIME_DIR\']+\'/gros-fumaca\')"; exit 1', 1)],
    ids=["fica-de-pe", "nao-sobe", "sobe-e-cai"])
def test_fumaca_da_sessao_sobe_o_compositor(amb, kwin, codigo):
    r = fumaca(amb, ROT / "fumaca.d" / "50-sessao-grafica", dpkg__query='printf "install ok installed"', startplasma__wayland="",
               plasmashell="", sddm="", systemctl="", dbus__run__session='shift; exec "$@"', kwin_wayland=kwin)
    assert r.returncode == codigo, r.stdout + r.stderr
    assert ("não ficou de pé" in r.stdout) is (codigo == 1)


def test_fumaca_roda_fora_da_prioridade_minima():
    """A unidade da atualização é Nice 19 e CPUWeight 1; ali o nível 0 perde o prazo (ADR 0009, achado 3)."""
    texto = (ROT / "_como-dono.sh").read_text(encoding="utf-8")
    chamada = texto[texto.index("systemd-run"):]
    assert "-p Nice=-5" in chamada and "-p CPUWeight=1000" in chamada and "RuntimeMaxSec" in chamada
    assert "--slice=-.slice" in chamada                    # no system.slice o peso não vale contra o user.slice
    assert "-p 'WorkingDirectory=~'" in chamada            # o ~ inteiro: trocado pelo /root, a unidade sai com 200
    assert re.search(r'--unit="(?!gros-)', chamada)


# ======================================================================== diagnóstico (k12)

def test_diagnostico_de_unidade_do_usuario(amb):
    log = amb["tmp"] / "sc.log"
    for prog in ("systemctl", "journalctl"):
        falso(amb["bin"] / prog, f'echo "{prog} $*" >> "{log}"')
    assert rodar(amb, "diagnostico-de-falha", "--usuario", "gros-backup.service").returncode == 0
    linhas = log.read_text().splitlines()
    chamadas = [l for l in linhas if "gros-backup.service" in l]
    assert len(chamadas) == 3 and all(l.split()[1] == "--user" for l in chamadas), linhas
    assert registros(amb)[-1]["unidade"] == "gros-backup.service"


def test_unidade_que_se_religa_sozinha_nao_chama_o_diagnostico_a_cada_vez():
    """O drop-in do OnFailure vale para toda gros-*.service. Sem RestartMode=direct, cada nova tentativa do Restart= passa
    por "failed" e vira problema, pendência e aviso (provado em tests/rotinas-systemd-usuario.sh)."""
    com_restart = []
    for tipo in ("system", "user"):
        for u in (RAIZ / "packages").glob(f"*/raiz/usr/lib/systemd/{tipo}/gros-*.service"):
            linhas = u.read_text(encoding="utf-8").splitlines()
            if any(l.startswith("Restart=") and l != "Restart=no" for l in linhas):
                com_restart.append(u.name)
                assert "RestartMode=direct" in linhas, u
    assert {"gros-remote.service", "gros-vscode-extensoes.service"} <= set(com_restart)


def test_drop_in_do_diagnostico_e_mascarado_pelo_mesmo_nome(tmp_path):
    """`OnFailure=` vazio não apaga a dependência (systemd.unit(5)): só um link com o nome do drop-in geral tira."""
    pac = RAIZ / "packages" / "gros-agent"
    r = subprocess.run(["bash", str(pac / "montar.d" / "50-rotinas.sh"), str(tmp_path), str(RAIZ)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for tipo, unidades in (("system", ("gros-agent-diagnostico@", "gros-registro@")),
                           # religa sozinho a cada minuto sem rede; tarefa do Claude que não passou (prefixo)
                           ("user", ("gros-agent-diagnostico@", "gros-remote", "gros-tarefa-"))):
        geral = list((pac / f"raiz/usr/lib/systemd/{tipo}/gros-.service.d").glob("*.conf"))
        assert [g.name for g in geral] == ["50-gros-diagnostico.conf"]
        for u in unidades:
            link = tmp_path / f"usr/lib/systemd/{tipo}/{u}.service.d/50-gros-diagnostico.conf"
            assert os.readlink(link) == "/dev/null"
    assert not list(pac.rglob("90-gros-sem-diagnostico.conf"))
    usuario = (pac / "raiz/usr/lib/systemd/user/gros-agent-diagnostico@.service").read_text(encoding="utf-8")
    assert "diagnostico-de-falha --usuario %i" in usuario


def test_unidades_do_usuario_so_para_conta_de_pessoa():
    """Elas valem para toda conta (link do pacote em /usr/lib), e a tela de login (sddm) e o root também têm systemd de
    usuário. No .service também: o graphical-session.target chama o do mensageiro direto."""
    unidades = [p for p in (RAIZ / "packages/gros-agent/raiz/usr/lib/systemd/user").glob("gros-agent-*") if p.is_file()]
    assert len(unidades) == 8
    for p in unidades:
        secao = p.read_text(encoding="utf-8").split("[Unit]\n")[1].split("\n[")[0]
        assert "ConditionUser=!@system" in secao.splitlines(), p.name


def test_quem_tenta_de_novo_sozinho_nao_vira_pendencia_a_cada_volta():
    """Com Restart=, o OnFailure do drop-in geral dispara em toda volta; com RestartMode=direct, só na desistência."""
    voltam = set()
    for arq in (RAIZ / "packages").glob("*/raiz/usr/lib/systemd/*/gros-*.service"):
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        cp.read(arq, encoding="utf-8")
        if cp["Service"].get("Restart", "no") != "no":
            assert cp["Service"].get("RestartMode") == "direct", arq.name
            voltam.add(arq.name)
    assert voltam >= {"gros-remote.service", "gros-vscode-extensoes.service"}
    # o gros backup volta pelo timer e avisa sozinho: um arquivo sem nada, com o nome do drop-in geral
    vazio = RAIZ / "packages/gros-core/raiz/usr/lib/systemd/user/gros-backup.service.d/50-gros-diagnostico.conf"
    assert all(l.startswith("#") for l in vazio.read_text(encoding="utf-8").splitlines())


def test_timers_tentam_de_hora_em_hora_e_depois_do_boot(tmp_path):
    base = RAIZ / "packages/gros-agent/raiz/usr/lib/systemd"
    vistos = 0
    for tipo, desde in (("system", "OnBootSec"), ("user", "OnStartupSec")):
        for arq in (base / tipo).glob("gros-agent-*.timer"):
            servico = arq.with_suffix(".service").read_text(encoding="utf-8")
            if "rotinas/condicoes" not in servico:
                continue                                              # o mensageiro não é rotina
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            cp.optionxform = str
            cp.read(arq, encoding="utf-8")
            assert re.fullmatch(r"\*-\*-\* \*:\d\d", cp["Timer"]["OnCalendar"]) and desde in cp["Timer"], arq.name
            vistos += 1
    assert vistos == 5


# ======================================================================== higiene, bench e revisão (k12)

def test_higiene_olha_a_pasta_de_bags_do_gros(amb):
    bag = amb["tmp"] / "srv-ros-bags" / "corrida"
    bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("x")
    with open(bag / "corrida_0.mcap", "wb") as f:
        f.truncate(int(1.5 * 2**30))
    rodar(amb, "higiene-ros")
    assert f"bag grande: {bag} (1.5 GB)" in Path(registros(amb)[-1]["relatorio"]).read_text() and bag.exists()


def test_tendencia_nao_mede_duas_vezes_no_mes(amb):
    extra = bench_falso(amb)
    valores_bench(amb, json_bench())
    rodar(amb, "tendencia-bench", extra=extra)
    (amb["tmp"] / "relatorios/execucoes/tendencia-bench.json").unlink()        # perdeu a anotação: o histórico basta
    r = rodar(amb, "tendencia-bench", extra=extra)
    assert "já há medida deste mês" in r.stdout and len(historico(amb)) == 1 and len(registros(amb)) == 1
    rodar(amb, "tendencia-bench", "--agora", extra=extra)
    assert len(historico(amb)) == 2


def test_revisao_da_distro_lista_sem_mudar_nada(amb):
    raiz = amb["tmp"] / "raiz"
    (raiz / "etc/udev/rules.d").mkdir(parents=True)
    (raiz / "etc/udev/rules.d/99-meu-robo.rules").write_text("x")
    (raiz / "etc/udev/rules.d/60-de-pacote.rules").write_text("x")
    (raiz / "etc/.git").mkdir()
    (raiz / "var/log/apt").mkdir(parents=True)
    (raiz / "var/log/apt/history.log").write_text(
        "Start-Date: 2026-12-01  10:00:00\nCommandline: apt install htop\nRequested-By: dono (1000)\n"
        "Install: htop:amd64 (3.4), libnl:amd64 (3.7, automatic), sumiu:amd64 (1.0)\nEnd-Date: x\n\n"
        "Start-Date: 2026-12-02  10:00:00\nCommandline: apt-get -y upgrade\nInstall: linux-image-9:amd64 (9)\nEnd-Date: x\n")
    log = amb["tmp"] / "cmds.log"
    falso(amb["bin"] / "dpkg-query", f'''printf "%s\\n" dpkg-query "$1" | paste -sd" " >> "{log}"
case "$*" in *-W*) printf "ii  gros-core\\nrc  gros-velho\\n" ;; *60-de-pacote*) exit 0 ;; *) exit 1 ;; esac''')
    falso(amb["bin"] / "dpkg", f'''echo "dpkg $*" >> "{log}"
echo "??5?????? c /etc/gros/ros.conf"; echo "??5?????? c /etc/gros/agent.conf"; echo "missing     /usr/share/gros/x"; exit 1''')
    falso(amb["bin"] / "git", f'''echo "git $*" >> "{log}"
echo "abc1234 2026-12-10 udev do lidar"; echo "def5678 2026-12-11 daily autocommit"''')
    falso(amb["bin"] / "apt-mark", f'echo "apt-mark $*" >> "{log}"; printf "htop\\nlinux-image-9\\nbase-files\\n"')
    assert "só no perfil max" in rodar(amb, "revisao-da-distro", extra={"GROS_RAIZ": str(raiz)}).stdout
    r = rodar(amb, "revisao-da-distro", "--agora", extra={"GROS_RAIZ": str(raiz)})
    assert r.returncode == 0, r.stderr
    reg = registros(amb)[-1]
    dados = json.loads(Path(reg["relatorio"]).with_suffix(".json").read_text())
    assert dados == {"dos_pacotes": ["/etc/gros/ros.conf (mudado)", "/usr/share/gros/x (sumiu)"],
                     "commits_do_etc": ["abc1234 2026-12-10 udev do lidar"],
                     "regras_udev": ["/etc/udev/rules.d/99-meu-robo.rules"], "instalados_a_mao": ["htop"]}
    assert reg["nivel"] == "info" and "5 ajuste(s)" in reg["resumo"]
    # só consulta: nenhum subcomando que escreva
    verbos = {tuple(l.split()[:2]) for l in log.read_text().splitlines()}
    assert verbos == {("dpkg-query", "-W"), ("dpkg-query", "-S"), ("dpkg", "--verify"), ("git", "-C"), ("apt-mark", "showmanual")}
    conf = amb["etc"] / "agent.conf"
    conf.write_text(conf.read_text().replace("perfil = pro", "perfil = max", 1))
    (amb["tmp"] / "relatorios/execucoes/revisao-da-distro.json").unlink()
    assert "ajuste(s)" in rodar(amb, "revisao-da-distro", extra={"GROS_RAIZ": str(raiz)}).stdout


# ======================================================================== mensageiro: só leitura, gasto, limite, login (k12)

def perfil_max(amb):
    conf = amb["etc"] / "agent.conf"
    conf.write_text(conf.read_text().replace("perfil = pro", "perfil = max", 1))


def carregar_mensageiro(amb, monkeypatch):
    comum(amb, monkeypatch)
    sys.modules.pop("gasto", None)
    return carregar_rotina("mensageiro")


def test_ia_so_carrega_o_gros_mcp_e_so_as_leituras(amb, monkeypatch):
    m = carregar_mensageiro(amb, monkeypatch)
    args = m.argv_ia({"rotina": "saude-diaria", "nivel": "problema", "resumo": "x"})
    assert "--strict-mcp-config" in args
    mcp = json.loads(args[args.index("--mcp-config") + 1])["mcpServers"]
    assert set(mcp) <= {"gros"} and all(s["command"].endswith("/mcp/gros-mcp") for s in mcp.values())
    i, j = args.index("--allowedTools"), args.index("--disallowedTools")
    permitidas = set(args[i + 1:j])
    fim = next(k for k in range(j + 1, len(args)) if args[k].startswith("--"))
    negadas = set(args[j + 1:fim])
    do_gros = {f"mcp__gros__{n}": cl for n, cl in m.MCP_GROS.items()}
    assert {n for n, cl in do_gros.items() if cl != "leitura"} <= negadas
    assert permitidas | negadas >= set(do_gros) and not permitidas & negadas
    assert all(do_gros[n] == "leitura" for n in permitidas if n.startswith("mcp__"))
    assert {"mcp__gros__sistema_logs", "Read"} <= permitidas and {"Bash", "mcp__gros__tela_capturar"} <= negadas
    assert m.LEITURAS_UTEIS <= set(m.MCP_GROS), "leitura útil que o classificador não conhece"


def test_ferramenta_de_escrita_nova_nasce_negada_para_a_ia_da_rotina(amb, monkeypatch):
    m = carregar_mensageiro(amb, monkeypatch)
    monkeypatch.setitem(m.MCP_GROS, "ferramenta_nova", "sistema")
    monkeypatch.setitem(m.MCP_GROS, "leitura_nova", "leitura")
    assert {"mcp__gros__ferramenta_nova", "mcp__gros__leitura_nova"} <= set(m.negadas())
    monkeypatch.setitem(m.MCP_GROS, "sistema_logs", "sistema")           # reclassificada: sai das permitidas
    args = m.argv_ia({"rotina": "saude-diaria"})
    assert "mcp__gros__sistema_logs" in m.negadas()
    assert "mcp__gros__sistema_logs" not in args[args.index("--allowedTools"):args.index("--disallowedTools")]


def test_modelo_e_teto_de_cada_perfil(amb, monkeypatch):
    m = carregar_mensageiro(amb, monkeypatch)

    def opcao(rotina, nome):
        args = m.argv_ia({"rotina": rotina})
        return args[args.index(nome) + 1]
    assert [opcao(r, "--model") for r in ("saude-diaria", "atualizacao-semanal")] == ["haiku", "haiku"]
    assert opcao("saude-diaria", "--max-budget-usd") == "0.25"
    perfil_max(amb)
    assert [opcao(r, "--model") for r in ("saude-diaria", "atualizacao-semanal", "diagnostico-de-falha")] == ["haiku", "opus", "opus"]
    m.gasto.anotar("saude-diaria", {"total_cost_usd": 1.2})
    assert opcao("atualizacao-semanal", "--max-budget-usd") == "0.30"          # o que sobra do dia
    conf = amb["etc"] / "agent.conf"
    conf.write_text(conf.read_text().replace("modelo_rotinas = haiku", "modelo_rotinas = --dangerously-skip-permissions"))
    assert "--model" not in m.argv_ia({"rotina": "saude-diaria"})
    # agent.conf antigo, sem as chaves: valem os padrões do perfil
    conf.write_text("[plano]\nperfil = max\n")
    assert (m.gasto.teto(), m.gasto.modelo("saude-diaria"), m.gasto.modelo("diagnostico-de-falha")) == (1.5, "haiku", "opus")


def test_gasto_anotado_e_teto_do_dia_segura_o_resto(amb):
    for i in range(2):
        anotar_rotina(amb, id=f"g{i}", rotina="diagnostico-de-falha", nivel="problema", resumo=f"x{i}", pedir_ia=True)
    cmd, log = claude_falso(amb, total_cost_usd=0.2512, num_turns=4, modelUsage={"claude-haiku-4-5": {}})
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    linhas = [json.loads(l) for l in (amb["tmp"] / "relatorios/gasto.jsonl").read_text().splitlines()]
    assert [(g["rotina"], g["usd"], g["turnos"], g["modelo"]) for g in linhas] == \
        [("diagnostico-de-falha", 0.2512, 4, "claude-haiku-4-5")]
    assert any("teto diário de gasto" in x["resumo"] for x in registros(amb))
    env = dict(amb["env"], GROS_LIB=str(amb["tmp"] / "sem-lib"), GROS_REGISTRO_DIR=str(amb["tmp"] / "r"))
    (amb["etc"] / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"))
    with open(amb["tmp"] / "relatorios/gasto.jsonl", "a") as f:
        f.write(json.dumps({"t": time.time() - 3 * 86400, "rotina": "x", "usd": 0.1}) + "\n")
        f.write(json.dumps({"t": time.time() - 9 * 86400, "rotina": "x", "usd": 5}) + "\nlixo\n")
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "agent", "status"], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL, timeout=60)
    assert "gasto das rotinas com IA (estimativa): hoje US$ 0,25 de US$ 0,25 · 7 dias US$ 0,35 em 2 chamada(s)" in r.stdout, r.stdout + r.stderr
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "agent", "status", "json"], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL, timeout=60)
    assert json.loads(r.stdout)["gasto"]["semana_usd"] == 0.3512


@pytest.mark.parametrize("texto", ["You\u2019ve hit your session limit · resets 3:45pm", "You've hit your weekly limit · resets Mon 12:00am",
                                   "Claude AI usage limit reached"])
def test_limite_do_plano_tres_pedidos_uma_chamada_um_aviso_tres_registros(amb, texto):
    for i in range(3):
        anotar_rotina(amb, id=f"h{i}", rotina="diagnostico-de-falha", nivel="ok", resumo=f"x{i}", pedir_ia=True)
    perfil_max(amb)
    cmd, log = claude_falso(amb, codigo=1, texto=texto)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert log.read_text().count("--output-format") == 1
    assert amb["notif"].read_text().count("GROS: ") == 1 and "limite do plano" in amb["notif"].read_text()
    ia = [x for x in registros(amb) if x.get("rotina") == "ia:diagnostico-de-falha"]
    assert len(ia) == 3 and all("IA pulada: limite do plano" in x["resumo"] for x in ia)
    anotar_rotina(amb, id="h9", rotina="diagnostico-de-falha", nivel="ok", resumo="outro", pedir_ia=True)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})                  # a passada seguinte também não chama
    assert log.read_text().count("--output-format") == 1 and amb["notif"].read_text().count("GROS: ") == 1


def test_erro_passageiro_nao_e_limite_do_plano(amb, monkeypatch):
    m = carregar_mensageiro(amb, monkeypatch)
    assert not m.gasto.limite_do_plano("API Error: Server is temporarily limiting requests (not your usage limit)")
    assert not m.gasto.limite_do_plano("API Error: Request rejected (429)")
    for i in range(2):
        anotar_rotina(amb, id=f"j{i}", rotina="diagnostico-de-falha", nivel="problema", resumo=f"x{i}", pedir_ia=True)
    cmd, log = claude_falso(amb, codigo=1, texto="API Error: Request rejected (429)")
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert log.read_text().count("--output-format") == 2


def test_rotina_que_deu_certo_nao_notifica_nem_no_max(amb):
    perfil_max(amb)
    anotar_rotina(amb, id="k1", rotina="saude-diaria", nivel="ok", resumo="tudo certo", pedir_ia=True)
    cmd, log = claude_falso(amb)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert log.exists() and not amb["notif"].exists()
    assert any(x.get("rotina") == "ia:saude-diaria" for x in registros(amb))


def test_ia_espera_o_pc_ficar_livre(amb):
    anotar_rotina(amb, id="l1", rotina="saude-diaria", nivel="problema", resumo="x", pedir_ia=True)
    cmd, log = claude_falso(amb)
    sessao(amb)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert not log.exists() and estado_mensageiro(amb)["adiados"] == ["l1"]


def login(amb):
    return json.loads((amb["tmp"] / "relatorios/login.json").read_text())


def test_login_conferido_uma_vez_por_dia_e_so_com_tres_campos(amb):
    fim = (datetime.now().astimezone() + timedelta(days=5)).replace(microsecond=0)
    cmd, _ = claude_falso(amb, login={"loggedIn": True, "email": "dono@exemplo.com", "orgName": "x", "loginExpiresAt": fim.isoformat()})
    for _ in range(3):
        assert rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd}).returncode == 0
    assert (amb["tmp"] / "claude-auth.log").read_text().splitlines() == ["auth status"]
    assert set(login(amb)) == {"logado", "fim", "conferido"} and login(amb)["logado"] is True
    assert "exemplo.com" not in (amb["tmp"] / "relatorios/login.json").read_text()
    assert amb["notif"].read_text().count("login do Claude acabando") == 1 and f"{fim:%d/%m}" in amb["notif"].read_text()


def envelhecer_login(amb):
    d = login(amb)
    (amb["tmp"] / "relatorios/login.json").write_text(json.dumps(dict(d, conferido=d["conferido"] - 25 * H)))


def test_login_que_caiu_avisa_uma_vez_e_a_ia_nem_tenta(amb):
    cmd, log = claude_falso(amb)
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert not amb["notif"].exists()                                 # longe do fim: silêncio
    envelhecer_login(amb)
    cmd, log = claude_falso(amb, login={"loggedIn": False, "authMethod": "none"})
    anotar_rotina(amb, id="m1", rotina="diagnostico-de-falha", nivel="problema", resumo="x", pedir_ia=True)
    for _ in range(2):
        rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert amb["notif"].read_text().count("o login do Claude caiu") == 1 and login(amb)["logado"] is False
    assert not log.exists() and any("sem login no Claude" in x["resumo"] for x in registros(amb))


def test_login_de_quem_nunca_entrou_nao_vira_aviso_e_claude_antigo_nao_conta(amb):
    cmd, _ = claude_falso(amb, login={"loggedIn": False})
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert not amb["notif"].exists() and login(amb)["logado"] is False
    (amb["tmp"] / "relatorios/login.json").unlink()
    falso(amb["bin"] / "claude", "echo 'unknown command auth'; exit 1")
    rodar(amb, "mensageiro", extra={"GROS_CLAUDE_CMD": cmd})
    assert not (amb["tmp"] / "relatorios/login.json").exists()


def test_ninguem_abre_a_credencial_do_claude():
    """O nome do arquivo só aparece para ver se ele existe."""
    arquivos = [*ROT.glob("*"), RAIZ / "agent/gasto.py", RAIZ / "agent/operar.py", CLI / "doctor_agente.py"]
    linhas = [l.strip() for a in arquivos if a.is_file() for l in a.read_text(encoding="utf-8").splitlines() if ".credentials.json" in l]
    assert linhas and all("os.path.exists(" in l for l in linhas), linhas


# ======================================================================== gros doctor (k12)

def doctor(amb, **login_json):
    est = amb["home"] / ".local/state/gros/rotinas"
    est.mkdir(parents=True, exist_ok=True)
    if login_json:
        (est / "login.json").write_text(json.dumps(login_json))
    (amb["etc"] / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"))
    falso(amb["bin"] / "claude", "echo 2.1.400")
    env = dict(amb["env"], GROS_ROTINA_ATUALIZACAO=str(ROT / "atualizacao-semanal"), GROS_LIB=str(amb["tmp"] / "sem-lib"),
               GROS_EXECUCOES=str(amb["tmp"] / "relatorios/execucoes"))
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "doctor"], capture_output=True, text=True, env=env,
                       stdin=subprocess.DEVNULL, timeout=60)
    assert "doctor_agente" not in r.stderr, r.stderr
    return {t: l for l in r.stdout.splitlines() for t in ("login do Claude", "atualização ") if f"] {t}" in l}


def test_doctor_mostra_login_e_atualizacao_velha(amb):
    d = doctor(amb)
    assert "ainda não conferido" in d["login do Claude"] and "ainda não rodou" in d["atualização "]
    longe = (datetime.now().astimezone() + timedelta(days=90)).isoformat()
    perto = (datetime.now().astimezone() + timedelta(days=3)).isoformat()
    ruim = doctor(amb, logado=False, fim=None, conferido=time.time())["login do Claude"]
    assert "claude auth login" in ruim
    marca = ruim.split("]")[0]                                        # o símbolo do aviso
    assert doctor(amb, logado=True, fim=perto, conferido=time.time())["login do Claude"].startswith(marca)
    bom = doctor(amb, logado=True, fim=longe, conferido=time.time())["login do Claude"]
    assert "vale até" in bom and not bom.startswith(marca)
    anotar_execucao(amb, "atualizacao-semanal", completa=1, em_dia=15 * 24, motivo="PC em uso (Claude Code aberto)")
    velha = doctor(amb)["atualização "]
    assert velha.startswith(marca) and "há 15 dias" in velha and "PC em uso" in velha
    anotar_execucao(amb, "atualizacao-semanal", completa=1, em_dia=13 * 24)
    assert not doctor(amb)["atualização "].startswith(marca)
    anotar_execucao(amb, "atualizacao-semanal", desde=20 * 24)
    assert "nenhuma em 20 dias" in doctor(amb)["atualização "]
