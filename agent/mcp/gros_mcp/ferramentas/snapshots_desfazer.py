"""O que mudou entre dois snapshots e como voltar (plano 5.5, 5.12; ADR 0033).

As duas falam direto com o snapper. `snapshot_desfazer` sempre passa a lista dos arquivos, cada um conferido na tabela de
caminhos do portão: o que ele não deixaria escrever (nível, sudo, polkit, contas, boot, repositórios, código do GROS)
também não volta por aqui. O histórico (/etc/.git, registro e relatórios do agente) fica como está, e o índice de
bibliotecas, que é trava e muda em quase toda instalação, não volta: é refeito pelo ldconfig.
"""
from __future__ import annotations

import os
import re
import stat
from collections import Counter

from .. import portao
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, lista, texto
from . import _comum as c
from .pacotes_atualizar import rodando

RE_STATUS = re.compile(r"^([-+ct.])([p.])([u.])([g.])([x.])([a.]) (/.*)$")
O_QUE = {"+": "criado", "-": "apagado", "c": "alterado", "t": "trocou de tipo", ".": "só dono ou permissão"}
HISTORICO = ("/etc/.git", "/etc/.etckeeper", "/var/lib/gros/agent", "/var/lib/gros/rotinas", "/var/log/gros")
INDICE_LIBS = "/etc/ld.so.cache"
MODULOS = "/usr/lib/modules"
MAX_LINHAS = 200
MAX_ARGV = 1_000_000                                 # o Linux aceita uns 2 MB de argumentos; aqui metade
INTERVALO = {"antes": inteiro("Número do snapshot de antes.", 1, 10_000_000),
             "depois": inteiro("Número do snapshot de depois; 0 = como está agora.", 0, 10_000_000, 0)}
ARQUIVO = r"^/[^\n]+$"


def _snapper(ctx, *args: str, timeout: int = 120):
    cmd = ["snapper", "-c", "root", *args]
    r = ctx.rodar(cmd, timeout=timeout, limite=20_000_000)
    if not r.ok and re.search(r"ermission", r.out + r.err):
        r = ctx.rodar(cmd, timeout=timeout, limite=20_000_000, root=True)
    if r.ausente:
        raise ErroFerramenta("snapper não está instalado: esta máquina não tem snapshots")
    if r.sem_senha:
        raise ErroFerramenta("comparar snapshots precisa de root, e nesta máquina o sudo do agente pede a senha do dono. Peça ao dono: sudo "
                             + " ".join(cmd[:6]), {"comando_para_o_dono": "sudo " + " ".join(cmd[:6])})
    if not r.ok:
        raise ErroFerramenta(f"snapper falhou: {c.sem_credencial(r.resumo_erro())}")
    return r


def _faixa(a) -> str:
    if a["depois"] and a["depois"] <= a["antes"]:
        raise ErroFerramenta("'depois' tem de ser um snapshot mais novo que 'antes' (ou 0, para agora)")
    return f"{a['antes']}..{a['depois']}"


def mudou(ctx, faixa: str) -> dict[str, str]:
    """{arquivo: o que houve}. Linha que não dá para entender (nome com quebra de linha) para tudo."""
    d = {}
    for linha in _snapper(ctx, "status", faixa).out.split("\n"):
        if not linha:
            continue
        m = RE_STATUS.match(linha)
        if not m:
            raise ErroFerramenta(f"não entendi uma linha do snapper ({linha[:120]!r}): na dúvida, não sigo")
        d[m.group(7)] = O_QUE[m.group(1)]
    return d


def donos(ctx, arquivos: list[str]) -> dict[str, str]:
    """{arquivo: pacote}, dos primeiros 400."""
    if not arquivos:
        return {}
    r = ctx.rodar(["dpkg-query", "-S", "--", *(re.sub(r"([*?\[\]\\])", r"\\\1", x) for x in arquivos[:400])], timeout=30, limite=2_000_000)
    d = {}
    for linha in r.out.splitlines():
        pacote, sep, arq = linha.partition(": ")
        if sep and arq.startswith("/"):
            d[arq] = pacote.split(",")[0].split(":")[0]
    return d


def pasta_de(arquivo: str) -> str:
    return "/".join(os.path.dirname(arquivo).split("/")[:4 if arquivo.startswith(("/usr/", "/var/")) else 3]) or "/"


def por_que_nao(arquivo: str) -> str | None:
    """O motivo de este arquivo não voltar por aqui, ou None."""
    import classificar
    ctx = classificar.Ctx(home=os.path.expanduser("~"), cwd="/")
    if any(classificar.dentro(arquivo, h) for h in HISTORICO):
        return "é o histórico do /etc ou do agente"
    if classificar.dentro(arquivo, MODULOS):
        return "são módulos do kernel, e o /boot pode não voltar junto"
    if os.path.normpath(arquivo) != arquivo:
        return "caminho que dá volta"
    alvos = {arquivo, os.path.join(os.path.realpath(os.path.dirname(arquivo)), os.path.basename(arquivo))}
    for alvo in sorted(alvos):
        classe, motivo = classificar.classe_escrita(classificar.normalizar(alvo, ctx), ctx)
        if classe in ("piso", "negado"):
            return motivo or classe
    return None


def _diff_de_um(ctx, faixa: str, arquivo: str) -> dict:
    import classificar
    real = os.path.realpath(arquivo)
    cx = classificar.Ctx(home=os.path.expanduser("~"), cwd="/")
    if classificar.eh_segredo(arquivo, cx) or classificar.eh_segredo(real, cx):
        raise ErroFerramenta("recusado: o arquivo guarda credencial")
    try:
        st = os.stat(real)
        aberto = stat.S_ISREG(st.st_mode) and bool(st.st_mode & stat.S_IROTH)
    except OSError:
        aberto = False
    if not aberto:                                   # o snapper leria como root o que o usuário não lê
        return {"arquivo": arquivo, "diff": None, "nota": "conteúdo não mostrado: o arquivo não existe mais ou não é aberto a todos"}
    linhas = c.sem_credencial(_snapper(ctx, "diff", faixa, arquivo).out).splitlines()
    return {"arquivo": arquivo, "diff": "\n".join(l[:300] for l in linhas[:MAX_LINHAS]), "cortado": max(0, len(linhas) - MAX_LINHAS)}


@ferramenta("snapshot_diff", "O que mudou entre snapshots",
            "Compara dois snapshots (ou um com agora): quantos arquivos por pasta, de que pacote são e a lista, até 200 linhas. "
            "Com 'arquivo', mostra o texto que mudou nele (credencial sai ***).", "leitura",
            {**INTERVALO, "pasta": texto("Só o que está dentro desta pasta.", ARQUIVO, maximo=500),
             "arquivo": texto("Mostrar o que mudou no texto deste arquivo.", ARQUIVO, maximo=500)}, ["antes"], timeout=120)
def snapshot_diff(a, ctx):
    faixa = _faixa(a)
    if a.get("arquivo"):
        return {"faixa": faixa, **_diff_de_um(ctx, faixa, a["arquivo"])}
    todos = mudou(ctx, faixa)
    if a.get("pasta"):
        base = a["pasta"].rstrip("/") + "/"
        todos = {k: v for k, v in todos.items() if k.startswith(base)}
    nomes = sorted(todos)
    pacote = donos(ctx, nomes)
    pastas = Counter(pasta_de(n) for n in nomes)
    return {"faixa": faixa, "total": len(nomes), "por_tipo": dict(Counter(todos.values())),
            "por_pasta": [{"pasta": p, "arquivos": n} for p, n in pastas.most_common(30)],
            "por_pacote": dict(Counter(pacote.values()).most_common(30)),
            "arquivos": [f"{todos[n]}: {n}" + (f" ({pacote[n]})" if n in pacote else "") for n in nomes[:MAX_LINHAS]],
            "nao_mostrados": max(0, len(nomes) - MAX_LINHAS)}


@ferramenta("snapshot_desfazer", "Voltar arquivos a um snapshot",
            "Devolve arquivos ao que eram no snapshot 'antes' (snapper undochange), sem reiniciar. Sem 'arquivos', volta tudo o "
            "que mudou na faixa. Use simular=true primeiro. Recusa a faixa que mexa em nível do agente, sudo, contas, boot, "
            "kernel, repositórios ou código do GROS: aí é o dono, no terminal. Não cobre a pasta pessoal nem volta o histórico.",
            "sistema",
            {**INTERVALO, "arquivos": lista("Só estes (caminho completo).", texto("Arquivo.", ARQUIVO, maximo=500), 1, 200),
             "simular": booleano("Só mostrar o que voltaria.")}, ["antes"], timeout=600, destrutiva=True)
def snapshot_desfazer(a, ctx):
    faixa = _faixa(a)
    todos = mudou(ctx, faixa)
    pedidos = a.get("arquivos")
    if pedidos:
        fora = [p for p in pedidos if p not in todos]
        if fora:
            raise ErroFerramenta("não mudaram nesta faixa: " + ", ".join(fora[:10]) + ". Veja a lista com snapshot_diff.")
        escolhidos, historico = sorted(pedidos), []
    else:
        import classificar
        historico = [n for n in todos if n == INDICE_LIBS or any(classificar.dentro(n, h) for h in HISTORICO)]
        escolhidos = sorted(set(todos) - set(historico))
    presos = {n: m for n, m in ((n, por_que_nao(n)) for n in escolhidos) if m}
    if presos:
        livres = [n for n in escolhidos if n not in presos]
        raise ErroFerramenta(
            f"recusado, nada mudou: {len(presos)} arquivo(s) desta faixa não voltam por aqui. "
            + "; ".join(f"{n}: {m}" for n, m in list(presos.items())[:8])
            + (". Os outros dá para voltar passando a lista em 'arquivos'" if livres else "")
            + f". A faixa inteira é com o dono, no terminal: gros snapshot undo {faixa}",
            {"presos": list(presos)[:50], "livres": livres[:100], "comando_para_o_dono": f"gros snapshot undo {faixa}"})
    if not escolhidos:
        return {"faixa": faixa, "voltariam": 0, "nota": "nada a voltar nesta faixa"}
    if sum(len(n.encode()) + 9 for n in escolhidos) > MAX_ARGV:
        raise ErroFerramenta(f"são {len(escolhidos)} arquivos, demais para uma vez: o dono faz com gros snapshot undo {faixa}")
    avisos = []
    if a["depois"]:
        de_novo = sorted(set(mudou(ctx, f"{a['depois']}..0")) & set(escolhidos))
        if de_novo:
            avisos.append(f"{len(de_novo)} deles mudaram de novo depois do snapshot {a['depois']}, e essa mudança também some: "
                          + ", ".join(de_novo[:10]))
    if any(n.startswith("/var/lib/dpkg/") for n in todos) and not any(n.startswith("/var/lib/dpkg/") for n in escolhidos) \
            and any(n.startswith("/usr/") for n in escolhidos):
        avisos.append("a faixa instalou ou atualizou pacote: voltando só parte dos arquivos, o apt continua achando que a versão nova está lá")
    pastas = Counter(pasta_de(n) for n in escolhidos)
    plano = {"faixa": faixa, "total": len(escolhidos), "por_pasta": dict(pastas.most_common(20)),
             "arquivos": [f"{todos[n]}: {n}" for n in escolhidos[:MAX_LINHAS]], "nao_voltam": historico[:20], "avisos": avisos}
    if a["simular"]:
        return {"simulado": True, **plano}
    if rodando(ctx):
        raise ErroFerramenta("o sistema está sendo atualizado agora: espere terminar (pacote_atualizar acao=estado)")
    r = ctx.mudar(["snapper", "-c", "root", "undochange", faixa, *escolhidos], root=True, timeout=600,
                  para_o_dono=f"gros snapshot undo {faixa}" if not pedidos else "sudo snapper -c root undochange " + faixa + " …")
    if INDICE_LIBS in todos and not pedidos:
        ctx.mudar(["ldconfig"], root=True, timeout=120)
    if any("/systemd/system/" in n for n in escolhidos):
        ctx.mudar(["systemctl", "daemon-reload"], root=True, timeout=60)
    sobrou = sorted(set(mudou(ctx, f"{a['antes']}..0")) & set(escolhidos))
    if not r.ok or sobrou:
        raise ErroFerramenta(f"não voltou tudo: {len(sobrou)} de {len(escolhidos)} arquivo(s) continuam diferentes do snapshot "
                             f"{a['antes']}. {c.sem_credencial(r.resumo_erro()) if not r.ok else ''}", {"nao_voltaram": sobrou[:50], **plano})
    servicos = "reinicie os serviços que usam esses arquivos; se voltou pacote do sistema, peça ao dono para reiniciar o PC"
    return {**plano, "voltaram": len(escolhidos), "proximo": servicos,
            "resumo": f"voltou {len(escolhidos)} arquivo(s) ao snapshot {a['antes']}"}
