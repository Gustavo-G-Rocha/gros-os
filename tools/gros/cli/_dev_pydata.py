"""gros dev pydata preparar|status: ambiente Python de dados em /opt/gros/pydata, com kernel do Jupyter (ADR 0041).

Quem faz o trabalho é /usr/lib/gros/pydata/ambiente, do pacote gros-pydata; aqui se instala o pacote quando falta (Lite).
"""
import os
import sys

gros = None


def cmd(a):
    ambiente = os.path.join(gros.LIB, "pydata", "ambiente")
    if not os.path.exists(ambiente):
        if a.acao == "status":
            print("não instalado: rode 'gros dev pydata preparar'")
            sys.exit(1)
        # a ISO sai sem as listas do apt: sem elas, o apt não acha pacote nenhum
        if not gros.saida(["apt-cache", "show", "gros-pydata"]):
            gros.rodar(gros.root(["apt-get", "update"]))
        if gros.rodar(gros.root(["apt-get", "install", "-y", "gros-pydata"])).returncode:
            gros.erro("não deu para instalar o gros-pydata, que vem do repositório APT do GROS (mensagem do apt acima).")
    sys.exit(gros.rodar([ambiente, a.acao] if a.acao == "status" else gros.root([ambiente, a.acao])).returncode)


def registrar(sub, principal):
    global gros
    gros = principal
    p = sub.add_parser("pydata", help="ambiente Python de dados e o kernel do Jupyter")
    p.add_argument("acao", choices=["preparar", "status"])
    p.set_defaults(f=cmd)
    return ["pydata"]
