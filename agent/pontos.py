"""Pontos de restauração do agente (planos 3.6 e 5.4): o par antes/depois de cada ação que muda o sistema.

Quem usa: portao-de-risco (o "antes"), auditoria e resumo (o "depois"), ponto-da-sessao e gros_mcp/auditoria.py.
Quem CRIA o snapshot é sempre o root, pelo snapshot-criar (`gros snapshot create --auto` chega nele em qualquer nível, sem
senha). Aqui se decide de qual subvolume, e se guarda qual ponto é de qual ação.

  raiz   configuração root do snapper: /
  home   configuração home do snapper: /home
O resto (pendrive, ext4, bancos, bags, /var/log) não tem ponto: para o portão, é "sem snapshot".

Rajada: ações que começam a menos de RAJADA_S do mesmo "antes" dividem um par. O "depois" dele sai quando a rajada passou
e nenhuma ação dela está rodando: no fim da própria ação demorada, na ferramenta seguinte, ou no fim da resposta (resumo).

Estado:
  /run/gros/pontos-<uid>.json     do root: o último ponto de cada subvolume. É por ele que o portão reaproveita um "antes":
                                  numa pasta do usuário, o agente escreveria "acabei de tirar" sem ter tirado
  ESTADO/pontos/<tool_use_id>     as ações em curso, e abertos.json, os pares sem "depois". São do usuário: quem mexer
                                  neles só estraga o próprio desfazer, porque o snapshot-criar confere cada número
Somente biblioteca padrão.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time

import ganchos

ONDE = ("raiz", "home")
CONFIG = {"raiz": "root", "home": "home"}
RAJADA_S = 20
ESQUECE_S = 6 * 3600                 # ação em curso há mais tempo que isto foi negada ou morreu sem avisar
RUN = ganchos.ajuste("GROS_PONTOS_RUN", "/run/gros")
COMANDO = ganchos.ajuste("GROS_SNAPSHOT_CMD", "/usr/bin/gros snapshot create --auto")
MOUNTINFO = ganchos.ajuste("GROS_MOUNTINFO", "/proc/self/mountinfo")
SNAPPER_CONFIGS = ganchos.ajuste("GROS_SNAPPER_CONFIGS", "/etc/snapper/configs")
PASTA = os.path.join(ganchos.ESTADO, "pontos")
ABERTOS = os.path.join(PASTA, "abertos.json")

# some sozinho ou se refaz: não há o que restaurar
VOLATEIS = {"tmpfs", "devtmpfs", "proc", "sysfs", "devpts", "cgroup2", "securityfs", "debugfs", "tracefs", "configfs", "pstore",
            "bpf", "mqueue", "hugetlbfs", "efivarfs", "fusectl", "ramfs", "autofs", "binfmt_misc"}
REFAZ = ("/var/cache", "/tmp", "/var/tmp")
# comandos de arquivo em que dá para dizer exatamente o que é mexido; em qualquer outro, na dúvida, vão os dois pontos
EM_TODOS = {"rm", "rmdir", "unlink", "shred", "srm", "wipe", "truncate", "touch", "mkdir", "tee", "chmod", "chown", "chgrp",
            "chattr", "setfacl"}
COPIAS = {"cp", "install", "rsync", "ln", "mv"}
FIND_AGE = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"}
PRIMEIRO_NAO_E_ARQUIVO = {"chmod", "chown", "chgrp", "chattr"}
RE_INCERTO = re.compile(r"[$`]|\(SUBST\)|__ARG_")


# ---------------------------------------------------------------- de qual subvolume é um caminho

def _montagens() -> list[tuple[str, str]]:
    """[(ponto de montagem, tipo)], do mais fundo para o mais raso; montado por cima de outro, vale o último."""
    d = {}
    try:
        with open(MOUNTINFO, encoding="utf-8", errors="surrogateescape") as f:
            for linha in f:
                antes, _, depois = linha.partition(" - ")
                ponto = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), antes.split()[4])
                d[ponto] = depois.split()[0]
    except (OSError, IndexError):
        return []
    return sorted(d.items(), key=lambda x: len(x[0]), reverse=True)


def tem_config(onde: str) -> bool:
    return os.path.exists(os.path.join(SNAPPER_CONFIGS, CONFIG[onde]))


def _dentro(p: str, base: str) -> bool:
    return p == base or p.startswith(base.rstrip("/") + "/")


def _que_existe(p: str) -> str:
    while not os.path.lexists(p) and p != "/":
        p = os.path.dirname(p)
    return p


def onde_fica(caminho: str, montagens=None) -> str | None:
    """"raiz", "home", "" (não precisa de ponto) ou None (nenhum snapshot cobre). O link não é seguido, a pasta dele sim."""
    caminho = os.path.join(os.path.realpath(os.path.dirname(caminho)), os.path.basename(caminho)) if caminho != "/" else "/"
    if any(_dentro(caminho, r) for r in REFAZ):
        return ""
    ponto, tipo = next(((p, t) for p, t in (_montagens() if montagens is None else montagens) if _dentro(caminho, p)), ("/", ""))
    if tipo in VOLATEIS:
        return ""
    if ponto not in ("/", "/home") or ponto == "/home" and not (
            tipo == "btrfs" and tem_config("home")):
        return None
    try:                              # subvolume dentro de subvolume não entra no snapshot do de fora
        if os.lstat(_que_existe(caminho)).st_dev != os.stat(ponto).st_dev:
            return None
    except OSError:
        pass
    return "raiz" if ponto == "/" else "home"     # a raiz fora do btrfs aparece como "não consegui criar", como sempre foi


# ---------------------------------------------------------------- o que uma ação mexe

class Alcance:
    """O que uma chamada mexe: `onde` = subvolumes que precisam de ponto; `fora` = caminhos que nenhum ponto cobre;
    `caminhos` = a lista exata (com curinga) quando deu para saber, senão None."""

    def __init__(self):
        self.onde: set[str] = set()
        self.fora: list[str] = []
        self.caminhos: list[str] | None = []

    def mexe(self, caminho: str, montagens) -> None:
        fixo = re.split(r"/[^/]*[*?\[]", caminho, maxsplit=1)[0] or "/"
        lugar = onde_fica(fixo, montagens)
        if lugar is None:
            self.fora.append(caminho)
        elif lugar:
            self.onde.add(lugar)
            if self.caminhos is not None:
                self.caminhos.append(caminho)

    def duvida(self, *lugares: str) -> None:
        self.onde.update(lugares)
        self.caminhos = None


def _alvos_de_arquivo(nome: str, t: list[str], ctx, c) -> list[str] | None:
    """Os caminhos que um comando de arquivo mexe, ou None se não deu para ler."""
    if nome == "find":
        return c._raizes_find(t, ctx)
    if nome in COPIAS:
        origens, destino = c._origens_e_destino(nome, t, ctx)
        if destino is None:
            return None
        return [destino] + ([c.normalizar(o, ctx) for o in origens] if nome == "mv" else [])
    livres = [a for a in t[1:] if not a.startswith("-") or a == "-"]
    if nome in PRIMEIRO_NAO_E_ARQUIVO and not any(a.startswith("--reference") for a in t):
        livres = livres[1:]
    if nome == "setfacl" or not livres:
        return None
    return [c.normalizar(a, ctx) for a in livres]


def _do_bash(comando: str, cwd: str, a: Alcance, montagens, prof: int = 0) -> None:
    import classificar as c
    ctx = c.Ctx(home=os.path.expanduser("~"), cwd=cwd)
    partes, subs = c.dividir(comando)
    for texto, _ in partes:
        for alvo in c.alvos_redirecionamento(texto):
            if RE_INCERTO.search(alvo):
                a.duvida(*ONDE)
            elif not alvo.startswith("&"):
                a.mexe(c.normalizar(alvo, ctx), montagens)
        t = c.descascar(c.separar_redirecionamentos(c.expandir_chaves(texto))[0])[0]
        if not t:
            continue
        nome = os.path.basename(t[0])
        if nome in ("cd", "pushd"):
            destino = next((x for x in t[1:] if not x.startswith("-")), "~")
            if RE_INCERTO.search(destino):
                a.duvida(*ONDE)
            else:
                ctx.cwd = c.normalizar(destino, ctx)
            continue
        de_arquivo = nome in EM_TODOS or nome in COPIAS or nome == "find" and any(x in FIND_AGE for x in t)
        if not de_arquivo and (nome in c.LEITURA or nome == "find") and c.classificar("Bash", texto, ctx)[0] == "leitura":
            continue
        alvos = _alvos_de_arquivo(nome, t, ctx, c) if de_arquivo else []
        if alvos is None or any(RE_INCERTO.search(x) for x in t[1:]):
            a.duvida(*ONDE)
        elif de_arquivo:
            for p in alvos:
                a.mexe(p, montagens)
        else:
            args = t[1:]
            programa = next((x for x in args if not x.startswith("-")), None)
            if nome == "sed" and programa and not any(x.startswith(("-e", "-f", "--expression", "--file")) for x in args):
                args.remove(programa)                                                    # s/a/b/ não é caminho
            citados = [c.normalizar(x, ctx) for x in args if "/" in x or x == "~"]
            a.duvida("raiz", *(["home"] if any(onde_fica(p, montagens) == "home" for p in citados) else []))
    for s in subs:
        if prof < 3:
            _do_bash(str(s), ctx.cwd, a, montagens, prof + 1)
        else:
            a.duvida(*ONDE)


def alcance(ferramenta: str, entrada: dict, cwd: str) -> Alcance:
    """De quais subvolumes a chamada precisa de ponto. Na dúvida, dos dois: um snapshot a mais não custa nada."""
    a, montagens = Alcance(), _montagens()
    try:
        if ferramenta == "Bash":
            _do_bash(str(entrada.get("command") or ""), cwd, a, montagens)
        elif entrada.get("file_path") or entrada.get("notebook_path"):
            p = os.path.expanduser(str(entrada.get("file_path") or entrada["notebook_path"]))
            a.mexe(os.path.normpath(os.path.join(cwd, p)), montagens)
        else:                                       # ferramenta de MCP: a raiz sempre, a home se algum argumento é de lá
            textos = [os.path.expanduser(v) for v in entrada.values() if isinstance(v, str) and v[:1] in "/~"]
            a.duvida("raiz", *(["home"] if any(onde_fica(p, montagens) == "home" for p in textos if p[:1] == "/") else []))
    except Exception:  # noqa: BLE001 — linha que não se deixa ler
        a.duvida(*ONDE)
    if not a.onde and not a.fora:
        a.duvida("raiz")
    if "home" in a.onde and not tem_config("home"):
        a.onde = {"raiz"}                           # veio da dúvida: a home está na raiz, ou nenhum ponto a cobre
        if onde_fica(os.path.expanduser("~"), montagens) is None:
            a.fora.append("~")
    return a


# ---------------------------------------------------------------- criar

def marca(onde: str, qual: str = "ultimo") -> dict | None:
    """O último ponto que o root criou neste subvolume para este usuário: {"numero", "tipo", "idade"}. qual="pre": o último
    "antes" que ainda não tem o "depois"."""
    try:
        with open(os.path.join(RUN, f"pontos-{os.getuid()}.json"), encoding="utf-8") as f:
            m = json.load(f)[onde][qual]
        idade = time.time() - float(m["ts"])
        return {"numero": int(m["numero"]), "tipo": str(m.get("tipo") or qual), "idade": idade} if idade >= 0 else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def ambiente_limpo() -> dict:
    """Só o necessário para o gros rodar: o resto do ambiente da sessão (GROS_*, PYTHON*, LD_*…) fica de fora."""
    return {"PATH": ganchos.PATH_SEGURO, "HOME": os.path.expanduser("~"), "LANG": os.environ.get("LANG") or "C.UTF-8"}


def criar(tipo: str, onde: str, descricao: str, antes: int | None = None, prazo: float = 15) -> tuple[int | None, str]:
    """(número, "") ou (None, por quê). tipo: pre, post (com `antes`), sessao ou unico."""
    m = marca(onde, "pre") if tipo == "pre" else None
    if m and m["idade"] < RAJADA_S:
        return m["numero"], ""
    args = shlex.split(COMANDO) + ["--tipo", tipo, "--onde", onde] + (["--antes", str(antes)] if antes else [])
    import registro
    try:
        r = subprocess.run(args + ["--", registro.redigir(descricao, 120)], capture_output=True, text=True, errors="replace", timeout=prazo,
                           env=ambiente_limpo(), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return None, type(e).__name__
    linhas = r.stdout.split()
    if r.returncode != 0 or not linhas or not linhas[-1].isdigit():
        return None, (r.stderr.strip().splitlines() or [f"código {r.returncode}"])[-1][:200]
    return int(linhas[-1]), ""


# ---------------------------------------------------------------- o par de cada ação

class _Trava:
    """Dois hooks ao mesmo tempo (ferramentas em paralelo) não fecham o mesmo par."""

    def __enter__(self):
        import fcntl
        self.f = None
        try:
            os.makedirs(PASTA, mode=0o700, exist_ok=True)
            self.f = open(os.path.join(PASTA, ".trava"), "w")  # noqa: SIM115
            fcntl.flock(self.f, fcntl.LOCK_EX)
        except OSError:
            pass                                   # sem pasta da sessão perde-se o "depois", não o ponto de volta

    def __exit__(self, *_):
        if self.f:
            self.f.close()


def _ler(caminho: str) -> dict:
    try:
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar(caminho: str, dados: dict) -> None:
    try:
        with open(caminho + ".novo", "w", encoding="utf-8") as f:
            json.dump(dados, f)
        os.replace(caminho + ".novo", caminho)
    except OSError:
        pass


def _arquivo(tool_use_id) -> str:
    return os.path.join(PASTA, "acao-" + (re.sub(r"[^A-Za-z0-9_-]", "", str(tool_use_id or ""))[:80] or "sem-id") + ".json")


def _em_curso() -> dict[str, dict]:
    try:
        nomes = [os.path.join(PASTA, n) for n in os.listdir(PASTA) if n.startswith("acao-") and n.endswith(".json")]
    except OSError:
        return {}
    return {n: _ler(n) for n in nomes}


def comecar(dados: dict, a: Alcance, descricao: str) -> tuple[dict | None, str]:
    """Os pontos de antes da ação: ({"raiz": 12, "home": 3}, "") ou (None, por quê). Antes deles fecha o par anterior: o
    "depois" tirado só no fim desta ação levaria junto o que ela mudou."""
    feitos, pontos, onde, porque = [], {}, "", ""
    with _Trava():
        abertos = _ler(ABERTOS)
        if abertos:
            feitos = _fechar_vencidos(abertos, _em_curso(), forcar=False, prazo=4)
            _gravar(ABERTOS, abertos)
        for onde in sorted(a.onde, reverse=True):
            n, porque = criar("pre", onde, descricao, prazo=5 if feitos else 7)       # o hook tem 20 s no total
            if n is None:
                break
            pontos[onde] = n
        else:
            _gravar(_arquivo(dados.get("tool_use_id")), {"pontos": pontos, "caminhos": a.caminhos,
                                                         "sessao": dados.get("session_id"), "ts": time.time()})
            porque = ""
    anotar_pares(feitos, "portao")
    return (None, f"{onde}: {porque}") if porque else (pontos, "")


def _fechar_vencidos(abertos: dict, em_curso: dict, forcar: bool, prazo: float = 10) -> list[dict]:
    usados = {f"{o}:{n}" for d in em_curso.values() if 0 <= time.time() - float(d.get("ts") or 0) < ESQUECE_S
              for o, n in (d.get("pontos") or {}).items()}
    feitos = []
    for chave, p in list(abertos.items()):
        if chave in usados or not forcar and 0 <= time.time() - float(p.get("ts") or 0) < RAJADA_S:
            continue
        onde, _, antes = chave.partition(":")
        depois, porque = criar("post", onde, str(p.get("descricao") or "depois"), int(antes), prazo=prazo)
        if depois is None and "já tem o depois" in porque:         # a rajada fechou enquanto esta ação ainda rodava
            depois, porque = criar("unico", onde, str(p.get("descricao") or "depois"), prazo=prazo)
        del abertos[chave]                         # não deu: tentar de novo a cada ferramenta só gastaria tempo
        if depois is not None:
            feitos.append({"onde": onde, "antes": int(antes), "depois": depois, "acoes": int(p.get("acoes") or 1)})
    return feitos


def terminar(dados: dict, mudou: bool, trocar: dict | None = None) -> tuple[dict, list[dict]]:
    """Fim de uma ação. ({"pontos", "caminhos"} dela, [pares que fecharam agora]). `trocar`: o "antes" que valeu de verdade
    (o gros-mcp tira outro se a aprovação demorou)."""
    if not os.path.isdir(PASTA):
        return {}, []
    with _Trava():
        caminho = _arquivo(dados.get("tool_use_id"))
        acao = _ler(caminho)
        try:
            os.unlink(caminho)
        except OSError:
            pass
        abertos = _ler(ABERTOS)
        if mudou:
            acao["pontos"] = {**(acao.get("pontos") or {}), **(trocar or {})}
            for onde, n in acao["pontos"].items():
                p = abertos.setdefault(f"{onde}:{n}", {"ts": acao.get("ts") or time.time(), "acoes": 0})
                p["acoes"] += 1
                p["descricao"] = "depois: " + str(dados.get("tool_name") or "?") + " " + ganchos.alvo_de("", dados.get("tool_input"))[:90]
        elif not abertos:
            return acao, []
        feitos = _fechar_vencidos(abertos, _em_curso(), forcar=False)
        _gravar(ABERTOS, abertos)
        return acao, feitos


def fechar_tudo(sessao, prazo: float = 4) -> list[dict]:
    """Fim da resposta do Claude: nada desta sessão está mais rodando (o que sobrou foi negado), e os pares se fecham."""
    if not os.path.isdir(PASTA):
        return []
    with _Trava():
        em_curso = _em_curso()
        for caminho, d in list(em_curso.items()):
            if d.get("sessao") == sessao or not 0 <= time.time() - float(d.get("ts") or 0) < ESQUECE_S:
                del em_curso[caminho]
                try:
                    os.unlink(caminho)
                except OSError:
                    pass
        abertos = _ler(ABERTOS)
        if not abertos:
            return []
        feitos = _fechar_vencidos(abertos, em_curso, forcar=True, prazo=prazo)
        _gravar(ABERTOS, abertos)
        return feitos


def no_registro(acao: dict, feitos: list[dict]) -> dict:
    """Os campos da ação no mudancas.jsonl: snapshot_antes e snapshot_depois (raiz), home_antes e home_depois, caminhos."""
    campos = {}
    for onde, n in (acao.get("pontos") or {}).items():
        nome = "snapshot" if onde == "raiz" else onde
        campos[f"{nome}_antes"] = n
        campos[f"{nome}_depois"] = next((p["depois"] for p in feitos if (p["onde"], p["antes"]) == (onde, n)), None)
    if campos and acao.get("caminhos"):
        campos["caminhos"] = acao["caminhos"] if len(json.dumps(acao["caminhos"])) < 6000 else None
    return campos


def anotar_pares(pares: list[dict], origem: str) -> None:
    """O "depois" que saiu quando a linha da ação já estava no histórico: o `gros changes` junta os dois pelo "antes"."""
    import registro
    for p in pares:
        registro.anotar({"tipo": "aviso", "origem": origem, "par": p,
                         "resumo": f"par {p['antes']}..{p['depois']} da {p['onde']} fechado"})


# ---------------------------------------------------------------- começo da sessão

def arquivo_da_sessao(sessao) -> str:
    return os.path.join(ganchos.ESTADO, "ponto-da-sessao", re.sub(r"[^A-Za-z0-9_-]", "", str(sessao or "?"))[:80] + ".json")


def da_sessao(sessao) -> dict:
    """{"raiz": n, "home": n} de quando a sessão abriu, ou {}."""
    return {k: v for k, v in _ler(arquivo_da_sessao(sessao)).items() if k in ONDE and isinstance(v, int)}
