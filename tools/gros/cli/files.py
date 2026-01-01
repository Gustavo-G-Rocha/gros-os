"""gros files — tipos de arquivo do GROS (plano mestre 8.3, 8.4 e 11).

    gros files check                    # tipo detectado, aplicativo padrão e programa de cada arquivo do corpus
    gros files check --abrir 8          # também abre cada um: exige a janela com o nome dele (precisa do Plasma de pé)
    gros files check --grupo cad --edicao lite          # só um grupo da tabela 8.3, só o que a edição traz
    gros files programas --grupo gros-eng-cad           # abre cada programa que o metapacote põe no menu
    gros files check --relatorio X.md   # Markdown, X.md.json ao lado e as capturas em X.md.capturas/

É a evidência do item 6 do Portão de Instalação Real ("corpus de arquivos: 100% abre no programa padrão").
"""
import os


def registrar(sub, gros):
    p = sub.add_parser("files", help="confere os tipos de arquivo e os programas que os abrem")
    p.add_argument("acao", choices=["check", "programas"])
    p.add_argument("--abrir", type=float, metavar="SEGUNDOS",
                   help="abre cada arquivo no programa padrão e confere a janela, observando por este tempo")
    p.add_argument("--grupo", metavar="NOME", help="check: grupo do corpus (doc, img, cad...); programas: metapacote (gros-eng-cad)")
    p.add_argument("--edicao", choices=["lite", "full"], help="check: só os tipos cujo programa padrão vem desta edição")
    p.add_argument("--relatorio", metavar="ARQUIVO.md")

    def cmd(a):
        checar = os.path.join(gros.LIB, "mime", "checar-mime")
        if not os.path.exists(checar):
            gros.erro("o gros-mime não está instalado (sudo apt install gros-mime).")
        if a.acao == "programas" and (a.edicao or not a.grupo):
            gros.erro("use: gros files programas --grupo gros-eng-cad (sem --edicao)", 2)
        argv = [checar, "programas" if a.acao == "programas" else "sistema"]
        if a.abrir:
            argv += ["--abrir", f"{a.abrir:g}"]
        for opcao in ("grupo", "edicao", "relatorio"):
            if valor := getattr(a, opcao):
                argv.append(f"--{opcao}={valor}")
        os.execv(checar, argv)

    p.set_defaults(f=cmd)
    return ["files"]
