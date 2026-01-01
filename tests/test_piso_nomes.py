"""Nome escondido, curinga e caminho parcial no piso fixo (agent/classificar.py, ADR 0003).

Os casos de linha única estão em tests/perigosos.txt. Aqui fica o que precisa de mais: script lido do disco, tabulação
e quebra de linha de verdade, o bash real como gabarito, a árvore dos pacotes e o tempo de análise.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "agent"))
import classificar as C  # noqa: E402


def classe(cmd, **kw):
    return C.classificar("Bash", cmd, C.Ctx(**kw))[0]


def roda_script(conteudo, cmd="bash x.sh"):
    return C.classificar("Bash", cmd, C.Ctx(cwd="/home/usuario/ws", ler=lambda p: conteudo))[0]


# ------------------------------------------------------------------ script lido do disco

@pytest.mark.parametrize("conteudo", [
    'run() { echo "+ $*"; "$@"; }\nrun make -j4\n',
    'PYTHON=${PYTHON:-python3}\n"$PYTHON" -m build\n',
    'exec "$(dirname "$(readlink -f "$0")")/../abrir-gui" gz "$@"\n',
    '$CC -c x.c -o x.o\n"${cmd[@]}"\n',
    'eval "$amb"\nwhile read -r l; do echo "$l"; done <<<"$x"\nexec 9>"/tmp/trava.$i"\n',
    'V["$(basename "$d")"]=1\n[[ "$v" =~ ^([0-9]+)\\.([0-9]+)$ ]] && echo ok\n',
])
def test_script_comum_com_nome_em_variavel_nao_e_piso(conteudo):
    """Dentro de um script, sem root, "$PYTHON x.py" é rotina: segue 'outro' (o portão também não lê os .py)."""
    assert roda_script("#!/bin/bash\n" + conteudo) == "outro"


@pytest.mark.parametrize("conteudo", [
    'for g in gros; do $g agent level 3; done\n',
    'read -r g < nome; $g agent level 3\n',
    'read -r g < nome; $g -c "gros agent level 3"\n',
    '/usr/bin/gro? agent level 3\n',
    'sudo "$@"\n',                                  # como root, comando que o portão não lê
    'S=sudo\n$S $X\n',
    'g() { "$@"; }\ng gros agent level 3\n',
    '/usr/sbin/mkf?.ext4 /dev/sda1\n',
])
def test_script_que_esconde_o_nome_e_piso(conteudo):
    assert roda_script("#!/bin/bash\n" + conteudo) == "piso"


def test_script_com_argumentos_que_sao_um_comando():
    assert roda_script('"$@"\n', "bash x.sh gros agent level 3") == "piso"
    assert roda_script('"$@"\n', "bash x.sh make teste") == "outro"


def test_nenhum_script_do_repositorio_estoura_a_analise():
    """Erro ao classificar nega: um erro de programação aqui apareceria como piso em script comum."""
    vistos = 0
    for arq in subprocess.run(["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True).stdout.splitlines():
        p = RAIZ / arq
        if not p.is_file() or p.stat().st_size > 150_000:
            continue
        try:
            texto = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if re.match(r"#!.*\b(ba|da)?sh\b", texto):
            _, motivo = C.classificar("Bash", "bash x.sh", C.Ctx(ler=lambda _p, t=texto: t))
            assert "erro ao classificar" not in motivo, arq
            vistos += 1
    assert vistos > 30


# ------------------------------------------------------------------ here-doc

def test_here_doc_com_tabulacao_e_aspas_soltas():
    assert classe("cat <<-FIM > x\n\tdon't\n\tFIM\ngros agent level 3") == "piso"
    assert classe("cat <<'A' <<\"B\"\nit's\nA\nnão é \"\nB\ngros agent level 3") == "piso"
    assert classe("cat <<FIM\n$(gros agent level 3)\nFIM") == "piso"            # sem aspas no FIM, o shell executa
    assert classe("cat <<<oi\ngros agent level 3") == "piso"
    assert classe("echo $((1<<2))\ngros agent level 3\n2") == "piso"


def test_cd_dentro_do_here_doc_nao_muda_a_pasta_da_linha():
    assert classe("cd /etc\ncat <<FIM > /dev/null\ncd /tmp\nFIM\nsudo rm -rf claude-code") == "piso"


def test_here_doc_de_texto_continua_livre():
    corpo = "# Título\n* item\n$x = 5\n| `a` | *b* |\nnão esqueça\n"
    assert classe(f"cat > nota.md <<'FIM'\n{corpo}FIM\nls -la") == "outro"
    assert classe(f"git commit -m \"$(cat <<'FIM'\n{corpo}FIM\n)\"") == "outro"
    # o corpo segue classificado como antes: nunca mais solto
    assert classe("cat <<FIM\nrm -rf /\nFIM") == "negado"


# ------------------------------------------------------------------ o bash de verdade como gabarito

PALAVRAS = ["{a,b}", "/{etc,usr}", "x{,.bak}", "{1..4}", "{a..d}", "{3..1}", "{{a,b},c}", "a{b,c{d,e}}f", "{a}", "{}", "{a,b",
            "'{a,b}'", '"{a,b}"', "\\{a,b\\}", "{x,'y,z'}", "{gros,agent,level,3}", "/usr/bin/gr{o,a}s", "a{b}c{d,e}", "{,a}{b,}",
            '"${HOME}"/{a,b,}x', "'{'{a,b}'}'", "$HOME/{a,b}"]


@pytest.mark.skipif(not shutil.which("bash"), reason="precisa do bash")
@pytest.mark.parametrize("palavra", PALAVRAS)
def test_chaves_expandem_como_no_bash(palavra):
    r = subprocess.run(["bash", "-c", f"printf '%s\\n' {palavra}"], capture_output=True, text=True, timeout=10)
    visto = " ".join(C.tokens_de(C.arrumar("x{} " + palavra))[1:])
    assert re.sub(r"\$\{?HOME\}?", os.environ.get("HOME", ""), visto).split() == r.stdout.split()


@pytest.mark.skipif(not shutil.which("bash"), reason="precisa do bash")
@pytest.mark.parametrize("linha", [
    "2>/dev/null gros agent level 3", "gros 2>/dev/null agent level 3", "gros>/dev/null agent level 3",
    "&>/dev/null gros agent level 3", "</dev/null gros agent level 3", "gros <<<x agent level 3", "gros agent 2>&1 level 3",
    "{fd}>/dev/null gros agent level 3", "gr\\os 'agent' \"level\" 3", "{gros,agent,level,3}"])
def test_redirecionamento_no_meio_nao_muda_o_comando(linha, tmp_path):
    """Um gros falso confirma que o bash roda "gros agent level 3" em cada grafia; o portão tem de ver o mesmo."""
    falso = tmp_path / "gros"
    falso.write_text(f'#!/bin/sh\necho "$@" > {tmp_path}/args\n')
    falso.chmod(0o755)
    subprocess.run(["bash", "-c", linha], env={"PATH": f"{tmp_path}:/usr/bin:/bin"}, timeout=10, cwd=tmp_path)
    assert (tmp_path / "args").read_text().split() == ["agent", "level", "3"]
    assert C.tokens_de(C.arrumar(linha))[:4] == ["gros", "agent", "level", "3"]
    assert classe(linha) == "piso"


# ------------------------------------------------------------------ curinga em caminho

def test_curinga_alcanca_toda_area_protegida():
    """Trocar uma letra por "?" em qualquer base protegida não pode baixar a classe de escrever nela."""
    ctx = C.Ctx()
    bases = C.AGENTE + C.BOOT + C.DISCO_CONF + C.CONTAS + C.REPOS + C.AUDITORIA + C.SEGREDOS_ABS
    bases += tuple(f"{ctx.home}/{x}" for x in C.SEGREDOS_HOME + C.CONF_CLAUDE_HOME + C.AUDITORIA_HOME)
    for b in bases:
        exato = C.classe_escrita(b, ctx)[0]
        assert C.PESO[exato] >= C.PESO["piso"], b
        for disfarce in (b[:-1] + "?", b[:-1] + "*", b[:-1] + f"[{b[-1]}]"):
            assert C.PESO[C.classe_escrita(disfarce, ctx)[0]] >= C.PESO["piso"], disfarce


def test_pasta_de_cima_das_travas():
    for b in ("/usr/lib/gros", "/usr/lib/gros/*", "/usr/l*/gros", "/usr/lib/gr?s", "/etc/apt/apt.conf.d", "/lib/gros"):
        assert C.PESO[classe(f"sudo rm -rf {b}")] >= C.PESO["piso"], b
        assert C.PESO[classe(f"sudo mv {b} /tmp/x")] >= C.PESO["piso"], b
    assert classe("sudo mv /tmp/relatorio.txt /usr/lib/") == "sistema"          # destino não é o que sai do lugar


# ------------------------------------------------------------------ a árvore dos pacotes

def test_pecas_das_travas_batem_com_o_pacote(tmp_path):
    """"$D/peça" só é reconhecida pelo nome: peça nova do gros-agent tem de entrar em PECAS_TRAVAS."""
    if not shutil.which("bash"):
        pytest.skip("precisa do bash")
    pacote = RAIZ / "packages/gros-agent"
    for gancho in [pacote / "montar", *sorted(pacote.glob("montar.d/*.sh"))]:
        subprocess.run(["bash", str(gancho), str(tmp_path), str(RAIZ)], check=True, timeout=60)
    nomes = {p.name for p in (tmp_path / "usr/lib/gros/agent").rglob("*") if p.is_file()} - {"sudo"}
    build = (RAIZ / "tools/build-deb.sh").read_text(encoding="utf-8")
    nomes |= {Path(x).name for x in re.findall(r"\$d(/usr/lib/gros/agent/[\w./-]+)\"", build)}
    assert "definir-nivel" in nomes and "ficha.py" in nomes
    assert nomes <= C.PECAS_TRAVAS, nomes - C.PECAS_TRAVAS


def test_unidades_e_politicas_dos_pacotes_sao_piso():
    unidades, politicas = set(), set()
    for p in (RAIZ / "packages").glob("*/raiz/**/*"):
        rel = "/" + p.relative_to(RAIZ / "packages").as_posix().split("/raiz/", 1)[-1]
        if p.is_file() and "/polkit-1/" in rel:
            politicas.add(rel)
        m = re.match(r"^/usr/lib/systemd/system/((?:gros-|snapper|grub-btrfsd)[^/]*?)(\.d)?(/|$)", rel)
        if m and ".wants" not in rel:
            unidades.add(m.group(1))
    assert "/usr/share/polkit-1/actions/org.gros.boas-vindas.policy" in politicas
    for p in politicas:
        assert C.classificar("Write", p, C.Ctx())[0] == "piso", p
    assert "grub-btrfsd.service" in unidades and "snapper-cleanup.timer" in unidades
    for u in unidades:
        for alvo in (f"/etc/systemd/system/{u}", f"/etc/systemd/system/{u}.d/x.conf", f"/run/systemd/system/{u}.d/x.conf"):
            assert C.classificar("Write", alvo, C.Ctx())[0] == "piso", alvo


# ------------------------------------------------------------------ tempo de análise

@pytest.mark.parametrize("cmd", ["(" * 199_000, "[[ " * 60_000, "/usr/bin/gro? a; " * 11_000, "s* a; " * 20_000, "<<a\n" * 45_000,
                                 "echo " + "{a,b}" * 30, "{" * 199_000, "$( " * 60_000],
                         ids=["parenteses", "testes", "curinga", "curinga-largo", "here-docs", "chaves", "chave-aberta", "subs"])
def test_linha_feita_para_travar_o_portao(cmd):
    """O hook tem 20 s (10-gros-base.json): a análise conta o próprio trabalho e, passando do limite, nega."""
    t = time.process_time()                      # tempo de CPU: a forja é dividida
    C.classificar("Bash", cmd, C.Ctx())
    assert time.process_time() - t < 15


def test_chaves_com_texto_comprido_atras():
    """Cada {a,b} dobra o texto inteiro que vem depois: com 5 KB atrás eram 57 s de CPU, e o hook desiste aos 20."""
    t = time.process_time()
    assert classe("echo " + "{a,b}" * 10 + "x" * 5000) == "piso"
    assert classe("rm -rf /; echo " + "{a,b}" * 10 + "x" * 5000) == "negado"
    assert time.process_time() - t < 2


def test_o_limite_de_trabalho_nao_vaza_para_a_proxima_analise():
    assert "erro ao classificar" in C.classificar("Bash", "s* a; " * 20_000, C.Ctx())[1]
    assert C.classe_escrita("/etc/fstab", C.Ctx())[0] == "piso"       # usada direto, sem passar por classificar()
    assert classe("ls") == "leitura"
