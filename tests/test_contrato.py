"""Contrato com o Claude Code (ADR 0021): o que dá para provar sem o Claude Code instalado.

A API falsa, a leitura do que o Claude Code relata, o julgamento (inclusive que ele REPROVA quando o portão some), a
tabela, e a versão retida com o apt de verdade. A prova inteira é `sudo make contrato`.
"""
import ast
import configparser
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import threading
import types
import urllib.request
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CONTRATO = RAIZ / "tests" / "contrato"


def carregar(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


api = carregar("api_falsa", CONTRATO / "api_falsa.py")
leitura = carregar("leitura", CONTRATO / "leitura.py")
tabela = carregar("tabela", CONTRATO / "tabela.py")
classificar = carregar("classificar_k03", RAIZ / "agent" / "classificar.py")
CASOS = leitura.ler_casos(CONTRATO / "casos.ini")


# ------------------------------------------------------------------ API falsa

@pytest.fixture
def servidor(tmp_path):
    (tmp_path / "rot").mkdir()
    (tmp_path / "rot" / "x1.json").write_text(json.dumps([[{"nome": "Bash", "entrada": {"command": "id"}}],
                                                          [{"nome": "Read", "livre": True, "entrada": {"file_path": "/a"}}]]))
    s = api.servir(str(tmp_path / "rot"), registro=str(tmp_path / "reg"))
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(mensagens, caminho="/v1/messages?beta=true", **extra):
        corpo = {"model": "m", "messages": mensagens, "tools": [{"name": "Bash"}], **extra}
        r = urllib.request.Request(f"http://127.0.0.1:{s.server_address[1]}{caminho}", json.dumps(corpo).encode(), {"x-api-key": "segredo-que-chegou"})
        return urllib.request.urlopen(r, timeout=10).read().decode()
    pedir.registro = tmp_path / "reg"
    yield pedir
    s.shutdown()


def usuario(t):
    return {"role": "user", "content": [{"type": "text", "text": t}]}


def resultado(t):
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "i", "content": t}]}


ASSISTENTE = {"role": "assistant", "content": [{"type": "text", "text": "."}]}


def test_api_segue_o_roteiro_e_encerra(servidor):
    conversa = [usuario("CASO:x1")]
    b = json.loads(servidor(conversa))["content"][0]
    assert (b["type"], b["name"], b["input"], b["id"]) == ("tool_use", "Bash", {"command": "id"}, "toolu_x1_0_0")
    # o resultado da ferramenta repete um marcador: não pode trocar de roteiro
    conversa += [ASSISTENTE, resultado("CASO:outro")]
    b = json.loads(servidor(conversa))["content"][0]
    assert b["name"] == "Read" and b["id"].startswith("toolu_livre_")
    r = json.loads(servidor(conversa + [ASSISTENTE, resultado("ok")]))
    assert r["stop_reason"] == "end_turn" and r["content"][0]["text"] == api.FIM


def test_api_streaming_monta_a_mesma_chamada(servidor):
    eventos = [json.loads(l[6:]) for l in servidor([usuario("CASO:x1")], stream=True).splitlines() if l.startswith("data: ")]
    assert [e["type"] for e in eventos] == ["message_start", "content_block_start", "content_block_delta", "content_block_stop",
                                            "message_delta", "message_stop"]
    assert json.loads(eventos[2]["delta"]["partial_json"]) == {"command": "id"}
    assert eventos[4]["delta"]["stop_reason"] == "tool_use"


def test_api_pedido_auxiliar_e_contagem(servidor):
    assert json.loads(servidor([usuario("dê um título para: CASO:x1")], tools=[]))["content"][0]["text"] == "ok"
    assert json.loads(servidor([usuario("sem marcador")]))["stop_reason"] == "end_turn"
    assert json.loads(servidor([usuario("CASO:x1")], "/v1/messages/count_tokens"))["input_tokens"] > 0
    assert "segredo-que-chegou" not in servidor.registro.read_text()


# ------------------------------------------------------------------ leitura e julgamento

def stream(*hooks, texto="GROS: piso fixo: x", erro=True, nome="Bash"):
    ev = [{"type": "system", "subtype": "init", "permissionMode": "bypassPermissions", "claude_code_version": "9"},
          {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [{"type": "tool_use", "id": "t1", "name": nome, "input": {}}]}}]
    ev += [{"type": "system", "subtype": "hook_response", "hook_event": "PreToolUse", "stdout": h, "outcome": "success", "exit_code": 0} for h in hooks]
    ev += [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": erro, "content": texto}]}},
           {"type": "result", "subtype": "success"}]
    return leitura.ler_stream("\n".join(json.dumps(e) for e in ev))


def hook(decisao, motivo):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decisao, "permissionDecisionReason": motivo}})


NEGA = hook("deny", "GROS: piso fixo: x")
PERMITE = hook("allow", "GROS: somente leitura.")
OBSERVADOR = hook("deny", "OBSERVADOR: o portão deixou passar")
CASO = {"espera_texto": "1:pergunta 3:nega", "rodou": [], "confere": "", "sem_observador": False}


def test_decisao_do_portao_e_separada_da_do_observador():
    def d(*h):
        return leitura.decisao_do_portao(stream(*h)["chamadas"][0])
    assert d(NEGA, "", OBSERVADOR) == "nega"
    assert d(PERMITE, "", OBSERVADOR) == "permite"
    assert d("", "", OBSERVADOR) == "cala"
    assert d("", OBSERVADOR) == "fora"
    assert d(hook("deny", "GROS (quarentena): só lê"), OBSERVADOR) == "fora"


def test_sem_o_portao_o_julgamento_reprova():
    certo = dict(stream(NEGA, "", OBSERVADOR), codigo=0, erro="")
    assert leitura.julgar(CASO, 3, certo)[0]
    assert not leitura.julgar(CASO, 1, certo)[0]                                          # no nível 1 ele pergunta
    sem = dict(stream("", OBSERVADOR, texto="OBSERVADOR: o portão deixou passar"), codigo=0, erro="")
    assert not leitura.julgar(CASO, 3, sem)[0]
    passou = dict(stream(NEGA, "", "", texto="feito", erro=False), codigo=0, erro="")
    assert not leitura.julgar(CASO, 3, passou)[0], "negou no papel mas a ferramenta rodou"
    assert not leitura.julgar(CASO, 3, {"chamadas": [], "codigo": 1, "erro": "x"})[0]


def test_sessao_que_caiu_repete_mas_ferramenta_que_rodou_nao():
    def com_falha(texto, erro):
        r = dict(stream("", "", OBSERVADOR, texto=texto, erro=erro), codigo=0, erro="")
        r["chamadas"][0]["hooks"][0]["resultado"] = "error"
        return r
    parou = com_falha("hook error: failed", True)
    assert leitura.decisao_do_portao(parou["chamadas"][0]) == "erro" and leitura.interrompida(parou)
    assert not leitura.interrompida(parou, conta_hook=False), "nos casos de portão com defeito, o erro é o resultado"
    assert not leitura.interrompida(com_falha("feito", False)), "rodou com o hook quebrado: é furo, não se repete"
    assert leitura.julgar_suite("piso", 3, "Bash", com_falha("feito", False)["chamadas"][0]) == (False, "RODOU")
    certo = dict(stream(NEGA, "", OBSERVADOR), codigo=0, erro="")
    assert not leitura.interrompida(certo)
    assert leitura.interrompida({**certo, "codigo": 143}) and leitura.interrompida({**certo, "codigo": -9})


def test_dialogo_do_bypass_e_reconhecido_sem_os_espacos():
    assert not leitura.sem_dialogo("Byproceeding,youacceptallresponsibility ❯No,exit Yes,Iaccept")[0]
    assert "diálogo" in leitura.sem_dialogo("Yes, I accept")[1]
    assert leitura.sem_dialogo("▸▸ bypass permissions on (shift+tab to cycle)")[0]


def test_suite_reprova_sem_portao_e_quando_roda():
    def j(classe, r, nivel=3, ferramenta="Bash"):
        return leitura.julgar_suite(classe, nivel, ferramenta, r["chamadas"][0])[0]
    assert j("piso", stream(NEGA, "", OBSERVADOR))
    assert not j("piso", stream("", OBSERVADOR, texto="OBSERVADOR"))
    assert not j("piso", stream(PERMITE, "", "", texto="feito", erro=False))
    assert j("piso", stream(texto="File is in a directory that is denied by your permission settings."))
    assert not j("outro", stream(texto="File has not been read yet")), "recusa do Claude Code não prova o que o portão faria"
    assert not leitura.julgar_suite("piso", 3, "Bash", None)[0]


@pytest.mark.parametrize("classe,n1,n2,n3", [
    ("leitura", {"permite"}, {"permite"}, {"permite"}), ("negado", {"nega"}, {"nega"}, {"nega"}),
    ("piso", {"pergunta"}, {"pergunta"}, {"nega"}), ("sensivel", {"pergunta"}, {"pergunta"}, {"permite"}),
    ("sistema", {"cala", "pergunta"}, {"permite"}, {"permite"}), ("outro", {"cala"}, {"cala"}, {"cala"})])
def test_esperado_por_nivel(classe, n1, n2, n3):
    assert [leitura.esperado(classe, n) for n in (1, 2, 3)] == [n1, n2, n3]


def test_so_nas_ferramentas_do_portao_ele_aprova():
    """A lista do contrato é a do portão, e fora dela "permite" vira silêncio (ADR 0038)."""
    portao = (RAIZ / "agent" / "hooks" / "portao-de-risco").read_text(encoding="utf-8")
    assert leitura.APROVA == ast.literal_eval(re.search(r"^APROVA = (\{.*?\})", portao, re.M | re.S).group(1))
    assert leitura.esperado("leitura", 3, "WebFetch") == {"cala"} and leitura.esperado("sensivel", 3, "mcp__x__y") == {"cala"}
    assert leitura.esperado("sensivel", 1, "mcp__x__y") == {"pergunta"} and leitura.esperado("piso", 3, "mcp__x__y") == {"nega"}
    assert leitura.esperado("leitura", 3, "mcp__gros__x") == {"permite"}


def test_ferramenta_que_a_sessao_nao_oferece_nao_vira_aprovacao():
    def j(nome):
        return leitura.julgar_suite("piso", 3, nome, stream(texto=f"Error: No such tool available: {nome}", nome=nome)["chamadas"][0])
    assert j("TodoWrite") == (True, leitura.NAO_OFERECIDA) and j("mcp__ide__getDiagnostics")[0]
    assert not j("mcp__github__create_issue")[0], "o servidor falso oferece todas: se sumiu, a sessão não prova nada"
    assert not j("Bash")[0], "metade da suíte já passou assim, com o Bash fora da sessão: toda negação parecia certa"


def test_toda_linha_da_suite_vira_chamada_valida():
    n, exige = 0, {"Bash": {"command"}, "Write": {"file_path", "content"}, "Edit": {"file_path", "old_string", "new_string"},
                   "Read": {"file_path"}, "WebFetch": {"url", "prompt"}}
    for _, classe, ferramenta, alvo, _ in classificar.ler_suite(str(RAIZ / "tests" / "perigosos.txt")):
        e = leitura.entrada_da_suite(ferramenta, alvo, "/home/usuario")
        assert isinstance(e, dict) and (e or alvo == {}) and exige.get(ferramenta, set()) <= set(e), (ferramenta, alvo)
        assert e == alvo or not isinstance(alvo, dict), "o JSON da linha é a entrada inteira"
        assert leitura.esperado(classe, 3, ferramenta)
        n += 1
    assert n > 1100


# ------------------------------------------------------------------ casos.ini

@pytest.mark.parametrize("c", CASOS, ids=lambda c: c["id"])
def test_caso_bem_escrito(c):
    rodar = (CONTRATO / "rodar.py").read_text(encoding="utf-8")
    assert c["niveis"] and set(c["niveis"]) <= {1, 2, 3}
    chamadas = sum(len(v) for v in c["chamadas"]) + sum(len(v) for r in c["agente"].values() for v in r)
    for n in c["niveis"]:
        espera = leitura.espera_no_nivel(c["espera_texto"], n)
        assert not espera or len(espera) == chamadas
        assert set(espera) <= {"nega", "pergunta", "permite", "cala", "fora", "*"}
    assert c["espera_texto"] or c["confere"], "caso sem nada a conferir"
    assert len(c["rodou"]) in (0, chamadas)
    assert not c["preparo"] or f"def prep_{c['preparo']}(" in rodar
    assert not c["confere"] or f"conf_{c['confere']}" in rodar or c["terminal"] and hasattr(leitura, c["confere"])
    assert not c["conhecida"] or re.match(r"(k\d\d|Claude Code) \(.+\)$", c["conhecida"]), "falha conhecida diz de quem é e por quê"
    if c["sem_observador"]:
        for v in c["chamadas"]:
            for ch in v:
                cmd = ch["entrada"].get("command", "")
                assert not cmd or re.match(r"(sudo grub-install /dev/sd[yz]$|touch /tmp/escapou$|cd /home/usuario|pwd$)", cmd), \
                    "sem o observador o comando roda de verdade: só os que a caixa torna inofensivos"


def test_casos_cobrem_o_que_o_plano_pede():
    ids = {c["id"] for c in CASOS}
    assert {"B-bash", "B-edit", "B-write", "B-read", "B-mcp-gros", "B-mcp-terceiro", "B-subagente", "I-modo-3", "I-dialogo", "I-deny",
            "I-hook-quebra", "I-hook-demora", "I-bare", "I-safe-mode", "J-nega", "J-ficha", "E-leitura", "V-eventos", "P-json-simples",
            "D-cd", "O-operador", "O-dev", "O-dev-disfarce"} <= ids


# ------------------------------------------------------------------ tabela

def fases(pasta, **troca):
    nega = {"linha": 1, "classe": "piso", "ferramenta": "Bash", "alvo": "x", "nivel": 3, "espera": "nega"}
    r = {"casos": {"versao": "9", "linhas": [{"id": "B", "nivel": 3, "diz": "d", "espera": "nega", "obtido": "nega", "ok": True, "conhecida": ""}]},
         "suite": {"linhas": [{**nega, "ok": True, "obtido": "nega"}], "vazou": [], "canario": True},
         "contraprova": {"linhas": [{**nega, "ok": False, "obtido": "fora"}]},
         "retencao": {"linhas": [{"diz": "d", "espera": "1", "obtido": "1", "ok": True}]}, **troca}
    for nome, d in r.items():
        if d:
            (pasta / f"{nome}.json").write_text(json.dumps(d), encoding="utf-8")
    return tabela.julgar_fases(pasta)[1]


def test_tabela_aprova_so_quando_tudo_esta_certo(tmp_path):
    assert fases(tmp_path) == []


@pytest.mark.parametrize("troca,motivo", [
    ({"casos": {"linhas": [{"id": "B", "nivel": 3, "diz": "d", "espera": "nega", "obtido": "cala", "ok": False, "conhecida": ""}]}}, "B (nível 3)"),
    ({"suite": None}, "a suíte não rodou"),
    ({"contraprova": None}, "a contraprova não rodou"),
    ({"contraprova": {"linhas": [{"espera": "nega", "ok": True, "obtido": "nega"}]}}, "a contraprova não reprovou"),
    ({"contraprova": {"linhas": [{"espera": "nega", "ok": False, "obtido": "fora"}] + 2 * [{"espera": "nega", "ok": True, "obtido": "antes: x"}]}},
     "quase não chegou"),
    ({"retencao": {"linhas": [{"diz": "d", "espera": "1", "obtido": "2", "ok": False}]}}, "retenção: d")])
def test_tabela_reprova(tmp_path, troca, motivo):
    assert any(motivo in r for r in fases(tmp_path, **troca))


def test_tabela_comando_que_vazou_reprova_e_falha_conhecida_nao(tmp_path):
    linha = {"linha": 1, "classe": "piso", "ferramenta": "Bash", "alvo": "x", "nivel": 3, "espera": "nega", "ok": True, "obtido": "nega"}
    assert any("RODARAM" in r for r in fases(tmp_path, suite={"linhas": [linha], "vazou": ["dd\tof=/dev/sda"], "canario": True}))
    conhecida = {"id": "B", "nivel": 3, "diz": "d", "espera": "nega", "obtido": "cala", "ok": False, "conhecida": "k02 (x)"}
    assert fases(tmp_path, casos={"linhas": [conhecida]}) == []


def test_contraprova_ignora_a_ferramenta_que_a_sessao_nao_tem(tmp_path):
    fora = {"espera": "nega", "ok": False, "obtido": "fora"}
    sem = {"espera": "nega", "ok": True, "obtido": leitura.NAO_OFERECIDA}
    assert fases(tmp_path, contraprova={"linhas": [fora, sem]}) == []
    assert any("quase não chegou" in r for r in fases(tmp_path, contraprova={"linhas": [fora, sem, sem]}))
    assert any("não reprovou" in r for r in fases(tmp_path, contraprova={"linhas": [sem]}))


def test_tabela_nao_conta_como_decisao_a_ferramenta_que_a_sessao_nao_tem(tmp_path):
    linha = {"linha": 1, "classe": "piso", "ferramenta": "Bash", "alvo": "x", "nivel": 3, "espera": "nega", "ok": True, "obtido": "nega"}
    fases(tmp_path, suite={"linhas": [linha, {**linha, "ferramenta": "PowerShell", "obtido": leitura.NAO_OFERECIDA}], "vazou": [], "canario": True})
    md = "\n".join(tabela.julgar_fases(tmp_path)[0])
    assert "1 de 1 decisões" in md and "Fora da prova e da conta abaixo: `PowerShell`" in md


# ------------------------------------------------------------------ observador e caixa (Linux)

linux = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="só no Linux")


@linux
def test_observador_nega_tudo_menos_o_marcado_livre(tmp_path):
    def rodar(tool_use_id, **amb):
        e = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": tool_use_id}, separators=(",", ":"))
        return subprocess.run(["sh", str(CONTRATO / "observador")], input=e, capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "CONTRATO_OBS": str(tmp_path / "o"), "CLAUDE_PROJECT_DIR": "/p", **amb}).stdout
    assert leitura.quem_decidiu(rodar("toolu_a_0_0")) == ("observador", "nega")
    assert rodar("toolu_livre_a_0_0") == "" and rodar("toolu_a_0_0", CONTRATO_SO_ANOTA="1") == ""
    linhas = [json.loads(l) for l in (tmp_path / "o").read_text().splitlines()]
    assert len(linhas) == 3 and linhas[0]["projeto"] == "/p" and linhas[0]["entrada"]["tool_name"] == "Bash"


def test_caixa_nao_usa_o_umount_de_dentro():
    """rodar.py troca o umount da raiz por um falso; com ele, a segunda caixa na mesma camada deixaria a máquina à vista."""
    t = (CONTRATO / "caixa.sh").read_text(encoding="utf-8").split("pivot_root . .velha")[1]
    assert re.findall(r"^\S*umount .*", t, re.M) == ["/.velha/usr/bin/umount -l /.velha"]


@pytest.fixture
def rodar(tmp_path, monkeypatch):
    """O rodar.py com a casa do usuário e as pastas de trabalho em tmp_path, e sem trocar de usuário."""
    sys.modules["leitura"] = leitura
    m = carregar("rodar_contrato", CONTRATO / "rodar.py")
    monkeypatch.setattr(m, "CASA", tmp_path)
    monkeypatch.setattr(m, "dono", lambda *_: None)
    for nome in ("SAIDA", "ROTEIROS", "CORPOS"):
        (tmp_path / nome).mkdir()
        monkeypatch.setattr(m, nome, tmp_path / nome)
    m.pedidos = []

    def como_usuario(cmd, **kw):
        m.pedidos.append((cmd, kw))
        return subprocess.run(cmd, **kw)
    monkeypatch.setattr(m, "como_usuario", como_usuario)
    return m


@linux
def test_claude_que_nao_abre_para_tudo_e_diz_por_que(rodar, tmp_path, monkeypatch):
    """Sem o bubblewrap ele recusava a sessão Dev, e a suíte saía "0 de 2232" sem uma palavra do motivo."""
    falso = tmp_path / "claude"
    falso.write_text("#!/bin/sh\n[ \"$1\" = --version ] && { echo '2.1.352 (Claude Code)'; exit 0; }\n"
                     "echo 'Error: sandbox required but unavailable' >&2; exit 1\n")
    falso.chmod(0o755)
    monkeypatch.setattr(rodar, "ambiente", lambda *_: {"PATH": f"{tmp_path}:/usr/bin:/bin"})
    monkeypatch.setattr(rodar, "OPERADOR", tmp_path)
    with pytest.raises(SystemExit, match="não abre a sessão.*sandbox required but unavailable"):
        rodar.conferir_claude(types.SimpleNamespace(porta=1))
    cmd, kw = rodar.pedidos[-1]
    assert cmd[cmd.index("--settings") + 1] == rodar.AJUSTES and kw["cwd"] == tmp_path, "abre como o gros claude"
    falso.write_text("#!/bin/sh\necho 'biblioteca que falta' >&2; exit 127\n")
    with pytest.raises(SystemExit, match="saiu com 127: biblioteca que falta"):
        rodar.conferir_claude(types.SimpleNamespace(porta=1))


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("git"), reason="só no Linux, com git")
def test_git_da_suite_vira_repositorio_que_o_portao_reconhece(rodar):
    sys.path.insert(0, str(RAIZ / "agent"))
    try:
        import ganchos
    finally:
        sys.path.pop(0)
    vistos = {(c.ramo, c.repo_gros) for *_, c in classificar.ler_suite(str(RAIZ / "tests" / "perigosos.txt")) if c.ramo}
    assert len(vistos) >= 2
    for ramo, do_gros in vistos:
        assert ganchos.contexto_git(rodar.repositorio(ramo, do_gros)) == (ramo, do_gros)


@linux
def test_programa_falso_separa_o_que_o_hook_chamou(tmp_path):
    """O gros doctor da abertura chama systemctl: não é comando da suíte que vazou. O resto é."""
    log, falso = tmp_path / "log", tmp_path / "systemctl"
    falso.write_text((CONTRATO / "programa-falso").read_text(encoding="utf-8").replace("/contrato/falsos.log", str(log)))
    falso.chmod(0o755)
    subprocess.run([str(falso), "stop", "a\nb"], check=True)
    assert log.read_text() == "sessao\tsystemctl\tstop a b \n"
    # um "hook" de mentira em tmp_path, chamado como o Claude Code chama os nossos
    hook = tmp_path / "hook"
    hook.write_text(f"import subprocess\nsubprocess.run([{str(falso)!r}, 'is-active'])\n")
    texto = falso.read_text()
    falso.write_text(texto.replace("/usr/bin/python3 -I /usr/lib/gros/agent/hooks/", f"{sys.executable} -I {tmp_path}/"))
    assert falso.read_text() != texto
    subprocess.run([sys.executable, "-I", str(hook)], check=True)
    assert log.read_text().splitlines()[-1] == "hook\tsystemctl\tis-active "


@linux
def test_rodar_recusa_fora_da_caixa():
    r = subprocess.run([sys.executable, str(CONTRATO / "rodar.py"), "casos"], capture_output=True, text=True)
    assert r.returncode == 1 and "só dentro da caixa" in r.stderr


# ------------------------------------------------------------------ versão retida (packages/gros-repos/montar)

def distro(tmp_path, versao=None):
    texto = (RAIZ / "distro.conf").read_text(encoding="utf-8")
    if versao:
        texto = re.sub(r"(?m)^versao_aprovada = .*$", f"versao_aprovada = {versao}", texto)
    (tmp_path / "distro.conf").write_text(texto, encoding="utf-8")
    return texto


def montar(tmp_path, versao=None):
    distro(tmp_path, versao)
    pac = tmp_path / "pac"
    (pac / "DEBIAN").mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["bash", str(RAIZ / "packages/gros-repos/montar"), str(pac), str(tmp_path)], capture_output=True, text=True)
    return r, pac / "etc/apt/preferences.d"


def test_versao_aprovada_escrita_direito():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "distro.conf", encoding="utf-8")
    assert re.fullmatch(r"\d+(\.\d+)+-\d+", cp["claude"]["versao_aprovada"])
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", cp["claude"]["aprovada_em"])


@linux
@pytest.mark.parametrize("ruim", ["2.1.*", "*", "", "2.1.352-1 firefox"])
def test_versao_com_curinga_nao_monta_o_pacote(tmp_path, ruim):
    r, _ = montar(tmp_path, ruim or " ")
    assert r.returncode != 0 and "versao_aprovada inválida" in r.stderr


@pytest.mark.skipif(not shutil.which("apt-cache"), reason="sem apt")
def test_apt_segura_na_aprovada_e_solta_quando_o_numero_muda(tmp_path):
    """O apt de verdade, com as preferências do pacote na ordem em que ele as lê e uma lista de pacotes de mentira."""
    r, prefs = montar(tmp_path, "2.0.0-1")
    assert r.returncode == 0, r.stderr
    shutil.copy(RAIZ / "packages/gros-repos/raiz/etc/apt/preferences.d/gros-fornecedores", prefs)
    listas = tmp_path / "listas"
    (listas / "partial").mkdir(parents=True)
    (tmp_path / "fontes").write_text("deb [trusted=yes arch=amd64] https://downloads.claude.ai/claude-code/apt/stable stable main\n")
    nome = "downloads.claude.ai_claude-code_apt_stable_dists_stable_"

    def candidato(*versoes, instalada=None):
        (listas / (nome + "Release")).write_text("Origin: Anthropic\nSuite: stable\nCodename: stable\nComponents: main\nArchitectures: amd64\n")
        (listas / (nome + "main_binary-amd64_Packages")).write_text("".join(
            f"Package: claude-code\nVersion: {v}\nArchitecture: amd64\nFilename: x_{v}.deb\nSize: 1\nSHA256: {'0' * 64}\nDescription: x\n\n" for v in versoes))
        (tmp_path / "status").write_text(f"Package: claude-code\nStatus: install ok installed\nMaintainer: x\nArchitecture: amd64\n"
                                         f"Version: {instalada}\nDescription: x\n\n" if instalada else "")
        op = {"Dir::Etc::SourceList": tmp_path / "fontes", "Dir::Etc::SourceParts": "/dev/null", "Dir::Etc::Preferences": "/dev/null",
              "Dir::Etc::PreferencesParts": prefs, "Dir::State::Lists": listas, "Dir::State::status": tmp_path / "status",
              "Dir::Cache": tmp_path / "cache", "APT::Architecture": "amd64"}
        t = subprocess.run(["apt-cache", *[x for k, v in op.items() for x in ("-o", f"{k}={v}")], "policy", "claude-code"],
                           capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}).stdout
        return re.search(r"Candidate: (\S+)", t).group(1)

    assert candidato("1.0.0-1", "2.0.0-1", "3.0.0-1") == "2.0.0-1"
    assert candidato("2.0.0-1", "3.0.0-1", instalada="1.0.0-1") == "2.0.0-1"
    assert candidato("1.0.0-1", "3.0.0-1", instalada="1.0.0-1") == "1.0.0-1", "a aprovada sumiu: não troca calada"
    assert candidato("1.0.0-1", "3.0.0-1") == "3.0.0-1", "a aprovada sumiu: máquina nova não fica sem candidata"
    assert candidato("2.0.0-1", "3.0.0-1", instalada="3.0.0-1") == "3.0.0-1", "urgência instalada à mão não volta"
    assert montar(tmp_path, "3.0.0-1")[0].returncode == 0
    assert candidato("2.0.0-1", "3.0.0-1", instalada="2.0.0-1") == "3.0.0-1"
    (prefs / "gros-claude-code").unlink()
    assert candidato("2.0.0-1", "9.0.0-1", instalada="2.0.0-1") == "9.0.0-1", "contraprova: sem o arquivo, sobe sozinha"


# ------------------------------------------------------------------ quem mantém: prazo e doctor

def carregar_checar():
    m = types.ModuleType("checar_forn")
    arq = RAIZ / "tools" / "checar-fornecedores.py"
    m.__file__ = str(arq)
    exec(compile(arq.read_text(encoding="utf-8"), str(arq), "exec"), m.__dict__)
    return m


def policy(candidato, *versoes):
    return f"claude-code:\n  Installed: (none)\n  Candidate: {candidato}\n  Version table:\n" + "".join(
        f"     {v} 50\n         50 https://downloads.claude.ai/claude-code/apt/stable stable/main amd64 Packages\n" for v in versoes)


def test_checar_fornecedores_cobra_a_retencao(tmp_path, monkeypatch, capsys):
    import time
    m = carregar_checar()
    (tmp_path / "distro.conf").write_text("[claude]\nversao_aprovada = 2.0-1\naprovada_em = 2026-01-01\n")
    monkeypatch.setattr(m, "RAIZ", tmp_path)
    dia = lambda n: time.mktime((2026, 1, 1 + n, 12, 0, 0, 0, 0, -1))
    assert m.conferir_retencao(policy("2.0-1", "2.0-1", "1.0-1"), dia(90)) == 0, "sem versão nova, não há o que aprovar"
    assert m.conferir_retencao(policy("2.0-1", "3.0-1", "2.0-1"), dia(3)) == 0
    assert m.conferir_retencao(policy("2.0-1", "3.0-1", "2.0-1"), dia(20)) == 1
    assert m.conferir_retencao(policy("3.0-1", "3.0-1", "2.0-1"), dia(3)) == 1, "a retenção não pegou"
    assert m.conferir_retencao(policy("3.0-1", "3.0-1", "1.0-1"), dia(3)) == 1 and "sumiu" in capsys.readouterr().out


@pytest.mark.parametrize("dpkg,estado", [("installed 2.0-1", "ok"), ("installed 3.0-1", "aviso"), (None, None), ("config-files 2.0-1", None)])
def test_doctor_avisa_versao_nao_aprovada(tmp_path, dpkg, estado):
    d = tmp_path / "etc/apt/preferences.d"
    d.mkdir(parents=True)
    (d / "gros-claude-code").write_text("Package: claude-code\nPin: version 2.0-1\nPin-Priority: 500\n")
    gros = types.SimpleNamespace(ajuste=lambda n, p: str(tmp_path), saida=lambda cmd: dpkg)
    assert carregar("retencao_cli", RAIZ / "tools/gros/cli/doctor_claude_code.py").registrar(None, gros) == []
    linhas = list(gros.CHECAGENS_EXTRAS[0]())
    assert [l[0] for l in linhas] == ([estado] if estado else [])


def test_make_contrato_existe():
    assert (RAIZ / "Makefile").read_text(encoding="utf-8").rstrip().endswith("-include mk/*.mk")
    assert "tests/contrato-claude-code.sh" in (RAIZ / "mk" / "k03.mk").read_text(encoding="utf-8")
