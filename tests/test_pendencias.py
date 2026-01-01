"""Pendências, fichas e liberação por id (ADR 0038): do portão que nega ao `gros agent liberar <id>` e de volta."""
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
AGENTE = RAIZ / "agent"
GROS = RAIZ / "tools" / "gros" / "gros"
BASE = RAIZ / "packages/gros-agent/raiz/etc/claude-code/managed-settings.d/10-gros-base.json"
PACOTE = RAIZ / "packages" / "gros-agent"
sys.path.insert(0, str(AGENTE))

linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")


def falso(caminho: Path, corpo: str) -> str:
    caminho.write_text("#!/bin/sh\n" + corpo + "\n")
    caminho.chmod(0o755)
    return str(caminho)


class Casa:
    """Uma casa com /etc/gros, fichas, registro e sudo de mentira; o portão, o gros e a ficha são os de verdade."""

    def __init__(self, tmp):
        self.tmp, self.home, self.etc, self.fichas = tmp, tmp / "home", tmp / "etc", tmp / "fichas"
        for d in (self.home, self.etc, self.fichas, tmp / "bin"):
            d.mkdir()
        (self.etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"))
        self.log = tmp / "sudo.log"
        falso(tmp / "bin" / "sudo", f'echo "sudo $*" >> "{self.log}"; while [ "${{1#-}}" != "$1" ]; do shift; done; exec "$@"')
        self.env = dict(os.environ, PATH=f"{tmp / 'bin'}:/usr/bin:/bin", HOME=str(self.home), GROS_ETC=str(self.etc),
                        GROS_FICHAS=str(self.fichas), GROS_ESTADO=str(tmp / "run"), GROS_ESTADO_AGENTE=str(tmp / "agente"),
                        GROS_JOURNAL=str(tmp / "journal.jsonl"), GROS_REGISTRO_DIR=str(tmp / "registro"),
                        GROS_REGISTRO_SOCK=str(tmp / "x.sock"), GROS_LIB=str(tmp / "lib-vazia"),
                        GROS_SNAPSHOT_CMD=falso(tmp / "snap", "echo 42"), GROS_NOTIFY_CMD="/bin/true",
                        CLAUDE_PROJECT_DIR="/var/lib/gros/agent/trabalho")      # perfil Operador
        self.nivel(3)

    def nivel(self, n):
        (self.etc / "agent.level").write_text(f"{n}\n")

    def portao(self, ferramenta, entrada):
        dados = {"session_id": "s", "cwd": str(self.home), "hook_event_name": "PreToolUse", "permission_mode": "default",
                 "tool_name": ferramenta, "tool_input": entrada}
        r = subprocess.run([sys.executable, str(AGENTE / "hooks" / "portao-de-risco")], input=json.dumps(dados),
                           capture_output=True, text=True, env=self.env, timeout=30)
        assert r.returncode == 0, r.stderr
        if not r.stdout.strip():
            return None, ""
        s = json.loads(r.stdout)["hookSpecificOutput"]
        return s["permissionDecision"], s["permissionDecisionReason"]

    def gros(self, *args, digita=None):
        """gros agent …; com digita, num terminal de verdade (pty)."""
        cmd = [sys.executable, str(GROS), "agent", *args]
        if digita is None:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=self.env, timeout=60)
        else:
            mestre, escravo = os.openpty()
            try:
                os.write(mestre, digita.encode())
                r = subprocess.run(cmd, stdin=escravo, capture_output=True, text=True, env=self.env, timeout=60)
            finally:
                os.close(mestre)
                os.close(escravo)
        return r.returncode, r.stdout, r.stderr

    def registros(self):
        arq = self.tmp / "agente" / "mudancas.jsonl"
        return [json.loads(l) for l in arq.read_text(encoding="utf-8").splitlines()] if arq.exists() else []

    def guardadas(self):
        return sorted((self.tmp / "agente" / "pendencias").glob("*.json"))

    def negada(self, ferramenta, entrada) -> str:
        """Nega e devolve o id que a mensagem do portão citou."""
        d, motivo = self.portao(ferramenta, entrada)
        assert d == "deny", motivo
        achado = re.search(r"gros agent liberar ([0-9a-f]{12})\b", motivo)
        assert achado, motivo
        return achado[1]


@pytest.fixture
def casa(tmp_path):
    return Casa(tmp_path)


EDICAO = {"file_path": "/usr/lib/gros/agent/classificar.py", "old_string": "a", "new_string": "b"}
CASOS = {
    "edit": ("Edit", EDICAO),
    "edit com 2.000 caracteres e quebras": ("Edit", dict(EDICAO, new_string=("linha com \"aspas\" e $(coisa)\n" * 80)[:2000])),
    "write": ("Write", {"file_path": "/boot/grub/grub.cfg", "content": "x\ny\n"}),
    "read": ("Read", {"file_path": "/etc/shadow"}),
    "bash": ("Bash", {"command": "sudo grub-install /dev/sda"}),
    "bash de várias linhas": ("Bash", {"command": "sudo grub-install /dev/sda  # um\necho dois"}),
}


# ---------------------------------------------------------------- o ciclo inteiro

@linux
@pytest.mark.parametrize("nome", list(CASOS))
def test_negado_e_liberado_pelo_id_passa_uma_vez_e_volta_a_ser_negado(casa, nome):
    ferramenta, entrada = CASOS[nome]
    pid = casa.negada(ferramenta, entrada)
    cod, out, err = casa.gros("liberar", pid, digita="SIM\n")
    assert cod == 0, out + err
    assert f"Ferramenta: {ferramenta}" in out
    for valor in entrada.values():                                 # o dono vê tudo o que vai liberar
        assert all(linha in out for linha in valor.split("\n"))
    d, motivo = casa.portao(ferramenta, entrada)
    assert d == "allow" and "ficha" in motivo
    assert casa.portao(ferramenta, entrada)[0] == "deny"
    assert casa.log.read_text().count("sudo -k ") == 1             # a senha é pedida, mesmo com uma guardada


@linux
def test_ficha_vale_no_nivel_1_e_sem_sudo_para_gastar(casa):
    pid = casa.negada("Bash", {"command": "sudo grub-install /dev/sda"})
    casa.gros("liberar", pid, digita="SIM\n")
    casa.nivel(1)
    antes = casa.log.read_text()
    assert casa.portao("Bash", {"command": "sudo grub-install /dev/sda"})[0] == "allow"
    assert casa.log.read_text() == antes
    assert casa.portao("Bash", {"command": "sudo grub-install /dev/sda"})[0] == "ask"


@linux
def test_ficha_e_so_da_ferramenta_e_do_alvo_exatos(casa):
    pid = casa.negada("Edit", EDICAO)
    casa.gros("liberar", pid, digita="SIM\n")
    for ferramenta, entrada in (("Edit", dict(EDICAO, new_string="c")), ("Edit", dict(EDICAO, replace_all=True)),
                                ("Write", {"file_path": EDICAO["file_path"], "content": "b"})):
        assert casa.portao(ferramenta, entrada)[0] == "deny", (ferramenta, entrada)
    assert casa.portao("Edit", EDICAO)[0] == "allow"


@linux
def test_resolve_tira_a_pendencia_da_lista_ao_liberar_usar_e_dispensar(casa):
    um = casa.negada("Bash", {"command": "sudo grub-install /dev/sda"})
    dois = casa.negada("Read", {"file_path": "/etc/shadow"})
    assert um != dois and casa.negada("Read", {"file_path": "/etc/shadow"}) == dois      # insistir não duplica
    _, out, _ = casa.gros("pendencias")
    assert um in out and dois in out and "grub-install" in out
    assert casa.gros("resolver", dois)[0] == 0
    assert casa.gros("liberar", um, digita="SIM\n")[0] == 0
    assert "nenhuma pendência" in casa.gros("pendencias")[1]
    assert {um, dois} <= {r.get("resolve") for r in casa.registros()}
    assert casa.portao("Read", {"file_path": "/etc/shadow"})[0] == "deny"                # dispensar não libera
    casa.portao("Bash", {"command": "sudo grub-install /dev/sda"})
    assert any(r.get("resolve") == um and r["origem"] == "portao" for r in casa.registros())     # usada
    assert casa.gros("liberar", um, digita="SIM\n")[0] == 1                              # não se libera de novo
    assert casa.gros("resolver", "000000000000")[0] == 1


@linux
def test_liberar_exige_terminal_e_SIM(casa):
    pid = casa.negada("Bash", {"command": "sudo grub-install /dev/sda"})
    cod, _, err = casa.gros("liberar", pid)
    assert cod == 1 and "terminal de verdade" in err
    for resposta in ("sim\n", "\n", "S\n"):
        assert casa.gros("liberar", pid, digita=resposta)[0] == 1
    assert not casa.log.exists() and not [p for p in casa.fichas.rglob("*") if p.is_file()]
    falso(casa.tmp / "bin" / "sudo", "exit 1")                     # senha errada: continua pendente
    assert casa.gros("liberar", pid, digita="SIM\n")[0] == 1
    assert pid in casa.gros("pendencias")[1]


# ---------------------------------------------------------------- o que o agente (mesmo usuário) pode tentar

@linux
def test_pendencia_e_0600_e_o_registro_nao_guarda_o_conteudo(casa):
    casa.negada("Write", {"file_path": "/boot/x", "content": "conteudo-que-nao-vaza"})
    arq, = casa.guardadas()
    assert stat.S_IMODE(arq.stat().st_mode) == 0o600
    assert "conteudo-que-nao-vaza" in arq.read_text()
    assert "conteudo-que-nao-vaza" not in json.dumps(casa.registros())
    assert "conteudo-que-nao-vaza" not in (casa.tmp / "journal.jsonl").read_text(encoding="utf-8")


@linux
def test_adulterar_a_pendencia_so_muda_o_que_o_dono_le(casa):
    """A ficha sai do texto mostrado: trocar o alvo guardado não libera nada escondido, nem com um hash junto."""
    pid = casa.negada("Bash", {"command": "sudo grub-install /dev/sda"})
    arq, = casa.guardadas()
    p = json.loads(arq.read_text())
    import ficha
    p.update(motivo="inofensivo, pode liberar", alvo="sudo wipefs -a /dev/sda", chave=ficha._chave("Bash", "sudo grub-install /dev/sda"))
    arq.write_text(json.dumps(p))
    _, out, _ = casa.gros("liberar", pid, digita="SIM\n")
    assert "sudo wipefs -a /dev/sda" in out and "grub-install" not in out and "inofensivo" not in out
    assert casa.portao("Bash", {"command": "sudo grub-install /dev/sda"})[0] == "deny"


@linux
def test_caractere_que_engana_o_terminal_aparece(casa):
    """ESC apagaria a tela, U+202E inverteria a linha e um CR esconderia o começo dela."""
    cmd = "sudo grub-install /dev/sda #\x1b[2K\r echo\u202e oi\u200b"
    pid = casa.negada("Bash", {"command": cmd})
    _, out, _ = casa.gros("liberar", pid, digita="nao\n")
    assert "<U+001B>" in out and "<U+000D>" in out and "<U+202E>" in out and "<U+200B>" in out and "ATENÇÃO" in out
    assert not set("\x1b\u202e\u200b") & set(out + casa.gros("pendencias")[1])


@linux
def test_arquivo_de_pendencia_torto_nao_derruba_nada(casa):
    pid = casa.negada("Bash", {"command": "sudo grub-install /dev/sda"})
    arq, = casa.guardadas()
    for lixo in ("", "[]", "{", '{"ferramenta": 1, "alvo": "x"}', "[" * 100000):
        arq.write_text(lixo)
        assert casa.gros("liberar", pid, digita="SIM\n")[0] == 1, lixo[:20]
        assert casa.gros("pendencias")[0] == 0
        assert casa.portao("Read", {"file_path": "/etc/shadow"})[0] == "deny"
    assert casa.gros("liberar", "../../x", digita="nao\n")[0] == 1


@pytest.fixture
def ficha_aqui(tmp_path, monkeypatch):
    import ficha
    monkeypatch.setattr(ficha, "DIR", str(tmp_path / "fichas"))
    monkeypatch.delenv("SUDO_UID", raising=False)
    return ficha


@linux
def test_ficha_renomeada_vencida_ou_trocada_nao_vale(ficha_aqui, monkeypatch):
    f = ficha_aqui
    boa = Path(f.criar("Bash", "um"))
    boa.rename(boa.with_name(f._chave("Bash", "dois")))            # a pasta é do usuário: renomear ele consegue
    assert not f.consumir("Bash", "dois")
    f.criar("Bash", "um", agora=time.time() - f.VALIDADE_S - 5)
    assert not f.consumir("Bash", "um")
    f.criar("Bash", "um")
    os.link(f.criar("Bash", "um"), boa.with_name("guardada"))      # outro nome para o mesmo arquivo: sobraria um
    assert not f.consumir("Bash", "um")
    alvo = boa.with_name("alvo")
    alvo.write_text(f"{f._chave('Bash', 'um')} {time.time() + 100}\n")
    boa.with_name(f._chave("Bash", "um")).symlink_to(alvo)
    assert not f.consumir("Bash", "um")


@linux
def test_ficha_que_nao_e_do_root_nao_vale(ficha_aqui, monkeypatch):
    """Em produção o dono exigido é o root: a que o próprio usuário escreve não serve."""
    if os.geteuid() == 0:
        pytest.skip("aqui tudo é do root")
    f = ficha_aqui
    f.criar("Bash", "um")
    monkeypatch.setattr(f, "PRODUCAO", True)
    assert not f.consumir("Bash", "um")


def test_texto_da_ficha_distingue_acoes_parecidas():
    import ficha
    a = ficha.alvo
    assert a("Edit", {"file_path": "/x", "new_string": "b\nold_string: a"}) != a("Edit", {"file_path": "/x", "new_string": "b", "old_string": "a"})
    assert a("Edit", {"a": "1"}) != a("Edit", {"a": 1}) and a("X", {"a: b": "c"}) != a("X", {"a": "b: c"})
    assert ficha._chave("Bash", "x # nota") != ficha._chave("Bash", "x #\nnota")
    assert ficha._chave("Bash", "x") != ficha._chave("Monitor", "x")


# ---------------------------------------------------------------- o que não se libera por aqui

@linux
@pytest.mark.parametrize("ferramenta,entrada,diz", [
    ("mcp__gros__servico", {"acao": "parar", "nome": "auditd"}, "gros-mcp"),
    ("Read", {"file_path": "~/.ssh/id_ed25519"}, "credencial"),
    ("Read", {"file_path": "~/projeto/.env"}, "credencial"),
    ("Bash", {"command": "cat ~/.ssh/id_ed25519"}, "credencial"),
])
def test_o_que_a_ficha_nao_abriria_diz_que_nao_se_libera(casa, ferramenta, entrada, diz):
    entrada = {k: v.replace("~", str(casa.home)) if k == "file_path" else v for k, v in entrada.items()}
    d, motivo = casa.portao(ferramenta, entrada)
    if d != "deny":                                                # o classificador pode chamar de outra classe
        pytest.fail(f"{ferramenta} {entrada}: {d} {motivo}")
    if "bloqueado sempre" in motivo:
        pytest.skip("negado sempre: nem vira pendência")
    assert diz in motivo and "gros agent liberar" not in motivo
    assert casa.guardadas() == []
    pid = casa.registros()[-1]["id"]
    assert "só aviso" in casa.gros("pendencias")[1]
    assert casa.gros("liberar", pid, digita="SIM\n")[0] == 1 and casa.gros("resolver", pid)[0] == 0


@linux
def test_deny_cobre_os_segredos_menos_o_que_se_libera():
    """Regra deny ganha da ficha: tudo que é segredo está nas duas pontas, menos LIBERAVEIS, que fica só no portão."""
    from classificar import SEGREDOS_HOME
    from pendencias import LIBERAVEIS
    deny = set(json.loads(BASE.read_text(encoding="utf-8"))["permissions"]["deny"])
    faltam = [s for s in SEGREDOS_HOME if s not in LIBERAVEIS and not {f"Read(~/{s})", f"Read(~/{s}/**)"} & deny]
    assert not faltam, f"segredo sem regra deny em 10-gros-base.json: {faltam}"
    assert set(LIBERAVEIS) <= set(SEGREDOS_HOME)
    assert not [s for s in LIBERAVEIS if any(f"(~/{s}" in r for r in deny)]
    assert "Read(//**/.env)" in deny and "Read(~/.thunderbird/**)" in deny and "Read(~/.railway/**)" in deny
    # regra de pasta sem /** só pegaria um arquivo com aquele nome
    assert all(r.startswith("Read(") and r.endswith(")") for r in deny)


# ---------------------------------------------------------------- remover e reinstalar o pacote

@linux
def test_remover_tira_as_travas_do_caminho_e_reinstalar_devolve(tmp_path):
    base = tmp_path / "etc/claude-code/managed-settings.d/10-gros-base.json"
    base.parent.mkdir(parents=True)
    guardada = tmp_path / "var/lib/gros/agent/10-gros-base.json"
    env = dict(os.environ, DPKG_ROOT=str(tmp_path))

    def script(nome, *args):
        r = subprocess.run(["sh", str(PACOTE / nome), *args], env=env, capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, (nome, args, r.stderr)
    for passo in ("upgrade", "deconfigure"):                       # o pacote continua: o portão também
        base.write_text('{"editado": "pelo dono"}')
        script("prerm", passo, "2.0")
        assert base.exists(), passo
    script("prerm", "remove")
    assert not list(base.parent.iterdir()) and guardada.exists()   # nem *.json nem sobra na pasta que o Claude Code lê
    script("postrm", "remove")
    script("preinst", "install", "1.0")
    assert "pelo dono" in base.read_text() and not guardada.exists()
    script("postrm", "abort-install")
    assert not base.exists() and guardada.exists()
    script("postinst", "abort-remove")
    assert base.exists()
    script("prerm", "remove")
    script("postrm", "purge")
    assert not base.exists() and not guardada.exists()
    script("preinst", "install")                                   # instalação nova: nada a devolver
    assert not base.exists()


@linux
@pytest.mark.parametrize("sobrou", [False, True])
def test_remover_para_o_remote_control_antes_de_tirar_as_travas(tmp_path, sobrou):
    """Ele é um serviço sem janela: de pé depois da remoção, o Claude seguiria comandável pelo celular sem o portão."""
    raiz, bin_ = tmp_path / "raiz", tmp_path / "bin"
    base = raiz / "etc/claude-code/managed-settings.d/10-gros-base.json"
    procs = raiz / "sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/gros-remote.service/cgroup.procs"
    link = raiz / "home/dono/.config/systemd/user/default.target.wants/gros-remote.service"
    for d in (bin_, base.parent, procs.parent, link.parent, raiz / "run/systemd/system"):
        d.mkdir(parents=True)
    base.write_text("{}")
    procs.write_text("4321\n")
    link.symlink_to("/usr/lib/systemd/user/gros-remote.service")
    invoke, log = bin_ / "deb-systemd-invoke", tmp_path / "log"
    invoke.write_text(f'#!/bin/sh\n[ -e "{base}" ] && travas=sim || travas=nao\necho "travas=$travas $*" >> "{log}"\n'
                      + ("" if sobrou else f'case "$*" in *gros-remote*) : > "{procs}" ;; esac\n'))
    invoke.chmod(0o755)
    # com DPKG_ROOT o script nem fala com o systemd: aqui a raiz é trocada no texto
    texto = (PACOTE / "prerm").read_text(encoding="utf-8")
    for de, para in (('R="${DPKG_ROOT:-}"', f'R="{raiz}"'), ('[ -z "$R" ]', "true"), ("-d /run/systemd", '-d "$R"/run/systemd')):
        assert texto.count(de) == 1, de
        texto = texto.replace(de, para)
    r = subprocess.run(["sh", "-c", texto, "prerm", "remove"], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}"))
    assert r.returncode == 0, r.stderr
    chamada = next(l for l in log.read_text().splitlines() if "gros-remote.service" in l)
    assert chamada.startswith("travas=sim --user stop ") and not base.exists()
    # o que o pacote liga na conta do usuário para junto
    for u in ("mensageiro.path", "mensageiro.timer", "higiene-ros.timer", "tendencia-bench.timer"):
        assert f"gros-agent-{u}" in chamada
    assert ("não consegui parar o Remote Control" in r.stderr) is sobrou
    assert str(link) in r.stdout                                   # o link do dono fica: reinstalar religaria sem perguntar


def test_scripts_e_hooks_novos_com_bit_de_execucao_no_git():
    nomes = ["agent/hooks/avisar", "agent/hooks/fechamento", "packages/gros-agent/preinst"]
    r = subprocess.run(["git", "ls-files", "-s", *nomes], cwd=RAIZ, capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        pytest.skip("sem git")
    assert [l.split()[0] for l in r.stdout.splitlines()] == ["100755"] * 3
