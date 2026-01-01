"""O make da forja (forja/make): não repete a suíte numa árvore que já passou, e nunca esconde uma falha."""
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

MAKE = Path(__file__).resolve().parent.parent / "forja/make"
pytestmark = pytest.mark.skipif(sys.platform != "linux" or not Path("/usr/bin/make").exists() or not shutil.which("git"),
                                reason="precisa de Linux, make e git")
QUEM = {f"GIT_{p}_{c}": v for p in ("AUTHOR", "COMMITTER") for c, v in (("NAME", "t"), ("EMAIL", "t@t.invalid"))}


class Projeto:
    """Um repositório cujo 'make teste' conta quantas vezes rodou de verdade e sai com o código do arquivo 'sai'."""

    def __init__(self, tmp):
        self.tmp, self.dir = tmp, tmp / "repo"
        self.dir.mkdir()
        limpo = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "MAKE", "MFLAGS", "GROS_"))}
        self.env = limpo | QUEM | {"GROS_TESTADOS": str(tmp / "testados"), "GROS_PONTE": str(tmp / "ponte"),
                                   "GIT_CONFIG_GLOBAL": "/dev/null"}
        self.escrever("Makefile", "teste:\n\t@echo x >> ../vezes; echo rodou de verdade; exit $$(cat sai)\noutro:\n\t@echo outro\n")
        self.escrever("sai", "0\n")
        self.rodar("git", "init", "-q")
        self.commit()

    def escrever(self, nome, texto):
        (self.dir / nome).write_text(texto)

    def rodar(self, *cmd, **mais):
        return subprocess.run(cmd, cwd=self.dir, env=self.env | mais, text=True, timeout=60,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def make(self, *alvo, **mais):
        return self.rodar(str(MAKE), *alvo, **mais)

    def commit(self):
        self.rodar("git", "add", "-A")
        assert self.rodar("git", "commit", "-qm", "x").returncode == 0

    @property
    def vezes(self):
        return len((self.tmp / "vezes").read_text().split())


@pytest.fixture
def p(tmp_path):
    return Projeto(tmp_path)


def test_mesma_arvore_nao_roda_de_novo(p):
    a, b = p.make("teste"), p.make("teste")
    assert (a.returncode, b.returncode, p.vezes) == (0, 0, 1)
    assert "rodou de verdade" in b.stdout and "já passou nesta VM" in b.stdout and "já passou" not in a.stdout
    assert p.make("teste", GROS_TESTE_DE_NOVO="1").returncode == 0 and p.vezes == 2
    p.escrever("novo.txt", "x")
    p.commit()
    assert p.make("teste").returncode == 0 and p.vezes == 3        # outro commit, outra árvore


def test_falha_nunca_fica_guardada(p):
    p.escrever("sai", "3\n")
    p.commit()
    assert [p.make("teste").returncode for _ in range(2)] == [2, 2] and p.vezes == 2


def test_pasta_mexida_roda_de_verdade(p):
    p.make("teste")
    p.escrever("sai", "5\n")                                       # quebrou sem commitar: não vale o guardado
    r = p.make("teste")
    assert r.returncode == 2 and "já passou" not in r.stdout and p.vezes == 2


def test_outros_alvos_passam_direto(p):
    assert p.make("outro").stdout == "outro\n" and p.make("-n", "teste").returncode == 0


class Ponte(threading.Thread):
    """O lado de lá da ponte, de mentira: responde cada pedido com um código e um texto."""

    pausa_de = 0                                                   # segundos sem dar sinal, com o pedido na mão

    def __init__(self, tmp, codigos):
        super().__init__(daemon=True)
        self.dir, self.codigos, self.pedidos, self.parar = tmp / "ponte", list(codigos), [], threading.Event()
        for d in ("pedidos", "respostas"):
            (self.dir / d).mkdir(parents=True)
        (self.dir / "viva").touch()

    def run(self):
        while not self.parar.is_set():
            (self.dir / "viva").touch()
            for f in [x for x in (self.dir / "pedidos").iterdir() if not x.name.startswith(".")]:
                self.pedidos.append(f.read_text().split())
                f.unlink()
                if self.pausa_de:
                    os.utime(self.dir / "viva", (time.time() - self.pausa_de,) * 2)
                    time.sleep(3)                                  # quem espera olha o sinal a cada 2 s
                cod = self.codigos.pop(0)
                nome = f.name if cod == 0 else f.name + "-ruim"
                time.sleep(0.05)
                (self.dir / "respostas" / f"{nome}.log").write_text(f"veio do GitHub com {cod}\n")
                (self.dir / "respostas" / f"{nome}.rc").write_text(f"{cod}\n")
            time.sleep(0.05)


def com_ponte(p, *codigos):
    ponte = Ponte(p.tmp, codigos)
    ponte.start()
    return ponte


def rodou_aqui(p):
    return (p.tmp / "vezes").exists()


def test_com_a_ponte_ligada_quem_roda_e_o_github(p):
    ponte = com_ponte(p, 0)
    r = p.make("teste")
    assert r.returncode == 0 and "veio do GitHub com 0" in r.stdout and not rodou_aqui(p)
    alvo, arvore, commit, pasta = ponte.pedidos[0]
    assert (alvo, pasta) == ("teste", str(p.dir)) and len(arvore) == len(commit) == 40 and arvore != commit
    assert "já passou" in p.make("teste").stdout and len(ponte.pedidos) == 1       # e o que passou lá fica guardado aqui
    ponte.parar.set()


def test_falha_no_github_e_falha_e_nao_gruda(p):
    ponte = com_ponte(p, 2, 0)
    r = p.make("teste")
    assert r.returncode == 2 and "veio do GitHub com 2" in r.stdout and not rodou_aqui(p)
    assert p.make("teste").returncode == 0 and len(ponte.pedidos) == 2             # a falha antiga não responde o pedido novo
    ponte.parar.set()


def test_ponte_que_nao_consegue_ou_cai_roda_aqui(p):
    ponte = com_ponte(p, 98)
    r = p.make("teste")
    assert r.returncode == 0 and "rodou de verdade" in r.stdout and p.vezes == 1
    ponte.parar.set()
    ponte.join()
    p.escrever("novo.txt", "x")
    p.commit()
    r = p.make("teste", GROS_PONTE_PRAZO="1")                                      # ninguém mais renova o sinal de vida
    assert r.returncode == 0 and "rodou de verdade" in r.stdout and p.vezes == 2


def test_ponte_religada_no_meio_da_espera_nao_perde_o_pedido(p):
    """Religar leva mais de um minuto com a forja cheia; quem já pediu continua esperando."""
    ponte = com_ponte(p, 0)
    ponte.pausa_de = 120
    r = p.make("teste")
    ponte.parar.set()
    assert r.returncode == 0 and "veio do GitHub com 0" in r.stdout and not rodou_aqui(p)


def test_da_para_pedir_que_rode_aqui(p):
    ponte = com_ponte(p)
    assert p.make("teste", GROS_AQUI="1").returncode == 0 and p.vezes == 1 and not ponte.pedidos
    ponte.parar.set()


def test_recado_da_sessao_principal_manda_a_preferencia_para_o_github(p):
    ponte = com_ponte(p, 0)
    (ponte.dir / "liberada").write_text("a forja está lotada\n")
    assert p.make("teste", GROS_AQUI="vm").returncode == 0 and p.vezes == 1 and not ponte.pedidos      # quem precisa, roda aqui
    p.escrever("novo.txt", "x")
    p.commit()
    r = p.make("teste", GROS_AQUI="1")
    ponte.parar.set()
    assert r.returncode == 0 and p.vezes == 1 and len(ponte.pedidos) == 1
    assert "a forja está lotada" in r.stdout and "GROS_AQUI=vm roda nesta VM" in r.stdout
