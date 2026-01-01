"""gros repos — repositórios apt de fornecedor (ROS, Anthropic, Mozilla, Microsoft). ADR 0007.

    gros repos                 o mesmo que "gros repos estado"
    gros repos estado          cada repositório: ligado, fora (e por quê), chave conferida
    gros repos verificar       confere a impressão digital e a validade de cada chave
    gros repos sincronizar     liga/desliga os repositórios de novo (pede sudo)

Quem faz o trabalho é /usr/lib/gros/repos/fontes, do pacote gros-repos. O gros doctor também passa por ele: uma
fonte igual acrescentada à mão depois do gros-repos faz o apt parar, e nenhum gatilho roda nesse caso.
"""
import os
import subprocess
import sys

# o que roda como root é sempre o do pacote, com o Python do sistema: GROS_FONTES, GROS_LIB e o interpretador vêm
# de quem chama e virariam "rode isto como root" (o portão classifica o sincronizar como sistema)
FONTES_DO_PACOTE = "/usr/lib/gros/repos/fontes"
PYTHON_DO_SISTEMA = "/usr/bin/python3"


def registrar(sub, gros):
    p = sub.add_parser("repos", help="repositórios de fornecedor (ROS, Claude, Firefox, VS Code)")
    p.add_argument("acao", nargs="?", default="estado", choices=["estado", "verificar", "sincronizar"])

    def rodar(a):
        if a.acao == "sincronizar":
            fontes, py = FONTES_DO_PACOTE, PYTHON_DO_SISTEMA
        else:
            fontes, py = os.environ.get("GROS_FONTES", os.path.join(gros.LIB, "repos", "fontes")), sys.executable
        if not os.path.exists(fontes):
            gros.erro("o pacote gros-repos não está instalado (sudo apt install gros-repos)")
        cmd = [py, fontes, a.acao]
        if a.acao == "sincronizar":
            cmd = gros.root(cmd)
        sys.exit(subprocess.run(cmd).returncode)

    def checagem_repos():
        # sempre o do pacote: o doctor é leitura para o portão, e um GROS_FONTES faria dele "rode este arquivo"
        if not os.path.exists(FONTES_DO_PACOTE):
            return                                     # sem gros-repos não há o que conferir
        r = subprocess.run([PYTHON_DO_SISTEMA, "-I", FONTES_DO_PACOTE, "problemas"],
                           capture_output=True, text=True, timeout=20)
        if r.returncode:
            raise RuntimeError((r.stderr.strip().splitlines() or ["fontes problemas saiu com erro"])[-1])
        for linha in r.stdout.splitlines():
            nivel, _, texto = linha.partition("\t")
            yield (nivel, "repositórios", texto)
        if not r.stdout.strip():
            yield ("ok", "repositórios", "fornecedores conferidos (gros repos mostra um a um)")

    if not hasattr(gros, "CHECAGENS_EXTRAS"):
        gros.CHECAGENS_EXTRAS = []
    gros.CHECAGENS_EXTRAS.append(checagem_repos)
    p.set_defaults(f=rodar)
    return ["repos"]
