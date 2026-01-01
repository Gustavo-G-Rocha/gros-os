"""Medir o computador parado (tools/gros/cli/_ocioso.py), o roteiro de medida em VM e a linha de base do Kubuntu
(lab/vbox/medir.py e linha-de-base.py). A VM daqui é de mentira: "vm shell" roda o comando num bash desta máquina."""
import argparse
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "lab" / "vbox"))
CLI = RAIZ / "tools" / "gros" / "cli"


def carregar(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nome] = mod
    spec.loader.exec_module(mod)
    return mod


import medir  # noqa: E402
import roteiro  # noqa: E402

base_kubuntu = carregar("linha_de_base", RAIZ / "lab" / "vbox" / "linha-de-base.py")
bench = carregar("bench_do_medir", CLI / "bench.py")
O = bench.parado()  # noqa: E741
GB = 1024 * 1024        # em KiB, a unidade do /proc


# ------------------------------------------------------------------ tempo de boot

@pytest.mark.parametrize("texto,certo", [("14.385s", 14.385), ("1min 5.123s", 65.123), ("1h 2min 3s", 3723), ("850ms", 0.85),
                                         ("20us", 0.0), ("", None), ("agora", None), ("5.1", None)])
def test_segundos_do_systemd(texto, certo):
    assert O.segundos(texto) == certo


def test_boot_de_uefi_e_de_bios():
    b = O.ler_boot("Startup finished in 5.5s (firmware) + 1.2s (loader) + 3.685s (kernel) + 1min 14.4s (userspace) = 1min 24.8s\n"
                   "graphical.target reached after 1min 5.123s in userspace.\n")
    assert (b["firmware_s"], b["carregador_s"], b["kernel_s"], b["usuario_s"]) == (5.5, 1.2, 3.685, 74.4)
    assert b["ate_o_alvo_s"] == 65.123 and b["total_s"] == 84.8          # o "1min" se perdia: dava 5,123
    b = O.ler_boot("Startup finished in 3.6s (kernel) + 14.3s (userspace) = 18s \ngraphical.target reached after 14.3s in userspace.")
    assert b["firmware_s"] is None and b["ate_o_alvo_s"] == 14.3
    assert O.ler_boot("Bootup is not yet finished.")["ate_o_alvo_s"] is None


# ------------------------------------------------------------------ /proc de mentira

@pytest.fixture
def proc(tmp_path, monkeypatch):
    """Um /proc com 8 GB, 2 GB em uso, área de trabalho aberta há 60 s e o swap que o teste puser."""
    p, s = tmp_path / "proc", tmp_path / "sys"
    (s / "block").mkdir(parents=True)
    p.mkdir()
    for nome, texto in {"meminfo": f"MemTotal: {8 * GB} kB\nMemFree: 1 kB\nMemAvailable: {6 * GB} kB\n", "uptime": "100.00 90.0\n",
                        "swaps": "Filename\tType\tSize\tUsed\tPriority\n", "loadavg": "0.50 0.4 0.3 1/200 999\n",
                        "cpuinfo": "model name\t: CPU de teste\nflags\t\t: avx fma\n"}.items():
        (p / nome).write_text(texto)
    monkeypatch.setattr(O, "PROC", str(p))
    monkeypatch.setattr(O, "SYS", str(s))
    monkeypatch.setattr(O.subprocess, "run", lambda args, **k: NS(stdout={
        "systemd-analyze": "Startup finished in 4s (firmware) + 1s (loader) + 3s (kernel) + 9s (userspace) = 17s\n"
                           "graphical.target reached after 9s in userspace.\n"}.get(args[0], "kvm\n")))

    def processo(pid, *cmdline, comm="x y) z", inicio=40, pss=100, cgroup="0::/user.slice/a.scope", env=""):
        d = p / str(pid)
        d.mkdir()
        (d / "stat").write_text(f"{pid} ({comm}) S 1 1 1 0 -1 0 0 0 0 0 5 5 0 0 20 0 1 0 {inicio * 100} 0 {300 * 256} 0\n")
        (d / "cmdline").write_text("\0".join(cmdline) + ("\0" if cmdline else ""))
        (d / "cgroup").write_text(cgroup + "\n")
        (d / "environ").write_text(env)
        if pss is not None:
            (d / "smaps_rollup").write_text(f"Rss: 1 kB\nPss: {pss * 1024} kB\nPss_Dirty: 7 kB\n")
    processo(2, comm="kthreadd")                                         # do kernel: sem linha de comando
    processo(900, "/usr/bin/plasmashell", "--no-respawn", pss=400, env="A=1\0XDG_SESSION_TYPE=wayland\0",
             cgroup="0::/user.slice/user-1000.slice/user@1000.service/session.slice/plasma-plasmashell.service")
    return NS(pasta=p, sys=s, processo=processo)


def medir_parado(**k):
    dormiu = []
    return O.medir(dorme=dormiu.append, **k), dormiu


def test_parado_mede_ram_processos_e_boot(proc):
    proc.processo(901, "/usr/bin/kwin_wayland", pss=None)                # de outro usuário: só o RSS
    d, dormiu = medir_parado(espera=90)
    r = d["resultados"]
    assert dormiu[0] == 30                                               # 90 s de vida, já tinha 60
    assert (r["ram_ociosa_mb"], r["ram_disponivel_mb"], r["agente_processos"], r["processos_total"]) == (2048, 6144, 0, 2)
    assert r["maiores"][0] == {"nome": "plasmashell", "unidade": "plasma-plasmashell.service", "pids": 1, "mb": 400.0, "pss": True}
    assert r["maiores"][1]["nome"] == "kwin_wayland" and r["maiores"][1]["mb"] == 300.0 and not r["maiores"][1]["pss"]
    assert r["boot"]["ate_o_plasma_s"] == 45                             # firmware 4 + carregador 1 + 40 do kernel em diante
    assert d["cenario"]["sessao"] == "plasma wayland" and d["cenario"]["espera_s"] == 90 and d["maquina"]["fma"] is True
    assert "plasmashell" in O.resumo(d)


def test_folga_do_kernel_fica_registrada(proc):
    """O watermark_scale_factor=125 do GROS conta como RAM em uso: sem este número a comparação com o Kubuntu engana."""
    zona = ("Node 0, zone {}\n  pages free     9\n        boost    0\n        min      1\n        low      {}\n        high     {}\n"
            "  pagesets\n    cpu: 0\n              high_min: 77\n              high:  88\n")
    (proc.pasta / "zoneinfo").write_text(zona.format("DMA", 256, 512) + zona.format("DMA32", 25600, 51200))
    assert medir_parado()[0]["resultados"]["folga_do_kernel"] == {"low_mb": 101.0, "high_mb": 202.0}


def test_zram_nao_e_swap_em_disco(proc):
    (proc.pasta / "swaps").write_text("Filename Type Size Used Priority\n/dev/zram0 partition 4194304 204800 100\n"
                                      "/swap.img file 2097152 51200 -2\n")
    z = proc.sys / "block" / "zram0"
    z.mkdir()
    (z / "mm_stat").write_text(f"{200 * 2**20} {50 * 2**20} {60 * 2**20} 0 0 0 0 0 0\n")
    (z / "disksize").write_text(str(4 * 2**30))
    r = medir_parado()[0]["resultados"]
    assert (r["zram_mb"], r["swap_disco_mb"]) == (200.0, 50.0) and r["zram"]["dispositivos"][0]["memoria_usada_mb"] == 60.0


def test_agente_vivo_aparece_pelo_nome_ou_pela_unidade(proc):
    proc.processo(950, "/usr/bin/python3", "-I", "/usr/bin/gros-mcp")
    proc.processo(951, "/bin/bash", "-c", "sleep 9", cgroup="0::/x/gros-agent-higiene-ros.service")
    proc.processo(952, "/usr/bin/kate", "claude")                        # abrir um arquivo chamado claude não é o agente
    r = medir_parado()[0]["resultados"]
    assert r["agente"] == ["bash", "gros-mcp"] and r["agente_processos"] == 2


@pytest.mark.parametrize("linha", [("gz", "sim", "-s"), ("/usr/bin/python3", "/opt/ros/lyrical/bin/ros2", "launch"),
                                   ("/usr/lib/gcc/cc1plus", "-quiet"), ("/usr/bin/python3", "/usr/bin/colcon", "build")])
def test_parado_recusa_maquina_ocupada(proc, linha):
    proc.processo(950, *linha)
    with pytest.raises(O.NaoDa, match="não está parada") as e:
        medir_parado()
    assert e.value.codigo == 6


def test_parado_recusa_o_que_comecou_durante_a_espera(proc):
    with pytest.raises(O.NaoDa, match="ninja"):
        O.medir(espera=90, dorme=lambda s: s == 30 and proc.processo(950, "ninja"))


def test_parado_sem_area_de_trabalho(proc):
    shutil.rmtree(proc.pasta / "900")
    with pytest.raises(O.NaoDa, match="área de trabalho") as e:
        medir_parado()
    assert e.value.codigo == 1
    assert medir_parado(sem_desktop=True)[0]["resultados"]["boot"]["ate_o_plasma_s"] is None


def test_ocioso_roda_sozinho_sem_o_gros(tmp_path):
    """É assim que ele mede o Kubuntu: um arquivo só, sem nada do GROS por perto."""
    shutil.copy(CLI / "_ocioso.py", tmp_path)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(tmp_path / "_ocioso.py"), "--help"], capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0 and "--espera" in r.stdout, r.stderr


# ------------------------------------------------------------------ gros bench --ocioso, --rmw e o cenário

def opcoes(*args):
    ap = argparse.ArgumentParser()
    bench.registrar(ap.add_subparsers(), None)
    return ap.parse_args(["bench", *args])


@pytest.mark.skipif(not hasattr(os, "geteuid"), reason="o gros só roda em Linux")
def test_bench_ocioso_grava_e_compara(proc, tmp_path, monkeypatch, capsys):
    (proc.pasta / "cmdline").write_text("ro quiet gros.perfil=pc-b\n")
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setattr(O.time, "sleep", lambda s: None)
    monkeypatch.setenv("GROS_RUN", str(tmp_path / "run"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "usuario"))
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "modo").write_text("ros uid=1000\n")
    gros = NS(conf=lambda: NS(has_section=lambda _s: False))
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert bench.executar(opcoes("--ocioso", "--saida", str(a)), gros) == 0
    d = bench.carregar(a)
    assert (d["cenario"]["modo"], d["cenario"]["perfil_boot"], d["tipo"]) == ("ros", "pc-b", "ocioso")
    (proc.pasta / "meminfo").write_text(f"MemTotal: {8 * GB} kB\nMemAvailable: {5 * GB} kB\n")
    proc.processo(950, "claude")
    assert bench.executar(opcoes("--ocioso", "--saida", str(b), "--comparar", str(a)), gros) == bench.REGRESSAO
    saida = capsys.readouterr()
    assert re.search(r"ram_ociosa_mb.*REGRESSÃO", saida.out) and re.search(r"agente_processos.*REGRESSÃO", saida.out)
    assert bench.executar(opcoes("--espera", "5"), gros) == 2


def test_rmw_modo_e_perfil_de_boot_diferentes_avisam():
    cen = {"nivel": 2, "perfil": "lite", "rmw": "rmw_fastrtps_cpp", "modo": "normal", "perfil_boot": "normal"}
    a, b = {"cenario": cen}, {"cenario": {**cen, "rmw": "rmw_zenoh_cpp", "modo": "ros", "perfil_boot": "pc-b"}}
    assert [k for k, _, _ in bench.cenario_diferente(a, b)] == ["rmw", "modo", "perfil_boot"]
    assert ("rmw", bench.SEM_REGISTRO, "rmw_zenoh_cpp") in bench.cenario_diferente({"cenario": {"nivel": 2}}, b)


def test_rmw_so_na_rodada_e_roteador_do_zenoh_so_nesta_maquina(tmp_path):
    (tmp_path / "librmw_zenoh_cpp.so").touch()
    env = {"LD_LIBRARY_PATH": f"/nao/existe:{tmp_path.as_posix()}" if os.name != "nt" else ""}
    roteador = bench.preparar_rmw("zenoh", env)
    assert env["RMW_IMPLEMENTATION"] == "rmw_zenoh_cpp" and "127.0.0.1" in env["ZENOH_CONFIG_OVERRIDE"]
    escuta = next(x for x in roteador if x.startswith("ZENOH_CONFIG_OVERRIDE=listen"))
    assert "127.0.0.1:" in escuta and ":7447" not in escuta              # nem na rede, nem na porta de um robô de verdade
    assert bench.preparar_rmw("fastrtps", {}) is None
    if os.name != "nt":
        with pytest.raises(bench.lib().ErroPlano, match="ros-lyrical-rmw-cyclonedds-cpp") as e:
            bench.preparar_rmw("cyclonedds", env)
        assert e.value.codigo == 4


# ------------------------------------------------------------------ metas e aceitos

def test_metas_do_plano_e_aceitos_do_repositorio():
    metas = {m["id"]: m for m in json.loads((medir.BENCH / "metas.json").read_text(encoding="utf-8"))["metas"]}
    assert metas["ram_ociosa_abaixo_pct"]["meta"] == 30 and metas["ram_modo_ros_abaixo_pct"]["meta"] == 45
    assert metas["nivel2_fator_tempo_real"]["meta"] == 0.9 and metas["agente_processos"]["meta"] == 0 and len(metas) == 7
    for perfil in json.loads((medir.BENCH / "aceitos.json").read_text(encoding="utf-8")):
        assert perfil in medir.NIVEIS
        for tipo, arq in medir.aceitos(perfil).items():
            d = bench.carregar(arq)                                      # existe e tem o formato
            assert not bench.falhas(d) and (tipo == "kubuntu") == ("kubuntu" in arq.name), arq


def parado_json(ram, cpu="i5", modo="normal", boot=30, **res):
    return {"formato": 1, "tipo": "ocioso", "maquina": {"cpu": cpu, "threads": 2},
            "cenario": {"tipo": "ocioso", "modo": modo, "perfil_boot": "normal", "espera_s": 90},
            "resultados": {"ram_ociosa_mb": ram, "swap_disco_mb": 0, "agente_processos": 0, "agente": [], "carga": 0.1,
                           "boot": {"ate_o_plasma_s": boot, "ate_o_alvo_s": 9}, **res}}


@pytest.fixture
def referencia(tmp_path, monkeypatch):
    """docs/bench com GROS a 1000 MB e Kubuntu a 1600 MB aceitos para a a-fraco."""
    d = tmp_path / "bench"
    d.mkdir()
    shutil.copy(medir.BENCH / "metas.json", d)
    (d / "g.json").write_text(json.dumps(parado_json(1000)), encoding="utf-8")
    (d / "kubuntu.json").write_text(json.dumps(parado_json(1600)), encoding="utf-8")
    (d / "aceitos.json").write_text('{"a-fraco": {"ocioso": "g.json", "kubuntu": "kubuntu.json"}}', encoding="utf-8")
    monkeypatch.setattr(medir, "BENCH", d)
    monkeypatch.setattr(medir.relatorio, "METAS", d / "metas.json")
    return d


@pytest.mark.parametrize("ram,muda,sai,trecho", [
    (1000, {}, 0, "| 37.5 % abaixo | ok |"),
    (1200, {}, 5, "PIOROU: ocioso: ram_ociosa_mb 1000 → 1200 MB"),
    (1000, {"boot": 60}, 5, "PIOROU: ocioso: boot.ate_o_plasma_s 30 → 60 s"),
    # as máquinas do GitHub mudam de processador: a RAM continua valendo como antes e depois, o tempo de boot não
    (1200, {"cpu": "xeon"}, 5, "PIOROU: ocioso: ram_ociosa_mb 1000 → 1200 MB"),
    (1000, {"cpu": "xeon", "boot": 60}, 0, "| 37.5 % abaixo | ok |"),
    (1200, {"modo": "ros"}, 0, "não se compara com g.json: modo normal → ros"),
])
def test_avaliar_mostra_metas_e_acusa_regressao(referencia, tmp_path, capsys, ram, muda, sai, trecho):
    p = tmp_path / "medida"
    p.mkdir()
    for n, d in enumerate((-20, 0, 20), 1):
        (p / f"ocioso-{n}.json").write_text(json.dumps(parado_json(ram + d, **muda)), encoding="utf-8")
    (p / "resultado.json").write_text(json.dumps({"numeros": {"perfil": "a-fraco", "ram_ociosa_mb": ram, "ram_modo_ros_mb": 960}}))
    assert medir.avaliar([str(p)]) == sai
    saida = capsys.readouterr().out
    assert trecho in saida and "| 40.0 % abaixo | NÃO BATEU |" in saida and "colcon" in saida and "PENDENTE" in saida


# ------------------------------------------------------------------ a VM de mentira

BASH = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"

GROS_FALSO = r'''#!/bin/bash
echo "$*" >> "$HOME/gros.log"
d="$HOME/.local/state/gros"
case "$*" in
  "hw gpu") echo "motor: ogre2 por software";;
  "mode "*) ;;
  sim*) mkdir -p "$d/sim/20261222-101010"; echo registro > "$d/sim/20261222-101010/launch.log"
        mkdir -p "$d/sim/20261222-101010/ros-log"; ln -sfn /var/log "$d/sim/20261222-101010/ros-log/latest"   # como o ros2 launch deixa
        if [ -e "$HOME/nao-chega" ]; then echo "gros sim: NÃO chegou à meta"; exit 1; fi
        echo "gros sim: CHEGOU à meta (0.5, 1.8) em 12.5 s (meta aceita 9 s após ligar)";;
  bench*) mkdir -p "$d/bench/20261222-101010"
        while [ $# -gt 0 ]; do [ "$1" != --saida ] || arq=$2; shift; done
        echo '{"formato": 1, "resultados": {"fator_tempo_real": 0.95, "swap_pico_mb": 0, "total": {"cpu_por_segundo_simulado_pct": 80}}}' > "$arq";;
esac
'''
OCIOSO_FALSO = '''import json, pathlib, sys
arq = pathlib.Path(sys.argv[sys.argv.index("--saida") + 1])
conta = pathlib.Path.home() / "vezes"
n = int(conta.read_text()) + 1 if conta.exists() else 1
conta.write_text(str(n))
if n == 1:                  # um apt de passagem: o roteiro espera e tenta de novo
    sys.exit(6)
arq.write_text(json.dumps(%s))
'''


@pytest.fixture
def maquina(tmp_path, monkeypatch, referencia):
    """vm("shell") roda no bash daqui, com sudo, gros e pgrep de mentira; ligar e desligar só trocam o estado."""
    casa, bin_ = tmp_path / "casa", tmp_path / "bin"
    casa.mkdir()
    bin_.mkdir()
    for nome, texto in {"gros": GROS_FALSO, "sudo": '#!/bin/bash\nshift 3; cat > /dev/null; exec "$@"\n', "pgrep": "#!/bin/bash\necho $$\n", "awk": "#!/bin/bash\necho 3904\n",
                        "python3": f'#!/bin/bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n'}.items():
        (bin_ / nome).write_text(texto, encoding="utf-8", newline="\n")
        (bin_ / nome).chmod(0o755)
    cli = tmp_path / "cli"
    cli.mkdir()
    (cli / "_ocioso.py").write_text(OCIOSO_FALSO % repr(parado_json(1010)), encoding="utf-8")
    shutil.copy(CLI / "bench.py", cli)
    m = NS(estado="poweroff", chamadas=[], casa=casa, saida=tmp_path / "saida")

    def vm(*args, checar=True, tempo=None):
        m.chamadas.append(args)
        saida, cod = "", 0
        if args[0] == "estado":
            saida = m.estado
        elif args[0] in ("ligar", "desligar"):
            m.estado = "running" if args[0] == "ligar" else "poweroff"
        elif args[0] == "esperar":
            saida = "login:"
        elif args[0] == "tela":
            Path(args[2]).write_bytes(b"png%d" % len(m.chamadas))
        elif args[0] == "shell":
            if "poweroff" in args[2]:
                m.estado = "poweroff"
                return NS(returncode=1, stdout="", stderr="")
            cam = f"{bin_.as_posix()}:/usr/bin:/bin" if os.name != "nt" else f"/{bin_.as_posix().replace(':', '', 1)}:/usr/bin:/bin"
            roteiro_sh = tmp_path / "comando.sh"             # num arquivo: o bash do Windows corta argumento comprido
            roteiro_sh.write_text(f"PATH={cam}\n{args[2]}\n", encoding="utf-8", newline="\n")
            r = subprocess.run([BASH, roteiro_sh.as_posix()], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, env={**os.environ, "HOME": casa.as_posix(), "USERPROFILE": str(casa), "PYTHONUTF8": "1"})
            saida, cod = r.stdout + r.stderr, r.returncode
        return NS(returncode=cod, stdout=saida, stderr="")
    for mod in (medir, roteiro):
        monkeypatch.setattr(mod, "vm", vm)
    monkeypatch.setattr(roteiro, "LAB", tmp_path / "lab")
    monkeypatch.setattr(medir, "CLI", cli)
    monkeypatch.setattr(medir, "NA_VM", (tmp_path / "na-vm").as_posix())
    monkeypatch.setattr(medir, "entrar_sozinho", lambda r: m.chamadas.append(("autologin",)))
    monkeypatch.setattr(medir.time, "sleep", lambda s: None)
    monkeypatch.setattr(medir, "com_memoria", lambda c: f"( {c} ); s=$?; echo RAM-MINIMA 2100; exit $s")
    monkeypatch.setattr(medir, "SESSAO", "true")
    m.rodar = lambda *args: (monkeypatch.setattr(sys, "argv", ["medir.py", "--vm", "inst", "--saida", str(m.saida), *args]),
                             medir.main(), json.loads((m.saida / "resultado.json").read_text(encoding="utf-8")))[1:]
    return m


def test_medir_de_ponta_a_ponta(maquina):
    cod, res = maquina.rodar("--perfil", "a-fraco", "--rodadas", "1", "--iso", "gros-lite.iso")
    n = res["numeros"]
    assert (cod, res["passou"], res["falha"]) == (0, True, ""), res["falha"]
    assert set(res) == {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}      # o contrato
    assert res["vm"] == "gros-lab-inst" and res["iso"] == "gros-lite.iso"
    assert n["ram_ociosa_boots_mb"] == [1010] * 3 and n["ram_ociosa_abaixo_pct"] == 36.9 and n["agente_processos"] == 0
    assert sum(c[0] == "ligar" for c in maquina.chamadas) == 4           # um para preparar e três medidos
    assert (n["nivel0_chegou"], n["nivel1_chegou"], n["nivel0_ram_livre_mb"]) == ("3 de 3", "1 de 1", 2100) and "nivel2_chegou" not in n
    assert n["nivel2_fator_tempo_real"] == 0.95 and n["bench_padrao"]["rodadas_boas"] == "1 de 1"
    for arq in ("ocioso-ros-3.json", "bench-lite-1.json", "logs-nivel0-1/launch.log", "gravacao-nivel1-1/000.png", "relatorio.md"):
        assert (maquina.saida / arq).exists() and (arq == "relatorio.md" or arq in res["evidencias"]), arq
    assert json.loads((maquina.saida / "ocioso-ros-1.json").read_text(encoding="utf-8"))["cenario"]["modo"] == "ros"
    pedidos = (maquina.casa / "gros.log").read_text().splitlines()
    assert pedidos.count("mode ros") == 3 and "sim tb3 --level 1 --meta 0.5 1.8" in pedidos


def test_robo_que_nao_chega_deixa_o_caso_vermelho(maquina):
    (maquina.casa / "nao-chega").touch()
    cod, res = maquina.rodar("--perfil", "a-fraco", "--so", "navegacao", "--niveis", "1")
    assert cod == 1 and not res["passou"] and "nível 1, vez 1" in res["falha"] and res["numeros"]["nivel1_chegou"] == "0 de 1"
    assert (maquina.saida / "logs-nivel1-1" / "launch.log").read_text().strip() == "registro"
    # o atalho absoluto "latest" do ros2 launch, que o tarfile recusa, cortava os logs no meio
    assert "não vieram" not in (maquina.saida / "relatorio.md").read_text(encoding="utf-8")


def test_vm_que_nao_responde_ainda_deixa_o_resultado(maquina, monkeypatch):
    def quebra(*_a, **_k):
        raise medir.Parou("o login da serial não apareceu")
    monkeypatch.setattr(medir, "boot", quebra)
    cod, res = maquina.rodar("--so", "bench")
    assert cod == 1 and "login da serial" in res["falha"]


def test_arquivo_grande_vai_e_volta_inteiro(maquina, tmp_path):
    r = medir.abrir("t", "inst", str(maquina.saida))
    dados = os.urandom(50000)
    medir.mandar(r, {"a/b.bin": dados})
    assert max(len(c[2]) for c in maquina.chamadas if c[0] == "shell") < 32000
    assert medir.trazer(r, f"cat {medir.NA_VM}/a/b.bin") == dados


def test_boots_que_variam_demais_reprovam(maquina, monkeypatch):
    ram = iter((1000, 1010, 1080))
    monkeypatch.setattr(medir, "ocioso", lambda *a, **k: parado_json(next(ram)))
    r = medir.abrir("t", "inst", str(maquina.saida))
    n = medir.boots_parados(r, 3, 90, {}, modo_ros=False)
    assert n["ram_ociosa_variacao_pct"] == 8.0 and not r.ok


def test_resumo_da_compressao():
    texto = "\n".join(json.dumps({"compressao": m, "carga": c, "segundos": s, "cpu_s": 1, "disco_mb": 100})
                      for m, c, s in (("zstd", "copiar", 2), ("nada", "copiar", 3), ("zstd", "copiar", 4)))
    assert medir.resumir_compressao("{\"origem_mb\": 5}\n" + texto)["copiar"] == {
        "zstd": {"segundos": 3, "cpu_s": 1, "disco_mb": 100}, "nada": {"segundos": 3, "cpu_s": 1, "disco_mb": 100}}


# ------------------------------------------------------------------ linha de base

def ler_iso(b):
    """Lê a raiz de uma ISO 9660 como o kernel: rótulo e {nome: conteúdo}."""
    s = 2048
    assert b[16 * s:16 * s + 7] == b"\1CD001\1" and b[17 * s:17 * s + 6] == b"\xffCD001" and len(b) % s == 0
    d = b[16 * s:17 * s]
    assert struct.unpack("<I", d[80:84])[0] == len(b) // s and struct.unpack(">I", d[84:88])[0] == len(b) // s
    setor, tam = struct.unpack("<I", d[158:162])[0], struct.unpack("<I", d[166:170])[0]
    itens, i, raiz = {}, 0, b[setor * s:setor * s + tam]
    while raiz[i]:
        reg = raiz[i:i + raiz[i]]
        nome = reg[33:33 + reg[32]]
        if nome not in (b"\0", b"\1"):
            de, n = struct.unpack("<I", reg[2:6])[0] * s, struct.unpack("<I", reg[10:14])[0]
            itens[nome.decode().removesuffix(".;1").lower()] = b[de:de + n]
        i += raiz[i]
    return d[40:72].decode().strip(), itens


def test_semente_do_cloud_init_e_uma_iso_valida():
    arqs = {"user-data": b"#cloud-config\n" + b"x" * 5000, "meta-data": b"instance-id: a\n"}
    assert ler_iso(base_kubuntu.iso_semente(arqs)) == ("CIDATA", arqs)


def test_semente_e_yaml_com_o_usuario_do_laboratorio():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load(base_kubuntu.SEMENTE.format(usuario="teste", hash=base_kubuntu.HASH, espelho="http://e/"))
    assert d["users"][0]["name"] == "teste" and d["users"][0]["lock_passwd"] is False and d["apt"]["primary"][0]["uri"] == "http://e/"


def test_imagem_que_nao_bate_com_o_sha256_e_recusada(tmp_path, monkeypatch):
    import hashlib
    import io
    bom = b"imagem boa"
    soma = hashlib.sha256(bom).hexdigest()
    servido = {"SHA256SUMS": f"{soma} *a.img\n".encode(), "a.img": b"imagem ruim"}
    monkeypatch.setattr(base_kubuntu, "LAB", tmp_path)
    monkeypatch.setattr(base_kubuntu.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(servido[url.rsplit("/", 1)[1]]))
    with pytest.raises(base_kubuntu.Parou, match="sha256"):
        base_kubuntu.baixar("a.img")
    servido["a.img"] = bom
    assert base_kubuntu.baixar("a.img").read_bytes() == bom              # a ruim que ficou no disco é trocada
    with pytest.raises(base_kubuntu.Parou, match="não está na lista"):
        base_kubuntu.baixar("b.img")


def test_disco_da_nuvem_no_virtualbox_substitui_o_vazio(tmp_path, monkeypatch):
    feito = []
    monkeypatch.setattr(base_kubuntu, "QEMU", False)
    monkeypatch.setattr(base_kubuntu, "LAB", tmp_path)
    monkeypatch.setattr(base_kubuntu, "baixar", lambda arq: tmp_path / arq)
    monkeypatch.setattr(base_kubuntu.virtualbox, "vb", lambda *a, **k: feito.append(a))
    base_kubuntu.por_disco("kubuntu", 32)
    assert [x[0] for x in feito] == ["clonemedium", "modifymedium", "storageattach", "closemedium", "storageattach"]
    assert feito[0][2].endswith(".vmdk") and feito[1][-1] == "32768" and feito[-1][feito[-1].index("--medium") + 1] == feito[0][3]


def test_kubuntu_e_medido_com_o_mesmo_programa_e_sem_nada_do_gros(maquina, monkeypatch):
    feito = []
    monkeypatch.setattr(base_kubuntu, "vm", medir.vm)
    monkeypatch.setattr(base_kubuntu, "por_disco", lambda *a: feito.append(a))
    monkeypatch.setattr(medir, "exigir", lambda r, oque, comando, tempo=120, _de=medir.exigir:
                        feito.append(comando) or "" if "laboratorio.log" in comando else _de(r, oque, comando, tempo))
    monkeypatch.setattr(sys, "argv", ["linha-de-base.py", "--saida", str(maquina.saida), "--perfil", "a-fraco", "--manter"])
    assert base_kubuntu.main() == 0
    res = json.loads((maquina.saida / "resultado.json").read_text(encoding="utf-8"))
    assert res["passou"] and res["numeros"]["ram_ociosa_mb"] == 1010 and feito[0] == ("kubuntu", int(base_kubuntu.virtualbox.perfil("a-fraco")["disco_gb"]))
    [arq] = maquina.saida.glob("kubuntu-a-fraco-*.json")
    assert bench.carregar(arq)["resultados"]["ram_ociosa_mb"] == 1010
    comandos = " ".join(c for c in feito if isinstance(c, str))
    assert "install linux-generic kubuntu-desktop" in comandos and "ros-lyrical-desktop" in comandos and "gros-" not in comandos.replace("gros-teste-1", "")
    assert not (maquina.casa / "gros.log").exists()
