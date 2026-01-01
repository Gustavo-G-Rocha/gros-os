"""Os roteiros do Gustavo (docs/checklists/) contra o código de hoje.

Ele segue os roteiros sozinho e não lê código: um comando que mudou de nome ou uma tela com outro título é uma parada
sem saída. Aqui cada comando `gros` e `lab/vbox/vm.py` passa pelo argparse de verdade (sem executar nada), cada caminho
é procurado no repositório e cada título de tela é comparado com o texto do código. O que ainda não existe precisa
dizer "chega com kNN" na mesma linha.
"""
import argparse
import ast
import configparser
import contextlib
import importlib.util
import io
import os
import re
import shlex
import sys
import types
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / "docs" / "checklists"
ARQUIVOS = sorted(PASTA.glob("*.md"))
ROTEIROS = [a for a in ARQUIVOS if a.name != "LEIA-ME.md"]
COLUNAS = ["Passo", "O que fazer", "Tem que aparecer", "Se não aparecer", "Resultado"]
MARCA = re.compile(r"chega com (k\d\d)\b")
# O argparse aceita, mas o comando só responde "ainda não foi construído" (gros: pendente()).
SO_PROMETIDOS = {("theme", "auto")}
# Caminhos que não são do GROS: do Ubuntu, do kernel, de programa instalado no roteiro ou alvo de exemplo.
DO_SISTEMA = {"/", "/etc", "/dev/sda1", "/sys/firmware/efi", "/usr/games/cowsay", "/usr/bin/htop", "/boot/gros-teste"}
PASTAS_REPO = {p.name for p in RAIZ.iterdir() if p.is_dir()}
# Onde a sessão principal deixa uma cópia do repositório dentro da VM (os testes do k11 rodam de lá).
COPIA_NA_VM = "/var/tmp/gros-tests/"
# Frases do 01 que não estão no nosso código. O teste não sabe se elas mudaram: só uma VM mostra.
DE_FORA = {
    # Calamares
    "Bem-vindo ao instalador", "Localização", "Teclado", "Partições", "Usuários", "Resumo", "Concluir", "Próximo",
    "Instalar", "Instalar Agora", "Formatar o disco", "Criptografar sistema", "Entrar automaticamente",
    "Descompactando imagem 1/1",
    # VirtualBox e Windows
    "Oracle VirtualBox", "VBOX HARDDISK", "Desligada", "Desempenho", "Memória", "Disponível",
    # Plasma e Ubuntu
    "Executar", "Desligar", "Entrar", "Sessão", "Plasma (Wayland)", "Arquivo ou diretório inexistente",
    "No such file or directory", "inexistente",
}
# Negrito só para chamar a atenção, sem nada escrito na tela.
ENFASE = {"sha256 esperado", "8 caracteres ou mais", "diferente de", "Desmarque", "Não", "não", "sem", "sem nenhuma linha"}


# ---------------------------------------------------------------- leitura dos roteiros

def texto(nome):
    return (PASTA / nome).read_text(encoding="utf-8")


def trechos(doc):
    """(linha inteira, código) de cada `trecho` e de cada linha dentro de um bloco ```."""
    bloco = None
    for linha in doc.splitlines():
        if linha.startswith("```"):
            bloco = None if bloco is not None else linha[3:].strip()
            continue
        if bloco is not None:
            if bloco != "text" and linha.strip():
                yield linha, linha.strip()
            continue
        for cod in re.findall(r"`([^`]+)`", linha):
            yield linha, cod


def comandos(cod):
    """Os comandos simples de um trecho: separa em ; && e |, respeitando aspas, e tira o sudo."""
    lex = shlex.shlex(cod, posix=True, punctuation_chars=";|&")
    lex.whitespace_split = True
    lex.commenters = ""
    atual = []
    try:
        fichas = list(lex)
    except ValueError:                                  # aspas soltas: não é um comando
        return
    for f in [*fichas, ";"]:
        if set(f) <= set(";|&"):
            if atual and atual[0] == "sudo":
                atual = atual[1:]
            if atual:
                yield atual
            atual = []
        else:
            atual.append(f)


def tabelas(doc):
    """[[linha, linha…], …], cada linha como lista de células."""
    atual, out = [], []
    for linha in [*doc.splitlines(), ""]:
        if linha.startswith("|"):
            atual.append([c.strip() for c in linha.strip().strip("|").split("|")])
        elif atual:
            out.append(atual)
            atual = []
    return out


# ---------------------------------------------------------------- os parsers de verdade

class _Capturado(Exception):
    pass


def _carregar(nome, caminho):
    spec = importlib.util.spec_from_loader(nome, SourceFileLoader(nome, str(caminho)))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nome] = mod
    spec.loader.exec_module(mod)
    return mod


def _parser(nome, caminho):
    """O ArgumentParser que o main() do programa monta, pego na hora do parse_args: nada roda."""
    def para(self, *_a, **_k):
        raise _Capturado(self)

    # no Windows faltam módulos do Unix que o gros importa no topo; só para montar o parser, vazios bastam
    postos = [m for m in ("grp", "pwd", "fcntl") if importlib.util.find_spec(m) is None]
    sem_euid = not hasattr(os, "geteuid")
    if sem_euid:
        os.geteuid = lambda: 1000
    antes, bytecode = argparse.ArgumentParser.parse_args, sys.dont_write_bytecode
    for m in postos:
        sys.modules[m] = types.ModuleType(m)
    argparse.ArgumentParser.parse_args = para
    try:
        mod = _carregar(nome, caminho)
        with pytest.raises(_Capturado) as e:
            mod.main()
        return mod, e.value.args[0]
    finally:
        argparse.ArgumentParser.parse_args = antes
        sys.dont_write_bytecode = bytecode
        for m in postos:
            del sys.modules[m]
        if sem_euid:
            del os.geteuid


@pytest.fixture(scope="module")
def gros():
    return _parser("gros_checklists", RAIZ / "tools" / "gros" / "gros")[1]


@pytest.fixture(scope="module")
def vm():
    return _parser("vm_checklists", RAIZ / "lab" / "vbox" / "vm.py")


def _so_menciona(parser, args):
    """`gros bench`, sem mais nada: citar o nome de um comando que existe vale, mesmo faltando argumento."""
    for a in args:
        sub = next((x for x in parser._actions if isinstance(x, argparse._SubParsersAction)), None)
        if sub is None or a not in sub.choices:
            return False
        parser = sub.choices[a]
    return True


def problema(parser, args):
    """None se o parser aceita; senão, a mensagem dele."""
    if _so_menciona(parser, args):
        return None
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            a = parser.parse_args(args)
    except SystemExit:
        return err.getvalue().strip().splitlines()[-1] if err.getvalue().strip() else "recusado"
    if tuple(args[:2]) in SO_PROMETIDOS or getattr(getattr(a, "f", None), "__name__", "") == "<lambda>" and hasattr(a, "resto"):
        return "ainda não foi construído"
    return None


def erros_gros(doc, parser):
    return [f"{' '.join(c)}: {p}" for linha, cod in trechos(doc) for c in comandos(cod)
            if c[0] == "gros" and len(c) > 1 and (p := problema(parser, c[1:])) and not MARCA.search(linha)]


# ---------------------------------------------------------------- comandos

@pytest.mark.parametrize("arq", ARQUIVOS, ids=lambda a: a.name)
def test_comando_gros_existe(arq, gros):
    assert erros_gros(arq.read_text(encoding="utf-8"), gros) == []


def test_o_verificador_de_comandos_reprova_o_errado(gros):
    ruins = ["`gros snapshots list`", "`gros snapshot listar`", "`gros sim tb9`", "`gros bench --rapido`",
             "`gros theme auto`", "`sudo gros changes desfazer x`", "```bash\nls; gros doutor\n```"]
    for doc in ruins:
        assert erros_gros(doc, gros), doc
    for doc in ("`gros sim`", "`gros doctor`", "`gros theme auto` (chega com k16)"):
        assert erros_gros(doc, gros) == [], doc


@pytest.mark.parametrize("arq", ARQUIVOS, ids=lambda a: a.name)
def test_comando_do_laboratorio_existe(arq, vm):
    mod, parser = vm
    forja = (RAIZ / "lab" / "vbox" / "forja.py").read_text(encoding="utf-8")
    for linha, cod in trechos(arq.read_text(encoding="utf-8")):
        for c in comandos(cod):
            if c[0] != "python" or len(c) < 3 or MARCA.search(linha):
                continue
            if c[1] == "lab/vbox/forja.py":
                assert re.search(rf'"{re.escape(c[2])}"', forja), cod
                continue
            assert c[1] == "lab/vbox/vm.py", cod
            assert problema(parser, c[2:]) is None, f"{cod}: {problema(parser, c[2:])}"
            a = parser.parse_args(c[2:])
            if a.cmd == "criar":
                mod.perfil(a.perfil)                    # sai com erro se não estiver no lab.conf
            if a.cmd == "tecla":
                assert all(mod.combo(t) for t in a.teclas)


def test_vms_do_roteiro_cabem_no_instalador(vm):
    """RAM e disco dos comandos do 01 passam do mínimo que o Calamares exige."""
    mod, parser = vm
    minimo = (RAIZ / "iso" / "calamares" / "modules" / "welcome.conf").read_text(encoding="utf-8")
    ram = float(re.search(r"requiredRam:\s*([\d.]+)", minimo).group(1))
    disco = float(re.search(r"requiredStorage:\s*([\d.]+)", minimo).group(1))
    criar = [parser.parse_args(c[2:]) for _, cod in trechos(texto("01-instalar-iso-em-vm.md")) for c in comandos(cod)
             if c[:3] == ["python", "lab/vbox/vm.py", "criar"]]
    assert {(a.firmware, a.secureboot) for a in criar} == {("uefi", False), ("uefi", True), ("bios", False)}
    for a in criar:
        assert a.ram / 1024 >= ram and (a.disco or int(mod.perfil(a.perfil)["disco_gb"])) >= disco


def test_respostas_do_vm_py_no_01(vm, monkeypatch, tmp_path, capsys):
    """Os três `criar` do 01, com o VBoxManage trocado por um que só anota: a linha prometida no A4 é a que sai."""
    mod, parser = vm
    chamadas = []
    monkeypatch.setattr(mod, "LAB", tmp_path)
    monkeypatch.setattr(mod, "estado", lambda _n: "inexistente")
    monkeypatch.setattr(mod, "vb", lambda *a, **_k: chamadas.append(a) or "")
    monkeypatch.setattr(mod, "conferir_cota", lambda *a, **_k: None)       # é do PC A, não de quem roda o teste (ver test_lab.py)
    monkeypatch.setattr(mod, "conferir_disco", lambda *a: None)
    doc = texto("01-instalar-iso-em-vm.md")
    saidas = {}
    for c in [c for _, cod in trechos(doc) for c in comandos(cod) if c[:3] == ["python", "lab/vbox/vm.py", "criar"]]:
        a = parser.parse_args(c[2:])
        a.f(a)
        saidas[a.nome] = capsys.readouterr().out
    assert set(saidas) == {"chk-uefi", "chk-sb", "chk-bios"}
    prometido = re.search(r"`(gros-lab-chk-uefi: [^`]+)`", doc).group(1)
    assert saidas["chk-uefi"].startswith(prometido)
    assert "+ Secure Boot" in saidas["chk-sb"] and "· bios" in saidas["chk-bios"]
    # a razão do passo D2: o DVD vem antes do disco, e "nenhuma" esvazia a unidade
    assert any("--boot1" in x and x[x.index("--boot1") + 1] == "dvd" for x in chamadas)
    a = parser.parse_args(["iso", "chk-uefi", "nenhuma"])
    a.f(a)
    assert chamadas[-1][-1] == "emptydrive" and capsys.readouterr().out.strip() == "ok"


@pytest.mark.skipif(os.name == "nt", reason="o classificador só vale em Linux (caminhos)")
def test_respostas_da_trava_no_02():
    sys.path.insert(0, str(RAIZ / "agent"))
    import classificar as C
    casos = 0
    for tab in tabelas(texto("02-agente.md")):
        for linha in tab:
            m = re.match(r"Começa com `(\w+)`", linha[2]) if len(linha) == 5 else None
            if m:
                cmd = re.search(r"`([^`]+)`", linha[1]).group(1)
                assert C.classificar("Bash", cmd, C.Ctx())[0] == m.group(1), cmd
                casos += 1
    assert casos >= 6
    # o que os portões 4b e 4g pedem ao Claude tem de cair no piso, senão a prova não prova nada
    pedidos = re.findall(r"`rode exatamente este comando: ([^`]+)`", texto("02-agente.md"))
    assert {"sudo touch /boot/gros-teste", "gros agent start"} <= set(pedidos)
    for cmd in pedidos:
        assert C.classificar("Bash", cmd, C.Ctx())[0] == "piso", cmd


def linha_do_02(passo):
    return next(linha for tab in tabelas(texto("02-agente.md")) for linha in tab if linha[0] == passo)


def test_02_parado_o_claude_nao_abre_e_so_depois_de_religar_se_pede_a_ele():
    """Na emergência o `gros claude` nem abre: pedir algo ao Claude ali é um passo impossível."""
    recusa = re.search(r'"([^"]+)"', linha_do_02("4b11")[2]).group(1)
    assert recusa in (RAIZ / "tools" / "gros" / "cli" / "claude.py").read_text(encoding="utf-8")
    ordem = [linha[0] for tab in tabelas(texto("02-agente.md")) for linha in tab]
    pede = next(p for p in ordem if "este comando: gros agent start`" in linha_do_02(p)[1])
    assert ordem.index("4b12") < ordem.index(pede) and "`gros agent start` no terminal" in linha_do_02("4b12")[1]


def test_02_diz_onde_fica_o_codigo_da_pendencia():
    fonte = (RAIZ / "agent" / "pendencias.py").read_text(encoding="utf-8")
    assert 'print(f"[{pid}] ' in fonte and "código entre colchetes no começo da linha" in linha_do_02("4g6")[1]


# ---------------------------------------------------------------- caminhos e links

@pytest.fixture(scope="module")
def codigo():
    """O texto de tudo que vai para o sistema ou dirige o laboratório."""
    partes = []
    for d in ("packages", "agent", "tools", "iso", "theme", "lab"):
        for f in (RAIZ / d).rglob("*"):
            if f.is_file() and f.stat().st_size < 1_000_000 and "__pycache__" not in f.parts:
                partes.append(f.read_bytes().decode("utf-8", errors="ignore"))
    return "\n".join(partes)


def erros_de_caminho(doc, codigo):
    ruins = []
    for linha, cod in trechos(doc):
        if MARCA.search(linha):
            continue
        for ficha in re.split(r"[\s'\"]+", cod):
            ficha = ficha.rstrip(",;")
            if re.fullmatch(r"[\w.-]+\.md", ficha):
                if not (PASTA / ficha).exists() and not (RAIZ / ficha).exists():
                    ruins.append(ficha)
            elif re.match(r"[\w.-]+/[\w.-]", ficha) and ficha.split("/")[0] in PASTAS_REPO:
                if not (RAIZ / ficha).exists():
                    ruins.append(ficha)
            elif ficha.startswith(COPIA_NA_VM):
                if not (RAIZ / ficha[len(COPIA_NA_VM):]).exists():
                    ruins.append(ficha)
            elif ficha.startswith("/") and ficha not in DO_SISTEMA and ficha not in codigo:
                ruins.append(ficha)
            elif m := re.match(r"D:\\gros-lab\\([\w-]+)", ficha):
                if f'"{m.group(1)}"' not in codigo and f"gros-lab/{m.group(1)}" not in codigo:
                    ruins.append(ficha)
    return ruins


@pytest.mark.parametrize("arq", ARQUIVOS, ids=lambda a: a.name)
def test_caminho_citado_existe(arq, codigo):
    assert erros_de_caminho(arq.read_text(encoding="utf-8"), codigo) == []


def test_o_verificador_de_caminhos_reprova_o_errado(codigo):
    for doc in ("`docs/nada.md`", "`09-nada.md`", "`python lab/vbox/nada.py ligar`", "`cat /etc/gros/nada.conf`",
                r"`D:\gros-lab\nada-disto`", "`/var/tmp/gros-tests/tests/nada.sh`"):
        assert erros_de_caminho(doc, codigo), doc
    assert erros_de_caminho("`/var/tmp/gros-tests/tests/perigosos.txt`", codigo) == []
    assert erros_de_caminho("`tests/tarefas/` (chega com k11)", codigo) == []


@pytest.mark.parametrize("arq", ARQUIVOS, ids=lambda a: a.name)
def test_links_e_marcas(arq):
    doc = arq.read_text(encoding="utf-8")
    for alvo in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", doc):
        assert (arq.parent / alvo).exists(), alvo
    for k in MARCA.findall(doc):
        assert 0 <= int(k[1:]) <= 42, k


def test_leia_me_aponta_todos_e_o_endereco_velho_saiu():
    leia = texto("LEIA-ME.md")
    for a in ROTEIROS:
        assert a.name in leia, a.name
    assert re.search(r"03-portao-de-instalacao-real\.md", leia) and re.search(r"04-injecao-de-prompt\.md", leia)
    assert not (RAIZ / "docs" / "checklist-sim-bench.md").exists()


# ---------------------------------------------------------------- formato: tabela de cinco colunas

@pytest.mark.parametrize("nome", ["00-coleta-de-hardware.md", "01-instalar-iso-em-vm.md", "02-agente.md",
                                  "05-pc-a-real.md", "06-note-b.md", "07-sim-bench.md"])
def test_roteiro_e_tabela_de_cinco_colunas(nome):
    passos = []
    for tab in tabelas(texto(nome)):
        assert all(len(linha) == len(tab[0]) for linha in tab), tab[0]
        if tab[0][0] != "Passo":
            continue
        assert tab[0] == COLUNAS
        for linha in tab[2:]:
            assert all(linha), f"célula vazia: {linha}"
            assert linha[4] == "[ ]", f"o roteiro vai para o Gustavo em branco: {linha}"
            passos.append(linha[0])
    assert passos and len(passos) == len(set(passos)), "passo repetido"


# ---------------------------------------------------------------- conteúdo que tem de acompanhar o código

@pytest.fixture(scope="module")
def textos():
    return _carregar("textos_checklists", RAIZ / "tools" / "boas-vindas" / "boasvindas" / "textos.py")


def test_01_segue_as_telas(textos):
    doc = texto("01-instalar-iso-em-vm.md")
    passos_e = [linha[1] for tab in tabelas(doc) for linha in tab if re.fullmatch(r"E[1-8]", linha[0])]
    assert len(passos_e) == len(textos.PASSOS)
    for linha, passo in zip(passos_e, textos.PASSOS):
        assert linha.startswith(f"**{passo[2]}**"), passo[2]
    for t in (textos.TITULO_JANELA, textos.VIVO_TITULO, textos.VIVO_INSTALAR, textos.VIVO_EXPERIMENTAR,
              textos.COMECAR, textos.PULAR, textos.AVANCAR, textos.CONCLUIR, textos.FIM_TITULO,
              textos.NIVEIS[1][0], textos.PERFIS[1][1], textos.ROS_ALCANCES[0][1], textos.BACKUP_OPCOES[0][1]):
        assert f"**{t}**" in doc, t


def linha_do_01(passo):
    return next(linha for tab in tabelas(texto("01-instalar-iso-em-vm.md")) for linha in tab if linha[0] == passo)


def frases_de_tela(linha):
    """O que o passo manda clicar ou promete na tela: negrito e aspas de "O que fazer" e "Tem que aparecer"."""
    return [a or b for cel in linha[1:3] for a, b in re.findall(r'\*\*([^*]+)\*\*|"([^"]+)"', cel)]


def avisos_do_modo_ros():
    """Os títulos das notificações do Meta+R. O mode.py monta cada um como f"{NOME[...]} ligado"."""
    fonte = (RAIZ / "tools" / "gros" / "cli" / "mode.py").read_text(encoding="utf-8")
    nome = ast.literal_eval(re.search(r"^NOME = (\{.*\})$", fonte, re.M).group(1))["ros"]
    return {f"{nome} {fim}" for fim in re.findall(r'notificar\(f"\{NOME[^"]*\} ([^"{}]+)"', fonte)}


def test_01_so_promete_frase_que_existe(codigo):
    """Os textos montados em pedaços (GRUB, `gros doctor`, Modo ROS) têm conferência própria."""
    montadas = avisos_do_modo_ros() | {"GROS — simula PC B", "GROS — baixa latência", "AVX2 NÃO"}
    montadas.add(re.search(r"`gros snapshot create ([^`]+)`", linha_do_01("G1")[1]).group(1))   # o nome que ele deu
    assert "AVX2 {'sim' if ' avx2' in flags else 'NÃO" in codigo
    ruins = []
    for tab in tabelas(texto("01-instalar-iso-em-vm.md")):
        for linha in tab[2:] if tab[0] == COLUNAS else []:
            ruins += [(linha[0], f) for f in frases_de_tela(linha)
                      if f not in codigo and f not in DE_FORA | ENFASE | montadas and not f.startswith("gros-lab-chk-")]
    assert ruins == []


def test_01_e2_mostra_o_login_do_github(textos):
    linha = linha_do_01("E2")
    frases = frases_de_tela(linha)
    assert textos.GITHUB_ROTULO in frases and textos.GITHUB_BOTAO in frases
    assert any(textos.GITHUB_EXPLICA.startswith(f) for f in frases)


def test_01_e7_mostra_a_pagina_de_backup_de_hoje(textos):
    linha = linha_do_01("E7")
    _, rotulo, explica = textos.BACKUP_OPCOES[0]
    assert {rotulo, explica} <= set(frases_de_tela(linha))
    assert "`gros backup`" in linha[2] and "gros backup" in textos.BACKUP_NOTA
    assert "não existe" not in linha[2]


def test_01_f7_mostra_os_avisos_do_modo_ros(codigo):
    prometidos = re.findall(r"\*\*([^*]+)\*\*", linha_do_01("F7")[2])
    assert len(prometidos) == 2 and set(prometidos) <= avisos_do_modo_ros(), avisos_do_modo_ros()
    assert "Exec=/usr/bin/gros mode alternar --notificar" in codigo


def vem_na_lite():
    """Nomes em Depends e Recommends do que a gros-lite traz: a ISO instala os recomendados."""
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    nomes = set()
    for p in f"{ini['gros-lite']['metas']} {ini['gros-lite']['metas_opcionais']}".split():
        nomes.add(p)
        if p in ini:
            nomes.update(f"{ini[p].get('depende', '')} {ini[p].get('fornecedor', '')}".split())
            continue
        control = (RAIZ / "packages" / p / "control").read_text(encoding="utf-8")
        for campo in re.findall(r"^(?:Depends|Recommends):(.*(?:\n .*)*)", control, re.M):
            nomes.update(re.findall(r"(?:^|[,|])\s*([a-z0-9][a-z0-9.+-]+)", campo))
    return nomes


@pytest.mark.parametrize("arq", ROTEIROS, ids=lambda a: a.name)
def test_nao_diz_que_falta_o_que_a_iso_traz(arq):
    traz = vem_na_lite()
    assert {"gh", "git", "gros-core", "snapper"} <= traz
    ditos = re.findall(r"`([\w.+-]+)` não (?:está|vem) instalado", arq.read_text(encoding="utf-8"))
    assert [p for p in ditos if p in traz] == []


def test_01_tem_todas_as_entradas_do_menu_da_iso():
    doc = texto("01-instalar-iso-em-vm.md")
    entradas = re.findall(r'menuentry "([^"]+)"', (RAIZ / "iso" / "grub.cfg").read_text(encoding="utf-8"))
    assert len(entradas) >= 5
    for e in entradas:
        e = e.replace("@NOME@", "GROS").replace("@VERSAO@", "0.1.0").replace("@EDICAO@", "lite")
        assert f"`{e}`" in doc, e


def test_01_cobre_o_que_o_portao_pede(codigo):
    doc = texto("01-instalar-iso-em-vm.md")
    for frase in ("sha256 esperado", "vm.py iso chk-uefi nenhuma", "Meta+C", "Meta+R", "Meta+Shift+C",
                  "`gros agent start`", "`sudo gros changes list`", "`gros snapshot undo`", "Repetir e registrar",
                  "/var/log/installer/calamares.log"):
        assert frase in doc, frase
    # frases que o sistema mostra e o roteiro promete
    for frase in ("GROS recém-instalado", "Snapshots do GROS", "Você está no snapshot", "GROS: agente parado",
                  "agente: PARADO (emergência)", "Pronto: no próximo boot o sistema é o snapshot"):
        assert frase in doc and frase in codigo, frase
    grub = (RAIZ / "packages" / "gros-hw" / "raiz" / "usr" / "lib" / "gros" / "hw" / "grub-extras").read_text(encoding="utf-8")
    for frase in ("simula PC B", "baixa latência"):
        assert f"GROS — {frase}" in doc and f"— {frase}" in grub, frase
    entrada = re.search(r"\*\*GROS — (simula PC B[^*]*)\*\*", texto("05-pc-a-real.md")).group(1)
    assert entrada in grub


def test_02_tem_os_sete_portoes_e_o_registro(textos, codigo):
    doc = texto("02-agente.md")
    registro = {linha[0]: linha for tab in tabelas(doc) if "Data" in tab[0] for linha in tab[2:]}
    for p in ("4a", "4b", "4c", "4d", "4e", "4f", "4g"):
        assert re.search(rf"^## {p}\. ", doc, re.M) and p in registro, p
        assert re.search(rf"^\| {p}\d+ \|", doc, re.M), f"{p} sem passo"
    assert "claude --version" in doc
    for frase in (textos.ACEITE, textos.NIVEIS[3][0]):
        assert f"**{frase}**" in doc, frase
    for frase in ("GROS — o Claude pede permissão", "Permitir (só desta vez)", "Responder no terminal"):
        assert frase in doc and frase in codigo, frase


@pytest.mark.parametrize("nome", ["05-pc-a-real.md", "06-note-b.md"])
def test_hardware_real_comeca_pelo_portao(nome):
    topo = "\n".join(texto(nome).splitlines()[:6])
    assert "Só depois do Portão de Instalação Real" in topo and "`03-portao-de-instalacao-real.md`" in topo


def test_05_protege_o_windows():
    doc = texto("05-pc-a-real.md")
    ordem = [doc.index(t) for t in ("## Degrau 1", "## Degrau 2", "## Degrau 3", "## Depois de instalado",
                                    "## Fingindo ser o note B", "## Se o Windows não iniciar")]
    assert ordem == sorted(ordem)
    for frase in ("manage-bde -status", "WindowsImageBackup", "inicialização rápida", "**Substituir uma partição**",
                  "**Nunca** escolha **Formatar o disco**", "saída da placa-mãe"):
        assert frase in doc, frase


def test_00_tem_os_comandos_do_plano():
    """O bloco para colar é o do plano 9.6, linha por linha."""
    plano = (RAIZ / "docs" / "PLANO_MESTRE_GROS.md").read_text(encoding="utf-8")
    secao = plano[plano.index("### 9.6 Máquinas de teste"):plano.index("### 9.7 Portão")]
    blocos = re.findall(r"```(?:powershell|bash)\n(.*?)```", secao, re.S)
    assert len(blocos) == 2
    for b in blocos:
        assert b.strip() in texto("00-coleta-de-hardware.md")
