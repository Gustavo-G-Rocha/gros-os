"""Os guias do Gustavo não podem mentir. O que é conferido contra o repositório: caminho, alvo do make, subcomando do
`gros`, subcomando e opção dos scripts do laboratório e do iso/construir.sh, variável GROS_* da forja, estado e prova dos
portões e dos spikes, número de decisão. O resto do texto (o que cada coisa faz) é revisão de gente.

Coisa que ainda não existe é citada como `nome` (chega com kNN), colado, e só essa forma escapa da conferência.
"""
import configparser
import glob
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
PLANO = RAIZ / "docs/PLANO_MESTRE_GROS.md"
PORTOES = RAIZ / "docs/portoes.md"
PIR = RAIZ / "docs/checklists/03-portao-de-instalacao-real.md"
SPIKES = RAIZ / "docs/spikes.md"
DECISOES = RAIZ / "docs/DECISOES.md"
PROPOSTA = RAIZ / "docs/propostas/claude-settings-construcao.json"
DOCS = [DECISOES, PORTOES, PIR, SPIKES, RAIZ / "docs/COMO-CONTINUAR.md", RAIZ / "README.md", RAIZ / "forja/LEIA-ME.md",
        PROPOSTA.with_suffix(".md")]
TOPO = "agent|docs|externos|forja|iso|lab|mime|packages|ros|tests|theme|tools"
IDS = [f"F{i}" for i in range(7)] + [f"4{c}" for c in "abcdefg"] + [f"PIR-{i}" for i in range(1, 11)]
ORDEM = [*IDS[:5], *IDS[7:14], *IDS[5:7], *IDS[14:]]      # F0 a F4, 4a a 4g, F5, F6, PIR


def texto(p):
    return p.read_text(encoding="utf-8")


def tabela(p, primeira):
    """Linhas da tabela cujo cabeçalho começa por `primeira`, como dicionários."""
    linhas, cab, achou = [], None, []
    for linha in texto(p).splitlines():
        if not linha.startswith("|"):
            cab = None
            continue
        cel = [c.strip() for c in linha.strip().strip("|").split("|")]
        if cab is None:
            cab = cel
            achou.append(cel[0])
        elif cab[0] == primeira and not re.fullmatch(r"[-: ]+", cel[0] or "x"):
            assert len(cel) == len(cab), f"{p.name}: linha com {len(cel)} células, o cabeçalho tem {len(cab)}: {linha[:90]}"
            linhas.append(dict(zip(cab, cel)))
    assert primeira in achou, f"{p.name}: não achei a tabela que começa por {primeira!r}"
    return linhas


def plano_liso():
    return re.sub(r"\s+", " ", texto(PLANO).replace("**", "").replace("`", ""))


# ------------------------------------------------------------------ caminhos e comandos citados

def sem_futuro(t):
    return re.sub(r"`[^`\n]+` \(chega com k\d\d\)", "", t)


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_caminho_citado_existe(doc):
    t = sem_futuro(texto(doc))
    # o que é endereço dentro da forja, da VM ou do laboratório não é caminho do repositório
    citados = set(re.findall(rf"(?<![\w/~.:-])((?:{TOPO})/[\w./*<>-]*[\w*/])", t))
    faltam = [c for c in sorted(citados) if not glob.glob(str(RAIZ / c))]
    for alvo in re.findall(r"\]\(([^)#\s]+)", t):
        if not re.match(r"https?:", alvo) and not (doc.parent / alvo).exists():
            faltam.append(alvo)
    assert not faltam, f"{doc.name} cita o que não existe: {faltam}"


def test_a_conferencia_de_caminho_pega_um_errado(tmp_path):
    ruim = tmp_path / "x.md"
    ruim.write_text("veja `docs/nao-existe.md`", encoding="utf-8")
    with pytest.raises(AssertionError):
        test_caminho_citado_existe(ruim)
    ruim.write_text("veja `docs/nao-existe.md` (chega com k99)", encoding="utf-8")
    test_caminho_citado_existe(ruim)


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_alvo_do_make_existe(doc):
    alvos = set()
    for mk in [RAIZ / "Makefile", *RAIZ.glob("mk/*.mk")]:
        alvos |= set(re.findall(r"^([a-z][\w-]*):(?!=)", texto(mk), re.M))
    usados = set()
    for linha in re.findall(r"(?:`|'|^|\bsudo |&& |lock )make ([a-z][a-z -]*)", sem_futuro(texto(doc)), re.M):
        usados |= set(linha.split("  ")[0].split())
    assert usados <= alvos, f"{doc.name} manda rodar make {sorted(usados - alvos)}, que não existe"


@pytest.mark.skipif(sys.platform == "win32", reason="o gros só roda no Linux")
def test_subcomando_do_gros_existe():
    vistos = {}
    for doc in DOCS:
        for a, b in re.findall(r"`(?:sudo )?gros ([a-z][\w-]*)(?: ([a-z][\w-]*))?[^`\n]*`", sem_futuro(texto(doc))):
            vistos.setdefault((a, b), doc.name)
    assert vistos, "a expressão deixou de achar os comandos do gros"
    ajuda = {}
    for (a, b), doc in vistos.items():
        if a not in ajuda:
            r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), a, "--help"], capture_output=True, text=True)
            assert r.returncode == 0, f"{doc}: `gros {a}` não existe\n{r.stderr}"
            ajuda[a] = r.stdout
        # `gros install NOME`: o segundo termo só é conferido quando o comando tem lista fechada de opções
        if b and re.search(r"\{[^}]+\}", ajuda[a]):
            assert re.search(rf"\b{re.escape(b)}\b", ajuda[a]), f"{doc}: `gros {a} {b}` não existe"


# ------------------------------------------------------------------ scripts do laboratório e da ISO

def interface(script):
    """O que o script aceita, lido do texto dele: (subcomandos, {opção: valores aceitos ou None})."""
    t = texto(script)
    if script.suffix == ".sh":
        if script.name == "construir.sh":
            etapas = re.search(r'^ETAPAS="([^"]+)"', t, re.M).group(1).split()
            return {"lite", "full"}, {o: etapas for o in re.findall(r"^\s+(--\w+)\)", t, re.M)}
        return set(re.findall(r"^    (\w+)\)", t, re.M)), {}
    if "opcoes(ap)" in t:                                       # as opções comuns moram no roteiro.py
        t += texto(script.with_name("roteiro.py"))
    for modulo in ("agente_comum", "desktop_comum"):            # e as dos roteiros caso-*.py, nestes dois
        if f"from {modulo} import" in t or f"import {modulo}" in t:
            t += texto(script.with_name(modulo + ".py"))
    if "comum.analisador(" in t:                                # os subcomandos dos dois vm.py moram no vm_comum.py
        comum = texto(RAIZ / "lab/vm_comum.py")
        nomes = re.findall(r'novo\("([\w-]+)"', comum) + [n for g in re.findall(r"for nome in \(([^)]*)\):", comum) for n in re.findall(r'"([\w-]+)"', g)]
        assert "ligar" in nomes and "shell" in nomes, "mudou o jeito de declarar os subcomandos no vm_comum.py"
        return set(nomes), {o: re.findall(r'"([^"]+)"', v) or None
                            for o, v in re.findall(r'add_argument\("(--[\w-]+)"(?:, choices=\[([^\]]*)\])?', comum)}
    # ("nome", função) é linha da tabela de subcomandos do vm.py; passo("nome", função) é chamada, não subcomando
    subs = set(re.findall(r'cmd == "([\w-]+)"|add_parser\("([\w-]+)"|(?<!\w)\("([\w-]+)", [a-z_]+\)', t))
    opcoes = {o: re.findall(r'"([^"]+)"', v) or None
              for o, v in re.findall(r'add_argument\("(--[\w-]+)"(?:, choices=\[([^\]]*)\])?', t)}
    return {next(filter(None, s)) for s in subs}, opcoes


def comandos_errados(t):
    """Citações, em bloco de código ou entre crases, que o script citado recusaria."""
    scripts = {p.name: p for p in [*(RAIZ / "lab/vbox").glob("*.py"), RAIZ / "lab/vbox/forja.sh", RAIZ / "iso/construir.sh"]}
    fora, blocos = [], re.findall(r"```\w*\n(.*?)```", t, re.S)
    trechos = [l for b in blocos for l in b.splitlines()] + re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", t, flags=re.S))
    vistos = 0
    for trecho in trechos:
        m = re.search(rf"(?:^|[\s/])({'|'.join(map(re.escape, scripts))})(?: (.*))?$", re.sub(r"\s+# .*", "", trecho).strip())
        if not m or not m.group(2):
            continue
        vistos += 1
        # dentro de um argumento entre aspas ('mcp=caso-mcp.py --vm inst') sobra a aspa que fecha
        cita = m.group(2) if (m.group(2).count("'") + m.group(2).count('"')) % 2 == 0 else m.group(2).rstrip("'\"")
        script, args = scripts[m.group(1)], shlex.split(cita)
        subs, opcoes = interface(script)
        if script.name == "forja.sh" and args[0] == "iso":          # o resto vai para o construir.sh
            args = args[1:]
            subs, opcoes = interface(scripts["construir.sh"])
        # "ligar | desligar | estado": cada um é um subcomando
        pedidos = [args[0], *(args[i + 1] for i, a in enumerate(args[:-1]) if a == "|")]
        ruim = [p for p in pedidos if subs and p not in subs]
        for i, a in enumerate(args):
            if a.startswith("--"):
                valor = args[i + 1] if i + 1 < len(args) else ""
                if a not in opcoes:
                    ruim.append(a)
                elif opcoes[a] and valor not in opcoes[a]:
                    ruim.append(f"{a} {valor}")
        if ruim:
            fora.append(f"{trecho.strip()}: {ruim}")
    return fora, vistos


def test_comando_do_laboratorio_e_da_iso_existe():
    total = 0
    for doc in DOCS:
        errados, vistos = comandos_errados(sem_futuro(texto(doc)))
        assert not errados, f"{doc.name}: {errados}"
        total += vistos
    assert total >= 20, "a expressão deixou de achar os comandos"


@pytest.mark.parametrize("certo, errado", [
    ("python lab/vbox/testar-iso.py ISO --secureboot", "python lab/vbox/testar-iso.py ISO --bootseguro"),
    ("python lab/vbox/testar-iso.py ISO --firmware bios", "python lab/vbox/testar-iso.py ISO --firmware legado"),
    ("python lab/vbox/instalar-iso.py ISO --nome inst", "python lab/vbox/instalar-iso.py ISO --bootseguro"),
    ("python lab/vbox/testar-rollback.py inst --manter", "python lab/vbox/testar-rollback.py inst --firmware uefi"),
    ("forja.py pausar", "forja.py parar"),
    ("python lab/vbox/forja.py ligar | estado", "python lab/vbox/forja.py ligar | parar"),
    ("python lab/vbox/vm.py destruir x", "python lab/vbox/vm.py apagar x"),
    ("bash lab/vbox/forja.sh rodar DIR 'make teste'", "bash lab/vbox/forja.sh testar DIR"),
    ("bash lab/vbox/forja.sh iso lite --refazer gros", "bash lab/vbox/forja.sh iso lite --refazer grosso"),
    ("sudo iso/construir.sh full --ate vivo", "sudo iso/construir.sh media"),
])
def test_a_conferencia_de_comando_pega_um_errado(certo, errado):
    for forma in ("`{}`", "```bash\n   {}   # comentário\n```"):
        assert comandos_errados(forma.format(certo)) == ([], 1)
        assert comandos_errados(forma.format(errado))[0], errado


SO_OS_TESTES_TROCAM = {"GROS_VAGA", "GROS_TESTADOS", "GROS_PONTE", "GROS_PONTE_PRAZO", "GROS_PONTE_PAUSA"}


def padroes_da_forja():
    """{variável: valores padrão que os scripts usam}; "" quer dizer que ela nasce vazia."""
    achados, citadas = {}, set()
    for arq in ("lab/vbox/forja.py", "lab/vbox/forja.sh", "forja/vaga.sh", "forja/flock", "forja/make", "forja/pelo-github",
                "forja/ponte.py", "forja/preparar-vm.sh"):
        t = texto(RAIZ / arq)
        pares = re.findall(r'environ\.get\("(GROS_\w+)", "([^"]*)"\)', t) + re.findall(r"\$\{(GROS_\w+):-([^}$]*)\}", t)
        pares += re.findall(r"echo '(GROS_\w+)=([^']*)'", t)
        pares += [(v, x) for v, a, b in re.findall(r"\$\{(GROS_\w+):-\$\(cat (\S+) .*?echo (\w+)\)", t) for x in (a, b)]
        pares += [(v, "lab/lab.conf") for v in re.findall(r'environ\.get\("(GROS_\w+)"\) or TAMANHO', t)]
        for v, padrao in pares:
            achados.setdefault(v, set()).add(padrao)
        citadas |= set(re.findall(r"GROS_[A-Z_]+", t))
    assert not citadas - SO_OS_TESTES_TROCAM - set(achados), "variável citada num script da forja sem padrão que eu saiba ler"
    return {v: x for v, x in achados.items() if v not in SO_OS_TESTES_TROCAM}


def test_variaveis_da_forja_com_o_padrao_dos_scripts():
    tabela_ = {l["Variável"].strip("`"): l["Padrão"] for l in tabela(RAIZ / "forja/LEIA-ME.md", "Variável")}
    padroes = padroes_da_forja()
    assert set(tabela_) == set(padroes), "a tabela Variáveis do forja/LEIA-ME.md não acompanha os scripts da forja"
    for v, valores in padroes.items():
        for x in valores:
            assert (f"`{x}`" if x else "vazio") in tabela_[v], f"{v}: o guia diz {tabela_[v]}, o script usa {x or 'vazio'}"


@pytest.mark.parametrize("nome", ["README.md", "docs/COMO-CONTINUAR.md"])
def test_guia_nao_tem_contagem_escrita_a_mao(nome):
    achado = re.findall(r"\d[\d./]* (?:casos|pacotes|testes|metapacotes)\b|\b\d{3}/\d{3}\b", texto(RAIZ / nome))
    assert not achado, f"{nome}: número que envelhece sozinho: {achado}"


# ------------------------------------------------------------------ quadro dos portões

def test_portoes_tem_todos_os_ids_na_ordem():
    assert [l["id"] for l in tabela(PORTOES, "id")] == ORDEM


def verdes_cedo_demais(estados):
    """Linha que resume outras só fica verde depois delas: F4 resume 4a a 4g, PIR-1 resume todas as fases."""
    partes = {"F4": IDS[7:14], "PIR-1": IDS[:14]}
    return [i for i, ps in partes.items() if estados[i] == "verde" and any(estados[p] != "verde" for p in ps)]


def test_portoes_resumo_so_fica_verde_com_as_partes():
    assert not verdes_cedo_demais({l["id"]: l["estado"] for l in tabela(PORTOES, "id")})
    tudo = dict.fromkeys(IDS, "verde")
    assert not verdes_cedo_demais(tudo)
    assert verdes_cedo_demais({**tudo, "4d": "gustavo"}) == ["F4", "PIR-1"]
    assert verdes_cedo_demais({**tudo, "F2": "parcial"}) == ["PIR-1"]


def test_portoes_cabecalho_e_estado():
    for l in tabela(PORTOES, "id"):
        assert list(l) == ["id", "criterio", "estado", "prova", "quem"]
        assert l["estado"] in ("verde", "parcial", "vermelho", "gustavo"), l
        assert l["quem"], f"{l['id']}: sem quem destrava"


def test_portoes_criterio_e_o_do_plano():
    plano = plano_liso()
    for l in tabela(PORTOES, "id"):
        assert l["criterio"].replace("`", "") in plano, f"{l['id']}: o critério não é o texto do plano"


def test_portoes_prova_existe():
    for l in tabela(PORTOES, "id"):
        provas = [p.strip() for p in l["prova"].split(",")]
        if provas == ["falta"]:
            assert l["estado"] == "vermelho", f"{l['id']} está {l['estado']} sem prova"
            continue
        for p in provas:
            assert (RAIZ / p).exists(), f"{l['id']}: a prova {p} não existe"


def test_checklist_do_pir_bate_com_o_quadro():
    quadro = {l["id"]: l["estado"] for l in tabela(PORTOES, "id")}
    itens = tabela(PIR, "Nº")
    assert [i["Nº"] for i in itens] == [str(n) for n in range(1, 11)]
    for i in itens:
        assert i["Estado"] == quadro[f"PIR-{i['Nº']}"], f"item {i['Nº']}: o checklist e o quadro discordam"
        assert all(i.values()), f"item {i['Nº']} com célula vazia"


# ------------------------------------------------------------------ spikes

def test_spikes_completos_e_com_evidencia():
    linhas = tabela(SPIKES, "id")
    assert [l["id"] for l in linhas] == [*"ABCDEFGHIJKLMN", "S1", "S2", "S3", "S4"]
    for l in linhas:
        assert all(l.values()), f"{l['id']}: célula vazia"
        assert l["Estado"] in ("respondido", "parcial", "falta"), l["id"]
        if l["Evidência"] == "falta":
            assert l["Estado"] != "respondido", f"{l['id']} respondido sem evidência"
        else:
            for p in l["Evidência"].split(","):
                assert (RAIZ / p.strip()).exists(), f"{l['id']}: {p.strip()} não existe"


# ------------------------------------------------------------------ decisões

def decisoes():
    return [l for l in tabela(DECISOES, "Nº") if "A (recomendo)" in l]


def decididas():
    return [l for l in tabela(DECISOES, "Nº") if "Decisão" in l]


def test_decidida_diz_quando_e_como_esta():
    linhas = decididas()
    assert linhas
    for l in linhas:
        assert all(l.values()), f"decisão {l['Nº']}: célula vazia"
        assert re.match(r"\d{2}/\d{2}/\d{4}\b", l["Data"]), f"decisão {l['Nº']}: sem data"
        assert re.match(r"(feito|falta|vale|k\d\d)\b", l["Como está"]), f"decisão {l['Nº']}: {l['Como está']}"


def test_ninguem_espera_por_decisao_ja_tomada():
    """Um agente que lê "decisão pendente do Gustavo" para o trabalho. O que ainda é dele é citado pelo número."""
    espera = re.compile(r"(?:decisão|decisões|escolha) pendentes? (?:do|com o|para o) Gustavo|aguarda decisão do Gustavo|"
                        r"em aberto \(Gustavo", re.I)
    lidos = [*(RAIZ / "docs/adr").glob("*.md"), RAIZ / "packages/metapacotes.ini", RAIZ / "tools/ros-deb/LEIA-ME.md", *DOCS]
    fora = [f"{p.name}: {m.group()}" for p in lidos for m in espera.finditer(re.sub(r"\s+", " ", texto(p)))]
    assert not fora, fora
    abertas = {l["Nº"] for l in decisoes()}
    parte = texto(RAIZ / "docs/COMO-CONTINUAR.md").split("## 1. ")[1].split("## 2. ")[0]
    pedidas = {n for item in re.findall(r"^\d+\. (.*(?:\n   .*)*)", parte, re.M)
               for f in re.findall(r"decis(?:ão|ões) (\d+(?:(?:, | e )\d+)*)", item) for n in re.findall(r"\d+", f)}
    assert pedidas == abertas, "a lista do que é seu no COMO-CONTINUAR.md não é a das decisões abertas"


def test_decisoes_se_respondem_com_numero_e_letra():
    linhas = decisoes()
    numeros = [int(l["Nº"]) for l in linhas]
    fechadas = [int(l["Nº"]) for l in decididas()]
    assert len(set(numeros + fechadas)) == len(numeros + fechadas), "número repetido"
    assert sorted(numeros + fechadas) == list(range(1, max(numeros + fechadas) + 1)), "um número sumiu"
    for l in linhas:
        assert all(l.values()), f"decisão {l['Nº']}: célula vazia"
        assert re.search(rf"(?<![\w/])(?:{TOPO})/|`distro.conf`", l["Onde"]), f"decisão {l['Nº']}: sem lugar no repositório"


def test_adr_aponta_para_decisao_que_existe():
    numeros = {l["Nº"] for l in tabela(DECISOES, "Nº")}
    citadas = 0
    for adr in sorted((RAIZ / "docs/adr").glob("*.md")):
        t = re.sub(r"\s+", " ", texto(adr))
        assert not re.search(r"decis(?:ão|ões) abaixo", t), f"{adr.name}: aponta para uma decisão que não está lá"
        soltas = set(re.findall(r"decis(?:ão|ões) (?:nº )?(\d+)", t))
        assert soltas <= numeros, f"{adr.name}: decisão {sorted(soltas - numeros)} não existe"
        for frase in re.findall(r"decis(?:ão|ões) (nº [^.]*?)(?:de|do) `docs/DECISOES\.md`", t):
            for a, b in re.findall(r"(\d+) a (\d+)", frase):
                assert {str(n) for n in range(int(a), int(b) + 1)} <= numeros, f"{adr.name}: {frase}"
            ns = re.findall(r"(?:nº |, | e )(\d+)\b", re.sub(r"\([^)]*\)", "", frase))
            assert ns and set(ns) <= numeros, f"{adr.name}: decisão {ns} não existe"
            citadas += 1
    assert citadas >= 10


def test_decisao_citada_nos_guias_existe():
    numeros = {l["Nº"] for l in tabela(DECISOES, "Nº")}
    for doc in DOCS:
        for frase in re.findall(r"decis(?:ão|ões) (\d+(?:(?:, | e | a )\d+)*)", texto(doc)):
            assert set(re.findall(r"\d+", frase)) <= numeros, f"{doc.name}: decisão {frase} não existe"


# ------------------------------------------------------------------ apêndice J

def bloco(antes, linguagem):
    t = texto(PLANO)
    return re.search(rf"```{linguagem}\n(.*?)```", t[t.index(antes):], re.S).group(1)


def test_wsl_conf_e_o_do_plano():
    def ler(t):
        c = configparser.ConfigParser(inline_comment_prefixes="#")
        c.read_string(t)
        return {s: dict(c[s]) for s in c.sections()}
    assert ler(texto(RAIZ / "forja/wsl.conf")) == ler(bloco('`/etc/wsl.conf` da distro', "ini"))


def test_proposta_tem_as_regras_do_plano_e_as_do_windows():
    proposta = json.loads(texto(PROPOSTA))
    assert list(proposta) == ["permissions"] and list(proposta["permissions"]) == ["deny"], "a proposta só nega, não libera"
    regras = proposta["permissions"]["deny"]
    assert len(regras) == len(set(regras))
    plano = json.loads(bloco("Trava do Claude da forja", "json"))["permissions"]["deny"]
    assert set(plano) <= set(regras), f"falta do plano: {set(plano) - set(regras)}"
    for p in ("//**/.ssh/**", "//**/.gnupg/**", "//**/.env"):
        assert f"Read({p})" in regras


def recusa(ferramenta, comando):
    """Imita a comparação descrita em code.claude.com/docs/en/permissions: `*` vale qualquer texto, " *" no fim também vale o
    comando sozinho, e no PowerShell maiúscula não conta. Não substitui o teste no Claude Code."""
    for regra in json.loads(texto(PROPOSTA))["permissions"]["deny"]:
        nome, padrao = re.fullmatch(r"(\w+)\((.*)\)", regra).groups()
        if nome != ferramenta:
            continue
        er = ".*".join(map(re.escape, padrao.split("*")))
        if padrao.endswith(" *") and padrao.count("*") == 1:
            er = re.escape(padrao[:-2]) + "( .*)?"
        if re.fullmatch(er, comando, re.S | (re.I if nome == "PowerShell" else 0)):
            return True
    return False


@pytest.mark.parametrize("comando", [
    "format D: /q", "format.com D: /q", "cmd /c format D: /q", 'cmd.exe /c "format D: /q"', "cmd /c format.com D:",
    "diskpart", "diskpart /s x.txt", "diskpart.exe /s x.txt", "cmd /c diskpart /s x.txt", "bcdedit /set x", "cmd /c bcdedit",
    "manage-bde -status", "cmd /c manage-bde -off C:", "VBoxManage internalcommands createrawvmdk -filename x",
    "VBoxManage createmedium disk --filename x --variant RawDisk", r"VBoxManage storageattach v --medium \\.\PhysicalDrive0",
])
def test_proposta_recusa_disco_no_bash_e_no_powershell(comando):
    assert recusa("Bash", comando) and recusa("PowerShell", comando)


def test_proposta_recusa_as_formas_de_uma_ferramenta_so():
    for c in ("Format-Volume", "Clear-Disk", "Initialize-Disk", "New-Partition", "Remove-Partition",
              "Resize-Partition", "Set-Partition"):
        assert recusa("PowerShell", f"{c} -DiskNumber 1") and recusa("PowerShell", c.lower())
        for casca in ("powershell", "powershell.exe", "pwsh"):
            assert recusa("Bash", f'{casca} -Command "{c} -DiskNumber 1"')
    for c in ("dd if=x of=y", "mkfs.ext4 x", "parted x", "wipefs -a x", "sgdisk x", "cmd //c format D: /q",
              "powershell -c diskpart", "podman run --rm --privileged x"):
        assert recusa("Bash", c), c
    assert recusa("PowerShell", "FORMAT D: /q")


def test_proposta_nao_atrapalha_o_dia_a_dia():
    for c in ("git format-patch -1", "git log --format=%H", "VBoxManage list vms", "python lab/vbox/forja.py ligar",
              "bash lab/vbox/forja.sh rodar k24 'make teste'", "cmd /c dir", 'powershell -Command "Get-Date -Format HH:mm"'):
        assert not recusa("Bash", c), c
    for c in ("Get-Date -Format HH:mm", "Get-Process | Format-Table", "Format-Table Name", "Format-List",
              "Get-Disk", "Get-Partition"):
        assert not recusa("PowerShell", c), c
