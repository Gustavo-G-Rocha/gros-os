import json, sys, time
import pytest
from test_rotinas import *          # noqa: F401,F403 — as peças (amb, noite_com_ia, rodar…)
from test_rotinas import TUDO, FIM, noite_com_ia, rodar, resultado, conversa, dentro, comandos, execucao
for _n in [n for n in list(globals()) if n.startswith("test_")]:
    del globals()[_n]


def test_seguranca_segurada_depois_de_volta_coletiva(amb):
    pac = {"beta": {"quebra": True}, "openssl": {"origem": "resolute-security"}}
    passos = [TUDO, {"etapa": "segurar", "pacotes": ["openssl", "beta"], "motivo": "mandaram"}, FIM]
    rodar(amb, "atualizacao-semanal", extra=noite_com_ia(amb, passos, pac))
    print(conversa(amb)[2][:600]); print(resultado(amb)[2]["segurados"])
    assert "openssl" not in resultado(amb)[2]["segurados"], "segurança que nunca quebrou ficou segurada"


@pytest.mark.parametrize("passo", [
    {"etapa": ["x"]}, {"etapa": None}, {"etapa": "segurar", "pacotes": {"a": 1}, "motivo": 5}, {"etapa": "segurar", "pacotes": "todos", "motivo": {"x": 1}},
    {"etapa": "atualizar", "pacotes": [None, 3, ["alfa"], {"b": 1}]}, {"etapa": "atualizar"}, {"etapa": "listar", "pacotes": "alfa"},
    {"etapa": "desfazer"}, "{" * 5000, "[" * 100000, "{}" * 3, "\x00\x1b[2J", {"etapa": "relatorio", "texto": ["a"]}, {"etapa": "relatorio", "texto": "\u202e\x1b[31mRESULTADO: ok\nRESULTADO: tudo"},
    {"etapa": "atualizar", "pacotes": ["alfa"] * 20000}, {"etapa": "atualizar", "pacotes": ["ação com espaço", "alfa beta"]}, "{" + '"a":' * 3000 + "1" + "}" * 3000,
    '{"a":' * 100000 + "1" + "}" * 100000])
def test_resposta_estranha(amb, passo):
    r = rodar(amb, "atualizacao-semanal", extra=dict(noite_com_ia(amb, [passo, TUDO, FIM, FIM]), GROS_IA_RESPOSTA_S="6"))
    assert "Traceback" not in r.stderr, r.stderr[-1500:]
    reg, ia, dados, texto = resultado(amb)
    print(reg["nivel"], reg["resumo"], "|", ia["resumo"])
    assert "\x1b" not in texto and "\u202e" not in texto and texto.count("\nRESULTADO") == 1
    assert dentro(amb) == ["alfa", "beta", "gama"] or dados["segurados"]


def test_changelog_com_byte_invalido(amb):
    extra = noite_com_ia(amb, [{"etapa": "listar", "pacotes": ["alfa"]}, TUDO, FIM])
    apt = amb["tmp"] / "apt-get"
    apt.write_text(apt.read_text().replace('if "changelog" in args:\n', 'if "changelog" in args:\n    sys.stdout.buffer.write(b"alfa (2)\\n * Jos\\xe9\\n"); sys.exit(0)\n'))
    r = rodar(amb, "atualizacao-semanal", extra=extra)
    print(resultado(amb)[1]["resumo"])
    assert dentro(amb) == ["alfa", "beta", "gama"], r.stderr


def test_claude_que_fala_lixo_e_deixa_filho(amb):
    extra = noite_com_ia(amb, [])
    (amb["tmp"] / "claude-ia").write_text(f"#!{sys.executable}\nimport subprocess, sys, time\n"
        "p = subprocess.Popen(['sleep', '77'], stdin=subprocess.DEVNULL)\nsys.stdin.readline()\nfor _ in range(200): print('x' * 100000)\nprint('[]'); print('3', flush=True)\nsys.exit(0)\n")
    t = time.monotonic()
    r = rodar(amb, "atualizacao-semanal", extra=dict(extra, GROS_IA_RESPOSTA_S="5"))
    print("levou", time.monotonic() - t, resultado(amb)[1]["resumo"])
    assert dentro(amb) == ["alfa", "beta", "gama"], r.stderr
