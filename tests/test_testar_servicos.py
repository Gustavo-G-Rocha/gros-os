"""O roteiro lab/vbox/testar-servicos.py com a VM de mentira: o que ele manda, o que lê e quando reprova. O que roda dentro
da VM (servicos_dentro.py) é provado com o systemd de verdade na parte 4 da tests/fumaca-servicos.sh."""
import importlib.util
import sys
from pathlib import Path

import pytest

LAB = Path(__file__).resolve().parent.parent / "lab" / "vbox"


@pytest.fixture
def m(monkeypatch, tmp_path):
    monkeypatch.setenv("GROS_LAB", str(tmp_path))
    monkeypatch.syspath_prepend(str(LAB))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("testar_servicos", LAB / "testar-servicos.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("roteiro", None)


BOM = 'MEDIDA {"memoria_mb": 900}\n  ok    a\n  --    b\nFIM: tudo certo'


def _vm(m, monkeypatch, prova, pares):
    comandos, contas = [], list(pares)

    def sh(self, c, tempo=0):
        comandos.append(c)
        if "snapper" in c:
            return 0, contas.pop(0)
        return 0, (prova if "provar" in c else BOM) if c.startswith("cat ") else ""
    monkeypatch.setattr(m.Roteiro, "sh", sh)
    monkeypatch.setattr(m.Roteiro, "esperar_ate", lambda self, c, tempo, passo=10: True)
    monkeypatch.setattr(m, "mandar", lambda r, a, d: comandos.append(f"mandar {a.name} {d}"))
    return comandos


@pytest.mark.parametrize("prova,pares,passa", [
    (BOM, ("4", "6"), True), (BOM, ("0", "0"), True),
    (BOM, ("4", "8"), False),                                     # dois pares numa rodada
    (BOM, ("sudo: senha errada", "sudo: senha errada"), False),   # não deu para contar
    ("  ok    a\n  FALHA c\n        x\nFIM: 1 falha(s)", ("4", "6"), False),
    ("  ok    a\n", ("4", "6"), False)])                          # parou no meio
def test_instalado_so_passa_se_tudo_passou(m, monkeypatch, prova, pares, passa):
    comandos = _vm(m, monkeypatch, prova, pares)
    r = m.Roteiro("x", "x")
    m.instalado(r, 40)
    assert r.ok is passa
    assert comandos[1] == f"mandar servicos_dentro.py {m.PASTA}/servicos_dentro.py" and (LAB / "servicos_dentro.py").is_file()
    dentro = [c for c in comandos if "nohup" in c]
    assert ["medir" in dentro[0], f"provar {m.USUARIO} --minutos 40" in dentro[1], len(dentro)] == [True, True, 2]
    assert all("sudo -S" in c for c in dentro)


def test_ao_vivo_so_confere_o_boot(m, monkeypatch, tmp_path):
    comandos, chamadas = _vm(m, monkeypatch, "", ()), []
    monkeypatch.setattr(m, "vm", lambda *a, **k: chamadas.append(a))
    monkeypatch.setattr(m, "criar_vm", lambda r, iso, a: chamadas.append(("criar", iso.name, a.ram, a.cpus)))
    for nome in ("boot_ao_vivo", "esperar_plasma", "captura"):
        monkeypatch.setattr(m.Roteiro, nome, lambda self, *a, **k: True)
    iso = tmp_path / "x.iso"
    iso.write_text("")
    monkeypatch.setattr(sys, "argv", ["x", "--vivo", str(iso)])
    assert m.main() == 0 and chamadas == [("criar", "x.iso", 4096, 2), ("destruir", "servicos-vivo")]
    assert [c.split("servicos_dentro.py ")[1].split()[0] for c in comandos if "nohup" in c] == ["boot"], \
        "na sessão ao vivo nada é ligado nem instalado"


def test_pede_uma_vm_ou_uma_iso(m, monkeypatch):
    for args in ([], ["inst", "--vivo", "x.iso"], ["--vivo", "nao-existe.iso"]):
        monkeypatch.setattr(sys, "argv", ["x", *args])
        with pytest.raises(SystemExit) as e:
            m.main()
        assert e.value.code == 2
