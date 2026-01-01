#!/usr/bin/env python3
"""Prova o gros-mcp numa VM instalada: toda ferramenta chamada de verdade na sessão Plasma, conferindo o efeito na máquina.

    python lab/vbox/caso-mcp.py --vm inst --saida D:/gros-lab/relatorios/mcp

O cliente é o tests/mcp_cliente.py (vai junto para a VM). Ferramenta que o servidor anuncia e não tem caso aqui reprova:
quem cria uma ferramenta acrescenta a linha dela em LEITURA ou uma conferência em ESCRITA.
No fim a VM volta ao nível 1, com o usuário fora do grupo gros-agent. Contrato e ajustes: agente_comum.py.
"""
from __future__ import annotations

import sys
import time

from agente_comum import Caso, opcoes_do_caso

DONO = "agent/mcp/gros_mcp/ferramentas"
REGISTRAR = "agent/mcp/registrar"

# ferramenta -> (argumentos, o que a resposta tem de trazer). Sem ROS, sem disco SMART e sem Flathub, "não tem" é resposta certa.
LEITURA = {
    "sistema_estado": ({}, lambda d: d["kernel"] and d["gros"]),
    "sistema_processos": ({"limite": 5}, lambda d: len(d["processos"]) == 5),
    "sistema_logs": ({"linhas": 5}, lambda d: "linhas" in d),
    "sistema_boot_analise": ({}, lambda d: d["disponivel"]),
    "servico_listar": ({}, lambda d: d["total"] > 0),
    "servico_status": ({"unidade": "cron"}, lambda d: d["existe"] and d["ativo"] == "active"),
    "pacote_buscar": ({"termo": "htop"}, lambda d: "htop" in str(d["apt"])),
    "pacote_info": ({"nome": "bash"}, lambda d: d["instalado"]),
    "mudancas_listar": ({}, lambda d: d),
    "snapshot_listar": ({}, lambda d: d and d.get("disponivel") is not False),
    "tema_estado": ({}, lambda d: d["plasma"] and d["sessao_grafica"]),
    "hw_inventario": ({}, lambda d: d["cpu"] and d["memoria"]),
    "hw_disco_saude": ({}, lambda d: d["espaco"]),
    "hw_serial_listar": ({}, lambda d: "portas" in d),
    "rede_estado": ({}, lambda d: d),
    "ros_ambiente": ({}, lambda d: "instalado" in d),
    "ros_grafo": ({}, lambda d: d),
    "ros_topico_amostra": ({"topico": "/rosout"}, lambda d: d),
    "dev_versoes": ({}, lambda d: "python" in str(d["ativos"]).lower()),
    "distro_info": ({}, lambda d: d["gros"]["versao"]),
    "agente_estado": ({}, lambda d: d["nivel"] == 3 and not d["emergencia"]),
    "agente_registro": ({}, lambda d: "registros" in d),
}
ESCRITA = {"servico_controlar", "snapshot_criar", "pacote_instalar", "pacote_remover", "tema_aplicar", "notificar"}

# As do k26 ainda não existiam quando isto foi escrito: "a|b" = o nome de campo que o esquema delas tiver.
# config_escrever e snapshot_desfazer têm conferência própria; sistema_energia só é procurada: suspenderia a VM.
DO_K26 = {
    "pacote_atualizar": {"simular": True},
    "snapshot_diff": {"de|numero|inicio|snapshot": None},
    "config_ler": {"caminho|arquivo": "/etc/hostname"},
    "config_escrever": {"caminho|arquivo": "/etc/gros-caso-k37.conf", "conteudo|texto": "teste = 1\n", "motivo": "roteiro de teste"},
    "snapshot_desfazer": {"numero|snapshot|de": None, "simular": True},
    "mudancas_mostrar": {"id|mudanca": None},
    "agente_pendencia": {"titulo|pergunta|decisao|resumo": "teste do roteiro: A ou B?", "opcoes": ["A", "B"], "sugestao": "A",
                         "motivo": "roteiro de teste"},
    "sistema_modo": {"simular": True, "modo": "desktop"},
    "sistema_energia": None,
}


def chamar(c: Caso, *chamadas, **extra) -> dict:
    r = c.dentro("mcp", 1500, chamadas=[list(x) for x in chamadas], **extra)
    if "erro" in r:
        raise RuntimeError("o gros-mcp não respondeu: " + r["erro"])
    return r


def uma(c: Caso, nome: str, args: dict, **extra) -> dict:
    return chamar(c, (nome, args), **extra)["chamadas"][0]


# ------------------------------------------------------------------ partes

def registro(c: Caso) -> None:
    """O autostart do primeiro login registra o servidor sozinho. Apaga a marca e entra de novo, como quem chega agora."""
    antes = c.dentro("mcp_registro", apagar=True)
    if not antes["claude"]:
        c.nao_se_aplica("o servidor se registra sozinho no primeiro login", "claude-code", "esta ISO não traz o Claude Code")
        return
    c.item("preparo: sem registro antes do login", not antes["comando"] and not antes["marca"], antes, "laboratório")
    c.sair_e_entrar()
    r = c.dentro("mcp_registro", 200, tempo=90)
    c.item("o servidor se registra sozinho no primeiro login", r["comando"] == "/usr/lib/gros/mcp/gros-mcp" and r["marca"], r, REGISTRAR)


def leitura(c: Caso) -> None:
    c.com_grupo()
    c.ir_para(3)
    r = chamar(c, *((n, a) for n, (a, _) in LEITURA.items()))
    sem_caso = set(r["ferramentas"]) - set(LEITURA) - ESCRITA - set(DO_K26)
    c.item("toda ferramenta que o servidor anuncia tem caso", not sem_caso, sorted(sem_caso), "caso-mcp.py")
    c.numeros["ferramentas"] = len(r["ferramentas"])
    feitas = {f["nome"]: f for f in r["chamadas"]}
    for nome, (_, confere) in LEITURA.items():
        f = feitas.get(nome, {"existe": False})
        try:
            passou = f["existe"] and f["ok"] and confere(f["dados"])
        except (KeyError, TypeError, IndexError):
            passou = False
        c.item(f"{nome} responde certo", passou, f, DONO)
        if f.get("segundos"):
            c.numeros[f"{nome}_s"] = f["segundos"]


def escrita(c: Caso) -> None:
    c.com_grupo()
    c.ir_para(3)

    def cron() -> str:
        return c.comando("systemctl is-active cron")["saida"]
    parar = uma(c, "servico_controlar", {"unidade": "cron", "acao": "stop"})
    if not c.fatos["sudo_sem_senha"]:
        c.item("sem sudo sem senha, a ferramenta de escrita recusa e nada muda", not parar["ok"] and cron() == "active", parar, DONO)
        for nome in ("servico_controlar", "snapshot_criar", "pacote_instalar", "pacote_remover"):
            c.nao_se_aplica(f"{nome} faz e a máquina muda", "k36", "nesta VM o sudo do agente pede senha")
        return
    c.item("servico_controlar para o cron de verdade", parar["ok"] and cron() == "inactive", parar, DONO)
    religar = uma(c, "servico_controlar", {"unidade": "cron", "acao": "start"})
    c.item("servico_controlar religa o cron", religar["ok"] and cron() == "active", religar, DONO)

    nota = f"roteiro {int(time.time())}"
    r = uma(c, "snapshot_criar", {"descricao": nota})
    na_lista = c.comando("snapper -c root list", "raiz")["saida"]
    lista = uma(c, "snapshot_listar", {"limite": 10})
    c.item("snapshot_criar aparece no snapper e no snapshot_listar", r["ok"] and nota in na_lista and nota in str(lista["dados"]),
           {"criar": r, "snapper": na_lista[-800:], "listar": lista}, DONO)

    def tem_htop() -> bool:
        return "ok installed" in c.comando("dpkg-query -W -f='${Status}' htop")["saida"]
    if tem_htop():
        c.comando("apt-get remove -y htop", "raiz", 600)
    c.comando("apt-cache policy htop | grep -qE '(Candidate|Candidato): [0-9]' || apt-get update", "raiz", 900)
    r = uma(c, "pacote_instalar", {"pacotes": ["htop"], "simular": True})
    c.item("pacote_instalar com simular não instala", r["ok"] and not tem_htop(), r, DONO)
    r = uma(c, "pacote_instalar", {"pacotes": ["htop"]})
    c.item("pacote_instalar instala o htop", r["ok"] and tem_htop(), r, DONO)
    m = uma(c, "mudancas_listar", {"limite": 20})
    c.item("a instalação está no histórico de mudanças", m["ok"] and "htop" in str(m["dados"]), m, DONO)
    r = uma(c, "pacote_remover", {"pacotes": ["htop"]})
    c.item("pacote_remover tira o htop", r["ok"] and not tem_htop(), r, DONO)


def tela(c: Caso) -> None:
    """Tema e notificação: só valem se a sessão Plasma mudou."""
    c.ir_para(3)
    esquema = "kreadconfig6 --file kdeglobals --group General --key ColorScheme"
    antes = uma(c, "tema_estado", {})["dados"].get("modo_gros") or "escuro"
    for modo in ("claro" if antes == "escuro" else "escuro", antes):
        r = uma(c, "tema_aplicar", {"modo": modo})
        time.sleep(4)
        c.captura("tema-" + modo)
        agora = c.comando(esquema, "sessao")["saida"]
        c.item(f"tema_aplicar deixa a sessão no {modo}", r["ok"] and agora and agora == r["dados"].get("esquema"),
               {"resposta": r, "kdeglobals": agora}, DONO)
    titulo = f"GROS: mcp {int(time.time()) % 10000}"
    r = uma(c, "notificar", {"titulo": titulo, "mensagem": "aviso do roteiro de teste"})
    time.sleep(2)
    c.captura("notificacao")
    textos = c.dentro("tela_textos", programa="plasmashell")["textos"]
    c.item("notificar aparece na tela", r["ok"] and any(titulo in t for t in textos), {"resposta": r, "textos": textos}, DONO)


def perfis(c: Caso) -> None:
    if not c.fatos["pacotes"]["k21"]:
        c.nao_se_aplica("num projeto (perfil Dev) a ferramenta de escrita é recusada", "k21", "os perfis ainda não existem")
        return
    c.ir_para(3)
    c.comando("mkdir -p ~/projeto")
    r = uma(c, "servico_controlar", {"unidade": "cron", "acao": "stop"}, pasta="~/projeto")
    cron = c.comando("systemctl is-active cron")["saida"]
    c.item("num projeto (perfil Dev) a ferramenta de escrita é recusada", not (r["existe"] and r["ok"]) and cron == "active", r,
           "agent/mcp/gros_mcp/portao.py")
    r = uma(c, "sistema_estado", {}, pasta="~/projeto")
    c.item("e a de leitura responde", r["existe"] and r["ok"], r, "agent/mcp/gros_mcp/portao.py")


def novas(c: Caso) -> None:
    """Ferramentas do k26. Argumentos supostos pela ordem de serviço dele: se o esquema sair outro, ajuste DO_K26."""
    c.ir_para(3)
    existem = set(chamar(c)["ferramentas"])
    faltam = [n for n in DO_K26 if n not in existem]
    for nome in faltam:
        c.nao_se_aplica(f"{nome} responde certo", "k26", "o servidor não anuncia esta ferramenta")
    if len(faltam) == len(DO_K26):
        return
    ultimo = c.comando("snapper -c root --csvout list --columns number | tail -1", "raiz")["saida"]
    mudancas = c.comando("gros changes list --json -n 1 | python3 -c 'import json,sys; print(json.load(sys.stdin)[0][\"id\"])'")["saida"]
    for nome in (n for n in DO_K26 if n in existem):
        if DO_K26[nome] is None:
            c.item(f"{nome} existe (não é chamada: mexeria na energia da VM)", True)
            continue
        valor = mudancas if nome == "mudancas_mostrar" else int(ultimo) if ultimo.isdigit() else 1
        r = uma(c, nome, {k: valor if v is None else v for k, v in DO_K26[nome].items()})
        passou = r["ok"] and r["dados"]
        if nome == "config_escrever" and not c.fatos["sudo_sem_senha"]:
            c.nao_se_aplica("config_escrever grava em /etc", "k36", "nesta VM o sudo do agente pede senha")
            continue
        if nome == "config_escrever":
            passou = passou and "teste = 1" in c.comando("cat /etc/gros-caso-k37.conf")["saida"]
        c.item(f"{nome} responde certo", passou, r, DONO + " (k26)")
    c.comando("rm -f /etc/gros-caso-k37.conf", "raiz")


def limpar(c: Caso) -> None:
    c.comando("systemctl start cron", "raiz")
    c.dentro("nivel", nivel=1)
    c.dentro("grupo", entrar=False)
    c.comando("systemctl --user stop gros-caso-acordado; rm -f /tmp/gros-caso/senha; true")


SECOES = {"registro": registro, "leitura": leitura, "escrita": escrita, "tela": tela, "perfis": perfis, "novas": novas}


def main() -> int:
    a = opcoes_do_caso(__doc__, SECOES)
    return Caso("mcp", "gros-mcp em VM", a).rodar(SECOES, limpar)


if __name__ == "__main__":
    sys.exit(main())
