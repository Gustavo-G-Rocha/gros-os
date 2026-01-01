"""A base do gros-mcp que as ferramentas novas usam (agent/mcp/LEIA-ME.md, ADR 0011): descoberta dos módulos, snapshot por
classe, valor anterior, tarefa longa, confirmação, pendência, piso que só prepara, imagem, campo de conteúdo, parada de
emergência no meio e histórico único. Um servidor de teste acrescenta ferramentas de exemplo às de verdade."""
import base64
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

from mcp_cliente import Cliente
from test_mcp import FALSOS, GROS_CLI, RAIZ, _escrever, _pos, amb, cli, hook, journal, log, mudancas, ok, registros  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
SERVIDOR = '''
import sys
sys.path[:0] = [{mcp!r}, {agente!r}]
import classificar
from gros_mcp import servidor
from gros_mcp.registro import ErroFerramenta, booleano, conteudo, ferramenta, inteiro, texto

def teste(nome, classe, props=None, **extra):
    classificar.MCP_GROS[nome] = classe
    return ferramenta(nome, "Teste", "Ferramenta de teste.", classe, props, **extra)

X = {{"x": texto("Algo.", maximo=200), "caminho": texto("Caminho.", maximo=200)}}

@teste("ex_outro", "outro", X)
def _(a, ctx):
    ctx.mudar(["toque", a["x"]])
    return {{"resumo": "tocou " + a["x"]}}

@teste("ex_sistema", "sistema", X)
def _(a, ctx):
    ctx.mudar(["toque", a["x"]])
    return {{}}

@teste("ex_usuario", "sistema", X, so_usuario=True)
def _(a, ctx):
    if a["x"] != "esqueci":
        ctx.guardar_anterior({{"cor": "azul"}})
    ctx.mudar(["toque", a["x"]])
    return {{"resumo": "cor " + a["x"]}}

@teste("ex_misto", "sistema", X)
def _(a, ctx):
    ctx.guardar_anterior({{"cor": "azul"}})
    ctx.mudar(["toque", "conta"], snapshot=False)
    ctx.mudar(["toque", "sistema"], root=a["x"] == "root")
    return {{}}

@teste("ex_tarefa", "outro", {{"acao": texto("Ação.", maximo=9), "comando": texto("Comando.", maximo=300),
                              "pasta": texto("Pasta.", maximo=200)}})
def _(a, ctx):
    return ctx.tarefa(a["acao"], "teste-{marca}", ["sh", "-c", a["comando"]] if "comando" in a else None, memoria="200M",
                      env={{"COR": "verde e azul"}}, limite_s=120, pasta=a.get("pasta"))

@teste("ex_confirma", "outro", {{"chave": texto("Chave.", maximo=20)}})
def _(a, ctx):
    if not ctx.confirmar("Apagar o banco <b>?", "some com $(tudo) & <i>mais</i>", a["chave"]):
        raise ErroFerramenta("não fiz: " + ctx.resposta)
    ctx.mudar(["toque", "apagou"])
    return {{}}

@teste("ex_piso", "piso", X)
def _(a, ctx):
    if a["x"] == "tenta":
        ctx.mudar(["toque", "piso"])
    if a["x"] == "root":
        ctx.rodar(["toque", "piso"], root=True)
    if a["x"] != "nada":
        ctx.pendencia("enviar a branch", a["x"], [["git", "push", "origin", a["x"]], ["gh", "pr", "create"]])
    return {{"resumo": "envio preparado"}}

@teste("ex_imagem", "leitura", X)
def _(a, ctx):
    ctx.imagem(open(a["x"], "rb").read())
    return {{"largura": 1}}

@teste("ex_conteudo", "outro", {{"nome": texto("Nome.", maximo=20), "corpo": conteudo("Corpo.", maximo=200)}})
def _(a, ctx):
    ctx.antes_de_mudar("grava " + a["nome"])
    return {{"recebido": a["corpo"]}}

@teste("ex_lento", "outro")
def _(a, ctx):
    ctx.mudar(["sleep", "61.5"], timeout=100)
    ctx.mudar(["toque", "depois"])
    return {{}}

@teste("ex_erro", "outro")
def _(a, ctx):
    raise ErroFerramenta("o programa disse: token=abcdef123456")

sys.exit(servidor.main([]))
'''

SYSTEMD_RUN = r'''echo "$*" >> "$TESTE/systemd-run.log"
[ -n "$MUDO" ] && exit 1
[ -n "$SEM_SYSTEMD" ] && { echo "Failed to connect to user scope bus" >&2; exit 1; }
for a in "$@"; do case "$a" in --) break ;; --unit=*) u="${a#--unit=}" ;; --property=StandardOutput=append:*) l="${a#--property=StandardOutput=append:}" ;;
  --property=ExecStopPost=*) f="${a#--property=ExecStopPost=}" ;; --working-directory=*) w="${a#--working-directory=}" ;; esac; done
while [ "$1" != -- ]; do shift; done; shift
( cd "$w"; setsid "$@" >> "$l" 2>&1 & p=$!; echo $p > "$TESTE/$u.pid"; wait $p; c=$?
  r=success; e=exited; [ $c -gt 128 ] && e=killed; [ $c -gt 0 ] && [ $c -lt 128 ] && r=exit-code; [ -n "$SEM_RAM" ] && r=oom-kill
  SERVICE_RESULT=$r EXIT_CODE=$e EXIT_STATUS=$c sh -c "$f"; rm "$TESTE/$u.pid" ) > /dev/null 2>&1 &
sleep 0.1'''
SYSTEMCTL = r'''for a in "$@"; do last=$a; done
case "$*" in *gros-tarefa-*) p="$TESTE/$last.pid"
  case " $* " in
    *" show "*) if [ -f "$p" ]; then printf 'ActiveState=active\nMemoryCurrent=2097152\n'; else echo ActiveState=inactive; fi ;;
    *" stop "*) echo "systemctl $*" >> "$TESTE/systemctl.log"; [ -f "$p" ] && kill -s TERM -- "-$(cat "$p")"
                for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do [ -f "$p" ] || break; sleep 0.1; done ;;
  esac; exit 0 ;;
esac
''' + FALSOS["systemctl"]


@pytest.fixture
def base(amb):
    """amb com o servidor de teste, um systemd de mentira que roda de verdade em segundo plano e uma marca só deste teste."""
    marca = uuid.uuid4().hex[:10]
    t = amb["t"]
    _escrever(t / "bin" / "toque", 'echo "$*" >> "$TESTE/toque.log"')
    _escrever(t / "bin" / "systemd-run", SYSTEMD_RUN)
    _escrever(t / "bin" / "systemctl", SYSTEMCTL)
    arq = t / "servidor.py"
    arq.write_text(SERVIDOR.format(mcp=str(RAIZ / "agent" / "mcp"), agente=str(RAIZ / "agent"), marca=marca), encoding="utf-8")
    amb["env"].update(GROS_MARCA_MCP=f"GROS_TESTE_{marca}=1", GROS_REGISTRO_ANTIGO=str(t / "antigo.jsonl"))
    abertos = []

    def abrir(**env):
        c = Cliente(env=dict(amb["env"], **env), servidor=str(arq))
        c.iniciar()
        abertos.append(c)
        return c
    yield {**amb, "abrir": abrir, "marca": marca, "servidor": arq}
    for c in abertos:
        c.fechar()
    subprocess.run(["pkill", "-KILL", "-f", marca], capture_output=True)


def pendencias(amb):
    import registro
    return registro.pendencias(registros(amb))


# ====================================================================== registro das ferramentas

def test_todo_modulo_da_pasta_carrega_sozinho():
    from gros_mcp import ferramentas, registro, servidor
    servidor.carregar()
    assert ferramentas.FALHAS == {}
    pasta = Path(ferramentas.__file__).parent
    assert {f.funcao.__module__.rsplit(".", 1)[-1] for f in registro.REGISTRO.values()} == {p.stem for p in pasta.glob("[!_]*.py")}


@pytest.fixture
def pacote(tmp_path):
    """Uma cópia do gros_mcp, para acrescentar módulo sem tocar no repositório; roda num processo próprio."""
    import shutil
    shutil.copytree(RAIZ / "agent" / "mcp" / "gros_mcp", tmp_path / "agent" / "mcp" / "gros_mcp", ignore=shutil.ignore_patterns("__pycache__"))
    for nome in ("classificar.py", "registro.py", "ganchos.py"):
        shutil.copy(RAIZ / "agent" / nome, tmp_path / "agent" / nome)

    def rodar(codigo):
        r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(tmp_path / 'agent' / 'mcp')!r})\n" + codigo],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout, r.stderr
    return tmp_path / "agent" / "mcp" / "gros_mcp" / "ferramentas", rodar


def test_modulo_novo_entra_sozinho_na_area_certa_e_o_quebrado_nao_derruba(pacote):
    pasta, rodar = pacote
    novo = 'from ..registro import ferramenta\n@ferramenta("hw_gpu_teste", "GPU", "Mede a GPU.", "leitura")\ndef f(a, ctx):\n    return {}\n'
    antigo = pasta / "hardware_placas.py"                               # o dono de hw_gpu_teste dá lugar a um módulo novo
    tirou = antigo.read_text(encoding="utf-8").count("\n@ferramenta(")
    antigo.unlink()
    (pasta / "hardware_gpu.py").write_text(novo, encoding="utf-8")
    (pasta / "ros_ruim.py").write_text(novo.replace("hw_gpu_teste", "ros_meio_pronto") + "import sys\nsys.exit(3)\n", encoding="utf-8")
    (pasta / "_ajuda.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
    out, err = rodar("from gros_mcp import servidor, registro, doc\nservidor.carregar()\n"
                     "print(len(registro.REGISTRO)); print(registro.REGISTRO['hw_gpu_teste'].area); print('ros_meio_pronto' in registro.REGISTRO)\n"
                     "print(registro.conferir_registro()); print(doc.markdown())")
    linhas = out.splitlines()
    from test_mcp import quantas
    assert linhas[:3] == [str(quantas() - tirou + 1), "hardware", "False"]
    assert "ros_ruim.py não carregou" in linhas[3] and "ros_ruim.py" in err
    hw = out.split("## Hardware")[1].split("\n## ")[0]
    assert "`hw_gpu_teste`" in hw and "`hw_inventario`" in hw            # dois arquivos, uma área


def test_area_que_a_documentacao_nao_conhece_e_acusada(pacote):
    pasta, rodar = pacote
    (pasta / "cozinha.py").write_text('from ..registro import ferramenta\n@ferramenta("cafe_passar", "Café", "Passa.", "leitura")\ndef f(a, ctx):\n    return {}\n', encoding="utf-8")
    assert "cafe_passar: a área 'cozinha'" in rodar("from gros_mcp import servidor, registro\nservidor.carregar()\nprint(registro.conferir_registro())")[0]


def test_o_exemplo_do_leia_me_funciona(pacote):
    pasta, rodar = pacote
    codigo = re.search(r"```python\n(.*?)```", (RAIZ / "agent/mcp/LEIA-ME.md").read_text(encoding="utf-8"), re.S).group(1)
    (pasta / "ros_mapa.py").write_text(codigo, encoding="utf-8")
    out, _ = rodar("from gros_mcp import servidor, registro, ferramentas\nservidor.carregar()\nassert ferramentas.FALHAS == {}\n"
                   "print(registro.conferir_registro(), registro.REGISTRO['mapa_gravar'].classe)")
    assert out.strip() == "[] outro"


def test_tools_list_passa_pelo_filtro_do_portao(monkeypatch):
    """É por aqui que o perfil Dev (k21) esconde a escrita; vale nas duas eras do protocolo."""
    from gros_mcp import portao, servidor
    meta = {"_meta": {servidor.M_VERSAO: "2026-07-28", servidor.M_CAPACIDADES: {}}}
    s = servidor.Servidor()
    s.initialize({"protocolVersion": "2025-11-25"})
    monkeypatch.setattr(portao, "visiveis", list)                      # como na pasta do Operador
    todas = len(s.despachar("tools/list", {})["tools"])
    monkeypatch.setattr(portao, "visiveis", lambda fs: [f for f in fs if f.tipo == "leitura"])
    for params in ({}, meta):
        nomes = {t["name"] for t in s.despachar("tools/list", params)["tools"]}
        assert "sistema_estado" in nomes and "pacote_instalar" not in nomes and len(nomes) < todas


# ====================================================================== snapshot por classe e valor anterior

def test_snapshot_so_na_classe_que_muda_o_sistema(base):
    c = base["abrir"]()
    r = ok(c.chamar("ex_outro", {"x": "a"}))
    assert r["snapshot"]["estado"] == "dispensado" and not log(base, "snaps.log") and log(base, "toque.log") == "a\n"
    assert mudancas(base)[0]["classe"] == "outro" and mudancas(base)[0]["resumo"] == "tocou a" and "escopo" not in mudancas(base)[0]
    assert ok(c.chamar("ex_sistema", {"x": "b"}))["snapshot"]["estado"] == "criado"
    assert log(base, "snaps.log").count("\n") == 1


def test_caminho_do_sistema_num_argumento_traz_o_snapshot_de_volta(base):
    r = ok(base["abrir"]().chamar("ex_outro", {"x": "a", "caminho": "/etc/hosts"}))
    assert r["snapshot"]["estado"] == "criado" and mudancas(base)[0]["classe"] == "sistema"


def test_so_usuario_guarda_o_valor_anterior_e_nao_tira_snapshot(base):
    c = base["abrir"]()
    r = ok(c.chamar("ex_usuario", {"x": "verde"}))
    assert r["snapshot"]["estado"] == "dispensado" and not log(base, "snaps.log")
    m = mudancas(base)[0]
    assert m["anterior"] == {"cor": "azul"} and m["escopo"] == "usuario"
    r = c.chamar("ex_usuario", {"x": "esqueci"})                     # erro de quem escreveu a ferramenta: não muda nada
    assert r["isError"] and "guardar_anterior" in r["content"][0]["text"] and log(base, "toque.log") == "verde\n"
    s = subprocess.run([sys.executable, str(GROS_CLI), "changes", "show", "ag-" + m["id"]], env=base["env"], capture_output=True, text=True)
    assert '"cor": "azul"' in s.stdout and "não cobre" in s.stdout, s.stdout + s.stderr


def test_passo_na_conta_e_passo_no_sistema_na_mesma_chamada_tem_snapshot_e_undo(base):
    r = ok(base["abrir"]().chamar("ex_misto", {"x": "a"}))
    assert r["snapshot"]["estado"] == "criado" and log(base, "snaps.log").count("\n") == 1
    m = mudancas(base)[0]
    assert m["anterior"] == {"cor": "azul"} and m["snapshot_antes"] == 42 and "escopo" not in m
    s = subprocess.run([sys.executable, str(GROS_CLI), "changes", "show", "ag-" + m["id"]], env=base["env"], capture_output=True, text=True)
    assert "voltar a raiz inteira ao snapshot 42" in s.stdout and "não cobre" not in s.stdout, s.stdout + s.stderr


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="root não precisa do sudo")
def test_passo_ja_feito_vai_para_o_historico_mesmo_se_o_seguinte_pedir_senha(base):
    r = base["abrir"](SUDO_SENHA="sudo-rs: interactive authentication is required").chamar("ex_misto", {"x": "root"})
    texto = r["content"][0]["text"]
    assert r["isError"] and "já mudou" in texto and "Nada foi feito" not in texto and log(base, "toque.log") == "conta\n"
    assert [(m["resultado"], m["comandos"]) for m in mudancas(base)] == [("falhou", ["toque conta"])]
    assert f"[registro ag-{mudancas(base)[0]['id']}]" in texto


@pytest.fixture
def gravado(monkeypatch, tmp_path):
    """O registro.py de verdade, dentro deste processo: devolve as linhas do arquivo, em bytes."""
    from gros_mcp import auditoria
    monkeypatch.setenv("GROS_ESTADO_AGENTE", str(tmp_path / "agente"))
    monkeypatch.setattr(auditoria.registro, "DIR_SISTEMA", str(tmp_path / "registro"))
    monkeypatch.setattr(auditoria.registro, "SOCK", str(tmp_path / "sem.sock"))
    return lambda: [l for p in sorted(tmp_path.glob("*/*.jsonl")) for l in p.read_bytes().splitlines(keepends=True)]


@pytest.mark.parametrize("letra", ["a", "€", "😀", '"'])
def test_a_linha_do_historico_cabe_no_registro_do_root(gravado, letra):
    """O limite de lá é em bytes, e linha recusada iria para a reserva, que o agente consegue alterar."""
    from types import SimpleNamespace
    from gros_mcp import auditoria, servidor
    for valor in ({"v": [letra * 400] * 4}, {"v": [1] * 2400}, {"v": [letra * 2000] * 3}, {"v": [letra * 480] * 10}):
        ctx = SimpleNamespace()
        servidor.Contexto.guardar_anterior(ctx, valor)
        assert auditoria.anotar("t", "sistema", {"x": letra * 900, "motivo": letra * 900}, "falhou", letra * 900, letra * 900,
                                {"estado": "dispensado", "detalhe": "só muda a conta do usuário"}, [letra * 900] * 12, 1.0, ctx.anterior)
        assert len(gravado()[-1]) <= auditoria.registro.MAX_LINHA
        r = json.loads(gravado()[-1])
        assert r["anterior"] == valor or "bytes: grande demais" in r["anterior"]
        assert re.fullmatch(r"… e mais \d+", r["comandos"][-1]) and len(r["comandos"]) > 1


def test_tema_e_servico_do_usuario_guardam_o_anterior(amb):
    c = Cliente(env=dict(amb["env"], WAYLAND_DISPLAY="wayland-0"))
    c.iniciar()
    ok(c.chamar("tema_aplicar", {"modo": "claro"}))
    ok(c.chamar("servico_controlar", {"unidade": "syncthing", "acao": "restart", "escopo": "usuario"}))
    ok(c.chamar("servico_controlar", {"unidade": "postgresql", "acao": "restart"}))
    c.fechar()
    assert [m.get("anterior") for m in mudancas(amb)] == [
        {"modo": "escuro"}, {"unidade": "syncthing.service", "ativo": "active", "habilitado": "enabled"}, None]


# ====================================================================== campo de conteúdo, imagem, erro

def test_campo_de_conteudo_aceita_linhas_e_nao_vai_para_o_historico(base):
    c = base["abrir"]()
    corpo = "primeira linha\n\tsegunda\n"
    r = c.chamar("ex_conteudo", {"nome": "a.txt", "corpo": corpo})
    assert ok(r)["recebido"] == corpo
    assert "segunda" not in json.dumps(registros(base)) + json.dumps(journal(base)) and "caracteres)" in mudancas(base)[0]["alvo"]
    hook(base, "auditoria", _pos("ex_conteudo", {"nome": "a.txt", "corpo": corpo}, r, tool_response="sem id"))
    assert "segunda" not in json.dumps(registros(base)) + json.dumps(journal(base))
    for args in ({"nome": "a\nb", "corpo": "x"}, {"nome": "a", "corpo": "x\u202ey"}, {"nome": "a", "corpo": "\x1b[2J"}):
        assert c.chamar("ex_conteudo", args)["content"][0]["text"].startswith("Entrada inválida"), args


@pytest.mark.parametrize("moderno", [False, True])
def test_imagem_no_resultado_nas_duas_eras(base, moderno):
    (base["t"] / "f.png").write_bytes(PNG)
    c = base["abrir"]()
    r = c.chamar("ex_imagem", {"x": str(base["t"] / "f.png")}, moderno=moderno)
    assert [b["type"] for b in r["content"]] == ["text", "image"] and json.loads(r["content"][0]["text"]) == {"largura": 1}
    assert base64.b64decode(r["content"][1]["data"]) == PNG and r["content"][1]["mimeType"] == "image/png"
    assert "structuredContent" not in r and r["isError"] is False
    (base["t"] / "f.txt").write_text("não sou imagem")
    assert "não é PNG" in c.chamar("ex_imagem", {"x": str(base["t"] / "f.txt")}, moderno=moderno)["content"][0]["text"]


def test_credencial_na_mensagem_de_erro_sai_apagada(base):
    t = base["abrir"]().chamar("ex_erro")["content"][0]["text"]
    assert "abcdef123456" not in t and "***" in t and t.endswith("[nada mudou]")


# ====================================================================== tarefa longa

def _ate(condicao, segundos=15):
    fim = time.monotonic() + segundos
    while not condicao() and time.monotonic() < fim:
        time.sleep(0.1)
    return condicao()


def _vivos(marca):
    return subprocess.run(["pgrep", "-f", marca], capture_output=True, text=True).stdout.split()


def _roteiro_da_tarefa(c, marca, historico):
    """O mesmo com o systemd de mentira e com o de verdade."""
    assert ok(c.chamar("ex_tarefa", {"acao": "estado"}))["estado"] == "nunca_rodou"
    comando = f"echo cor=$COR; echo 'custa $COR e ${{COR}}'; (sleep 300; : {marca}) & sleep 300; : {marca}"
    t0 = time.monotonic()
    r = ok(c.chamar("ex_tarefa", {"acao": "iniciar", "comando": comando}))
    assert time.monotonic() - t0 < 2 and r["em_andamento"] is True and r["rodando"] is True and r["memoria_mb"] is not None
    assert r["saida"] == ["cor=verde e azul", "custa $COR e ${COR}"], r
    assert historico()[-1]["resultado"] == "andamento" and Path(r["log"]).stat().st_mode & 0o777 == 0o600
    assert len(_vivos(marca)) >= 2
    de_novo = c.chamar("ex_tarefa", {"acao": "iniciar", "comando": "true"})
    assert de_novo["isError"] and "já está rodando" in de_novo["content"][0]["text"]
    n, r_log = len(historico()), r["log"]
    assert ok(c.chamar("ex_tarefa", {"acao": "estado"}))["registro"] is None and len(historico()) == n
    p = ok(c.chamar("ex_tarefa", {"acao": "parar"}))
    assert p["estado"] == "parada" and p["rodando"] is False and p["registro"] and not _vivos(marca)      # os netos também
    assert ok(c.chamar("ex_tarefa", {"acao": "parar"}))["registro"] is None                # nada a parar: nada mudou
    r = c.chamar("ex_tarefa", {"acao": "iniciar", "comando": "echo sem disco >&2; exit 7"})
    assert r["isError"] and "código 7" in r["content"][0]["text"] and "sem disco" in r["content"][0]["text"]
    ok(c.chamar("ex_tarefa", {"acao": "iniciar", "comando": "sleep 1; echo feito"}))
    assert _ate(Path(r_log).with_suffix(".fim").exists)
    e = ok(c.chamar("ex_tarefa", {"acao": "estado"}))
    assert e["estado"] == "terminou" and e["codigo"] == "0" and e["saida"] == ["feito"] and e["fim"]


def test_tarefa_longa(base):
    _roteiro_da_tarefa(base["abrir"](), base["marca"], lambda: mudancas(base))
    chamada = log(base, "systemd-run.log").splitlines()[0]
    for x in ("--user --collect", "--property=MemoryMax=200M", "--property=MemorySwapMax=0", "--property=RuntimeMaxSec=120", "--setenv=COR ", "--expand-environment=no"):
        assert x in chamada, chamada
    assert "verde e azul" not in chamada


@pytest.mark.parametrize("fim,meta,durou,estado", [
    ("timeout killed KILL", {"parada": True, "limite_s": 60}, 10, "parada"), ("timeout killed KILL", {"limite_s": 60}, 10, "parada"),
    ("timeout killed KILL", {"limite_s": None}, 999, "parada"), ("timeout killed TERM", {"limite_s": 60}, 61, "tempo_esgotado"),
    ("timeout killed KILL", {"limite_s": 60}, 65, "tempo_esgotado"), ("oom-kill killed KILL", {"parada": True}, 5, "sem_memoria"),
    ("success killed TERM", {"parada": True}, 5, "parada"), ("exit-code exited 3", {}, 5, "falhou")])
def test_parar_quem_ignora_o_sinal_nao_e_tempo_esgotado(monkeypatch, tmp_path, fim, meta, durou, estado):
    from gros_mcp import tarefas
    monkeypatch.setenv("GROS_ESTADO_AGENTE", str(tmp_path))
    (tmp_path / "tarefas").mkdir()
    (tmp_path / "tarefas" / "t.fim").write_text(fim + "\n")
    inicio = tarefas.registro.agora_iso(time.time() - durou)
    assert tarefas._como_acabou("t", {"inicio": inicio, **meta}) == (estado, fim.split()[2])


def test_tarefa_que_nao_abre_diz_por_que(base):
    r = base["abrir"]().chamar("ex_tarefa", {"acao": "iniciar", "comando": "true", "pasta": "/nao/existe"})
    assert "a pasta /nao/existe não existe" in r["content"][0]["text"] and r["content"][0]["text"].endswith("[nada mudou]")
    assert not log(base, "systemd-run.log") and not mudancas(base)
    _escrever(base["t"] / "bin" / "journalctl", 'case "$*" in *--user-unit=gros-tarefa-*) echo "sh: Exec format error" ;; esac')
    r = base["abrir"](MUDO="1").chamar("ex_tarefa", {"acao": "iniciar", "comando": "true"})
    assert "Exec format error" in r["content"][0]["text"], r
    _escrever(base["t"] / "bin" / "journalctl", "true")
    r = base["abrir"](MUDO="1").chamar("ex_tarefa", {"acao": "iniciar", "comando": "true"})
    assert "código 1, sem explicação do systemd" in r["content"][0]["text"], r


def _systemd_do_usuario():
    try:
        return subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@pytest.mark.skipif(os.name != "posix" or not _systemd_do_usuario(), reason="precisa do systemd do usuário rodando")
def test_tarefa_longa_no_systemd_de_verdade(base):
    for nome in ("systemd-run", "systemctl"):
        (base["t"] / "bin" / nome).unlink()
    c = base["abrir"](XDG_RUNTIME_DIR=os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    _roteiro_da_tarefa(c, base["marca"], lambda: mudancas(base))
    r = ok(c.chamar("ex_tarefa", {"acao": "iniciar", "comando": "sleep 0.8; exec python3 -c 'x = bytearray(900 << 20); print(len(x))'"}))
    assert _ate(Path(r["log"]).with_suffix(".fim").exists, 40)
    e = ok(c.chamar("ex_tarefa", {"acao": "estado"}))
    assert e["estado"] == "sem_memoria", e
    teimosa = f"trap '' TERM; while :; do sleep 0.2; done; : {base['marca']}"
    ok(c.chamar("ex_tarefa", {"acao": "iniciar", "comando": teimosa}))
    e = ok(c.chamar("ex_tarefa", {"acao": "parar"}))
    assert e["estado"] == "parada" and not _vivos(base["marca"]), e


@pytest.mark.skipif(os.name != "posix" or not _systemd_do_usuario(), reason="precisa do systemd do usuário rodando")
def test_limite_de_tempo_e_programa_quebrado_no_systemd_de_verdade(monkeypatch, tmp_path):
    from gros_mcp import tarefas
    from gros_mcp.registro import ErroFerramenta
    monkeypatch.setenv("GROS_ESTADO_AGENTE", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    nome = "teste-" + uuid.uuid4().hex[:10]
    tarefas.iniciar(nome, ["sh", "-c", "trap '' TERM; while :; do sleep 0.2; done"], "200M", limite_s=1)
    assert _ate(lambda: not tarefas.estado(nome)["rodando"]) and tarefas.estado(nome)["estado"] == "tempo_esgotado", tarefas.estado(nome)
    quebrado = tmp_path / "quebrado"
    quebrado.write_bytes(b"\x7fELF nada")
    quebrado.chmod(0o755)
    with pytest.raises(ErroFerramenta) as e:
        tarefas.iniciar(nome + "b", [str(quebrado)], "200M")
    print(e.value)
    assert "quebrado" in str(e.value) and "sem explicação" not in str(e.value), str(e.value)


def test_tarefa_sem_systemd_e_sem_memoria(base):
    c = base["abrir"](SEM_SYSTEMD="1")
    r = c.chamar("ex_tarefa", {"acao": "iniciar", "comando": "true"})
    assert r["isError"] and "não consegui abrir a tarefa" in r["content"][0]["text"]
    assert ok(c.chamar("ex_tarefa", {"acao": "estado"}))["estado"] == "falhou"
    c = base["abrir"](SEM_RAM="1")
    ok(c.chamar("ex_tarefa", {"acao": "iniciar", "comando": "sleep 0.8; exit 137"}))
    assert _ate(lambda: ok(c.chamar("ex_tarefa", {"acao": "estado"}))["estado"] == "sem_memoria")


# ====================================================================== parada de emergência

def _parada(base):
    """`gros agent stop` com um sudo que repassa e sem pkill de verdade (ele derrubaria o Claude de quem roda a suíte)."""
    _escrever(base["t"] / "bin" / "sudo", 'while [ "${1#-}" != "$1" ]; do shift; done; exec "$@"')
    _escrever(base["t"] / "bin" / "pkill", "exit 1")
    _escrever(base["t"] / "bin" / "pgrep", "exit 1")
    env = dict(base["env"], GROS_LIB=str(base["t"] / "nada"), GROS_NOTIFY_CMD="true", GROS_MARCA_AGENTE=f"X{base['marca']}=1")
    return subprocess.run([sys.executable, str(GROS_CLI), "agent", "stop"], env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)


def test_parada_derruba_o_programa_do_servidor_e_nada_mais_roda(base):
    c, resposta = base["abrir"](), []
    fio = threading.Thread(target=lambda: resposta.append(c.chamar("ex_lento")))
    fio.start()
    assert _ate(lambda: subprocess.run(["pgrep", "-f", "sleep 61[.]5"], capture_output=True).returncode == 0)
    t0 = time.monotonic()
    r = _parada(base)
    fio.join(20)
    assert r.returncode == 0 and resposta and time.monotonic() - t0 < 10, r.stderr
    assert resposta[0]["isError"] and "parada de emergência" in resposta[0]["content"][0]["text"]
    assert not log(base, "toque.log")
    assert "stop --no-block gros-tarefa-*.service" in log(base, "systemctl.log")


def test_parada_acha_o_programa_do_servidor_pela_marca_dele(monkeypatch):
    """Sem o ajudante `parar`, que no teste roda como o mesmo usuário e o derrubaria de qualquer jeito."""
    import operar
    nome = "GROS_TESTE_" + uuid.uuid4().hex[:10]
    monkeypatch.setattr(operar, "MARCA_MCP", f"{nome}=1".encode())
    monkeypatch.setattr(operar, "MARCA_AGENTE", f"X{nome}=1".encode())
    ps = [subprocess.Popen(["sleep", "30"], env={"PATH": "/usr/bin:/bin", **e}) for e in ({nome: "1"}, {f"X{nome}": "1"}, {nome: "10"}, {})]
    try:
        assert sorted(operar.processos_do_agente(os.getuid())) == sorted(p.pid for p in ps[:2])
    finally:
        for p in ps:
            p.kill()
            p.wait()


def test_parada_deixa_o_apt_terminar(base):
    c = base["abrir"](GROS_MCP_LIMITE_S="1", APT_DEMORA="4")
    assert ok(c.chamar("pacote_instalar", {"pacotes": ["htop"]}))["em_andamento"] is True
    assert _parada(base).returncode == 0 and "terminou" not in log(base, "apt.log")
    assert _ate(lambda: "terminou" in log(base, "apt.log"), 20)


def test_ajudante_do_root_derruba_so_o_que_tem_a_marca(base):
    """No sistema é o root que roda o `parar`; aqui, sem root, ele só alcança os processos deste usuário."""
    nome = f"GROS_TESTE_{base['marca']}"
    teimoso = subprocess.Popen(["sh", "-c", "trap '' TERM; while :; do sleep 0.2; done"], env={**os.environ, nome: "1"})
    alheio = subprocess.Popen(["sleep", "60"], env={**os.environ, nome: "10"})
    try:
        time.sleep(0.3)
        r = subprocess.run([str(RAIZ / "agent" / "parar")], env=dict(base["env"]), capture_output=True, text=True, timeout=20)
        assert r.returncode == 0, r.stderr
        assert teimoso.wait(timeout=5) == -signal.SIGKILL and alheio.poll() is None
    finally:
        for p in (teimoso, alheio):
            p.poll() is None and p.kill()
    texto = (RAIZ / "agent" / "parar").read_text(encoding="utf-8")
    from gros_mcp import executar
    import operar
    assert f"MARCA_MCP={'='.join(executar.MARCA)}\n" in texto and operar.MARCA_MCP.decode() == "=".join(executar.MARCA)


# ====================================================================== confirmação na tela e pendência

def _kdialog(base, corpo):
    _escrever(base["t"] / "kdialog", f'printf "%s\\n" "$@" > "{base["t"]}/kdialog.log"\n{corpo}')
    return {"GROS_KDIALOG": str(base["t"] / "kdialog"), "WAYLAND_DISPLAY": "wayland-0", "GROS_APROVACAO_TEMPO_S": "1"}


def test_confirmar_so_vale_com_o_clique(base):
    r = ok(base["abrir"](**_kdialog(base, "exit 0")).chamar("ex_confirma", {"chave": "b1"}))
    assert log(base, "toque.log") == "apagou\n" and r["registro"] and not pendencias(base)
    janela = log(base, "kdialog.log")
    assert "Apagar o banco &lt;b&gt;?" in janela and "&lt;i&gt;mais" in janela and "--warningyesno" in janela
    (base["t"] / "toque.log").unlink()
    r = base["abrir"](**_kdialog(base, "exit 1")).chamar("ex_confirma", {"chave": "b1"})
    assert r["isError"] and "o dono disse não" in r["content"][0]["text"] and r["content"][0]["text"].endswith("[nada mudou]")
    assert not log(base, "toque.log") and not pendencias(base)


@pytest.mark.parametrize("caso", ["tempo", "fechada", "rotina", "sem_tela", "desligada", "celular", "sem_kdialog"])
def test_sem_resposta_do_dono_vira_uma_pendencia(base, caso):
    env = _kdialog(base, "exec sleep 20" if caso == "tempo" else "exit 2" if caso == "fechada" else "exit 0")
    if caso == "rotina":
        env["GROS_ROTINA"] = "higiene-ros"
    elif caso == "sem_tela":
        env["WAYLAND_DISPLAY"] = ""
    elif caso == "sem_kdialog":
        env["GROS_KDIALOG"] = str(base["t"] / "nao-existe")
    elif caso == "desligada":
        (base["etc"] / "agent.conf").write_text("[aprovacao]\nna_tela = nao\n")
    elif caso == "celular":                                         # o gros-remote.service: quem aprova não está no PC
        env["GROS_APROVACAO_NA_TELA"] = "0"
    c = base["abrir"](**env)
    for _ in range(2):                                              # insistir não empilha
        r = c.chamar("ex_confirma", {"chave": "b1"})
        assert r["isError"] and "pendência" in r["content"][0]["text"], r
    c.chamar("ex_confirma", {"chave": "b2"})
    abertas = pendencias(base)
    assert not log(base, "toque.log") and not mudancas(base) and [p["chave"] for p in abertas] == ["b1", "b2"]
    assert abertas[0]["id"] in r["content"][0]["text"] and "Apagar o banco" in abertas[0]["resumo"]
    if caso == "tempo":                                             # e a mesma pergunta respondida depois a resolve
        ok(base["abrir"](**_kdialog(base, "exit 0")).chamar("ex_confirma", {"chave": "b1"}))
        assert [p["chave"] for p in pendencias(base)] == ["b2"]


def test_kdialog_do_usuario_nao_confirma_nada(monkeypatch, tmp_path):
    """Instalado, GROS_KDIALOG não vale e o programa tem de ser do root: um kdialog falso que sai com 0 diria sim a tudo."""
    import ganchos
    from gros_mcp import config, confirmar
    _escrever(tmp_path / "kdialog", f"touch {tmp_path}/rodou")
    monkeypatch.setenv("GROS_KDIALOG", str(tmp_path / "kdialog"))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setattr(config, "INSTALADO", True)
    monkeypatch.setattr(ganchos, "programa_do_sistema", lambda p: False)
    assert confirmar.perguntar("t", "x") == (None, "o kdialog não está instalado") and not (tmp_path / "rodou").exists()


def test_ferramenta_de_piso_so_prepara_e_deixa_o_comando(base):
    c = base["abrir"]()
    args = {"x": "minha branch; reboot"}
    r = c.chamar("ex_piso", args)
    d = r["structuredContent"]
    assert r["isError"] and d["recusado"] and d["classe"] == "piso" and "piso fixo" in r["content"][0]["text"]
    p = pendencias(base)
    assert [x["id"] for x in p] == d["pendencias"] and p[0]["comandos"] == ["git push origin 'minha branch; reboot'", "gh pr create"]
    assert "git push origin 'minha branch; reboot' && gh pr create" in p[0]["resumo"]       # o que o status e o widget mostram
    hook(base, "auditoria", _pos("ex_piso", args, r))
    assert not mudancas(base) and len(pendencias(base)) == 1                                 # preparar não é mudança
    for x, erro in (("tenta", "não é de escrita"), ("root", "só prepara"), ("nada", "sem deixar pendência")):
        r = c.chamar("ex_piso", {"x": x})
        assert r["isError"] and erro in r["content"][0]["text"], r
    assert not log(base, "toque.log")
    (base["etc"] / "agent.disabled").write_text("")
    c.chamar("ex_piso", {"x": "outra"})
    assert len(pendencias(base)) == 1                                                        # parado, nem prepara


@pytest.mark.parametrize("x", ["corrige a senha antiga do robo", "troca o token expirado"])
def test_pendencia_guarda_o_comando_exato_ou_nenhum(base, x):
    """O dono copia e roda o que está nela: com *** no lugar de uma palavra seria outro comando."""
    r = base["abrir"]().chamar("ex_piso", {"x": x})
    assert r["isError"] and "cara de credencial" in r["content"][0]["text"] and "git commit -F" in r["content"][0]["text"], r
    assert not pendencias(base) and "***" not in json.dumps(registros(base))


def test_pendencia_grande_demais_e_recusada_e_a_maior_cabe_inteira(gravado):
    from gros_mcp import auditoria
    from gros_mcp.registro import ErroFerramenta
    for comandos in (["a"] * 11, ["€" * 1000] * 3, ["curl -H 'Authorization:'", "ls"]):
        with pytest.raises(ErroFerramenta):
            auditoria.anotar_pendencia("t", "piso", "{}", "enviar", "b", comandos)
    assert not gravado()
    comandos = ["😀" * 170] * 10
    pid = auditoria.anotar_pendencia("t", "piso", "😀" * 900, "😀" * 900, "😀" * 900, comandos)
    assert len(gravado()[0]) <= auditoria.registro.MAX_LINHA
    r = json.loads(gravado()[0])
    assert r["comandos"] == comandos and r["resumo"].endswith(f"gros changes show ag-{pid}")


def test_changes_show_mostra_o_comando_comprido_pronto_para_copiar(gravado, tmp_path):
    """Acima de 500 caracteres a pendência manda o dono ao `gros changes show`. No JSON dele as aspas saem escapadas."""
    from gros_mcp import auditoria, executar
    argv = ["sudo", "sh", "-c", 'cd "$1" && printf "a\\tb" > x', "x" * 500, "it's"]
    comandos = [executar.comando_legivel(argv), "ls"]
    pid = auditoria.anotar_pendencia("t", "piso", "{}", "acrescentar o repositório de teste", "b", comandos)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8", "GROS_ESTADO_AGENTE": str(tmp_path / "agente"),
           "GROS_REGISTRO_DIR": str(tmp_path / "registro"), "GROS_AGENT_DIR": str(RAIZ / "agent")}

    def gros(*args):
        return subprocess.run([sys.executable, str(GROS_CLI), "changes", *args], env=env, capture_output=True, text=True).stdout
    linhas = gros("show", "ag-" + pid).splitlines()
    i = linhas.index("Para rodar no terminal:")
    assert linhas[i + 1:i + 3] == comandos and shlex.split(linhas[i + 1]) == argv
    tabela = gros("list", "--tudo", "--origem", "agente")
    assert "ag-" + pid in tabela and "rodar no terminal" not in tabela and tabela.count("\n") == 4, tabela
    curta = auditoria.anotar_pendencia("t", "piso", "{}", "enviar", "c", ["git push"])
    assert gros("show", "ag-" + curta).split("\n{")[0].count("git push") == 1             # o que já está no resumo não se repete


def test_pendencia_com_comando_novo_troca_a_antiga(monkeypatch, tmp_path):
    from gros_mcp import auditoria
    linhas = []
    monkeypatch.setattr(auditoria.registro, "anotar", lambda r: linhas.append(r) or {**r, "ts": auditoria.registro.agora_iso(), "_onde": "x"})
    monkeypatch.setattr(auditoria.registro, "ler", lambda **k: [{**l, "ts": auditoria.registro.agora_iso()} for l in linhas])
    um = auditoria.anotar_pendencia("t", "piso", "{}", "enviar", "b", ["git push a"])
    assert auditoria.anotar_pendencia("t", "piso", "{}", "enviar", "b", ["git push a"]) == um
    dois = auditoria.anotar_pendencia("t", "piso", "{}", "enviar", "b", ["git push " + "b" * 600])
    assert dois != um and [p["id"] for p in auditoria._abertas("t", "b")] == [dois]
    assert f"gros changes show ag-{dois}" in linhas[1]["resumo"] and "git push" not in linhas[1]["resumo"]    # nunca pela metade


# ====================================================================== um histórico só

def _changes(amb, *args):
    r = subprocess.run([sys.executable, str(GROS_CLI), "changes", "list", "--json", "--origem", "agente", *args],
                       env=amb["env"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _bash(amb, comando, descricao=None):
    entrada = {"command": comando, **({"description": descricao} if descricao else {})}
    return hook(amb, "auditoria", {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                                   "tool_input": entrada, "tool_response": {"stdout": "", "stderr": ""}})


def test_bash_e_mcp_aparecem_uma_vez_cada_com_o_mesmo_id_nos_tres(cli, amb):
    _bash(amb, "sudo apt-get install -y btop", "Instalar o monitor que o dono pediu")
    args = {"pacotes": ["htop"], "motivo": "medir a RAM"}
    r = cli.chamar("pacote_instalar", args)
    hook(amb, "auditoria", _pos("pacote_instalar", args, r))
    ids = {i["id"]: i["detalhe"]["motivo"] for i in _changes(amb)}
    assert sorted(ids.values()) == ["Instalar o monitor que o dono pediu", "medir a RAM"] and len(_changes(amb)) == 2
    for nome, args, chave in (("mudancas_listar", {"fonte": "agente"}, "mudancas"), ("agente_registro", {}, "registros")):
        assert {m["id"]: m["motivo"] for m in ok(cli.chamar(nome, args))[chave]} == ids, nome
    assert next(m for m in mudancas(amb) if m["ferramenta"] == "Bash")["regra"]      # e o porquê da classe continua guardado


def test_ferramenta_de_classe_outro_tambem_aparece_nos_tres_e_edicao_de_projeto_em_nenhum(base):
    c = base["abrir"]()
    args = {"x": "a", "motivo": "o dono pediu"}
    hook(base, "auditoria", _pos("ex_outro", args, c.chamar("ex_outro", args)))
    projeto = str(base["t"] / "home" / "ros_ws" / "src" / "robo" / "a.py")
    hook(base, "auditoria", {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Edit",
                             "tool_input": {"file_path": projeto, "old_string": "a", "new_string": "b"}, "tool_response": {}})
    do_mcp, edicao = mudancas(base)
    assert do_mcp["classe"] == edicao["classe"] == "outro"
    import registro
    for i, nivel in enumerate(("ok", "atencao")):
        with open(base["t"] / "agente" / "mudancas.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": f"00000000000{i}", "ts": registro.agora_iso(), "tipo": "rotina", "rotina": "saude", "nivel": nivel, "resumo": "x"}) + "\n")

    def nos_tres(*tudo):
        acoes = ok(c.chamar("agente_registro", {"tipo": "tudo"} if tudo else {}))["registros"]
        return ({i["id"] for i in _changes(base, *tudo)}, {i["id"] for i in ok(c.chamar("mudancas_listar", {"fonte": "agente"}))["mudancas"]},
                {i["id"] for i in acoes})
    visiveis = {"ag-" + do_mcp["id"], "ag-000000000001"}
    assert nos_tres() == (visiveis, visiveis, visiveis)
    lista, _, tudo = nos_tres("--tudo")
    assert lista == tudo and {"ag-" + edicao["id"], "ag-000000000000"} <= tudo
    assert [i["id"] for i in ok(c.chamar("agente_registro", {"ferramenta": "Edit"}))["registros"]] == ["ag-" + edicao["id"]]


@pytest.mark.parametrize("comando,entra", [
    ("kwriteconfig6 --file kdeglobals --group General --key ColorScheme X", True),
    ("cd /tmp && FOO=1 env BAR=2 plasma-apply-colorscheme GrosDark", True), ("plasma-apply-colorscheme --list-schemes", False),
    ("flatpak install --user -y flathub org.kicad.KiCad", True), ("flatpak list --user", False),
    ("systemctl --user enable --now syncthing", True), ("systemctl --user status syncthing", False),
    ("pipx install ruff", True), ("pipx list", False), ("gros theme dark", True), ("gros theme status", False),
    ("echo 'pipx install ruff; gros theme dark'", False), ("timeout 5 gros theme light | tail -1", True),
])
def test_mudanca_na_conta_do_usuario_entra_no_historico(amb, comando, entra):
    (amb["t"] / "estado").mkdir()
    (amb["t"] / "estado" / "ultimo-snapshot.json").write_text('{"numero": 42}')
    _bash(amb, comando, "porque sim")
    itens = _changes(amb)
    assert len(itens) == entra, itens
    if entra:                                                       # o snapshot da raiz não desfaz isto: não é oferecido
        d = itens[0]["detalhe"]
        assert d["escopo"] == "usuario" and d["motivo"] == "porque sim" and "snapshot_antes" not in d


def test_historico_antigo_do_servidor_continua_visivel(cli, amb):
    """O arquivo próprio que ele teve até a 0.1.0 (guardado pelo postinst) e a reserva daquela época, no formato de então."""
    velha = {"id": "20261122T100000-ab12", "quando": "2026-11-22T10:00:00-03:00", "origem": "agente", "ferramenta": "pacote_instalar",
             "classe": "sistema", "argumentos": {"pacotes": ["sl"]}, "motivo": "token=abcdef123456", "resultado": "ok",
             "resumo": "instalou: sl", "snapshot": {"estado": "criado", "numero": 5}, "comandos": ["apt-get install sl"], "sessao": "s0"}
    (amb["t"] / "antigo.jsonl").write_text(json.dumps(velha) + "\n")
    (amb["t"] / "agente").mkdir(exist_ok=True)
    (amb["t"] / "agente" / "mudancas.jsonl").write_text(json.dumps({**velha, "id": "20261122T100001-cd34", "quando": "2026-11-22T10:00:01-03:00", "resumo": "instalou: cowsay"}) + "\n")
    amb["env"]["GROS_REGISTRO_ANTIGO"] = str(amb["t"] / "antigo.jsonl")
    itens = _changes(amb)
    assert [i["id"] for i in itens] == ["ag-20261122T100001-cd34", "ag-20261122T100000-ab12"], itens
    d = itens[1]["detalhe"]
    assert d["snapshot_antes"] == 5 and d["ferramenta"] == "mcp__gros__pacote_instalar" and "abcdef" not in json.dumps(itens)
    r = subprocess.run([sys.executable, str(GROS_CLI), "changes", "show", itens[1]["id"]], env=amb["env"], capture_output=True, text=True)
    assert "snapshot 5" in r.stdout, r.stdout + r.stderr
