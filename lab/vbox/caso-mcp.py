#!/usr/bin/env python3
"""Prova o gros-mcp numa VM instalada: toda ferramenta chamada de verdade na sessão Plasma, conferindo o efeito na máquina.

    python lab/vbox/caso-mcp.py --vm inst --saida D:/gros-lab/relatorios/mcp

O cliente é o tests/mcp_cliente.py (vai junto para a VM). Ferramenta que o servidor anuncia e não tem caso aqui reprova:
quem cria uma ferramenta acrescenta a linha dela em NOVAS, com o que a resposta tem de trazer.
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

# As que chegaram em pacotes de trabalho: numa VM de ISO mais antiga que o pacote, saem "não se aplica" com o nome dele.
# ferramenta -> (argumentos, o que a resposta tem de trazer). Aqui elas são chamadas no modo que não estraga a VM nem precisa
# de robô, placa ou internet; o serviço de verdade de cada uma é provado pelo roteiro ou pela prova do pacote dela.
SNAPSHOT, MUDANCA = "<último snapshot>", "<última mudança>"
YAML, CONF = "~/gros-caso.yaml", "/etc/gros-caso-k37.conf"
TAREFA = lambda d: d["estado"] and d["rodando"] is False  # noqa: E731
FONTE = {"nome": "caso-teste", "url": "https://exemplo.invalid/apt", "suite": "resolute", "chave_url": "https://exemplo.invalid/chave.asc",
         "impressao": "A" * 40, "pacotes": ["programa-que-nao-existe"]}
NOVAS = {
    "k26": {
        "pacote_atualizar": ({"acao": "simular"}, lambda d: "total" in d["pacotes"]),
        "snapshot_diff": ({"antes": SNAPSHOT}, lambda d: "total" in d),
        "config_ler": ({"caminho": "/etc/hostname"}, lambda d: d["conteudo"]),
        "config_escrever": ({"caminho": CONF, "conteudo": "teste = 1\n", "motivo": "roteiro de teste"}, lambda d: d["resumo"]),
        "snapshot_desfazer": ({"antes": SNAPSHOT, "simular": True}, lambda d: d.get("simulado") or d.get("voltariam") == 0),
        "mudancas_mostrar": ({"id": MUDANCA}, lambda d: d["id"] and "pode" in d["desfazer"]),
        "agente_pendencia": ({"pergunta": "Teste do roteiro: um ou dois?", "opcoes": ["um", "dois"], "sugestao": 1,
                              "porque": "roteiro de teste"}, lambda d: d["pendencia"]),
        "sistema_modo": ({"modo": "normal"}, lambda d: d["para"] == "normal"),
    },
    "k33": {
        "janela_listar": ({}, lambda d: "janelas" in d),
        "kde_config_ler": ({"arquivo": "kdeglobals", "grupo": ["General"], "chave": "ColorScheme"}, lambda d: d["valor"]),
        "arquivo_padrao": ({"tipo": ".txt"}, lambda d: d["atual"]),
        "tela_configurar": ({}, lambda d: d["monitores"]),
        "tema_token": ({"modo": "escuro"}, lambda d: "primaria" in d["cores"]),
    },
    "k32": {
        "hw_gpu_teste": ({}, lambda d: d["motor"]),
        "hw_udev_regra": ({"acao": "listar"}, lambda d: "regras" in d),
        "hw_firmware_gravar": ({"acao": "estado"}, lambda d: TAREFA(d["gravacao"])),
    },
    "k19": {
        "ros_tf_checar": ({}, lambda d: "ligacoes" in d),
        "ros_diagnostico": ({}, lambda d: d["veredito"]),
        "ros_param_ler": ({"arquivo": YAML, "no": "/caso"}, lambda d: "0.1" in str(d)),
        "ros_param_escrever": ({"arquivo": YAML, "no": "/caso", "parametro": "passo", "valor": "0.4"}, lambda d: d["mudou"]),
        "ros_sim": ({"acao": "estado"}, TAREFA),
        "ros_bench": ({"acao": "estado"}, TAREFA),
        "ros_build": ({"acao": "estado"}, TAREFA),
        "ros_bag": ({"acao": "listar"}, lambda d: "bags" in d),
        "ros_workspace_criar": ({"nome": "gros-caso"}, lambda d: d["workspace"]),
    },
    "k42": {
        "servico_criar": ({"nome": "caso-gros", "comando": ["/usr/bin/true"], "quando": "manual"}, lambda d: d["arquivos"]),
        "agente_rotina": ({"acao": "listar"}, lambda d: any(r["instalada"] for r in d["rotinas"])),
        "rede_teste": ({}, lambda d: d["enderecos"]),
        "repositorio_listar": ({}, lambda d: d["outras_do_apt"] or d["fornecedores"]),
        "dev_banco": ({"acao": "listar"}, lambda d: "bancos" in d),
        "dev_container": ({"acao": "listar"}, lambda d: "conteineres" in d),
        "dev_versao_instalar": ({"acao": "estado", "caminho": "~/projeto"}, TAREFA),
    },
    "k34": {
        "distro_fonte": ({"caminho": "/etc/gros/ros.conf"}, lambda d: "gros-core" in str(d["pacote"])),
        "distro_propor": ({"acao": "estado"}, TAREFA),
        "distro_construir": ({"acao": "estado"}, TAREFA),
        "distro_testar": ({"acao": "estado"}, TAREFA),
    },
}
# Têm de dizer não: a trava delas, ou o que falta nesta máquina. ferramenta -> (pacote, argumentos, o que a recusa diz)
RECUSAM = {
    "hw_serial_monitor": ("k32", {"porta": "/dev/ttyUSB9"}, "não é uma porta serial"),
    "repositorio_adicionar": ("k42", FONTE, "chave"),
    "distro_enviar": ("k34", {"titulo": "Teste do roteiro", "texto": "teste", "veredito": "aprovado", "parecer": "teste"}, "gros-os"),
}
# Aqui só se confere que existem: o efeito precisa de clique, de outra máquina ou de um robô. ferramenta -> (pacote, quem prova)
SO_EXISTEM = {
    "sistema_energia": ("k26", "lab/vbox/mcp_sistema_dentro.py"),
    "janela_focar": ("k33", "lab/vbox/desktop_dentro.py"),
    "tela_capturar": ("k33", "lab/vbox/desktop_dentro.py"),
    "kde_config_escrever": ("k33", "lab/vbox/desktop_dentro.py"),
    "ros_nav2_perfil": ("k19", "tests/prova-mcp-ros.py"),
    "rede_configurar": ("k42", "tests/admin-chroot.sh"),
    "repositorio_propor": ("k42", "tests/test_mcp_admin.py"),
}
DE_QUEM = {n: p for p, delas in NOVAS.items() for n in delas} | {n: v[0] for n, v in {**RECUSAM, **SO_EXISTEM}.items()}
# O efeito na máquina: ferramenta -> (arquivo, o que ele tem de ter depois)
EFEITO = {"config_escrever": (CONF, "teste = 1"), "ros_param_escrever": (YAML, "0.4"),
          "servico_criar": ("~/.config/systemd/user/caso-gros.service", "/usr/bin/true"),
          "ros_workspace_criar": ("~/ros_ws/gros-caso/CLAUDE.md", "gros-caso")}
PEDEM_ROOT = {"config_escrever", "snapshot_diff", "snapshot_desfazer"}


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
    sem_caso = set(r["ferramentas"]) - set(LEITURA) - ESCRITA - set(DE_QUEM)
    c.item("toda ferramenta que o servidor anuncia tem caso", not sem_caso, sorted(sem_caso), "caso-mcp.py")
    c.numeros["ferramentas"] = len(r["ferramentas"])
    feitas = {f["nome"]: f for f in r["chamadas"]}
    for nome, (_, confere) in LEITURA.items():
        f = feitas.get(nome, {"existe": False})
        if nome == "snapshot_listar" and not c.fatos["sudo_sem_senha"] and f.get("ok") and "senha" in str(f["dados"].get("motivo")):
            c.nao_se_aplica("snapshot_listar responde certo", "k36", "nesta VM o sudo do agente pede senha")
            continue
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
    c.com_grupo()
    c.ir_para(3)
    existem = set(chamar(c)["ferramentas"])
    for nome, pacote in DE_QUEM.items():
        if nome not in existem:
            c.nao_se_aplica(f"{nome} responde certo", pacote, "o servidor não anuncia esta ferramenta")
    if not existem & set(DE_QUEM):
        return
    ultimo = c.comando("snapper -c root --csvout list --columns number | tail -1", "raiz")["saida"]
    valores = {SNAPSHOT: int(ultimo) if ultimo.isdigit() else 1,
               MUDANCA: c.comando("gros changes list --json -n 1 | python3 -c 'import json,sys; print(json.load(sys.stdin)[0][\"id\"])'")["saida"]}
    c.comando(f"mkdir -p ~/projeto; printf '/caso:\\n  ros__parameters:\\n    passo: 0.1\\n' > {YAML}")
    for pacote, delas in NOVAS.items():
        for nome, (args, confere) in delas.items():
            if nome in existem:
                uma_nova(c, nome, {k: valores.get(v, v) if isinstance(v, str) else v for k, v in args.items()}, confere, pacote)
    for nome, (pacote, args, diz) in RECUSAM.items():
        if nome in existem:
            r = uma(c, nome, args)
            c.item(f"{nome} recusa o que não pode fazer aqui, e diz por quê", not r["ok"] and diz in r["texto"], r, f"{DONO} ({pacote})")
    for nome, (_, prova) in SO_EXISTEM.items():
        if nome in existem:
            c.item(f"{nome} existe (não é chamada aqui: quem prova é {prova})", True)
    c.comando(f"rm -f {CONF}", "raiz")
    c.comando(f"rm -rf {YAML} ~/ros_ws/gros-caso ~/.config/systemd/user/caso-gros.service; systemctl --user daemon-reload")


def uma_nova(c: Caso, nome: str, args: dict, confere, pacote: str) -> None:
    r = uma(c, nome, args)
    if nome in PEDEM_ROOT and not c.fatos["sudo_sem_senha"] and not r["ok"] and "senha" in r["texto"]:
        c.nao_se_aplica(f"{nome} responde certo", "k36", "nesta VM o sudo do agente pede senha")
        return
    if not r["ok"] and nome.startswith("ros_") and "não está instalado nesta máquina" in r["texto"]:
        c.item(f"{nome} diz que falta o ROS", not c.comando("ls -d /opt/ros/*/setup.bash")["saida"], r, f"{DONO} ({pacote})")
        return
    try:
        passou = r["ok"] and confere(r["dados"])
    except (KeyError, TypeError, IndexError):
        passou = False
    if nome in EFEITO:
        arquivo, trecho = EFEITO[nome]
        r["na_maquina"] = c.comando(f"cat {arquivo}")["saida"]
        passou = passou and trecho in r["na_maquina"]
    c.item(f"{nome} responde certo", passou, r, f"{DONO} ({pacote})")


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
