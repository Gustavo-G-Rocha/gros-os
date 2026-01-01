#!/usr/bin/env python3
"""A atualização semanal conduzida pela IA, com tudo de verdade menos o modelo (ADR 0012, §5): a unidade do systemd como root,
o apt e o dpkg, o Claude Code rodando como o dono numa unidade própria. Quem responde é o Claude de mentira do roteiro da VM
e, na última parte, o Claude Code DE VERDADE falando com uma API falsa (tests/contrato/api_falsa.py), sem login.

    sudo GROS_DESCARTAVEL=1 python3 tests/atualizacao-com-ia.py        depois do make deb

INSTALA pacotes, cria conta e troca o snapper por um que reinstala o .deb antigo: só em máquina descartável (a do GitHub).
Mede também quanto vai em cada pedido à API, que é de onde sai a estimativa de gasto do ADR.
"""
import configparser
import glob
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UNIDADE = "gros-agent-atualizacao-semanal.service"
BOM, FUMACA = "teste-rotinas-bom", "teste-rotinas-fumaca"
SNAPPER = r"""#!/usr/bin/python3
import glob, json, os, subprocess, sys
base = "/run/teste-rotinas/snap"; os.makedirs(base, exist_ok=True)
nomes = [os.path.basename(x).split("_")[0] for x in glob.glob("/run/teste-rotinas/base/*.deb")]
args = sys.argv[1:]
if "create" in args:
    n = len(os.listdir(base)) + 1
    v = {p: subprocess.run(["dpkg-query", "-W", "-f", "${Version}", p], capture_output=True, text=True).stdout for p in nomes}
    json.dump(v, open(f"{base}/{n}", "w")); print(n)
elif "undochange" in args:
    for p, v in json.load(open(f"{base}/{args[-1].split('..')[0]}")).items():
        deb = [x for d in ("/run/teste-rotinas/base", "/srv/teste-rotinas/pool") for x in glob.glob(f"{d}/{p}_{v}_all.deb")][0]
        subprocess.run(["dpkg", "-i", deb], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
"""
falhas = 0


def confere(o_que, passou, veio=""):
    global falhas
    falhas += not passou
    print(f"  {'ok   ' if passou else 'FALHA'} {o_que}" + ("" if passou else f"\n        veio: {str(veio)[:3000]}"), flush=True)


def sh(*args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def carregar(nome, arq):
    spec = importlib.util.spec_from_file_location(nome, arq)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def instalar():
    apt = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    debs = [glob.glob(str(RAIZ / f"dist/{n}_*.deb"))[0] for n in ("gros-core", "gros-agent")]
    r = sh("apt-get", "install", "-y", "-q", "--no-install-recommends", *debs, "socat", "bubblewrap", env=apt)
    if r.returncode:
        sys.exit("não instalei o GROS: " + r.stdout[-1500:] + r.stderr[-500:])
    versao = configparser.ConfigParser()
    versao.read(RAIZ / "distro.conf", encoding="utf-8")
    versao = versao["claude"]["versao_aprovada"]
    chave = RAIZ / "packages/gros-repos/raiz/usr/share/keyrings/gros-anthropic.asc"
    Path("/etc/apt/sources.list.d/claude-code.list").write_text(
        f"deb [signed-by={chave}] https://downloads.claude.ai/claude-code/apt/stable stable main\n")
    Path("/etc/apt/keyrings").mkdir(exist_ok=True)
    sh("install", "-m", "0644", str(chave), "/etc/apt/keyrings/claude-code.asc")
    Path("/etc/apt/sources.list.d/claude-code.list").write_text(
        "deb [signed-by=/etc/apt/keyrings/claude-code.asc] https://downloads.claude.ai/claude-code/apt/stable stable main\n")
    sh("apt-get", "update", "-q", env=apt)
    r = sh("apt-get", "install", "-y", "-q", "--allow-downgrades", f"claude-code={versao}", env=apt)
    confere(f"claude-code {versao} instalado", r.returncode == 0, r.stdout[-800:] + r.stderr[-400:])


def preparar(d):
    for n in sh("getent", "group", "sudo").stdout.strip().split(":")[-1].split(","):
        sh("gpasswd", "-d", n, "sudo")
    sh("useradd", "-m", "-s", "/bin/bash", "-G", "sudo", "dona")
    for arq in glob.glob("/usr/lib/gros/rotinas/fumaca.d/*"):               # os do pacote têm prova própria; aqui, só o do teste
        os.unlink(arq)
    d.escrever("/usr/bin/snapper", SNAPPER, 0o755)
    d.escrever("/etc/snapper/configs/root", "")
    d.escrever(d.APT_CONF, f'Dir::Etc::sourcelist "/dev/null";\nDir::Etc::sourceparts "{d.REPO}/partes";\n')
    debs = [d.montar_deb(n, "1", "exit 0", "ok", d.RUN + "/base") for n in (BOM, FUMACA)]
    r = sh("dpkg", "-i", *debs)
    confere("pacotes de teste na versão 1", r.returncode == 0, r.stderr)
    d.escrever(d.FUMACA, f"#!/bin/sh\ngrep -qx ok {d.SINAL} || {{ echo 'o pacote teste-rotinas-fumaca quebrou'; exit 1; }}\n", 0o755)
    conf = Path("/etc/gros/agent.conf")
    conf.write_text("\n".join("janela_rotinas = 00:00-23:59" if l.startswith("janela_rotinas") else l
                              for l in conf.read_text(encoding="utf-8").splitlines()) + "\n", encoding="utf-8")


def esquecer():
    for arq in glob.glob("/var/log/gros/agent/execucoes/*.json"):            # senão "ainda não está na época"
        os.unlink(arq)


def rodar_unidade(d):
    """(registro da atualização, registro da IA, JSON do relatório, versões)"""
    esquecer()
    antes = {r["id"] for r in d.registros()}
    r = sh("systemctl", "start", UNIDADE)
    novos = [x for x in d.registros() if x["id"] not in antes]
    atual = next((x for x in novos if x["rotina"] == "atualizacao-semanal"), {})
    ia = next((x for x in novos if x["rotina"] == "ia:atualizacao-semanal"), {})
    if not atual:
        print(r.stderr, sh("journalctl", "-u", UNIDADE, "-n", "40", "--no-pager", "-o", "cat").stdout)
    dados = json.loads(Path(atual["relatorio"][:-4] + ".json").read_text(encoding="utf-8")) if atual.get("relatorio") else {}
    v = {n: sh("dpkg-query", "-W", "-f", "${Version}", n).stdout for n in (BOM, FUMACA)}
    return atual, ia, dados, v


def conferir_boa(nome, d, ver, turnos):
    atual, ia, dados, v = rodar_unidade(d)
    tudo = ia.get("resumo", "") + "\n" + "\n".join(l for l in Path(atual.get("relatorio") or "/dev/null").read_text().splitlines()
                                                 if not l.startswith("     "))
    confere(f"{nome}: segurou o que quebra e atualizou o resto", v == {BOM: ver, FUMACA: "1"} and atual.get("nivel") == "problema", tudo)
    confere(f"{nome}: a IA conduziu até o fim", ia.get("resumo") == f"conduziu a atualização em {turnos} turno(s)", tudo)
    confere(f"{nome}: um lote voltou, o outro ficou", [l["estado"] for l in dados.get("lotes", [])] == ["voltou", "ok"], tudo)
    confere(f"{nome}: nada dela ficou rodando", not sh("pgrep", "-u", "dona", "-x", "claude").stdout
            and "ia-da-atualizacao" not in sh("systemctl", "list-units", "--all", "--no-legend").stdout)
    return atual, dados


class ApiFalsa:
    """O Claude Code de verdade recebe daqui as respostas: a N-ésima resposta da conversa é o passo N."""
    PASSOS = [{"etapa": "atualizar", "pacotes": "todos"}, {"etapa": "segurar", "pacotes": [FUMACA], "motivo": "quebra o teste"},
              {"etapa": "atualizar", "pacotes": "todos"}, {"etapa": "relatorio", "texto": "Relatório pela API falsa."}]

    def __init__(self):
        api = carregar("api_falsa", RAIZ / "tests/contrato/api_falsa.py")
        self.pedidos = []

        def blocos(_pasta, corpo, auxiliar="ok"):
            msgs = corpo.get("messages") or []
            volta = sum(m.get("role") == "assistant" for m in msgs)
            nossa = "atualização semanal de um PC com GROS" in json.dumps(corpo.get("system"), ensure_ascii=False)
            self.pedidos.append({"nossa": nossa, "volta": volta, "ferramentas": [f.get("name") for f in corpo.get("tools") or []],
                                 "modelo": corpo.get("model"), "letras": len(json.dumps([corpo.get("system"), msgs], ensure_ascii=False)),
                                 "max_tokens": corpo.get("max_tokens")})
            texto = json.dumps(self.PASSOS[min(volta, 3)], ensure_ascii=False) if nossa else auxiliar
            return [{"type": "text", "text": texto}], None, volta, "roteiro"
        api.blocos_da_resposta = blocos
        self.s = api.servir("/nada")
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.porta = self.s.server_address[1]


def main():
    if os.geteuid() != 0 or os.environ.get("GROS_DESCARTAVEL") != "1":
        sys.exit("mexe no sistema; se a máquina é descartável: sudo GROS_DESCARTAVEL=1 python3 tests/atualizacao-com-ia.py")
    d = carregar("rotinas_dentro", RAIZ / "lab/vbox/rotinas_dentro.py")
    instalar()
    preparar(d)

    print(">> Claude de mentira, unidade e apt de verdade")
    d.falsificar_claude()
    d.combinar_ia("quebra")
    d.oferecer({BOM: "2", FUMACA: "2"})
    conferir_boa("fake", d, "2", 4)
    fala = d.conversas()
    dona = int(sh("id", "-u", "dona").stdout)
    confere("fake: uma conversa, como o dono, sem ferramenta", [(x["uid"], x["conversa"], x["ferramentas"]) for x in fala] == [(dona, True, "")], fala)
    for modo, porque, ver in (("sem-login", "sem login", "3"), ("erra", "fora do combinado", "4"), ("sem-internet", "sem internet", "5")):
        d.combinar_ia(modo)
        d.oferecer({BOM: ver})
        atual, ia, _, v = rodar_unidade(d)
        confere(f"{modo}: o script fez sozinho na mesma noite", v[BOM] == ver and atual.get("nivel") == "ok"
                and porque in ia.get("resumo", ""), [atual, ia, v])
    # morta no meio pela parada de emergência: o pkill dela não pode deixar a unidade nem o apt pela metade
    d.combinar_ia("demora")
    d.oferecer({BOM: "6"})
    esquecer()
    p = subprocess.Popen(["systemctl", "start", UNIDADE])
    for _ in range(60):
        if sh("pgrep", "-u", "dona", "-f", "claude").stdout:
            break
        time.sleep(1)
    sh("systemctl", "stop", *[l.split()[0] for l in sh("systemctl", "list-units", "--no-legend", "--plain", "ia-da-atualizacao-*").stdout.splitlines()])
    p.wait(timeout=300)
    v = sh("dpkg-query", "-W", "-f", "${Version}", BOM).stdout
    confere("a unidade da IA derrubada no meio: o script seguiu sozinho", v == "6", v)

    print(">> Claude Code de verdade, com a API falsa")
    sh("umount", os.path.realpath(d.CLAUDE))
    api = ApiFalsa()
    Path("/etc/claude-code/managed-settings.d").mkdir(parents=True, exist_ok=True)
    Path("/etc/claude-code/managed-settings.d/95-teste.json").write_text(json.dumps({"env": {
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{api.porta}", "ANTHROPIC_API_KEY": "chave-inventada-do-laboratorio",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}}))
    d.oferecer({BOM: "7", FUMACA: "2"})
    atual, dados = conferir_boa("real", d, "7", 4)
    nossos = [x for x in api.pedidos if x["nossa"]]
    confere("real: nenhuma ferramenta oferecida ao modelo", nossos and all(not x["ferramentas"] for x in nossos), nossos)
    confere("real: um pedido por turno", [x["volta"] for x in nossos] == [0, 1, 2, 3], api.pedidos)
    confere("real: o texto dela está no relatório", "Relatório pela API falsa." in Path(atual.get("relatorio") or "/dev/null").read_text())
    print("        letras por pedido:", [x["letras"] for x in nossos], "modelo:", {x["modelo"] for x in nossos},
          "pedidos auxiliares:", len(api.pedidos) - len(nossos), "gasto:", (dados.get("ia") or {}).get("gasto"))

    print("\nATUALIZAÇÃO COM IA: " + ("tudo certo" if not falhas else f"{falhas} falha(s)"))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
