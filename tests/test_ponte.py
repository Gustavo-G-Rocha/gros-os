# forja/ponte.py: o que ela manda ao GitHub e como atende a fila da forja (sem rede: o GitHub não entra aqui).
import importlib.util
import os
import subprocess
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture
def ponte():
    spec = importlib.util.spec_from_file_location("ponte", RAIZ / "forja/ponte.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_comando_chega_inteiro_no_workflow(ponte):
    yaml = pytest.importorskip("yaml")
    comando = """make teste; echo "saiu: $?" '# não é comentário' \\ fim"""
    d = yaml.safe_load(ponte.workflow("teste-abc", comando, limite=7))
    trabalho = d["jobs"]["rodar"]
    passo = next(p for p in trabalho["steps"] if p.get("name") == "comando")
    assert passo["env"]["COMANDO"] == comando
    assert trabalho["timeout-minutes"] == 7
    assert d["permissions"] == {"contents": "read"}                  # sem --traz, o trabalho só lê o repositório
    assert "@" not in d["run-name"] and d["run-name"] == "teste-abc"
    guarda = yaml.safe_load(ponte.workflow("iso", "true", traz=["build/x.iso"]))
    assert guarda["permissions"] == {"contents": "write"} and "build/x.iso" in guarda["jobs"]["rodar"]["steps"][-1]["run"]


def test_maquina_de_la_tem_o_rclone(ponte):
    """Sem ele, os testes da nuvem do "gros backup" são pulados e a suíte passa sem ninguém conferir que segredo não sobe."""
    assert "rclone" in ponte.PACOTES


def laco(ponte, pasta, segundos=2.0):
    """Roda o laço da forja por um instante e devolve os pedidos que ele entregou."""
    p = subprocess.Popen(["bash", "-c", ponte.LACO], env={**os.environ, "GROS_PONTE": str(pasta), "GROS_PONTE_PAUSA": "0.2"},
                         stdout=subprocess.PIPE, text=True)
    time.sleep(segundos)
    p.terminate()
    return [l[2:] for l in p.communicate()[0].splitlines() if l.startswith("P ")]


def test_laco_entrega_cada_pedido_uma_vez(ponte, tmp_path):
    (tmp_path / "pedidos").mkdir()
    (tmp_path / "pedidos/teste-aaa").write_text("teste aaa c1 /home/x\n")
    assert laco(ponte, tmp_path) == ["teste aaa c1 /home/x"]
    assert not list((tmp_path / "pedidos").iterdir())
    assert (tmp_path / "viva").exists()


def test_laco_nao_manda_de_novo_o_que_ja_passou(ponte, tmp_path):
    for d in ("pedidos", "respostas"):
        (tmp_path / d).mkdir()
    (tmp_path / "pedidos/teste-aaa").write_text("teste aaa c1 /home/x\n")
    (tmp_path / "respostas/teste-aaa.rc").write_text("0\n")
    assert laco(ponte, tmp_path) == []
    assert not (tmp_path / "pedidos/teste-aaa").exists()


def test_ponte_religada_retoma_quem_ainda_espera(ponte, tmp_path):
    (tmp_path / "pedidos").mkdir()
    vivo, morto = os.getpid(), subprocess.Popen(["true"])
    morto.wait()
    (tmp_path / f"pedidos/.teste-aaa-{vivo}").write_text("teste aaa c1 /home/x\n")
    (tmp_path / f"pedidos/.teste-bbb-{morto.pid}").write_text("teste bbb c2 /home/y\n")
    assert laco(ponte, tmp_path) == ["teste aaa c1 /home/x"]
    assert (tmp_path / f"pedidos/.teste-aaa-{vivo}").exists()        # a marca é de quem espera, e fica
    assert not (tmp_path / f"pedidos/.teste-bbb-{morto.pid}").exists()


def test_falha_ja_consertada_vai_com_recado(ponte, tmp_path, monkeypatch):
    (tmp_path / "ponte").mkdir()
    (tmp_path / "ponte/conhecidas.txt").write_text("# comentário = não conta\ntest_x.py::test_y = junte o ramo tal\n", encoding="utf-8")
    monkeypatch.setattr(ponte, "LAB", tmp_path)
    assert "junte o ramo tal" in ponte.conhecidas("FAILED tests/test_x.py::test_y - AssertionError")
    assert ponte.conhecidas("FAILED tests/test_z.py::test_y") == ""


def test_chave_do_pedido_e_a_mesma_dos_dois_lados(ponte):
    """O forja/pelo-github espera pelo arquivo que a ponte grava: se as contas divergem, ele espera para sempre."""
    import base64
    arvore, linha = "a" * 40, "sudo bash -c make\\ fumaca"
    soma = subprocess.run(["bash", "-c", 'printf %s "$1" | sha256sum | cut -c1-8', "x", linha], capture_output=True, text=True).stdout.strip()
    chave, ramo, comando, limite = ponte.pedido("cmd:" + base64.b64encode(linha.encode()).decode(), arvore)
    assert chave == f"cmd-{arvore}-{soma}" and comando == linha and len(ramo) < 60 and limite > 25
    assert ponte.pedido("teste", arvore)[0] == f"teste-{arvore}" and ponte.pedido("lint", arvore)[2] == "make lint"
    assert ponte.pedido("cmd:%%%", arvore) is None and ponte.pedido("instalar", arvore) is None


# ------------------------------------------------------------------ espelho público (LAB/ponte/espelho): só o código sai

def g(pasta, *a):
    return subprocess.run(["git", "-C", str(pasta), *a], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


@pytest.fixture
def espelho(ponte, tmp_path, monkeypatch):
    """Um repositório com história e linha pessoal, e uma pasta no lugar do GitHub."""
    repo, fora, lab = tmp_path / "repo", tmp_path / "fora.git", tmp_path / "lab"
    (lab / "ponte").mkdir(parents=True)
    (lab / "ponte/espelho").write_text("alguem/gros-publico\n")
    (lab / "ponte/pessoal.txt").write_text("# uma expressão por linha\nempresa-?x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "init", "-q", "--bare", str(fora)], check=True)
    g(repo, "config", "user.name", "Fulana de Tal"); g(repo, "config", "user.email", "fulana@casa.exemplo")
    g(repo, "config", "core.autocrlf", "false")
    (repo / "docs").mkdir()
    (repo / "docs/plano.md").write_text("# Plano\nli o repositório da Empresa-X\nfim\n", encoding="utf-8")
    (repo / "programa.py").write_text("print('oi')\n")
    (repo / "foto.png").write_bytes(bytes(range(256)))
    g(repo, "add", "-A"); g(repo, "commit", "-qm", "segredo na mensagem")
    (repo / "programa.py").write_text("print('oi de novo')\n")
    g(repo, "commit", "-qam", "segundo")
    monkeypatch.setattr(ponte, "GIT", str(repo))
    monkeypatch.setattr(ponte, "LAB", lab)
    monkeypatch.setattr(ponte, "destino", lambda: str(fora))
    return repo, fora, lab


def test_espelho_recebe_o_codigo_sem_historia_sem_autor_e_sem_linha_pessoal(ponte, espelho):
    repo, fora, _ = espelho
    ponte.enviar("t1", g(repo, "rev-parse", "HEAD"), "make teste")
    for ramo in ("alvo/t1", "rodar/t1"):
        assert g(fora, "rev-list", "--count", ramo) == "1", "a história não pode ir junto"
        cru = g(fora, "cat-file", "commit", ramo)
        assert "fulana" not in cru.lower() and "casa.exemplo" not in cru and "segredo" not in cru
    assert g(fora, "show", "alvo/t1:docs/plano.md") == "# Plano\n(linha pessoal, fora do espelho)\nfim"
    for arq in ("programa.py", "foto.png"):                         # o resto é o mesmo, byte por byte
        assert g(fora, "rev-parse", f"alvo/t1:{arq}") == g(repo, "rev-parse", f"HEAD:{arq}")
    objetos = g(fora, "cat-file", "--batch-all-objects", "--batch-check=%(objecttype)").split().count("commit")
    assert objetos == 2, "nenhum commit da história foi junto, nem solto"
    assert g(repo, "status", "--porcelain") == "" and g(repo, "rev-list", "--count", "HEAD") == "2"


@pytest.mark.parametrize("estraga, recado", [
    (lambda r, lab: (lab / "ponte/pessoal.txt").unlink(), "não sei o que é pessoal"),
    (lambda r, lab: (lab / "ponte/pessoal.txt").write_text("# só comentário\n", encoding="utf-8"), "não sei o que é pessoal"),
    (lambda r, lab: (r / "programa.py").write_text("DONO = 'empresa-x'\n"), "fora de um documento: programa.py"),
    (lambda r, lab: (r / "programa.py").write_text("# fulana@casa.exemplo\n"), "fora de um documento: programa.py"),
    (lambda r, lab: (r / "foto.png").write_bytes(b"\0\1EMPRESA-X\0"), "fora de um documento: foto.png"),
    (lambda r, lab: (r / "empresa-x.txt").write_text("oi\n"), "nome de arquivo pessoal"),
    (lambda r, lab: (lab / "ponte/espelho").write_text("https://github.com/a/b\n"), "esperava dono/nome"),
])
def test_espelho_na_duvida_nao_manda_nada(ponte, espelho, estraga, recado):
    repo, fora, lab = espelho
    estraga(repo, lab)
    g(repo, "add", "-A"); g(repo, "commit", "-qm", "x", "--allow-empty")
    with pytest.raises(RuntimeError, match=recado):
        ponte.enviar("t2", g(repo, "rev-parse", "HEAD"), "true")
    assert g(fora, "for-each-ref") == ""


@pytest.mark.parametrize("arq", ["gros.iso", "gros.iso.parte00", "build/x.deb", "disco.qcow2"])
def test_espelho_nao_recebe_iso_nem_pacote(ponte, espelho, arq):
    repo, fora, _ = espelho
    with pytest.raises(RuntimeError, match="não vão para repositório público"):
        ponte.enviar("t3", g(repo, "rev-parse", "HEAD"), "true", traz=["fotos.tar", arq])
    assert g(fora, "for-each-ref") == ""


def test_espelho_nao_baixa_iso(ponte, espelho, monkeypatch):
    _, fora, _ = espelho
    monkeypatch.setattr(ponte, "gh", lambda *a, **k: pytest.fail("perguntou ao GitHub antes de recusar"))
    with pytest.raises(RuntimeError, match="não vai para repositório público"):
        ponte.rodar("t6", "HEAD", "true", iso="ponte-iso-lite")
    assert g(fora, "for-each-ref") == ""


def test_teto_vale_no_privado_e_nao_no_espelho(ponte, espelho, monkeypatch):
    repo, _, lab = espelho
    monkeypatch.setattr(ponte, "enviar", lambda *a: "c0")
    monkeypatch.setattr(ponte, "esperar", lambda *a: "rodou")
    monkeypatch.setattr(ponte, "apagar", lambda *a: None)
    monkeypatch.setattr(ponte, "CONTA", lab / "ponte/minutos.json")
    ponte.minutos(ponte.TETO + 1)
    assert ponte.rodar("t4", "HEAD", "true") == "rodou"
    (lab / "ponte/espelho").unlink()
    assert ponte.onde() == "alguem/gros-publico", "o pedido em curso não troca de repositório no meio"
    del ponte._pedido.repo                                          # outro pedido
    with pytest.raises(RuntimeError, match="cota do mês"):
        ponte.rodar("t5", "HEAD", "true")


def test_gh_pergunta_ao_espelho(ponte, espelho, monkeypatch):
    visto = []
    monkeypatch.setattr(ponte, "roda", lambda cmd, **k: visto.append(k["amb"]) or subprocess.CompletedProcess(cmd, 0, b"{}", b""))
    ponte.gh("api", "repos/{owner}/{repo}")
    assert visto == [{"GH_REPO": "alguem/gros-publico"}]
