"""O roteiro do spike F (lab/vbox/testar-desktop.py) com a VM de mentira: a serial vira um bash local, e um "mundo" em Python
faz o papel do gros-mcp, do Plasma e do `gros changes undo`. Prova o roteiro e o veredito dele, não as ferramentas."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_mcp_desktop import png

RAIZ = Path(__file__).resolve().parent.parent
LAB = RAIZ / "lab" / "vbox"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="precisa de pseudoterminal")

# um programa só, chamado por vários nomes; o estado do desktop inteiro fica em $MUNDO/mundo.json
MUNDO = r'''#!/usr/bin/env python3
import base64, json, os, sys, time
nome, a, pasta, defeito = os.path.basename(sys.argv[0]), sys.argv[1:], os.environ["MUNDO"], os.environ.get("DEFEITO", "")
arq = pasta + "/mundo.json"
def ler(): return json.load(open(arq))
def por(**m):
    open(arq + ".tmp", "w").write(json.dumps({**ler(), **m})); os.replace(arq + ".tmp", arq)
IDS = {"alvo": "{0b1c2d3e-0000-4000-8000-000000000001}", "konsole": "{0b1c2d3e-0000-4000-8000-000000000002}"}
if nome == "kdialog":
    por(alvo=os.getpid(), ativa="alvo"); time.sleep(60)
elif nome == "konsole":
    sys.exit(__import__("subprocess").run(a[1:]).returncode)
elif nome == "kreadconfig6":
    m = ler(); chave = a[a.index("--key") + 1]
    print({"ColorScheme": m["esquema"], "BackgroundNormal": m["cor"]}.get(chave, m["fator"]))
elif nome == "xdg-mime": print(ler()["txt"])
elif nome == "loginctl": por(travada=a[0] == "lock-session")
elif nome == "systemctl": print("inactive"); sys.exit(3)
elif nome == "qdbus6":
    if "setClipboard" in a[2]: por(copiado=a[3])
    elif "getClipboard" in a[2]: print(ler()["copiado"])
elif nome == "gdbus":
    if defeito != "kwin-aberto": sys.exit("Error: GDBus.Error:org.kde.KWin.ScreenShot2.Error.NoAuthorized: The process is not authorized")
    print("({'type': <'raw'>},)")
elif nome == "busctl":
    if "GetActive" in a: print("b", str(ler()["travada"]).lower())
    else: print("/Scripting")
elif nome == "gros":
    if a[:2] == ["changes", "list"]: print(json.dumps(ler()["feitas"][::-1])); sys.exit()
    print("Comandos: x"); r = input("Digite SIM para desfazer: ")
    m = ler(); d = next(f for f in m["feitas"] if f["id"] == a[2])["detalhe"]
    if r == "SIM" and defeito != "undo":
        por(**d["anterior"])
        if "cor" in d["anterior"]: os.unlink(os.environ["HOME"] + "/.local/share/color-schemes/GrosDark.colors")
else:                                                        # gros-mcp
    def mudar(ferramenta, **m):
        era = ler(); fez = era["feitas"]
        fez.append({"id": f"ag-{len(fez)}", "detalhe": {"ferramenta": "mcp__gros__" + ferramenta, "resultado": "ok", "anterior": {k: era[k] for k in m}}})
        por(**m, feitas=fez)
    class Nao(Exception): pass
    def tela(m): return {"saida": "Virtual-1", "ligada": True, "modo": m["modo"], "escala_pct": 100, "posicao": "0,0", "rotacao": "normal",
                         "principal": True, "modos": ["1280x800@60", "1920x1080@60"]}
    def janelas(m):
        j = [("konsole", "Konsole", "org.kde.konsole", 1)] + ([("alvo", "GROS alvo do teste", "org.kde.kdialog", m["alvo"])] if m["alvo"] else [])
        j += [("p", "GROS — o Claude pede a sua confirmação", "kdialog", 3)] if m["modo"] != "1280x800@60" else []
        return [{"id": IDS.get(i, "{x}"), "titulo": t, "aplicativo": app, "area": [0, 0, 300, 200], "pid": p, "ativa": m["ativa"] == i} for i, t, app, p in j]
    def chamar(f, a):
        m = ler()
        if f == "janela_listar": return {"total": 1, "janelas": janelas(m)}
        if f == "janela_focar":
            quem = next((k for k, v in IDS.items() if v == a["id"]), None)
            if not quem: raise Nao("não há janela com esse id")
            por(ativa=quem); return {"titulo": quem}
        if f == "tela_capturar":
            if m["travada"] and defeito != "bloqueio": raise Nao("a tela está bloqueada")
            if defeito == "arquivo":
                os.makedirs(os.environ["XDG_RUNTIME_DIR"] + "/gros/foto-x", exist_ok=True)
            return open(f"{pasta}/{'preta' if defeito == 'preta' else m['esquema']}.png", "rb").read()
        if f == "kde_config_ler": return {"valor": m["fator"], "definida": True, "pelo_usuario": False}
        if f == "kde_config_escrever":
            if a["arquivo"] == "kwalletrc" or a["chave"].startswith("Terminal"): raise Nao("não mexo nisso")
            mudar(f, fator=a["valor"]); return {}
        if f == "arquivo_padrao":
            if "aplicativo" in a: mudar(f, txt=a["aplicativo"]); return {}
            return {"tipo": "text/plain", "atual": m["txt"], "abrem": ["a.desktop", "b.desktop"]}
        if f == "tela_configurar":
            if "saida" not in a: return {"monitores": [tela(m)]}
            if a.get("estado") == "desligada": raise Nao("não desligo a última tela")
            if a["modo"].startswith("7777"): raise Nao("não anuncia o modo")
            por(modo=a["modo"]); time.sleep(15 / float(os.environ["TESTE_PRESSA"]))
            if defeito != "monitor": por(modo=m["modo"])
            raise Nao("a tela voltou ao que era: ninguém respondeu")
        if f == "tema_aplicar": por(esquema={"claro": "GrosLight", "escuro": "GrosDark"}[a["modo"]]); return {}
        if f == "tema_token":
            if "nome" not in a: return {"cores": {"primaria": "#000000"}}
            if a["nome"] == "texto": raise Nao("texto sobre fundo: 1.20:1 (mínimo 4.5:1)")
            mudar(f, cor="196,167,255"); d = os.environ["HOME"] + "/.local/share/color-schemes"; os.makedirs(d, exist_ok=True)
            open(d + "/GrosDark.colors", "w").close(); return {"na_tela": True}
        raise Nao("ferramenta desconhecida " + f)
    for linha in sys.stdin:
        p = json.loads(linha)
        if "id" not in p: continue
        r = {}
        if p["method"] == "tools/call":
            try:
                v = chamar(p["params"]["name"], p["params"]["arguments"])
                r = {"content": [{"type": "text", "text": "{}"}], "structuredContent": v} if isinstance(v, dict) else \
                    {"content": [{"type": "text", "text": "{}"}, {"type": "image", "mimeType": "image/png", "data": base64.b64encode(v).decode()}]}
            except Nao as e:
                r = {"isError": True, "content": [{"type": "text", "text": str(e)}]}
        print(json.dumps({"jsonrpc": "2.0", "id": p["id"], "result": r}), flush=True)
'''


@pytest.fixture
def rodar(monkeypatch, tmp_path):
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(LAB))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("testar_desktop", LAB / "testar-desktop.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    bin_, casa = tmp_path / "bin", tmp_path / "casa"
    for d in (bin_, casa, tmp_path / "run"):
        d.mkdir()
    for nome in ("kdialog", "konsole", "kreadconfig6", "xdg-mime", "loginctl", "systemctl", "qdbus6", "gdbus", "busctl", "gros", "gros-mcp"):
        (bin_ / nome).write_text(MUNDO.replace("#!/usr/bin/env python3", "#!" + sys.executable), encoding="utf-8")
        (bin_ / nome).chmod(0o755)
    (tmp_path / "mundo.json").write_text(json.dumps({
        "alvo": 0, "ativa": "konsole", "esquema": "GrosDark", "cor": "1,2,3", "fator": "0.5", "txt": "a.desktop", "travada": False,
        "copiado": "", "modo": "1280x800@60", "feitas": []}))
    for nome, cor in (("GrosDark", lambda x, y: (x, y, 20)), ("GrosLight", lambda x, y: (200 + x // 2, 200 + y, 230)), ("preta", lambda x, y: (0, 0, 0))):
        (tmp_path / f"{nome}.png").write_bytes(png(64, 40, cor))
    monkeypatch.setattr(m, "DENTRO", str(tmp_path / "dentro"))
    monkeypatch.setattr(m, "SESSAO", "true")
    monkeypatch.setattr(m, "vm", lambda *a, **k: subprocess.CompletedProcess(a, 0, "running", ""))
    monkeypatch.setattr(m.time, "sleep", lambda s: __import__("threading").Event().wait(min(s, 0.2)))

    def chamar(*args, defeito="", plasma=True):
        (bin_ / "pgrep").write_text(f"#!/bin/sh\nexit {0 if plasma else 1}\n")
        (bin_ / "pgrep").chmod(0o755)
        env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", MUNDO=str(tmp_path), HOME=str(casa), DEFEITO=defeito, TESTE_PRESSA="10",
                   XDG_RUNTIME_DIR=str(tmp_path / "run"), GROS_MCP_SERVIDOR=str(bin_ / "gros-mcp"), GROS_TRABALHO=str(tmp_path))

        def sh(self, comando, tempo=120):
            r = subprocess.run(["bash", "-c", f"( {comando}\n)"], capture_output=True, text=True, env=env, timeout=tempo)
            return r.returncode, r.stdout.strip()
        monkeypatch.setattr(m.Desktop, "sh", sh)
        monkeypatch.setattr(m.Desktop, "captura", lambda self, rotulo: None)
        monkeypatch.setattr(sys, "argv", ["testar-desktop.py", "--vm", "gros-lab-x", "--saida", str(tmp_path / "saida"), *args])
        cod = m.main()
        return cod, json.loads((tmp_path / "saida/resultado.json").read_text(encoding="utf-8")), tmp_path / "saida"
    yield chamar
    sys.modules.pop("roteiro", None)


def test_desktop_bom_passa_e_traz_as_fotos_do_agente(rodar):
    cod, res, saida = rodar()
    assert cod == 0 and res["passou"] is True and res["falha"] == "", res["falha"] + (saida / "fatos.json").read_text(encoding="utf-8")
    assert set(res) == {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}
    assert res["numeros"]["itens"] > 30 and res["numeros"]["pulados"] == 0 and 14 <= res["numeros"]["tela_volta_s"] <= 24
    fotos = [e for e in res["evidencias"] if e.startswith("agente-")]
    assert len(fotos) == 7 and any("tema-claro" in f for f in fotos) and all((saida / f).stat().st_size > 100 for f in fotos)
    assert "agente-" in (saida / "relatorio.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("defeito,bloco,falha", [
    ("preta", "foto", "devolve uma foto com conteúdo"),
    ("arquivo", "foto", "nenhum arquivo ficou para trás"),
    ("bloqueio", "foto", "tela bloqueada recusa a foto"),
    ("kwin-aberto", "foto", "programa qualquer não fotografa direto"),
    ("undo", "config", "gros changes undo volta a chave"),
    ("undo", "aplicativo", "gros changes undo volta o programa"),
    ("undo", "token", "gros changes undo volta a cor"),
    ("monitor", "monitor", "e fica igual a antes"),
])
def test_defeito_de_verdade_reprova(rodar, defeito, bloco, falha):
    if defeito == "preta":
        pytest.importorskip("PyQt6", reason="é o PyQt6 que olha se a foto tem conteúdo")
    cod, res, _ = rodar("--so", bloco, defeito=defeito)
    assert cod == 1 and res["passou"] is False and falha in res["falha"], res


def test_sem_plasma_e_sem_tela_de_login_nao_passa(rodar, monkeypatch):
    from roteiro import Roteiro
    monkeypatch.setattr(Roteiro, "esperar_ate", lambda *a, **k: False)
    cod, res, _ = rodar(plasma=False)
    assert cod == 1 and "tela de login não apareceu" in res["falha"]
