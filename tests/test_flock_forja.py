"""As filas da forja: a trava das tarefas pesadas (forja/flock) e as vagas de teste (forja/vaga.sh)."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

FLOCK = Path(__file__).resolve().parent.parent / "forja/flock"
VAGA = FLOCK.with_name("vaga.sh")
SEM_SYNC = str(FLOCK.with_name("sem-sync"))
pytestmark = pytest.mark.skipif(sys.platform != "linux" or not Path("/usr/bin/flock").exists(), reason="só no Linux")


@pytest.fixture
def lab(tmp_path):
    """Pasta com a trava, 2 vagas e um "flock" na frente do PATH, como na forja."""
    (tmp_path / "pesado.lock").touch()
    (tmp_path / "pesado.vagas").write_text("2\n")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/flock").symlink_to(FLOCK)
    env = dict(os.environ, GROS_PESADO_TRAVA=str(tmp_path / "pesado.lock"), PATH=f"{tmp_path}/bin:{os.environ['PATH']}")

    def rodar(linha, **kw):
        return subprocess.Popen(["bash", "-c", linha], cwd=tmp_path, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    return rodar


def esperar(cond, limite=20.0):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_duas_andam_juntas_e_a_terceira_espera(lab, tmp_path):
    ps = [lab(f"flock pesado.lock sh -c 'touch entrou{i}; while [ ! -e solta{i} ]; do sleep 0.1; done'") for i in (1, 2)]
    assert esperar(lambda: (tmp_path / "entrou1").exists() and (tmp_path / "entrou2").exists())
    terceira = lab("flock -w 60 pesado.lock touch entrou3")
    time.sleep(1.5)
    assert not (tmp_path / "entrou3").exists()
    assert lab("flock -n pesado.lock true").wait(20) == 1
    assert lab("flock -w 1 -E 9 pesado.lock true").wait(20) == 9
    (tmp_path / "solta2").touch()
    assert terceira.wait(20) == 0 and (tmp_path / "entrou3").exists()
    (tmp_path / "solta1").touch()
    assert [p.wait(20) for p in ps] == [0, 0]


def test_codigo_de_saida_e_linha_de_comando(lab):
    assert lab("flock pesado.lock sh -c 'exit 7'").wait(20) == 7
    p = lab("flock -w 5 pesado.lock -c 'echo \"a  b\"; exit 3'")
    assert p.communicate(timeout=20)[0] == "a  b\n" and p.returncode == 3


def test_quem_ja_esta_dentro_nao_espera_por_si_mesmo(lab, tmp_path):
    (tmp_path / "pesado.vagas").write_text("1\n")
    (tmp_path / "script.sh").write_text("set -e\nflock pesado.lock echo aninhado\n"
                                        "exec 9>>pesado.lock\nflock -n 9 || flock 9\necho descritor\n")
    p = lab("timeout 15 flock pesado.lock env -i PATH=\"$PATH\" GROS_PESADO_TRAVA=\"$GROS_PESADO_TRAVA\" bash script.sh")
    assert p.communicate(timeout=20)[0] == "aninhado\ndescritor\n" and p.returncode == 0


def test_descritor_de_quem_esta_fora_segura_a_vaga(lab, tmp_path):
    (tmp_path / "pesado.vagas").write_text("1\n")
    p = lab("exec 9>>pesado.lock; flock 9; touch pegou; while [ ! -e solta ]; do sleep 0.1; done")
    assert esperar(lambda: (tmp_path / "pegou").exists())
    assert lab("flock -n pesado.lock true").wait(20) == 1
    (tmp_path / "solta").touch()
    assert p.wait(20) == 0
    assert lab("flock -w 10 pesado.lock true").wait(20) == 0


def test_registro_velho_nao_engana(lab, tmp_path):
    """Depois de um reinício os números de processo se repetem: registro sem a vaga travada não vale."""
    (tmp_path / ".pesado-dono.1").write_text("1 1\n")
    p = lab("echo \"$$ 123\" > .pesado-dono.1; flock pesado.lock echo ok")
    assert p.communicate(timeout=20)[0] == "ok\n"


def test_outro_arquivo_vai_para_o_flock_do_sistema(lab, tmp_path):
    p = lab("flock outro.lock sh -c 'flock -n outro.lock true; echo $?'")
    assert p.communicate(timeout=20)[0] == "1\n"


def test_vagas_de_teste_por_ordem_de_chegada(lab, tmp_path):
    vaga = f"GROS_VAGAS=1 GROS_VAGA={tmp_path}/v bash {VAGA}"
    primeiro = lab(f"{vaga} 'touch dentro; while [ ! -e solta ]; do sleep 0.1; done; exit 5'")
    assert esperar(lambda: (tmp_path / "dentro").exists())
    fila = []
    for i in range(3):
        fila.append(lab(f"{vaga} 'echo {i} >> ordem'"))
        time.sleep(0.7)
    assert not (tmp_path / "ordem").exists()
    (tmp_path / "solta").touch()
    assert primeiro.wait(20) == 5
    textos = [p.communicate(timeout=30)[0] for p in fila]
    assert (tmp_path / "ordem").read_text().split() == ["0", "1", "2"]
    assert all("esperando a vez" in t and "vaga 1 livre" in t for t in textos)


def test_vaga_de_ramo_antigo_espera_em_vez_de_perguntar_sem_parar(lab, tmp_path):
    """O vaga.sh antigo chama "flock -n 9" pelo PATH a cada 2 s; a trava segura a resposta até a vaga abrir."""
    dono = lab("exec 9>v.1; /usr/bin/flock 9; touch pegou; sleep 2")
    assert esperar(lambda: (tmp_path / "pegou").exists())
    antigo = lab(f"export GROS_VAGA={tmp_path}/v; exec 9>v.1; flock -n 9 && echo entrei")
    assert antigo.communicate(timeout=20)[0] == "entrei\n" and dono.wait(20) == 0
    outro = lab(f"export GROS_VAGA={tmp_path}/v; exec 9>outro; /usr/bin/flock 9; (exec 9>outro; flock -n 9)")
    assert outro.wait(20) == 1                   # arquivo que não é vaga: "-n" continua respondendo na hora


def test_urgente_passa_na_frente_da_fila(lab, tmp_path):
    (tmp_path / "pesado.vagas").write_text("1\n")
    dentro = lab("flock pesado.lock sh -c 'touch dentro; while [ ! -e solta ]; do sleep 0.1; done'")
    assert esperar(lambda: (tmp_path / "dentro").exists())
    comum = lab("flock pesado.lock sh -c 'echo comum >> ordem'")
    time.sleep(1.5)
    urgente = lab("GROS_PESADO_URGENTE=1 flock pesado.lock sh -c 'echo urgente >> ordem; sleep 0.3'")
    time.sleep(1)
    (tmp_path / "solta").touch()
    assert [p.wait(20) for p in (dentro, urgente, comum)] == [0, 0, 0]
    assert (tmp_path / "ordem").read_text().split() == ["urgente", "comum"]


# fsync num descritor que não existe dá erro se chegar ao kernel: com o filtro ligado, nem chega
SYNC_RUIM = [sys.executable, "-c", "import os; os.fsync(9999); raise SystemExit(7)"]


def test_sem_sync_nao_espera_o_disco_e_devolve_o_codigo():
    raiz = [] if os.geteuid() == 0 else ["sudo", "-n"]
    if raiz and (not shutil.which("sudo") or subprocess.run([*raiz, "true"], capture_output=True).returncode):
        pytest.skip("o filtro só liga com root")
    assert subprocess.run([*raiz, SEM_SYNC, *SYNC_RUIM], capture_output=True, timeout=60).returncode == 7
    filho = [*raiz, SEM_SYNC, "sh", "-c", 'exec "$@"', "sh", *SYNC_RUIM]
    assert subprocess.run(filho, capture_output=True, timeout=60).returncode == 7      # vale para quem nasce dele
    assert subprocess.run([*raiz, SEM_SYNC, "nao-existe"], capture_output=True, timeout=60).returncode == 127


def test_sem_sync_sem_root_roda_do_jeito_normal():
    if os.geteuid() == 0:
        pytest.skip("root liga o filtro")
    r = subprocess.run([SEM_SYNC, *SYNC_RUIM], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "Bad file descriptor" in r.stderr
