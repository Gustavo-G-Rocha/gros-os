"""A CI do GitHub (ADR 0048): workflows, filtro por pasta, lista de ferramentas e o ensaio.

O que só o ensaio prova (instalar tudo num Ubuntu limpo) está em tools/ci-ensaio.sh.
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="sem python3-yaml")
RAIZ = Path(__file__).resolve().parent.parent
PASTA = RAIZ / ".github" / "workflows"
NOSSOS = ["ci.yml", "noturno.yml", "medir-runner.yml"]          # o apt.yml tem os testes dele em test_repo_apt.py
so_linux = pytest.mark.skipif(sys.platform == "win32", reason="precisa de Linux")


def texto(p):
    return Path(p).read_text(encoding="utf-8")


def workflow(nome):
    return yaml.load(texto(PASTA / nome), Loader=yaml.BaseLoader)


def passos(nome):
    return [(j, p) for j, job in workflow(nome)["jobs"].items() for p in job["steps"]]


def modulo(nome, arquivo):
    spec = importlib.util.spec_from_file_location(nome, RAIZ / arquivo)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- workflows

@pytest.mark.parametrize("arq", sorted(p.name for p in PASTA.glob("*.yml")))
def test_acao_de_terceiro_fixada_por_commit(arq):
    usos = re.findall(r"uses:\s*(\S+)(.*)", texto(PASTA / arq))
    assert usos
    for acao, resto in usos:
        assert re.fullmatch(r"[\w-]+/[\w-]+@[0-9a-f]{40}", acao), f"{arq}: {acao} não está fixada por commit"
        assert re.search(r"# v\d+\.\d+\.\d+", resto), f"{arq}: {acao} sem a versão no comentário"


def test_a_mesma_acao_tem_o_mesmo_commit_em_todos():
    vistos = {}
    for p in PASTA.glob("*.yml"):
        for acao, commit in re.findall(r"uses:\s*([\w/-]+)@(\w+)", texto(p)):
            vistos.setdefault(acao, set()).add(commit)
    assert not {a: c for a, c in vistos.items() if len(c) > 1}


@pytest.mark.parametrize("arq", NOSSOS)
def test_permissao_minima_prazo_e_sistema(arq):
    w = workflow(arq)
    assert w["permissions"] == {"contents": "read"}
    assert w["defaults"]["run"]["shell"] == "bash", "sem isto o GitHub roda sem pipefail"
    versao = re.search(r"\d\d\.\d\d", texto(RAIZ / "tests/base-chroot.sh")).group(0)
    for nome, job in w["jobs"].items():
        assert "permissions" not in job, nome
        assert int(job["timeout-minutes"]) <= 120, nome
        assert job["runs-on"] == f"ubuntu-{versao}", f"{nome}: o runner tem de ser o sistema em que o GROS é feito"
    for nome, p in passos(arq):
        if p.get("uses", "").startswith("actions/checkout@"):
            assert p["with"]["persist-credentials"] == "false", nome


@pytest.mark.parametrize("arq", NOSSOS)
def test_passo_chama_script_do_repositorio(arq):
    """Sem ${{ }} em run (injeção pelo título de um PR), sem apt fora da lista única, sem script que não existe."""
    for nome, p in passos(arq):
        run = p.get("run", "")
        assert "${{" not in run, f"{nome}: {run}"
        assert not re.search(r"\bapt(-get)?\b.*\binstall\b", run), f"{nome}: ponha o pacote em tools/ci-dependencias.sh"
        for s in re.findall(r"(?<![\w/.$])((?:tools|tests|agent)/[\w./-]+)", run):
            assert (RAIZ / s).is_file(), f"{nome}: {s} não existe"


@pytest.mark.parametrize("arq", sorted(p.name for p in PASTA.glob("*.yml")))
def test_quem_usa_make_instala_a_lista_unica_antes(arq):
    for nome, job in workflow(arq)["jobs"].items():
        runs = [p.get("run", "") for p in job["steps"]]
        usa = [i for i, r in enumerate(runs) if re.search(r"\bmake |fumaca|corpus-chroot|base-chroot|ci-noturno|repo-apt", r)]
        if usa:
            assert "tools/ci-dependencias.sh" in runs[:usa[0]], f"{arq}, job {nome}"


@so_linux
def test_scripts_da_ci_sao_executaveis():
    for s in [*RAIZ.glob("tools/ci-*"), RAIZ / "tests/base-chroot.sh"]:
        assert os.access(s, os.X_OK), f"{s.name}: git update-index --chmod=+x"


# ---------------------------------------------------------------- filtro por pasta

def jobs_com_filtro():
    return {j: re.fullmatch(r"needs\.mudou\.outputs\.(\w+) == 'true'", job["if"]).group(1)
            for j, job in workflow("ci.yml")["jobs"].items() if "mudou.outputs" in job.get("if", "")}


def test_filtro_e_jobs_falam_a_mesma_lingua():
    jobs = workflow("ci.yml")["jobs"]
    lista = re.search(r"^JOBS=\((.*)\)$", texto(RAIZ / "tools/ci-filtro.sh"), re.M).group(1).split()
    assert list(jobs["mudou"]["outputs"]) == lista
    assert jobs_com_filtro() == {j: j for j in lista if j != "iso"}, "o iso não tem job: vira aviso no fim"
    assert "if" not in jobs["testes"] and "needs" not in jobs["testes"], "os testes e as travas rodam em todo PR"
    assert set(jobs["verde"]["needs"]) == set(jobs) - {"verde"}, "job fora do 'CI verde' pode falhar calado"
    assert jobs["verde"]["if"] == "always()"


def filtrar(*args, **env):
    r = subprocess.run(["bash", str(RAIZ / "tools/ci-filtro.sh"), *args], text=True, capture_output=True, check=True,
                       env={**{k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}, **env.pop("env", {})}, **env)
    return {l.split("=")[0] for l in r.stdout.splitlines() if l.endswith("=true")}


TUDO = {"pacotes", "fumaca", "agente", "corpus", "iso"}


@so_linux
@pytest.mark.parametrize("arquivos, jobs", [
    (["docs/adr/0001-base-e-canais.md", "README.md"], set()),
    (["tests/test_mime.py"], set()),
    (["agent/classificar.py"], {"pacotes", "agente", "fumaca"}),
    (["agent/hooks/portao-de-risco"], {"pacotes", "agente", "fumaca"}),
    (["tests/perigosos.txt"], {"pacotes", "agente", "fumaca"}),
    (["mime/tipos.ini"], {"pacotes", "corpus", "fumaca"}),
    (["packages/gros-mime/control"], {"pacotes", "corpus", "fumaca"}),
    (["theme/gerar.py"], {"pacotes", "fumaca"}),
    (["packages/gros-hw/control"], {"pacotes", "fumaca"}),
    (["tools/gros/gros"], {"pacotes", "fumaca", "agente", "corpus"}),
    (["iso/construir.sh"], {"iso"}),
    (["docs/x.md", "iso/construir.sh", "theme/gerar.py"], {"pacotes", "fumaca", "iso"}),
    (["Makefile"], TUDO), (["distro.conf"], TUDO), ([".github/workflows/ci.yml"], TUDO), (["tools/build-deb.sh"], TUDO),
    (["tools/ci-dependencias.sh"], TUDO), (["tests/base-chroot.sh"], TUDO), (["pasta-nova/arquivo com espaço"], TUDO),
])
def test_filtro_por_pasta(arquivos, jobs):
    assert filtrar("--arquivos", *arquivos) == jobs


@so_linux
def test_filtro_num_pr_de_verdade(tmp_path):
    """No PR o GitHub entrega o commit de junção: só o que o PR mexeu conta, não o que a main ganhou depois."""
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True, capture_output=True)

    def commit(arq):
        (tmp_path / arq).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / arq).write_text("x")
        git("add", "-A")
        git("commit", "-qm", arq)
    git("init", "-q", "-b", "main")
    commit("LEIA")
    git("checkout", "-q", "-b", "pr")
    commit("docs/x.md")
    commit("theme/x.py")
    git("checkout", "-q", "main")
    commit("agent/da-main.py")
    git("merge", "-q", "--no-ff", "-m", "junta", "pr")
    saida = tmp_path / "saida"
    assert filtrar(cwd=tmp_path, env={"GITHUB_EVENT_NAME": "pull_request", "GITHUB_OUTPUT": str(saida)}) == {"pacotes", "fumaca"}
    assert "fumaca=true" in saida.read_text().split() and "agente=false" in saida.read_text().split()
    assert filtrar(cwd=tmp_path, env={"GITHUB_EVENT_NAME": "push"}) == TUDO, "na main roda tudo, mesmo com commit de junção"
    git("checkout", "-q", "pr")
    assert filtrar(cwd=tmp_path, env={"GITHUB_EVENT_NAME": "pull_request"}) == TUDO, "sem a junção não dá para saber"


@so_linux
@pytest.mark.parametrize("muda, passa", [
    ({}, True), ({"agente": "skipped", "corpus": "skipped"}, True), ({"fumaca": "failure"}, False),
    ({"corpus": "cancelled"}, False), ({"testes": "skipped"}, False), ({"mudou": "failure", "pacotes": "skipped"}, False),
])
def test_ci_verde_so_com_tudo_verde(muda, passa):
    verde = workflow("ci.yml")["jobs"]["verde"]
    needs = {j: {"result": muda.get(j, "success"), "outputs": {}} for j in verde["needs"]}
    r = subprocess.run(["bash", "-eo", "pipefail", "-c", verde["steps"][0]["run"]], capture_output=True, text=True,
                       env={**os.environ, "RESULTADOS": json.dumps(needs)})
    assert (r.returncode == 0) == passa, r.stdout + r.stderr


# ---------------------------------------------------------------- lista única de ferramentas

DO_SISTEMA = "o Ubuntu sempre tem"
# comando -> pacote. Comando novo no Makefile sem linha aqui reprova: descubra o pacote e ponha na lista da CI
PACOTE_DE = {
    "python3": "python3", "make": "make", "lintian": "lintian", "debootstrap": "debootstrap", "jq": "jq", "curl": "curl",
    "dpkg-deb": "dpkg-dev", "fakeroot": "fakeroot", "shellcheck": "shellcheck", "apt-ftparchive": "apt-utils",
    "rsvg-convert": "librsvg2-bin", "magick": "imagemagick", "grub-mkfont": "grub-common", "gpg": "gnupg", "gpgv": "gpgv",
    "sudo": DO_SISTEMA, "rm": DO_SISTEMA, "mkdir": DO_SISTEMA, "git": DO_SISTEMA,
}


def lista_da_ci():
    s = re.search(r"^PACOTES=\((.*?)^\)", texto(RAIZ / "tools/ci-dependencias.sh"), re.M | re.S).group(1)
    return set(re.sub(r"#.*", "", s).split())


def comandos_da_receita(linha):
    """Os comandos de uma linha de receita do Makefile: a primeira palavra de cada pedaço entre ; && || |."""
    lex = shlex.shlex(linha.replace("$$", "$").lstrip("\t@-+ "), posix=True, punctuation_chars=";|&")
    lex.whitespace_split = True
    novo = True
    for t in lex:
        if set(t) <= set(";|&"):
            novo = True
        elif novo and not re.match(r"\w+=", t):
            yield t
            novo = t == "sudo"


def faltam_na_lista(makefile, lista):
    faltam = []
    for linha in makefile.splitlines():
        if not linha.startswith("\t"):
            continue
        for c in comandos_da_receita(linha):
            if "/" in c:
                continue
            pacote = PACOTE_DE.get(c)
            if pacote is None or (pacote != DO_SISTEMA and pacote not in lista):
                faltam.append(c)
    return faltam


def test_ferramenta_do_makefile_esta_na_lista_da_ci():
    for mk in [RAIZ / "Makefile", *RAIZ.glob("mk/*.mk")]:
        assert not faltam_na_lista(texto(mk), lista_da_ci()), f"{mk.name}: ponha o pacote em tools/ci-dependencias.sh"


def test_a_conferencia_da_lista_pega_o_que_falta():
    assert faltam_na_lista("x:\n\tsudo VAR=1 lintian dist && novidade --x", {"python3"}) == ["lintian", "novidade"]
    assert faltam_na_lista("x: deb\n\t@tests/a.sh | python3 -", {"python3"}) == []


def test_ferramenta_dos_scripts_da_ci_esta_na_lista():
    for s in ["tools/build-deb.sh", "tests/base-chroot.sh", "tests/fumaca-chroot.sh", "tests/corpus-chroot.sh", "theme/gerar.py",
              "theme/identidade.py", "tools/repo-apt.sh", "tools/ci-actionlint.sh"]:
        # comentário não chama programa; "dentro X" e "chroot X" rodam o programa do chroot, não o do runner
        corpo = "\n".join(l for l in texto(RAIZ / s).splitlines() if not re.match(r"\s*#|.*\b(dentro|chroot)\b", l))
        for c, pacote in PACOTE_DE.items():
            if pacote != DO_SISTEMA and re.search(rf"(?:^|[|;&(]|\$\(|[\"'])\s*{re.escape(c)}(?=[\s\"'])", corpo, re.M):
                assert pacote in lista_da_ci(), f"{s} usa {c}: falta {pacote} em tools/ci-dependencias.sh"


# ---------------------------------------------------------------- teste pulado na CI

@so_linux
@pytest.mark.parametrize("aceitos, codigo", [(None, 0), ("# nada\n", 1), ("# porquê\nfalta o programa x\n", 0)])
def test_pulo_fora_da_lista_reprova(tmp_path, aceitos, codigo):
    (tmp_path / "test_a.py").write_text("import pytest\ndef test_a(): pytest.skip('falta o programa x y z')\ndef test_b(): pass\n")
    env = {k: v for k, v in os.environ.items() if k != "GROS_PULOS_ACEITOS"}
    if aceitos is not None:
        (tmp_path / "aceitos.txt").write_text(aceitos, encoding="utf-8")
        env["GROS_PULOS_ACEITOS"] = str(tmp_path / "aceitos.txt")
    r = subprocess.run([sys.executable, str(RAIZ / "tests/rodar.py"), str(tmp_path / "test_a.py")], capture_output=True, text=True, env=env)
    assert r.returncode == codigo, r.stdout + r.stderr
    assert "falta o programa x y z" in r.stdout, "o motivo do pulo aparece sempre"


def test_lista_de_pulos_nao_tem_linha_velha():
    fontes = "".join(texto(p) for p in RAIZ.glob("tests/test_*.py") if p.name != "test_ci.py")
    linhas = [l for l in texto(RAIZ / "tests/ci-pulos.txt").splitlines() if l and not l.startswith("#")]
    assert not [l for l in linhas if l not in fontes], "nenhum teste pula com este motivo: tire a linha"


# ---------------------------------------------------------------- o ensaio

def mini(tmp_path, passos, **job):
    w = {"defaults": {"run": {"shell": "bash"}}, "jobs": {"j": {"runs-on": "ubuntu-26.04", "steps": passos, **job}}}
    (tmp_path / "w.json").write_text(json.dumps(w))
    (tmp_path / "repo").mkdir(exist_ok=True)
    return subprocess.run([sys.executable, str(RAIZ / "tools/ci-passos.py"), "executar", str(tmp_path / "w.json"), "j",
                           "--pasta", str(tmp_path / "e")], cwd=tmp_path / "repo", capture_output=True, text=True)


@so_linux
def test_ensaio_roda_os_passos_como_o_github(tmp_path):
    r = mini(tmp_path, [
        {"uses": "actions/checkout@x"},
        {"run": "echo ACHEI=sim >> \"$GITHUB_ENV\"; mkdir dist; echo 1 > dist/a.deb"},
        {"run": 'test "$ACHEI$DO_JOB$DO_PASSO" = simjp', "env": {"DO_PASSO": "p"}},
        {"uses": "actions/upload-artifact@x", "with": {"name": "deb", "path": "dist/*.deb\n", "if-no-files-found": "error"}},
        {"run": "rm -r dist"},
        {"uses": "actions/download-artifact@x", "with": {"name": "deb", "path": "volta"}},
        {"run": "test -f volta/a.deb"},
    ], env={"DO_JOB": "j"})
    assert r.returncode == 0, r.stdout + r.stderr


@so_linux
def test_ensaio_para_no_erro_e_roda_o_always(tmp_path):
    r = mini(tmp_path, [{"run": "false | true"}, {"run": "touch nao"}, {"run": "touch sim", "if": "always()"}])
    assert r.returncode == 1 and "pipefail" not in r.stderr
    assert (tmp_path / "repo/sim").exists() and not (tmp_path / "repo/nao").exists()


@so_linux
def test_ensaio_guarda_o_cache_so_do_job_que_passou(tmp_path):
    cache = {"uses": "actions/cache@x", "with": {"path": "build/c", "key": "k"}}
    cria = {"name": "cria", "run": "[ -e build/c/x ] && echo VEIO || { mkdir -p build/c; touch build/c/x; }"}
    assert mini(tmp_path, [cache, cria, {"run": "false"}]).returncode == 1
    shutil.rmtree(tmp_path / "repo")
    assert "VEIO" not in mini(tmp_path, [cache, cria]).stdout
    shutil.rmtree(tmp_path / "repo")
    assert "VEIO" in mini(tmp_path, [cache, cria]).stdout


@so_linux
@pytest.mark.parametrize("passo", [
    {"uses": "alguem/desconhecida@x"}, {"run": "true", "if": "github.actor == 'x'"}, {"run": "true", "env": {"A": "${{ secrets.X }}"}},
    {"run": "echo ${{ github.sha }}"},
])
def test_ensaio_recusa_o_que_nao_sabe_imitar(tmp_path, passo):
    r = mini(tmp_path, [passo])
    assert r.returncode == 2 and "não sei imitar" in r.stderr or "passe por env" in r.stderr


@so_linux
@pytest.mark.parametrize("arq", NOSSOS)
def test_ensaio_entende_os_nossos_workflows(arq):
    """Todo passo dos três workflows é de um tipo que o ensaio imita."""
    m = modulo("ci_passos", "tools/ci-passos.py")
    conhecidas = set(re.findall(r'nome == "(actions/[\w-]+)"', texto(RAIZ / "tools/ci-passos.py")))
    for nome, p in passos(arq):
        m.deve_rodar(p.get("if"), False)
        assert "run" in p or p["uses"].split("@")[0] in conhecidas, nome
        for v in (p.get("env") or {}).values():
            m.resolver(v, {"toJSON(needs)": "{}"})


# ---------------------------------------------------------------- noturno, medida e limpeza

def test_noturno_nasce_desligado():
    """Repositório privado tem cota de minutos: rodada agendada só com a variável que o Gustavo cria."""
    w = workflow("noturno.yml")
    assert "schedule" in w["on"] and "workflow_dispatch" in w["on"]
    assert {j["if"] for j in w["jobs"].values()} == {"github.event_name == 'workflow_dispatch' || vars.GROS_NOTURNO == 'sim'"}
    assert "`GROS_NOTURNO`" in texto(RAIZ / "docs/checklists/08-primeira-ci.md")

def test_referencia_do_bench(tmp_path):
    m = modulo("ci_aceito", "tools/ci-aceito.py")
    assert m.aceito(tmp_path, "github", "lite") is None
    (tmp_path / "aceitos.json").write_text('{"a-fraco": {"lite": "x.json"}, "github": {"lite": "y.json"}}')
    assert m.aceito(tmp_path, "github", "padrao") is None and m.aceito(tmp_path, "outra", "lite") is None
    with pytest.raises(SystemExit, match="não existe"):
        m.aceito(tmp_path, "github", "lite")
    (tmp_path / "y.json").write_text("{}")
    assert m.aceito(tmp_path, "github", "lite") == tmp_path / "y.json"


@so_linux
@pytest.mark.parametrize("env, apaga", [
    ({"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted"}, True),
    ({"GITHUB_ACTIONS": "true"}, False), ({"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "self-hosted"}, False), ({}, False),
])
def test_limpeza_so_apaga_no_runner_do_github(tmp_path, env, apaga):
    sdk, fica = tmp_path / "usr/share/dotnet/x", tmp_path / "usr/share/doc/x"
    for p in (sdk, fica):
        p.parent.mkdir(parents=True)
        p.write_text("x")
    limpo = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "RUNNER_ENVIRONMENT")}
    subprocess.run(["bash", str(RAIZ / "tools/ci-espaco.sh")], check=True, env={**limpo, **env, "GROS_ESPACO_RAIZ": str(tmp_path)})
    assert sdk.exists() != apaga and fica.exists()


@so_linux
def test_medida_do_runner(tmp_path):
    r = subprocess.run(["bash", str(RAIZ / "tools/ci-medir-runner.sh")], capture_output=True, text=True, check=True,
                       env={**os.environ, "GROS_MEDIR_MB": "2", "GROS_MEDIR_DIR": str(tmp_path)})
    linhas = [l.split("|") for l in r.stdout.splitlines()]
    assert all(len(l) == 4 and l[2].strip() for l in linhas), r.stdout
    assert {"KVM", "Memória", "Disco livre em /", "Escrita em disco"} <= {l[1].strip() for l in linhas}
    assert not list(tmp_path.iterdir()), "deixou o arquivo de teste no disco"
