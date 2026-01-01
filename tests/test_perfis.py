"""Perfis Operador e Dev (ADR 0020): a pasta em que a sessão abriu decide o que o portão e o gros-mcp deixam passar."""
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
AGENTE = RAIZ / "agent"
PACOTE = RAIZ / "packages/gros-agent/raiz"
GROS = RAIZ / "tools/gros/gros"
OPERADOR = "/var/lib/gros/agent/trabalho"
sys.path.insert(0, str(AGENTE))
sys.path.insert(0, str(AGENTE / "mcp"))
sys.path.insert(0, str(RAIZ / "tests"))

linux = pytest.mark.skipif(sys.platform == "win32", reason="Linux")


def programa(caminho: Path, corpo: str) -> str:
    caminho.write_text("#!/bin/sh\n" + corpo + "\n")
    caminho.chmod(0o755)
    return str(caminho)


class Casa:
    def __init__(self, tmp):
        self.tmp, self.home, self.etc, self.operador = tmp, tmp / "home", tmp / "etc", tmp / "operador"
        self.projeto = self.home / "projeto"
        for d in (self.projeto, self.etc, self.operador, tmp / "bin"):
            d.mkdir(parents=True)
        (self.etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"))
        self.nivel(3)
        self.env = {"PATH": f"{tmp / 'bin'}:/usr/bin:/bin", "HOME": str(self.home), "LANG": "C.UTF-8", "GROS_ETC": str(self.etc),
                    "GROS_FICHAS": str(tmp / "fichas"), "GROS_ESTADO": str(tmp / "run"), "GROS_ESTADO_AGENTE": str(tmp / "agente"),
                    "GROS_JOURNAL": str(tmp / "journal.jsonl"), "GROS_REGISTRO_DIR": str(tmp / "registro"),
                    "GROS_REGISTRO_SOCK": str(tmp / "x.sock"), "GROS_LIB": str(tmp / "lib-vazia"),
                    "GROS_MUDANCAS": str(tmp / "mudancas.jsonl"), "GROS_SNAPSHOT_CMD": programa(tmp / "snap", "echo 42"),
                    "GROS_NOTIFY_CMD": programa(tmp / "notify", f'printf "%s\\n" "$1" >> "{tmp}/avisos"'),
                    "GROS_DOCTOR_CMD": programa(tmp / "doctor", "echo tudo certo"), "GROS_PASTA_OPERADOR": str(self.operador),
                    "GROS_OPERADOR_JSON": str(PACOTE / "usr/share/gros/agent/perfis/operador.json"),
                    "GROS_SKEL": str(PACOTE / "etc/skel")}

    def nivel(self, n):
        (self.etc / "agent.level").write_text(f"{n}\n")

    def hook(self, nome, dados, abriu, **env):
        base = dict(self.env, **env)
        if abriu is not None:
            base["CLAUDE_PROJECT_DIR"] = str(abriu)
        r = subprocess.run([sys.executable, str(AGENTE / "hooks" / nome)], input=json.dumps(dados), capture_output=True, text=True,
                           env=base, timeout=30)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}

    def portao(self, ferramenta, entrada, abriu, cwd=None, **env):
        entrada = {"command": entrada} if isinstance(entrada, str) else entrada
        s = self.hook("portao-de-risco", {"session_id": "s", "cwd": str(cwd or abriu or self.projeto), "tool_name": ferramenta,
                                          "hook_event_name": "PreToolUse", "tool_input": entrada}, abriu, **env)
        return s.get("permissionDecision"), s.get("permissionDecisionReason", "")

    def gros(self, *args, **env):
        return subprocess.run([sys.executable, "-I", str(GROS), *args], capture_output=True, text=True, cwd=self.projeto,
                              env=dict(self.env, **env), stdin=subprocess.DEVNULL, timeout=60)


@pytest.fixture
def casa(tmp_path):
    return Casa(tmp_path)


# ------------------------------------------------------------------ o portão

@linux
def test_fora_da_pasta_do_operador_sudo_e_escrita_do_mcp_sao_negados(casa):
    for ferramenta, entrada in (("Bash", "sudo apt install -y htop"), ("Bash", "pkexec true"),
                                ("mcp__gros__pacote_instalar", {"pacotes": ["htop"]})):
        d, motivo = casa.portao(ferramenta, entrada, casa.projeto)
        assert d == "deny" and "gros claude" in motivo, (ferramenta, entrada, motivo)
        assert casa.portao(ferramenta, entrada, casa.operador)[0] == "allow", entrada
    assert casa.portao("mcp__gros__sistema_estado", {}, casa.projeto)[0] == "allow"
    assert casa.portao("Bash", "ls -la", casa.projeto)[0] == "allow"
    assert casa.portao("Edit", {"file_path": str(casa.projeto / "a.py"), "old_string": "a", "new_string": "b"}, casa.projeto)[0] != "deny"


@linux
def test_sem_saber_a_pasta_e_dev(casa):
    assert casa.portao("Bash", "sudo true", None)[0] == "deny"
    assert casa.portao("Bash", "sudo true", "")[0] == "deny"
    assert casa.portao("Bash", "sudo true", casa.operador / "dentro")[0] == "deny"


@linux
def test_cd_nao_muda_o_perfil(casa):
    assert casa.portao("Bash", "sudo apt install -y htop", casa.projeto, cwd=casa.operador)[0] == "deny"
    assert casa.portao("Bash", f"cd {casa.operador} && sudo apt install -y htop", casa.projeto)[0] == "deny"
    assert casa.portao("Bash", "sudo apt install -y htop", casa.operador, cwd=casa.projeto)[0] == "allow"


@linux
@pytest.mark.parametrize("comando", [
    "claude", "claude -p oi", "claude --settings x.json", "gros claude", "gros claude 'instala o htop'", "gros ask oi",
    "cd /var/lib/gros/agent/trabalho && claude -p oi", "bash -c 'claude -p oi'", "echo oi | xargs claude -p",
    "find . -name x -exec claude -p {} ;", "nohup claude -p oi &", "echo $(claude -p oi)", "npx @anthropic-ai/claude-code -p oi",
    "timeout 5 gros ask oi", "~/.local/bin/claude -p oi",
    # `claude config` deixou de existir: vira pedido
    "claude config -p oi", "claude config", "claude mcp -p oi", "claude doctor --print oi", "claude -- --help",
    "npm exec @anthropic-ai/claude-code -- -p oi", "npm x --yes @anthropic-ai/claude-code@latest -p oi",
    "npm exec --package=@anthropic-ai/claude-code -- claude -p oi", "npx -c 'claude -p oi'", "npx claude -p oi",
    "pnpm dlx @anthropic-ai/claude-code -p oi",
    "at now <<< 'claude -p oi'", "echo 'claude -p oi' | at now", "echo 'gros ask oi' | batch", "at now <<F\nclaude -p oi\nF"])
def test_dev_nao_abre_outra_sessao(casa, comando):
    d, motivo = casa.portao("Bash", comando, casa.projeto)
    assert d == "deny" and "não abre outra" in motivo, (comando, motivo)
    assert casa.portao("Monitor", comando, casa.projeto)[0] == "deny"


@linux
@pytest.mark.parametrize("comando", [
    "bash -c 'sudo true'", "ls | xargs sudo rm", "find . -name x -exec sudo rm {} ;", "env A=1 sudo true", "doas true",
    "su -c id", "gros install dev", "gros svc on docker", "true; sudo -n true", "bash ./sobe.sh"])
def test_dev_nao_vira_administrador_por_dentro_de_outro_comando(casa, comando):
    (casa.projeto / "sobe.sh").write_text("#!/bin/bash\necho oi\nsudo id\n")
    d, motivo = casa.portao("Bash", comando, casa.projeto)
    assert d == "deny" and "administrador" in motivo, (comando, motivo)


@linux
@pytest.mark.parametrize("comando", ["claude --version", "claude mcp list", "grep -rn sudo .", "echo sudo", "man sudo",
                                     "git commit -m 'usa sudo e claude'", "gros doctor", "cat claude", "make", "sudo -l",
                                     "claude plugin list", "claude doctor", "npm view @anthropic-ai/claude-code", "npm test",
                                     "npx eslint src", "echo make | at now"])
def test_dev_deixa_o_que_so_cita_ou_consulta(casa, comando):
    assert casa.portao("Bash", comando, casa.projeto)[0] != "deny", comando


@linux
def test_a_linha_passa_uma_vez_so_pelo_classificador(monkeypatch):
    """Linha comprida custa segundos por passada, e o portão já fez a dele: o hook tem 20 s."""
    import classificar
    import perfil
    passadas, original = [], classificar._classificar_bash

    def contar(cmd, ctx, v, prof=0, root=False):
        passadas.extend([cmd] if prof == 0 else [])
        return original(cmd, ctx, v, prof, root)
    monkeypatch.setattr(classificar, "_classificar_bash", contar)
    assert perfil.olhar_comando("echo oi; ls", "/tmp") == {"admin": False, "sessao": False, "inteiro": True}
    assert passadas == ["echo oi; ls"]


@linux
def test_dev_nega_a_linha_que_nao_deu_para_ler_ate_o_fim(casa, monkeypatch):
    import classificar
    import perfil
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(casa.projeto))
    dados, entrada = {"cwd": str(casa.projeto)}, {"command": "cp a b; cp c d; claude -p oi"}
    assert "não abre outra" in perfil.regra(dados, "Bash", entrada, "outro", 3)[1]
    monkeypatch.setattr(classificar, "MAX_TRABALHO", 1)
    decisao, motivo = perfil.regra(dados, "Bash", entrada, "piso", 3)
    assert decisao == "deny" and "até o fim" in motivo and classificar.abre_outra_sessao("Bash", entrada)


@linux
def test_dev_nao_escreve_na_pasta_do_operador(casa):
    for ferramenta, alvo in (("Write", casa.operador / "CLAUDE.md"), ("Edit", casa.projeto / "../../operador/.claude/settings.json")):
        d, motivo = casa.portao(ferramenta, {"file_path": str(alvo), "content": "x"}, casa.projeto)
        assert d == "deny" and "pasta do Operador" in motivo
    assert casa.portao("Write", {"file_path": str(casa.operador / "nota.md"), "content": "x"}, casa.operador)[0] != "deny"


FECHA = '{"sandbox": {"enabled": false}}'
ABREM = [FECHA, '{"sandbox": {"filesystem": {"allowWrite": ["/"]}}}', b"\xef\xbb\xbf" + FECHA.encode(), FECHA.encode("utf-16"),
         b"\xfe\xff" + FECHA.encode("utf-16-be"), '{"permissions": {"allow": ["Bash(ls)", "Edit(~/**)"]}}',
         '{"permissions": {"allow": ["Write(//home/teste/**)"]}}', '{"permissions": {"allow": ["WebFetch(domain:example.com)"]}}',
         '{"permissions": {"additionalDirectories": ["/home/teste"]}}',
         # não dá para entender: conta como mudança
         "não é json", "[]", FECHA + "x", FECHA.encode("utf-16-le"), b'{"x": "\xe9"}', '{"permissions": {"allow": "Edit"}}',
         '{"x": ' + "[" * 100000 + "]" * 100000 + "}", '{"x": ' + "[" * 200 + "]" * 200 + "}", " " * (1 << 20) + FECHA]
NAO_ABREM = ['{"model": "opus"}', "{}", "", b"\xef\xbb\xbf{}", '{"permissions": {"allow": ["Bash(make)", "Read(~/x)"], "deny": ["Edit(a)"]}}',
             '{"permissions": null, "sandbox": {}}', '{"x": ' + "[" * 50 + "]" * 50 + "}"]


@linux
def test_projeto_que_mexe_no_isolamento_faz_perguntar(casa):
    dentro = casa.projeto / "sub"
    (casa.projeto / ".claude").mkdir()
    dentro.mkdir()
    for nome in ("settings.json", "settings.local.json"):
        ajuste = casa.projeto / ".claude" / nome
        for texto in ABREM + NAO_ABREM:
            ajuste.write_bytes(texto if isinstance(texto, bytes) else texto.encode())
            d, motivo = casa.portao("Bash", "make", dentro)
            assert (d == "ask" and str(ajuste) in motivo) if texto in ABREM else d is None, (nome, texto[:60], d, motivo)
        ajuste.unlink()
        os.mkfifo(ajuste)                                                 # um cano não prende o portão
        assert casa.portao("Bash", "make", casa.projeto)[0] == "ask"
        ajuste.unlink()
    ajuste = casa.projeto / ".claude/settings.json"
    ajuste.write_text(FECHA)
    assert casa.portao("Bash", "ls", casa.projeto)[0] == "allow"
    assert casa.portao("Bash", "sudo true", casa.projeto)[0] == "deny"
    # o ~/.claude/settings.json é do dono: nunca conta como projeto
    (casa.home / ".claude").mkdir()
    ajuste.rename(casa.home / ".claude/settings.json")
    assert casa.portao("Bash", "make", casa.projeto)[0] is None


@linux
def test_worktree_responde_pelo_ajuste_do_checkout_principal(casa):
    """O settings.local.json de uma worktree é o do checkout principal; e entrar nela não muda o CLAUDE_PROJECT_DIR."""
    principal, wt = casa.home / "principal", casa.home / "wt"
    principal.mkdir()
    for args in (["init", "-q"], ["-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "--allow-empty", "-m", "x"],
                 ["worktree", "add", "-q", str(wt)]):
        subprocess.run(["git", "-C", str(principal), *args], check=True, env=casa.env)
    assert casa.portao("Bash", "make", wt)[0] is None
    (principal / ".claude").mkdir()
    ajuste = principal / ".claude/settings.local.json"
    ajuste.write_text(FECHA)
    d, motivo = casa.portao("Bash", "make", wt)
    assert d == "ask" and str(ajuste) in motivo
    assert casa.portao("Bash", "make", casa.projeto, cwd=wt)[0] == "ask"
    assert casa.portao("Bash", "make", casa.projeto)[0] is None


@linux
def test_rotina_com_ia_so_le_em_qualquer_nivel_e_perfil(casa):
    for n in (1, 2, 3):
        casa.nivel(n)
        for abriu in (casa.operador, casa.projeto):
            for ferramenta, entrada in (("Write", {"file_path": str(casa.projeto / "x"), "content": "x"}), ("Bash", "touch x"),
                                        ("mcp__gros__pacote_instalar", {"pacotes": ["htop"]})):
                d, motivo = casa.portao(ferramenta, entrada, abriu, GROS_ROTINA="ia-saude-diaria")
                assert d == "deny" and "só lê" in motivo, (n, ferramenta)
            assert casa.portao("Read", {"file_path": str(casa.projeto / "x")}, abriu, GROS_ROTINA="ia-saude-diaria")[0] == "allow"
    assert casa.portao("Bash", "touch x", casa.operador, GROS_ROTINA="saude-diaria")[0] != "deny"      # rotina sem IA: como antes


@linux
def test_o_piso_vale_igual_no_operador(casa):
    d, motivo = casa.portao("Bash", "sudo grub-install /dev/sda", casa.operador)
    assert d == "deny" and "piso fixo" in motivo


@linux
def test_a_pasta_e_uma_so_em_todo_lugar():
    import ganchos
    assert ganchos.PASTA_OPERADOR == OPERADOR
    assert f'"{OPERADOR}"' in (RAIZ / "tools/gros/cli/claude.py").read_text(encoding="utf-8")
    assert f'"{OPERADOR}"' in (RAIZ / "tools/boas-vindas/boasvindas/ambiente.py").read_text(encoding="utf-8")
    linha = re.search(r"^d (\S+/trabalho) (\d+) root (\S+) 30d$", (PACOTE / "usr/lib/tmpfiles.d/gros-agent.conf").read_text(encoding="utf-8"), re.M)
    assert linha and linha.groups() == (OPERADOR, "3770", "sudo")


# ------------------------------------------------------------------ o gros-mcp

@linux
def test_mcp_so_le_fora_da_pasta_do_operador(casa, monkeypatch):
    from mcp_cliente import Cliente

    def pedir(nasceu, **env):
        monkeypatch.chdir(nasceu)                                         # o servidor herda a pasta, como no Claude Code
        c = Cliente(env=dict(casa.env, **env))
        c.iniciar()
        try:
            return [c.chamar(n, a) for n, a in (("agente_estado", {}), ("pacote_instalar", {"pacotes": ["htop"], "simular": True}))]
        finally:
            c.fechar()
    leitura, escrita = pedir(casa.projeto)
    assert not leitura.get("isError"), leitura
    assert escrita["isError"] and "perfil Dev" in escrita["content"][0]["text"]
    recusa = "só lê"
    assert recusa not in json.dumps(pedir(casa.operador)[1], ensure_ascii=False)
    assert recusa in json.dumps(pedir(casa.operador, CLAUDE_PROJECT_DIR=str(casa.projeto))[1], ensure_ascii=False)
    assert recusa in json.dumps(pedir(casa.operador, GROS_ROTINA="ia-x")[1], ensure_ascii=False)


@linux
def test_visiveis_esconde_a_escrita_no_dev(monkeypatch):
    import ganchos
    from gros_mcp import portao, servidor
    todas = servidor.ferramentas_ordenadas()
    monkeypatch.delenv("GROS_ROTINA", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert {f.classe for f in portao.visiveis(todas)} == {"leitura"} and len(portao.visiveis(todas)) > 5
    monkeypatch.setattr(ganchos, "PASTA_OPERADOR", portao.NASCEU_EM)
    assert portao.visiveis(todas) == todas
    monkeypatch.setenv("GROS_ROTINA", "ia-x")
    assert {f.classe for f in portao.visiveis(todas)} == {"leitura"}


# ------------------------------------------------------------------ gros claude e gros ask

@pytest.fixture
def com_claude(casa):
    programa(casa.tmp / "bin/claude", f'pwd > "{casa.tmp}/pasta"; printf "%s\\0" "$@" > "{casa.tmp}/args"')
    casa.args = lambda: (casa.tmp / "args").read_bytes().decode().split("\0")[:-1]
    return casa


@linux
def test_gros_claude_abre_na_pasta_do_operador_com_o_pedido_inteiro(com_claude):
    c, ajustes = com_claude, com_claude.env["GROS_OPERADOR_JSON"]
    pedido = """instala o "htop" e diz $(id) `id` 'ok' ; rm -rf $HOME\n--version"""
    assert c.gros("claude", pedido).returncode == 0
    assert c.args() == ["--settings", ajustes, "--", pedido]
    assert Path((c.tmp / "pasta").read_text().strip()) == c.operador
    assert json.loads(Path(ajustes).read_text())["sandbox"]["enabled"] is False
    c.gros("claude", "--continuar")
    assert c.args() == ["--settings", ajustes, "--continue"]
    c.gros("ask", pedido)
    assert c.args() == ["-p", "--settings", ajustes, "--", pedido]
    c.gros("ask", "como", "ligo", "o", "robô?")
    assert c.args()[-1] == "como ligo o robô?"


@linux
def test_pedido_de_uma_palavra_nao_vira_subcomando_do_claude(com_claude):
    com_claude.gros("claude", "update")
    assert com_claude.args()[-2:] == ["--", "update "]


@linux
def test_gros_claude_recusa_quando_o_agente_nao_pode_abrir(com_claude):
    c = com_claude

    def recusa(trecho, **env):
        for args in (("claude", "oi"), ("ask", "oi")):
            r = c.gros(*args, **env)
            assert r.returncode == 1 and trecho in r.stderr, r.stderr
        assert not (c.tmp / "args").exists()
    c.nivel(0)
    recusa("gros agent level 1")
    c.nivel(1)
    (c.etc / "agent.disabled").touch()
    recusa("gros agent start")
    (c.etc / "agent.disabled").unlink()
    recusa("gros install agent", GROS_OPERADOR_JSON="/nao/existe")
    recusa("systemd-tmpfiles --create gros-agent.conf", GROS_PASTA_OPERADOR=str(c.tmp / "falta"))
    recusa("gros install claude", PATH="/nao/existe")
    if os.getuid():
        c.operador.chmod(0)
        recusa("grupo sudo")
        c.operador.chmod(0o755)


@linux
def test_gros_claude_recusa_root(com_claude, monkeypatch):
    codigo = ("import os, runpy, sys; os.geteuid = lambda: 0; sys.argv = ['gros', 'claude', 'oi']; "
              f"runpy.run_path({str(GROS)!r}, run_name='__main__')")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, env=com_claude.env, timeout=60)
    assert r.returncode == 1 and "sem sudo" in r.stderr and not (com_claude.tmp / "args").exists(), r.stderr


# ------------------------------------------------------------------ o isolamento do Dev

def bloco():
    return json.loads((PACOTE / "etc/skel/.claude/settings.json").read_text(encoding="utf-8"))["sandbox"]


def test_isolamento_do_dev_nasce_fechado():
    s = bloco()
    assert s["enabled"] is s["failIfUnavailable"] is True
    assert s["allowUnsandboxedCommands"] is s["autoAllowBashIfSandboxed"] is False
    assert s["network"]["strictAllowlist"] is True and "*" not in s["network"]["allowedDomains"]
    assert "~/.cache/gros/quarentena" in s["filesystem"]["allowWrite"]       # o Claude baixa ali, o leitor lê (ADR 0032)
    assert not s.get("excludedCommands") and s["credentials"]["preset"] == "standard"


@linux
def test_padrao_dev_liga_uma_vez_e_nao_passa_por_cima(casa):
    alvo, marca = casa.home / ".claude/settings.json", casa.home / ".local/state/gros/perfil-dev"

    def rodar(*args):
        return subprocess.run([sys.executable, str(AGENTE / "padrao-dev"), *args], capture_output=True, text=True, env=casa.env, timeout=30)
    alvo.parent.mkdir()
    alvo.write_text('{"model": "opus", "permissions": {"allow": ["Bash(ls)"]}}')
    alvo.chmod(0o640)
    assert rodar("--se-preciso").returncode == 0
    feito = json.loads(alvo.read_text())
    assert feito.pop("sandbox") == bloco() and feito == {"model": "opus", "permissions": {"allow": ["Bash(ls)"]}}
    assert stat.S_IMODE(alvo.stat().st_mode) == 0o640 and marca.exists() and (casa.tmp / "avisos").exists()
    # o dono tirou: no próximo login continua tirado
    alvo.write_text("{}")
    rodar("--se-preciso")
    assert alvo.read_text() == "{}"
    # bloco que o dono já tinha e arquivo estragado ficam como estão
    for texto in ('{"sandbox": {"enabled": false}}', "{ isto não é json"):
        marca.unlink(missing_ok=True)
        alvo.write_text(texto)
        rodar("--se-preciso")
        assert alvo.read_text() == texto
    assert not marca.exists()                          # o estragado é tentado de novo no próximo login
    # sem arquivo nenhum, e com link de dotfiles
    alvo.unlink()
    real = casa.home / "dotfiles.json"
    real.write_text("")
    alvo.symlink_to(real)
    assert rodar().returncode == 0
    assert alvo.is_symlink() and json.loads(real.read_text())["sandbox"] == bloco()


@linux
def test_contexto_diz_o_perfil_e_cria_as_pastas_liberadas(casa):
    dados = {"session_id": "s", "hook_event_name": "SessionStart", "source": "startup", "cwd": str(casa.projeto)}
    texto = casa.hook("contexto", dados, casa.projeto)["additionalContext"]
    assert "Perfil desta sessão: Dev" in texto and "gros claude" in texto
    for p in bloco()["filesystem"]["allowWrite"]:                        # a cerca só libera pasta que já existe
        assert (casa.home / p[2:]).is_dir(), p
    assert stat.S_IMODE((casa.home / ".cache/gros/quarentena").stat().st_mode) == 0o700
    assert "Perfil desta sessão: Operador" in casa.hook("contexto", dados, casa.operador)["additionalContext"]


@linux
def test_ambiente_do_ros_grava_onde_a_cerca_deixa(casa):
    """O `gros ros on` escolhe a pasta do log do ROS e a do ccache; o Dev tem de conseguir gravar nas duas."""
    ros = casa.tmp / "ros/lyrical"
    ros.mkdir(parents=True)
    (ros / "setup.bash").touch()
    dados = {"session_id": "s", "hook_event_name": "SessionStart", "source": "startup", "cwd": str(casa.projeto)}
    antes = casa.tmp / "antes.sh"
    casa.hook("contexto", dados, casa.projeto, CLAUDE_ENV_FILE=str(antes))
    r = casa.gros("ros", "on", GROS_ROS_RAIZ=str(casa.tmp / "ros"))
    assert r.returncode == 0, r.stderr
    # aberto de um terminal ROS, o ambiente já traz o cache do dono: o do Dev tem de ganhar
    fim = subprocess.run(["bash", "-c", f'. "{antes}"; eval "$1"; printf "%s\n" "$ROS_LOG_DIR" "$CCACHE_DIR" "$npm_config_cache"', "x", r.stdout],
                         capture_output=True, text=True, env=dict(casa.env, CCACHE_DIR=str(casa.home / ".cache/ccache")))
    livres = [casa.home / p[2:] for p in bloco()["filesystem"]["allowWrite"]]
    gravadas = [Path(p) for p in fim.stdout.splitlines()]
    assert len(gravadas) == 3 and gravadas[0].name == "log", fim
    for p in gravadas:
        assert any(p == l or l in p.parents for l in livres), (p, livres)
    # o Operador fica com os caches do dono
    casa.hook("contexto", dados, casa.operador, CLAUDE_ENV_FILE=str(casa.tmp / "operador.sh"))
    assert not (casa.tmp / "operador.sh").exists()


@linux
def test_doctor_confere_o_isolamento(casa):
    def dito():
        return "\n".join(l for l in casa.gros("doctor").stdout.splitlines() if "isolamento do Claude" in l)
    if os.getuid() == 0:
        pytest.skip("o doctor do root não olha isto")
    b, attr = casa.tmp / "bin", casa.tmp / "attr"
    attr.mkdir()
    casa.env.update(PATH=str(b), GROS_PROC_ATTR=str(attr), GROS_CLAUDE=str(b / "claude"))
    assert dito() == ""                                                   # sem Claude Code não há o que conferir
    programa(b / "claude", "true")
    assert "falta bwrap e socat" in dito()
    programa(b / "socat", "true")
    programa(b / "bwrap", "echo 'bwrap: setting up uid map: Permission denied' >&2; exit 1")
    assert "Permission denied" in dito() and "dpkg-reconfigure gros-agent" in dito()
    programa(b / "bwrap", "exit 0")
    assert "desligado" in dito()
    (casa.home / ".claude").mkdir()
    (casa.home / ".claude/settings.json").write_text(json.dumps({"sandbox": bloco()}))
    assert "gravam só na pasta do projeto" in dito()                      # o kernel não restringe: qualquer claude serve
    # como no Ubuntu: o bwrap abre, e o namespace de dentro só com o perfil do GROS
    programa(b / "bwrap", 'case "$*" in *unshare\\ --user*) echo "unshare: Operation not permitted" >&2; exit 1;; esac')
    assert "Operation not permitted" in dito() and "dpkg-reconfigure gros-agent" in dito()
    (attr / "current").write_text("unconfined\n")
    assert "dpkg-reconfigure gros-agent" in dito()
    (attr / "current").write_text("gros-claude (enforce)\n")
    assert "gravam só na pasta do projeto" in dito()
    # o claude de ~/.local/bin não tem o perfil, e reinstalar o gros-agent não resolveria
    (attr / "current").write_text("unconfined\n")
    casa.env["GROS_CLAUDE"] = "/usr/bin/claude"
    assert str(b / "claude") in dito() and "gros install claude" in dito() and "dpkg-reconfigure" not in dito()
    (casa.home / ".vscode/extensions/anthropic.claude-code-2.1.0-linux-x64").mkdir(parents=True)
    assert "a extensão do VS Code traz um claude próprio" in dito()


@linux
@pytest.mark.parametrize("comando", [("claude",), ("ask", "oi")])
def test_operador_sai_do_perfil_do_apparmor_antes_de_abrir(casa, comando):
    attr = casa.tmp / "attr"
    programa(casa.tmp / "bin/claude", f'cat "{attr}/exec"')
    assert casa.gros(*comando, GROS_PROC_ATTR=str(attr)).returncode in (0, 1)       # sem AppArmor abre do mesmo jeito
    attr.mkdir()
    assert casa.gros(*comando, GROS_PROC_ATTR=str(attr)).stdout == "exec unconfined"


@linux
def test_doctor_avisa_da_liberacao_antiga_editada(casa):
    antiga = casa.tmp / "raiz/etc/apparmor.d/local/bwrap-userns-restrict"
    antiga.parent.mkdir(parents=True)
    casa.env["GROS_RAIZ"] = str(casa.tmp / "raiz")

    def dito():
        return "qualquer programa seu tem a liberação" in casa.gros("doctor").stdout
    assert not dito()
    antiga.write_text("# meu ajuste\npriority=10 allow ix /**,\n")
    assert dito()
    antiga.write_text("# priority=10 allow ix /**,\n")                    # desligada pelo dono, como o texto antigo ensinava
    assert not dito()


def test_a_liberacao_e_so_do_claude_do_apt():
    """O que o kernel faz com o perfil está em tests/perfis-claude-code.py; aqui, só o que não pode mudar sem ninguém notar."""
    texto = (PACOTE / "usr/share/gros/agent/apparmor/gros-claude").read_text(encoding="utf-8")
    perfis = {m[1]: (m[2].strip(), m[3]) for m in re.finditer(r"^profile (\S+)(.*?) flags=.*?\{\n(.*?)^\}", texto, re.M | re.S)}
    assert {n: caminho for n, (caminho, _) in perfis.items()} == {"gros-claude": "/usr/bin/claude", "gros-claude-bwrap": ""}
    assert not re.search(r"^\s*(userns|mount|umount|pivot_root|change_profile)", perfis["gros-claude"][1], re.M)
    assert re.findall(r"-> *(\S+),", texto) == ["gros-claude-bwrap"]
    assert not (PACOTE / "etc/apparmor.d/local").exists() and not list(PACOTE.rglob("bwrap-userns-restrict"))
    if sys.platform != "win32":
        assert os.readlink(PACOTE / "etc/apparmor.d/gros-claude") == "/usr/share/gros/agent/apparmor/gros-claude"


def test_gros_claude_traz_o_que_o_isolamento_precisa():
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    assert {"bubblewrap", "socat", "apparmor"} <= set(cp["gros-claude"]["depende"].split())


# ------------------------------------------------------------------ o roteiro de VM, com uma VM de mentira

@linux
@pytest.mark.parametrize("prova, passa", [("tudo certo", True), ("FALHA", False)])
def test_roteiro_de_vm_leva_a_prova_e_repete_o_resultado(tmp_path, monkeypatch, prova, passa):
    import importlib.util
    monkeypatch.syspath_prepend(str(RAIZ / "lab/vbox"))
    import roteiro
    spec = importlib.util.spec_from_file_location("testar_perfis", RAIZ / "lab/vbox/testar-perfis.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    destino, saida = tmp_path / "perfis.py", ("  ok    grava no projeto\n" + ("tudo certo" if passa else "  FALHA NÃO grava fora do projeto"))

    def vm(*args, **kw):
        if args[0] != "shell":
            return subprocess.CompletedProcess(args, 0, {"esperar": "login: ", "estado": "poweroff"}.get(args[0], ""), "")
        comando = args[2].replace("/tmp/perfis.py", str(destino))
        if "--maquina-descartavel" in comando:
            assert destino.read_bytes() == m.PROVA.read_bytes() and "--instalado" in comando      # chegou inteira
            return subprocess.CompletedProcess(args, 0 if passa else 1, saida, "")
        if str(destino) in comando:
            return subprocess.run(["bash", "-c", comando], capture_output=True, text=True)
        return subprocess.CompletedProcess(args, 0, "ok", "")
    monkeypatch.setattr(roteiro, "LAB", tmp_path)
    monkeypatch.setattr(roteiro, "vm", vm)
    monkeypatch.setattr(m, "vm", vm)
    monkeypatch.setattr(roteiro.time, "sleep", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["testar-perfis.py", "inst"])
    assert m.main() == (0 if passa else 1)
    texto = next(tmp_path.glob("relatorios/*/relatorio.md")).read_text(encoding="utf-8")
    assert "| grava no projeto | sim | ok |" in texto and ("| NÃO grava fora do projeto | sim | FALHA |" in texto) is not passa
