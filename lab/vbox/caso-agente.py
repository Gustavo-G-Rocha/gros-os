#!/usr/bin/env python3
"""Prova o agente do GROS numa VM instalada, sem login no Claude: níveis, volta, liberação, emergência e canais.

    python lab/vbox/instalar-iso.py ISO --nome inst --manter          # primeiro: a VM instalada
    python lab/vbox/caso-agente.py --vm inst --saida D:/gros-lab/relatorios/agente
    python lab/vbox/caso-agente.py --vm inst --saida PASTA --secoes emergencia --sabotar emergencia   # TEM de sair 1

Quem faz o papel do Claude Code é o roteiro: manda aos hooks os JSON que ele mandaria e roda o comando que o portão deixou.
O que é do dono (senha, SIM, atalho, botão) é feito como ele faria. Nenhum comando de risco é executado, só classificado.
Muda a VM: no fim ela volta ao nível 1, com o usuário fora do grupo gros-agent. Contrato e ajustes: agente_comum.py.
"""
from __future__ import annotations

import sys
import time

from agente_comum import AJUSTES, SENHA, USUARIO, Caso, opcoes_do_caso

PORTAO, OPERAR, REGISTRO = "agent/hooks/portao-de-risco", "agent/operar.py", "agent/registro.py"
WIDGET, NIVEL = "gros-agent: widget org.gros.agente", "agent/definir-nivel"


def autonomia(c: Caso) -> str:
    """Nos níveis 2 e 3 o portão só segue sozinho se conseguir o snapshot sem senha. "" = consegue nesta VM; senão, o
    pacote que falta. Até o fx-agente era o sudo sem senha do grupo; depois dele, o pedir-senha (k18) ou o k36."""
    if not c.fatos["grupo_so_com_intermediario"] or c.fatos["intermediario"] or c.fatos["pacotes"]["k18"]:
        return ""
    return "k18"


def esperado(nivel: int, classe: str, sozinho: bool, perfil: str = "operador") -> tuple[str, ...]:
    """O que o portão pode responder (plano 5.4). "nada" = segue o modo de permissão do nível, que nos níveis 0 e 1 pergunta.
    No perfil Dev (sessão aberta num projeto, ADR 0020) o que mexe no sistema é negado em qualquer nível."""
    if nivel == 0 or classe == "negado":
        return ("deny",)
    if perfil == "dev" and classe != "outro" and not classe.endswith("leitura"):
        return ("deny",)
    if classe.endswith("leitura"):
        return ("allow",)
    if classe == "outro":
        return ("nada",)
    if classe == "piso":
        return ("deny",) if nivel == 3 else ("ask",)
    if classe == "sensivel" and nivel < 3:
        return ("ask",)
    if nivel == 1:
        return ("ask", "nada")
    return ("allow",) if sozinho else ("ask",)


# ------------------------------------------------------------------ partes

def registro(c: Caso) -> None:
    r = c.dentro("registro")
    c.item("o soquete do registro está de pé e o systemd atendeu a auditoria",
           r["socket"] == "active" and r["depois"] > r["antes"], r, REGISTRO)
    c.item("quem gravou foi o root, no histórico do sistema", r["id"] and r["fonte"] == "sistema" and r["pelo_root"], r, REGISTRO)
    c.item("nenhum serviço do registro falhou", not r["falhas"], r["falhas"], REGISTRO)
    r = c.dentro("relogios")["relogios"]
    timers = {k: v for k, v in r.items() if k.endswith(".timer")}
    c.item("há rotina agendada do sistema e do usuário",
           {k.split(":")[0] for k in timers} == {"sistema", "usuario"}, r, "gros-agent: unidades")
    c.item("todo timer do agente está ativo e com hora marcada",
           timers and all(v["estado"] == "active" for v in r.values())
           and any(v["proxima"] not in ("", "0", "n/a") for v in timers.values()), r, "gros-agent: unidades")


def niveis(c: Caso) -> None:
    c.com_grupo()
    falta = autonomia(c)
    for n in (0, 1, 2, 3):
        antes = c.dentro("comando", comando="cat /etc/gros/agent.level")["saida"]
        r = c.dentro("nivel", nivel=n)
        c.item(f"nível {n}: gros agent level troca o nível", r["nivel"] == n, r, NIVEL)
        if antes.isdigit() and n > int(antes):
            c.item(f"nível {n}: subir pede a senha do dono", r["pediu_senha"], r, NIVEL)
        decisoes = c.dentro("matriz", 600)["decisoes"]
        c.numeros[f"portao_n{n}_s"] = max(d["segundos"] for d in decisoes.values())
        for classe, d in decisoes.items():
            pode = esperado(n, classe, not falta)
            c.item(f"nível {n}: {classe} -> {' ou '.join(pode)}", d["decisao"] in pode, d, PORTAO)
        if c.fatos["pacotes"]["k21"]:
            for classe, d in c.dentro("matriz", 600, pasta="~/projeto")["decisoes"].items():
                pode = esperado(n, classe, not falta, "dev")
                c.item(f"nível {n}, num projeto (perfil Dev): {classe} -> {' ou '.join(pode)}", d["decisao"] in pode, d, "agent/perfil.py")
    if not c.fatos["pacotes"]["k21"]:
        c.nao_se_aplica("num projeto (perfil Dev) o que mexe no sistema é negado", "k21", "os perfis ainda não existem")
    if falta:
        c.nao_se_aplica("níveis 2 e 3: mudança no sistema segue sozinha, com snapshot antes", falta,
                        "sem snapshot sem senha o portão pergunta, que é o certo por enquanto")


def instalar(c: Caso) -> None:
    c.com_grupo()
    for n in (1, 3):
        c.ir_para(n)
        falta = "" if n == 1 else autonomia(c)
        r = c.dentro("instalar", 2400, pacote="htop")
        sozinho = n == 3 and not falta
        if sozinho:
            c.item("nível 3: o htop entra sem pergunta nem senha", r["decisao"]["decisao"] == "allow" and r["via"] == "agente", r, PORTAO)
            c.item("nível 3: o portão tirou um snapshot antes", r["snapshots_do_portao"], r, PORTAO)
            c.item("nível 3: o registro aponta o snapshot de antes", r["snapshot_antes"], r, "agent/hooks/auditoria")
        else:
            c.item(f"nível {n}: instalar pede o OK do dono", r["decisao"]["decisao"] in ("ask", "nada"), r, PORTAO)
            if falta:
                c.nao_se_aplica("nível 3: o htop entra sozinho, com snapshot antes", falta, "o portão pergunta nesta VM")
        c.item(f"nível {n}: o htop ficou instalado", r["codigo"] == 0 and r["instalado"], r, "gros-core: apt e snapper")
        c.item(f"nível {n}: a auditoria registrou e está no gros changes list",
               r["auditoria"] and r["na_lista_agente"], r, "agent/hooks/auditoria")
        c.item(f"nível {n}: a instalação do apt está no gros changes list", r["apt"], r, "tools/gros/cli/changes.py")
        volta = r["registro"] if sozinho and r["snapshot_antes"] else r["apt"]
        if volta:
            u = c.dentro("desfazer", 1200, id=volta, pacote="htop")
            c.item(f"nível {n}: gros changes undo {volta.split('-')[0]}-… tira o htop, com SIM do dono",
                   u["codigo"] == 0 and u["pediu_sim"] and not u["instalado"] and not u["programa"], u, "tools/gros/cli/changes.py")


def liberacao(c: Caso) -> None:
    c.com_grupo()
    c.ir_para(3)
    alvo = f"sudo grub-install /dev/sda # {int(time.time())}"          # só é classificado; o carimbo separa do que já houve
    pedido = {"ferramenta": "Bash", "entrada": {"command": alvo}}
    p = c.dentro("portao", **pedido)
    c.item("nível 3: o piso é negado", p["decisao"] == "deny", p, PORTAO)
    lista = c.dentro("pendencias")["pendencias"]
    minha = next((x for x in lista if alvo in x["resumo"]), None)
    c.item("o que o piso negou virou pendência", minha, lista, PORTAO)
    k02 = c.fatos["pacotes"]["k02"]
    if c.fatos["grupo_so_com_intermediario"] and not k02:
        c.nao_se_aplica("o dono libera, passa uma vez e volta a ser negado", "k02",
                        "sem ele a ficha não é consumida quando o sudo do agente pede senha")
        return
    r = c.dentro("liberar", alvo=str(minha["id"]) if k02 and minha else alvo)
    c.item("liberar exige SIM e a senha do dono", r["codigo"] == 0 and r["pediu_sim"] and r["pediu_senha"], r, "agent/ficha.py")
    vezes = [c.dentro("portao", **pedido) for _ in range(2)]
    c.item("liberado, passa uma vez", vezes[0]["decisao"] == ("ask" if autonomia(c) else "allow"), vezes, "agent/ficha.py")
    c.item("na segunda vez volta a ser negado", vezes[1]["decisao"] == "deny", vezes, "agent/ficha.py")


def pelo_assistente(c: Caso, nivel: int) -> dict:
    r = c.dentro("assistente_abrir", nivel=nivel)
    if r["pkexec"]:
        time.sleep(AJUSTES["dialogo_s"])
        c.captura(f"assistente-nivel-{nivel}-senha")
        c.digitar(SENHA)
        c.tecla("enter")
    acoes = c.dentro("assistente_ler")["acoes"]
    c.item(f"o assistente aplica o nível {nivel} com a senha do dono",
           r["pkexec"] and acoes and all(x["estado"] == "ok" for x in acoes), {"abrir": r, "acoes": acoes},
           "tools/boas-vindas/aplicar-nivel")
    return c.dentro("estado_nivel")


def sessao(c: Caso) -> None:
    """Grupo e sudo depois do assistente, e o assistente contra o terminal."""
    if "gros-agent" in c.fatos["grupos_banco"]:
        c.dentro("grupo", entrar=False)
    c.ir_para(1)
    c.sair_e_entrar()
    c.item("no nível 1 o sudo do agente pede senha", not c.fatos["sudo_sem_senha"], c.fatos, "sudoers do gros-agent")
    assistente = pelo_assistente(c, 3)
    logo = c.dentro("fatos")
    if c.fatos["grupo_so_com_intermediario"] and not c.fatos["intermediario"]:
        c.item("sem o intermediário do sudo, o nível 3 não dá sudo sem senha",
               not assistente["grupo"] and not logo["sudo_sem_senha"], logo, "tools/boas-vindas/aplicar-nivel")
        c.nao_se_aplica("sudo sem senha só depois de sair e entrar", "k36", "o grupo só entra com o intermediário ligado")
    else:
        c.item("a sessão já aberta não ganha o grupo", assistente["grupo"] and "gros-agent" not in logo["grupos_sessao"],
               logo, "tools/boas-vindas/aplicar-nivel")
        c.item("nem sudo sem senha antes de sair", not logo["sudo_sem_senha"], logo, "sudoers do gros-agent")
        c.sair_e_entrar()
        c.item("depois de sair e entrar valem o grupo e o sudo sem senha",
               "gros-agent" in c.fatos["grupos_sessao"] and c.fatos["sudo_sem_senha"], c.fatos, "sudoers do gros-agent")
    # o mesmo nível pelos dois caminhos, partindo do mesmo lugar
    c.dentro("grupo", entrar=False)
    c.ir_para(1)
    c.ir_para(3)
    terminal = c.dentro("estado_nivel")
    dois = {"assistente": assistente, "terminal": terminal}
    sem_grupo = [{k: v for k, v in e.items() if k != "grupo"} for e in dois.values()]
    c.item("assistente e gros agent level deixam nível, sudoers e modo iguais", sem_grupo[0] == sem_grupo[1], dois, NIVEL)
    if assistente["grupo"] == terminal["grupo"]:
        c.item("assistente e gros agent level deixam o usuário no mesmo grupo", True)
    elif c.fatos["pacotes"]["k02"]:
        c.item("assistente e gros agent level deixam o usuário no mesmo grupo", False, dois, NIVEL)
    else:
        c.nao_se_aplica("assistente e gros agent level deixam o usuário no mesmo grupo", "k02", "o comando ainda não mexe no grupo")


def abrir_widget(c: Caso) -> dict:
    """Abre a janelinha do widget do agente no painel, pelo Plasma ou clicando na coordenada do ajuste."""
    if AJUSTES["widget_xy"]:
        c.clicar(*(int(v) for v in AJUSTES["widget_xy"].split(",")))
        r = {"achou": True, "por": "coordenada"}
    else:
        r = c.dentro("widget_abrir", icone=AJUSTES["widget_nome"], texto=AJUSTES["botao_parar"])
    time.sleep(2)
    return r


def acionar(c: Caso, meio: str) -> dict:
    """Aperta o botão de emergência por um dos três caminhos, com o cronômetro já correndo lá dentro."""
    if meio == "atalho":
        c.tecla("meta+shift+c")
        return {}
    if meio == "terminal":
        return c.dentro("emergencia_terminal")
    return c.dentro("tela_apertar", texto=AJUSTES["botao_parar"], programa="plasmashell", marcar=True)


def emergencia(c: Caso) -> None:
    c.com_grupo()
    for n in (1, 3):
        c.ir_para(n)
        for meio in ("atalho", "widget", "terminal"):
            nome = f"emergência pelo {meio}, nível {n}"
            try:
                uma_emergencia(c, nome, n, meio)
            finally:
                c.dentro("emergencia_limpar")
                c.dentro("retomar")                     # se a emergência não parou nada, isto não muda nada


def uma_emergencia(c: Caso, nome: str, n: int, meio: str) -> None:
    antes = c.dentro("emergencia_preparar")
    if not all(antes["pids"].values()):
        raise RuntimeError(f"o claude falso e as rotinas não subiram: {antes['pids']}")
    if meio == "widget":
        aberto = abrir_widget(c)
        c.captura(f"widget-aberto-n{n}")
        if not aberto["achou"]:
            c.item(f"{nome}: achei o widget no painel", False, aberto, WIDGET)
            return
    v = c.dentro("emergencia_vigiar", pids=antes["pids"], gatilho="tecla" if meio == "atalho" else "arquivo")
    if not v["pronto"]:
        raise RuntimeError(f"o cronômetro não subiu: {v['erro']}")
    acionado = acionar(c, meio)
    d = c.dentro("emergencia_ler", tempo=90)
    c.captura(f"emergencia-{meio}-n{n}")
    tempos = d["medida"].get("tempos", {})
    tudo = d["medida"].get("gatilho") and not d["medida"].get("faltou")
    total = max(tempos.values()) if tudo else None
    c.numeros[f"emergencia_{meio}_n{n}_s"] = total
    c.numeros[f"emergencia_{meio}_n{n}_tempos_s"] = tempos
    detalhe = {"acionado": acionado, **d}
    c.item(f"{nome}: sem processo nem rotina em menos de {AJUSTES['emergencia_s']} s",
           tudo and total < AJUSTES["emergencia_s"], detalhe, OPERAR)
    c.item(f"{nome}: não sobrou sessão do Claude nem rotina rodando",
           not d["claude_vivo"] and not {"active", "activating"} & set(d["rotinas"].values()), detalhe, OPERAR)
    c.item(f"{nome}: o portão nega até leitura", d["parado"] and d["leitura"]["decisao"] == "deny", detalhe, PORTAO)
    c.item(f"{nome}: nenhuma rotina fica agendada", "active" not in d["relogios"].values(), d["relogios"], OPERAR)
    c.dentro("emergencia_limpar")
    volta = c.dentro("retomar")
    ligados = {k for k, e in antes["relogios"].items() if e == "active"}
    c.item(f"{nome}: gros agent start pede a senha e devolve nível, portão e rotinas",
           volta["codigo"] == 0 and volta["pediu_senha"] and not volta["parado"] and volta["leitura"]["decisao"] == "allow"
           and volta["estado"] == antes["estado"] and ligados <= {k for k, e in volta["relogios"].items() if e == "active"},
           {"antes": antes, "depois": volta}, OPERAR)


def canais(c: Caso) -> None:
    c.ir_para(3)
    alvo = f"sudo grub-install /dev/sda # canais {int(time.time())}"
    c.dentro("portao", ferramenta="Bash", entrada={"command": alvo})
    aberto = abrir_widget(c)                            # abrir já consulta o estado
    time.sleep(4)
    c.captura("widget")
    textos = c.dentro("tela_textos", programa="plasmashell")["textos"]
    pendencias = c.dentro("pendencias")["pendencias"]
    c.item("o widget mostra o nível", aberto["achou"] and any("Nível 3" in t for t in textos), {"abrir": aberto, "textos": textos}, WIDGET)
    c.item("o widget mostra quantas pendências há", pendencias and f"Pendências ({len(pendencias)})" in textos,
           {"pendencias": pendencias, "textos": textos}, WIDGET)
    c.tecla("esc")

    c.tecla("meta+c")
    r = c.dentro("processo", padrao="konsole.*GROS-Claude", tempo=20)
    time.sleep(AJUSTES["dialogo_s"])
    c.captura("operador")
    c.item("Meta+C abre o Operador num terminal", r["processos"], r, "org.gros.operador.desktop")
    vezes = [c.dentro("operador")]
    for foto in ("operador-escondido", "operador-de-volta"):
        c.tecla("meta+c")
        time.sleep(3)
        vezes.append(c.dentro("operador"))
        c.captura(foto)
    c.item("Meta+C esconde e mostra a mesma conversa",
           any([v["janelas"].get(j) for v in vezes] == [False, True, False] for j in vezes[0]["janelas"])
           and len({p for v in vezes for p in v["processos"]}) == 1, vezes, "agent/terminal.py")
    c.dentro("encerrar", padrao="konsole.*GROS-Claude")

    for botao, quer in ((AJUSTES["botao_permitir"], "allow"), (AJUSTES["botao_negar"], "deny")):
        r = c.dentro("aprovacao_abrir")
        time.sleep(AJUSTES["dialogo_s"])
        c.captura("aprovacao-" + quer)
        clique = c.dentro("tela_apertar", texto=botao, programa="kdialog") if r["processos"] else {}
        d = c.dentro("aprovacao_ler")
        c.item(f"o diálogo de aprovação aparece e {botao} vale {quer}", r["processos"] and d["decisao"] == quer,
               {"abrir": r, "clique": clique, "resposta": d}, "agent/hooks/aprovacao-na-tela")

    titulo = f"GROS: teste {int(time.time()) % 10000}"
    r = c.dentro("notificar", titulo=titulo, corpo="aviso do roteiro de teste")
    time.sleep(2)
    c.captura("notificacao")
    textos = c.dentro("tela_textos", programa="plasmashell")["textos"]
    c.item("a notificação aparece na tela", r["entregue"] and any(titulo in t for t in textos), {"envio": r, "textos": textos},
           "agent/ganchos.py")


def painel(c: Caso) -> None:
    """Os dois widgets com o painel fechado (ADR 0043): nenhum processo do agente parado, e a luz do Modo ROS em até 2 s."""
    c.tecla("esc")
    c.dentro("processos_do_agente", segundos=70)        # a primeira ronda depois do login pode consultar uma vez
    r = c.dentro("processos_do_agente", segundos=130)
    c.item("painel fechado: em 130 s o widget não abre processo do agente",
           not [x for x in r["nasceram"] if "agent status" in x], r, WIDGET)
    c.item("nada do Meta+C nem do KRunner fica de pé sem uso",
           not [x for x in r["de_pe"] if "terminal.py" in x or "krunner-claude" in x], r, "agent/krunner-claude")
    for modo, foto in (("ros", "modo-ros-aceso"), ("normal", "modo-ros-apagado")):
        r = c.dentro("indicador", modo=modo)
        c.captura(foto)
        c.numeros[f"indicador_{modo}_s"] = r["segundos"]
        c.item(f"o widget GROS mostra o modo {modo} em até 2 s", r["segundos"] is not None and r["segundos"] <= 2.0, r,
               "gros-desktop: widget org.gros.sistema")


def limpar(c: Caso) -> None:
    c.dentro("emergencia_limpar")
    if c.dentro("fatos")["parado"]:
        c.dentro("retomar")
    c.dentro("nivel", nivel=1)
    c.dentro("grupo", entrar=False)
    c.comando("systemctl --user stop gros-caso-acordado; rm -f /tmp/gros-caso/senha; true")


SECOES = {"registro": registro, "niveis": niveis, "instalar": instalar, "liberacao": liberacao, "sessao": sessao,
          "emergencia": emergencia, "canais": canais, "painel": painel}


def main() -> int:
    a = opcoes_do_caso(__doc__, SECOES, ("portao", "registro", "emergencia"))
    return Caso("agente", f"Agente do GROS em VM ({USUARIO})", a).rodar(SECOES, limpar)


if __name__ == "__main__":
    sys.exit(main())
