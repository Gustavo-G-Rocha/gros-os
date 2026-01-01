"""O conferidor de abertura: checar-mime --abrir, os recortes por grupo, o modo programas e o caso de VM.

Aqui as janelas são de mentira (uma tela falsa conta o que o KWin contaria). Contra um KWin de verdade, com programas que
mostram erro, fecham sozinhos ou são de instância única: tests/abrir-chroot.sh.
"""
import argparse
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ / "mime"), str(RAIZ / "tools/gros/cli")]
import abrir as AB  # noqa: E402
import corpus  # noqa: E402


def carregar(nome, caminho):
    spec = importlib.util.spec_from_loader(nome, importlib.machinery.SourceFileLoader(nome, str(caminho)))
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


CM = carregar("checar_mime_abrir", RAIZ / "tools" / "checar-mime.py")
posix = pytest.mark.skipif(os.name == "nt", reason="usa grupos de processo do POSIX")


def j(ident, titulo, classe="editor", pid=0, filha=False, enfeite=False):
    return {"id": ident, "titulo": titulo, "classe": classe, "pid": pid, "filha": filha, "enfeite": enfeite}


# ---------------------------------------------------------------- o critério

@pytest.mark.parametrize("titulo, arquivo, achou", [
    ("notas.txt — Kate", "/c/notas.txt", "nome"),
    ("/tmp/c/notas.txt - VLC", "/c/notas.txt", "nome"),
    ("*placa — Editor de PCB", "/c/placa.kicad_pcb", "nome sem extensão"),
    ("[camadas] (importado)-1.0", "/c/camadas.psd", "nome sem extensão"),
    ("teste — FreeCAD", "/c/teste.launch.py", "nome sem extensão"),
    ("robo.rviz* - RViz", "/c/robo.urdf", ""),              # é a configuração do GROS, não o robô
    ("FreeCAD", "/c/peca.step", ""),
    ("Corretor — Editor", "/c/cor.mp4", ""),               # "cor" dentro de outra palavra não é o arquivo
    ("", "/c/notas.txt", ""),
])
def test_nome_do_arquivo_no_titulo(titulo, arquivo, achou):
    assert AB.nome_no_titulo(titulo, arquivo) == achou


@pytest.mark.parametrize("titulo, erro", [
    ("Erro — Okular", True), ("Error", True), ("Desculpe - Gwenview", True), ("Não foi possível abrir notas.txt", True),
    ("Could not open notas.txt", True), ("Load failed", True), ("notas.txt — Kate", False), ("Terror — Editor", False),
    ("Importação de texto - [notas.txt]", False),
])
def test_titulo_de_erro(titulo, erro):
    assert AB.titulo_de_erro(titulo, "/c/notas.txt") is erro
    assert not AB.titulo_de_erro("erros.txt — Kate", "/c/erros.txt")


def test_programa_de_pe_mostrando_erro_nao_passa():
    antes = [j("1", "Dolphin")]
    o = AB.olhar(antes, antes + [j("2", "Erro — Editor")], "/c/notas.txt")
    assert "diálogo de erro" in o.erro and o.janela is None
    # o erro por cima da janela certa também reprova, mesmo com o nome do arquivo no título dele
    o = AB.olhar(antes, antes + [j("2", "notas.txt — Editor"), j("3", "Erro ao abrir notas.txt", filha=True)], "/c/notas.txt")
    assert o.erro
    # o aviso do gros-mime é um kdialog com o título "GROS": não fala em erro, mas nunca é o programa
    assert AB.olhar([], [j("2", "GROS", "org.kde.kdialog")], "/c/gravacao.bag").erro


def test_janela_que_ja_existia_so_vale_se_passou_a_falar_do_arquivo():
    antes = [j("1", "outro.txt — Kate"), j("2", "notas.txt — Kate")]
    assert AB.olhar(antes, antes, "/c/notas.txt").janela is None
    agora = [j("1", "notas.txt — Kate"), antes[1]]
    assert AB.olhar(antes, agora, "/c/notas.txt").janela["id"] == "1"


def test_dialogo_desconhecido_painel_e_criterio_proprio():
    nada = AB.Regra()
    o = AB.olhar([], [j("1", "x.csv — Calc"), j("2", "Dica do dia", filha=True)], "/c/x.csv", nada)
    assert o.janela and o.dialogos == ["“Dica do dia” (editor)"]
    assert not AB.olhar([], [j("1", "x.csv — Calc"), j("2", "Dica do dia", filha=True)], "/c/x.csv", AB.Regra(dialogos="^Dica")).dialogos
    # o painel, a captura e as janelas de enfeite não contam para lado nenhum
    o = AB.olhar([], [j("1", "x.csv", "plasmashell"), j("2", "x.csv", enfeite=True)], "/c/x.csv", nada)
    assert not (o.janela or o.erro or o.dialogos or o.novas)
    regra = AB.Regra(titulo="^Elisa$", classe="elisa")
    assert AB.olhar([], [j("1", "Elisa", "org.kde.elisa")], "/c/tom.wav", regra).criterio == "critério próprio"
    assert AB.olhar([], [j("1", "Elisa", "outro")], "/c/tom.wav", regra).janela is None
    assert AB.olhar([], [j("1", "Elisa", "org.kde.elisa")], "/c/tom.wav", nada).janela is None


def test_caixa_do_gros_que_e_a_resposta_certa_nao_e_erro():
    """Um .jar pergunta antes de executar e um .sldprt explica o que pedir: é isso que tem de aparecer, e só com o nome do arquivo."""
    regra = AB.Regra(aviso="executar$", motivo="x")
    caixa = lambda titulo, classe="org.kde.kdialog": [j("1", titulo, classe, filha=True)]  # noqa: E731
    o = AB.olhar([], caixa("programa.jar — executar"), "/c/programa.jar", regra)
    assert o.criterio == "critério próprio" and not o.erro and not o.dialogos
    assert AB.olhar([], caixa("GROS"), "/c/programa.jar", regra).erro                          # "falta o programa java"
    assert AB.olhar([], caixa("outro.jar — executar"), "/c/programa.jar", regra).erro
    assert AB.olhar([], caixa("programa.jar — executar"), "/c/programa.jar").erro              # sem regra, segue sendo aviso
    # com título na regra, a caixa não basta: vale a janela que vem depois dela
    o = AB.olhar([], caixa("eagle.sch"), "/c/eagle.sch", AB.Regra(aviso="^eagle", titulo="Esquema", motivo="x"))
    assert o.janela is None and not o.erro


def test_lista_de_excecoes_tem_motivo_e_so_cita_programa_do_gros(tmp_path):
    regras = AB.ler_regras(RAIZ / "mime/abertura.ini")
    citados = CM.ler_aplicativos()
    for desktop, r in regras.items():
        assert desktop in citados, f"{desktop} não abre nenhum tipo no GROS"
        assert len(r.motivo) > 15
        assert r.titulo or r.dialogos or r.aviso or r.primeira or r.limite, desktop
        assert not r.aviso or desktop.startswith("gros-"), f"{desktop}: só as ações do GROS respondem com uma caixa do kdialog"
        # um critério que casa com qualquer coisa seria o "ficou de pé" de volta
        for frouxo in ("", "Untitled", "Erro — X", "LibreOffice 26.2 Document Recovery", "Untitled Project — QGIS"):
            assert not r.titulo or not re.search(r.titulo, frouxo, re.I), desktop
            assert not r.dialogos or not re.search(r.dialogos, frouxo, re.I), desktop
            assert not r.aviso or not re.search(r.aviso, frouxo, re.I), desktop
        assert not AB.RE_ERRO.search(f"{r.titulo} {r.dialogos} {r.aviso} {r.primeira}"), f"{desktop}: diálogo de erro não vira exceção"
    ruim = tmp_path / "a.ini"
    ruim.write_text("[a.desktop]\ntitulo = A\n", encoding="utf-8")
    with pytest.raises(ValueError, match="sem motivo"):
        AB.ler_regras(ruim)
    ruim.write_text("[a.desktop]\ntitlo = A\nmotivo = erro de digitação\n", encoding="utf-8")
    with pytest.raises(ValueError, match="desconhecido: titlo"):
        AB.ler_regras(ruim)


# ---------------------------------------------------------------- abrir, com processo de verdade e tela falsa

class TelaFalsa:
    """O que o KWin diria: `roteiro` é [(a partir de quantos segundos, janelas)]."""

    def __init__(self, *roteiro, base=()):
        self.roteiro, self.base, self.t0, self.fechadas, self.capturas = roteiro, list(base), None, set(), []
        self.pedidos, self.teima = [], 0            # teima: quantos pedidos de fechar a janela ignora

    def janelas(self, fechar=()):
        self.pedidos += list(fechar)
        self.fechadas |= {x for x in fechar if self.pedidos.count(x) > self.teima}
        if self.t0 is None:
            self.t0 = time.monotonic()
            return self.base
        passou = time.monotonic() - self.t0
        atuais = [js for t, js in self.roteiro if passou >= t]
        return self.base + [x for x in (atuais[-1] if atuais else []) if x["id"] not in self.fechadas]

    def capturar(self, destino):
        self.capturas.append(destino)
        AB.gravar(destino, b"\x89PNG")
        return ""


@posix
def test_abrir_aprova_janela_e_fecha_o_programa(tmp_path):
    tela = TelaFalsa((0.3, [j("9", "notas.txt — Editor")]))
    r = AB.abrir(["sh", "-c", "echo $$ > \"$0\"; exec sleep 60", str(tmp_path / "pid")], tela, "/c/notas.txt", segundos=1,
                 limite=8, captura=tmp_path / "t.png")
    assert r.passou and r.criterio == "nome" and r.captura == "t.png", r
    assert tela.fechadas == {"9"}
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


@posix
def test_abrir_instancia_unica_sai_com_zero_e_a_janela_e_de_outro():
    r = AB.abrir(["true"], TelaFalsa((1.0, [j("9", "notas.txt — Editor", pid=os.getpid())])), "/c/notas.txt", segundos=1, limite=8)
    assert r.passou and r.codigo == 0, r            # e o "outro" (este teste) continua vivo


@posix
@pytest.mark.parametrize("argv, roteiro, diz", [
    (["sleep", "60"], [(0.2, [j("9", "Erro — Editor")])], "diálogo de erro"),
    (["sleep", "60"], [], "nenhuma janela em 3 s"),
    (["true"], [], "saiu com 0"),
    (["sleep", "60"], [(0.2, [j("9", "Editor")])], "nenhuma janela com o nome do arquivo; abriram: “Editor”"),
    (["sleep", "60"], [(0.2, [j("9", "notas.txt")]), (1.0, [])], "sumiu sozinha"),
    (["sleep", "60"], [(0.2, [j("9", "notas.txt"), j("8", "Editor", filha=True)])], "diálogo sem explicação"),
    (["sh", "-c", "sleep 1; echo quebrou >&2; exit 3"], [(0.2, [j("9", "notas.txt")])], "saiu com 3"),
    (["sh", "-c", "kill -SEGV $$"], [], "sinal 11"),
    (["/caminho/que/nao/existe"], [], "não abriu"),
])
def test_abrir_reprova(argv, roteiro, diz):
    r = AB.abrir(argv, TelaFalsa(*roteiro), "/c/notas.txt", segundos=2, limite=3)
    assert not r.passou and diz in r.motivo, r
    if "quebrou" in str(argv):
        assert r.stderr == "quebrou"


@posix
def test_programa_que_escreve_muito_no_stderr_nao_trava():
    """Com o stderr num cano que ninguém lê, o programa pararia ao encher 64 KB."""
    r = AB.abrir(["sh", "-c", "head -c 300000 /dev/zero | tr '\\0' x >&2; exit 7"], TelaFalsa(), "/c/a.txt", segundos=1, limite=20)
    assert "saiu com 7" in r.motivo and len(r.stderr) == 4000


@posix
def test_criterio_proprio_pode_exigir_um_processo_descendente():
    """O terminal abre do mesmo jeito com e sem o ROS: o que prova é o shell que só nasce quando deu certo."""
    regra = AB.Regra(titulo="Konsole", processo="sleep 61", motivo="x")
    konsole = [j("9", "ros : bash — Konsole", "org.kde.konsole")]
    # setsid: no Konsole o shell fica noutra sessão, fora do grupo de processos de quem foi aberto
    argv = ["sh", "-c", "setsid sleep 61 & wait"]
    r = AB.abrir(argv, TelaFalsa((0.2, konsole)), "/c/gravacao.db3", regra, 1, 6)
    assert r.passou and r.criterio == "critério próprio", r
    r = AB.abrir(["sleep", "60"], TelaFalsa((0.2, konsole)), "/c/gravacao.db3", regra, 1, 3)
    assert not r.passou and "não há processo sleep 61" in r.motivo, r


@posix
def test_fecha_a_pergunta_da_primeira_vez_e_anota():
    regra = AB.Regra(primeira="LibreOffice!$", motivo="x")
    telas = [j("9", "x.odt — LibreOffice Writer"), j("8", "Welcome to LibreOffice!", filha=True)]
    r = AB.abrir(["sleep", "60"], TelaFalsa((0.2, telas)), "/c/x.odt", regra, 1, 6)
    assert r.passou and r.fechados == ["“Welcome to LibreOffice!” (editor)"], r
    r = AB.abrir(["sleep", "60"], TelaFalsa((0.2, telas)), "/c/x.odt", segundos=1, limite=3)
    assert not r.passou and "diálogo sem explicação" in r.motivo, r


@posix
def test_pede_para_fechar_de_novo_quando_a_janela_ignora():
    """O LibreOffice com um diálogo aberto ignora o pedido; morto, oferece recuperação a todos os arquivos seguintes."""
    tela = TelaFalsa((0.2, [j("9", "notas.txt")]))
    tela.teima = 1
    assert AB.abrir(["sleep", "60"], tela, "/c/notas.txt", segundos=1, limite=6).passou
    assert tela.pedidos.count("9") == 2 and tela.fechadas == {"9"}


def test_gravar_troca_o_link_em_vez_de_seguir(tmp_path):
    AB.gravar(tmp_path / "sub/x.md", "olá")
    assert (tmp_path / "sub/x.md").read_text(encoding="utf-8") == "olá"
    if os.name != "nt":
        alvo = tmp_path / "settings.json"
        alvo.write_text("intacto")
        (tmp_path / "r.md.json").symlink_to(alvo)
        CM.gravar_relatorio(str(tmp_path / "r.md"), "a", {"b": 1})
        assert alvo.read_text() == "intacto" and json.loads((tmp_path / "r.md.json").read_text()) == {"b": 1}


# ---------------------------------------------------------------- recortes

def rodar_sistema(monkeypatch, tmp_path, capsys, *args, aberturas=None):
    """O modo sistema com um xdg-mime que acerta tudo e nenhum programa de verdade."""
    por_nome = {a.arquivo: a.mime for a in corpus.AMOSTRAS}
    padroes = CM.ler_mimeapps(RAIZ / "packages/gros-desktop/raiz/etc/xdg/mimeapps.list")[0]["Default Applications"]

    def xdg(*a):
        if a[:2] == ("query", "filetype"):
            return next(m for n, m in por_nome.items() if a[2].replace("\\", "/").endswith(n))
        return padroes.get(a[2], [""])[0] if a[:2] == ("query", "default") else "falso"
    monkeypatch.setattr(CM, "xdg", xdg)
    monkeypatch.setattr(CM.shutil, "which", lambda x: "/usr/bin/" + x)
    monkeypatch.setattr(CM, "achar_desktop", lambda d: tmp_path / d)
    monkeypatch.setattr(CM, "ler_desktop", lambda p: {"Exec": "falso %f", "Name": "Falso", "Type": "Application"})
    monkeypatch.setattr(CM.os, "uname", lambda: argparse.Namespace(nodename="teste"), raising=False)
    monkeypatch.setattr(CM.AB, "Tela", lambda: TelaFalsa())
    if aberturas:
        monkeypatch.setattr(CM.AB, "abrir", aberturas)
    codigo = CM.main(["sistema", *args])
    return codigo, capsys.readouterr()


def abre_menos(*ruins):
    """AB.abrir de mentira: reprova estes arquivos."""
    def abrir(argv, tela, arquivo, regra, segundos, limite, captura):
        tela.capturar(captura) if captura else None
        if any(arquivo.replace("\\", "/").endswith(r) for r in ruins):
            return AB.Abertura(False, "diálogo de erro: “Erro” (x)", segundos=1, stderr="linha do stderr")
        return AB.Abertura(True, "janela “ok”", "ok", "nome", 1.5, captura=captura.name if captura else "")
    return abrir


def test_grupo_recorta_e_o_json_conta_o_mesmo(monkeypatch, tmp_path, capsys):
    rel = tmp_path / "ele.md"
    ele = [a for a in corpus.AMOSTRAS if a.grupo == "ele" and not a.lacuna]
    assert len(ele) >= 31                                          # o corpus só cresce: amostra que some aparece aqui
    cod, _ = rodar_sistema(monkeypatch, tmp_path, capsys, "--grupo", "ele", "--abrir", "8", "--relatorio", str(rel),
                           aberturas=abre_menos("cobre.gbr"))
    d = json.loads((tmp_path / "ele.md.json").read_text(encoding="utf-8"))
    assert cod == 1 and d["passou"] is False and d["exigir"] == "abre"
    assert {x["grupo"] for x in d["itens"]} == {"ele"} and d["numeros"]["total"] == len(ele) and d["numeros"]["abre"] == len(ele) - 1
    assert [x["arquivo"] for x in d["itens"] if not x["passou"]] == ["eletronica/cobre.gbr"]
    texto = rel.read_text(encoding="utf-8")
    assert "linha do stderr" in texto and "ele.md.capturas/eletronica-placa.kicad_pcb.png" in texto
    assert (tmp_path / "ele.md.capturas/eletronica-placa.kicad_pcb.png").exists()
    cod, _ = rodar_sistema(monkeypatch, tmp_path, capsys, "--so", "eletronica/cobre.gbr", "--abrir", "8", "--relatorio", str(rel),
                           aberturas=abre_menos())
    assert cod == 0 and json.loads((tmp_path / "ele.md.json").read_text(encoding="utf-8"))["passou"]
    assert not (tmp_path / "ele.md.capturas/eletronica-placa.kicad_pcb.png").exists()       # a captura da rodada velha saiu


def test_abrir_que_falha_nunca_sai_com_zero(monkeypatch, tmp_path, capsys):
    """Sem dizer --exigir, o --abrir saía com 0 mesmo com programa que não abriu."""
    cod, _ = rodar_sistema(monkeypatch, tmp_path, capsys, "--so", "imagem/foto.jpg", "--abrir", "1", aberturas=abre_menos("foto.jpg"))
    assert cod == 1
    assert rodar_sistema(monkeypatch, tmp_path, capsys, "--so", "imagem/foto.jpg", "--exigir", "abre")[0] == 2
    # recorte vazio não é "0 de 0, ok"
    assert rodar_sistema(monkeypatch, tmp_path, capsys, "--so", "video/cor.mp4", "--grupo", "ele")[0] == 2

    def sem_kwin():
        raise AB.SemKWin("não achei o KWin nesta sessão")
    monkeypatch.setattr(CM.AB, "Tela", sem_kwin)
    assert CM.main(["sistema", "--abrir", "1"]) == 2 and "sessão do Plasma" in capsys.readouterr().err


@pytest.mark.parametrize("nome", ["/home/u/.claude/settings", "/home/u/.claude/settings.json", "x"])
def test_relatorio_so_md_para_o_json_do_lado_nao_cair_em_configuracao(nome, capsys):
    for modo in (["sistema"], ["programas", "--grupo", "gros-eng-cad"]):
        with pytest.raises(SystemExit):
            CM.main([*modo, "--relatorio", nome])
        assert "terminar em .md" in capsys.readouterr().err


# ---------------------------------------------------------------- Exec

def test_exec_sem_arquivo_no_terminal_e_no_flatpak():
    fp = {"Exec": "flatpak run --command=thunderbird --file-forwarding org.mozilla.thunderbird @@u %u @@"}
    # sem os marcadores o programa abriria sem enxergar o arquivo, e a reprovação seria culpa do conferidor
    assert CM.argv_do_exec(fp, "/tmp/a ç.eml")[-3:] == ["@@u", "file:///tmp/a%20%C3%A7.eml", "@@"]
    assert CM.argv_do_exec(fp, None)[-1] == "org.mozilla.thunderbird"
    assert CM.argv_do_exec({"Exec": "flatpak run --file-forwarding org.x @@ %f @@"}, "/a.fcstd")[-3:] == ["@@", "/a.fcstd", "@@"]
    assert CM.argv_do_exec({"Exec": "okular %U"}, None) == ["okular"]
    assert CM.argv_do_exec({"Exec": "R", "Terminal": "true"}, None) == ["konsole", "-e", "R"]


# ---------------------------------------------------------------- modo programas

@pytest.fixture
def sistema_falso(tmp_path, monkeypatch):
    """gros-eng-cad com dois pacotes, um externo e um Flatpak; librecad guarda o lançador num pacote irmão."""
    (tmp_path / "metapacotes.ini").write_text(
        "[gros-eng-cad]\ndescricao = CAD\ndepende = librecad gdal-bin\nexterno = digital\nflatpak = org.freecad.FreeCAD\n", encoding="utf-8")
    monkeypatch.setattr(CM, "METAPACOTES", tmp_path / "metapacotes.ini")
    apps = tmp_path / "apps"
    apps.mkdir()
    for nome, extra in {"librecad": "", "digital": "", "org.freecad.FreeCAD": "", "ajudante": "NoDisplay=true\n",
                        "so-gnome": "OnlyShowIn=GNOME;\n"}.items():
        (apps / f"{nome}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={nome}\nExec={nome} %f\n{extra}", encoding="utf-8")
    pacotes = {"librecad": CM.Pacote("librecad", {"librecad-data", "libqt"}), "librecad-data": CM.Pacote("librecad", set()),
               "libqt": CM.Pacote("qt", set()), "gdal-bin": CM.Pacote("gdal", set()), "digital": CM.Pacote("digital", set())}
    arquivos = {"librecad-data": ["librecad", "ajudante", "so-gnome"], "digital": ["digital"], "libqt": ["org.freecad.FreeCAD"]}
    monkeypatch.setattr(CM, "pacotes_instalados", lambda: pacotes)
    monkeypatch.setattr(CM, "desktops_do_pacote", lambda p: [apps / f"{n}.desktop" for n in arquivos.get(p, [])])
    monkeypatch.setattr(CM, "achar_desktop", lambda d: apps / d if (apps / d).exists() else None)
    monkeypatch.setattr(CM, "programa_existe", lambda e: (True, e["Exec"].split()[0]))
    monkeypatch.setattr(CM.os, "uname", lambda: argparse.Namespace(nodename="teste"), raising=False)
    monkeypatch.setattr(CM.AB, "Tela", lambda: TelaFalsa())
    return argparse.Namespace(pasta=tmp_path, apps=apps, pacotes=pacotes)


def test_programas_abre_deb_externo_e_flatpak_do_metapacote(sistema_falso, monkeypatch):
    abertos = []

    def abrir(argv, tela, arquivo, regra, segundos, limite, captura):
        assert arquivo is None and segundos == 8
        abertos.append(argv)
        return AB.Abertura(argv[0] != "digital", "x", segundos=1)
    monkeypatch.setattr(CM.AB, "abrir", abrir)
    rel = sistema_falso.pasta / "cad.md"
    assert CM.main(["programas", "--grupo", "gros-eng-cad", "--relatorio", str(rel)]) == 1
    assert abertos == [["digital"], ["librecad"], ["org.freecad.FreeCAD"]]          # sem %f, sem os que não aparecem no menu
    d = json.loads(Path(f"{rel}.json").read_text(encoding="utf-8"))
    assert [(x["origem"], x["passou"]) for x in d["itens"]] == \
        [("externo:digital", False), ("deb:librecad", True), ("flatpak:org.freecad.FreeCAD", True)]
    assert d["sem_lancador"] == ["gdal-bin"] and d["faltam"] == [] and "Abriram 2 de 3" in rel.read_text(encoding="utf-8")
    monkeypatch.setattr(CM.AB, "abrir", lambda *a: AB.Abertura(True, "x"))
    assert CM.main(["programas", "--grupo", "gros-eng-cad"]) == 0


def test_programas_reprova_o_que_nao_esta_instalado(sistema_falso, monkeypatch, capsys):
    monkeypatch.setattr(CM.AB, "abrir", lambda *a: AB.Abertura(True, "x"))
    del sistema_falso.pacotes["digital"]
    (sistema_falso.apps / "org.freecad.FreeCAD.desktop").unlink()
    assert CM.main(["programas", "--grupo", "gros-eng-cad"]) == 1
    saida = capsys.readouterr().out
    assert "o pacote digital não está instalado" in saida and "o Flatpak org.freecad.FreeCAD não está instalado" in saida
    sistema_falso.pacotes.clear()
    assert CM.main(["programas", "--grupo", "gros-eng-cad"]) == 2           # nada para abrir não é aprovação
    assert CM.main(["programas", "--grupo", "gros-nao-existe"]) == 2


def test_dpkg_query_vira_pacotes(monkeypatch):
    saida = ("gretl\tinstalled\tgretl\tgretl-common (= 1), libc6 (>= 2.4)\nvelho\tconfig-files\tvelho\t\n"
             "x\tinstalled\tx\ta | b:any\n")
    monkeypatch.setattr(CM.subprocess, "run", lambda *a, **k: argparse.Namespace(stdout=saida))
    p = CM.pacotes_instalados()
    assert set(p) == {"gretl", "x"} and p["gretl"].depende == {"gretl-common", "libc6"} and p["x"].depende == {"a", "b"}


def test_lista_do_abrir_chroot_traz_tudo_que_abre_o_grupo(capsys):
    """O tests/abrir-chroot.sh grupo:X instala o que sai daqui: um programa a menos faria a amostra reprovar por culpa do teste."""
    m = carregar("abrir_no_kwin", RAIZ / "tests/abrir_no_kwin.py")
    for grupo in corpus.GRUPOS:
        assert m.pacotes(grupo) == 0
        lista = capsys.readouterr().out.split()
        assert not [x for x in lista if x.startswith("gros:")]
        assert {"cad": {"librecad", "flatpak:org.freecad.FreeCAD"}, "ele": {"kicad", "externo:arduino-ide"}}.get(grupo, set()) <= set(lista)
    assert m.pacotes("nao-existe") == 2


# ---------------------------------------------------------------- o caso de VM

VBOX = RAIZ / "lab/vbox"


class VMFalsa:
    """No lugar do vm.py: o que é da tela é anotado; o que é do shell roda num bash daqui, com programas falsos."""

    def __init__(self, casa: Path):
        self.casa, self.chamadas = casa, []

    def __call__(self, *args, checar=True, tempo=None):
        import subprocess
        self.chamadas.append(args)
        saida, codigo = "", 0
        if args[0] == "estado":
            saida = "running\n"
        elif args[0] == "shell":
            r = subprocess.run(["bash", "-c", args[2]], capture_output=True, text=True, cwd=self.casa,
                               env={"HOME": str(self.casa), "PATH": f"{self.casa}/bin:/usr/bin:/bin"})
            saida, codigo = r.stdout + r.stderr, r.returncode          # na serial os dois vêm juntos
        elif args[0] == "tela":
            Path(args[2]).write_bytes(b"\x89PNG")
        return argparse.Namespace(returncode=codigo, stdout=saida, stderr="")


GROS_FALSO = r"""#!/usr/bin/env python3
import json, os, sys
open(os.environ["HOME"] + "/pedidos", "a").write(" ".join(sys.argv[1:]) + "\n")
rel = sys.argv[sys.argv.index("--relatorio") + 1]
nome = os.path.basename(rel)[:-3]
modo = open(os.environ["HOME"] + "/modo").read().split()
if "sem-relatorio" in modo:
    print("checar-mime: não achei o KWin nesta sessão"); sys.exit(2)
ruim = nome in modo
os.makedirs(rel + ".capturas")
open(rel + ".capturas/a.png", "wb").write(b"x" * 50000)
itens = [{"arquivo": "a.pdf", "passou": not ruim, "obs": "diálogo de erro: Erro" if ruim else "ok", "abertura": {"captura": "a.png"}},
         {"arquivo": "lacuna.bag", "passou": None, "obs": "lacuna", "abertura": None}]
json.dump({"passou": not ruim, "numeros": {"total": 1, "abre": int(not ruim)}, "itens": itens}, open(rel + ".json", "w"))
open(rel, "w").write("# relatório\n" + "linha comprida ç\n" * 5000)
sys.exit(ruim)
"""


@pytest.fixture
def caso_corpus(tmp_path, monkeypatch):
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(VBOX))
    for nome in ("roteiro", "vm"):
        monkeypatch.delitem(sys.modules, nome, raising=False)
    caso = carregar("caso_corpus", VBOX / "caso-corpus.py")
    casa = tmp_path / "casa"
    (casa / "bin").mkdir(parents=True)
    falsos = {"gros": GROS_FALSO, "sudo": "#!/bin/sh\ncat >/dev/null\n", "pgrep": "#!/bin/sh\n", "pkill": "#!/bin/sh\n",
              "systemctl": "#!/bin/sh\n", "kde-inhibit": "#!/bin/sh\n", 
              "systemd-run": '#!/bin/bash\nwhile [[ "$1" == --* ]]; do shift; done\nexec "$@"\n',
              # no lugar da prancha: junta os bytes (a de verdade precisa do PyQt6)
              "python3": '#!/bin/bash\nif [ "$1" = corpus_prancha.py ]; then cat "$2"/*.png > "$3"; else exec /usr/bin/python3 "$@"; fi\n'}
    for nome, texto in falsos.items():
        (casa / "bin" / nome).write_text(texto, encoding="utf-8")
        (casa / "bin" / nome).chmod(0o755)
    (casa / "modo").write_text("")
    vm = VMFalsa(casa)
    monkeypatch.setattr(caso.roteiro, "vm", vm)
    monkeypatch.setattr(caso.time, "sleep", lambda s: None)
    saida = tmp_path / "saida"

    def rodar(*args):
        cod = caso.main(["--vm", "gros-lab-x", "--saida", str(saida), *args])
        return cod, json.loads((saida / "resultado.json").read_text(encoding="utf-8"))
    return argparse.Namespace(rodar=rodar, casa=casa, saida=saida, vm=vm, modulo=caso)


CONTRATO = {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}


@posix
def test_caso_de_vm_passa_e_traz_os_relatorios(caso_corpus):
    cod, r = caso_corpus.rodar("--iso", "gros.iso", "--so", "ros")
    assert cod == 0 and r["passou"] is True and set(r) == CONTRATO, r
    assert (r["caso"], r["vm"], r["iso"], r["falha"]) == ("corpus", "gros-lab-x", "gros.iso", "")
    assert r["numeros"] == {"ros": {"total": 1, "abre": 1}}
    assert {"ros.md", "ros.json", "ros.jpg", "relatorio.md"} <= set(r["evidencias"])
    assert (caso_corpus.casa / "pedidos").read_text().split("--relatorio")[0].strip() == "files check --grupo ros --abrir 8"
    # o arquivo grande veio inteiro, em pedaços, pela serial
    assert (caso_corpus.saida / "ros.md").read_bytes() == (caso_corpus.casa / "gros-corpus/ros.md").read_bytes()
    assert (caso_corpus.saida / "ros.jpg").stat().st_size == 50000


@posix
def test_caso_de_vm_segue_a_ordem_das_engenharias_e_reprova(caso_corpus):
    (caso_corpus.casa / "modo").write_text("cad-arquivos")
    cod, r = caso_corpus.rodar()
    assert cod == 1 and r["passou"] is False
    assert r["falha"] == "cad-arquivos: a.pdf (diálogo de erro: Erro)"             # a lacuna não é falha
    assert "cad-arquivos-reprovadas.jpg" in r["evidencias"]
    ordem = list(r["numeros"])
    assert ordem == list(caso_corpus.modulo.RODADAS)                                # uma reprovada não cala as seguintes
    assert [x.split("-")[0] for x in ordem[:7]] == ["eletrica", "eletrica", "cad", "cad", "civil", "civil", "mecanica"]


@posix
def test_caso_de_vm_sem_relatorio_ou_rodada_errada_nunca_passa(caso_corpus):
    (caso_corpus.casa / "modo").write_text("sem-relatorio")
    cod, r = caso_corpus.rodar()
    assert cod == 1 and "saiu com 2 e sem relatório" in r["falha"] and "não achei o KWin" in r["falha"]
    cod, r = caso_corpus.rodar("--so", "nao-existe")
    assert cod == 1 and "não há a rodada nao-existe" in r["falha"]


@posix
def test_caso_de_vm_com_a_vm_caida_grava_o_resultado(caso_corpus, monkeypatch):
    def caiu(*a, **k):
        raise RuntimeError("vm.py não respondeu")
    monkeypatch.setattr(caso_corpus.modulo.roteiro, "vm", caiu)
    cod, r = caso_corpus.rodar()
    assert cod == 1 and "vm.py não respondeu" in r["falha"]


def test_rodadas_do_caso_existem_no_gros_files():
    """Grupo ou metapacote que mudar de nome quebraria a noite, não esta suíte."""
    sys.path.insert(0, str(VBOX))
    caso = carregar("caso_corpus_nomes", VBOX / "caso-corpus.py")
    metas = CM.ler_metapacotes().sections()
    grupos = []
    for args in caso.RODADAS.values():
        modo, opcao, valor = args.split()
        assert (modo, opcao) in {("check", "--grupo"), ("programas", "--grupo")}
        assert valor in (metas if modo == "programas" else corpus.GRUPOS)
        grupos += [valor] if (modo, opcao) == ("check", "--grupo") else []
    assert set(grupos) == set(corpus.GRUPOS), "tem de passar por todos os grupos do corpus"


@pytest.mark.skipif(os.name == "nt", reason="o classificador dá resultado errado no Windows")
def test_gros_files_novo_nao_pede_nem_afrouxa_nada_no_portao():
    import subprocess
    spec = importlib.util.spec_from_file_location("classificar_k14", RAIZ / "agent/classificar.py")
    C = importlib.util.module_from_spec(spec)
    sys.modules["classificar_k14"] = C
    spec.loader.exec_module(C)

    def classe(cmd):
        return C.classificar("Bash", cmd, C.Ctx())[0]
    assert classe("gros files programas --grupo gros-eng-cad") == classe("gros files check")
    assert classe("gros files programas --grupo gros-eng-cad --relatorio /boot/grub/x.md") == classe("gros files check --relatorio /boot/grub/x.md") == "piso"
    gros = [sys.executable, str(RAIZ / "tools/gros/gros"), "files"]
    r = subprocess.run([*gros, "programas"], capture_output=True, text=True, env={**os.environ, "GROS_LIB": str(RAIZ / "nada")})
    assert r.returncode != 0
