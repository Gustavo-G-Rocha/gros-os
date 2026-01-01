"""gros svc: serviços sob demanda (comando da casa: ver "comandos da casa" em tools/gros/gros; ADR 0025).

  gros svc start|stop|restart <nome>...   liga agora (até o próximo boot), para ou reinicia
  gros svc status [<nome>...] [--json]    sem nome: todos os instalados
  gros svc conferir                       o que sobe sozinho bate com a tabela? sai 1 se não
  gros svc aplicar [<unidade>...]         volta ao estado da tabela (a ISO usa no fim da montagem)

A tabela é /usr/share/gros/servicos.tsv; o cabeçalho dela explica as colunas.
"""
import json
import os
import sys

gros = None      # o módulo principal, posto pelo carregador

_LIGADA = ("enabled", "enabled-runtime", "linked", "linked-runtime", "alias", "generated")


def tabela_de_servicos():
    """[{unidade, escopo, estado, nome, motivo}] na ordem do arquivo."""
    caminho = os.path.join(gros.ajuste("GROS_SHARE", "/usr/share/gros"), "servicos.tsv")
    try:
        with open(caminho, encoding="utf-8") as f:
            linhas = [l.rstrip("\n").split("\t") for l in f if l.strip() and not l.startswith("#")]
    except OSError as e:
        gros.erro(f"não consegui ler a tabela de serviços: {e}")
    return [dict(zip(("unidade", "escopo", "estado", "nome", "motivo"), l)) for l in linhas]


def _systemctl(escopo, *args):
    """escopo: "sistema", "usuario" (o systemd da sessão) ou "global" (o padrão de todo usuário; dispensa sessão)."""
    opcao = {"sistema": [], "usuario": ["--user"], "global": ["--global"]}[escopo]
    return ["systemctl", *opcao, *args]


def _no_boot(pares):
    """{(unidade, escopo): o que o `systemctl is-enabled` diz} só das instaladas. Funciona em chroot.
    Uma chamada por escopo; se a resposta não vier com uma linha por unidade, pergunta de uma em uma."""
    saida = {}
    for escopo in ("sistema", "usuario"):
        unidades = list(dict.fromkeys(u for u, e in pares if e == escopo))
        lotes = [unidades] if unidades else []
        while lotes:
            lote = lotes.pop()
            r = gros.rodar(_systemctl("global" if escopo == "usuario" else escopo, "is-enabled", *lote),
                           capture_output=True, text=True)
            linhas = r.stdout.split()
            if len(linhas) == len(lote):
                saida.update({(u, escopo): x for u, x in zip(lote, linhas) if x != "not-found"})
            elif len(lote) > 1:
                lotes += [[u] for u in lote]
            elif linhas and linhas[-1] != "not-found":
                saida[lote[0], escopo] = linhas[-1]
    return saida


def _no_boot_da_tabela(linhas):
    return _no_boot([(u, l["escopo"]) for l in linhas
                     for u in [l["unidade"]] + [_soquete(l["unidade"])] * (l["estado"] == "soquete")])


def _soquete(unidade):
    return unidade[:-len(".service")] + ".socket"


# ---------------------------------------------------------------- start, stop, restart, status

def _pedidos(nomes):
    tabela = [l for l in tabela_de_servicos() if l["nome"] != "-"]
    conhecidos = sorted({l["nome"] for l in tabela})
    for n in nomes:
        if n not in conhecidos:
            gros.erro(f"serviço desconhecido: {n}. Conheço: {', '.join(conhecidos)}")
    return [l for l in tabela if not nomes or l["nome"] in nomes]


def _mostrar(linhas):
    """Uma chamada por escopo: {(unidade, escopo): {LoadState, ActiveState, UnitFileState}}."""
    estados = {}
    for escopo in ("sistema", "usuario"):
        unidades = []
        for l in linhas:
            if l["escopo"] == escopo:
                unidades += [l["unidade"]] + ([_soquete(l["unidade"])] if l["estado"] == "soquete" else [])
        if not unidades:
            continue
        r = gros.rodar(_systemctl(escopo, "show", "-p", "LoadState,ActiveState,UnitFileState", *unidades),
                       capture_output=True, text=True)
        blocos = [dict(c.split("=", 1) for c in b.splitlines() if "=" in c) for b in r.stdout.strip().split("\n\n")]
        if len(blocos) == len(unidades):        # sem systemd (chroot) ou sem sessão: nada deste escopo
            estados.update(zip(((u, escopo) for u in unidades), blocos))
    return estados


def situacao_dos_servicos(nomes=()):
    """[{nome, ativo, habilitado, escopo}] dos serviços instalados. ativo = há processo rodando agora;
    habilitado = sobe sozinho, no boot ou pelo soquete."""
    linhas = _pedidos(nomes)
    estados, saida = _mostrar(linhas), []
    for nome in dict.fromkeys(l["nome"] for l in linhas):
        minhas = [l for l in linhas if l["nome"] == nome]
        achadas = {}
        for l in minhas:
            for u in (l["unidade"], _soquete(l["unidade"])):
                e = estados.get((u, l["escopo"]))
                if e and e.get("LoadState") not in (None, "not-found"):
                    achadas[u] = e
        if not achadas:
            continue
        servicos = {u: e for u, e in achadas.items() if u.endswith(".service")} or achadas
        saida.append({"nome": nome,
                      "ativo": any(e.get("ActiveState") in ("active", "activating", "reloading") for e in servicos.values()),
                      "habilitado": any(e.get("UnitFileState") in _LIGADA for e in achadas.values()),
                      "escopo": minhas[0]["escopo"]})
    return saida


def _cmd_status(a):
    if a.json:
        print(json.dumps({"servicos": situacao_dos_servicos(a.nome)}, ensure_ascii=False))
        return
    if not a.nome:
        for s in situacao_dos_servicos():
            print(f"{s['nome']:<12} {'rodando' if s['ativo'] else 'parado':<8} "
                  f"{'sobe sozinho' if s['habilitado'] else 'só quando você liga':<20} {s['escopo']}")
        return
    pior = 0
    for escopo, unidades in _instaladas(a.nome).items():
        pior = max(pior, gros.rodar(_systemctl(escopo, "--no-pager", "status", *unidades)).returncode)
    sys.exit(pior)


def _instaladas(nomes):
    """{escopo: [unidades]} dos nomes pedidos; erro se um deles não tem nada instalado."""
    por_escopo, estados = {}, _no_boot_da_tabela(_pedidos(nomes))
    for nome in dict.fromkeys(nomes):
        achou = False
        for l in _pedidos([nome]):
            for u in [_soquete(l["unidade"])] * (l["estado"] == "soquete") + [l["unidade"]]:
                if (u, l["escopo"]) in estados:
                    por_escopo.setdefault(l["escopo"], []).append(u)
                    achou = True
        if not achou:
            gros.erro(f"{nome} não está instalado")
    return por_escopo


def _cmd_acao(a):
    if not a.nome:
        gros.erro(f"diga qual: gros svc {a.acao} <nome>. Os nomes: gros svc status", 2)
    por_escopo = _instaladas(a.nome)
    if "usuario" in por_escopo and os.geteuid() == 0:
        gros.erro("este é um serviço do usuário: rode sem sudo")
    pior = 0
    for escopo, unidades in por_escopo.items():
        if a.acao == "restart":     # o systemd recusa reiniciar um soquete com o serviço dele no ar
            unidades = [u for u in unidades if u.endswith(".service")] or unidades
        cmd = _systemctl(escopo, a.acao, *unidades)
        pior = max(pior, gros.rodar(gros.root(cmd) if escopo == "sistema" else cmd).returncode)
    sys.exit(pior)


# ---------------------------------------------------------------- conferir, aplicar

def servicos_fora_da_tabela():
    """(quantas unidades instaladas foram conferidas, [(unidade, escopo, problema)])."""
    vistas, erradas, tabela = 0, [], tabela_de_servicos()
    estados = _no_boot_da_tabela(tabela)
    for l in tabela:
        u, escopo, estado = l["unidade"], l["escopo"], estados.get((l["unidade"], l["escopo"]))
        if estado is None:
            continue
        vistas += 1
        if l["estado"] == "ligada":
            if estado not in _LIGADA:
                erradas.append((u, escopo, f"devia subir sozinha e está {estado}"))
            continue
        if estado in _LIGADA:
            erradas.append((u, escopo, "sobe sozinha e devia estar desligada"))
        if l["estado"] == "soquete":
            s = _soquete(u)
            do_soquete = estados.get((s, escopo))
            if do_soquete not in _LIGADA:
                erradas.append((s, escopo, f"devia esperar por {u} e está {do_soquete or 'ausente'}"))
    return vistas, erradas


def _cmd_conferir(a):
    vistas, erradas = servicos_fora_da_tabela()
    for u, escopo, problema in erradas:
        print(f"{u}{' (usuário)' if escopo == 'usuario' else ''}: {problema}")
    if erradas:
        print(f"{len(erradas)} fora da tabela. Foi escolha sua? Então está certo. Para voltar ao padrão: gros svc aplicar")
        sys.exit(1)
    print(f"{vistas} unidades instaladas conferidas: tudo como a tabela manda")


def _cmd_aplicar(a):
    tabela = tabela_de_servicos()
    fora = set(a.nome) - {l["unidade"] for l in tabela}
    if fora:
        gros.erro(f"fora da tabela de serviços: {', '.join(sorted(fora))}")
    estados = _no_boot_da_tabela(tabela)
    instaladas = [l for l in tabela if (l["unidade"], l["escopo"]) in estados]
    linhas = [l for l in instaladas if not a.nome or l["unidade"] in a.nome]
    vivo = os.path.isdir("/run/systemd/system")
    desligar = [l for l in linhas if l["estado"] != "ligada"]
    # depois de todos os "disable": desligar o .service leva junto o que está no Also= dele (cups.socket, cups.path)
    ligar = [(_soquete(l["unidade"]) if l["estado"] == "soquete" else l["unidade"], l["escopo"])
             for l in linhas if l["estado"] != "desligada"]
    if a.nome:
        tocados = {l["nome"] for l in desligar} - {"-"}
        ligar += [(l["unidade"], l["escopo"]) for l in instaladas if l["estado"] == "ligada" and l["nome"] in tocados
                  and (l["unidade"], l["escopo"]) not in ligar]
    falhas = 0
    for acao, pares in (("disable", [(l["unidade"], l["escopo"]) for l in desligar]), ("enable", ligar)):
        for u, escopo in pares:
            r = gros.rodar(gros.root(_systemctl("global" if escopo == "usuario" else escopo, acao, u)),
                           capture_output=True, text=True)
            if r.returncode != 0:
                falhas += 1
                print(f"gros: systemctl {acao} {u} falhou: {r.stderr.strip()}", file=sys.stderr)
            elif vivo and escopo == "sistema":
                gros.rodar(gros.root(["systemctl", "stop" if acao == "disable" else "start", u]))
    print(f"{len(linhas)} unidades instaladas postas como a tabela manda" + (f"; {falhas} falha(s)" if falhas else ""))
    sys.exit(1 if falhas else 0)


_ACOES = {"start": _cmd_acao, "stop": _cmd_acao, "restart": _cmd_acao, "status": _cmd_status, "conferir": _cmd_conferir,
          "aplicar": _cmd_aplicar}


def cmd_svc(a):
    _ACOES[a.acao](a)


def registrar(sub, gros):
    import argparse
    p = sub.add_parser("svc", help="serviços sob demanda", description=__doc__,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("acao", choices=list(_ACOES))
    p.add_argument("nome", nargs="*")
    p.add_argument("--json", action="store_true", help="com status: {servicos: [{nome, ativo, habilitado, escopo}]}")
    p.set_defaults(f=cmd_svc)
    return ["svc"]
