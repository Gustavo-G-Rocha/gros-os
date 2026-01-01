#!/usr/bin/env python3
"""A pista da distro inteira, com o que é de verdade (ADR 0037): o /etc/xdg/kwinrc mudado nesta máquina vira branch testada, .deb
construído e testado em contêiner, e envio que só o dono dispara. Só o GitHub é de mentira: o endereço do distro.conf aponta, pelo
git, para um repositório local, e o gh é um roteiro que anota.

Uso: tests/distro-ponta-a-ponta.py       usuário comum, com sudo (para pôr e tirar o /etc/xdg/kwinrc), podman e systemd --user
Não é parte do make teste: baixa imagem e pacotes, e leva de 15 a 40 minutos. Roda na forja ou numa VM do laboratório.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tests"))
from mcp_cliente import Cliente  # noqa: E402

ALVO = Path("/etc/xdg/kwinrc")
NO_REPO = "packages/gros-desktop/raiz/etc/xdg/kwinrc"
falhas = 0


def confere(ok, o_que, detalhe=""):
    global falhas
    print(f"  {'ok   ' if ok else 'FALHA'} {o_que}" + ("" if ok else f"\n        {detalhe}"), flush=True)
    falhas += not ok


def roda(*args, **kw):
    kw.setdefault("check", True)
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, stdin=kw.pop("stdin", subprocess.DEVNULL) if "input" not in kw else None,
                       **{k: v for k, v in kw.items() if k != "check"})
    if kw["check"] and r.returncode:
        raise SystemExit(f"{' '.join(map(str, args))}: {r.stdout[-1500:]}{r.stderr[-1500:]}")
    return r.stdout.strip()


def programa(caminho, corpo):
    caminho.write_text("#!/bin/bash\n" + corpo + "\n")
    caminho.chmod(0o755)


def conteineres():
    return roda("podman", "ps", "-q", "--filter", "name=gros-distro") + \
        roda("pgrep", "-u", str(os.getuid()), "-f", "conmon.*gros-distro", check=False)


def main():
    if os.geteuid() == 0 or ALVO.exists():
        raise SystemExit("rode como usuário comum, numa máquina sem /etc/xdg/kwinrc (este roteiro cria e apaga o arquivo)")
    t = Path(tempfile.mkdtemp(prefix="gros-distro-"))
    for p in ("bin", "etc", "raiz", "agente"):
        (t / p).mkdir()
    servidor, repo = t / "servidor.git", t / "gros-os"
    c = None
    try:
        print(">> máquina: gros-desktop instalado (num dpkg à parte) e o kwinrc mudado pelo dono")
        roda("git", "clone", "-q", "--bare", RAIZ, servidor)
        for ramo in roda("git", "-C", servidor, "for-each-ref", "--format=%(refname:short)", "refs/heads").split():
            roda("git", "-C", servidor, "update-ref", "-d", "refs/heads/" + ramo)
        roda("git", "-C", servidor, "update-ref", "refs/heads/main", roda("git", "-C", RAIZ, "rev-parse", "HEAD"))
        roda("git", "-C", servidor, "symbolic-ref", "HEAD", "refs/heads/main")
        roda("git", "clone", "-q", servidor, repo)
        url = next(l.split("=", 1)[1].strip() for l in (RAIZ / "distro.conf").read_text(encoding="utf-8").splitlines() if l.startswith("endereco"))
        for chave, valor in (("user.name", "Dono de Teste"), ("user.email", "dono@exemplo.invalid"), (f"url.{servidor}.insteadOf", url)):
            roda("git", "-C", repo, "config", chave, valor)
        roda("make", "tema", cwd=repo)
        roda("tools/build-deb.sh", "gros-desktop", cwd=repo)
        [deb] = (repo / "dist").glob("gros-desktop_*.deb")
        roda("fakeroot", "dpkg", f"--root={t}/raiz", "--force-depends", "--force-not-root", "--force-script-chrootless", "--unpack", deb, check=False)
        (t / "origens").symlink_to(t / "raiz/usr/share/gros/origens")
        # o que o configure faria, sem rodar o postinst nesta máquina: conffiles no lugar, com a soma no lugar de "newconffile"
        for novo in list((t / "raiz/etc").rglob("*.dpkg-new")):
            novo.rename(novo.with_suffix(""))
        status = t / "raiz/var/lib/dpkg/status"
        status.write_text(re.sub(r"(?m)^ (/\S+) newconffile$", lambda m: f" {m[1]} " + hashlib.md5(Path(f"{t}/raiz{m[1]}").read_bytes()).hexdigest(),
                                 status.read_text(encoding="utf-8")).replace("install ok unpacked", "install ok installed"), encoding="utf-8")
        kwinrc = t / "raiz/etc/xdg/kwinrc"
        mudado = kwinrc.read_text(encoding="utf-8") + "\n[Teste]\nTitulo=maior\n"
        kwinrc.write_text(mudado, encoding="utf-8")
        roda("sudo", "mkdir", "-p", ALVO.parent)
        roda("sudo", "tee", ALVO, input=mudado)
        shutil.rmtree(repo / "dist")
        for p in ("dpkg", "dpkg-query"):
            programa(t / "bin" / p, f'exec /usr/bin/{p} --root={t}/raiz "$@"')
        programa(t / "bin/gh", f'printf "%s\\n" "$*" >> "{t}/gh.log"\n[ "$1 $2" = "pr list" ] && echo "[]"; exit 0')
        (t / "etc/agent.level").write_text("2\n")
        shutil.copy(RAIZ / "distro.conf", t / "etc")
        env = {**os.environ, "PATH": f"{t}/bin:{os.environ['PATH']}", "GROS_ETC": str(t / "etc"), "GROS_FONTE": str(repo),
               "GROS_ORIGENS": str(t / "origens"), "GROS_ESTADO_AGENTE": str(t / "agente"), "GROS_REGISTRO_DIR": str(t / "registro"),
               "GROS_REGISTRO_SOCK": str(t / "sem.sock"), "GROS_PASTA_OPERADOR": os.getcwd()}
        c = Cliente(env=env)
        c.iniciar()

        def chama(nome, args, erro=False):
            r = c.chamar(nome, args)
            if bool(r.get("isError")) != erro:
                confere(False, f"{nome} {args.get('acao', '')}", r["content"][0]["text"][:1500])
                raise SystemExit(1)
            return r["content"][0]["text"] if erro else r["structuredContent"]

        def espera(nome, minutos=60):
            inicio = time.monotonic()
            while (e := chama(nome, {"acao": "estado"}))["rodando"]:
                if time.monotonic() - inicio > minutos * 60:
                    raise SystemExit(f"{nome} não acabou em {minutos} minutos")
                time.sleep(5)
            confere(e["estado"] == "terminou", f"{nome}: {e['estado']} em {int(time.monotonic() - inicio)} s", "\n".join(e.get("saida", [])))
            if e["estado"] != "terminou":
                raise SystemExit(1)
            return e

        print(">> distro_fonte")
        f = chama("distro_fonte", {"caminho": str(ALVO)})
        confere((f["pacote"], f["situacao"], f.get("origem"), f.get("tipo")) == ("gros-desktop", "alterado", NO_REPO, "copia"), "pacote e arquivo de origem", f)

        print(">> distro_propor (make teste inteiro)")
        chama("distro_propor", {"acao": "iniciar", "assunto": "Título das janelas maior", "motivo": "para ler de longe", "arquivos": [str(ALVO)]})
        p = espera("distro_propor")
        g = ("git", "-C", repo)
        confere(roda(*g, "diff", "--name-only", "main", p["commit"]).split() == ["distro.conf", NO_REPO] and p["ramo"] == "ajuste/titulo-das-janelas-maior",
                "branch com um commit: o kwinrc e a versão", p)
        confere("ainda não passou por distro_construir" in chama("distro_propor", {"acao": "enviar", "titulo": "Título maior", "texto": "x" * 20,
                                                                                "veredito": "aprovado", "parecer": p["diff_sha256"]}, erro=True), "sem build não envia")

        print(">> parar o build no meio não deixa contêiner para trás")
        chama("distro_construir", {"acao": "iniciar"})
        fim = time.monotonic() + 1800
        while not conteineres() and time.monotonic() < fim:
            time.sleep(1)
        time.sleep(3)
        chama("distro_construir", {"acao": "parar"})
        time.sleep(2)
        confere(not conteineres(), "nenhum contêiner nem conmon depois do parar", conteineres())

        print(">> distro_construir e distro_testar")
        chama("distro_construir", {"acao": "iniciar"})
        b = espera("distro_construir")
        confere(len(b["debs"]) > 20 and all(len(s) == 64 for s in b["debs"].values()), f"{len(b['debs'])} pacotes com sha256")
        tar = subprocess.run(["dpkg-deb", "--fsys-tarfile", str(next(Path(b["pasta"]).glob("gros-desktop_*.deb")))], capture_output=True).stdout
        novo = subprocess.run(["tar", "-xO", "./etc/xdg/kwinrc"], input=tar, capture_output=True).stdout.decode()
        confere(novo == mudado, "o .deb traz o kwinrc mudado")
        antiga, nova = deb.name.split("_")[1], next(iter(b["debs"])).split("_")[1]
        confere(subprocess.run(["dpkg", "--compare-versions", nova, "gt", antiga]).returncode == 0, f"versão maior que a instalada: {antiga} -> {nova}")
        chama("distro_testar", {"acao": "iniciar"})
        v = espera("distro_testar")
        confere(v["pacotes"] == ["gros-desktop"], "testou o pacote que muda, e a versão nova não conta como mudança nos outros", v)
        i = chama("distro_testar", {"acao": "instalar"})
        confere(i["pacotes"] == ["gros-desktop"] and i.get("pendencia"), "instalar aqui vira comando para o dono", i)

        print(">> envio")
        envio = {"acao": "enviar", "titulo": "Título das janelas maior", "texto": "O título fica maior. Para desfazer: gros changes undo.",
                 "veredito": "aprovado", "parecer": f"Diff: {p['diff_sha256']}\nAprovado."}
        confere("parecer do subagente revisor" in chama("distro_propor", envio, erro=True), "sem o revisor ter lido o diff, recusa")
        roda("python3", "-I", RAIZ / "agent/hooks/auditoria", env=env, input=json.dumps({
            "session_id": "ponta", "cwd": str(repo), "hook_event_name": "PostToolUse", "tool_name": "Read", "tool_use_id": "1",
            "agent_id": "a1", "agent_type": "revisor", "tool_input": {"file_path": p["diff"]}, "tool_response": {"type": "text"}}))
        time.sleep(2)
        r = chama("distro_propor", envio)
        confere(r["comandos"][0] == f"git -C {repo} push {url} {p['commit']}:refs/heads/{p['ramo']}" and r["comandos"][1].startswith("gh pr create "),
                "pendência com os dois comandos", r)
        ramos = lambda: roda("git", "-C", servidor, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")  # noqa: E731
        main_antes = ramos()
        confere(main_antes.count("\n") == 0 and "pr create" not in (t / "gh.log").read_text(), "nada saiu da máquina até aqui", main_antes)

        print(">> o dono roda os comandos da pendência")
        for comando in r["comandos"]:
            roda("bash", "-c", comando, env=env)
        confere(set(ramos().splitlines()) == {main_antes, f"{p['ramo']} {p['commit']}"}, "o servidor ganhou só a branch; a main não mudou", ramos())
        confere("pr create --repo" in (t / "gh.log").read_text() and "--base main" in (t / "gh.log").read_text(), "gh pr create chamado", (t / "gh.log").read_text())
    finally:
        if c:
            for nome in ("propor", "construir", "testar"):
                subprocess.run(["systemctl", "--user", "stop", f"gros-tarefa-distro-{nome}.service"], capture_output=True)
            c.fechar()
        subprocess.run(["sudo", "rm", "-f", str(ALVO)])
        if falhas or sys.exc_info()[0]:
            print("ficou para olhar:", t)
        else:
            shutil.rmtree(t, ignore_errors=True)
    print("PONTA A PONTA:", "tudo certo" if not falhas else f"{falhas} falha(s)")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
