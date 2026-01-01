"""lab/vbox/caso-sessao.py contra uma VM de mentira: o que passa, o que reprova e o resultado.json (contrato dos casos)."""
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

VBOX = Path(__file__).resolve().parent.parent / "lab" / "vbox"
CHAVES = {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}


class Falsa:
    """Responde ao vm.py como um GROS com o k23; `defeito` estraga uma coisa só."""

    def __init__(self, defeito=""):
        self.defeito, self.teclas, self.vivos, self.sem_splash, self.assinou = defeito, [], set(), False, False

    def __call__(self, acao, nome, *a, checar=True, tempo=None):
        cod, saida = 0, ""
        if acao == "estado":
            saida = "running"
        elif acao == "tela":
            Path(a[0]).write_bytes(b"png")
        elif acao == "tecla":
            self.tecla(a[: a.index("--pausa")])
        elif acao == "teclas":
            self.teclas.append(a[0])
        elif acao == "shell":
            cod, saida = self.shell(a[0])
        return SimpleNamespace(returncode=cod, stdout=saida, stderr="")

    def tecla(self, teclas):
        self.teclas += teclas
        if teclas == ("meta+t",) and self.defeito != "meta-t":
            self.vivos.add("konsole")
        if teclas == ("enter",) and "kcalc" in self.teclas:
            self.vivos.add("kcalc")
        if "ksshaskpass" in self.vivos:
            self.vivos -= {"ksshaskpass", "ssh-keygen"}
            # medido (tests/ssh-confirmacao.sh): só o Enter diz sim; o Tab leva ao "Não"
            self.assinou = teclas == ("enter",) or self.defeito == "cancelar"

    def shell(self, c):
        if m := re.search(r"(! )?pgrep -u k23 -x ([a-z-]+)", c):
            return int((m[2] in self.vivos) == bool(m[1])), ""
        if "test -e /etc/ssh/ssh_config.d/50-gros.conf" in c:
            return int(self.defeito == "sem-k23"), ""
        if "ksplashrc" in c and "kdedefaults" not in c:
            self.sem_splash = "Engine=none" in c
        if "echo LOGIN" in c:                       # startplasma aos 100 s; o plasmashell pronto 4 ou 4,5 s depois
            custo = 0 if self.sem_splash else 3.0 if self.defeito == "splash" else 0.5
            return 0, f"LOGIN 10000 100 {int((104 + custo) * 1e6)}"
        if "free -m" in c:
            return 0, "   total used free shared buff/cache available\nMem:   3900 1500 900 40 1500 2400\nStartup finished in 9s = 9s"
        if "kdedefaults" in c:
            return 0, "Engine=KSplashQML\nTheme=org.gros.escuro"
        if "oomctl" in c:
            u = "/user.slice/user-1001.slice/user@1001.service"
            return 0, f"Path: {u}/app.slice\nPath: {u}/background.slice" + (f"\nPath: {u}" if self.defeito == "vigia-tudo" else "")
        if "gros doctor" in c:
            return 0, "[ok   ] falta de RAM           o systemd-oomd fecha o programa"
        if "ssh -G" in c:
            return 0, "addkeystoagent confirm"
        if "ssh-add -c" in c:
            return 0, "Identity added: x"
        if "-Y sign" in c:
            self.assinou = False
            self.vivos |= {"ksshaskpass", "ssh-keygen"}
        if "cat ~/t/log" in c:
            return 0, "ASSINOU" if self.assinou else "agent refused operation"
        if "pgrep -x packagekitd" in c:
            return int(self.defeito == "packagekit"), ""
        return 0, ""


@pytest.fixture
def caso(monkeypatch, tmp_path):
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(VBOX))
    for m in ("roteiro", "caso_sessao"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    spec = importlib.util.spec_from_file_location("caso_sessao", VBOX / "caso-sessao.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    relogio = [0.0]
    falso = SimpleNamespace(time=lambda: relogio[0], sleep=lambda s: relogio.__setitem__(0, relogio[0] + s))
    monkeypatch.setattr(mod, "time", falso)
    monkeypatch.setattr(mod.roteiro, "time", falso)

    def roda(defeito=""):
        vm = Falsa(defeito)
        monkeypatch.setattr(mod.roteiro, "vm", vm)
        cod = mod.main(["--vm", "gros-lab-inst", "--saida", str(tmp_path / "saida"), "--iso", "x.iso", "--voltas", "2"])
        return cod, json.loads((tmp_path / "saida/resultado.json").read_text(encoding="utf-8")), vm
    yield roda
    sys.modules.pop("roteiro", None)


def test_passa_e_grava_o_contrato(caso):
    cod, res, vm = caso()
    assert cod == 0 and res["passou"] and res["falha"] is None, res["falha"]
    assert set(res) == CHAVES and res["caso"] == "sessao" and res["vm"] == "gros-lab-inst" and res["iso"] == "x.iso"
    n = res["numeros"]
    assert n["ram_ociosa_mb"] == 1500 and n["login_com_splash_s"] == [4.5, 4.5] and n["login_sem_splash_s"] == [4.0, 4.0]
    assert n["custo_do_splash_s"] == 0.5
    assert "relatorio.md" in res["evidencias"] and any(e.endswith("krunner.png") for e in res["evidencias"])


@pytest.mark.parametrize("defeito, trecho", [
    ("meta-t", "Meta+T abre o Konsole"), ("cancelar", "cancelar nega o uso da chave"), ("vigia-tudo", "vigia a app.slice"),
    ("packagekit", "não acorda o PackageKit"), ("splash", "tela de abertura custa"), ("sem-k23", "não tem o k23"),
])
def test_reprova_o_defeito_certo(caso, defeito, trecho):
    cod, res, _ = caso(defeito)
    assert cod == 1 and not res["passou"] and trecho in res["falha"]
    assert ";" not in res["falha"], "só o defeito plantado reprova"


def test_teclas_e_acoes_existem_no_vm_py(caso):
    """O vm.py de verdade tem de aceitar toda tecla que o caso usa (a tabela mora no vm_comum.py, dos dois vm.py)."""
    _, _, vm = caso()
    fonte = (VBOX.parent / "vm_comum.py").read_text(encoding="utf-8")
    for combo in (t for t in vm.teclas if t != "kcalc"):
        for t in combo.split("+"):
            assert f'"{t}": [' in fonte, t
