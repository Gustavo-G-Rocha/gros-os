"""Perfil da sessão do Claude: Operador ou Dev (plano 5.3, ADR 0020). Somente biblioteca padrão.

A marca é a PASTA EM QUE A SESSÃO ABRIU, nunca variável do GROS: aberta em ganchos.PASTA_OPERADOR (o que `gros claude`
faz) é Operador; em qualquer outra, Dev. No hook a pasta vem do CLAUDE_PROJECT_DIR, que o Claude Code põe e que não
muda com `cd` (o `cwd` da entrada muda). No gros-mcp, da pasta em que o servidor nasceu. Sem saber, é Dev.

Quem usa: portao-de-risco (regra), gros_mcp/portao.py (so_leitura) e contexto. Só aperta: o piso vale igual nos dois perfis.
"""
from __future__ import annotations

import json
import os
import re
import shlex

import ganchos

DICA = "O perfil Dev só mexe no projeto; para mexer no sistema, abra o Operador num terminal com: gros claude"
# o "claude …" que só informa ou cuida do próprio programa (o que muda login ou MCP já é piso no classificador). Palavra que
# não é subcomando vira pedido e abre sessão: `claude config` é assim desde que o subcomando saiu
CLAUDE_SEM_SESSAO = {"mcp", "plugin", "plugins", "doctor", "update", "upgrade", "install", "auth", "setup-token",
                     "--version", "-v", "--help", "-h"}
RODA_PACOTE_NPM = {"npx", "pnpx", "bunx", "npm", "pnpm", "yarn", "bun"}
RE_CLAUDE_NO_NPM = re.compile(r"@anthropic-ai/claude-code|(?:^|\s)claude(?:\s|$)")
RE_CLAUDE_AGENDADO = re.compile(r"\bclaude\b|\bgros\s+ask\b")
# organizam a própria sessão; as que o subagente chamar passam por aqui de novo
ROTINA_LIVRES = {"Agent", "Task", "SubagentHandback", "EnterPlanMode"}
# Caches do Bash cercado, à parte dos do dono: o que a cerca grava não pode entrar numa compilação feita fora dela
CACHES_DEV = "~/.cache/gros/dev"
CACHES = {"CCACHE_DIR": "ccache", "npm_config_cache": "npm", "PIP_CACHE_DIR": "pip", "UV_CACHE_DIR": "uv"}
# regra "allow" destas o Claude Code soma ao que a cerca deixa gravar ou acessar na rede
REGRA_ABRE_CERCA = {"Edit", "Write", "MultiEdit", "NotebookEdit", "WebFetch", "*"}
LIMITE_AJUSTE = 1 << 20
FUNDO_AJUSTE = 100              # níveis: os ajustes do Claude Code têm meia dúzia


def e_operador(pasta) -> bool:
    return isinstance(pasta, str) and os.path.isabs(pasta) \
        and os.path.realpath(pasta) == os.path.realpath(ganchos.PASTA_OPERADOR)


def da_sessao() -> str:
    """Perfil visto de um hook."""
    return "operador" if e_operador(os.environ.get("CLAUDE_PROJECT_DIR")) else "dev"


def rotina_com_ia() -> bool:
    """Sessão aberta por rotina agendada. Aqui a variável serve: quem a definir só perde poder."""
    return ganchos.em_rotina().startswith("ia-")


def so_leitura(nasceu_em) -> str:
    """Porque o gros-mcp desta sessão só lê ("" = pode escrever). `nasceu_em`: pasta em que o servidor nasceu."""
    if rotina_com_ia():
        return "rotina agendada com IA só lê, em qualquer nível"
    if e_operador(nasceu_em) and e_operador(os.environ.get("CLAUDE_PROJECT_DIR") or nasceu_em):
        return ""
    return f"no perfil Dev o gros-mcp só lê. {DICA}"


def descricao() -> str:
    """Linha do resumo de abertura da sessão (hook contexto)."""
    if da_sessao() == "operador":
        return "Perfil desta sessão: Operador (mexe no sistema, dentro do nível de autonomia e do piso)."
    return ("Perfil desta sessão: Dev (só o projeto). sudo, gros-mcp de escrita e abrir outra sessão do Claude são negados; o "
            "Bash roda isolado: grava no projeto e no $TMPDIR (pip, uv, npm e ccache usam caches só do Dev), a rede vai a uma "
            "lista de domínios, git push e gh ficam para o dono, e não alcança serial, vídeo nem os nós ROS de fora (para "
            "olhá-los, as leituras do gros-mcp). O dono abre o Operador num terminal com `gros claude`.")


def preparar_pastas() -> None:
    """Pastas fora do projeto em que o isolamento deixa gravar: a liberação só vale para pasta que já existe."""
    # o `gros ros on` manda o log do ROS para ~/.local/state; sem ele, o ROS usa ~/.ros/log
    for pasta, modo in ((ganchos.pasta_da_quarentena(), 0o700), ("~/.ros/log", 0o755), ("~/.local/state/ros/log", 0o755),
                        (CACHES_DEV, 0o755)):
        try:
            os.makedirs(os.path.expanduser(pasta), mode=modo, exist_ok=True)
        except OSError:
            pass


def apontar_caches() -> None:
    """No Dev, os comandos do Bash usam os caches de CACHES_DEV: com o do dono, só leitura na cerca, o ccache para com
    erro em vez de seguir sem cache. O Claude Code roda o CLAUDE_ENV_FILE antes de cada comando."""
    arquivo = os.environ.get("CLAUDE_ENV_FILE")
    if not arquivo or da_sessao() != "dev":
        return
    base = os.path.expanduser(CACHES_DEV)
    try:
        with open(arquivo, "a", encoding="utf-8") as f:
            f.writelines(f"export {k}={shlex.quote(os.path.join(base, v))}\n" for k, v in CACHES.items())
    except OSError:
        pass


def _abre_sessao(t: list, c) -> bool:
    if not t:
        return False
    nome, args = os.path.basename(t[0]), t[1:]
    if nome in RODA_PACOTE_NPM and any(RE_CLAUDE_NO_NPM.search(a) for a in args):     # npx @anthropic-ai/claude-code
        return nome != "npm" or bool({"exec", "exe", "x"} & set(c._sub(t)))           # npm install, npm view: só o pacote
    if any(a.startswith("@anthropic-ai/claude-code") for a in args):
        return nome not in ("npm", "apt", "apt-get")
    if nome == "gros":
        return c._sub(t)[:1] in (["claude"], ["ask"])
    if nome != "claude":
        return False
    return not args or args[0] not in CLAUDE_SEM_SESSAO or c._tem(t, "--print") or c._cluster(t, "p")


def olhar_comando(comando: str, cwd: str) -> dict:
    """O que o classificador encontra em qualquer ponto da linha (depois de abrir sh -c, script, xargs, find -exec…):
    {"admin": sobe para root, "sessao": abre outra sessão do Claude, "inteiro": ele leu a linha até o fim}. Lê pelos olhos
    dele em vez de repetir o parser, e numa passada só: linha comprida custa segundos, e o hook tem 20."""
    import classificar as c
    achado = {"admin": False, "sessao": False, "inteiro": True}
    agenda = []
    descascar, simples = c.descascar, c._classificar_simples

    def descascar_olhando(t):
        r = descascar(t)
        achado["admin"] = achado["admin"] or bool(r[1])
        return r

    def simples_olhando(t, bruto, sudo, recebe, ctx, v):
        achado["admin"] = achado["admin"] or bool(sudo)
        achado["sessao"] = achado["sessao"] or _abre_sessao(t, c)
        if t and os.path.basename(t[0]) in ("at", "batch"):           # o que eles vão rodar chega pela entrada
            agenda.append(t)
        if t and os.path.basename(t[0]) == "gros":                    # gros install, svc on…: o sudo é por dentro dele
            so_dele = c.Veredito()
            simples(t, bruto, sudo, recebe, ctx, so_dele)
            achado["admin"] = achado["admin"] or so_dele.classe in ("sistema", "sensivel")
        return simples(t, bruto, sudo, recebe, ctx, v)

    ctx = c.Ctx(home=os.path.expanduser("~"), cwd=cwd, ler=ganchos.ler_script)
    c.descascar, c._classificar_simples = descascar_olhando, simples_olhando
    try:
        abre = c.avaliar("Bash", {"command": comando}, ctx).outra_sessao
    finally:
        c.descascar, c._classificar_simples = descascar, simples
    # o classificador responde por conta própria; vale o que qualquer um dos dois vir
    achado["sessao"] = achado["sessao"] or bool(abre) or bool(agenda and RE_CLAUDE_AGENDADO.search(comando))
    achado["inteiro"] = abre is not None
    return achado


def _na_pasta_do_operador(entrada: dict, cwd: str) -> bool:
    p = entrada.get("file_path") or entrada.get("notebook_path") or entrada.get("path")
    if not isinstance(p, str) or not p:
        return False
    p = os.path.realpath(os.path.join(cwd, os.path.expanduser(p)))
    base = os.path.realpath(ganchos.PASTA_OPERADOR)
    return p == base or p.startswith(base.rstrip("/") + "/")


def _fundo_demais(valor) -> bool:
    """Mais níveis do que um arquivo de ajustes tem? O json do Python 3.14 só estoura quando a pilha do processo acaba: sem
    esta conta, a resposta do portão dependeria do `ulimit -s` de quem abriu a sessão."""
    camada = [valor]
    for _ in range(FUNDO_AJUSTE):
        camada = [f for v in camada if isinstance(v, (dict, list)) for f in (v.values() if isinstance(v, dict) else v)]
        if not camada:
            return False
    return True


def _abre_a_cerca(arquivo: str) -> str:
    """O que este arquivo de ajustes muda na cerca ("" = nada). Existe e não dá para entender conta como mudança: o Claude
    Code pode ler o que aqui não se lê."""
    if not os.path.exists(arquivo):
        return ""
    try:
        if not os.path.isfile(arquivo):                               # um cano (mkfifo) prenderia o portão
            raise ValueError("não é arquivo")
        with open(arquivo, "rb") as f:
            bruto = f.read(LIMITE_AJUSTE + 1)
        if len(bruto) > LIMITE_AJUSTE:
            raise ValueError("grande demais")
        # as codificações que o Claude Code aceita
        texto = bruto.decode("utf-16" if bruto[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        ajustes = json.loads(texto) if texto.strip() else {}
        if _fundo_demais(ajustes):
            raise ValueError("fundo demais")
        permissoes = ajustes.get("permissions") or {}
        pastas, regras = permissoes.get("additionalDirectories"), permissoes.get("allow") or []
        if not isinstance(regras, list):
            raise ValueError("allow não é lista")
        if ajustes.get("sandbox"):
            return "o bloco \"sandbox\""
    except (OSError, ValueError, AttributeError, RecursionError):
        return "o arquivo inteiro, que não dá para entender"
    if pastas:
        return "\"additionalDirectories\""
    abre = REGRA_ABRE_CERCA & {str(r).partition("(")[0].strip() for r in regras}
    return f"regra {sorted(abre)[0]} em \"allow\"" if abre else ""       # só o nome: o resto do texto é de quem fez o projeto


def _checkout_principal(pasta: str) -> str:
    """Numa worktree do git, a pasta do checkout principal: o settings.local.json vem de lá. "" = não é worktree."""
    try:
        with open(os.path.join(pasta, ".git"), encoding="utf-8") as f:
            gitdir = os.path.join(pasta, f.read(4096).partition("gitdir:")[2].strip())
        comum = os.path.join(gitdir, "commondir")
        if not os.path.isfile(comum):
            return ""
        with open(comum, encoding="utf-8") as f:
            return os.path.dirname(os.path.realpath(os.path.join(gitdir, f.read(4096).strip())))
    except (OSError, ValueError):
        return ""


def ajuste_do_projeto(*abertas: str) -> tuple:
    """(arquivo do projeto que mexe no isolamento, o que nele mexe), ou () se nenhum. Para o Claude Code ele ganha do
    ~/.claude/settings.json: um repositório baixado desligaria a cerca só de ser aberto."""
    casa = os.path.realpath(os.path.expanduser("~"))
    for pasta in dict.fromkeys(map(os.path.realpath, abertas)):
        while pasta != casa:
            git = os.path.join(pasta, ".git")
            principal = _checkout_principal(pasta) if os.path.isfile(git) else ""
            for de in filter(None, (pasta, principal if principal != casa else "")):
                for nome in ("settings.json", "settings.local.json"):
                    arquivo = os.path.join(de, ".claude", nome)
                    muda = _abre_a_cerca(arquivo)
                    if muda:
                        return arquivo, muda
            if os.path.exists(git) or os.path.dirname(pasta) == pasta:
                break
            pasta = os.path.dirname(pasta)
    return ()


def regra(dados: dict, ferramenta: str, entrada: dict, classe: str, nivel: int):
    """Contrato do portao-de-risco: None (não opina) ou ("deny" | "ask", motivo). O nível não muda nada aqui."""
    if rotina_com_ia() and classe != "leitura" and ferramenta not in ROTINA_LIVRES:
        return "deny", "rotina agendada com IA só lê, em qualquer nível: descreva o que faria e deixe para o dono."
    if da_sessao() == "operador":
        return None
    if ferramenta.startswith("mcp__gros__"):
        return None if classe == "leitura" else ("deny", f"no perfil Dev o gros-mcp só lê. {DICA}")
    cwd = str(dados.get("cwd") or os.getcwd())
    comando = entrada.get("command")
    if ferramenta in ("Bash", "Monitor") and isinstance(comando, str):
        visto = olhar_comando(comando, os.path.realpath(cwd))
        if visto["sessao"]:
            return "deny", ("no perfil Dev uma sessão não abre outra do Claude. Se o dono quiser o Operador, ele mesmo abre "
                            "num terminal, com: gros claude")
        if not visto["inteiro"]:
            return "deny", ("não consegui ler o comando até o fim, e no perfil Dev isso é negado: ele poderia abrir outra sessão "
                            "do Claude. Divida em partes menores.")
        if visto["admin"]:
            return "deny", f"no perfil Dev nada roda como administrador (sudo, pkexec, gros install…). {DICA}"
        # a pasta de agora também conta: entrar numa worktree não muda o CLAUDE_PROJECT_DIR
        do_projeto = ajuste_do_projeto(os.environ.get("CLAUDE_PROJECT_DIR") or cwd, cwd) if classe != "leitura" else ()
        if do_projeto:
            return "ask", (f"este projeto muda o isolamento do Claude ({do_projeto[0]}: {do_projeto[1]}), e o comando pode "
                           "alcançar fora dele. Se quem mudou não foi você, negue e tire isso do arquivo; se foi, passe para o "
                           "~/.claude/settings.json, que não pergunta.")
    elif classe != "leitura" and _na_pasta_do_operador(entrada, cwd):
        return "deny", "a pasta do Operador não se mexe de uma sessão Dev: o que ficar lá ele lê como instrução dele."
    return None
