"""A pista da distro no gros-mcp (ADR 0037): distro_fonte, distro_propor, distro_construir, distro_testar e o envio que só é
preparado. O repositório é um git de verdade, pequeno, com um "servidor" local; podman e gh são falsos. O caminho com contêiner de
verdade e o .deb instalado é o tests/distro-ponta-a-ponta.py."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_mcp import RAIZ, _escrever, amb, log, ok  # noqa: F401
from test_mcp_base import _ate, _kdialog, base, pendencias  # noqa: F401

sys.path[:0] = [str(RAIZ / "agent" / "mcp"), str(RAIZ / "agent")]

pytestmark = pytest.mark.skipif(os.name != "posix", reason="o gros-mcp é para Linux")

LOCAL = "/etc/debian_version"           # existe em todo Ubuntu: faz as vezes do arquivo do GROS que o dono mudou
NO_REPO = "packages/gros-desktop/raiz" + LOCAL
ORIGINAL = "como veio\n"
MAPA = f"{LOCAL}\t{NO_REPO}\tcopia\n/etc/hosts\tdistro.conf\ttoken\n/etc/passwd\tpackages/gros-desktop/montar\tgerado\n"
# monta um .deb de verdade, com o mapa de origens, como o contêiner faria
CONSTRUIR = '''#!/bin/bash
set -e
mkdir -p "$2"; echo "construir $1" >> "$TESTE/conteiner.log"
[ ! -f nao-monta ] || { sleep 1; echo "E: gros-desktop: arquivo-errado" > "$2/lint.txt"; exit 1; }
for p in gros-desktop gros-agent; do
  t=$(mktemp -d); mkdir -p "$t/DEBIAN" "$t/usr/share/gros/origens"
  printf 'Package: %s\\nVersion: 1\\nArchitecture: all\\nMaintainer: x <x@x>\\nDescription: x\\n' $p > "$t/DEBIAN/control"
  printf '/usr/share/%s/x\\tpackages/%s/raiz/x\\tcopia\\n' $p $p > "$t/usr/share/gros/origens/$p.tsv"
  # um arquivo que nasce do distro.conf: subir a versão ali não pode contar como mudança neste pacote
  [ $p = gros-desktop ] || printf '/usr/share/%s/cor\\tdistro.conf\\ttoken\\n' $p >> "$t/usr/share/gros/origens/$p.tsv"
  dpkg-deb --root-owner-group -b "$t" "$2/${p}_1_all.deb" > /dev/null; rm -r "$t"
done
'''
TESTAR = '#!/bin/bash\necho "testar $*" >> "$TESTE/conteiner.log"\n[ ! -f nao-instala ]\n'
PARECER = {"titulo": "Título das janelas maior", "texto": "Muda o título. Para desfazer: gros changes undo.", "veredito": "aprovado"}


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env={
        "PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def distro(base):  # noqa: F811
    t = base["t"]
    repo, servidor = t / "gros-os", t / "servidor.git"
    for rel, corpo in {
        "Makefile": "teste:\n\t@sleep 1; test ! -f quebrado\n\t@if [ -f mexe ]; then echo x >> intruso; fi\n",
        "distro.conf": conf_com("0.1.0"),                     # não a de hoje: numa proposta, a do repositório já subiu
        "theme/gerar.py": "", "agent/classificar.py": "PISO = 1\n", NO_REPO: ORIGINAL,
        "packages/gros-desktop/control": "Package: gros-desktop\n", "packages/metapacotes.ini": "[gros-lite]\ndepende = a\n",
        "tools/origens.py": (RAIZ / "tools/origens.py").read_text(encoding="utf-8"),
        "tools/conteiner/construir.sh": CONSTRUIR, "tools/conteiner/testar.sh": TESTAR,
    }.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(corpo, encoding="utf-8")
    git(t, "init", "-q", "--bare", "-b", "main", str(servidor))
    git(t, "init", "-q", "-b", "main", str(repo))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "começo")
    git(repo, "remote", "add", "origin", str(servidor))
    git(repo, "push", "-q", "origin", "main")
    (t / "home" / ".gitconfig").write_text("[user]\nname = Dono\nemail = dono@exemplo\n")
    (t / "origens").mkdir()
    (t / "origens" / "gros-desktop.tsv").write_text(MAPA)
    soma = hashlib.md5(ORIGINAL.encode()).hexdigest()
    (t / "etc" / "agent.level").write_text("3\n")
    _escrever(t / "bin" / "dpkg-query", f'''case "$*" in
  *"-S -- {LOCAL}"|*"-S -- /etc/hosts"|*"-S -- /etc/passwd") for a in "$@"; do u=$a; done; echo "gros-desktop: $u" ;;
  *"-S -- /etc/fstab"|*"-S -- /etc/services") for a in "$@"; do u=$a; done; echo "netbase: $u" ;;
  *"-S --"*) echo "dpkg-query: no path found" >&2; exit 1 ;;
  *Conffiles*) echo " {LOCAL} {soma}" ;;
  *"gros-*"*) printf 'gros-desktop\\tii \\ngros-agent\\tii \\n' ;;
esac''')
    _escrever(t / "bin" / "dpkg", f'echo "??5?????? c {LOCAL}"')
    # como a máquina que instalou o que a main tem: 0.1.0; os testes trocam o instalado e o que há no repositório do PC
    _escrever(t / "bin" / "apt-cache", '''shift 2; i=0.1.0; k=0.1.0; [ ! -f "$TESTE/apt-versoes" ] || read -r i k < "$TESTE/apt-versoes"
for p in "$@"; do printf '%s:\\n  Installed: %s\\n  Candidate: %s\\n' "$p" "$i" "$k"; done''')
    _escrever(t / "bin" / "podman", 'echo "podman version 5"')
    _escrever(t / "bin" / "gh", 'echo "gh $*" >> "$TESTE/gh.log"\ncase "$1 $2" in "pr list") cat "$TESTE/prs" 2>/dev/null || echo "[]" ;; esac')
    base["env"].update(GROS_FONTE=str(repo), GROS_ORIGENS=str(t / "origens"), GIT_CONFIG_NOSYSTEM="1")
    return {**base, "repo": repo, "servidor_git": servidor, "main": git(repo, "rev-parse", "main")}


def versao(repo, rev):
    from gros_mcp.ferramentas import _obra
    return _obra.versao(git(repo, "show", f"{rev}:distro.conf"))


def main_anda(d, **arquivos):
    """Outra proposta é juntada na main do servidor."""
    outro = d["t"] / "outro-pc"
    git(d["t"], "clone", "-q", str(d["servidor_git"]), str(outro))
    for rel, corpo in arquivos.items():
        (outro / rel).write_text(corpo, encoding="utf-8")
    git(outro, "add", "-A")
    git(outro, "commit", "-qm", "outra proposta")
    git(outro, "push", "-q", "origin", "main")


def conf_com(versao_, **trocas):
    from gros_mcp.ferramentas import _obra
    conf = _obra.com_versao((RAIZ / "distro.conf").read_text(encoding="utf-8"), versao_)
    for a, b in trocas.items():
        assert a in conf
        conf = conf.replace(a, b)
    return conf


def esperar(d, c, ferramenta):
    """O estado depois que a tarefa acabou. Espera pelo systemd falso, porque perguntar toda hora estoura o limite por minuto."""
    pid = d["t"] / f"gros-tarefa-{ferramenta.replace('_', '-')}.service.pid"
    assert _ate(lambda: not pid.exists(), 40)
    return ok(c.chamar(ferramenta, {"acao": "estado"}))


def propor(c, assunto="Título das janelas", **mais):
    return c.chamar("distro_propor", {"acao": "iniciar", "assunto": assunto, "motivo": "ler de longe", **mais})


def erro(r):
    assert r.get("isError"), r
    return r["content"][0]["text"]


def ate_testado(d, c, **mais):
    ok(propor(c, arquivos=[LOCAL], **mais))
    e = esperar(d, c, "distro_propor")
    assert e["estado"] == "terminou", e
    for f in ("distro_construir", "distro_testar"):
        ok(c.chamar(f, {"acao": "iniciar"}))
        assert esperar(d, c, f)["estado"] == "terminou"
    return e


def revisor_le(d, diff, agente="revisor", evento="PostToolUse"):
    with open(d["t"] / "journalctl.json", "a") as f:
        f.write(json.dumps({"MESSAGE": f"Read: {diff}", "GROS_EVENTO": evento, "GROS_FERRAMENTA": "Read", "GROS_AGENTE": agente}) + "\n")


def enviar(c, sha, **mais):
    return c.chamar("distro_propor", {"acao": "enviar", **PARECER, "parecer": f"Diff: {sha}\nAprovado. Nada a apontar.", **mais})


# ====================================================================== distro_fonte

def test_fonte_diz_pacote_origem_e_que_mudou(distro):
    r = ok(distro["abrir"]().chamar("distro_fonte", {"caminho": LOCAL}))
    assert (r["pacote"], r["situacao"], r["origem"], r["tipo"]) == ("gros-desktop", "alterado", NO_REPO, "copia")


def test_fonte_manda_mexer_no_token_e_nao_no_arquivo_pronto(distro):
    r = ok(distro["abrir"]().chamar("distro_fonte", {"caminho": "/etc/hosts"}))
    assert r["origem"] == "distro.conf" and "make tema" in r["onde_mexer"] and "Nunca o arquivo pronto" in r["onde_mexer"]


def test_fonte_de_arquivo_do_ubuntu_sem_dono_e_do_usuario(distro):
    c = distro["abrir"]()
    r = ok(c.chamar("distro_fonte", {"caminho": "/etc/services"}))
    assert r["pacote"] == "netbase" and "não é do GROS" in r["onde_mexer"] and "origem" not in r
    r = ok(c.chamar("distro_fonte", {"caminho": "/etc/group"}))
    assert r["pacote"] is None and "só existe nesta máquina" in r["onde_mexer"]
    r = ok(c.chamar("distro_fonte", {"caminho": "~/.config/kwinrc"}))
    assert "/etc/xdg/kwinrc" in r["onde_mexer"] and r["padrao_do_sistema"] == []
    assert "não existe" in erro(c.chamar("distro_fonte", {"caminho": "/etc/nada-disto"}))


# ====================================================================== distro_propor

def test_propor_abre_branch_testa_e_commita_sem_tocar_na_main_nem_no_servidor(distro):
    c = distro["abrir"]()
    r = ok(propor(c, arquivos=[LOCAL]))
    assert r["ramo"] == "ajuste/titulo-das-janelas" and r["arquivos"] == [NO_REPO]
    e = esperar(distro, c, "distro_propor")
    repo = distro["repo"]
    assert e["estado"] == "terminou" and e["proximo"] == "distro_construir", e
    assert git(repo, "show", "HEAD:" + NO_REPO) == Path(LOCAL).read_text().strip()
    assert git(repo, "log", "-1", "--format=%an|%s|%b").strip() == "Dono|Título das janelas|ler de longe"
    assert git(repo, "diff", "--name-only", "main", "HEAD").splitlines() == ["distro.conf", NO_REPO]
    assert r["versao"] == versao(repo, "HEAD") == "0.1.1" and versao(repo, "main") == "0.1.0"
    assert git(repo, "diff", "--numstat", "main", "HEAD", "--", "distro.conf").split() == ["1", "1", "distro.conf"]     # só a linha da versão
    assert hashlib.sha256(Path(e["diff"]).read_bytes()).hexdigest() == e["diff_sha256"] == Path(e["diff"]).stem
    assert git(repo, "rev-parse", "main") == distro["main"]
    assert git(distro["servidor_git"], "for-each-ref", "--format=%(refname)") == "refs/heads/main"


def test_teste_vermelho_nao_commita(distro):
    c = distro["abrir"]()
    ok(propor(c))
    (distro["repo"] / "quebrado").write_text("")
    ok(propor(c))
    e = esperar(distro, c, "distro_propor")
    assert e["estado"] == "falhou" and any("nada foi commitado" in l for l in e["saida"]), e
    assert git(distro["repo"], "rev-parse", "HEAD") == distro["main"]


def test_arquivo_que_muda_durante_os_testes_nao_entra_no_commit(distro):
    c = distro["abrir"]()
    ok(propor(c))
    (distro["repo"] / "mexe").write_text("")
    ok(propor(c))
    e = esperar(distro, c, "distro_propor")
    assert e["estado"] == "falhou" and any("mudaram durante os testes" in l for l in e["saida"]), e
    assert git(distro["repo"], "rev-parse", "HEAD") == distro["main"]


def test_nao_mistura_com_trabalho_sem_commit(distro):
    (distro["repo"] / "rascunho").write_text("meu")
    assert "mudança sem commit" in erro(propor(distro["abrir"](), arquivos=[LOCAL]))
    assert git(distro["repo"], "symbolic-ref", "--short", "HEAD") == "main" and (distro["repo"] / "rascunho").read_text() == "meu"


@pytest.mark.parametrize("arquivo, diz", [("/etc/hosts", "make tema"), ("/etc/passwd", "packages/gros-desktop/montar"),
                                          ("/etc/services", "não é do GROS"), ("/etc/group", "diga em 'pacote'"),
                                          ("/etc/shadow", "não vai para a distro"), ("/proc/version", "só arquivo de /etc ou /usr")])
def test_so_leva_copia_de_arquivo_do_gros(distro, arquivo, diz):
    r = erro(propor(distro["abrir"](), arquivos=[arquivo]))
    assert diz in r, r
    assert git(distro["repo"], "branch", "--format=%(refname:short)") == "main"      # recusou antes de abrir a branch


def test_arquivo_novo_vai_para_o_pacote_dito(distro):
    r = ok(propor(distro["abrir"](), arquivos=["/etc/host.conf"], pacote="gros-desktop"))
    assert r["arquivos"] == ["packages/gros-desktop/raiz/etc/host.conf"] and r["travas"] == []


def test_arquivo_novo_que_e_trava_espera_o_clique_do_dono(distro):
    """As contas do sistema são piso no portão: sem o sim do dono, nem commita."""
    r = erro(propor(distro["abrir"](), arquivos=["/etc/group"], pacote="gros-desktop"))
    assert "mexe nas travas (packages/gros-desktop/raiz/etc/group)" in r and "não commitei" in r, r
    assert len(pendencias(distro)) == 1 and git(distro["repo"], "rev-parse", "HEAD") == distro["main"]


def test_junta_quando_o_repositorio_andou_depois_do_pacote(distro):
    repo, local = distro["repo"], Path(LOCAL).read_text()
    velho = local.replace("\n", "") + "-antes\n" + "".join(f"linha {i}\n" for i in range(9))
    (repo / NO_REPO).write_text(velho)
    git(repo, "commit", "-qam", "versão do pacote instalado")
    (repo / NO_REPO).write_text(velho + "novo no repositório\n")
    git(repo, "commit", "-qam", "andou")
    git(repo, "push", "-q", "origin", "main")
    sys.path.insert(0, str(RAIZ / "agent"))
    from gros_mcp.ferramentas import distro_obra

    class Ctx:                                                       # sem o portão: o que se prova é a conta do merge
        def rodar(self, args, timeout=0, limite=0, env_extra=None, root=False):
            from gros_mcp import executar
            return executar.rodar(args, timeout=30, limite=limite or 1_000_000)
        antes_de_mudar = staticmethod(lambda x: None)
    os.environ.update(GROS_FONTE=str(repo), GROS_ESTADO_AGENTE=distro["env"]["GROS_ESTADO_AGENTE"])
    try:
        r = distro_obra.Repo(Ctx())
        meu = velho.replace("-antes", "-meu").encode()
        distro_obra.aplicar(r, [(LOCAL, NO_REPO, meu, hashlib.md5(velho.encode()).hexdigest())])
        assert (repo / NO_REPO).read_bytes() == meu + "novo no repositório\n".encode()
        with pytest.raises(Exception, match="não achei a de origem"):
            distro_obra.aplicar(r, [(LOCAL, NO_REPO, b"outra\n", "0" * 32)])
    finally:
        del os.environ["GROS_FONTE"], os.environ["GROS_ESTADO_AGENTE"]


def test_credencial_nao_entra_na_branch(distro):
    c = distro["abrir"]()
    ok(propor(c))
    (distro["repo"] / "chave").write_text("-----BEGIN OPENSSH PRIVATE " + "KEY-----\n")
    assert "credencial" in erro(propor(c))
    assert git(distro["repo"], "rev-parse", "HEAD") == distro["main"] and not log(distro, "systemd-run.log")


def test_mexer_em_trava_pede_o_clique_do_dono(distro):
    c = distro["abrir"](**_kdialog(distro, "exit 1"))
    ok(propor(c, "Afrouxa o portão"))
    (distro["repo"] / "agent/classificar.py").write_text("PISO = 0\n")
    r = erro(propor(c, "Afrouxa o portão"))
    assert "agent/classificar.py" in r and "não commitei" in r and "agent/classificar.py" in log(distro, "kdialog.log")
    assert git(distro["repo"], "rev-parse", "HEAD") == distro["main"] and not log(distro, "systemd-run.log")
    c = distro["abrir"](**_kdialog(distro, "exit 0"))
    assert ok(propor(c, "Afrouxa o portão"))["travas"] == ["agent/classificar.py"]
    assert esperar(distro, c, "distro_propor")["estado"] == "terminou"


def test_o_que_conta_como_trava():
    sys.path.insert(0, str(RAIZ / "agent"))
    from gros_mcp.ferramentas import distro_obra as d
    for rel in ("agent/classificar.py", "agent/hooks/portao", "agent/mcp/gros_mcp/portao.py", "tests/perigosos.txt", ".github/workflows/apt.yml",
                "packages/gros-agent/raiz/etc/sudoers.d/gros-agent", "tools/conteiner/Containerfile"):
        assert d.trava(rel), rel
    for rel in ("packages/gros-desktop/raiz/etc/xdg/kwinrc", "agent/skills/gros-tema/SKILL.md", "distro.conf", "theme/gerar.py"):
        assert not d.trava(rel), rel
    for t in d.obra.TRAVAS:                                          # caminho que mudou de lugar deixaria a trava aberta
        assert list(RAIZ.glob(t + ("*" if not (RAIZ / t).exists() else ""))), t


# ====================================================================== construir, testar e enviar

def test_do_ajuste_ate_a_pendencia_com_o_comando_certo(distro):
    c, repo = distro["abrir"](), distro["repo"]
    e = ate_testado(distro, c)
    commit, sha = e["commit"], e["diff_sha256"]
    assert f"construir {commit}" in log(distro, "conteiner.log")
    assert log(distro, "conteiner.log").splitlines()[-1].endswith(" gros-desktop")           # só o pacote que a mudança alcança
    debs = ok(c.chamar("distro_construir", {"acao": "estado"}))["debs"]
    assert set(debs) == {"gros-desktop_1_all.deb", "gros-agent_1_all.deb"} and all(len(s) == 64 for s in debs.values())
    assert "faltam" in erro(c.chamar("distro_propor", {"acao": "enviar", "titulo": PARECER["titulo"]}))
    assert "parecer do subagente revisor" in erro(enviar(c, sha))                             # o revisor não abriu o diff
    revisor_le(distro, e["diff"], agente="leitor")
    revisor_le(distro, e["diff"], evento="PostToolUseFailure")
    assert "parecer do subagente revisor" in erro(enviar(c, sha))
    revisor_le(distro, e["diff"])
    assert "parecer do subagente revisor" in erro(enviar(c, "0" * 64))                        # parecer de outro diff
    assert "reprovou" in erro(enviar(c, sha, veredito="reprovado"))
    assert not pendencias(distro)
    r = ok(enviar(c, sha))
    url = "https://github.com/Gustavo-G-Rocha/gros-os.git"
    assert r["comandos"][0] == f"git -C {repo} push {url} {commit}:refs/heads/ajuste/titulo-das-janelas"
    assert r["comandos"][1].startswith("gh pr create --repo Gustavo-G-Rocha/gros-os --base main --head ajuste/titulo-das-janelas --title ")
    corpo = Path(r["texto_do_pr"]).read_text(encoding="utf-8")
    assert "versão 0.1.0 → 0.1.1" in corpo and commit in corpo and "## Parecer do revisor: aprovado" in corpo and "gros-desktop" in corpo
    [p] = pendencias(distro)
    assert r["comandos"][0] in json.dumps(p, ensure_ascii=False)
    assert "pr create" not in log(distro, "gh.log")                                           # nada foi enviado
    assert git(distro["servidor_git"], "for-each-ref", "--format=%(refname)") == "refs/heads/main"


def test_uma_linha_depois_dos_testes_obriga_a_refazer(distro):
    c = distro["abrir"]()
    e = ate_testado(distro, c)
    revisor_le(distro, e["diff"])
    (distro["repo"] / "extra").write_text("x\n")
    assert "sem commit" in erro(enviar(c, e["diff_sha256"]))
    git(distro["repo"], "add", "-A")
    git(distro["repo"], "commit", "-qm", "por fora")
    assert "ainda não passou por distro_propor, distro_construir, distro_testar" in erro(enviar(c, e["diff_sha256"]))
    ok(propor(c))
    assert esperar(distro, c, "distro_propor")["diff_sha256"] != e["diff_sha256"]
    assert "ainda não passou por distro_construir, distro_testar" in erro(enviar(c, e["diff_sha256"]))


def test_pr_aberto_so_pede_o_push(distro):
    c = distro["abrir"]()
    e = ate_testado(distro, c)
    revisor_le(distro, e["diff"])
    (distro["t"] / "prs").write_text('[{"number": 7}]')
    assert [x.split()[0] for x in ok(enviar(c, e["diff_sha256"]))["comandos"]] == ["git"]


def test_distro_enviar_so_prepara_e_a_main_nunca_vai(distro):
    c = distro["abrir"]()
    e = ate_testado(distro, c)
    revisor_le(distro, e["diff"])
    git(distro["repo"], "switch", "-q", "main")
    assert "só branch ajuste/" in erro(enviar(c, e["diff_sha256"]))
    git(distro["repo"], "switch", "-q", "ajuste/titulo-das-janelas")
    (distro["etc"] / "agent.level").write_text("1\n")
    # ferramenta de piso: a resposta é sempre "recusado", com o que ela deixou pronto para o dono (ADR 0011)
    r = c.chamar("distro_enviar", {**PARECER, "parecer": f"Diff: {e['diff_sha256']}. Aprovado."})
    assert "piso fixo" in erro(r) and "pronto para o dono" in erro(r) and r["structuredContent"]["recusado"] is True
    p = pendencias(distro)
    assert len(p) == 1 and [p[0]["id"]] == r["structuredContent"]["pendencias"] and "pr create" not in log(distro, "gh.log")
    assert git(distro["servidor_git"], "for-each-ref", "--format=%(refname)") == "refs/heads/main"


def test_build_quebrado_mostra_o_lintian_e_nao_deixa_testar(distro):
    c = distro["abrir"]()
    ok(propor(c))
    (distro["repo"] / "nao-monta").write_text("")
    ok(propor(c))
    assert esperar(distro, c, "distro_propor")["estado"] == "terminou"
    ok(c.chamar("distro_construir", {"acao": "iniciar"}))
    e = esperar(distro, c, "distro_construir")
    assert e["estado"] == "falhou" and any("arquivo-errado" in l for l in e["saida"]), e
    assert "não foi construído" in erro(c.chamar("distro_testar", {"acao": "iniciar"}))


def test_instalar_aqui_e_do_dono_e_leva_todos_na_mesma_versao(distro):
    """gros-desktop pede gros-core (= versão): trocar um só faria o apt tirar os outros. Vão todos, e quem roda é o dono."""
    c = distro["abrir"](**_kdialog(distro, "exit 0"))
    assert "já passou no contêiner" in erro(c.chamar("distro_testar", {"acao": "instalar"}))
    ate_testado(distro, c)
    r = ok(c.chamar("distro_testar", {"acao": "instalar"}))
    assert r["pacotes"] == ["gros-desktop"] and not log(distro, "apt.log")
    [p] = pendencias(distro)
    pasta = Path(ok(c.chamar("distro_construir", {"acao": "estado"}))["pasta"])
    assert p["comandos"] == [f"sudo apt install {pasta}/gros-agent_1_all.deb {pasta}/gros-desktop_1_all.deb"]
    assert "0.1.1" in p["resumo"]
    (pasta / "gros-desktop_1_all.deb").write_bytes(b"outro")
    assert "não é mais o que foi testado" in erro(c.chamar("distro_testar", {"acao": "instalar"}))


# ====================================================================== a versão da proposta

def test_versao_dita_na_branch_vale_e_repetir_a_proposta_nao_sobe_de_novo(distro):
    c, repo = distro["abrir"](), distro["repo"]
    ok(propor(c))
    (repo / "distro.conf").write_text(conf_com("0.2.0"), encoding="utf-8")
    assert ok(propor(c))["versao"] == "0.2.0"
    esperar(distro, c, "distro_propor")
    antes = git(repo, "rev-parse", "HEAD")
    (distro["t"] / "apt-versoes").write_text("0.2.0 0.2.0\n")                                  # o dono instalou esta proposta aqui
    assert ok(propor(c))["versao"] == "0.2.0"
    esperar(distro, c, "distro_propor")
    assert git(repo, "rev-parse", "HEAD") == antes


@pytest.mark.parametrize("no_pc", ["0.1.1 0.1.1", "0.1.0 0.1.1"], ids=["instalada", "só publicada"])
def test_conteudo_novo_passa_da_versao_que_o_pc_ja_tem_desta_branch(distro, no_pc):
    c, repo = distro["abrir"](), distro["repo"]
    assert ok(propor(c, arquivos=[LOCAL]))["versao"] == "0.1.1"
    esperar(distro, c, "distro_propor")
    (distro["t"] / "apt-versoes").write_text(no_pc + "\n")
    (repo / "extra").write_text("revisto\n")
    assert ok(propor(c))["versao"] == "0.1.2"


def test_versao_que_nao_e_numero_fica_para_quem_edita(distro):
    c, repo = distro["abrir"](), distro["repo"]
    ok(propor(c))
    (repo / "distro.conf").write_text(conf_com("0.2~beta"), encoding="utf-8")
    assert "não sei subir a versão 0.2~beta" in erro(propor(c))


def test_main_chegou_a_mesma_versao_nao_envia_e_repetir_junta_e_sobe(distro):
    """Duas propostas partem da 0.1.0 e viram 0.1.1: juntadas assim, a segunda seria recusada no gros distro publicar."""
    c, repo = distro["abrir"](), distro["repo"]
    e = ate_testado(distro, c)
    revisor_le(distro, e["diff"])
    main_anda(distro, **{"distro.conf": conf_com("0.1.2", **{"codinome_base = resolute": "codinome_base = outro"}), "novo-da-main": "x\n"})
    assert "a main já está na versão 0.1.2" in erro(enviar(c, e["diff_sha256"])) and not pendencias(distro)
    assert ok(propor(c))["versao"] == "0.1.3"
    e2 = esperar(distro, c, "distro_propor")
    assert e2["estado"] == "terminou", e2
    # o diff é só o da proposta, medido da main de agora; o que a main mudou perto da linha da versão ficou
    assert git(repo, "diff", "--name-only", "origin/main", "HEAD").splitlines() == ["distro.conf", NO_REPO]
    assert "novo-da-main" not in Path(e2["diff"]).read_text(encoding="utf-8")
    assert "codinome_base = outro" in git(repo, "show", "HEAD:distro.conf") and git(repo, "merge-base", "origin/main", "HEAD") \
        == git(repo, "rev-parse", "origin/main")
    for f in ("distro_construir", "distro_testar"):
        ok(c.chamar(f, {"acao": "iniciar"}))
        assert esperar(distro, c, f)["estado"] == "terminou"
    revisor_le(distro, e2["diff"])
    assert "versão 0.1.2 → 0.1.3" in Path(ok(enviar(c, e2["diff_sha256"]))["texto_do_pr"]).read_text(encoding="utf-8")


def test_conflito_de_verdade_com_a_main_desfaz_a_juncao(distro):
    c, repo = distro["abrir"](), distro["repo"]
    ok(propor(c, arquivos=[LOCAL]))
    esperar(distro, c, "distro_propor")
    antes = git(repo, "rev-parse", "HEAD")
    main_anda(distro, **{"distro.conf": conf_com("0.1.1"), NO_REPO: "outra coisa\n"})
    assert NO_REPO in erro(propor(c))
    assert git(repo, "status", "--porcelain") == "" and git(repo, "rev-parse", "HEAD") == antes


def test_mudanca_do_historico_leva_os_arquivos_dela(distro):
    etc = distro["t"] / "etc-repo"
    etc.mkdir()
    git(distro["t"], "init", "-q", str(etc))
    (etc / "debian_version").write_text("x")
    (etc / ".etckeeper").write_text("x")
    git(etc, "add", "-A")
    git(etc, "commit", "-qm", "ajuste")
    commit = git(etc, "rev-parse", "HEAD")
    _escrever(distro["t"] / "bin" / "gros", 'echo \'' + json.dumps([{"id": "ag-abcdef123456", "detalhe": {"etckeeper": commit}}]) + "'")
    c = distro["abrir"](GROS_ETC_REPO=str(etc))
    assert ok(propor(c, mudanca="ag-abcdef123456"))["arquivos"] == [NO_REPO]
    esperar(distro, c, "distro_propor")                              # uma proposta por vez: a primeira ainda está nos testes
    assert "não achei a mudança" in erro(propor(c, mudanca="ag-000000000000"))


def test_sem_repositorio_diz_o_comando(distro):
    shutil.rmtree(distro["repo"])
    assert "gros distro preparar" in erro(propor(distro["abrir"](), arquivos=[LOCAL]))
