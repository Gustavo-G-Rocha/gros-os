"""lab/vbox/caso-temas.py contra a VM falsa do test_casos_desktop.py, com programas que pintam a janela nas cores do tema."""
import functools
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "theme"))
import aplicativos  # noqa: E402
import gerar  # noqa: E402
from test_casos_desktop import RAIZ, VBOX, VMFalsa, carregar, lab, png, situacoes  # noqa: E402,F401

TOKENS = gerar.ler_tokens(RAIZ / "distro.conf")


@functools.lru_cache
def tela_pintada(cartao, secundaria, fundo):
    linhas = [bytes.fromhex(c[1:]) * 1280 for c in (cartao, secundaria, fundo)]
    return png(1280, 800, lambda y: linhas[0 if y < 120 else 1 if y < 200 else 2])


class VMComTemas(VMFalsa):
    """Cada janela lembra em que tema está. `presos` não acompanham a troca; `cru` abre sem as cores do GROS."""

    def __init__(self, tmp, *, presos=(), cru=()):
        super().__init__(tmp)
        self.modo_tema, self.presos, self.cru, self.temas_pedidos = "claro", presos, cru, []

    def shell(self, a):
        if "/usr/share/gros/tema/tema.json" in a.comando:
            print(aplicativos.tema_json(TOKENS).replace("\n", ""))
        else:
            super().shell(a)

    def desktop_comando(self, u, modo, *args):
        if args[:2] == ("gros", "theme"):
            self.modo_tema = {"dark": "escuro", "light": "claro"}[args[2]]
            self.temas_pedidos.append(self.modo_tema)
            for j in self.janelas:
                if not any(p in j["cmd"] for p in self.presos):
                    j["tema"] = self.modo_tema
            return {"codigo": 0, "saida": ""}
        classe = {"kstart": "rviz2", "/usr/lib/gros/ros/bin/gz": "gz-sim-gui"}.get(args[0], args[0])
        self.janela(classe, cmd=" ".join(args))
        self.janelas[-1]["tema"] = self.modo_tema
        return {"codigo": 0, "saida": ""}

    def desktop_janela(self, u, ident, fazer, *geo):
        if fazer == "ativar":
            self.na_frente = next(j for j in self.janelas if j["id"] == ident)
        return super().desktop_janela(u, ident, fazer, *geo)

    def desktop_matar(self, u, *grupos):
        if "ros" in grupos:
            self.janelas = [j for j in self.janelas if j["classe"] not in ("rviz2", "gz-sim-gui")]
        return {"mortos": 0}

    def tela(self, a):
        """A janela da frente: barra em cartão, faixa em secundária, o resto no fundo."""
        j = getattr(self, "na_frente", None)
        cor = {k: "#EFF0F1" for k in ("cartao", "secundaria", "fundo")}
        if j and j["classe"] not in self.cru:
            cor = TOKENS["temas"][j["tema"]]
        Path(a.arq).write_bytes(tela_pintada(cor["cartao"], cor["secundaria"], cor["fundo"]))


def test_passa_inteiro_e_fotografa_cada_programa(lab, tmp_path):  # noqa: F811
    f = VMComTemas(tmp_path)
    r = lab("temas", f)
    assert r["passou"], r["falha"]
    s = situacoes(r)
    for nome in ("konsole", "konsole-e", "kate", "vscode", "firefox"):
        assert s[f"{nome}: trocou para o claro"] == s[f"{nome}: voltou para o escuro"] == "passou"
    for nome in ("rviz", "gazebo"):
        assert s[f"{nome} nas cores do claro"] == s[f"{nome} nas cores do escuro"] == "passou"
    assert f.temas_pedidos == ["escuro", "claro", "escuro", "escuro", "claro"]
    assert any("vscode-trocou-para-o-claro" in e for e in r["evidencias"])


@pytest.mark.parametrize("preso, item", [(" -e sleep", "konsole-e: trocou para o claro"), ("code --new-window", "vscode: trocou para o claro")])
def test_pega_o_programa_que_nao_acompanha(lab, tmp_path, preso, item):  # noqa: F811
    r = lab("temas", VMComTemas(tmp_path, presos=[preso]), "--so", "abertos")
    assert not r["passou"] and situacoes(r)[item] == "falhou" and situacoes(r)["kate: trocou para o claro"] == "passou"


def test_pega_o_rviz_sem_as_cores(lab, tmp_path):  # noqa: F811
    r = lab("temas", VMComTemas(tmp_path, cru=["rviz2"]), "--so", "ros")
    assert situacoes(r)["rviz nas cores do escuro"] == "falhou" and situacoes(r)["gazebo nas cores do claro"] == "passou"


def test_o_que_o_roteiro_chama_existe(lab):  # noqa: F811
    m = carregar("ct", VBOX / "caso-temas.py")
    assert (RAIZ / "tools/gros/cli" / Path(m.CODIGO).name).is_file()
    assert (RAIZ / "packages/gros-desktop/raiz/usr/lib/gros/ros/bin/gz").is_file()
    assert (RAIZ / "packages/gros-desktop/raiz/usr/share/applications/gros-rviz2.desktop").is_file()
    assert re.search(r'"dark", "light"', (RAIZ / "tools/gros/cli/tema.py").read_text(encoding="utf-8"))
    chaves = set(json.loads(aplicativos.tema_json(TOKENS))["escuro"])
    assert {t for x in (*m.ABERTOS.values(), *m.ROS.values()) for t in x[3]} <= chaves
    instalado = (RAIZ / "packages/gros-theme/montar.d/aplicativos.sh").read_text(encoding="utf-8")
    assert m.TEMA.lstrip("/") in instalado
