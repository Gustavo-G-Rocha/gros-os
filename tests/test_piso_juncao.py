"""Contratos entre o piso fixo (agent/classificar.py) e as peças que os pacotes de trabalho juntaram.

Cada teste pega um defeito que só aparecia com as partes juntas (revisão de integração de 23/11/2026): o portão
precisa saber o que cada comando do gros grava e o que sobe para root por dentro, e o piso precisa cobrir os
arquivos que os pacotes instalam nas áreas de boot e de fontes do apt. Os casos de comando ficam em
tests/perigosos.txt; aqui fica o que depende de olhar a outra parte (o argparse do gros, a árvore dos pacotes).
"""
import argparse
import importlib.util
import re
import shlex
import sys
import types
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
CLI = RAIZ / "tools" / "gros" / "cli"
sys.path.insert(0, str(RAIZ / "agent"))
import classificar as C  # noqa: E402


def carregar(nome, caminho):
    if caminho.suffix == ".py":
        spec = importlib.util.spec_from_file_location(nome, caminho)
    else:
        spec = importlib.util.spec_from_loader(nome, SourceFileLoader(nome, str(caminho)))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nome] = mod
    spec.loader.exec_module(mod)
    return mod


gros = carregar("gros_principal_piso", RAIZ / "tools" / "gros" / "gros")
MODULOS = {arq.stem: carregar(f"gros_cli_piso_{arq.stem}", arq)
           for arq in sorted(CLI.glob("*.py")) if not arq.name.startswith("_")}


def classe(cmd):
    return C.classificar("Bash", cmd, C.Ctx())[0]


def subcomandos():
    """{nome: parser} de cada subcomando que os módulos de tools/gros/cli registram."""
    ap = argparse.ArgumentParser(prog="gros")
    sub = ap.add_subparsers(dest="cmd")
    for mod in MODULOS.values():
        mod.registrar(sub, gros)
    return dict(sub.choices)


RE_ARQUIVO = re.compile(r"ARQ|CAMINHO|PASTA|DIR|FILE|PATH|DESTINO", re.I)
RE_DEST_ARQUIVO = re.compile(r"saida|arquivo|caminho|destino|pasta|dir$|file|path|output|params|comparar|atual")


def opcoes_de_arquivo(parser):
    """Opções que recebem caminho, também nos subcomandos aninhados (gros mode ros …)."""
    out = set()
    for ac in parser._actions:
        if isinstance(ac, argparse._SubParsersAction):
            for p in ac.choices.values():
                out |= opcoes_de_arquivo(p)
        elif ac.option_strings and ac.nargs != 0 and (RE_ARQUIVO.search(str(ac.metavar or "")) or RE_DEST_ARQUIVO.search(ac.dest)):
            out.add(max(ac.option_strings, key=len))
    return out


# ------------------------------------------------------------------ gros bench --saida (bloqueante da junção)

def test_toda_opcao_de_arquivo_do_gros_esta_no_contrato_do_portao():
    """Subcomando novo com opção que recebe caminho precisa dizer ao portão se ela grava ou só lê."""
    vistos = subcomandos()
    for nome, parser in vistos.items():
        assert opcoes_de_arquivo(parser) == set(C.GROS_ARQUIVOS.get(nome, {})), \
            f"gros {nome}: declare em GROS_ARQUIVOS (agent/classificar.py) se cada opção grava ou só lê"
    assert set(C.GROS_ARQUIVOS) <= set(vistos), "GROS_ARQUIVOS cita subcomando que não existe mais"


ALVOS = ["/etc/claude-code/managed-settings.d/10-gros-base.json", "/home/usuario/.local/state/gros/agent/mudancas.jsonl",
         "/var/lib/gros/agent/registro/1000.jsonl", "/home/usuario/.claude/settings.json", "/boot/grub/grub.cfg",
         "/etc/fstab", "/etc/gros/agent.level"]


@pytest.mark.parametrize("alvo", ALVOS)
def test_toda_grafia_que_o_argparse_aceita_herda_a_classe_do_destino(alvo):
    esperado = C.classe_escrita(alvo, C.Ctx())[0]
    assert C.PESO[esperado] >= C.PESO["piso"]
    aceitas = 0
    for nome, parser in subcomandos().items():
        for opcao, modo in C.GROS_ARQUIVOS.get(nome, {}).items():
            if modo != "grava":
                continue
            grafias = [[opcao[:k], alvo] for k in range(3, len(opcao) + 1)] + [[f"{opcao[:k]}={alvo}"] for k in range(3, len(opcao) + 1)]
            for argv in grafias:
                try:
                    ns = parser.parse_args(argv)
                except SystemExit:
                    ns = None
                if ns is not None and alvo in vars(ns).values():
                    aceitas += 1
                # aceita ou não pelo argparse, o portão trata a grafia como a opção que grava
                for pre in ("", "sudo "):
                    cmd = f"{pre}gros {nome} {shlex.join(argv)}"
                    assert classe(cmd) == esperado, cmd
    assert aceitas >= 2, "nenhuma opção que grava foi exercitada (o contrato ficou vazio?)"


def test_bench_nao_aceita_abreviacao_da_saida():
    parser = subcomandos()["bench"]
    for argv in (["--s", "x.json"], ["--sai=x.json"], ["--said", "x.json"]):
        with pytest.raises(SystemExit) as e:
            parser.parse_args(argv)
        assert e.value.code == 2
    assert parser.parse_args(["--saida", "x.json"]).saida == "x.json"
    assert parser.parse_args(["--saida=x.json"]).saida == "x.json"


def test_bench_como_root_nao_grava_nada(tmp_path, monkeypatch, capsys):
    bench = MODULOS["bench"]
    L = bench.lib()

    class SimFalso:
        @staticmethod
        def montar_plano(a, g):
            return {"avisos": []}

        @staticmethod
        def resumo(plano):
            return "plano falso"

    monkeypatch.setattr(bench, "_sim", lambda: SimFalso)
    monkeypatch.setattr(L, "pasta_execucao", lambda *a: pytest.fail("o bench criou pasta rodando como root"))
    monkeypatch.setattr(bench.os, "geteuid", lambda: 0)
    alvo = tmp_path / "10-gros-base.json"
    a = subcomandos()["bench"].parse_args(["--saida", str(alvo)])
    assert bench.executar(a, gros) == 2
    assert not alvo.exists()
    assert "sem sudo" in capsys.readouterr().err


def test_gros_como_root_nunca_e_leitura():
    for sub in ["doctor", "version", "bench", "bench --comparar a.json --atual b.json", "repos", "sim tb3", "hw gpu",
                "changes list", "snapshot list", "agent status"]:
        assert C.PESO[classe(f"sudo gros {sub}")] >= C.PESO["sistema"], sub
    assert classe("sudo gros agent stop") == "leitura"          # o botão de parar segue sempre livre


# ------------------------------------------------------------------ gros repos × portão (WP 02)

def rodar_repos(acao, monkeypatch, tmp_path):
    """Roda o 'gros repos <acao>' com um gros falso e devolve o comando que ele mandaria executar."""
    repos = MODULOS["repos"]
    rodados = []

    class GrosFalso:
        LIB = str(tmp_path / "lib-trocada")

        @staticmethod
        def root(cmd):
            return ["sudo"] + cmd

        @staticmethod
        def erro(msg, codigo=1):
            pytest.fail(msg)

    monkeypatch.setattr(repos.subprocess, "run", lambda cmd, **kw: rodados.append(cmd) or types.SimpleNamespace(returncode=0))
    ap = argparse.ArgumentParser(prog="gros")
    sub = ap.add_subparsers(dest="cmd")
    repos.registrar(sub, GrosFalso)
    a = ap.parse_args(["repos"] + ([acao] if acao else []))
    with pytest.raises(SystemExit):
        a.f(a)
    assert len(rodados) == 1
    return rodados[0], sub.choices["repos"]


@pytest.fixture
def fontes_falso(tmp_path, monkeypatch):
    do_pacote = tmp_path / "fontes-do-pacote"
    do_pacote.write_text("")
    trocado = tmp_path / "fontes-trocado.py"
    trocado.write_text("")
    monkeypatch.setattr(MODULOS["repos"], "FONTES_DO_PACOTE", str(do_pacote))
    monkeypatch.setenv("GROS_FONTES", str(trocado))
    monkeypatch.setenv("GROS_LIB", str(tmp_path / "lib-trocada"))
    return do_pacote, trocado


def test_gros_repos_o_que_sobe_para_root_nao_e_leitura_no_portao(fontes_falso, monkeypatch, tmp_path):
    """A ação do gros repos que roda sudo por dentro tem de ser 'sistema' no portão; a que só lê, leitura."""
    _, parser = rodar_repos(None, monkeypatch, tmp_path)
    acoes = next(ac.choices for ac in parser._actions if ac.dest == "acao")
    for acao in [None, *acoes]:
        cmd, _ = rodar_repos(acao, monkeypatch, tmp_path)
        cl = classe("gros repos" + (f" {acao}" if acao else ""))
        if cmd[0] == "sudo":
            assert C.PESO[cl] >= C.PESO["sistema"], (acao, cl)
        else:
            assert cl == "leitura", (acao, cl)


def test_gros_repos_sincronizar_so_sobe_o_fontes_do_pacote(fontes_falso, monkeypatch, tmp_path):
    """GROS_FONTES/GROS_LIB vêm de quem chama: com eles, o sincronizar rodaria qualquer script como root."""
    do_pacote, trocado = fontes_falso
    cmd, _ = rodar_repos("sincronizar", monkeypatch, tmp_path)
    assert cmd == ["sudo", "/usr/bin/python3", str(do_pacote), "sincronizar"]
    cmd, _ = rodar_repos("estado", monkeypatch, tmp_path)        # sem root, o caminho de teste continua valendo
    assert cmd[1:] == [str(trocado), "estado"]


# ------------------------------------------------------------------ arquivos dos pacotes × piso

# o que cada pacote instala numa área que o piso protege (fontes do apt, boot): escrever ali é piso
PISO_DOS_PACOTES = {
    "gros-repos": ["usr/share/gros/repos", "usr/lib/gros/repos", "usr/share/keyrings", "etc/apt"],
    # os snapshots do apt (80gros-snapper) e o "sem snap" (preferences.d)
    "gros-core": ["etc/apt"],
    "gros-desktop": ["etc/default/grub.d"],
    # o 12_gros só chama o grub-extras (WP 09); o gpu-escolher decide o driver no sysinit
    "gros-hw": ["etc/grub.d", "usr/lib/gros/hw"],
    "gros-hw-nvidia": ["usr/lib/gros/hw"],
    # o gancho de overlay que deixa iniciar um snapshot pelo GRUB, nos dois geradores de initramfs (WP 08)
    "gros-grub-btrfs": ["usr/lib/dracut", "usr/share/initramfs-tools"],
}


def arquivos_no_piso():
    for pacote, prefixos in sorted(PISO_DOS_PACOTES.items()):
        raiz = RAIZ / "packages" / pacote / "raiz"
        for prefixo in prefixos:
            achados = sorted(p for p in (raiz / prefixo).rglob("*") if p.is_file())
            assert achados, f"{pacote}: nada em {prefixo} (o pacote mudou? atualize PISO_DOS_PACOTES)"
            for p in achados:
                yield pacote, "/" + p.relative_to(raiz).as_posix()


@pytest.mark.parametrize("pacote,caminho", list(arquivos_no_piso()))
def test_arquivo_do_pacote_em_area_protegida_e_piso(pacote, caminho):
    for ferramenta in ("Write", "Edit"):
        assert C.classificar(ferramenta, caminho, C.Ctx())[0] == "piso", (pacote, ferramenta, caminho)
    for cmd in (f"sudo tee {caminho}", f"sudo rm {caminho}", f"sudo cp /tmp/x {caminho}"):
        assert classe(cmd) == "piso", (pacote, cmd)


# ------------------------------------------------------------------ fontes do apt ligadas por link × piso

# Os pacotes não põem a fonte direto em /etc/apt/sources.list.d: deixam o arquivo em /usr/share/gros/… e ligam um
# link (gros-repos pelo "fontes", gros-archive-keyring pelo postinst). O apt lê o ALVO do link, então todo caminho
# que esses scripts citam (alvo do link, chave do Signed-By, quem liga) tem de ser piso para escrever; senão
# "sudo sed -i '/Enabled: no/d' <alvo>" liga um repositório como "sistema" (achado 12 da junção; WP 13 repetiu).
RE_LIGA_FONTE = re.compile(r"sources\.list\.d|Signed-By:")
RE_CAMINHO_ABS = re.compile(r"(?:^|[^A-Za-z0-9_.:/])(/(?:usr|opt|var|srv|etc|home|lib)/[A-Za-z0-9_./*-]+)")
SCRIPTS_DO_DPKG = {"preinst", "postinst", "prerm", "postrm"}


def scripts_que_ligam_fontes():
    for pacote in sorted(p for p in (RAIZ / "packages").iterdir() if p.is_dir()):
        candidatos = [p for p in pacote.iterdir() if p.is_file() and (p.name in SCRIPTS_DO_DPKG or p.suffix == ".py")]
        candidatos += [p for p in (pacote / "raiz").rglob("*") if p.is_file()] if (pacote / "raiz").is_dir() else []
        for arq in candidatos:
            try:
                texto = arq.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if RE_LIGA_FONTE.search(texto):
                yield arq


def caminhos_citados(arq):
    linhas = arq.read_text(encoding="utf-8").splitlines()
    if linhas and linhas[0].startswith("#!"):
        linhas = linhas[1:]                      # o interpretador do script não é fonte do apt
    for m in RE_CAMINHO_ABS.finditer("\n".join(linhas)):
        p = m.group(1).split("*")[0].rstrip("./") or "/"
        if p.count("/") >= 2:
            yield p


def test_ha_pacote_que_liga_fonte_por_link():
    achados = {a.relative_to(RAIZ).as_posix() for a in scripts_que_ligam_fontes()}
    assert "packages/gros-repos/raiz/usr/lib/gros/repos/fontes" in achados
    assert "packages/gros-archive-keyring/postinst" in achados
    assert "packages/gros-archive-keyring/chave.py" in achados      # quem decide onde a fonte fica no pacote


@pytest.mark.parametrize("arq", list(scripts_que_ligam_fontes()), ids=lambda a: a.relative_to(RAIZ).as_posix())
def test_todo_caminho_de_quem_liga_fonte_do_apt_e_piso(arq):
    citados = sorted(set(caminhos_citados(arq)))
    assert citados, arq
    for p in citados:
        for alvo in (p, p + "/x.sources"):
            assert C.classe_escrita(alvo, C.Ctx())[0] == "piso", (arq.name, alvo)
        assert classe(f"sudo sed -i s/x/y/ {p}") == "piso", (arq.name, p)
