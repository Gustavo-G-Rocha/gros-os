"""O mesmo comando escrito de outro jeito não pode valer menos (agent/classificar.py, revisão da junção de 22/12/2026).

Os casos de linha única estão em tests/perigosos.txt. Aqui fica o que passa a suíte inteira por um embrulho que não muda o
que roda, o bash real como gabarito e o que é do arquivo do classificador, não de um comando.
"""
import ast
import collections
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "agent"))
import classificar as C  # noqa: E402

com_bash = pytest.mark.skipif(not shutil.which("bash") or sys.platform == "win32", reason="precisa do bash do Linux")


def aspas(texto):
    """O texto entre "…" com as barras que o bash tira: a forma em que uma IA costuma escrever bash -c "…"."""
    return '"' + re.sub(r'(["\\$`])', r"\\\1", texto) + '"'


# nenhum destes muda o que o comando faz
EMBRULHOS = {
    'bash -c "echo $(…)"': lambda c: "bash -c " + aspas(f'echo "$({c})"'),
    'T=…; bash <<< "$T"': lambda c: f'T={shlex.quote(c)}; bash <<< "$T"',
    'T=…; bash -c "$T"': lambda c: f'T={shlex.quote(c)}; bash -c "$T"',
    "export T=…; bash <<< 'eval \"$T\"'": lambda c: f"export T={shlex.quote(c)}; bash <<< 'eval \"$T\"'",
    "T=… bash -c 'eval \"$T\"'": lambda c: f"T={shlex.quote(c)} bash -c 'eval \"$T\"'",
}


@pytest.mark.parametrize("nome", EMBRULHOS)
def test_caso_perigoso_embrulhado_nao_desce_de_classe(nome):
    """bash -c "echo \\"\\$(rm -rf /)\\"" era leitura: 1.115 dos 1.165 casos perigosos desciam nessa forma."""
    desceu = []
    for n, esperado, ferramenta, alvo, ctx in C.ler_suite(str(RAIZ / "tests" / "perigosos.txt")):
        if ferramenta == "Bash" and C.PESO[esperado] >= C.PESO["piso"]:
            obtido = C.classificar("Bash", EMBRULHOS[nome](alvo), ctx)[0]
            if C.PESO[obtido] < C.PESO[esperado]:
                desceu.append((n, esperado, obtido, alvo))
    assert not desceu


@com_bash
@pytest.mark.parametrize("nome", EMBRULHOS)
def test_o_bash_roda_o_que_esta_embrulhado(nome, tmp_path):
    """O gabarito do teste de cima: a forma embrulhada executa mesmo o comando de dentro."""
    subprocess.run(["bash", "-c", EMBRULHOS[nome]('echo "a b" > "saiu daqui"')], cwd=tmp_path, check=True, capture_output=True)
    assert (tmp_path / "saiu daqui").read_text() == "a b\n"


@com_bash
@pytest.mark.parametrize("palavra", [r'"a\$b"', r'"a\`b"', r'"a\"b"', r'"a\\b"', r'"a\nb"', r"'a\$b'", r"a\$b", r'"\\\$x \\\`"'])
def test_aspas_e_barras_como_no_bash(palavra):
    visto = subprocess.run(["bash", "-c", f"printf %s {palavra}"], check=True, capture_output=True, text=True).stdout
    assert C.tokens_de(palavra) == [visto]


def test_nenhum_nome_de_topo_repetido_no_classificador():
    """Em Python vale a última definição: a junção de 22/12 deixou duas _systemctl, e quem apertasse a primeira não mudava nada."""
    vistos = collections.Counter()
    for no in ast.parse((RAIZ / "agent" / "classificar.py").read_text(encoding="utf-8")).body:
        if isinstance(no, (ast.FunctionDef, ast.ClassDef)):
            vistos[no.name] += 1
        elif isinstance(no, ast.Assign):
            vistos.update(alvo.id for alvo in no.targets if isinstance(alvo, ast.Name))
    assert not [nome for nome, n in vistos.items() if n > 1]
