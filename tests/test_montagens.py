"""Todo script que leva o /dev da máquina para dentro de um chroot isola essa montagem.

Sem isso, o devpts que o teste monta lá dentro aparece por cima do /dev/pts de fora e ninguém mais abre terminal
(tmux, openpty) até reiniciar a máquina. Aconteceu na forja em 22/12/2026.
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
LEVA = re.compile(r"mount\s+(?:--r?bind|-o\s+r?bind)\s+/dev\s+([^\s;}]+)")


def soltos(texto):
    """Linhas que montam /dev sem um --make-(r)private ou --make-(r)slave do mesmo destino até duas linhas depois."""
    linhas = texto.splitlines()
    for i, linha in enumerate(linhas):
        for m in LEVA.finditer(linha.split("#", 1)[0] if linha.lstrip().startswith("#") else linha):
            depois = "\n".join([linha[m.end():], *linhas[i + 1:i + 3]])
            if not re.search(r"mount\s+--make-r?(?:private|slave)\s+" + re.escape(m.group(1)), depois):
                yield i + 1


def test_dev_da_maquina_entra_isolado_no_chroot():
    ruins = []
    for p in [*RAIZ.rglob("*.sh"), RAIZ / "Makefile", *RAIZ.glob("mk/*.mk")]:
        if not {"build", ".git"} & set(p.relative_to(RAIZ).parts):
            ruins += [f"{p.relative_to(RAIZ).as_posix()}:{n}" for n in soltos(p.read_text(encoding="utf-8", errors="replace"))]
    assert not ruins, "falta 'mount --make-rprivate <destino>' logo depois de montar o /dev em: " + ", ".join(ruins)


def test_a_conferencia_pega_o_que_vaza():
    assert list(soltos('mount --bind /dev "$T/dev"\nmount -t devpts devpts "$T/dev/pts"\n')) == [1]
    assert list(soltos('mount --bind /dev "$T/dev"; mount --make-rprivate "$X/dev"\n')) == [1]
    assert not list(soltos('mount --bind /dev "$T/dev"\nmount --make-rslave "$T/dev"\n'))
    assert not list(soltos('mountpoint -q "$R/dev" || { mount --bind /dev "$R/dev"; mount --make-rprivate "$R/dev"; }\n'))
