#!/usr/bin/env python3
"""As cores do GROS nos aplicativos, numa sessão de verdade (ADR 0028).

    python lab/vbox/caso-temas.py --vm NOME --saida PASTA [--so abertos,ros]

abertos    Konsole, Kate, VS Code e Firefox abertos no escuro; `gros theme light` e depois `dark`: cada janela troca sem reabrir
ros        RViz pelo menu (cena e grade) e Gazebo (janela; o fundo da cena é o do mundo), abertos em cada tema

A cor é contada nos pontos da janela, contra o tema.json instalado na VM. Precisa da Full. Contrato e opções: desktop_comum.py.
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter

from desktop_comum import USUARIO_TELA, Caso, Imagem, argumentos, executar

BLOCOS = ("abertos", "ros")
DONO = "gros-theme e gros-desktop: temas dos aplicativos (ADR 0028)"
TEMA = "/usr/share/gros/tema/tema.json"
CODIGO = "/usr/lib/gros/cli/_tema_apps.py"           # um arquivo de código que todo GROS tem
MUNDO = "/var/tmp/k38/vazio.sdf"
JANELA = (60, 30, 1160, 700)
TROCAR_S = 60                                        # o Konsole espera o Plasma parar de gravar e relê terminal por terminal
FOLGA = 3                                            # por canal: a captura não muda a cor, mas a borda de um painel mistura

# nome -> (comando, expressão da janela, espera em s, {token: fração mínima da janela})
ABERTOS = {
    "konsole": (("konsole", "--profile", "GROS-ROS.profile"), r"^\S*konsole .*GROS-ROS", 60, {"fundo": 0.4}),
    # com -e, como os menus do Dolphin: o perfil da janela não tem nome no D-Bus
    "konsole-e": (("konsole", "--profile", "GROS-Claude.profile", "-e", "sleep", "7200"), r"^\S*konsole .*GROS-Claude", 60,
                  {"fundo": 0.4}),
    "kate": (("kate", "-n", CODIGO), r"^\S*kate\b", 90, {"fundo": 0.2}),
    # sem perguntar da carteira de senhas nem da confiança na pasta: as janelas cobririam o editor
    "vscode": (("code", "--new-window", "--password-store=basic", "--disable-workspace-trust", CODIGO), r"^code\b", 120,
               {"fundo": 0.2, "cartao": 0.05}),
    "firefox": (("firefox", "about:blank"), r"^\S*firefox", 120, {"cartao": 0.02, "secundaria": 0.02}),
}
ROS = {
    "rviz": (("abrir:menu", "kstart", "--application", "gros-rviz2"), r"rviz", 120, {"fundo": 0.1}),
    "gazebo": (("abrir:gazebo", "/usr/lib/gros/ros/bin/gz", "sim", MUNDO), r"gz[ -]sim|gazebo", 240, {"cartao": 0.02}),
}
OUTRO = {"escuro": "claro", "claro": "escuro"}


def cores_da_vm(c: Caso) -> dict:
    _, texto = c.sh(f"tr -d '\\n' < {TEMA}", 60)
    return json.loads(texto[texto.index("{"):texto.rindex("}") + 1])


def trocar(c: Caso, modo: str) -> None:
    r = c.desktop("comando", USUARIO_TELA, "sessao", "gros", "theme", {"escuro": "dark", "claro": "light"}[modo])
    if r["codigo"]:
        raise RuntimeError(f"gros theme não trocou para o {modo}: {r['saida']}")


def fracao(pontos: Counter, cor: str) -> float:
    alvo = tuple(int(cor[i:i + 2], 16) for i in (1, 3, 5))
    certos = sum(n for p, n in pontos.items() if all(abs(a - b) <= FOLGA for a, b in zip(p, alvo)))
    return round(certos / max(pontos.total(), 1), 3)


def medir(c: Caso, j: dict, rotulo: str, quer: dict, cores: dict, modo: str) -> dict:
    c.desktop("janela", USUARIO_TELA, j["id"], "ativar")
    time.sleep(2)
    foto = Imagem(c.captura(rotulo))
    agora = next((x for x in c.janelas() if x["id"] == j["id"]), None)
    if not agora:
        return {"passou": False, "nota": "a janela fechou"}
    pontos = Counter(foto.pontos((agora["x"], agora["y"], agora["l"], agora["a"])))
    tem = {t: fracao(pontos, cores[modo][t]) for t in quer}
    sobra = {t: fracao(pontos, cores[OUTRO[modo]][t]) for t in quer}
    return {"passou": all(tem[t] >= quer[t] for t in quer) and max(sobra.values()) < 0.02, "tem": tem, "do_outro_tema": sobra}


def abrir(c: Caso, nome: str, comando: tuple, regex: str, espera: int) -> dict | None:
    r = c.desktop("comando", USUARIO_TELA, *comando)
    j = c.achar_janela(regex, espera)
    if not c.item(f"{nome} abre", bool(j), r, DONO):
        return None
    time.sleep(15)                                   # primeira abertura: o Firefox instala o tema, o RViz monta a cena
    c.desktop("janela", USUARIO_TELA, j["id"], "geometria", *JANELA)
    time.sleep(3)
    return j


def bloco_abertos(c: Caso) -> None:
    cores = cores_da_vm(c)
    trocar(c, "escuro")
    janelas = {}
    for nome, (comando, regex, espera, _) in ABERTOS.items():
        if j := abrir(c, nome, (f"abrir:{nome}", *comando), regex, espera):
            janelas[nome] = j
    for passo, modo in (("aberto no escuro", "escuro"), ("trocou para o claro", "claro"), ("voltou para o escuro", "escuro")):
        if passo != "aberto no escuro":
            trocar(c, modo)
        t0 = time.time()
        faltam = dict(janelas)
        medidas = {}

        def todos():                                 # cada um no seu tempo: quem já trocou não é medido de novo
            for nome, j in list(faltam.items()):
                medidas[nome] = medir(c, j, f"{nome}-{passo.replace(' ', '-')}", ABERTOS[nome][3], cores, modo)
                if medidas[nome]["passou"]:
                    medidas[nome]["segundos"] = round(time.time() - t0)
                    del faltam[nome]
            return not faltam
        c.ate(todos, TROCAR_S, 5)
        c.numeros[passo] = medidas
        for nome, m in medidas.items():
            c.item(f"{nome}: {passo}", m["passou"], m, DONO)


def bloco_ros(c: Caso) -> None:
    cores = cores_da_vm(c)
    c.sh(f"""printf %s '<sdf version="1.9"><world name="k16"><light name="sol" type="directional"/></world></sdf>' > {MUNDO}""", 60)
    for modo in ("escuro", "claro"):
        trocar(c, modo)
        time.sleep(10)
        for nome, (comando, regex, espera, quer) in ROS.items():
            c.desktop("matar", USUARIO_TELA, "ros")
            if j := abrir(c, f"{nome} no {modo}", comando, regex, espera):
                m = medir(c, j, f"{nome}-{modo}", quer, cores, modo)
                c.numeros[f"{nome}_{modo}"] = m
                c.item(f"{nome} nas cores do {modo}", m["passou"], m, DONO)
    c.desktop("matar", USUARIO_TELA, "ros")


def corpo(c: Caso) -> None:
    c.usuario_novo()
    c.entrar_na_tela()
    for nome, bloco in (("abertos", bloco_abertos), ("ros", bloco_ros)):
        if c.quer(nome):
            with c.bloco(nome):
                bloco(c)


if __name__ == "__main__":
    sys.exit(executar("temas", "Caso de VM: as cores do GROS nos aplicativos", argumentos(__doc__, BLOCOS).parse_args(), corpo))
