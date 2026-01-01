"""O que as skills, os subagentes e a memória do sistema citam existe: ferramenta do gros-mcp, pacote e opção do apt. Nome
errado faz o Claude inventar um caminho. O subcomando do gros é conferido em test_mcp.py (test_comandos_gros_citados_existem).
Citar o que ainda não foi feito vale, se a frase disser "quando existir"."""
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "agent" / "mcp"), str(RAIZ / "agent")]

from classificar import MCP_GROS, Ctx, classificar  # noqa: E402
from gros_mcp import registro, servidor  # noqa: E402

ARQUIVOS = [*sorted((RAIZ / "agent" / "skills").glob("*/SKILL.md")), *sorted((RAIZ / "agent" / "agents").glob("*.md")),
            RAIZ / "agent" / "managed" / "CLAUDE.md"]
# o que se sabe errado e é de outro pacote: (arquivo, o que ele cita, quem conserta). Consertou, tire a linha.
EXCECOES: list[tuple[str, str, str]] = []
SEM_PACOTE = {"LD06": "ros-lyrical-ldlidar-stl-ros2", "LD19": "ros-lyrical-ldlidar-stl-ros2", "micro-ROS": "ros-lyrical-micro-ros-agent"}


def nome(p: Path) -> str:
    return p.parent.name if p.name == "SKILL.md" else p.stem


def erros_de(p: Path, texto: str) -> list[tuple[str, str]]:
    """[(o que foi citado, o que há de errado)] num texto. O frontmatter entra: é lá que o subagente lista as ferramentas."""
    servidor.carregar()
    catalogo = (RAIZ / "packages/metapacotes.ini").read_text(encoding="utf-8")
    pacotes = set(re.findall(r"[a-z0-9][a-z0-9+.-]+", catalogo)) | {d.name for d in (RAIZ / "packages").iterdir()} | {"gros-repos"}
    skills = {d.name for d in (RAIZ / "agent" / "skills").iterdir()}
    erros = []
    for bloco in re.split(r"\n(?=\s*(?:[-*]|\d+\.)\s|\s*\n)", texto):          # um item de lista ou um parágrafo
        plano = " ".join(bloco.split())
        ha_ressalva = re.search(r"existir", plano)
        for m in re.finditer(r"mcp__gros__([a-z_]+)(?!\*)\b|`(?!mcp__)([a-z]+_[a-z_]+)`", plano):
            t = m.group(1) or m.group(2)
            if t in MCP_GROS or m.group(1):
                if t not in registro.REGISTRO and not ha_ressalva:
                    erros.append((t, "a ferramenta não existe, e a frase não diz \"quando existir\""))
                if t in registro.REGISTRO and re.match(r"`?,? \(?quando existir", plano[m.end():]):
                    erros.append((t, "a ferramenta já existe: tire o \"quando existir\""))
        for t in re.findall(r"(?<![\w/-])((?:gros|ros-lyrical)-[a-z0-9-]*[a-z0-9])(?![\w/<*-]|\.(?:service|timer|conf|rules))", re.sub(r"\S*/\S*", " ", plano)):
            if t not in pacotes and t not in skills and t != "gros-os":        # gros-os é o repositório
                erros.append((t, "não há pacote com esse nome"))
        if re.search(r"não t[eê]m pacote", plano):
            erros += [(pac, f"diz que {quem} não tem pacote, e tem") for quem, pac in SEM_PACOTE.items() if quem in plano and pac in pacotes]
        if re.search(r"`gros bench` existir", plano):
            erros.append(("gros bench", "o subcomando já existe"))
        erros += [(c, "sem --with-new-pkgs o kernel novo nunca entra") for c in re.findall(r"`([^`]*apt(?:-get)?\b[^`]*\bupgrade\b[^`]*)`", plano)
                  if "--with-new-pkgs" not in c and "dist-upgrade" not in c and "full-upgrade" not in c]
    return erros


@pytest.mark.parametrize("p", ARQUIVOS, ids=nome)
def test_so_cita_o_que_existe(p):
    desculpado = {(a, c) for a, c, _ in EXCECOES}
    assert [e for e in erros_de(p, p.read_text(encoding="utf-8")) if (nome(p), e[0]) not in desculpado] == []


@pytest.fixture
def prometida(monkeypatch):
    """Ferramenta que o classificador já conhece e o gros-mcp ainda não tem. Inventada: as de verdade acabam existindo."""
    assert "coisa_do_futuro" not in registro.REGISTRO
    monkeypatch.setitem(MCP_GROS, "coisa_do_futuro", "leitura")


@pytest.mark.parametrize("texto,citado", [
    ("use `mcp__gros__coisa_do_futuro` agora", "coisa_do_futuro"), ("1. use `coisa_do_futuro`", "coisa_do_futuro"),
    ("`tela_capturar` (quando existir) mostra", "tela_capturar"),
    ("2. rode `mcp__gros__inventada`", "inventada"), ("use `pacote_atualizar` quando existir", "pacote_atualizar"),
    ("instale `ros-lyrical-nao-tem`", "ros-lyrical-nao-tem"), ("o menu vem do `gros-menu-novo`", "gros-menu-novo"),
    ("LD06 ainda não têm pacote", "ros-lyrical-ldlidar-stl-ros2"), ("rode `sudo apt-get -y upgrade`", "sudo apt-get -y upgrade")])
def test_o_conferidor_pega(prometida, texto, citado):
    assert citado in [c for c, _ in erros_de(Path("x.md"), texto)]


@pytest.mark.parametrize("texto", ["`coisa_do_futuro` (quando existir) mostra", "use `mcp__gros__config_ler`", "1. use `kde_config_ler`", "`gros-core` e `/gros-saude`",
                                   "o `ros-lyrical-rplidar-driver`", "`sudo apt-get -y upgrade --with-new-pkgs`"])
def test_o_conferidor_deixa_passar(prometida, texto):
    assert erros_de(Path("x.md"), texto) == []


def test_o_plano_b_da_atualizacao_passa_no_portao():
    texto = (RAIZ / "agent/skills/gros-atualizar/SKILL.md").read_text(encoding="utf-8")
    comando = re.search(r"`(sudo apt-get [^`]*upgrade[^`]*)`", texto).group(1)
    assert classificar("Bash", comando, Ctx(home="/home/dono", cwd="/home/dono"))[0] == "sistema"


def test_sysadmin_tem_as_ferramentas_de_mexer_no_sistema():
    texto = (RAIZ / "agent/agents/sysadmin.md").read_text(encoding="utf-8")
    for f in ("pacote_atualizar", "snapshot_diff", "snapshot_desfazer", "mudancas_mostrar", "config_ler", "config_escrever", "agente_pendencia", "sistema_modo",
              "rede_teste", "rede_configurar", "servico_criar", "agente_rotina", "repositorio_listar", "repositorio_propor", "arquivo_padrao"):
        assert f"mcp__gros__{f}" in texto, f
    assert "sistema_energia" not in texto              # desligar o PC é conversa com o dono, não de subagente
