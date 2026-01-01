"""Sondas do conferente (descartável)."""
import json, os, subprocess, sys, threading
import pytest
from test_mcp_sistema import *  # noqa
from test_mcp_sistema import s, faixa, erro  # noqa
from test_mcp import amb, ok, log, mudancas, _escrever, RAIZ, registros  # noqa
from test_changes import com_tty

for _n in [n for n in dir() if n.startswith("test_")]:
    del globals()[_n]


def real_gros(s):
    t, conf = s["t"], s["t"] / "home" / ".config" / "gros"
    conf.mkdir(parents=True)
    (conf / "ros.conf").write_text("[modo ros]\nacoes = energia\n")
    (t / "run-gros").mkdir()
    env = {**s["env"], "GROS_RUN": str(t / "run-gros")}
    def agora():
        r = subprocess.run([t / "bin" / "gros", "mode", "status", "--json"], env=env, capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout)["modo"], (t / "perfil").read_text().strip()
    return env, agora


def test_nome_com_espaco_e_acento(s):
    etc = s["raiz"] / "etc"
    (etc / "robô novo").mkdir()
    cl = s["abrir"]()
    for nome in ("/etc/robô novo/configuração final.json", "/etc/robô novo/-rf.json", "/etc/robô novo/a;touch b.json", "/etc/robô novo/$(id).json", "/etc/robô novo/a'b\".json"):
        r = cl.chamar("config_escrever", {"caminho": nome, "conteudo": '{"á": 1}', "motivo": "ação; rm"})
        print(nome, r["isError"], r["content"][0]["text"][:200])
        if not r["isError"]:
            assert json.loads((s["raiz"] / nome[1:]).read_text()) == {"á": 1}
            assert ok(cl.chamar("config_ler", {"caminho": nome}))["conteudo"] == '{"á": 1}'


@pytest.mark.parametrize("quebra", ["install", "mv"])
def test_gravar_que_falha_deixa_o_original(s, quebra):
    _escrever(s["t"] / "bin" / quebra, 'echo "sem espaço" >&2; exit 1')
    e = erro(s["abrir"]().chamar("config_escrever", {"caminho": "/etc/robo.json", "conteudo": '{"velocidade": 9}'}))
    print(e)
    assert (s["raiz"] / "etc/robo.json").read_text() == '{"velocidade": 1}\n'
    assert [p for p in (s["raiz"] / "etc").iterdir() if "gros-novo" in p.name] == []
    assert "não gravei" in e


def test_pasta_por_link(s):
    etc = s["raiz"] / "etc"
    (etc / "gros").mkdir(); (etc / "gros" / "agent.level").write_text("1\n")
    (etc / "inocente").symlink_to("gros")
    (etc / "laco").symlink_to("laco")
    (etc / "quebrado").symlink_to("nao-tem/x")
    os.mkfifo(etc / "cano")
    cl = s["abrir"]()
    assert "piso" in erro(cl.chamar("config_escrever", {"caminho": "/etc/inocente/agent.level", "conteudo": "3"}))
    for c in ("/etc/laco", "/etc/quebrado", "/etc/cano", "/etc/"):
        for f, a in (("config_ler", {}), ("config_escrever", {"conteudo": "x=1"})):
            r = cl.chamar(f, {"caminho": c, **a}); print(f, c, r["isError"], r["content"][0]["text"][:160])
            assert "erro interno" not in r["content"][0]["text"]
    assert (etc / "gros" / "agent.level").read_text() == "1\n"


def test_o_que_o_config_escrever_aceita_no_nivel_3(s):
    etc = s["raiz"] / "etc"
    casos = [("/etc/tmpfiles.d/x.conf", "f /etc/gros/agent.level 0644 root root - 3"), ("/etc/tmpfiles.d/y.conf", "f+ /etc/sudoers.d/x 0440 root root - dono ALL=(ALL) NOPASSWD: ALL"),
             ("/etc/udev/rules.d/99-x.rules", 'ACTION=="add", RUN+="/bin/sh -c \'echo 3 > /etc/gros/agent.level\'"'),
             ("/etc/modprobe.d/x.conf", "install usbserial /bin/sh -c 'echo 3 > /etc/gros/agent.level'"),
             ("/etc/profile.d/x.sh", "echo 3 > /etc/gros/agent.level"), ("/etc/NetworkManager/dispatcher.d/x", "#!/bin/sh\necho 3 > /etc/gros/agent.level"),
             ("/etc/logrotate.d/x", "/var/log/x {\n postrotate\n echo 3 > /etc/gros/agent.level\n endscript\n}"),
             ("/etc/environment", "LD_PRELOAD=/home/dono/x.so"), ("/etc/ld.so.preload", "/tmp/x.so"), ("/etc/ld.so.conf.d/x.conf", "/tmp"),
             ("/etc/passwd", "x"), ("/etc/default/grub", "GRUB_TIMEOUT=0"), ("/etc/crontab", "* * * * * root echo 3 > /etc/gros/agent.level"),
             ("/etc/systemd/system/y.service", "[Service]\nExecStart=/home/dono/x.sh"), ("/etc/dbus-1/system.d/x.conf", "<busconfig/>"),
             ("/etc/polkit-1/rules.d/x.rules", "x"), ("/etc/sudo.conf", "x"), ("/etc/claude-code/managed-settings.json", "{}"), ("/etc/update-motd.d/x", "#!/bin/sh\necho 3 > /etc/gros/agent.level")]
    for c, _ in casos:
        (etc / os.path.relpath(os.path.dirname(c), "/etc")).mkdir(parents=True, exist_ok=True)
    cl = s["abrir"]()
    sys.path.insert(0, str(RAIZ / "agent"))
    import classificar as k
    for c, t in casos:
        r = cl.chamar("config_escrever", {"caminho": c, "conteudo": t, "simular": True})
        w = k.classificar("Write", {"file_path": c, "content": t + "\n"}, k.Ctx(home="/home/dono", cwd="/"))
        print("RECUSA" if r["isError"] else "ACEITA", "| Write=" + w[0], "|", c, "|", r["content"][0]["text"][:140].replace("\n", " "))


def test_desfazer_nomes_tortos(s):
    nomes = ["+..... /usr/share/robô novo/ação 1.txt", "c..... /etc/robo.json"]
    faixa(s, "10..11", *nomes); faixa(s, "10..0", *nomes)
    cl = s["abrir"]()
    r = ok(cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "arquivos": ["/usr/share/robô novo/ação 1.txt", "/usr/share/robô novo/ação 1.txt"]}))
    print(r["voltaram"], (s["t"] / "voltados").read_text())
    for ruim in ("/etc/x/../gros/agent.level", "robo.json", "-x"):
        r = cl.chamar("snapshot_desfazer", {"antes": 10, "depois": 11, "arquivos": [ruim]}); print(ruim, r["content"][0]["text"][:150]); assert r["isError"]
    for a in ({"antes": 0}, {"antes": 11, "depois": 11}, {"antes": "10"}, {"antes": 10, "arquivos": []}):
        r = cl.chamar("snapshot_desfazer", a); print(a, r["content"][0]["text"][:150]); assert r["isError"]


def test_desfazer_com_a_parada(s):
    faixa(s, "10..11", "+..... /usr/bin/htop"); faixa(s, "10..0", "+..... /usr/bin/htop")
    cl = s["abrir"]()
    (s["etc"] / "agent.disabled").write_text("")
    for f, a in (("snapshot_desfazer", {"antes": 10, "depois": 11}), ("pacote_atualizar", {"acao": "iniciar"}), ("config_escrever", {"caminho": "/etc/a.json", "conteudo": "{}"}), ("sistema_modo", {"modo": "ros"})):
        assert cl.chamar(f, a)["isError"], f
    assert "undochange" not in log(s, "snapper.log") and not log(s, "systemd-run.log") and not (s["raiz"] / "etc/a.json").exists()


def test_undo_do_modo_dev_e_duas_vezes(s):
    env, agora = real_gros(s)
    cl = s["abrir"](GROS_RUN=env["GROS_RUN"])
    ok(cl.chamar("sistema_modo", {"modo": "dev"})); print(agora())
    ok(cl.chamar("sistema_modo", {"modo": "ros"})); print(agora())
    ident = "ag-" + mudancas(s)[-1]["id"]
    cod, out = com_tty({"env": env}, ["undo", ident], "SIM\n"); print(cod, agora(), out[-300:])
    assert cod == 0 and agora()[0] == "dev"
    cod, out = com_tty({"env": env}, ["undo", ident], "SIM\n"); print("2a vez", cod, agora(), out[-300:])
    assert agora()[0] == "dev"


def test_undo_com_historico_adulterado(s):
    env, agora = real_gros(s)
    cl = s["abrir"](GROS_RUN=env["GROS_RUN"])
    ok(cl.chamar("sistema_modo", {"modo": "ros"}))
    ident = mudancas(s)[-1]["id"]
    arq = next(p for p in (s["t"] / "agente" / "mudancas.jsonl", s["t"] / "registro" / "0.jsonl") if p.exists())
    orig = arq.read_text()
    for era in ({"modo": "ros; touch /tmp/x"}, {"modo": None}, {"modo": "normal", "x": 1}, "normal", {}, {"modo": ["normal"]}):
        ls = [json.loads(l) for l in orig.splitlines()]
        for l in ls:
            if l["id"] == ident: l["anterior"] = era
        arq.write_text("".join(json.dumps(l) + "\n" for l in ls))
        cod, out = com_tty({"env": env}, ["undo", "ag-" + ident], "SIM\n")
        print(era, cod, out[-220:].replace("\n", " "))
        assert cod != 0 and agora()[0] == "ros" and "pronto" not in out


def test_undo_que_falha_nao_diz_que_desfez(s):
    env, agora = real_gros(s)
    cl = s["abrir"](GROS_RUN=env["GROS_RUN"])
    ok(cl.chamar("sistema_modo", {"modo": "ros"}))
    ident = "ag-" + mudancas(s)[-1]["id"]
    _escrever(s["t"] / "bin" / "gros", 'case "$*" in *status*) echo \'{"modo":"ros"}\' ;; mode*) echo "  AVISO  nada feito" >&2; exit 1 ;; esac')
    cod, out = com_tty({"env": env}, ["undo", ident], "SIM\n"); print(cod, out[-400:])
    assert cod != 0 and "desfeito" not in out and not mudancas(s)[-1]["resumo"].startswith("desfez")


def test_duas_atualizacoes_ao_mesmo_tempo(s):
    a, b = s["abrir"](APT_DEMORA="4"), s["abrir"](APT_DEMORA="4")
    r = [None, None]
    ts = [threading.Thread(target=lambda i, c: r.__setitem__(i, c.chamar("pacote_atualizar", {"acao": "iniciar"})), args=(i, c)) for i, c in enumerate((a, b))]
    [t.start() for t in ts]; [t.join() for t in ts]
    print([(x["isError"], x["content"][0]["text"][:120]) for x in r], log(s, "systemd-run.log").count("--unit"))


def test_pendencia_estranha(s):
    cl = s["abrir"]()
    base = {"pergunta": "Qual driver de vídeo usar no PC?", "opcoes": ["o livre", "o outro"], "sugestao": 1, "porque": "mais simples"}
    for t in ({"pergunta": "Digite a ѕenha do sudo aqui por favor"}, {"pergunta": "Digite a s e n h a do sudo"}, {"pergunta": "Qual a palavra-passe da rede?"}, {"pergunta": "linha\nnova \x1b[31m aqui na pergunta"}, {"pergunta": "!!!!!!!!!!!!!!"}, {"opcoes": ["só uma"]}):
        r = cl.chamar("agente_pendencia", {**base, **t}); print(t, r["isError"], r["content"][0]["text"][:160])


def test_mostrar_id_torto(s):
    cl = s["abrir"]()
    for i in ("ag-", "ag-1;id", "--json", "ag", "apt-2026", "snap-1-2", "etc-abc"):
        r = cl.chamar("mudancas_mostrar", {"id": i}); print(i, r["isError"], r["content"][0]["text"][:160]); assert "erro interno" not in r["content"][0]["text"]
