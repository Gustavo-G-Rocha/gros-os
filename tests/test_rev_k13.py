"""Sondas do conferente (descartável)."""
import json, os, shlex, subprocess, sys, threading
import pytest
from mcp_cliente import Cliente
from test_mcp import GROS_CLI, RAIZ, _escrever, _pos, amb, cli, hook, journal, log, mudancas, ok, registros  # noqa: F401
from test_mcp_base import base, pendencias  # noqa: F401


def gros(env, *a):
    return subprocess.run([sys.executable, str(GROS_CLI), "changes", *a], env=env, capture_output=True, text=True)


ARGVS = [
    ["printf", "%s\n", "aspas ' e \" e $HOME e `id` e ação é ñ 😀", "x" * 450],
    ["printf", "%s\n", "a\\tb\\n", "duas\nlinhas", "y" * 450],
    ["printf", "%s\n", "", "--", "-n", "z" * 450],
]


@pytest.mark.parametrize("i", range(len(ARGVS)))
def test_copiado_do_show_roda_igual(amb, monkeypatch, i):
    from gros_mcp import auditoria, executar
    for k in ("GROS_ESTADO_AGENTE", "GROS_JOURNAL"):
        monkeypatch.setenv(k, amb["env"][k])
    monkeypatch.setattr(auditoria.registro, "DIR_SISTEMA", amb["env"]["GROS_REGISTRO_DIR"])
    monkeypatch.setattr(auditoria.registro, "SOCK", amb["env"]["GROS_REGISTRO_SOCK"])
    argv = ARGVS[i]
    cmd = executar.comando_legivel(argv)
    pid = auditoria.anotar_pendencia("t", "piso", "{}", "acrescentar o repositório — ação", "b", [cmd, "true"])
    s = gros(amb["env"], "show", "ag-" + pid).stdout
    bloco = s.split("Para rodar no terminal:\n", 1)[1].split("\n\n{", 1)[0]
    assert bloco == cmd + "\ntrue"
    r = subprocess.run(["bash", "-c", bloco], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    assert r.stdout == "".join(x + "\n" for x in argv[2:]), r
    # json das duas saídas continua válido, e a tabela tem uma linha por item
    j = json.loads(gros(amb["env"], "show", "ag-" + pid, "--json").stdout)
    assert j["comandos"] == [cmd, "true"]
    print("RESUMO JSON:", len(j["resumo"]), repr(j["resumo"][:180]))
    t = gros(amb["env"], "list", "--tudo", "--origem", "agente").stdout
    assert t.count("\n") == 4, t


def test_registro_estranho_nao_derruba_o_changes(amb):
    d = amb["t"] / "agente"
    d.mkdir()
    linhas = [{"id": f"00000000000{i}", "ts": "2026-12-23T10:00:00-03:00", "tipo": "pendencia", "resumo": "x", "comandos": c}
              for i, c in enumerate((None, "texto solto", 7, [], [None, 3], {"a": 1}, ["ls"], [["git", "push"]]))]
    linhas.append({"id": "000000000009", "ts": "ruim", "tipo": "pendencia"})
    linhas.append({"id": "00000000000a", "ts": "2026-12-23T10:00:00-03:00", "tipo": "mudanca", "resumo": "m", "comandos": ["rm x"]})
    (d / "mudancas.jsonl").write_text("".join(json.dumps(l) + "\n" for l in linhas))
    r = gros(amb["env"], "list", "--tudo", "--json", "--origem", "agente")
    assert r.returncode == 0 and len(json.loads(r.stdout)) == 10, r.stdout + r.stderr
    for l in linhas:
        s = gros(amb["env"], "show", "ag-" + l["id"])
        assert s.returncode == 0, s.stderr
        print(l["id"], repr(s.stdout.split("\n{")[0][-90:]))
    assert "Para rodar" not in gros(amb["env"], "show", "ag-00000000000a").stdout
    r = gros(amb["env"], "show", "ag-nao-existe")
    assert r.returncode != 0 and "Traceback" not in r.stderr


def test_mostrar_pelo_mcp_uma_pendencia(cli, amb):
    d = amb["t"] / "agente"
    d.mkdir(exist_ok=True)
    (d / "mudancas.jsonl").write_text(json.dumps({"id": "0123456789ab", "ts": "2026-12-23T10:00:00-03:00", "tipo": "pendencia",
                                                  "resumo": "enviar — os comandos estão em: gros changes show ag-0123456789ab", "comandos": ["git push " + "b" * 600]}) + "\n")
    r = ok(cli.chamar("mudancas_mostrar", {"id": "ag-0123456789ab"}))
    print(json.dumps(r, ensure_ascii=False)[:900])
    assert r["comandos"] == ["git push " + "b" * 600] and r["desfazer"]["pode"] is False


def test_senha_exata_so_na_resposta(amb):
    _escrever(amb["t"] / "bin" / "sudo", 'echo "sudo: a password is required" >&2; exit 1')
    c = Cliente(env=amb["env"]); c.iniciar()
    args = {"descricao": "token abcdef123456 é da 'ação'", "motivo": "password=hunter2222"}
    r = c.chamar("snapshot_criar", args)
    t = r["content"][0]["text"]
    assert r["isError"] and shlex.split(t.split("terminal: ", 1)[1].rsplit(" [nada mudou]", 1)[0])[3] == args["descricao"], t
    assert t.endswith("[nada mudou]")
    hook(amb, "auditoria", {"session_id": "s1", "hook_event_name": "PostToolUseFailure", "tool_name": "mcp__gros__snapshot_criar", "tool_input": args, "error": t})
    hook(amb, "auditoria", _pos("snapshot_criar", args, r))
    tudo = json.dumps(registros(amb), ensure_ascii=False)
    assert not registros(amb), tudo
    j = json.dumps(journal(amb), ensure_ascii=False)
    print("JOURNAL:", j[-1500:])
    assert "hunter2222" not in j
    c.fechar()


def test_passo_feito_e_depois_senha_nao_grava_credencial(base):
    c = base["abrir"]()
    r = c.chamar("ex_erro")
    assert "***" in r["content"][0]["text"]
    _escrever(base["t"] / "bin" / "sudo", 'echo "sudo: a password is required" >&2; exit 1')
    c = base["abrir"]()
    r = c.chamar("ex_misto", {"x": "root", "motivo": "senha antiga"})
    assert r["isError"], r
    print(r["content"][0]["text"])
    assert "sistema" in r["content"][0]["text"] and mudancas(base)[-1]["resultado"] == "falhou"
    assert "antiga" not in json.dumps(registros(base))


def test_dois_servidores_a_mesma_pendencia(base):
    cs = [base["abrir"]() for _ in range(4)]
    fs = [threading.Thread(target=c.chamar, args=("ex_piso", {"x": "ramo"})) for c in cs]
    [f.start() for f in fs]; [f.join() for f in fs]
    print("abertas com 4 ao mesmo tempo:", len(pendencias(base)))
    cs[0].chamar("ex_piso", {"x": "ramo"})
    print("depois de mais um pedido:", len(pendencias(base)))


def test_pasta_do_registro_sem_permissao(base):
    if os.geteuid() == 0:
        pytest.skip("root")
    d = base["t"] / "agente"
    d.mkdir(exist_ok=True)
    d.chmod(0o500)
    try:
        c = base["abrir"]()
        r = c.chamar("ex_piso", {"x": "ramo"})
        print(r["content"][0]["text"])
        assert r["isError"] and "não consegui gravar a pendência" in r["content"][0]["text"]
        r = c.chamar("ex_outro", {"x": "a"})
        assert r["structuredContent"]["registro"] == "falhou", r
    finally:
        d.chmod(0o700)
