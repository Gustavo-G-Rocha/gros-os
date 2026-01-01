#!/usr/bin/env python3
"""O desktop do GROS numa VM instalada: Modo ROS, GROS Sim, troca dia/noite e menus do Dolphin (plano 6.6, 6.7, 7.2, 7.4, 8.3).

    python lab/vbox/caso-desktop.py --vm NOME --saida PASTA [--so modo,banco,reinicio,menus,dia-noite,gros-sim]

modo       Meta+R num usuário novo liga o Modo ROS (e não o Spectacle); aviso, efeitos, animação e energia vão e voltam
banco      PostgreSQL ocioso pede senha e para; com conexão aberta, fica
reinicio   desligada na marra no meio do Modo ROS, a máquina volta limpa no login seguinte
menus      botão direito no Dolphin em cada tipo do ROS: os itens certos, e cada ação chamada uma vez e com janela
dia-noite  às 12h e às 20h mudam cores, ícones, cursor, papel de parede e GTK, sem sair da sessão
gros-sim   sessão GROS Sim escolhida na tela de login: Konsole e RViz, senha dentro dela, fechar o Konsole volta ao login

O banco instala o PostgreSQL do Ubuntu se a VM não tiver (a Lite não traz). Contrato e opções: desktop_comum.py.
"""
from __future__ import annotations

import sys
import time

from desktop_comum import USUARIO_TELA, Caso, Imagem, argumentos, executar

BLOCOS = ("modo", "banco", "reinicio", "menus", "dia-noite", "gros-sim")
ESPERA_MODO_S = 60

# arquivo do corpus -> itens do GROS que o menu tem de mostrar; "ROS 2/..." mora no submenu. O que não está aqui não pode aparecer.
PERGUNTAR = "Perguntar ao Claude sobre isto"
MENUS = {
    "gravacao.mcap": {"ROS 2/Informações do bag": "bag-info", "ROS 2/Reproduzir": "bag-play", PERGUNTAR: "perguntar"},
    "robo.urdf": {"ROS 2/Visualizar robô": "robo", PERGUNTAR: "perguntar"},
    "mundo.sdf": {"ROS 2/Abrir mundo (sem física)": "mundo-sem-fisica", PERGUNTAR: "perguntar"},
    "mapa.pgm": {"ROS 2/Abrir como mapa no RViz": "mapa", PERGUNTAR: "perguntar"},
    "mapa.yaml": {"ROS 2/Abrir como mapa no RViz": "mapa", "ROS 2/Lançar no terminal ROS (parâmetros)": "terminal-ros",
                  PERGUNTAR: "perguntar"},
    "teste.launch.py": {"ROS 2/Lançar no terminal ROS": "lancar", PERGUNTAR: "perguntar"},
    "pasta-comum": {"Abrir Claude Code aqui": "claude-aqui", PERGUNTAR: "perguntar"},
    "notas.txt": {PERGUNTAR: "perguntar"},
}
DO_GROS = {i for itens in MENUS.values() for i in itens}

DIA = {"pacote": "org.gros.claro", "cores": "GrosLight", "icones": "breeze", "cursor": "breeze_cursors"}
NOITE = {"pacote": "org.gros.escuro", "cores": "GrosDark", "icones": "breeze-dark", "cursor": "Breeze_Light"}


def modo(c: Caso) -> dict:
    return c.desktop("modo", USUARIO_TELA)


def meta_r(c: Caso, alvo: str, tempo: float = ESPERA_MODO_S, *, senha: bool = False) -> tuple[dict, bool]:
    """Aperta Meta+R e espera o modo assentar: a nota gravada (ou apagada) e o aviso da troca. Responde a senha se pedirem."""
    antes = len(c.desktop("avisos")["avisos"])
    c.tecla("meta+r")
    pediu = c.responder_senha() if senha else False

    def pronto():
        m = modo(c)
        return m if m["marca"] == alvo and len(c.desktop("avisos")["avisos"]) > antes else None
    return c.ate(pronto, tempo, 3) or modo(c), pediu


def ligar_modo(c: Caso, **k) -> tuple[dict, bool]:
    if modo(c)["marca"] == "ros":
        c.desktop("comando", USUARIO_TELA, "sessao", "gros", "mode", "normal")
    return meta_r(c, "ros", **k)


def sessao_nova(c: Caso) -> None:
    c.usuario_novo()
    c.entrar_na_tela()
    c.desktop("vigiar-avisos", USUARIO_TELA)


# ---------------------------------------------------------------- blocos

def bloco_modo(c: Caso) -> None:
    sessao_nova(c)
    antes = modo(c)
    if "performance" not in antes["perfis"]:
        c.marco("a VM não oferece o perfil 'performance': liga o driver de teste do power-profiles-daemon")
        c.desktop("energia-falsa")
        antes = modo(c)
    ligado, _ = meta_r(c, "ros")
    c.captura("modo-ros-ligado")
    c.numeros["modo_antes"], c.numeros["modo_ligado"] = antes, ligado
    dono = "gros-desktop / gros mode (ADR 0010)"
    c.item("Meta+R liga o Modo ROS num usuário novo", ligado["marca"] == "ros", ligado, dono)
    c.item("Meta+R não abre o Spectacle", not ligado["spectacle"] and antes["gravar_regiao"] == "Meta+Shift+R",
           {"spectacle": ligado["spectacle"], "gravar_regiao": antes["gravar_regiao"]}, "gros-desktop: /etc/skel (ADR 0010, 5)")
    avisos = c.desktop("avisos")["avisos"]
    c.item("o aviso 'Modo ROS ligado' aparece", any(a[1] == "Modo ROS ligado" for a in avisos), avisos, dono)
    sumiram = sorted(set(antes["efeitos"] or []) - set(ligado["efeitos"] or []))
    c.item("os efeitos do KWin somem", bool(sumiram), {"sumiram": sumiram, "antes": antes["efeitos"]}, dono)
    c.item("a animação zera", ligado["animacao"] == "0" != antes["animacao"], [antes["animacao"], ligado["animacao"]], dono)
    tem_energia = "performance" in antes["perfis"]
    if tem_energia:
        c.item("a energia vai para desempenho", ligado["energia"] == "performance", [antes["energia"], ligado["energia"]], dono)
    else:
        c.nao_se_aplica("a energia vai para desempenho", "o power-profiles-daemon desta VM não oferece 'performance'")

    volta, _ = meta_r(c, "normal")
    c.captura("modo-ros-desligado")
    c.item("Meta+R de novo desliga e não deixa sobra", volta["marca"] == "normal" and not volta["nota"], volta, dono)
    c.item("efeitos e animação voltam iguais", (volta["efeitos"], volta["animacao"]) == (antes["efeitos"], antes["animacao"]),
           {"antes": [antes["efeitos"], antes["animacao"]], "depois": [volta["efeitos"], volta["animacao"]]}, dono)
    if tem_energia:
        c.item("a energia volta", volta["energia"] == antes["energia"], [antes["energia"], volta["energia"]], dono)
    avisos = c.desktop("avisos")["avisos"]
    c.item("o aviso 'Modo ROS desligado' aparece", any(a[1] == "Modo ROS desligado" for a in avisos), avisos, dono)


def bloco_banco(c: Caso) -> None:
    b = c.desktop("banco", "instalar", tempo=1900)
    if not b["ok"]:
        c.nao_se_aplica("Modo ROS com PostgreSQL", f"a VM não tem PostgreSQL e o apt não instalou: {b['erro'][-300:]}")
        return
    dono = "gros mode, ação servicos (ADR 0010)"
    sessao_nova(c)
    ligado, pediu = ligar_modo(c, tempo=200, senha=True)
    c.item("banco ocioso: pede a senha", pediu, ligado, dono)
    c.item("banco ocioso: para com a senha", not c.desktop("banco", "estado")["ativo"] and "servicos" in ligado["feito"], ligado, dono)
    # o polkit pode lembrar da senha por alguns minutos: na volta a janela é opcional
    volta, _ = meta_r(c, "normal", tempo=200, senha=True)
    c.item("desligar o modo religa o banco", c.desktop("banco", "estado")["ativo"] and not volta["nota"], volta, dono)

    ocupado = c.desktop("banco", "ocupar")
    if not ocupado["cliente"]:
        raise RuntimeError("o cliente de teste do PostgreSQL não ficou conectado")
    ligado, _ = ligar_modo(c)
    b = c.desktop("banco", "estado")
    c.item("banco em uso: o modo liga e o banco fica", ligado["marca"] == "ros" and b["ativo"] and b["cliente"]
           and "servicos" not in ligado["feito"], {"modo": ligado, "banco": b}, dono)
    meta_r(c, "normal")
    c.desktop("banco", "soltar")
    c.desktop("banco", "desligar")


def bloco_reinicio(c: Caso) -> None:
    sessao_nova(c)
    antes = modo(c)
    ligado, _ = ligar_modo(c)
    if ligado["marca"] != "ros":
        raise RuntimeError(f"o Modo ROS não ligou antes do reinício: {ligado}")
    c.sh("sync", 60)
    c.religar()                                 # como faltar energia: nada é desfeito na saída
    c.root("dmesg -n 1", 60)
    c.entrar_na_tela()
    volta = c.ate(lambda: (lambda m: m if not m["nota"] else None)(modo(c)), 90) or modo(c)
    dono = "gros-desktop: autostart gros-modo.desktop (ADR 0010)"
    c.item("depois do reinício o modo está normal e sem sobra", volta["marca"] == "normal" and not volta["nota"], volta, dono)
    c.item("depois do reinício efeitos, animação e energia são os de antes",
           all(volta[k] == antes[k] for k in ("efeitos", "animacao", "energia")), {"antes": antes, "depois": volta}, dono)


def achatar(itens: list[dict]) -> set[str]:
    """{'Item', 'Submenu/Item'}"""
    return {i["nome"] for i in itens if "itens" not in i} | {f"{i['nome']}/{s['nome']}" for i in itens for s in i.get("itens", [])}


def conferir_menu(vistos: set[str], esperados: set[str]) -> tuple[list[str], list[str]]:
    """(faltam, sobram), olhando só para os itens do GROS."""
    return sorted(esperados - vistos), sorted((vistos & DO_GROS) - esperados)


def abrir_dolphin(c: Caso, pasta: str) -> None:
    c.desktop("matar", USUARIO_TELA, "ros", "janelas")
    c.desktop("comando", USUARIO_TELA, "abrir:dolphin:QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1", "dolphin", "--new-window", pasta)
    j = c.achar_janela(r"dolphin", 60)
    if not j:
        raise RuntimeError("o Dolphin não abriu")
    c.desktop("janela", USUARIO_TELA, j["id"], "geometria", 60, 40, 1100, 680)
    c.desktop("janela", USUARIO_TELA, j["id"], "ativar")
    time.sleep(2)


def bloco_menus(c: Caso) -> None:
    c.usuario_novo()
    c.entrar_na_tela()
    prep = c.desktop("preparar-arquivos", USUARIO_TELA)
    if not prep["ok"]:
        raise RuntimeError(f"o corpus instalado não gerou os arquivos do ROS: {prep['erro']}")
    c.desktop("acessibilidade", USUARIO_TELA)
    if not c.desktop("registrar-acoes", "ligar")["ok"]:
        raise RuntimeError("não consegui pôr o anotador na frente do ajudante dos menus")
    try:
        for arquivo, esperados in MENUS.items():
            abrir_dolphin(c, prep["pasta"])
            m = c.desktop("menu", USUARIO_TELA, arquivo, tempo=300)
            c.captura(f"menu-{arquivo}")
            faltam, sobram = conferir_menu(achatar(m.get("itens", [])), set(esperados))
            c.item(f"menu de {arquivo}: itens certos", bool(m.get("itens")) and not faltam and not sobram,
                   {"faltam": faltam, "sobram": sobram, "erro": m.get("erro", ""), "vistos": m.get("itens", [])},
                   "gros-mime: servicemenus (ADR 0019; k27)")
            for item, acao in esperados.items():
                if item not in faltam:
                    rodar_acao(c, prep["pasta"], arquivo, item, acao)
    finally:
        c.desktop("registrar-acoes", "desligar")
        c.desktop("matar", USUARIO_TELA, "ros", "janelas")


def rodar_acao(c: Caso, pasta: str, arquivo: str, item: str, acao: str) -> None:
    abrir_dolphin(c, pasta)
    c.desktop("registrar-acoes", "ler")                    # zera
    antes = {j["id"] for j in c.janelas()}
    m = c.desktop("menu", USUARIO_TELA, arquivo, item, tempo=300)
    nova = c.ate(lambda: next((j for j in c.janelas() if j["id"] not in antes and j["normal"]), None), 120, 4)
    time.sleep(5)                                          # uma segunda chamada, se houver, já teria vindo
    chamadas = c.desktop("registrar-acoes", "ler")["chamadas"]
    c.captura(f"acao-{acao}-{arquivo}")
    certo = chamadas == [[acao, f"{pasta}/{arquivo}"]]
    abriu = bool(nova) and "kdialog" not in nova["classe"]        # kdialog é o ajudante dizendo que não deu
    c.item(f"{arquivo}: {item} roda uma vez e abre janela", bool(m.get("acionado")) and certo and abriu,
           {"chamadas": chamadas, "janela": nova and [nova["classe"], nova["titulo"]], "menu": m.get("erro", "")},
           "gros-mime: acao (ADR 0019; k27)")


def bloco_dia_noite(c: Caso) -> None:
    c.usuario_novo()
    c.desktop("relogio", "2026-12-22 11:50:00")
    dono = "gros-theme: tema global e AutomaticLookAndFeel (ADR 0008)"
    try:
        c.entrar_na_tela()
        fotos = {}
        for nome, hora, quer in (("dia", "12:00:00", DIA), ("noite", "20:00:00", NOITE)):
            c.desktop("relogio", f"2026-12-22 {hora}")
            t0 = time.time()
            chegou = c.ate(lambda: (lambda t: t if t["pacote"] == quer["pacote"] and t["cores"] == quer["cores"] else None)(
                c.desktop("tema", USUARIO_TELA)), 240, 10)
            c.numeros[f"troca_{nome}_s"] = round(time.time() - t0)
            time.sleep(15)                                 # o papel de parede troca com uma transição
            t = c.desktop("tema", USUARIO_TELA)
            foto = Imagem(c.captura(nome))
            t["luz_do_papel"] = round(foto.luz((40, 40, foto.l - 80, foto.a // 2)))
            fotos[nome] = t
            c.item(f"às {hora[:2]}h o tema vira {quer['pacote']}", bool(chegou), t, dono)
            for chave, rotulo in (("cores", "cores"), ("icones", "ícones"), ("cursor", "cursor")):
                c.item(f"às {hora[:2]}h: {rotulo}", t[chave] == quer[chave], {"quer": quer[chave], "tem": t[chave]}, dono)
        d, n = fotos["dia"], fotos["noite"]
        c.numeros["dia"], c.numeros["noite"] = d, n
        c.item("papel de parede claro de dia e escuro à noite", d["luz_do_papel"] > 140 and n["luz_do_papel"] < 90,
               [d["luz_do_papel"], n["luz_do_papel"]], dono)
        c.item("GTK muda junto (cores, ícones e preferência)", bool(d["gtk_fundo"]) and d["gtk_fundo"] != n["gtk_fundo"]
               and d["gtk3"]["icones"] != n["gtk3"]["icones"] and n["preferencia"] == "prefer-dark" != d["preferencia"],
               {"dia": [d["gtk_fundo"], d["gtk3"], d["preferencia"]], "noite": [n["gtk_fundo"], n["gtk3"], n["preferencia"]]},
               "kde-config-gtk-style e gros-theme (k16)")
        c.item("a sessão é a mesma o tempo todo", (d["plasmashell"], d["kwin_wayland"]) == (n["plasmashell"], n["kwin_wayland"])
               and bool(n["plasmashell"]), [d["plasmashell"], n["plasmashell"], d["kwin_wayland"], n["kwin_wayland"]], dono)
    finally:
        c.desktop("relogio", f"certo {int(time.time())}")


def bloco_gros_sim(c: Caso) -> None:
    dono = "gros-desktop: sessao-sim (ADR 0010, 4)"
    c.usuario_novo()
    banco = c.desktop("banco", "instalar", tempo=1900)["ok"]
    c.entrar_na_tela("gros-sim.desktop", assentar=False)
    pediu = c.responder_senha(180) if banco else False
    quem = c.ate(lambda: (lambda q: q if q["konsole"] else None)(c.quem()), 300) or c.quem()
    rviz = c.achar_janela(r"rviz", 180)
    konsole = c.achar_janela(r"konsole", 30)
    time.sleep(5)
    c.captura("gros-sim")
    ligado = modo(c)
    c.numeros["gros_sim"] = {"ram_vm_mb": c.numeros["ram_mb"], "quem": quem, "modo": ligado}
    c.item("GROS Sim escolhida na tela de login", quem["sessao_escolhida"] == "gros-sim.desktop" and bool(quem["kwin_wayland"])
           and not quem["plasmashell"], quem, dono)
    c.item("GROS Sim: Konsole e RViz abrem", bool(konsole and rviz), [konsole, rviz], dono)
    c.item("GROS Sim: Modo ROS ligado", ligado["marca"] == "ros", ligado, dono)
    if banco:
        c.item("GROS Sim: a janela de senha aparece e o banco para", pediu and not c.desktop("banco", "estado")["ativo"], ligado, dono)
    else:
        c.nao_se_aplica("GROS Sim: a janela de senha aparece e o banco para", "a VM não tem PostgreSQL nem rede para instalar")
    if c.numeros["ram_mb"] > 4300:
        c.nao_se_aplica("GROS Sim numa máquina de 4 GB", f"esta VM tem {c.numeros['ram_mb']} MB: rode de novo na de 4 GB")
    else:
        c.item("GROS Sim numa máquina de 4 GB", bool(konsole and rviz), c.sh("free -m; swapon --show", 60)[1], dono)
    if konsole:
        c.desktop("janela", USUARIO_TELA, konsole["id"], "ativar")
        time.sleep(1)
        c.digitar("exit")
        c.tecla("enter")
        if banco:                                          # religar o banco pode pedir a senha de novo
            c.responder_senha(20)
    fim = c.ate(lambda: (lambda q: q if q["greeter"] and not q["kwin_wayland"] else None)(c.quem()), 120)
    c.captura("depois-da-gros-sim")
    depois = modo(c)
    c.item("fechar o Konsole volta ao login", bool(fim), fim or c.quem(), dono)
    c.item("fechar o Konsole desfaz o Modo ROS", not depois["nota"] and depois["marca"] != "ros"
           and depois["marca_sistema"] != "ros", depois, dono)
    if banco:
        c.desktop("banco", "desligar")


def corpo(c: Caso) -> None:
    for nome, funcao in zip(BLOCOS, (bloco_modo, bloco_banco, bloco_reinicio, bloco_menus, bloco_dia_noite, bloco_gros_sim)):
        if c.quer(nome):
            with c.bloco(nome):
                funcao(c)


if __name__ == "__main__":
    sys.exit(executar("desktop", "Caso de VM: desktop", argumentos(__doc__, BLOCOS).parse_args(), corpo))
