"""gros changes — histórico unificado do que mudou nesta máquina (plano 5.5, 5.11, 5.13; ADR 0012).

  gros changes list [-n 30] [--origem apt|etc|agente|snapper] [--tudo] [--json]
  gros changes show <id> [--json]
  gros changes undo <id>          (pede confirmação: só num terminal de verdade, digitando SIM)

Quatro fontes, cada uma com o seu prefixo de id:
  apt-AAAAMMDDhhmmss   /var/log/apt/history.log (e os .gz girados)
  etc-<hash>           etckeeper (git do /etc)
  ag-<id>              registro do agente (mudancas.jsonl: hooks e rotinas)
  snap-<pré>-<pós>     pares do snapper (config root)
Desfazer: par do snapper -> snapper undochange; commit do /etc -> git revert + etckeeper init;
ação do agente -> só os arquivos dela, pelo par de pontos de antes e depois (raiz e /home) ou, se ela só mexeu no /etc, pelo
commit do etckeeper; sem o ponto de depois, tudo o que mudou desde o de antes, com o aviso; a que só mexeu na conta do usuário (tema, KDE, monitor) -> a mesma ferramenta com o valor de antes. apt sem par do snapper não tem volta automática: o gros diz o comando para fazer à mão.

Variáveis para teste: GROS_APT_HISTORY, GROS_ETC_REPO, GROS_SNAPPER_CMD, GROS_AGENT_DIR, GROS_LIB.
Só valem (e os programas só são achados pelo PATH) rodando do repositório, por usuário comum. Instalado
(/usr/lib/gros/cli) ou como root, valem os padrões e /usr/bin: senão 'sudo GROS_AGENT_DIR=/tmp/x gros changes
list' importaria código qualquer como root (revisão do WP 07; ADR 0012 §10).
"""
import fnmatch
import glob
import gzip
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime

_TESTE = not os.path.realpath(__file__).startswith("/usr/") and os.geteuid() != 0


def _var(nome, padrao=None):
    """Ajuste de teste por variável de ambiente: só rodando do repositório, por usuário comum."""
    return os.environ.get(nome, padrao) if _TESTE else padrao


def _bin(nome):
    """Programa do sistema: /usr/bin/<nome> (o agente escreve em ~/.local/bin, que vem antes no PATH)."""
    return nome if _TESTE else "/usr/bin/" + nome


APT_HISTORY = _var("GROS_APT_HISTORY", "/var/log/apt/history.log")
# mudam sozinhos, ou contam a história: nunca são "o que a ação mexeu"
HISTORICO = re.compile(r"/etc/(\.git|\.etckeeper)(/|$)|/var/lib/gros/(agent|rotinas)(/|$)|/(home/)?\.snapshots(/|$)"
                       r"|/home/[^/]+/(\.claude/projects|\.local/state/gros)(/|$)")
RUIDO = re.compile(r"/var/lib/(systemd/(random-seed|timers|timesync)|NetworkManager/|upower/|logrotate/)"
                   r"|/home/[^/]+/(\.cache|\.claude|\.claude\.json|\.local/share/baloo|\.local/share/recently-used\.xbel|\.xsession-errors)")
ETC_REPO = _var("GROS_ETC_REPO", "/etc")
ETC_REPO_TESTE = _var("GROS_ETC_REPO") is not None
TRAVAS = ("/etc/gros", "/etc/claude-code", "/etc/sudoers", "/etc/sudoers.d", "/etc/snapper", "/etc/polkit-1",
          "/etc/etckeeper", "/usr/lib/gros/agent")
# ferramentas do gros-mcp que só mexem na conta do usuário e guardam, em "anterior", os argumentos que voltam ao que era
VOLTAM_NA_CONTA = ("tema_aplicar", "tema_token", "kde_config_escrever", "arquivo_padrao", "tela_configurar", "sistema_modo",
                   "servico_criar", "dev_container", "dev_versao_instalar")


# ---------------------------------------------------------------- utilidades

def _como_root(args, forcar_senha=False):
    if os.geteuid() == 0:
        return args
    return ([_bin("sudo"), "-k"] if forcar_senha else [_bin("sudo")]) + args


def _rodar(args, timeout=30, sudo_n=False):
    """Roda e devolve (código, saída). sudo_n: se não for root, tenta 'sudo -n' (sem perguntar senha)."""
    if sudo_n and os.geteuid() != 0:
        args = [_bin("sudo"), "-n"] + args
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)


def _snapper():
    return shlex.split(_var("GROS_SNAPPER_CMD") or _bin("snapper"))


def _data_local(texto):
    """'2026-11-20  10:22:31' ou '2026-11-20 10:22:31' (hora local) -> epoch."""
    try:
        return datetime.strptime(" ".join(texto.split()), "%Y-%m-%d %H:%M:%S").timestamp()
    except (ValueError, AttributeError):
        return None


def _quando(t):
    return datetime.fromtimestamp(t).strftime("%d/%m/%Y %H:%M") if t else "?"


def _toca_trava(arquivos):
    return any(a == t or a.startswith(t.rstrip("/") + "/") for a in arquivos for t in TRAVAS)


# ---------------------------------------------------------------- apt

_RE_PACOTE = re.compile(r"\s*([^\s,()][^\s,()]*)\s+\(([^)]*)\)")


def _pacotes(valor):
    return [(m.group(1), m.group(2)) for m in _RE_PACOTE.finditer(valor or "")]


def _numero_girado(caminho):
    m = re.search(r"\.(\d+)(\.gz)?$", caminho)
    return int(m.group(1)) if m else 0


def _ler_apt_texto():
    girados = [p for p in glob.glob(APT_HISTORY + ".*") if re.search(r"\.\d+(\.gz)?$", p)]
    for caminho in [APT_HISTORY] + sorted(girados, key=_numero_girado):
        try:
            if caminho.endswith(".gz"):
                with gzip.open(caminho, "rt", encoding="utf-8", errors="replace") as f:
                    yield f.read()
            else:
                with open(caminho, encoding="utf-8", errors="replace") as f:
                    yield f.read()
        except OSError:
            continue


def fonte_apt():
    for texto in _ler_apt_texto():
        for bloco in re.split(r"\n\s*\n", texto):
            campos = {}
            for linha in bloco.strip().splitlines():
                if ": " in linha:
                    k, v = linha.split(": ", 1)
                    campos[k.strip()] = v.strip()
            ini = _data_local(campos.get("Start-Date", ""))
            if not ini:
                continue
            acoes = {k: _pacotes(campos[k]) for k in ("Install", "Upgrade", "Remove", "Purge", "Downgrade", "Reinstall")
                     if k in campos}
            partes = [f"{len(v)} {n}" for n, v in (("instalado(s)", acoes.get("Install", [])),
                                                   ("atualizado(s)", acoes.get("Upgrade", [])),
                                                   ("removido(s)", acoes.get("Remove", []) + acoes.get("Purge", [])),
                                                   ("rebaixado(s)", acoes.get("Downgrade", []))) if v]
            cmd = campos.get("Commandline", "")
            resumo = (cmd or "apt (sem linha de comando: provavelmente atualização automática)") + \
                (f" — {', '.join(partes)}" if partes else "")
            if "Error" in campos:
                resumo += " — ERRO: " + campos["Error"][:80]
            yield {"id": "apt-" + datetime.fromtimestamp(ini).strftime("%Y%m%d%H%M%S"), "origem": "apt",
                   "quando": ini, "fim": _data_local(campos.get("End-Date", "")) or ini, "resumo": resumo,
                   "detalhe": {"comando": cmd, "pedido_por": campos.get("Requested-By"), "acoes": acoes,
                               "erro": campos.get("Error")}}


# ---------------------------------------------------------------- etckeeper

def _git_etc(*args, timeout=20):
    base = [_bin("git"), "-C", ETC_REPO]
    precisa_root = not ETC_REPO_TESTE and not os.access(os.path.join(ETC_REPO, ".git"), os.R_OK | os.X_OK)
    return _rodar(base + list(args), timeout=timeout, sudo_n=precisa_root)


def fonte_etc(n=200):
    if not os.path.isdir(os.path.join(ETC_REPO, ".git")):
        return
    cod, out, err = _git_etc("log", f"-n{n}", "--format=%H%x1f%ct%x1f%an%x1f%s")
    if cod != 0:
        yield {"id": "etc-?", "origem": "etc", "quando": None, "resumo": "histórico do /etc precisa de root: "
               "rode 'sudo gros changes list' para ver", "detalhe": {"erro": (err or "").strip()[:200]}, "_aviso": True}
        return
    for linha in out.splitlines():
        partes = linha.split("\x1f")
        if len(partes) != 4:
            continue
        h, ct, autor, assunto = partes
        yield {"id": "etc-" + h[:10], "origem": "etc", "quando": float(ct), "resumo": assunto[:160],
               "detalhe": {"commit": h, "autor": autor}}


# ---------------------------------------------------------------- agente

def _modulo_registro():
    for d in (_var("GROS_AGENT_DIR", ""), os.path.join(_var("GROS_LIB", "/usr/lib/gros"), "agent"),
              os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "agent")):
        if d and os.path.isfile(os.path.join(d, "registro.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            try:
                import registro
                return registro
            except ImportError:
                return None
    return None


PONTOS = (("raiz", "root", "snapshot"), ("home", "home", "home"))          # subvolume, configuração, começo do campo


def _numero(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def _ligar_pontos(registros):
    """Completa cada ação com o que só ficou pronto depois da linha dela: o ponto de "depois" (aviso com `par`), o "antes" do
    /home (aviso que `completa` a do gros-mcp) e quantas outras ações dividem o mesmo par (rajada)."""
    pares, quantas = {}, {}
    por_id = {r["id"]: r for r in registros}
    for r in registros:
        p = r.get("par")
        if isinstance(p, dict) and _numero(p.get("antes")) and _numero(p.get("depois")):
            pares[(p.get("onde"), p["antes"])] = p["depois"]
        if r.get("completa") in por_id and _numero(r.get("home_antes")):
            por_id[r["completa"]].setdefault("home_antes", r["home_antes"])
    for r in registros:
        for onde, _, campo in PONTOS:
            antes = _numero(r.get(campo + "_antes"))
            if antes and r.get("tipo") == "mudanca":
                quantas[(onde, antes)] = quantas.get((onde, antes), 0) + 1
                if not _numero(r.get(campo + "_depois")) and (onde, antes) in pares:
                    r[campo + "_depois"] = pares[(onde, antes)]
    for r in registros:
        r["_junto"] = max((quantas.get((onde, r.get(campo + "_antes")), 1) for onde, _, campo in PONTOS), default=1) - 1


def fonte_agente(tudo=False):
    registro = _modulo_registro()
    if registro is None:
        return
    uid, home = os.getuid(), None
    if os.geteuid() == 0 and os.environ.get("SUDO_UID", "").isdigit():
        uid = int(os.environ["SUDO_UID"])
        try:
            import pwd
            home = pwd.getpwuid(uid).pw_dir
        except (KeyError, ImportError):
            home = None
    lidos = registro.ler(uid=uid, home=home)
    _ligar_pontos(lidos)
    for r in lidos:
        if not (r.get("tipo") in registro.TIPOS if tudo else registro.no_historico(r)):
            continue
        try:
            quando = datetime.fromisoformat(str(r.get("ts"))).timestamp()
        except ValueError:
            quando = None
        quem = r.get("rotina") or r.get("agente") or r.get("origem") or "agente"
        resumo = r.get("resumo") or f"{r.get('ferramenta', '?')} {r.get('alvo', '')}"
        if r.get("resultado") == "falhou":
            resumo += " (falhou)"
        if r.get("_fonte") == "reserva":
            resumo += " [registro de reserva]"
        yield {"id": "ag-" + str(r["id"]), "origem": "agente" if r.get("tipo") == "mudanca" else r.get("tipo"),
               "quando": quando, "resumo": f"[{quem}] {resumo}", "detalhe": r}


# ---------------------------------------------------------------- snapper

def _snapper_lista(config="root"):
    if not _var("GROS_SNAPPER_CMD") and (not _tem("snapper") or not os.path.exists("/etc/snapper/configs/" + config)):
        return None
    cod, out, _ = _rodar(_snapper() + ["--jsonout", "-c", config, "list", "--disable-used-space"], timeout=30, sudo_n=True)
    if cod != 0:
        cod, out, _ = _rodar(_snapper() + ["--jsonout", "-c", config, "list"], timeout=30, sudo_n=True)
    if cod != 0:
        return None
    try:
        dados = json.loads(out)
    except ValueError:
        return None
    return dados.get(config, []) if isinstance(dados, dict) else None


def _tem(cmd):
    if not _TESTE:
        return os.access(_bin(cmd), os.X_OK)
    from shutil import which
    return which(cmd) is not None


def pares_snapper():
    lista = _snapper_lista() or []
    por_numero = {s.get("number"): s for s in lista}
    for s in lista:
        if s.get("type") != "post" or s.get("pre-number") not in por_numero:
            continue
        pre = por_numero[s["pre-number"]]
        yield {"pre": pre["number"], "pos": s["number"], "inicio": _data_local(pre.get("date", "")),
               "fim": _data_local(s.get("date", "")), "descricao": pre.get("description") or s.get("description") or "",
               "userdata": pre.get("userdata") or {}}


def fonte_snapper(tudo=False):
    if _snapper_lista() is None and os.path.exists("/etc/snapper/configs/root") and not _var("GROS_SNAPPER_CMD"):
        yield {"id": "snap-?", "origem": "snapper", "quando": None, "resumo": "pares do snapper precisam de root: "
               "rode 'sudo gros changes list' para ver", "detalhe": {}, "_aviso": True}
        return
    for p in pares_snapper():
        if not tudo and p["userdata"].get("origem") == "gros-agent" and p["userdata"].get("tipo"):
            continue                       # o par de uma ação do agente: ela já está na lista, com o que fez
        yield {"id": f"snap-{p['pre']}-{p['pos']}", "origem": "snapper", "quando": p["inicio"],
               "resumo": f"par {p['pre']}..{p['pos']}: {p['descricao'] or '(sem descrição)'}", "detalhe": p}


# ---------------------------------------------------------------- juntar

FONTES = {"apt": fonte_apt, "etc": fonte_etc, "agente": fonte_agente, "snapper": fonte_snapper}


def todas(origens=None, tudo=False):
    itens = []
    for nome, f in FONTES.items():
        if origens and nome not in origens:
            continue
        try:
            itens += list(f(tudo=tudo) if nome in ("agente", "snapper") else f())
        except Exception as e:  # noqa: BLE001 — uma fonte quebrada não esconde as outras
            itens.append({"id": f"{nome}-?", "origem": nome, "quando": None, "resumo": f"não consegui ler ({e})",
                          "detalhe": {}, "_aviso": True})
    itens.sort(key=lambda i: i.get("quando") or 0, reverse=True)
    return itens


def achar(ident, itens=None):
    itens = itens if itens is not None else todas(tudo=True)
    exato = [i for i in itens if i["id"] == ident]
    if exato:
        return exato[0]
    prefixo = [i for i in itens if i["id"].startswith(ident) and not i.get("_aviso")]
    return prefixo[0] if len(prefixo) == 1 else None


# ---------------------------------------------------------------- desfazer

def _status_snapper(intervalo, config="root"):
    """Arquivos que mudaram na faixa, com o nome exato (espaço e tab inclusive); None se não deu para ler (precisa de root)."""
    cod, out, _ = _rodar(_snapper() + ["-c", config, "status", intervalo], timeout=60, sudo_n=True)
    return [m.group(1) for m in map(re.compile(r"\S+\s(/.*)").fullmatch, out.split("\n")) if m] if cod == 0 else None


def _undochange(config, faixa, arquivos=()):
    """O passo que volta só estes arquivos. Lista grande não cabe na linha de comando: vai pela entrada."""
    base = [*_snapper(), "-c", config, "undochange"]
    if len(arquivos) > 20:
        return [*base, "--input", "/dev/stdin", faixa], "\n".join(arquivos) + "\n"
    return [*base, faixa, *arquivos], None


def _coberto(arquivo, padroes):
    """O arquivo é um dos caminhos da ação, ou está dentro de um? (curinga do shell vale)"""
    partes = arquivo.split("/")
    for p in padroes:
        pedacos = p.rstrip("/").split("/")
        if len(partes) >= len(pedacos) and all(x == y or fnmatch.fnmatchcase(x, y) for x, y in zip(partes, pedacos)):
            return True
    return False


def _plano_dos_pontos(d):
    """Volta só o que a ação mudou, pelos pontos de antes e depois. None = falta o de depois. `sem_lista` = só o root lê os
    arquivos: serve para o show, e o undo para ali."""
    padroes = [c for c in (d.get("caminhos") or d.get("arquivos") or []) if isinstance(c, str) and c.startswith("/")]
    passos, entradas, todos, de_novo, lugares = [], [], [], [], []
    faixas = [(config, f"{d.get(campo + '_antes')}..{d.get(campo + '_depois')}") for _, config, campo in PONTOS if d.get(campo + "_antes")]
    sem_lista = {"como": "voltar só o que esta ação mudou, entre os pontos " + " e ".join(f"{x} ({c})" for c, x in faixas),
                 "passos": [_undochange(c, x)[0] for c, x in faixas], "arquivos": [], "sem_lista": True,
                 "aviso": "a lista dos arquivos só aparece como root (o undo pede a senha e mostra)"}
    for onde, config, campo in PONTOS:
        antes, depois = _numero(d.get(campo + "_antes")), _numero(d.get(campo + "_depois"))
        if not antes:
            continue
        if not depois:
            return None
        lista = _snapper_lista(config)
        if lista is None:
            return sem_lista
        origem = {s.get("number"): (s.get("userdata") or {}).get("origem") for s in lista}
        if not origem.get(antes) == origem.get(depois) == "gros-agent":
            return {"impossivel": f"os pontos {antes} e {depois} desta ação já foram apagados pela limpeza (ficam os mais novos)"}
        faixa = f"{antes}..{depois}"
        mudou = _status_snapper(faixa, config)
        if mudou is None:
            return sem_lista
        arquivos = [a for a in mudou if not HISTORICO.match(a) and (_coberto(a, padroes) if padroes else not RUIDO.match(a))]
        if not arquivos:
            continue
        passo, entrada = _undochange(config, faixa, arquivos)
        passos.append(passo)
        entradas.append(entrada)
        todos += arquivos
        lugares.append(f"par {faixa} {'da raiz' if onde == 'raiz' else 'do /home'}")
        de_novo += sorted(set(arquivos) & set(_status_snapper(f"{depois}..0", config) or []))
    if not todos:
        return {"impossivel": "nenhum arquivo mudou entre o ponto de antes e o de depois desta ação"}
    if d.get("etckeeper") and all(a.startswith("/etc/") for a in todos):
        return _plano_etc(d["etckeeper"])         # o git ainda junta com o que mudou depois no mesmo arquivo
    avisos = []
    if de_novo:
        avisos.append(f"{len(de_novo)} destes arquivos mudaram de novo depois desta ação, e essa mudança também se perde: "
                      + ", ".join(de_novo[:5]) + ("…" if len(de_novo) > 5 else ""))
    if not padroes and d.get("_junto"):
        avisos.append(f"mais {d['_junto']} ação(ões) feitas nos mesmos 20 segundos dividem este par e voltam junto")
    if not padroes and any(a.startswith("/home/") for a in todos):
        avisos.append("não deu para saber quais arquivos do /home são desta ação: a lista tem tudo o que mudou nele nesse tempo, "
                      "inclusive por você. Confira antes")
    return {"como": f"voltar {len(todos)} arquivo(s) ao que eram antes desta ação ({', '.join(lugares)})", "passos": passos,
            "entradas": entradas, "arquivos": todos, "aviso": ". ".join(avisos) or None}


def _arquivos_commit(h):
    cod, out, _ = _git_etc("show", "--name-only", "--format=", h)
    if cod != 0:
        return None
    return [os.path.join("/etc", l.strip()) for l in out.splitlines() if l.strip()]   # o repositório É o /etc


def _plano_etc(h):
    arquivos = _arquivos_commit(h)
    passos = [[_bin("git"), "-C", ETC_REPO, "revert", "--no-edit", h]]
    if not ETC_REPO_TESTE:
        passos.append([_bin("etckeeper"), "init"])            # reaplica dono e permissões guardados pelo etckeeper
    return {"como": f"reverter o commit {h[:10]} do /etc (git revert)", "passos": passos,
            "arquivos": arquivos or [], "aviso": None}


def _e_par_do_apt(p):
    """Par criado pelo apt: o snapper-apt do GROS marca origem=apt (a descrição dele é o comando, e a da
    atualização automática e a do Discover não dizem "apt"). Par marcado com outra origem (rotina,
    agente) não é do apt, diga a descrição o que disser. Sem marca nenhuma, só o do gancho do pacote
    snapper (ligado até o primeiro boot), cuja descrição é "apt": palavra inteira, "adaptação" não é apt."""
    origem = (p.get("userdata") or {}).get("origem")
    if origem:
        return origem == "apt"
    return re.search(r"\bapt\b", (p["descricao"] or "").lower()) is not None


def _par_do_apt(item):
    ini, fim = item["quando"], item.get("fim") or item["quando"]
    melhores = [p for p in pares_snapper() if p["inicio"] and abs(p["inicio"] - ini) <= 180
                and (not p["fim"] or p["fim"] >= fim - 180) and _e_par_do_apt(p)]
    return min(melhores, key=lambda p: abs(p["inicio"] - ini)) if melhores else None


def _voltar():
    caminho = os.path.join(_var("GROS_LIB", "/usr/lib/gros"), "mcp", "voltar")
    if _TESTE and not os.path.exists(caminho):
        caminho = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "agent", "mcp", "voltar")
    return os.path.normpath(caminho)


def _plano_sem_depois(d):
    """Ação no /home cujo ponto de "depois" não saiu: o dono diz o que volta."""
    antes = _numero(d.get("home_antes"))
    caminhos = [c for c in d.get("caminhos") or d.get("arquivos") or [] if isinstance(c, str) and c.startswith("/home/")]
    return {"impossivel": "o ponto de depois desta ação não foi criado. O de antes existe: gros snapshot undo "
            + " ".join([str(antes), *(shlex.quote(c) for c in caminhos)] if caminhos else [str(antes), "<arquivo ou pasta>"])}


def plano(item):
    """Devolve {'como', 'passos': [[cmd...]], 'arquivos', 'aviso'} ou {'impossivel': motivo}."""
    origem, d = item["origem"], item.get("detalhe") or {}
    if item.get("_aviso"):
        return {"impossivel": item["resumo"]}
    if origem == "snapper":
        intervalo = f"{d['pre']}..{d['pos']}"
        return {"como": f"voltar os arquivos do par do snapper {intervalo}",
                "passos": [_snapper() + ["-c", "root", "undochange", intervalo]],
                "arquivos": _status_snapper(intervalo) or [], "aviso": None}
    if origem == "etc":
        return _plano_etc(d["commit"])
    if origem == "apt":
        par = _par_do_apt(item)
        if par:
            intervalo = f"{par['pre']}..{par['pos']}"
            return {"como": f"voltar o sistema ao snapshot de antes deste apt (par {intervalo})",
                    "passos": [_snapper() + ["-c", "root", "undochange", intervalo]],
                    "arquivos": _status_snapper(intervalo) or [], "aviso": "depois, reinicie a máquina"}
        acoes = d.get("acoes") or {}
        dicas = []
        if acoes.get("Install"):
            dicas.append("sudo apt remove " + " ".join(p.split(":")[0] for p, _ in acoes["Install"]))
        if acoes.get("Remove") or acoes.get("Purge"):
            dicas.append("sudo apt install " + " ".join(p.split(":")[0] for p, _ in acoes.get("Remove", []) + acoes.get("Purge", [])))
        if acoes.get("Upgrade"):
            dicas.append("versões novas não voltam sozinhas sem snapshot (gros snapshot list)")
        return {"impossivel": "não achei par do snapper para este apt. À mão: " + ("; ".join(dicas) or "nada a sugerir")}
    if origem == "agente":
        if d.get("escopo") == "usuario":           # nenhum comando sai do registro: o agente consegue escrever nele
            era = d.get("anterior")
            ferramenta = str(d.get("ferramenta") or "").removeprefix("mcp__gros__")
            if ferramenta in VOLTAM_NA_CONTA and isinstance(era, dict) and era and None not in era.values():
                era = json.dumps(era, ensure_ascii=False)          # quem confere os valores é o voltar
                return {"como": f"chamar a ferramenta {ferramenta} de novo, com o que valia antes: {era}",
                        "passos": [[_voltar(), ferramenta, era]], "arquivos": [], "aviso": None, "na_conta": True}
            return {"impossivel": "só mexeu na sua conta, que o snapshot da raiz não cobre. "
                    + (f"Antes era: {json.dumps(era, ensure_ascii=False)}" if era is not None else "O valor de antes não foi guardado")}
        p = _plano_dos_pontos(d) if d.get("snapshot_antes") or d.get("home_antes") else None
        if p and not ("impossivel" in p and d.get("etckeeper")):
            return p
        if d.get("etckeeper"):
            return _plano_etc(d["etckeeper"])
        if d.get("home_antes"):
            return _plano_sem_depois(d)
        n = d.get("snapshot_antes")
        if n is not None:
            arquivos = [a for a in (d.get("arquivos") or []) if a.startswith("/")]
            fora = [a for a in arquivos if a.startswith("/home/")]
            if fora:
                return {"impossivel": "o arquivo está no /home, que o snapshot da raiz não cobre: use o git do "
                                      "projeto (ou o histórico do editor) para voltar " + ", ".join(fora)}
            if arquivos:
                return {"como": f"voltar {len(arquivos)} arquivo(s) ao snapshot {n}, tirado antes desta ação",
                        "passos": [_snapper() + ["-c", "root", "undochange", f"{n}..0", *arquivos]],
                        "arquivos": arquivos, "aviso": None}
            todos = _status_snapper(f"{n}..0") or []
            return {"como": f"voltar a raiz inteira ao snapshot {n}, tirado antes desta ação",
                    "passos": [_snapper() + ["-c", "root", "undochange", f"{n}..0"]], "arquivos": todos,
                    "aviso": f"isto desfaz TUDO o que mudou na raiz desde o snapshot {n}, inclusive coisas feitas "
                             "depois desta ação"}
        era = d.get("anterior")
        return {"impossivel": "esta ação não tem snapshot nem commit do etckeeper associado"
                + (f". Antes era: {json.dumps(era, ensure_ascii=False)}" if era is not None else "")}
    return {"impossivel": f"registros do tipo '{origem}' não se desfazem (são avisos)"}


# ---------------------------------------------------------------- comandos

def cmd_list(a, gros):
    itens = todas(set(a.origem) if a.origem else None, a.tudo)[: a.n]
    if a.json:
        print(json.dumps(itens, ensure_ascii=False, indent=1, default=str))
        return
    if not itens:
        print("nada registrado ainda.")
        return
    print(f"{'ID':<22} {'QUANDO':<17} {'ORIGEM':<8} O QUÊ")
    for i in itens:
        print(f"{i['id']:<22} {_quando(i.get('quando')):<17} {i['origem']:<8} {i['resumo'][:110]}")
    print("\ndetalhes: gros changes show <id> · desfazer: gros changes undo <id>")


def detalhes(item):
    """O `show --json`: a mudança com os mesmos campos, venha da fonte que vier (é o que o mudancas_mostrar lê)."""
    d, p, quando = item.get("detalhe") or {}, plano(item), item.get("quando")
    pode = "impossivel" not in p
    quem = {"apt": d.get("pedido_por") or "apt", "etc": d.get("autor")}.get(item["origem"]) or d.get("rotina") or d.get("agente") or d.get("origem")
    if item["origem"] == "snapper":
        quem = (d.get("userdata") or {}).get("origem")
    faixa = next((x for passo in p.get("passos", []) if "undochange" in passo for x in passo[passo.index("undochange") + 1:][:1]), None)
    arquivos = p.get("arquivos") or d.get("arquivos") or []
    return {"id": item["id"], "origem": item["origem"], "resumo": item["resumo"], "quem": quem,
            "quando": datetime.fromtimestamp(quando).astimezone().isoformat(timespec="seconds") if quando else None,
            "motivo": d.get("motivo"), "ferramenta": d.get("ferramenta"), "resultado": d.get("resultado"), "erro": d.get("erro"),
            "comandos": d.get("comandos") or ([d["comando"]] if d.get("comando") else []),
            "pacotes": {acao: [n.split(":")[0] for n, _ in ps] for acao, ps in (d.get("acoes") or {}).items()},
            "arquivos": arquivos, "anterior": d.get("anterior"),
            "desfazer": {"pode": pode, "como": p.get("como"), "porque_nao": p.get("impossivel"), "aviso": p.get("aviso"),
                         "faixa": faixa, "comando_do_dono": f"gros changes undo {item['id']}" if pode else None,
                         "toca_trava": pode and (_toca_trava(arquivos) or any(_toca_trava(passo) for passo in p["passos"]))}}


def cmd_show(a, gros):
    item = achar(a.id) if a.id else None
    if not item:
        gros.erro(f"não achei '{a.id}'. Veja os ids em: gros changes list")
    if a.json:
        print(json.dumps(detalhes(item), ensure_ascii=False, indent=1, default=str))
        return
    print(f"{item['id']} · {item['origem']} · {_quando(item.get('quando'))}\n{item['resumo']}\n")
    d = item.get("detalhe") or {}
    if item["origem"] == "etc" and d.get("commit"):
        cod, out, _ = _git_etc("show", "--stat", "--format=%an  %aI%n%n%s%n", d["commit"])
        print(out if cod == 0 else "(precisa de root para ver o commit: sudo gros changes show ...)")
    elif item["origem"] == "snapper":
        arquivos = _status_snapper(f"{d['pre']}..{d['pos']}")
        print("\n".join(arquivos[:80]) if arquivos is not None else "(precisa de root: sudo gros changes show ...)")
        if arquivos and len(arquivos) > 80:
            print(f"… e mais {len(arquivos) - 80}")
    else:
        print(json.dumps({k: v for k, v in d.items() if not k.startswith("_")}, ensure_ascii=False, indent=2, default=str))
    p = plano(item)
    print("\ndesfazer:", p.get("como") or ("não dá: " + p["impossivel"]))


def cmd_undo(a, gros):
    if not a.id:
        gros.erro("uso: gros changes undo <id>   (veja os ids em: gros changes list)")
    if not sys.stdin.isatty():
        gros.erro("'gros changes undo' só roda num terminal de verdade, por você (pede confirmação).")
    item = achar(a.id)
    if not item:
        gros.erro(f"não achei '{a.id}'. Veja os ids em: gros changes list")
    d = item.get("detalhe") or {}
    if os.geteuid() != 0 and (item["origem"] in ("snapper", "apt") or d.get("snapshot_antes") or d.get("home_antes")):
        subprocess.run([_bin("sudo"), "-v"])         # a lista dos arquivos só o root lê; sem ela não há o que confirmar
    p = plano(item)
    if "impossivel" in p:
        gros.erro(f"não dá para desfazer {item['id']} automaticamente: {p['impossivel']}")
    if p.get("sem_lista"):
        gros.erro("não consegui ler a lista do que esta ação mudou: precisa da sua senha. Nada foi feito.")
    if p.get("na_conta") and os.geteuid() == 0:
        gros.erro("isto só mexe na sua conta: rode sem sudo.")
    trava = _toca_trava(p["arquivos"]) or any(_toca_trava([x]) for passo in p["passos"] for x in passo)
    print(f"Desfazer {item['id']} ({_quando(item.get('quando'))}): {item['resumo']}\n")
    print(f"Como: {p['como']}.")
    if p["arquivos"]:
        print(f"Arquivos afetados ({len(p['arquivos'])}):")
        for arq in p["arquivos"][:15]:
            print(f"    {arq}")
        if len(p["arquivos"]) > 15:
            print(f"    … e mais {len(p['arquivos']) - 15}")
    if p.get("aviso"):
        print(f"\nATENÇÃO: {p['aviso']}.")
    if trava:
        print("\nIsto mexe nas travas do agente (nível, sudo ou configuração do Claude): vai pedir a sua senha.")
    print("\nComandos:\n" + "\n".join("    " + " ".join(shlex.quote(x) for x in passo) for passo in p["passos"]))
    if input("\nDigite SIM para desfazer: ").strip() != "SIM":
        gros.erro("cancelado.")
    for passo, entrada in zip(p["passos"], p.get("entradas") or [None] * len(p["passos"])):
        r = subprocess.run(passo if p.get("na_conta") else _como_root(passo, forcar_senha=trava),
                           **({"input": entrada, "text": True} if entrada else {}))
        if r.returncode != 0:
            gros.erro(f"falhou em: {' '.join(passo)} (código {r.returncode}). Nada mais foi feito depois disso.")
    registro = _modulo_registro()
    if registro:
        registro.anotar({"tipo": "mudanca", "origem": "dono", "ferramenta": "gros changes undo", "alvo": item["id"],
                         "classe": "sistema", "resultado": "ok", "resumo": f"desfez {item['id']}: {item['resumo'][:120]}"})
    print(f"\npronto: {item['id']} desfeito." + (f" {p['aviso'].capitalize()}." if p.get("aviso") else ""))


def registrar(sub, gros):
    p = sub.add_parser("changes", help="histórico unificado (apt, /etc, agente, snapper) e desfazer")
    p.add_argument("acao", choices=["list", "show", "undo"])
    p.add_argument("id", nargs="?")
    p.add_argument("-n", type=int, default=30, help="quantos mostrar (list)")
    p.add_argument("--origem", action="append", choices=sorted(FONTES), help="só esta origem (pode repetir)")
    p.add_argument("--tudo", action="store_true", help="inclui edições de projeto, avisos, configuração e pendências")
    p.add_argument("--json", action="store_true")
    p.set_defaults(f=lambda a: {"list": cmd_list, "show": cmd_show, "undo": cmd_undo}[a.acao](a, gros))
    return ["changes"]
