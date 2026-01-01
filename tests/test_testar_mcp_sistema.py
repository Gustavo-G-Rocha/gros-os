"""O roteiro lab/vbox/testar-mcp-sistema.py com a VM de mentira: o que ele manda, o que lê e quando reprova. O que roda dentro
da VM é provado em test_mcp_sistema.py."""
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
    spec = importlib.util.spec_from_file_location("testar_mcp_sistema", LAB / "testar-mcp-sistema.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("roteiro", None)


@pytest.mark.parametrize("saida,passa", [("  ok    a\n  ok    b\nFIM: tudo certo", True), ("  ok    a\n  FALHA b\n        x\nFIM: 1 falha(s)", False),
                                         ("  ok    a\n", False)])
def test_so_passa_se_tudo_passou(m, monkeypatch, saida, passa):
    mandados, comandos = [], []
    monkeypatch.setattr(m, "mandar", lambda r, a, d: mandados.append((a, d)))
    r = m.Roteiro("x", "x")
    monkeypatch.setattr(r, "sh", lambda c, tempo=0: (comandos.append(c), (0, saida if c.startswith("cat ") else ""))[1])
    monkeypatch.setattr(r, "esperar_ate", lambda c, tempo, passo=10: "FIM" in saida)
    m.provar(r, 60)
    assert r.ok is passa and [d for _, d in mandados] == ["/var/tmp/prova-mcp/mcp_cliente.py", "/var/tmp/prova-mcp/mcp_sistema_dentro.py"]
    assert all(a.is_file() for a, _ in mandados)
    assert any("--maquina-descartavel" in c and "GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp" in c for c in comandos)


def test_as_checagens_e_a_vm_errada(m, monkeypatch):
    chamadas = []
    monkeypatch.setattr(m, "vm", lambda *a, **k: (chamadas.append(a), type("R", (), {"stdout": "running", "returncode": 0})())[1])
    monkeypatch.setattr(m.Roteiro, "entrar_pela_serial", lambda *a, **k: None)
    monkeypatch.setattr(m.Roteiro, "captura", lambda *a, **k: None)
    monkeypatch.setattr(m.Roteiro, "sh", lambda self, c, tempo=0: (1, "não tem"))
    monkeypatch.setattr(m, "provar", lambda *a: pytest.fail("não devia provar numa VM sem as ferramentas"))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(sys, "argv", ["x", "inst"])
    assert m.main() == 1 and ("destruir", "inst") in chamadas
