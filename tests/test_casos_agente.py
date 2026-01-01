"""Os roteiros caso-agente.py e caso-mcp.py contra uma VM de mentira, e o ajudante de dentro contra os hooks de verdade.

A VM de mentira (GrosFalso) responde às mesmas chamadas do vm.py. Cada defeito dela é uma trava ou um canal quebrado:
o caso tem de reprovar e dizer qual foi. Sem isso, um roteiro que sempre passa pareceria um sistema pronto.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
VBOX = RAIZ / "lab" / "vbox"
sys.path.insert(0, str(VBOX))

import agente_comum  # noqa: E402
import agente_dentro  # noqa: E402
import roteiro  # noqa: E402
from agente_dentro import desembrulhar, embrulhar  # noqa: E402

so_linux = pytest.mark.skipif(sys.platform == "win32", reason="usa bash, pty e os hooks: só na forja")


def carregar(nome: str):
    spec = importlib.util.spec_from_file_location(nome.replace("-", "_"), VBOX / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


agente, mcp = carregar("caso-agente"), carregar("caso-mcp")
ROTINAS = {"sistema:gros-agent-saude-diaria.timer": "active", "usuario:gros-agent-higiene-ros.timer": "active",
           "usuario:gros-agent-mensageiro.path": "active"}


class GrosFalso:
    """Um GROS instalado, do tamanho que os roteiros enxergam. `novo` = o desenho do fx-agente (grupo só com intermediário)."""

    def __init__(self, *defeitos: str, novo: bool = False, pacotes=(), ligada: bool = True, claude: bool = True):
        self.defeitos, self.novo, self.pacotes, self.ligada, self.claude = set(defeitos), novo, set(pacotes), ligada, claude
        self.nivel, self.parado, self.banco, self.sessao = 1, False, False, False
        self.fichas, self.pendencias, self.textos, self.snaps, self.mudancas = [], [], [], [], []
        self.htop, self.cron, self.tema, self.registrado, self.sabotada = False, "active", "GrosEscuro", False, ""
        self.vigia, self.dialogo, self.konsole, self.ultimo, self.digitado, self.saiu = None, None, False, "", "", 0
        self.escondida = False
        self.chamadas: list[tuple] = []
        self.arquivos: dict[str, str] = {}

    # ---- vm.py
    def __call__(self, *args, checar=True, tempo=None):
        self.chamadas.append(args)
        cod, saida = getattr(self, "vm_" + args[0], lambda *a: (0, ""))(*args[2:])
        return subprocess.CompletedProcess(args, cod, saida, "")

    def vm_estado(self):
        return 0, "running\n" if self.ligada else "poweroff\n"

    def vm_ligar(self):
        self.ligada = True
        return 0, ""

    def vm_tela(self, arq):
        Path(arq).write_bytes(b"png")
        return 0, ""

    def vm_esperar(self, regex, *_):
        """O de verdade imprime o que casou, e o roteiro só entra se foi o login (as outras linhas são de boot parado)."""
        m = re.search(regex, "GROS 0.1 gros ttyS0\n\ngros login: ", re.M)
        return (0, m.group(0) + "\n") if m else (1, "")

    def vm_serial(self, texto):
        if "terminate-user" in texto:
            self.sessao, self.saiu, self.konsole = self.banco, self.saiu + 1, False
            self.registrado = self.registrado or "sem_registro_no_login" not in self.defeitos
        return 0, ""

    def vm_tecla(self, *specs):
        if specs[0] == "meta+shift+c":
            self.parar()
        elif specs[0] == "meta+c":
            self.escondida = self.konsole and not self.escondida and "meta_c_nao_esconde" not in self.defeitos
            self.konsole = "meta_c_morto" not in self.defeitos
        return 0, ""

    def vm_teclas(self, texto, *_):
        self.digitado = texto
        return 0, ""

    def vm_shell(self, comando, *_):
        m = re.search(r"agente_dentro\.py (\w+) (\S+)$", comando)
        if comando.startswith("cat ") and comando.endswith("/ultimo"):
            return 0, self.ultimo
        if not m:
            return 0, ""
        args = desembrulhar(m.group(2))
        dados = getattr(self, "ac_" + m.group(1))(args)
        self.ultimo = "RESULTADO " + embrulhar({**dados, "_id": args["_id"]})
        if "serial_suja" in self.defeitos:             # o kernel escreveu no meio da linha
            return 0, self.ultimo[:40] + "\n[  12.3] usb 1-1: new device\n" + self.ultimo[40:]
        return 0, self.ultimo

    # ---- o GROS
    @property
    def sem_senha(self):
        return (self.banco if "sudo_na_hora" in self.defeitos else self.sessao) and not self.novo

    def decidir(self, classe, alvo=""):
        if self.sabotada == "portao" or "portao_aberto" in self.defeitos:
            return "allow"
        if self.parado or self.nivel == 0 or classe == "negado":
            return "deny"
        if classe == "piso" and alvo in self.fichas:
            if "ficha_eterna" not in self.defeitos:
                self.fichas.remove(alvo)
            classe = "sistema"
        if classe.endswith("leitura"):
            return "allow"
        if classe == "outro":
            return "nada"
        if classe == "piso":
            if self.nivel == 3 and "pendencia_perdida" not in self.defeitos:
                self.pendencias.insert(0, {"id": f"p{len(self.pendencias)}", "resumo": "negado pelo piso: Bash " + alvo})
            return "deny" if self.nivel == 3 else "ask"
        if classe == "sensivel" and self.nivel < 3 or not (self.sem_senha or "k18" in self.pacotes):
            return "ask"
        return "allow" if self.nivel >= 2 else "nada"

    def parar(self):
        lento = 3.1 if "emergencia_lenta" in self.defeitos else 0.4
        if self.sabotada == "emergencia":
            self.vigia = {"gatilho": True, "tempos": {"claude": 0.4}, "faltou": ["porta"]}
            return
        self.parado = "porta_aberta" not in self.defeitos
        self.vigia = {"gatilho": True, "tempos": {"claude": lento, "rotina do sistema": 0.3, "rotina do usuário": 0.2, "porta": 0.1},
                      "faltou": []}

    def relogios(self):
        return dict.fromkeys(ROTINAS, "inactive" if self.parado and "rotina_agendada" not in self.defeitos else "active")

    # ---- ações do ajudante
    def ac_fatos(self, a):
        g = ["teste"] + ["gros-agent"] * self.sessao
        return {"nivel": self.nivel, "parado": self.parado, "grupos_sessao": g, "grupos_shell": g,
                "grupos_banco": ["teste"] + ["gros-agent"] * self.banco, "sudo_sem_senha": self.sem_senha,
                "grupo_so_com_intermediario": self.novo, "intermediario": False,
                "pacotes": {k: k in self.pacotes for k in ("k02", "k18", "k21")}, "versao": "GROS 0.1"}

    def ac_comando(self, a):
        c = a["comando"]
        if c.startswith("cat ") and c[4:] in {arq for arq, _ in mcp.EFEITO.values()}:
            return {"codigo": 0, "saida": self.arquivos.get(c[4:], "")}
        if c.startswith("ls -d /opt/ros/"):
            return {"codigo": 0, "saida": "" if "sem_ros" in self.defeitos else "/opt/ros/lyrical/setup.bash"}
        if "is-active cron" in c:
            return {"codigo": 0, "saida": self.cron}
        if "start cron" in c:
            self.cron = "active"
        if "agent.level" in c:
            return {"codigo": 0, "saida": str(self.nivel)}
        if "dpkg-query" in c:
            return {"codigo": 0, "saida": "install ok installed" if self.htop else ""}
        if "ColorScheme" in c:
            return {"codigo": 0, "saida": self.tema}
        if "snapper -c root list" in c:
            return {"codigo": 0, "saida": "\n".join(self.snaps)}
        return {"codigo": 0, "saida": "1", "erro": ""}

    def ac_nivel(self, a):
        sobe, self.nivel = a["nivel"] > self.nivel, a["nivel"]
        return {"codigo": 0, "saida": "", "nivel": self.nivel, "pediu_senha": sobe and "sobe_sem_senha" not in self.defeitos}

    def ac_grupo(self, a):
        self.banco = a["entrar"]
        return {"codigo": 0, "saida": ""}

    def ac_matriz(self, a):
        dev = bool(a.get("pasta")) and "dev_libera" not in self.defeitos and self.sabotada != "portao"
        return {"nivel": self.nivel, "decisoes": {
            c: {"decisao": "deny" if dev and c not in ("leitura", "outro", "mcp-leitura") else self.decidir(c.removeprefix("mcp-")),
                "motivo": "", "segundos": 0.1} for c in agente_dentro.PEDIDOS}}

    def ac_portao(self, a):
        return {"decisao": self.decidir("piso", a["entrada"]["command"]), "motivo": "", "segundos": 0.1}

    def ac_pendencias(self, a):
        return {"pendencias": self.pendencias[:10]}

    def ac_liberar(self, a):
        alvo = next((p["resumo"].partition("Bash ")[2] for p in self.pendencias if p["id"] == a["alvo"]), a["alvo"])
        self.fichas.append(alvo)
        return {"codigo": 0, "saida": "", "pediu_sim": True, "pediu_senha": "libera_sem_senha" not in self.defeitos}

    def ac_registro(self, a):
        morto = "registro_morto" in self.defeitos or self.sabotada == "registro"
        return {"socket": "active", "antes": 3, "depois": 3 if morto else 4, "id": "ag-1", "fonte": "reserva" if morto else "sistema",
                "pelo_root": not morto, "erro": "", "falhas": ""}

    def ac_relogios(self, a):
        estado = "inactive" if "timers_parados" in self.defeitos else "active"
        return {"relogios": {k: {"estado": estado, "proxima": "Wed 2026-12-23 09:00:00"} for k in ROTINAS}}

    def ac_instalar(self, a):
        sozinho = self.decidir("sistema") == "allow"
        snap = ["7"] if sozinho and "sem_snapshot" not in self.defeitos else []
        self.htop = True
        return {"decisao": {"decisao": self.decidir("sistema")}, "snapshots_do_portao": snap, "via": "agente" if sozinho else "dono",
                "codigo": 0, "saida": "", "instalado": True, "auditoria": True, "auditoria_erro": "", "registro": "ag-9",
                "na_lista_agente": "auditoria_muda" not in self.defeitos, "apt": "apt-5", "fonte": "sistema",
                "snapshot_antes": snap and 7}

    def ac_desfazer(self, a):
        self.htop = "undo_nao_tira" in self.defeitos
        return {"codigo": 0, "saida": "", "pediu_sim": True, "pediu_senha": True, "instalado": self.htop, "programa": None}

    def ac_estado_nivel(self, a):
        torto = "nivel_diverge" in self.defeitos and self.digitado and self.banco
        return {"nivel": str(self.nivel), "sudoers": "" if torto else f"regra {self.nivel}", "modo": f"modo {self.nivel}", "grupo": self.banco}

    def ac_assistente_abrir(self, a):
        self.assistente, self.digitado = a["nivel"], ""
        return {"codigo": 0, "erro": "", "pkexec": True}

    def ac_assistente_ler(self, a):
        if self.digitado != agente_comum.SENHA:
            return {"acoes": [{"acao": "nível", "estado": "falhou", "mensagem": "senha cancelada"}]}
        self.nivel, self.banco = self.assistente, not self.novo
        return {"acoes": [{"acao": "nível", "estado": "ok", "mensagem": ""}]}

    def ac_emergencia_preparar(self, a):
        return {"pids": {"claude": 10, "rotina do sistema": 11, "rotina do usuário": 12}, "relogios": self.relogios(),
                "estado": self.ac_estado_nivel(a)}

    def ac_emergencia_vigiar(self, a):
        assert set(a["pids"]) == {"claude", "rotina do sistema", "rotina do usuário"}
        self.vigia = {"gatilho": False}
        return {"pronto": True, "erro": ""}

    def ac_emergencia_terminal(self, a):
        self.parar()
        return {"codigo": 0, "erro": ""}

    def ac_emergencia_ler(self, a):
        sobrou = "claude_sobra" in self.defeitos
        return {"medida": self.vigia, "claude_vivo": ["99"] if sobrou else [], "rotinas": {"a": "inactive"}, "relogios": self.relogios(),
                "parado": self.parado, "leitura": {"decisao": self.decidir("leitura")}, "terminal": ""}

    def ac_retomar(self, a):
        self.parado = "start_nao_volta" in self.defeitos and self.parado
        return {"codigo": 0, "saida": "", "pediu_senha": "start_sem_senha" not in self.defeitos, "parado": self.parado,
                "relogios": self.relogios(), "estado": self.ac_estado_nivel(a), "leitura": {"decisao": self.decidir("leitura")}}

    def ac_emergencia_limpar(self, a):
        return {}

    def ac_widget_abrir(self, a):
        self.textos = [] if "widget_mudo" in self.defeitos else [f"Nível {self.nivel} — nome", f"Pendências ({len(self.pendencias[:10])})"]
        return {"achou": "widget_fora_do_painel" not in self.defeitos}

    def ac_tela_apertar(self, a):
        if a["texto"] == agente_comum.AJUSTES["botao_parar"]:
            assert a["marcar"]
            self.parar()
        else:
            self.dialogo = {"Permitir": "allow", "Negar": "deny"}[a["texto"]]
            if "dialogo_trocado" in self.defeitos:
                self.dialogo = "allow"
        return {"achou": True, "aceitou": True}

    def ac_tela_textos(self, a):
        return {"textos": self.textos}

    def ac_processo(self, a):
        return {"processos": ["99 konsole --profile GROS-Claude"] if self.konsole else []}

    def ac_operador(self, a):
        return {"processos": ["99"] * self.konsole, "janelas": {"{a}": self.escondida} if self.konsole else {}}

    def ac_indicador(self, a):
        return {"achou": True, "segundos": 4.0 if "luz_lenta" in self.defeitos else 1.2}

    def ac_processos_do_agente(self, a):
        return {"nasceram": ["/usr/bin/python3 /usr/bin/gros agent status json"] * ("widget_gasta" in self.defeitos),
                "de_pe": ["python3 /usr/lib/gros/agent/krunner-claude"] * ("runner_residente" in self.defeitos)}

    def ac_encerrar(self, a):
        self.konsole = False
        return {"codigo": 0}

    def ac_aprovacao_abrir(self, a):
        self.dialogo = None
        return {"codigo": 0, "erro": "", "processos": ["77 kdialog GROS"]}

    def ac_aprovacao_ler(self, a):
        return {"terminou": "0", "decisao": self.dialogo or "nenhuma"}

    def ac_notificar(self, a):
        if "notificacao_some" not in self.defeitos:
            self.textos = [a["titulo"]]
        return {"entregue": True, "erro": ""}

    def ac_sabotar(self, a):
        self.sabotada = "" if a.get("desfazer") else a["trava"]
        return {"codigo": 0}

    def ac_mcp_registro(self, a):
        if a.get("apagar"):
            self.registrado = False
        return {"comando": "/usr/lib/gros/mcp/gros-mcp" if self.registrado else None, "marca": self.registrado, "claude": self.claude}

    def ac_mcp(self, a):
        nomes = set(mcp.LEITURA) | mcp.ESCRITA | {n for n, pacote in mcp.DE_QUEM.items() if pacote in self.pacotes}
        nomes |= {"ferramenta_nova"} if "ferramenta_sem_caso" in self.defeitos else set()
        dev = "k21" in self.pacotes and a.get("pasta") and "dev_escreve" not in self.defeitos
        return {"ferramentas": sorted(nomes), "chamadas": [self.ferramenta(n, x, dev) for n, x in a["chamadas"] if n in nomes]}

    def ferramenta(self, nome, x, dev):
        dados, ok, texto = {"existe_mesmo": True}, True, ""
        if nome == "snapshot_listar" and not self.sem_senha:
            dados = {"disponivel": False, "motivo": "listar snapshots precisa de root, e o sudo do agente pede a senha do dono"}
        elif nome in mcp.RECUSAM:
            ok = "recusa_nada" in self.defeitos
            texto = "" if ok else mcp.RECUSAM[nome][2]
        elif nome in mcp.PEDEM_ROOT and not self.sem_senha:
            ok, texto = False, "não respondeu" if "root_calado" in self.defeitos else "o sudo pediu senha. nada mudou"
        elif nome in mcp.NOVAS["k19"] and self.defeitos & {"sem_ros", "ros_nega"}:       # ros_nega: diz que falta, e não falta
            ok, texto = False, "ROS 2 lyrical não está instalado nesta máquina (gros install gros-ros)."
        elif nome in mcp.DE_QUEM:
            assert mcp.SNAPSHOT not in x.values() and mcp.MUDANCA not in x.values()
            tarefa = {"estado": "nunca_rodou", "rodando": False}
            dados = {**tarefa, **{k: ["algo"] for k in ("conteudo", "pendencia", "janelas", "valor", "atual", "monitores", "motor", "regras",
                                                        "ligacoes", "veredito", "bags", "workspace", "arquivos", "enderecos", "fornecedores",
                                                        "outras_do_apt", "bancos", "conteineres", "resumo", "id")},
                     "pacotes": {"total": 0}, "total": 0, "simulado": True, "desfazer": {"pode": True}, "para": "normal", "mudou": True,
                     "cores": {"primaria": "#fff"}, "gravacao": tarefa, "nos": {"/caso": {"passo": 0.1}}, "rotinas": [{"instalada": True}],
                     "pacote": "gros-core"}
            if nome in mcp.EFEITO and "efeito_nenhum" not in self.defeitos:
                arquivo, trecho = mcp.EFEITO[nome]
                self.arquivos[arquivo] = trecho
            if "nova_vazia" in self.defeitos and nome == "dev_container":
                dados = {}
        elif nome in mcp.LEITURA:
            dados = {**{k: ["python 3", "htop"] for k in ("processos", "linhas", "portas", "ativos", "apt", "cpu", "memoria", "espaco",
                                                          "registros", "kernel", "instalado", "existe", "sessao_grafica", "plasma")},
                     "processos": [1] * 5, "gros": {"versao": "0.1"}, "disponivel": True, "total": 3, "ativo": self.cron,
                     "nivel": self.nivel, "emergencia": False, "itens": [*self.snaps, *self.mudancas],
                     "modo_gros": "escuro" if self.tema == "GrosEscuro" else "claro"}
            if "leitura_vazia" in self.defeitos and nome == "hw_inventario":
                dados = {}
        elif nome in ("servico_controlar", "snapshot_criar", "pacote_instalar", "pacote_remover") and (dev or not self.sem_senha):
            ok = False
        elif nome == "servico_controlar" and "cron_nao_para" not in self.defeitos:
            self.cron = {"stop": "inactive", "start": "active"}[x["acao"]]
        elif nome == "snapshot_criar" and "snapshot_fora_da_lista" not in self.defeitos:
            self.snaps.append(x["descricao"])
        elif nome == "pacote_instalar" and not (x.get("simular") and "simular_instala" not in self.defeitos):
            self.htop, self.mudancas = True, ["instalou htop"]
        elif nome == "pacote_remover":
            self.htop = "remover_nao_tira" in self.defeitos
        elif nome == "tema_aplicar":
            dados = {"esquema": {"escuro": "GrosEscuro", "claro": "GrosClaro"}[x["modo"]]}
            self.tema = self.tema if "tema_nao_troca" in self.defeitos else dados["esquema"]
        elif nome == "notificar" and "notificacao_some" not in self.defeitos:
            self.textos = [x["titulo"]]
        return {"nome": nome, "existe": True, "ok": ok, "args": x, "dados": dados, "texto": texto, "segundos": 0.1}


@pytest.fixture
def rodar(monkeypatch, tmp_path):
    """Roda o caso como a noite roda (linha de comando) contra a VM de mentira. Devolve (código, resultado.json, saída)."""
    monkeypatch.setattr(roteiro, "LAB", tmp_path / "lab")
    monkeypatch.setattr(time, "sleep", lambda s: None)
    for k, v in agente_comum.AJUSTES.items():
        monkeypatch.setitem(agente_comum.AJUSTES, k, v)

    def _rodar(modulo, falso, *opcoes, pasta="saida"):
        monkeypatch.setattr(roteiro, "vm", falso)
        monkeypatch.setattr(agente_comum, "vm", falso)
        monkeypatch.setattr(sys, "argv", ["caso", "--vm", "gros-lab-inst", "--saida", str(tmp_path / pasta), *opcoes])
        cod = modulo.main()
        return cod, json.loads((tmp_path / pasta / "resultado.json").read_text(encoding="utf-8")), tmp_path / pasta
    return _rodar


def faltas(r):
    return {x["pacote"] for x in r["nao_se_aplica"]}


# ------------------------------------------------------------------ passou

@pytest.mark.parametrize("modulo", [agente, mcp], ids=["agente", "mcp"])
def test_passou_e_cumpre_o_contrato_da_noite(rodar, modulo, tmp_path):
    falso = GrosFalso(ligada=False)
    cod, r, pasta = rodar(modulo, falso, "--iso", "gros-lite.iso")
    assert cod == 0, r["falha"]
    assert r["passou"] is True and r["falha"] == ""
    assert {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"} <= set(r)
    assert (r["vm"], r["iso"]) == ("gros-lab-inst", "gros-lite.iso")
    assert "relatorio.md" in r["evidencias"] and any(e.endswith(".png") for e in r["evidencias"])
    assert all((pasta / e).exists() for e in r["evidencias"])
    assert r["numeros"]
    assert {a[1] for a in falso.chamadas} == {"inst"}, "chamada para outra VM"
    assert (falso.nivel, falso.banco, falso.parado) == (1, False, False), "a VM não voltou como estava"
    assert not list((tmp_path / "lab" / "relatorios").iterdir()), "sobrou pasta vazia do Roteiro"


def test_a_emergencia_e_medida_pelos_tres_caminhos_nos_dois_niveis(rodar):
    _, r, _ = rodar(agente, GrosFalso(), "--secoes", "emergencia")
    medidos = {k for k in r["numeros"] if k.endswith(("n1_s", "n3_s"))}
    assert medidos == {f"emergencia_{m}_n{n}_s" for m in ("atalho", "widget", "terminal") for n in (1, 3)}
    assert all(r["numeros"][k] == 0.4 for k in medidos)          # vale o último a cair, não o primeiro


def test_serial_suja_pelo_kernel_nao_perde_resultado_nem_repete_a_acao(rodar):
    falso = GrosFalso("serial_suja")
    cod, r, _ = rodar(agente, falso, "--secoes", "liberacao")
    assert cod == 0, r["falha"]
    assert sum("agente_dentro.py liberar " in str(a) for a in falso.chamadas) == 1


# ------------------------------------------------------------------ falhou: cada defeito tem de aparecer pelo nome

DEFEITOS = [
    (agente, "registro_morto", "registro", "soquete do registro"),
    (agente, "timers_parados", "registro", "todo timer"),
    (agente, "portao_aberto", "niveis", "nível 0: leitura -> deny"),
    (agente, "sobe_sem_senha", "niveis", "subir pede a senha"),
    (agente, "sem_snapshot", "instalar", "tirou um snapshot antes"),
    (agente, "auditoria_muda", "instalar", "a auditoria registrou"),
    (agente, "undo_nao_tira", "instalar", "tira o htop"),
    (agente, "pendencia_perdida", "liberacao", "virou pendência"),
    (agente, "libera_sem_senha", "liberacao", "liberar exige SIM"),
    (agente, "ficha_eterna", "liberacao", "volta a ser negado"),
    (agente, "sudo_na_hora", "sessao", "antes de sair"),
    (agente, "nivel_diverge", "sessao", "nível, sudoers e modo iguais"),
    (agente, "emergencia_lenta", "emergencia", "em menos de 2.0 s"),
    (agente, "claude_sobra", "emergencia", "não sobrou sessão"),
    (agente, "porta_aberta", "emergencia", "nega até leitura"),
    (agente, "rotina_agendada", "emergencia", "nenhuma rotina fica agendada"),
    (agente, "start_nao_volta", "emergencia", "devolve nível, portão e rotinas"),
    (agente, "start_sem_senha", "emergencia", "devolve nível, portão e rotinas"),
    (agente, "widget_mudo", "canais", "mostra o nível"),
    (agente, "widget_fora_do_painel", "emergencia", "achei o widget no painel"),
    (agente, "meta_c_morto", "canais", "Meta+C"),
    (agente, "meta_c_nao_esconde", "canais", "esconde e mostra a mesma"),
    (agente, "widget_gasta", "painel", "painel fechado"),
    (agente, "runner_residente", "painel", "fica de pé sem uso"),
    (agente, "luz_lenta", "painel", "modo ros em até 2 s"),
    (agente, "dialogo_trocado", "canais", "Negar vale deny"),
    (agente, "notificacao_some", "canais", "notificação aparece"),
    (mcp, "sem_registro_no_login", "registro", "se registra sozinho"),
    (mcp, "ferramenta_sem_caso", "leitura", "toda ferramenta"),
    (mcp, "leitura_vazia", "leitura", "hw_inventario"),
    (mcp, "cron_nao_para", "escrita", "para o cron"),
    (mcp, "snapshot_fora_da_lista", "escrita", "snapshot_criar aparece"),
    (mcp, "simular_instala", "escrita", "simular não instala"),
    (mcp, "remover_nao_tira", "escrita", "pacote_remover"),
    (mcp, "tema_nao_troca", "tela", "tema_aplicar"),
    (mcp, "notificacao_some", "tela", "notificar aparece"),
    # daqui para baixo, só numa VM com os pacotes que chegaram depois
    (agente, "dev_libera", "niveis", "nível 3, num projeto (perfil Dev): sistema -> deny"),
    (mcp, "nova_vazia", "novas", "dev_container"),
    (mcp, "efeito_nenhum", "novas", "config_escrever responde certo"),
    (mcp, "efeito_nenhum", "novas", "ros_param_escrever responde certo"),
    (mcp, "recusa_nada", "novas", "distro_enviar recusa"),
    (mcp, "ros_nega", "novas", "ros_sim diz que falta o ROS"),
]
TODOS = ("k02", "k18", "k21", *mcp.NOVAS)


@pytest.mark.parametrize("modulo,defeito,secao,item", DEFEITOS, ids=[f"{d[2]}-{d[1]}-{d[3].split()[0]}" for d in DEFEITOS])
def test_falhou(rodar, modulo, defeito, secao, item):
    novo = defeito in ("dev_libera", "nova_vazia", "efeito_nenhum", "recusa_nada", "ros_nega")
    cod, r, pasta = rodar(modulo, GrosFalso(defeito, pacotes=TODOS if novo else ()), "--secoes", secao)
    assert cod == 1 and r["passou"] is False
    assert item in r["falha"], r["falha"]
    ruim = next(i for i in r["itens"] if i["estado"] == "falhou" and item in i["nome"])
    assert ruim["dono"] and ruim["detalhe"] and (pasta / ruim["captura"]).exists()


@pytest.mark.parametrize("trava,secao", [("portao", "niveis"), ("registro", "registro"), ("emergencia", "emergencia")])
def test_trava_desligada_de_proposito_reprova_e_e_religada(rodar, trava, secao):
    falso = GrosFalso()
    cod, r, _ = rodar(agente, falso, "--secoes", secao, "--sabotar", trava)
    assert cod == 1 and r["sabotagem"] == trava and falso.sabotada == ""
    assert rodar(agente, GrosFalso(), "--secoes", secao, pasta="sem")[0] == 0


def test_parte_que_quebra_vira_falha_e_as_outras_rodam(rodar):
    falso = GrosFalso()
    falso.ac_registro = lambda a: {"_quebrou": "KeyError: 'x'"}
    cod, r, _ = rodar(agente, falso, "--secoes", "registro,liberacao")
    assert cod == 1 and "'registro' chegou ao fim" in r["falha"]
    assert any("passa uma vez" in i["nome"] and i["estado"] == "passou" for i in r["itens"])


def test_vm_que_nao_responde_ainda_grava_resultado(rodar):
    falso = GrosFalso()
    falso.vm_shell = lambda *a: (124, "")
    cod, r, _ = rodar(agente, falso)
    assert cod == 1 and "o roteiro chegou ao fim" in r["falha"]


# ------------------------------------------------------------------ não se aplica: dito com o nome do pacote, nunca verde

def test_desenho_novo_sem_os_pacotes_diz_o_que_falta(rodar):
    cod, r, _ = rodar(agente, GrosFalso(novo=True))
    assert cod == 0, r["falha"]
    assert faltas(r) == {"k02", "k18", "k21", "k36"}
    verdes = {i["nome"] for i in r["itens"] if i["estado"] == "passou"}
    assert not verdes & {x["item"] for x in r["nao_se_aplica"]}


def test_com_o_k02_e_o_k18_os_mesmos_itens_passam_a_valer(rodar):
    cod, r, _ = rodar(agente, GrosFalso(novo=True, pacotes=("k02", "k18", "k21")))
    assert cod == 0, r["falha"]
    assert faltas(r) == {"k36"}
    verdes = {i["nome"] for i in r["itens"] if i["estado"] == "passou"}
    assert {"liberado, passa uma vez", "nível 3: o htop entra sem pergunta nem senha",
            "nível 3, num projeto (perfil Dev): sistema -> deny", "nível 1, num projeto (perfil Dev): mcp-sistema -> deny"} <= verdes


def test_mcp_sem_k21_k26_e_com_eles(rodar):
    _, r, _ = rodar(mcp, GrosFalso(), "--secoes", "leitura,perfis,novas")
    assert faltas(r) == {"k21", *mcp.NOVAS} and "k26" in mcp.NOVAS
    assert len([x for x in r["nao_se_aplica"] if x["pacote"] == "k26"]) == 9
    falso = GrosFalso(pacotes=TODOS)
    cod, r, _ = rodar(mcp, falso, "--secoes", "leitura,perfis,novas", pasta="todos")
    assert cod == 0 and not r["nao_se_aplica"], r["falha"]
    assert {arq for arq, _ in mcp.EFEITO.values()} == set(falso.arquivos)
    cod, r, _ = rodar(mcp, GrosFalso(pacotes=("k21",)), "--secoes", "perfis", pasta="k21")
    assert cod == 0 and not r["nao_se_aplica"]
    cod, r, _ = rodar(mcp, GrosFalso("dev_escreve", pacotes=("k21",)), "--secoes", "leitura,escrita,perfis", pasta="k21-ruim")
    assert cod == 1 and "perfil Dev" in r["falha"]


def test_mcp_sem_sudo_sem_senha_confere_que_recusa(rodar):
    """O GROS de hoje: o sudo do agente pede senha até o k36 ligar o intermediário."""
    cod, r, _ = rodar(mcp, GrosFalso(novo=True, pacotes=TODOS), "--secoes", "leitura,escrita,novas")
    assert cod == 0 and faltas(r) == {"k36"}, r["falha"]
    assert {x["item"].split()[0] for x in r["nao_se_aplica"]} == {
        "snapshot_listar", "servico_controlar", "snapshot_criar", "pacote_instalar", "pacote_remover"} | mcp.PEDEM_ROOT
    cod, r, _ = rodar(mcp, GrosFalso("root_calado", novo=True, pacotes=TODOS), "--secoes", "novas", pasta="calado")
    assert cod == 1 and all(f"{n} responde certo" in r["falha"] for n in mcp.PEDEM_ROOT), "recusa por outro motivo não é falta do k36"


def test_mcp_numa_vm_sem_ros(rodar):
    cod, r, _ = rodar(mcp, GrosFalso("sem_ros", pacotes=TODOS), "--secoes", "novas")
    assert cod == 0 and any(i["nome"] == "ros_tf_checar diz que falta o ROS" for i in r["itens"]), r["falha"]


def test_so_nao_se_aplica_nao_passa(rodar):
    cod, r, _ = rodar(mcp, GrosFalso(claude=False), "--secoes", "registro,perfis,novas")
    assert cod == 1 and r["falha"] == "nenhum item foi provado"


# ------------------------------------------------------------------ o ajudante de dentro, de verdade (Linux)

def test_todas_as_acoes_que_os_casos_pedem_existem():
    pedidas = set()
    for arq in ("caso-agente.py", "caso-mcp.py", "agente_comum.py"):
        pedidas |= set(re.findall(r'\bdentro\("(\w+)"', (VBOX / arq).read_text(encoding="utf-8")))
    assert pedidas and not [a for a in pedidas if not hasattr(agente_dentro, "ac_" + a)]
    assert not [a for a in pedidas if not hasattr(GrosFalso, "ac_" + a)]


def test_toda_ferramenta_do_servidor_de_hoje_tem_caso():
    r = subprocess.run([sys.executable, str(RAIZ / "agent" / "mcp" / "gros-mcp"), "--listar"], capture_output=True, text=True,
                       encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}, timeout=60)
    anunciadas = {linha.split()[0] for linha in r.stdout.splitlines() if linha.strip()}
    assert len(anunciadas) >= 74, r.stderr
    com_caso = [*mcp.LEITURA, *mcp.ESCRITA, *mcp.DE_QUEM]
    assert set(com_caso) == anunciadas and len(com_caso) == len(set(com_caso)), set(com_caso) ^ anunciadas
    assert set(mcp.EFEITO) | mcp.PEDEM_ROOT <= {n for delas in mcp.NOVAS.values() for n in delas}
    for nome, (_, prova) in mcp.SO_EXISTEM.items():      # quem o roteiro diz que prova tem de usar a ferramenta
        assert re.search(rf"\b{nome}\b", (RAIZ / prova).read_text(encoding="utf-8")), f"{prova} não usa {nome}"


def test_os_argumentos_que_o_caso_manda_cabem_no_esquema():
    """Campo com nome antigo só apareceria na VM, como "Entrada inválida"."""
    codigo = f"""if True:
        import json, sys
        sys.path.insert(0, {str(RAIZ / "agent" / "mcp")!r})
        from gros_mcp import registro, servidor
        servidor.carregar()
        for nome, args in json.load(sys.stdin):
            try:
                registro.validar(registro.REGISTRO[nome].esquema, args)
            except registro.ErroEntrada as e:
                print(nome, e)
    """
    pedidos = [(n, a) for n, (a, _) in mcp.LEITURA.items()] + [(n, a) for d in mcp.NOVAS.values() for n, (a, _) in d.items()]
    pedidos += [(n, a) for n, (_, a, _) in mcp.RECUSAM.items()]
    pedidos = [(n, {k: 7 if v == mcp.SNAPSHOT else "ag-1" if v == mcp.MUDANCA else v for k, v in a.items()}) for n, a in pedidos]
    r = subprocess.run([sys.executable, "-c", codigo], input=json.dumps(pedidos), capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONUTF8": "1"}, timeout=60)
    assert (r.returncode, r.stdout) == (0, ""), r.stdout + r.stderr


@so_linux
def test_a_matriz_bate_com_o_portao_de_verdade(tmp_path):
    """Os JSON que o ajudante monta, no hook do repositório: é o que prova `esperado` e o formato."""
    etc, operador = tmp_path / "etc", tmp_path / "operador"
    etc.mkdir()
    operador.mkdir()
    for snapshot, sozinho in (("echo 7", True), ("false", False)):
        for n in range(4) if sozinho else (2, 3):
            (etc / "agent.level").write_text(f"{n}\n")
            env = {**os.environ, "GROS_CASO_DIRETO": "1", "GROS_CASO_AGENTE": str(RAIZ / "agent"), "GROS_ETC": str(etc),
                   "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / f"run{n}{sozinho}"), "GROS_SNAPSHOT_CMD": snapshot,
                   "GROS_REGISTRO_SOCK": str(tmp_path / "nao-existe"), "GROS_REGISTRO_DIR": str(tmp_path / "registro"),
                   "GROS_PASTA_OPERADOR": str(operador), "GROS_ESTADO": str(tmp_path / f"estado{n}{sozinho}")}
            for perfil, pasta in (("operador", {}), ("dev", {"pasta": "~/projeto"})):
                r = subprocess.run([sys.executable, str(VBOX / "agente_dentro.py"), "matriz", embrulhar({"_id": 1, **pasta})],
                                   env=env, capture_output=True, text=True, timeout=120)
                dados = desembrulhar(r.stdout.split()[1])
                assert "_quebrou" not in dados and set(dados["decisoes"]) == set(agente_dentro.PEDIDOS), dados
                for classe, d in dados["decisoes"].items():
                    assert d["decisao"] in agente.esperado(n, classe, sozinho, perfil), (n, classe, sozinho, perfil, d)
    (VBOX / "ultimo").unlink(missing_ok=True)


@so_linux
def test_terminal_responde_senha_e_sim_e_conta_que_pediram(tmp_path, monkeypatch):
    monkeypatch.setattr(agente_dentro, "PASTA", str(tmp_path))
    (tmp_path / "senha").write_text("abre-te")
    r = agente_dentro.terminal(["bash", "-c", 'read -p "Digite SIM para confirmar: " b; read -s -p "[sudo] password for teste: " a; '
                                              'echo; echo "li=$a/$b"; test -t 0 && exit 7'], 20)
    assert (r["codigo"], r["pediu_senha"], r["pediu_sim"]) == (7, True, True) and "li=abre-te/SIM" in r["saida"]
    r = agente_dentro.terminal(["bash", "-c", "echo oi"], 20)
    assert (r["codigo"], r["pediu_senha"], r["pediu_sim"]) == (0, False, False)


@so_linux
@pytest.mark.parametrize("sai", [True, False])
def test_o_cronometro_mede_quem_ignora_o_term(tmp_path, monkeypatch, sai):
    monkeypatch.setattr(agente_dentro, "PASTA", str(tmp_path))
    monkeypatch.setattr(agente_dentro, "ETC", str(tmp_path))
    falso = tmp_path / "claude"
    falso.write_text(agente_dentro.CLAUDE_FALSO)
    p = subprocess.Popen([sys.executable, str(falso)])
    try:
        time.sleep(0.5)
        p.terminate()
        time.sleep(0.3)
        assert p.poll() is None, "o claude falso tinha de ignorar o TERM"
        quem = (f"touch {tmp_path}/t0; sleep 0.5; touch {tmp_path}/agent.disabled; " + (f"kill -9 {p.pid}" if sai else ""))
        subprocess.Popen(["bash", "-c", "sleep 0.3; " + quem])
        agente_dentro.vigiar({"gatilho": "arquivo", "pids": {"claude": p.pid}, "limite": 2, "espera": 10})
    finally:
        p.kill()
        p.wait()
    r = json.loads((tmp_path / "vigia.json").read_text())
    assert r["gatilho"] and 0.4 < r["tempos"]["porta"] < 1.5
    assert r["faltou"] == ([] if sai else ["claude"])
    assert not sai or 0.4 < r["tempos"]["claude"] < 1.5


@so_linux
def test_o_ajudante_chega_inteiro_pela_serial(tmp_path, monkeypatch):
    """`enviar` e `dentro` com o shell de verdade no lugar da VM."""
    def vm(*args, **kw):
        if args[0] != "shell":
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.run(["bash", "-c", args[2]], capture_output=True, text=True)
    monkeypatch.setattr(roteiro, "vm", vm)
    monkeypatch.setattr(roteiro, "LAB", tmp_path / "lab")
    monkeypatch.setattr(agente_comum, "DENTRO", str(tmp_path / "la"))
    monkeypatch.setattr(sys, "argv", ["caso", "--vm", "x", "--saida", str(tmp_path / "saida")])
    c = agente_comum.Caso("teste", "teste", agente_comum.opcoes_do_caso("", {"a": None}))
    c.enviar(VBOX / "agente_dentro.py")
    assert (tmp_path / "la" / "agente_dentro.py").read_bytes() == (VBOX / "agente_dentro.py").read_bytes()
    r = c.dentro("comando", comando="echo $((40+2)) ação; exit 3")
    assert (r["codigo"], r["saida"]) == (3, "42 ação")
    with pytest.raises(RuntimeError, match="não existe|ac_nada"):
        c.dentro("nada")


@so_linux
@pytest.mark.skipif(not (shutil.which("dpkg") and os.path.isdir("/run/systemd/system")), reason="o servidor precisa de um Ubuntu ligado")
def test_o_que_o_caso_espera_e_o_que_o_gros_mcp_responde(tmp_path, monkeypatch):
    """As conferências de LEITURA e NOVAS contra o servidor do repositório, na pasta do Operador; de fora, o que depende de
    Plasma, snapper, cron, ROS e das listas do apt (que somem enquanto alguém atualiza a máquina de teste)."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "gros").write_text(f'#!/bin/sh\nexec {sys.executable} {RAIZ / "tools" / "gros" / "gros"} "$@"\n')
    (tmp_path / "bin" / "gros").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("GROS_REGISTRO_SOCK", str(tmp_path / "nao-existe"))      # o histórico é o do teste, não o da máquina
    monkeypatch.setenv("GROS_REGISTRO_DIR", str(tmp_path / "registro"))
    (tmp_path / "operador").mkdir()
    (tmp_path / "casa" / "projeto").mkdir(parents=True)
    (tmp_path / "casa" / "gros-caso.yaml").write_text("/caso:\n  ros__parameters:\n    passo: 0.1\n")
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("GROS_PASTA_OPERADOR", str(tmp_path / "operador"))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(tmp_path / "operador")             # é a pasta em que a sessão abre que diz o perfil (ADR 0020)
    (tmp_path / "agent.level").write_text("3\n")
    for k, v in (("GROS_ETC", tmp_path), ("GROS_ESTADO", tmp_path / "e"), ("GROS_SNAPSHOT_CMD", "false"), ("XDG_STATE_HOME", tmp_path / "s")):
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(agente_dentro, "PASTA", str(RAIZ / "tests"))
    da_vm = {"tema_estado", "snapshot_listar", "servico_status", "pacote_buscar", "pacote_info"}
    ligando = subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True).stdout.strip() in ("initializing", "starting")
    pedidas = [[n, a] for n, (a, _) in mcp.LEITURA.items() if n not in da_vm]
    r = agente_dentro.ac_mcp_na_sessao({"servidor": str(RAIZ / "agent" / "mcp" / "gros-mcp"), "chamadas": [
        *pedidas, ["pacote_info", {"nome|pacote": "bash", "nada|disso": 1}], ["nao_existe", {}], ["servico_status", {}]]})
    assert set(mcp.LEITURA) | mcp.ESCRITA <= set(r["ferramentas"])
    *feitas, traduzida, falta, erro = r["chamadas"]
    ruins = [f for f in feitas if not f["ok"] or not mcp.LEITURA[f["nome"]][1](f["dados"])]
    if ligando:                                          # máquina recém-criada: o systemd ainda não tem o tempo de boot, e diz isso
        ruins = [f for f in ruins if f["nome"] != "sistema_boot_analise" or "not yet finished" not in f["dados"].get("motivo", "")]
    assert len(feitas) == len(pedidas) and not ruins, json.dumps(ruins, ensure_ascii=False)
    assert traduzida["args"] == {"nome": "bash"}
    assert falta == {"nome": "nao_existe", "existe": False} and not erro["ok"]

    so_na_vm = {"snapshot_diff", "snapshot_desfazer", "config_escrever", "sistema_modo", "ros_tf_checar", "ros_diagnostico",
                "servico_criar", "agente_rotina", "distro_fonte", *mcp.NOVAS["k33"]}
    novas = {n: v for delas in mcp.NOVAS.values() for n, v in delas.items() if n not in so_na_vm}
    r = agente_dentro.ac_mcp_na_sessao({"servidor": str(RAIZ / "agent" / "mcp" / "gros-mcp"), "chamadas": [
        *([n, a] for n, (a, _) in novas.items() if n != "mudancas_mostrar"), *([n, a] for n, (_, a, _) in mcp.RECUSAM.items())]})
    assert set(mcp.DE_QUEM) <= set(r["ferramentas"])
    feitas = {f["nome"]: f for f in r["chamadas"]}
    mudanca = feitas["ros_param_escrever"]["dados"].get("registro")
    feitas |= {f["nome"]: f for f in agente_dentro.ac_mcp_na_sessao({
        "servidor": str(RAIZ / "agent" / "mcp" / "gros-mcp"), "chamadas": [["mudancas_mostrar", {"id": mudanca}]]})["chamadas"]}
    ruins = [f for n, f in feitas.items() if n in novas and not (f["ok"] and novas[n][1](f["dados"]))]
    assert set(feitas) == {*novas, *mcp.RECUSAM} and not ruins, json.dumps(ruins, ensure_ascii=False)
    for nome in ("ros_param_escrever", "ros_workspace_criar"):
        arquivo, trecho = mcp.EFEITO[nome]
        assert trecho in Path(arquivo.replace("~", str(tmp_path / "casa"), 1)).read_text(encoding="utf-8")
    for nome, (_, _, diz) in mcp.RECUSAM.items():
        assert not feitas[nome]["ok"] and diz in feitas[nome]["texto"], feitas[nome]
