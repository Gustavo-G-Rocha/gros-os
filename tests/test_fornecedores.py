"""Repositórios de fornecedor (gros-repos, ADR 0007): chaves, fontes deb822, preferências e o 'fontes'.

As impressões digitais abaixo foram copiadas da documentação OFICIAL de cada fornecedor (URL ao lado).
Trocar uma chave exige mudar a constante aqui, com a fonte — do mesmo jeito que tests/perigosos.txt.
"""
import argparse
import configparser
import fnmatch
import importlib.util
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "packages" / "gros-repos"
ARVORE = PACOTE / "raiz"
REPOS = ARVORE / "usr" / "share" / "gros" / "repos"
CHAVEIROS = ARVORE / "usr" / "share" / "keyrings"

DOCUMENTADAS = {
    # https://code.claude.com/docs/en/setup.md (apt) e https://code.claude.com/docs/en/desktop-linux.md
    "gros-anthropic.asc": "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE",
    # https://blog.nightly.mozilla.org/2023/10/30/introducing-mozillas-firefox-nightly-deb-packages-for-debian-based-linux-distributions/
    "gros-mozilla.asc": "35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3",
    # https://learn.microsoft.com/en-us/linux/packages ("microsoft.asc", usada pelo repositório do VS Code)
    "gros-microsoft.asc": "BC528686B50D79E339D3721CEB3E94ADBE1229CF",
    # https://www.google.com/linuxrepositories/ (a chave que assina o Chrome)
    "gros-google.asc": "EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796",
    # constante já usada por iso/construir.sh; chave de https://raw.githubusercontent.com/ros/rosdistro/master/ros.key
    "gros-ros.gpg": "C1CF6E31E6BADE8868B172B4F42ED6FBAB17C654",
}
# campos que o apt entende numa fonte deb822 (sources.list(5)); X-* são nossos e o apt ignora
CAMPOS_APT = {"types", "uris", "suites", "components", "architectures", "architectures-add", "architectures-remove",
              "signed-by", "enabled", "languages", "targets", "pdiffs", "by-hash", "allow-insecure", "trusted",
              "check-valid-until", "valid-until-min", "valid-until-max", "check-date", "date-max-future",
              "inrelease-path", "snapshot", "x-repolib-name"}
CAMPOS_GROS = {"x-gros-fornecedor", "x-gros-impressao", "x-gros-chave-url", "x-gros-documentacao", "x-gros-pacotes"}


def carregar_fontes():
    """Carrega o script sem gravar __pycache__ dentro da árvore do pacote (iria parar no .deb)."""
    arq = ARVORE / "usr/lib/gros/repos/fontes"
    mod = types.ModuleType("gros_fontes")
    mod.__file__ = str(arq)
    exec(compile(arq.read_text(encoding="utf-8"), str(arq), "exec"), mod.__dict__)
    return mod


F = carregar_fontes()


def estrofe(arq: Path) -> dict:
    return F.ler_deb822(arq.read_text(encoding="utf-8"))[0]


def todas_as_fontes():
    return sorted(REPOS.glob("*.sources"))


# ------------------------------------------------------------------ chaves

def test_cada_chaveiro_entregue_tem_constante_documentada():
    assert {p.name for p in CHAVEIROS.iterdir()} == set(DOCUMENTADAS)


@pytest.mark.parametrize("nome", sorted(DOCUMENTADAS))
def test_impressao_digital_bate_com_a_documentada(nome):
    ks = F.chaves((CHAVEIROS / nome).read_bytes())
    assert [k["impressao"] for k in ks] == [DOCUMENTADAS[nome]], "o chaveiro tem de ter UMA chave, a documentada"
    assert not ks[0]["revogada"]


@pytest.mark.parametrize("nome", sorted(DOCUMENTADAS))
def test_chave_nao_vence_nos_proximos_180_dias(nome):
    """Falha meses ANTES de uma chave vencer: é o lembrete de renovar o gros-repos (a do ROS vence em 2030)."""
    k = F.chaves((CHAVEIROS / nome).read_bytes())[0]
    assert k["expira"] is None or k["expira"] - time.time() > F.AVISO_DIAS * 86400, \
        f"{nome} vence em {time.strftime('%d/%m/%Y', time.gmtime(k['expira']))}: baixe a nova e confira (ADR 0007)"


@pytest.mark.skipif(not shutil.which("gpg"), reason="sem gpg (no Windows)")
@pytest.mark.parametrize("nome", sorted(DOCUMENTADAS))
def test_leitor_openpgp_concorda_com_o_gpg(nome, tmp_path):
    """O leitor em Python (que roda no sistema sem gnupg) tem de dar o mesmo que o gpg."""
    r = subprocess.run(["gpg", "--homedir", str(tmp_path), "--show-keys", "--with-colons", str(CHAVEIROS / nome)],
                       capture_output=True, text=True, check=True)
    linhas = [l.split(":") for l in r.stdout.splitlines()]
    pub = [l for l in linhas if l[0] == "pub"]
    fprs = [l[9] for l in linhas if l[0] == "fpr"]
    k = F.chaves((CHAVEIROS / nome).read_bytes())[0]
    assert fprs[0] == k["impressao"] == DOCUMENTADAS[nome]
    assert len(pub) == 1
    assert (int(pub[0][6]) if pub[0][6] else None) == k["expira"]


def test_armadura_corrompida_e_recusada():
    texto = (CHAVEIROS / "gros-anthropic.asc").read_text()
    linhas = texto.splitlines()
    i = next(n for n, l in enumerate(linhas) if l.startswith("mQIN"))
    linhas[i] = "mQIM" + linhas[i][4:]                          # um bit trocado
    with pytest.raises(ValueError):
        F.chaves("\n".join(linhas).encode())


def test_segunda_chave_no_mesmo_arquivo_e_vista(raiz_falsa, capsys):
    """O apt confia em TODOS os blocos de um .asc: uma segunda chave ali não pode passar despercebida."""
    ms, moz = ((CHAVEIROS / f"gros-{n}.asc").read_bytes() for n in ("microsoft", "mozilla"))
    assert [k["impressao"] for k in F.chaves(ms + b"\n" + moz)] == \
        [DOCUMENTADAS["gros-microsoft.asc"], DOCUMENTADAS["gros-mozilla.asc"]]
    (raiz_falsa / "usr/share/keyrings/gros-microsoft.asc").write_bytes(ms + moz)
    assert F.verificar() == 1
    assert DOCUMENTADAS["gros-mozilla.asc"] in capsys.readouterr().out
    assert F.sincronizar(quieto=True) == 1 and "gros-vscode.sources" not in links(raiz_falsa)


def test_chaveiro_com_algo_que_o_leitor_nao_entende_e_recusado():
    """O que o leitor pularia em silêncio o gpgv poderia ler: na dúvida, recusa."""
    ms = (CHAVEIROS / "gros-microsoft.asc").read_bytes()
    ros = (CHAVEIROS / "gros-ros.gpg").read_bytes()
    fim = b"-----END PGP PUBLIC KEY BLOCK-----"
    ruins = {
        "binário antes do bloco": ros + b"\n" + ms,
        "texto solto depois do bloco": ms + b"\nmQINBGnK73AB\n",
        "bloco sem fim": ms.split(fim)[0],
        "linha estranha no meio da chave": ms.replace(b"\n" + fim, b"\n*abc*\n" + fim),
        "binário cortado": ros[:-10],
    }
    for caso, dados in ruins.items():
        with pytest.raises(ValueError):
            F.chaves(dados)
            pytest.fail(f"aceitou: {caso}")


# ------------------------------------------------------------------ fontes deb822

def test_fontes_existem():
    assert {p.stem for p in todas_as_fontes()} == {"ros", "claude-code", "claude-desktop", "google-chrome", "mozilla", "vscode"}


@pytest.mark.parametrize("arq", todas_as_fontes(), ids=lambda p: p.stem)
def test_fonte_deb822_valida(arq):
    texto = arq.read_text(encoding="utf-8")
    assert "\r" not in texto and texto.endswith("\n")
    estrofes = F.ler_deb822(texto)
    assert len(estrofes) == 1, "uma estrofe por arquivo: cada repositório liga ou fica de fora sozinho"
    e = estrofes[0]
    assert set(e) <= CAMPOS_APT | CAMPOS_GROS, set(e) - CAMPOS_APT - CAMPOS_GROS
    assert CAMPOS_GROS <= set(e)
    assert e["types"] == "deb"
    assert e["uris"].startswith(("https://", "http://packages.ros.org/"))   # o ROS só publica em http (assinado)
    assert e["suites"] and e["components"] == "main"
    assert "trusted" not in e and "allow-insecure" not in e
    chaveiro = e["signed-by"]
    assert chaveiro.startswith("/usr/share/keyrings/gros-") and (ARVORE / chaveiro.lstrip("/")).is_file()
    assert e["x-gros-impressao"] == DOCUMENTADAS[Path(chaveiro).name]
    assert e["x-gros-chave-url"].startswith("https://") and e["x-gros-documentacao"].startswith("https://")
    assert e["x-gros-pacotes"].split()


def test_suite_do_ros_e_a_da_base():
    cp = configparser.ConfigParser()
    cp.read(RAIZ / "distro.conf", encoding="utf-8")
    assert estrofe(REPOS / "ros.sources")["suites"] == cp["distro"]["codinome_base"]


@pytest.mark.skipif(not shutil.which("apt-get"), reason="sem apt")
def test_apt_aceita_as_fontes(tmp_path):
    """O próprio apt lê as fontes (sem rede: --print-uris) e não reclama de nada."""
    partes = tmp_path / "sources.list.d"
    partes.mkdir()
    for arq in todas_as_fontes():
        texto = arq.read_text(encoding="utf-8")
        # Signed-By aponta para o chaveiro desta árvore (no sistema instalado é /usr/share/keyrings)
        texto = texto.replace("/usr/share/keyrings/", str(CHAVEIROS) + "/")
        (partes / f"gros-{arq.name}").write_text(texto, encoding="utf-8")
    (tmp_path / "lists" / "partial").mkdir(parents=True)
    r = subprocess.run(["apt-get", "-o", f"Dir::Etc::SourceParts={partes}", "-o", "Dir::Etc::SourceList=/dev/null",
                        "-o", f"Dir::State::Lists={tmp_path / 'lists'}", "-o", "Debug::NoLocking=1",
                        "--print-uris", "update"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert not [l for l in (r.stdout + r.stderr).splitlines() if l[:2] in ("W:", "E:", "N:")], r.stdout + r.stderr
    for arq in todas_as_fontes():
        assert estrofe(arq)["uris"] in r.stdout


# ------------------------------------------------------------------ preferências

def ler_preferencias():
    texto = (ARVORE / "etc/apt/preferences.d/gros-fornecedores").read_text(encoding="utf-8")
    return [{k.strip().lower(): v.strip() for k, v in (l.split(":", 1) for l in bloco.splitlines() if not l.startswith("#"))}
            for bloco in texto.split("\n\n") if any(not l.startswith("#") and l.strip() for l in bloco.splitlines())]


def test_cada_fornecedor_so_entrega_os_proprios_programas():
    regras = ler_preferencias()
    por_host: dict[str, set[str]] = {}
    for arq in todas_as_fontes():
        e = estrofe(arq)
        host = F.normalizar(e["uris"]).split("/")[0]
        if host != "packages.ros.org":                       # o ROS é um ecossistema: sem lista fechada
            por_host.setdefault(host, set()).update(e["x-gros-pacotes"].split())
    # o packages.microsoft.com serve vários produtos (Edge, PowerShell...): a regra é só do repositório do VS Code,
    # pelo Origin do Release dele; pelo host, um Edge que o usuário instalasse ficaria sem atualização de segurança
    assert not [r for r in regras if r["pin"] == "origin packages.microsoft.com"]
    pinos = {"packages.microsoft.com": "release o=code stable"}
    for host, pacotes in por_host.items():
        pino = pinos.get(host, f"origin {host}")
        geral = [r for r in regras if r["pin"] == pino and r["package"] == "*"]
        assert len(geral) == 1 and geral[0]["pin-priority"] == "-1", host
        # o Earth mora no mesmo endereço do Chrome e quem liga é o dono: não é do GROS, mas não pode ficar sem atualização
        liberados = [r for r in regras if r["pin"] == pino and r["package"] not in ("*", "google-earth-*")]
        assert len(liberados) == 1 and int(liberados[0]["pin-priority"]) >= 500, host
        assert set(liberados[0]["package"].split()) == pacotes, host


def test_firefox_da_mozilla_vence_o_de_transicao_do_ubuntu():
    regras = ler_preferencias()
    moz = [r for r in regras if r["pin"] == "origin packages.mozilla.org" and "firefox" in r["package"].split()]
    ubu = [r for r in regras if r["pin"] == "release o=Ubuntu" and "firefox" in r["package"].split()]
    assert moz and int(moz[0]["pin-priority"]) >= 1000
    assert ubu and ubu[0]["pin-priority"] == "-1"


# ------------------------------------------------------------------ catálogo

def catalogo_fornecedor():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    return {p: nome for nome in cp.sections() for p in cp[nome].get("fornecedor", "").split()}


def test_todo_pacote_de_fornecedor_tem_repositorio_no_gros_repos():
    padroes = {arq.stem: estrofe(arq)["x-gros-pacotes"].split() for arq in todas_as_fontes()}
    usados = set()
    for p, secao in catalogo_fornecedor().items():
        donos = [n for n, pads in padroes.items() if any(fnmatch.fnmatchcase(p, x) for x in pads)]
        assert len(donos) == 1, f"{p} (seção {secao}) precisa de exatamente um repositório; achei {donos}"
        usados.add(donos[0])
    assert usados == set(padroes), f"repositório sem nenhum pacote no catálogo: {set(padroes) - usados}"


def test_catalogo_pede_o_que_o_plano_pede():
    """Plano 5.2 e 8.7: Claude Code e Firefox na Lite; Claude Desktop e VS Code na Full."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    forn = catalogo_fornecedor()
    for p, ed in (("claude-code", "lite"), ("firefox", "lite"), ("claude-desktop", "full"), ("code", "full")):
        assert p in forn, p
        assert ed in cp[forn[p]]["edicoes"].split(), (p, forn[p])
        metas = cp[f"gros-{ed}"]
        assert forn[p] in f"{metas['metas']} {metas['metas_opcionais']}".split(), (p, forn[p], ed)


def test_metapacote_com_fornecedor_traz_o_gros_repos(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gerar_meta", RAIZ / "tools" / "gerar-metapacotes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "SAIDA", tmp_path / "meta")
    secoes = set(catalogo_fornecedor().values())
    for sem in (False, True):
        m.gerar(sem_fornecedor=sem)
        for n in secoes:
            c = " ".join((tmp_path / "meta" / n / "control").read_text(encoding="utf-8").split())   # a linha dobra
            depende = c.split("Suggests:")[0].split("Description:")[0]
            if sem:
                assert "gros-repos" not in depende and "gros-repos (= ${versao})" in c, n
            else:
                assert "gros-repos (= ${versao})" in depende, n
        c = (tmp_path / "meta" / "gros-dev-native" / "control").read_text(encoding="utf-8")
        assert "gros-repos" not in c                         # sem fornecedor, sem repositório extra


def test_pacote_gros_repos_bem_formado():
    control = (PACOTE / "control").read_text(encoding="utf-8")
    assert control.startswith("Package: gros-repos\n") and "Architecture: all" in control
    assert "python3" in control.split("Description:")[0]
    montar = (PACOTE / "montar").read_text(encoding="utf-8")
    # o segundo: a fonte que o postinst do Chrome grava não dispara o primeiro
    assert "printf 'interest-noawait %s\\n' /etc/apt/sources.list.d /opt/google/chrome > " in montar
    # vazio, e só vazio, o arquivo sobrevive ao purge do Chrome (postrm dele: "Only remove the defaults file if it is not empty")
    assert "|| : > /etc/default/google-chrome\n" in (PACOTE / "postinst").read_text(encoding="utf-8")
    for s in ("postinst", "postrm"):
        assert (PACOTE / s).read_text(encoding="utf-8").startswith("#!/bin/sh\nset -e\n")
    gancho = (RAIZ / "iso/ganchos/repos-10-fornecedores.sh").read_text(encoding="utf-8")
    primeira = next(l for l in gancho.splitlines() if l.strip() and not l.startswith("#"))
    assert primeira == '[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0', "gancho de fornecedor sai cedo sem fornecedor"


@pytest.mark.skipif(not shutil.which("bash"), reason="sem bash")
def test_gancho_da_iso_tem_sintaxe_valida():
    r = subprocess.run(["bash", "-n", str(RAIZ / "iso/ganchos/repos-10-fornecedores.sh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ------------------------------------------------------------------ fontes sincronizar (árvore de teste)

def pode_link(tmp_path):
    try:
        os.symlink("x", tmp_path / "teste-link")
        os.remove(tmp_path / "teste-link")
        return True
    except OSError:
        return False


@pytest.fixture
def raiz_falsa(tmp_path, monkeypatch):
    if not pode_link(tmp_path):
        pytest.skip("o sistema não deixa criar link simbólico")
    r = tmp_path / "raiz"
    shutil.copytree(REPOS, r / "usr/share/gros/repos")
    shutil.copytree(CHAVEIROS, r / "usr/share/keyrings")
    (r / "etc/apt/sources.list.d").mkdir(parents=True)
    (r / "etc/apt/sources.list").write_text("deb http://archive.ubuntu.com/ubuntu resolute main universe\n")
    monkeypatch.setattr(F, "RAIZ", str(r))
    return r


def apt_print_uris(partes, estado):
    """O próprio apt lendo a pasta de fontes, sem rede (rc 100 se ele recusa a lista)."""
    (estado / "lists/partial").mkdir(parents=True, exist_ok=True)
    return subprocess.run(["apt-get", "-o", f"Dir::Etc::SourceParts={partes}", "-o", "Dir::Etc::SourceList=/dev/null",
                           "-o", f"Dir::State::Lists={estado / 'lists'}", "-o", "Debug::NoLocking=1",
                           "--print-uris", "update"], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))


def links(r):
    d = r / "etc/apt/sources.list.d"
    return sorted(p.name for p in d.iterdir() if p.is_symlink())


TODOS = ["gros-claude-code.sources", "gros-claude-desktop.sources", "gros-google-chrome.sources",
         "gros-mozilla.sources", "gros-ros.sources", "gros-vscode.sources"]


def test_sincronizar_liga_tudo_num_sistema_limpo(raiz_falsa):
    assert F.sincronizar(quieto=True) == 0
    assert links(raiz_falsa) == TODOS
    alvo = os.readlink(raiz_falsa / "etc/apt/sources.list.d/gros-ros.sources")
    assert not os.path.isabs(alvo) and alvo.replace(os.sep, "/").endswith("usr/share/gros/repos/ros.sources")
    assert (raiz_falsa / "etc/apt/sources.list.d/gros-ros.sources").read_text().startswith("# GROS")
    assert F.sincronizar(quieto=True) == 0 and links(raiz_falsa) == TODOS      # idempotente
    assert F.estado(todos_ligados=True) == 0


def test_fonte_manual_da_mozilla_tira_a_do_gros(raiz_falsa):
    """Kubuntu com a Mozilla configurada à mão (chave em outro arquivo): o GROS sai da frente."""
    F.sincronizar(quieto=True)
    manual = raiz_falsa / "etc/apt/sources.list.d/mozilla.list"
    manual.write_text("deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt/ mozilla main\n")
    assert F.sincronizar(quieto=True) == 0
    assert "gros-mozilla.sources" not in links(raiz_falsa) and len(links(raiz_falsa)) == len(TODOS) - 1
    assert F.estado() == 0 and F.estado(todos_ligados=True) == 1
    manual.write_text("# deb [signed-by=/x] https://packages.mozilla.org/apt mozilla main\n")   # comentada não conta
    F.sincronizar(quieto=True)
    assert links(raiz_falsa) == TODOS


def test_pacote_oficial_do_ros_assume_e_devolve(raiz_falsa):
    """ros2-apt-source (ROS) traz ros2.sources com a chave embutida: o do GROS fica de fora enquanto ele existir."""
    F.sincronizar(quieto=True)
    oficial = raiz_falsa / "etc/apt/sources.list.d/ros2.sources"
    oficial.write_text("Types: deb deb-src\nURIs: http://packages.ros.org/ros2/ubuntu\nSuites: resolute\n"
                       "Components: main\nSigned-By:  -----BEGIN PGP PUBLIC KEY BLOCK-----\n .\n mQINBFzvJpYBEADY8l1Y\n"
                       " =xH9H\n -----END PGP PUBLIC KEY BLOCK-----\n")
    F.sincronizar(quieto=True)
    assert "gros-ros.sources" not in links(raiz_falsa)
    oficial.write_text(oficial.read_text().replace("Types: deb deb-src", "Types: deb deb-src\nEnabled: no"))
    F.sincronizar(quieto=True)
    assert "gros-ros.sources" in links(raiz_falsa)                              # desabilitada não conta
    oficial.unlink()
    (raiz_falsa / "etc/apt/sources.list.d/ros2-testing.list").write_text(
        "deb [signed-by=/x.gpg] http://packages.ros.org/ros2-testing/ubuntu resolute main\n")
    F.sincronizar(quieto=True)
    assert links(raiz_falsa) == TODOS                                          # outro repositório não conta


ROS_SRC = "http://packages.ros.org/ros2/ubuntu resolute main\n"


@pytest.mark.parametrize("nome", ["aaa", "zzz"])                               # lida antes e depois da do GROS
@pytest.mark.parametrize("texto,liga", [
    ("deb-src [signed-by=/outra.gpg] " + ROS_SRC, False),
    ("deb-src [ arch=amd64 signed-by=/outra.gpg ] https://packages.ros.org/ros2/ubuntu/ resolute main\n", False),
    ("deb-src [signed-by=/usr/share/keyrings/gros-ros.gpg] " + ROS_SRC, True),
    ("deb-src " + ROS_SRC, True),
    ("Types: deb-src\nURIs: http://packages.ros.org/ros2/ubuntu\nSuites: resolute\nComponents: main\nSigned-By: /outra.gpg\n", False),
    ("Types: deb-src\nURIs: http://packages.ros.org/ros2/ubuntu\nSuites: resolute\nComponents: main\n"
     "Signed-By: /usr/share/keyrings/gros-ros.gpg\n", True),
], ids=["outra", "outra-https", "mesma", "sem-chave", "deb822-outra", "deb822-mesma"])
def test_so_codigo_fonte_em_outro_arquivo(raiz_falsa, capsys, nome, texto, liga):
    """O apt compara o Signed-By por endereço + suite, sem olhar deb ou deb-src: com outra chave, ele para inteiro."""
    F.sincronizar(quieto=True)
    d = raiz_falsa / "etc/apt/sources.list.d"
    arq = d / (nome + (".sources" if texto.startswith("Types") else ".list"))
    arq.write_text(texto)
    capsys.readouterr()
    assert F.sincronizar(quieto=True) == 0
    assert ("gros-ros.sources" in links(raiz_falsa)) is liga
    assert ("deb-src" in capsys.readouterr().err) is not liga                  # de fora, mas não em silêncio
    assert F.estado() == (0 if liga else 1)
    assert ("deb-src" in capsys.readouterr().out) is not liga
    if shutil.which("apt-get"):
        r = apt_print_uris(d, raiz_falsa)
        assert r.returncode == 0, r.stderr


def test_vscode_e_claude_desktop_nao_duplicam(raiz_falsa):
    """Os scripts do 'code' e do 'claude-desktop' só gravam a própria fonte se não acharem outra: a do GROS basta.
    O teste confere o que eles procuram (o endereço) e que um arquivo deles, se existir, tira o do GROS."""
    F.sincronizar(quieto=True)
    d = raiz_falsa / "etc/apt/sources.list.d"
    assert "https://packages.microsoft.com/repos/code" in (d / "gros-vscode.sources").read_text()
    assert "downloads.claude.ai/claude-desktop/apt/stable" in (d / "gros-claude-desktop.sources").read_text()
    (d / "claude-desktop.list").write_text("### Managed by the claude-desktop package.\n"
                                           "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/claude-desktop-archive-keyring.asc] "
                                           "https://downloads.claude.ai/claude-desktop/apt/stable stable main\n")
    F.sincronizar(quieto=True)
    assert "gros-claude-desktop.sources" not in links(raiz_falsa) and "gros-claude-code.sources" in links(raiz_falsa)


def test_chave_trocada_nao_liga_o_repositorio(raiz_falsa):
    shutil.copy(CHAVEIROS / "gros-microsoft.asc", raiz_falsa / "usr/share/keyrings/gros-mozilla.asc")
    assert F.sincronizar(quieto=True) == 1
    assert "gros-mozilla.sources" not in links(raiz_falsa) and "gros-vscode.sources" in links(raiz_falsa)
    assert F.verificar() == 1 and F.estado() == 1


def test_chave_vencida_avisa(raiz_falsa):
    ros = next(r for r in F.repos_do_gros() if r["nome"] == "ros")
    assert F.conferir_chave(ros)[0] == "ok"
    exp = F.chaves((CHAVEIROS / "gros-ros.gpg").read_bytes())[0]["expira"]
    assert F.conferir_chave(ros, agora=exp - 30 * 86400)[0] == "aviso"
    nivel, msg = F.conferir_chave(ros, agora=exp + 1)
    assert nivel == "aviso" and "vencida" in msg


@pytest.mark.parametrize("texto", [None, "# desligado\n", "Types: deb\nURIs: https://packages.microsoft.com/repos/code\n"
                                   "Suites: stable\nComponents: main\nEnabled: no\n"], ids=["dev-null", "comentario", "enabled-no"])
def test_desligado_pelo_administrador_nao_e_defeito(raiz_falsa, capsys, texto):
    """O ADR 0007 ensina 'sudo ln -sf /dev/null .../gros-<nome>.sources'; arquivo comum no lugar do link também vale."""
    F.sincronizar(quieto=True)
    arq = raiz_falsa / "etc/apt/sources.list.d/gros-vscode.sources"
    arq.unlink()
    if texto is None:
        arq.symlink_to("/dev/null")
    else:
        arq.write_text(texto)
    capsys.readouterr()
    assert F.sincronizar() == 0                                                 # é o que o gatilho do dpkg roda
    saida = capsys.readouterr()
    assert saida.out == "" and saida.err == ""
    assert os.path.lexists(arq) and not F.nosso_link(str(arq))
    assert F.estado() == 0
    saida = capsys.readouterr().out
    assert "desligado pelo administrador" in saida and "DESLIGADO" not in saida
    assert F.estado(todos_ligados=True) == 1                                    # na ISO tem de estar tudo ligado
    capsys.readouterr()
    assert F.problemas() == 0 and capsys.readouterr().out == ""
    if shutil.which("apt-get"):
        r = apt_print_uris(arq.parent, raiz_falsa)
        assert r.returncode == 0 and "repos/code" not in r.stdout, r.stderr
    arq.unlink()
    F.sincronizar(quieto=True)
    assert links(raiz_falsa) == TODOS


def test_arquivo_so_com_enabled_no_para_o_apt_e_e_acusado(raiz_falsa, capsys):
    """O ADR 0007 ensinava isto até 22/12/2026. Sem o campo Types o apt recusa TODAS as fontes."""
    F.sincronizar(quieto=True)
    arq = raiz_falsa / "etc/apt/sources.list.d/gros-vscode.sources"
    arq.unlink()
    arq.write_text("Enabled: no\n")
    if shutil.which("apt-get"):
        assert "Malformed stanza" in apt_print_uris(arq.parent, raiz_falsa).stderr
    capsys.readouterr()
    assert F.sincronizar(quieto=True) == 0
    assert "Types" in capsys.readouterr().err
    assert F.estado() == 1 and "Types" in capsys.readouterr().out
    F.problemas()
    saida = capsys.readouterr().out
    assert saida.startswith("falha\tvscode") and "sudo ln -sf /dev/null /etc/apt/sources.list.d/gros-vscode.sources" in saida


def checagem_do_doctor(raiz, monkeypatch):
    """A checagem que o módulo repos põe no 'gros doctor', rodando o fontes desta árvore."""
    spec = importlib.util.spec_from_file_location("cli_repos", RAIZ / "tools/gros/cli/repos.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    gros = types.SimpleNamespace(LIB="/nao-existe")
    m.registrar(argparse.ArgumentParser().add_subparsers(), gros)
    monkeypatch.setenv("GROS_RAIZ", str(raiz))
    monkeypatch.setattr(m, "FONTES_DO_PACOTE", str(ARVORE / "usr/lib/gros/repos/fontes"))
    assert len(gros.CHECAGENS_EXTRAS) == 1
    return m, lambda: list(gros.CHECAGENS_EXTRAS[0]())


def test_doctor_ve_fonte_acrescentada_a_mao(raiz_falsa, monkeypatch, capsys):
    """Fonte igual posta à mão DEPOIS do gros-repos: nenhum gatilho roda e o apt para. O doctor tem de dizer."""
    _, doctor = checagem_do_doctor(raiz_falsa, monkeypatch)
    F.sincronizar(quieto=True)
    assert [e for e, _, _ in doctor()] == ["ok"]
    manual = raiz_falsa / "etc/apt/sources.list.d/mozilla.list"
    manual.write_text("deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main\n")
    (r,) = doctor()
    assert r[0] == "falha" and "mozilla.list" in r[2] and "sudo gros repos sincronizar" in r[2]
    capsys.readouterr()
    assert F.estado() == 1 and "sudo gros repos sincronizar" in capsys.readouterr().out
    if shutil.which("apt-get"):                                                 # é mesmo o que para o apt
        assert "Conflicting values set for option Signed-By" in apt_print_uris(manual.parent, raiz_falsa).stderr
    F.sincronizar(quieto=True)
    assert [e for e, _, _ in doctor()] == ["ok"]
    # a mesma chave: o apt não para, só avisa que está repetido
    manual.write_text("deb [signed-by=/usr/share/keyrings/gros-mozilla.asc] https://packages.mozilla.org/apt mozilla main\n")
    os.symlink("../../../usr/share/gros/repos/mozilla.sources", manual.parent / "gros-mozilla.sources")
    assert [e for e, _, _ in doctor()] == ["aviso"]


def test_doctor_ve_chave_errada_e_link_que_falta(raiz_falsa, monkeypatch):
    _, doctor = checagem_do_doctor(raiz_falsa, monkeypatch)
    F.sincronizar(quieto=True)
    (raiz_falsa / "etc/apt/sources.list.d/gros-ros.sources").unlink()
    (r,) = doctor()
    assert r[0] == "aviso" and "ros" in r[2] and "sudo gros repos sincronizar" in r[2]
    F.sincronizar(quieto=True)
    shutil.copy(CHAVEIROS / "gros-microsoft.asc", raiz_falsa / "usr/share/keyrings/gros-mozilla.asc")
    (r,) = doctor()
    assert r[0] == "falha" and "mozilla" in r[2]


def test_doctor_sem_o_gros_repos_fica_calado(raiz_falsa, monkeypatch):
    m, doctor = checagem_do_doctor(raiz_falsa, monkeypatch)
    monkeypatch.setattr(m, "FONTES_DO_PACOTE", "/nao-existe")
    assert doctor() == []


def test_doctor_nao_roda_o_fontes_de_quem_chama(raiz_falsa, tmp_path, monkeypatch):
    """O portão trata o doctor como leitura: GROS_FONTES não pode virar 'rode este arquivo'."""
    _, doctor = checagem_do_doctor(raiz_falsa, monkeypatch)
    F.sincronizar(quieto=True)
    trocado = tmp_path / "trocado.py"
    trocado.write_text(f"open({str(tmp_path / 'rodou')!r}, 'w')\n")
    monkeypatch.setenv("GROS_FONTES", str(trocado))
    assert [e for e, _, _ in doctor()] == ["ok"] and not (tmp_path / "rodou").exists()


def test_link_orfao_e_desfazer(raiz_falsa):
    F.sincronizar(quieto=True)
    d = raiz_falsa / "etc/apt/sources.list.d"
    os.symlink("../../../usr/share/gros/repos/velho.sources", d / "gros-velho.sources")
    F.sincronizar(quieto=True)
    assert not os.path.lexists(d / "gros-velho.sources")
    (d / "gros-alheio.sources").symlink_to("/etc/hostname")                       # link que não é nosso: fica
    assert F.desfazer() == 0
    assert links(raiz_falsa) == ["gros-alheio.sources"]


def test_cli_gros_repos(raiz_falsa, tmp_path):
    etc = tmp_path / "etc-gros"
    etc.mkdir()
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text())
    env = dict(os.environ, GROS_ETC=str(etc), GROS_RAIZ=str(raiz_falsa), XDG_CONFIG_HOME=str(tmp_path / "cfg"),
               GROS_FONTES=str(ARVORE / "usr/lib/gros/repos/fontes"))
    gros = [sys.executable, str(RAIZ / "tools/gros/gros")]
    r = subprocess.run(gros + ["repos", "verificar"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.count("ok ") == len(TODOS), r.stdout + r.stderr
    r = subprocess.run(gros + ["repos"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "DESLIGADO" in r.stdout                        # nada ligado ainda
    F.sincronizar(quieto=True)
    r = subprocess.run(gros + ["repos", "estado"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.count("ligado") == len(TODOS), r.stdout + r.stderr
