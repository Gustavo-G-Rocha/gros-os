"""gros changes (ADR 0012): list/show/undo juntando apt, etckeeper, registro do agente e pares do snapper.

Tudo com dados de exemplo: history.log de amostra, um git de verdade fazendo o papel do /etc, um snapper
falso que devolve um --jsonout de amostra e anota o undochange, e um sudo falso que só repassa.
O undo é exercitado num pseudo-terminal (pty), como o dono faria.
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
GROS = RAIZ / "tools" / "gros" / "gros"
PAYLOADS = RAIZ / "tests" / "payloads"

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("git"), reason="Linux com git")


def falso(caminho: Path, corpo: str) -> str:
    caminho.write_text("#!/bin/sh\n" + corpo + "\n")
    caminho.chmod(0o755)
    return str(caminho)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def amb(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    sudo_log = tmp_path / "sudo.log"
    falso(bin_ / "sudo", f'echo "$@" >> "{sudo_log}"; while [ "${{1#-}}" != "$1" ]; do shift; done; exec "$@"')
    snap_log = tmp_path / "snapper.log"
    falso(tmp_path / "snapper", f'''
case "$*" in
  *list*) cat "{PAYLOADS / 'snapper-list.json'}" ;;
  *status*) printf 'c..... /etc/hosts\\n+..... /usr/bin/htop\\n' ;;
  *undochange*) echo "$@" >> "{snap_log}" ;;
  *) exit 1 ;;
esac''')
    etc = tmp_path / "etc"
    etc.mkdir()
    env_git = {"GIT_AUTHOR_NAME": "etckeeper", "GIT_AUTHOR_EMAIL": "root@gros", "GIT_COMMITTER_NAME": "etckeeper",
               "GIT_COMMITTER_EMAIL": "root@gros"}
    os.environ.update(env_git)
    git(etc, "init", "-q")
    (etc / "hosts").write_text("127.0.0.1 localhost\n")
    git(etc, "add", "-A")
    git(etc, "commit", "-q", "-m", "commit inicial")
    (etc / "hosts").write_text("127.0.0.1 localhost\n10.0.0.5 robo\n")
    git(etc, "commit", "-q", "-am", "gros-agent: Edit /etc/hosts (sessão abc12345)")
    commit_hosts = git(etc, "rev-parse", "HEAD")
    (etc / "gros").mkdir()
    (etc / "gros" / "agent.level").write_text("1\n")
    git(etc, "add", "-A")
    git(etc, "commit", "-q", "-m", "nível do agente para 1")
    commit_nivel = git(etc, "rev-parse", "HEAD")

    apt = tmp_path / "history.log"
    shutil.copy(PAYLOADS / "apt-history.log", apt)
    with gzip.open(tmp_path / "history.log.1.gz", "wt") as f:
        f.write("Start-Date: 2026-10-01  12:00:00\nCommandline: apt install vim\nInstall: vim:amd64 (2:9.1-1)\n"
                "End-Date: 2026-10-01  12:00:05\n")

    estado = tmp_path / "estado"
    estado.mkdir()
    regs = [
        {"id": "6b03a1c20001", "ts": "2026-11-22T23:41:06-03:00", "tipo": "mudanca", "origem": "agente",
         "ferramenta": "Edit", "alvo": "/etc/hosts", "classe": "sistema", "resultado": "ok", "agente": "principal",
         "snapshot_antes": 20, "arquivos": ["/etc/hosts"], "resumo": "Edit /etc/hosts"},
        {"id": "6b03a1c20002", "ts": "2026-11-22T23:42:00-03:00", "tipo": "mudanca", "origem": "agente",
         "ferramenta": "Bash", "alvo": "sudo sed -i s/x/y/ /etc/hosts", "classe": "sistema", "resultado": "ok",
         "etckeeper": commit_hosts[:10], "resumo": "Bash sudo sed -i s/x/y/ /etc/hosts"},
        {"id": "6b03a1c20003", "ts": "2026-11-22T23:43:00-03:00", "tipo": "mudanca", "origem": "agente",
         "ferramenta": "Write", "alvo": "/home/usuario/projeto/main.cpp", "classe": "outro", "resultado": "ok",
         "snapshot_antes": 20, "arquivos": ["/home/usuario/projeto/main.cpp"], "resumo": "Write main.cpp"},
        {"id": "6b03a1c20004", "ts": "2026-11-22T23:44:00-03:00", "tipo": "pendencia", "origem": "portao",
         "resumo": "negado pelo piso: grub-install"},
        {"id": "6b03a1c20005", "ts": "2026-11-22T23:45:00-03:00", "tipo": "mudanca", "origem": "agente",
         "ferramenta": "Bash", "alvo": "sudo systemctl restart x", "classe": "sistema", "resultado": "ok",
         "resumo": "Bash sudo systemctl restart x"},
        {"id": "6b03a1c20006", "ts": "2026-11-22T23:46:00-03:00", "tipo": "mudanca", "origem": "agente",
         "ferramenta": "Bash", "alvo": "sudo apt install -y foo", "classe": "sistema", "resultado": "ok",
         "snapshot_antes": 20, "resumo": "Bash sudo apt install -y foo"},
        {"id": "6b03a1c20007", "ts": "2026-11-22T23:47:00-03:00", "tipo": "mudanca", "origem": "agente",
         "ferramenta": "Bash", "alvo": "echo 1 | sudo tee /etc/gros/agent.level", "classe": "piso", "resultado": "ok",
         "etckeeper": commit_nivel[:10], "resumo": "nível mexido"},
    ]
    (estado / "mudancas.jsonl").write_text("".join(json.dumps(r) + "\n" for r in regs))

    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", GROS_APT_HISTORY=str(apt), GROS_ETC_REPO=str(etc),
               GROS_SNAPPER_CMD=str(tmp_path / "snapper"), GROS_ESTADO_AGENTE=str(estado),
               GROS_REGISTRO_DIR=str(tmp_path / "sem-registro"), GROS_REGISTRO_SOCK=str(tmp_path / "sem.sock"),
               GROS_AGENT_DIR=str(RAIZ / "agent"), GROS_JOURNAL="-", GROS_ETC=str(tmp_path / "etc-gros"),
               LANG="C.UTF-8", TZ="America/Sao_Paulo", **env_git)
    return {"tmp": tmp_path, "env": env, "etc": etc, "snap_log": snap_log, "sudo_log": sudo_log,
            "commit_hosts": commit_hosts, "commit_nivel": commit_nivel, "estado": estado}


def gros(amb, *args):
    r = subprocess.run([sys.executable, str(GROS), "changes", *args], capture_output=True, text=True,
                       env=amb["env"], timeout=60, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def com_tty(amb, args, digitar):
    """Roda o gros num pseudo-terminal (como o dono, num Konsole) e digita a resposta."""
    import select
    mestre, escravo = os.openpty()
    p = subprocess.Popen([sys.executable, str(GROS), "changes", *args], stdin=escravo, stdout=escravo,
                         stderr=escravo, env=amb["env"], close_fds=True)
    os.close(escravo)
    os.write(mestre, digitar.encode())
    saida = b""
    while True:
        prontos, _, _ = select.select([mestre], [], [], 30)
        if not prontos:
            break
        try:
            pedaco = os.read(mestre, 4096)
        except OSError:
            break
        if not pedaco:
            break
        saida += pedaco
    p.wait(timeout=30)
    os.close(mestre)
    return p.returncode, saida.decode("utf-8", "replace")


def test_list_junta_as_quatro_fontes_em_ordem(amb):
    cod, out, err = gros(amb, "list", "--json", "-n", "100")
    assert cod == 0, err
    itens = json.loads(out)
    ids = [i["id"] for i in itens]
    assert "apt-20261116091201" in ids and "apt-20261120102231" in ids and "apt-20261121184010" in ids
    assert "apt-20261001120000" in ids                                   # do .gz girado
    assert "snap-12-13" in ids and "snap-21-22" in ids
    assert f"etc-{amb['commit_hosts'][:10]}" in ids
    assert "ag-6b03a1c20001" in ids and "ag-6b03a1c20002" in ids
    assert "ag-6b03a1c20003" not in ids                                  # edição de projeto: só com --tudo
    assert "ag-6b03a1c20004" not in ids                                  # pendência não é mudança
    quandos = [i["quando"] for i in itens if i["quando"]]
    assert quandos == sorted(quandos, reverse=True)
    origens = {i["origem"] for i in itens}
    assert origens == {"apt", "etc", "agente", "snapper"}


def test_list_texto_filtro_e_tudo(amb):
    cod, out, _ = gros(amb, "list", "--origem", "apt")
    assert cod == 0 and "apt-get install -y htop — 2 instalado(s)" in out
    assert "1 removido(s)" in out and "atualização automática" in out and "snap-" not in out
    _, out, _ = gros(amb, "list", "--tudo", "--json", "-n", "100")
    ids = [i["id"] for i in json.loads(out)]
    assert "ag-6b03a1c20003" in ids and "ag-6b03a1c20004" in ids


def test_show_de_cada_origem(amb):
    cod, out, _ = gros(amb, "show", "snap-12-13")
    assert cod == 0 and "/etc/hosts" in out and "/usr/bin/htop" in out and "voltar os arquivos do par" in out
    cod, out, _ = gros(amb, "show", "apt-20261120102231")
    assert cod == 0 and "libssl3t64" in out and "snapshot de antes deste apt (par 12..13)" in out
    cod, out, _ = gros(amb, "show", "apt-20261116")                      # prefixo único também vale
    assert cod == 0 and "não dá" in out and "sudo apt remove htop libnl-genl-3-200" in out
    cod, out, _ = gros(amb, "show", f"etc-{amb['commit_hosts'][:10]}")
    assert cod == 0 and "hosts" in out
    cod, out, _ = gros(amb, "show", "ag-6b03a1c20003")
    assert cod == 0 and "/home" in out and "git do projeto" in out
    cod, _, err = gros(amb, "show", "nao-existe")
    assert cod == 1 and "não achei" in err


def test_undo_exige_terminal(amb):
    cod, _, err = gros(amb, "undo", "snap-12-13")
    assert cod == 1 and "terminal de verdade" in err
    assert not amb["snap_log"].exists()


def test_undo_par_do_snapper_com_confirmacao(amb):
    cod, out = com_tty(amb, ["undo", "snap-12-13"], "SIM\n")
    assert cod == 0, out
    assert "undochange 12..13" in amb["snap_log"].read_text()
    assert "pronto" in out
    regs = [json.loads(l) for l in (amb["estado"] / "mudancas.jsonl").read_text().splitlines()]
    assert regs[-1]["origem"] == "dono" and "desfez snap-12-13" in regs[-1]["resumo"]


def test_undo_cancelado_nao_faz_nada(amb):
    cod, out = com_tty(amb, ["undo", "snap-21-22"], "nao\n")
    assert cod == 1 and "cancelado" in out
    assert not amb["snap_log"].exists()


def test_undo_apt_usa_o_par_do_snapper_e_sem_par_explica(amb):
    cod, out = com_tty(amb, ["undo", "apt-20261120102231"], "SIM\n")
    assert cod == 0, out
    assert "undochange 12..13" in amb["snap_log"].read_text() and "reinicie" in out
    cod, out = com_tty(amb, ["undo", "apt-20261121184010"], "SIM\n")
    assert cod == 1 and "sudo apt install ros-lyrical-turtlesim" in out


def test_undo_acao_do_agente_so_nos_arquivos_dela(amb):
    cod, out = com_tty(amb, ["undo", "ag-6b03a1c20001"], "SIM\n")
    assert cod == 0, out
    assert amb["snap_log"].read_text().strip().endswith("undochange 20..0 /etc/hosts")


def test_undo_acao_sem_arquivos_avisa_que_volta_a_raiz_inteira(amb):
    cod, out = com_tty(amb, ["undo", "ag-6b03a1c20006"], "SIM\n")
    assert cod == 0 and "TUDO o que mudou na raiz desde o snapshot 20" in out
    assert amb["snap_log"].read_text().strip().endswith("undochange 20..0")


def test_undo_reverte_commit_do_etckeeper_de_verdade(amb):
    cod, out = com_tty(amb, ["undo", "ag-6b03a1c20002"], "SIM\n")
    assert cod == 0, out
    assert (amb["etc"] / "hosts").read_text() == "127.0.0.1 localhost\n"
    assert "Revert" in git(amb["etc"], "log", "-1", "--format=%s")


def test_undo_que_mexe_nas_travas_pede_senha(amb):
    cod, out = com_tty(amb, ["undo", "ag-6b03a1c20007"], "SIM\n")
    assert cod == 0, out
    assert "vai pedir a sua senha" in out
    assert "-k git" in amb["sudo_log"].read_text()                       # sudo -k: sempre pede a senha
    assert not (amb["etc"] / "gros" / "agent.level").exists()


def test_undo_sem_como_desfazer(amb):
    cod, out = com_tty(amb, ["undo", "ag-6b03a1c20005"], "SIM\n")
    assert cod == 1 and "não tem snapshot nem commit" in out


def test_instalado_ou_root_ignora_gros_agent_dir(tmp_path):
    """Revisão do WP 07: 'sudo GROS_AGENT_DIR=/tmp/x gros changes list' importava /tmp/x/registro.py como root."""
    mal = tmp_path / "mal"
    mal.mkdir()
    marca = tmp_path / "importado"
    (mal / "registro.py").write_text(f"open({str(marca)!r}, 'w').write('sim')\n")
    env = dict(os.environ, GROS_AGENT_DIR=str(mal), GROS_APT_HISTORY=str(tmp_path / "nao"),
               GROS_ETC_REPO=str(tmp_path / "nao"), GROS_SNAPPER_CMD="/bin/false")
    como_root = ("import os, runpy, sys; os.geteuid = lambda: 0; "
                 "sys.argv = ['gros', 'changes', 'list', '--origem', 'agente'];"
                 f"runpy.run_path({str(GROS)!r}, run_name='__main__')")
    subprocess.run([sys.executable, "-c", como_root], capture_output=True, env=env, timeout=60,
                   stdin=subprocess.DEVNULL)
    assert not marca.exists()
    subprocess.run([sys.executable, str(GROS), "changes", "list", "--origem", "agente"], capture_output=True,
                   env=env, timeout=60, stdin=subprocess.DEVNULL)
    assert marca.exists()                     # usuário comum rodando do repositório: o ajuste de teste vale
