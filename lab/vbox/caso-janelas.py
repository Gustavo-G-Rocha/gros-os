#!/usr/bin/env python3
"""RViz, Gazebo e rqt em XWayland, Wayland nativo e sessão X11, abertos de cada jeito que uma pessoa abre.
É o spike (a) da Fase 0 (plano 3.3): o resultado fecha o ADR 0010.

    python lab/vbox/caso-janelas.py --vm NOME --saida PASTA [--so xwayland,wayland,x11] [--programas rviz,gazebo,rqt]

Cada célula: a janela abre, desenha, redimensiona e (menos o rqt) dá zoom pela roda do mouse. Grava matriz.md, com a tabela
e a conclusão prontas para o ADR 0010. Passa se o contorno do GROS (xwayland) e a reserva (x11) estão bons; o Wayland
nativo é medição: falha dele vira linha na tabela, não reprova. Contrato e opções: desktop_comum.py.
"""
from __future__ import annotations

import sys
import time

from desktop_comum import USUARIO_TELA, Caso, Imagem, argumentos, executar

PLATAFORMAS = {         # nome -> (sessão do SDDM, [qt] plataforma no ros.conf, plugin Qt que a janela tem de usar)
    "xwayland": ("plasma.desktop", "", "xcb"),            # vazio no ros.conf do usuário = o padrão do GROS
    "wayland": ("plasma.desktop", "wayland", "wayland"),
    "x11": ("plasmax11.desktop", "", "xcb"),
}
PROGRAMAS = {           # nome -> (expressão da janela, tem zoom?, espera para abrir em s)
    "rviz": (r"rviz", True, 120),
    "gazebo": (r"gz[ -]sim|gazebo", True, 240),
    "rqt": (r"\brqt", False, 120),
}
# programa -> jeito -> o que se faz. "app:" é o atalho do menu; o resto é digitado no Konsole do perfil GROS ROS.
JEITOS = {
    "rviz": {"menu": "app:gros-rviz2", "terminal": "rviz2", "launch": "ros2 launch /var/tmp/k38/rviz.launch.py",
             "sim": "gros sim tb3 --gui"},
    "gazebo": {"menu": "app:gros-gazebo", "terminal": "gz sim empty.sdf",
               "launch": "ros2 launch ros_gz_sim gz_sim.launch.py gz_args:=empty.sdf", "sim": "gros sim tb3 --level 3"},
    "rqt": {"menu": "app:gros-rqt", "terminal": "rqt", "launch": "ros2 launch /var/tmp/k38/rqt.launch.py"},
}
PASSOS = ("abre", "plataforma", "desenha", "redimensiona", "zoom")
MIN_CORES, MIN_CORES_CENA = 16, 3
MIN_ZOOM = 0.005               # fração da cena que a roda tem de mudar, além do que já muda sozinha
DESENHAR_S = 15
REDIMENSIONAR_S = 30


def abrir(c: Caso, receita: str) -> None:
    if receita.startswith("app:"):
        c.desktop("comando", USUARIO_TELA, "abrir:menu", "kstart", "--application", receita[4:])
        return
    c.desktop("comando", USUARIO_TELA, "abrir:terminal", "konsole", "--profile", "GROS-ROS.profile")
    k = c.achar_janela(r"konsole", 60)
    if not k:
        raise RuntimeError("o Konsole não abriu")
    time.sleep(8)                                 # o perfil carrega o ambiente do ROS
    c.desktop("janela", USUARIO_TELA, k["id"], "ativar")
    time.sleep(1)
    c.digitar(receita)
    c.tecla("enter")


def retangulo(j: dict) -> tuple[int, int, int, int]:
    return j["x"], j["y"], j["l"], j["a"]


def centro(j: dict) -> tuple[int, int, int, int]:
    """Meio da janela: a cena 3D, longe dos painéis e das barras."""
    return j["x"] + int(j["l"] * 0.42), j["y"] + int(j["a"] * 0.35), int(j["l"] * 0.25), int(j["a"] * 0.3)


def celula(c: Caso, plataforma: str, programa: str, jeito: str) -> dict:
    """{passo: True, False ou None (não se aplica), "nota": texto}"""
    regex, tem_zoom, espera = PROGRAMAS[programa]
    plugin = PLATAFORMAS[plataforma][2]
    r = dict.fromkeys(PASSOS)
    r["nota"] = ""
    rotulo = f"{plataforma}-{programa}-{jeito}"
    c.desktop("matar", USUARIO_TELA, "ros", "janelas")
    t0 = time.time()
    abrir(c, JEITOS[programa][jeito])
    j = c.achar_janela(regex, espera)
    r["abre"] = bool(j)
    if not j:
        c.captura(rotulo + "-nao-abriu")
        r["nota"] = "a janela não apareceu em %d s" % espera
        return r
    r["segundos"] = round(time.time() - t0)
    r["plataforma"] = j["plataforma"] == plugin
    r["nota"] = f"plugin {j['plataforma'] or '?'}"
    time.sleep(DESENHAR_S)

    def ajustar(l, a):
        c.desktop("janela", USUARIO_TELA, j["id"], "geometria", 80, 40, l, a)
        c.desktop("janela", USUARIO_TELA, j["id"], "ativar")

        # quem redesenha é o programa: com a máquina cheia, o tamanho novo demora a valer
        def agora():
            return next((x for x in c.janelas() if x["id"] == j["id"]), None)
        c.ate(lambda: (lambda x: x is None or abs(x["l"] - l) < 40)(agora()), REDIMENSIONAR_S, 2)
        time.sleep(4)
        return agora()

    def desenhou(foto, jan):
        return foto.cores(retangulo(jan)) >= MIN_CORES and (not tem_zoom or foto.cores(centro(jan)) >= MIN_CORES_CENA)
    pequena = ajustar(900, 600)
    foto = Imagem(c.captura(rotulo))
    r["desenha"] = bool(pequena) and desenhou(foto, pequena)
    grande = ajustar(1120, 690)
    foto = Imagem(c.captura(rotulo + "-maior"))
    r["redimensiona"] = bool(pequena and grande) and grande["l"] - pequena["l"] > 150 and desenhou(foto, grande)
    if not grande:
        r["nota"] += "; a janela fechou sozinha"
        return r
    if tem_zoom and (programa, jeito) == ("gazebo", "menu"):
        r["nota"] += "; o menu abre a tela de escolha de mundo, sem cena para dar zoom"
    elif tem_zoom:
        cena = centro(grande)
        x, y = cena[0] + cena[2] // 2, cena[1] + cena[3] // 2
        parada = foto.mudou(Imagem(c.captura(rotulo + "-parada")), cena)
        c.desktop("mouse", "roda", x, y, *c.tela, 5)
        time.sleep(3)
        depois = Imagem(c.captura(rotulo + "-zoom"))
        mudou = foto.mudou(depois, cena)
        r["zoom"] = mudou > max(MIN_ZOOM, 3 * parada)
        r["nota"] += f"; a roda mudou {mudou:.1%} da cena (parada: {parada:.1%})"
    return r


def boa(r: dict) -> bool:
    return all(r[p] is not False for p in PASSOS) and bool(r["abre"])


def concluir(matriz: dict[str, dict[str, dict]]) -> str:
    """A resposta do spike a partir de {plataforma: {"programa/jeito": célula}}."""
    faltam = [p for p in PLATAFORMAS if not matriz.get(p)]
    if faltam:
        return f"Sem conclusão: não foi medido {', '.join(faltam)}."
    bons = {p: all(boa(r) for r in cel.values()) for p, cel in matriz.items()}
    ruins = {p: [k for k, r in cel.items() if not boa(r)] for p, cel in matriz.items()}
    if bons["xwayland"]:
        t = "Manter o XWayland (QT_QPA_PLATFORM=xcb) como padrão: abre, desenha, redimensiona e dá zoom em todos os casos."
        t += (" O Wayland nativo também passou em tudo: dá para tirar o contorno quando o Gustavo quiser." if bons["wayland"]
              else f" O Wayland nativo falhou em: {', '.join(ruins['wayland'])}.")
    elif bons["wayland"]:
        t = ("Trocar o padrão para Wayland nativo ([qt] plataforma = wayland): ele passou em tudo e o XWayland falhou em: "
             + ", ".join(ruins["xwayland"]) + ".")
    elif bons["x11"]:
        t = ("Nenhum caminho passou inteiro no Wayland (XWayland falhou em: " + ", ".join(ruins["xwayland"]) + "; nativo em: "
             + ", ".join(ruins["wayland"]) + "). Simulação com janela só na sessão Plasma X11, a reserva do plano 3.3.")
    else:
        return "Nenhum caminho passou inteiro. Falhas: " + "; ".join(f"{p}: {', '.join(x)}" for p, x in ruins.items()) + "."
    return t + (" A sessão X11 serve de reserva." if bons["x11"] else f" A reserva X11 falhou em: {', '.join(ruins['x11'])}.")


def tabela(matriz: dict[str, dict[str, dict]]) -> str:
    sinal = {True: "sim", False: "**NÃO**", None: "—"}
    linhas = ["| Plataforma | Programa e jeito | " + " | ".join(PASSOS) + " | s | Nota |", "|" + "---|" * (len(PASSOS) + 4)]
    for p, cel in matriz.items():
        for k, r in cel.items():
            linhas.append(f"| {p} | {k} | " + " | ".join(sinal[r[x]] for x in PASSOS) + f" | {r.get('segundos', '')} | {r['nota']} |")
    return "\n".join(linhas)


def corpo(c: Caso) -> None:
    c.usuario_novo()
    c.desktop("preparar-arquivos", USUARIO_TELA)           # os .launch.py; o corpus não faz falta aqui
    programas = [p.strip() for p in c.a.programas.split(",")]
    matriz: dict[str, dict[str, dict]] = {}
    for plataforma, (sessao, qt, _) in PLATAFORMAS.items():
        if not c.quer(plataforma):
            continue
        with c.bloco(plataforma):
            c.desktop("plataforma-qt", USUARIO_TELA, qt)
            c.entrar_na_tela(sessao)
            for programa in programas:
                for jeito in JEITOS[programa]:
                    try:
                        r = celula(c, plataforma, programa, jeito)
                    except RuntimeError as e:
                        r = {**dict.fromkeys(PASSOS), "abre": False, "nota": str(e)[:300].replace("\n", " ")}
                    matriz.setdefault(plataforma, {})[f"{programa}/{jeito}"] = r
                    c.item(f"{plataforma}: {programa} pelo {jeito}", boa(r), r, "gros-desktop: wrappers e [qt] (ADR 0010)"
                           if plataforma != "wayland" else "ROS/Gazebo no Wayland nativo", obrigatorio=plataforma != "wayland")
    c.desktop("matar", USUARIO_TELA, "ros", "janelas")
    conclusao = concluir(matriz) if set(programas) == set(PROGRAMAS) else "Sem conclusão: rodada parcial."
    c.numeros["matriz"], c.numeros["conclusao"] = matriz, conclusao
    (c.pasta / "matriz.md").write_text(f"# RViz, Gazebo e rqt por plataforma\n\nISO: {c.iso} · {c.inicio}\n\n{tabela(matriz)}\n\n"
                                       f"**Conclusão:** {conclusao}\n", encoding="utf-8")
    c.marco(conclusao)


if __name__ == "__main__":
    ap = argumentos(__doc__, tuple(PLATAFORMAS))
    ap.add_argument("--programas", default=",".join(PROGRAMAS), help="só estes programas (padrão: todos)")
    sys.exit(executar("janelas", "Caso de VM: RViz, Gazebo e rqt no Wayland e no X11", ap.parse_args(), corpo))
