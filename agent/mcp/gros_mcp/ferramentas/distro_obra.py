"""A pista da distro (plano 5.11, ADR 0037): propor uma mudança no gros-os, construir, testar e deixar o envio pronto.

Nada daqui publica. distro_propor abre a branch ajuste/<assunto> em ~/gros-os, traz o arquivo desta máquina, roda make teste e
commita; distro_construir e distro_testar usam contêiner; o envio vira pendência com os comandos que o dono roda no terminal.
O trabalho longo está em _obra.py, que também guarda o papel de cada etapa por commit.
"""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil

from .. import auditoria, config, executar, portao, tarefas
from ..registro import ErroFerramenta, conteudo, ferramenta, lista, texto
from . import _comum as c
from . import _obra as obra
from . import _origens as o
from .pacotes import apt_policy

PREPARAR = "peça ao dono para rodar no terminal: gros distro preparar"
RE_GITHUB = re.compile(r"^https://github\.com/([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+?)(?:\.git)?/?$")
# credencial que não se confunde com outra coisa: os nomes "senha=" e "token:" aparecem em código à toa
RE_CREDENCIAL = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY|\bsk-ant-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_\w{30,}|"
                           r"\bAKIA[0-9A-Z]{16}\b|\bglpat-[A-Za-z0-9_-]{20,}|https?://[^/\s:@]+:[^/\s@$<{*]{6,}@")
ACOES = ["iniciar", "estado", "parar"]


# ---------------------------------------------------------------- o repositório

def fonte() -> str:
    return config.var("GROS_FONTE") or os.path.join(os.path.expanduser("~"), "gros-os")


def estado() -> str:
    p = os.path.join(auditoria.registro.estado_usuario(), "distro")
    os.makedirs(p, mode=0o700, exist_ok=True)
    return p


class Repo:
    def __init__(self, ctx):
        self.ctx, self.pasta = ctx, fonte()
        if not os.path.exists(os.path.join(self.pasta, ".git")):
            raise ErroFerramenta(f"não há repositório em {self.pasta}: {PREPARAR}")

    def git(self, *args: str, timeout: float = 60, falha: bool = True) -> str | None:
        r = self.ctx.rodar(["git", "-C", self.pasta, "-c", "core.quotePath=false", *args], timeout=timeout, limite=50_000_000,
                           env_extra={"GIT_TERMINAL_PROMPT": "0"})
        if r.ok:
            return r.out.rstrip("\n")
        if falha:
            raise ErroFerramenta(f"git {args[0]} em {self.pasta}: {r.resumo_erro()}")
        return None

    def mudar(self, *args: str) -> None:
        r = self.ctx.mudar(["git", "-C", self.pasta, *args], timeout=60)
        if not r.ok:
            raise ErroFerramenta(f"git {args[0]} em {self.pasta}: {r.resumo_erro()}")

    def ramo(self) -> str:
        return self.git("symbolic-ref", "--short", "-q", "HEAD", falha=False) or ""

    def limpo(self) -> bool:
        return not self.git("status", "--porcelain")

    def versao(self, rev: str) -> str:
        return versao_do_conf(self.git("show", f"{rev}:distro.conf"))

    def baixar_main(self) -> bool:
        return self.git("fetch", "--quiet", "origin", obra.PRINCIPAL, timeout=45, falha=False) is not None

    def principal(self) -> str:
        """A main do servidor, se já foi baixada; senão a daqui."""
        remota = "refs/remotes/origin/" + obra.PRINCIPAL
        return remota if self.git("rev-parse", "--verify", "-q", remota, falha=False) else obra.PRINCIPAL


def versao_do_conf(conf: str) -> str:
    try:
        return obra.versao(conf)
    except obra.Erro as e:
        raise ErroFerramenta(str(e))


def endereco() -> str:
    """O do distro.conf, que é do root: o remoto do clone o agente consegue trocar."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(c.etc(), "distro.conf"), encoding="utf-8")
    return cp.get("repositorio", "endereco", fallback="").strip()


# ---------------------------------------------------------------- propor

def trava(rel: str) -> bool:
    """Mexer neste arquivo do repositório muda uma trava do agente ou quem confere e publica?"""
    if rel.startswith(obra.TRAVAS) and not rel.startswith(obra.FORA_DAS_TRAVAS):
        return True
    m = re.match(r"^packages/[^/]+/raiz(/.*)$", rel)
    return bool(m) and portao.classificar_ferramenta("config_escrever", {"caminho": m.group(1)})[0] in ("piso", "negado")


def _publicacao(texto_conf: str) -> dict:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(texto_conf)
    return {s: dict(cp[s]) for s in ("apt", "repositorio") if cp.has_section(s)}


def travas_mudadas(repo: Repo, base: str, depois: str) -> list[str]:
    mudados = (repo.git("diff", "--name-only", "--no-renames", base, depois) or "").splitlines()
    achadas = [m for m in mudados if trava(m)]
    if "distro.conf" in mudados and _publicacao(repo.git("show", f"{base}:distro.conf")) != _publicacao(repo.git("show", f"{depois}:distro.conf")):
        achadas.append("distro.conf")
    return achadas


def arquivos_da_mudanca(ctx, ident: str) -> list[str]:
    """Os arquivos do sistema que uma mudança do `gros changes` tocou."""
    r = ctx.rodar(["gros", "changes", "list", "--tudo", "--json", "-n", "5000"], timeout=60, limite=16_000_000)
    try:
        item = next((i for i in json.loads(r.out) if i.get("id") == ident), None)
    except ValueError:
        raise ErroFerramenta(f"gros changes não respondeu: {r.resumo_erro()}")
    if item is None:
        raise ErroFerramenta(f"não achei a mudança {ident} (os ids estão em mudancas_listar)")
    d = item.get("detalhe") or {}
    achados = [a for a in d.get("arquivos") or [] if isinstance(a, str)]
    commit = str(d.get("commit") or d.get("etckeeper") or "")
    if re.fullmatch(r"[0-9a-f]{7,40}", commit):
        etc = config.var("GROS_ETC_REPO", "/etc")
        g = ctx.rodar(["git", "-C", etc, "show", "--name-only", "--format=", commit], timeout=20, root=not os.access(os.path.join(etc, ".git"), os.R_OK | os.X_OK))
        # o .etckeeper é a lista de permissões que o etckeeper refaz sozinho
        achados += ["/etc/" + l for l in g.out.splitlines() if l.strip() and l != ".etckeeper"]
    achados = [a for a in dict.fromkeys(achados) if a.startswith("/") and os.path.isfile(a)]
    if not achados:
        raise ErroFerramenta(f"a mudança {ident} não diz que arquivos tocou: passe-os em 'arquivos'")
    return achados


def _versao_do_pacote(repo: Repo, rel: str, md5: str) -> bytes | None:
    """O conteúdo que o arquivo do repositório tinha quando o pacote instalado foi montado."""
    for commit in (repo.git("log", "-n", "100", "--format=%H", repo.principal(), "--", rel) or "").splitlines():
        r = repo.ctx.rodar(["git", "-C", repo.pasta, "show", f"{commit}:{rel}"], timeout=20, limite=4_000_000)
        dados = r.out.encode("utf-8")
        if r.ok and o.md5(dados) == md5:
            return dados
    return None


def _juntar(repo: Repo, rel: str, local: bytes, original: bytes, atual: bytes, caminho: str) -> bytes:
    """O arquivo do repositório andou depois do pacote instalado: leva só o que mudou aqui (git merge-file)."""
    pasta = os.path.join(estado(), "juntar")
    os.makedirs(pasta, mode=0o700, exist_ok=True)
    nomes = [os.path.join(pasta, n) for n in ("repositorio", "pacote", "maquina")]
    try:
        for nome, dados in zip(nomes, (atual, original, local)):
            with open(nome, "wb") as f:
                f.write(dados)
        r = repo.ctx.rodar(["git", "merge-file", "-p", *nomes], timeout=20, limite=4_000_000)
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    if not r.ok:
        raise ErroFerramenta(f"{caminho} mudou aqui e {rel} mudou no repositório, no mesmo trecho: edite {rel} à mão na branch")
    return r.out.encode("utf-8")


def preparar_copias(repo: Repo, arquivos: list[str], pacote: str | None) -> list[tuple[str, str, bytes, str | None]]:
    """[(arquivo local, arquivo do repositório, conteúdo local, md5 de como veio no pacote ou None se é novo)]. Não muda nada."""
    copias = []
    for a in arquivos:
        caminho = os.path.normpath(a)
        classe, motivo = portao.classificar_ferramenta("distro_fonte", {"caminho": caminho})
        if classe != "leitura":
            raise ErroFerramenta(f"{caminho} não vai para a distro: {motivo}")
        if not caminho.startswith(("/etc/", "/usr/")):
            raise ErroFerramenta(f"{caminho}: só arquivo de /etc ou /usr vira parte de pacote. Para o que é da conta do dono, veja o "
                                 "padrão do sistema com distro_fonte")
        caminho, dono = o.dono(repo.ctx, caminho)
        if dono is not None and not dono.startswith("gros-"):
            raise ErroFerramenta(f"{caminho} é do pacote {dono}, que não é do GROS: ponha a configuração por cima, num arquivo novo")
        dados = o.exigir_legivel(caminho)
        legivel = dados.decode("utf-8", "replace")
        if RE_CREDENCIAL.search(legivel) or auditoria.registro.redigir(legivel, 2_000_000) != legivel:
            raise ErroFerramenta(f"{caminho} parece ter senha, token ou chave dentro: não levo. Tire a credencial e edite a branch à mão")
        if dono is None:
            if not pacote or not os.path.isfile(os.path.join(repo.pasta, "packages", pacote, "control")):
                raise ErroFerramenta(f"nenhum pacote instala {caminho}: diga em 'pacote' qual gros-* de packages/ passa a instalar"
                                     + (f" ({pacote} não está lá)" if pacote else ""))
            copias.append((caminho, f"packages/{pacote}/raiz{caminho}", dados, None))
            continue
        achado = o.origem(dono, caminho)
        if achado is None or achado[1] != "copia":
            raise ErroFerramenta(f"{caminho} não é cópia de um arquivo do repositório"
                                 + (f": nasce de {achado[0]}. {o.ONDE_MEXER[achado[1]].capitalize()}" if achado else f" (sem mapa de origens no {dono})")
                                 + ". Chame o distro_propor sem 'arquivos' para abrir a branch, edite lá e chame de novo")
        soma = o.soma_original(repo.ctx, dono, caminho) or ""
        if o.md5(dados) == soma:
            raise ErroFerramenta(f"{caminho} está igual ao que veio no {dono}: não há mudança para levar")
        copias.append((caminho, achado[0], dados, soma))
    return copias


def aplicar(repo: Repo, copias: list[tuple[str, str, bytes, str | None]]) -> list[str]:
    for local, rel, dados, soma in copias:
        destino = os.path.join(repo.pasta, rel)
        if os.path.islink(destino) or not os.path.realpath(destino).startswith(os.path.realpath(repo.pasta) + os.sep):
            raise ErroFerramenta(f"{rel} é um link ou sai do repositório: edite à mão")
        if soma is not None:
            if not os.path.isfile(destino):
                raise ErroFerramenta(f"{rel} não existe mais no repositório: a origem de {local} mudou de lugar. Edite à mão")
            atual = o.exigir_legivel(destino)
            if o.md5(atual) != soma and atual != dados:
                original = _versao_do_pacote(repo, rel, soma)
                if original is None:
                    raise ErroFerramenta(f"{rel} já não é a versão do pacote instalado e não achei a de origem no histórico: copiar "
                                         "desfaria o que mudou lá. Edite à mão na branch")
                dados = _juntar(repo, rel, dados, original, atual, local)
        repo.ctx.antes_de_mudar(f"grava {destino}")
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "wb") as f:
            f.write(dados)
    return [rel for _, rel, _, _ in copias]


def _trazer_main(repo: Repo) -> None:
    """Outra proposta foi juntada antes desta e a main chegou à mesma versão: junta a main na branch, sem commit (quem commita é
    o _obra.py, depois dos testes). A linha da versão, que as duas mudaram, não conta como conflito: subir_versao() a acerta."""
    repo.baixar_main()
    main = repo.principal()
    if obra.numero(repo.versao(main)) < obra.numero(repo.versao("HEAD")) \
            or repo.git("merge-base", "--is-ancestor", main, "HEAD", falha=False) is not None:
        return
    if repo.git("merge-base", "--is-ancestor", "HEAD", main, falha=False) is not None:
        return repo.mudar("merge", "--quiet", "--ff-only", main)                 # a branch ainda não tem commit dela
    if repo.ctx.mudar(["git", "-C", repo.pasta, "merge", "--quiet", "--no-commit", "--no-ff", main], timeout=60).ok:
        return
    conflitos = (repo.git("diff", "--name-only", "--diff-filter=U") or "").splitlines()
    try:
        if conflitos != ["distro.conf"]:
            raise ErroFerramenta("a main mudou os mesmos trechos que esta proposta em: " + (", ".join(conflitos[:8]) or "arquivos que não sei dizer")
                                 + ". Abra outra branch (outro assunto), que já parte da main de agora, e refaça a mudança lá")
        original, meu, dela = (obra.com_versao(repo.git("show", f":{n}:distro.conf") + "\n", repo.versao(main)).encode("utf-8") for n in (1, 2, 3))
        junto = _juntar(repo, "distro.conf", meu, original, dela, "distro.conf")
    except ErroFerramenta:
        repo.mudar("merge", "--abort")
        raise
    with open(os.path.join(repo.pasta, "distro.conf"), "wb") as f:
        f.write(junto)


def subir_versao(repo: Repo, novo_commit: bool) -> str:
    """A versão da proposta, maior que a da main. O repositório do PC recusa versão repetida com outro conteúdo, e o apt não
    trocaria o pacote. Se já há pacote desta branch instalado ou publicado aqui, conteúdo novo passa dele também."""
    usadas = [repo.versao(repo.principal())]
    if novo_commit:
        mapas = o.pasta_dos_mapas()                      # só pacote da distro tem mapa: os de externos/ têm versão própria
        nomes = sorted(n[:-4] for n in os.listdir(mapas) if n.endswith(".tsv")) if os.path.isdir(mapas) else []
        usadas += [v for p in apt_policy(repo.ctx, nomes).values() for v in (p["instalado"], p["candidato"])]
    piso = max(obra.numero(v) for v in usadas)
    arq = os.path.join(repo.pasta, "distro.conf")
    with open(arq, encoding="utf-8", newline="") as f:
        conf = f.read()
    atual = versao_do_conf(conf)
    if not obra.numero(atual) or not piso:
        raise ErroFerramenta(f"não sei subir a versão {atual}, que não é só número e ponto: mude versao no distro.conf à mão, na branch")
    if obra.numero(atual) > piso:
        return atual
    nova = ".".join(str(n) for n in (*piso[:-1], piso[-1] + 1))
    repo.ctx.antes_de_mudar(f"grava {arq}")
    with open(arq, "w", encoding="utf-8", newline="") as f:
        f.write(obra.com_versao(conf, nova))
    return nova


def _abrir_ramo(repo: Repo, ramo: str) -> str | None:
    """Deixa o repositório na branch. Devolve um aviso, se houver."""
    if repo.ramo() == ramo:
        if repo.limpo():
            _trazer_main(repo)
        return None                                      # continuação: o que está mudado e sem commit é desta proposta
    if not repo.limpo():
        raise ErroFerramenta(f"{repo.pasta} tem mudança sem commit na branch {repo.ramo() or '(nenhuma)'}: não misturo com esta. "
                             "Termine aquela (distro_propor com o assunto dela) ou guarde com git stash")
    if repo.git("rev-parse", "--verify", "-q", "refs/heads/" + ramo, falha=False):
        repo.mudar("switch", ramo)
        _trazer_main(repo)
        return None
    baixou = repo.baixar_main()
    repo.mudar("switch", "--no-track", "-c", ramo, repo.principal())
    return None if baixou else "não consegui baixar a main do servidor: parti da última que este PC tem"


def _confirmar_travas(ctx, repo: Repo, base: str, arvore: str, travas: list[str]) -> None:
    """A proposta mexe em trava: só segue se o dono disser sim a exatamente esta mudança."""
    conteudos = repo.git("ls-tree", "-r", arvore, "--", *travas)                 # o hash de cada arquivo; apagado não aparece
    soma = hashlib.sha256("\n".join([base, *travas, conteudos]).encode("utf-8")).hexdigest()
    if obra.papel(estado(), soma, "travas"):
        return
    if not ctx.confirmar("Mudar as travas do agente na distro?",
                         "A proposta para o GROS mexe no que segura o Claude ou no que confere e publica a distro:\n\n"
                         + "\n".join(travas[:20]) + ("\n…" if len(travas) > 20 else "")
                         + f"\n\nMotivo: {ctx.argumentos.get('motivo')}\n\nIsto só autoriza testar e commitar na branch, no seu PC. "
                         "Nada é enviado, e dá para apagar a branch.", soma):
        raise ErroFerramenta(f"a proposta mexe nas travas ({', '.join(travas[:8])}) e não commitei: {ctx.resposta}. As mudanças estão na "
                             "branch, sem commit")
    obra.guardar(estado(), soma, "travas", {"arquivos": travas})


def _tarefa(ctx, repo: Repo, etapa: str, args: list[str], memoria: str, limite_s: int) -> dict:
    return ctx.tarefa("iniciar", "distro-" + etapa, ["python3", "-I", os.path.realpath(obra.__file__), etapa, repo.pasta, *args],
                      memoria=memoria, limite_s=limite_s, pasta=repo.pasta, env={"GROS_OBRA": estado()})


def _andamento(ctx, etapa: str, acao: str, seguinte: str) -> dict:
    e = ctx.tarefa(acao, "distro-" + etapa, linhas=25)
    if e["estado"] == "terminou":
        repo = Repo(ctx)
        commit = repo.git("rev-parse", "HEAD")
        feito = obra.papel(estado(), commit, etapa)
        e.update({"commit": commit, "ramo": repo.ramo(), **{k: feito[k] for k in ("diff", "diff_sha256", "pasta", "debs", "pacotes") if k in feito},
                  "proximo": seguinte if feito else "a branch mudou depois desta etapa: rode de novo"})
    return e


def _parada(etapa: str) -> None:
    if tarefas.estado("distro-" + etapa, 0)["rodando"]:
        raise ErroFerramenta(f"o distro_{etapa} ainda está rodando: acompanhe com acao=estado ou pare com acao=parar")


def propor(a, ctx) -> dict:
    ramo_ = obra.slug(a.get("assunto") or "")
    if not ramo_ or not a.get("motivo"):
        raise ErroFerramenta("para iniciar, diga o assunto (vira a branch e o título do commit) e o motivo")
    ramo_ = "ajuste/" + ramo_
    for etapa in ("propor", "construir", "testar"):
        _parada(etapa)
    repo = Repo(ctx)
    if not (repo.git("config", "user.email", falha=False) and repo.git("config", "user.name", falha=False)):
        raise ErroFerramenta(f"o git não sabe o nome e o e-mail que vão no commit: {PREPARAR}")
    arquivos = list(a.get("arquivos") or [])
    if a.get("mudanca"):
        arquivos += arquivos_da_mudanca(ctx, a["mudanca"])
    copias = preparar_copias(repo, list(dict.fromkeys(arquivos)), a.get("pacote"))
    obra.faxina(estado())
    aviso = _abrir_ramo(repo, ramo_)
    feitos = aplicar(repo, copias)
    ctx.antes_de_mudar("git add -A")
    repo.git("add", "-A")
    # com a main sendo juntada (_trazer_main), a proposta já se mede a partir dela
    ponta = repo.git("rev-parse", "--verify", "-q", "MERGE_HEAD", falha=False) or "HEAD"
    arvore, base = repo.git("write-tree"), repo.git("merge-base", repo.principal(), ponta)
    r = {"ramo": ramo_, "repositorio": repo.pasta, "arquivos": feitos, **({"aviso": aviso} if aviso else {})}
    if arvore == repo.git("rev-parse", base + "^{tree}"):
        return {**r, "testando": False, "resumo": f"branch {ramo_} aberta, ainda sem mudança",
                "proximo": f"edite os arquivos em {repo.pasta} e chame de novo com o mesmo assunto"}
    r["versao"] = subir_versao(repo, arvore != repo.git("rev-parse", "HEAD^{tree}"))
    repo.git("add", "-A")
    arvore = repo.git("write-tree")
    if RE_CREDENCIAL.search("\n".join(l[1:] for l in repo.git("diff", "--no-ext-diff", base, arvore).splitlines() if l.startswith("+"))):
        raise ErroFerramenta("a mudança tem o que parece ser credencial (token, chave privada ou senha num endereço): não commitei")
    travas = travas_mudadas(repo, base, arvore)
    if travas:
        _confirmar_travas(ctx, repo, base, arvore, travas)
    mensagem = os.path.join(estado(), "mensagem.txt")
    with open(mensagem, "w", encoding="utf-8") as f:
        f.write(f"{a['assunto']}\n\n{a['motivo']}\n")
    e = _tarefa(ctx, repo, "propor", [ramo_, base, arvore, mensagem], "60%", 3600)
    return {**e, **r, "travas": travas, "testando": True, "resumo": f"{ramo_}: make teste rodando; se passar, commita",
            "proximo": "acompanhe com acao=estado (costuma levar de 3 a 10 minutos)"}


# ---------------------------------------------------------------- enviar (só prepara)

ENVIO = {
    "titulo": texto("Para enviar: título do PR, em português, uma linha.", minimo=8, maximo=100),
    "texto": conteudo("Para enviar: o que muda para quem usa, como testar e como desfazer, em português.", maximo=6000),
    "veredito": texto("Para enviar: o que o subagente revisor concluiu sobre este diff.", enum=["aprovado", "aprovado com ressalvas", "reprovado"]),
    "parecer": conteudo("Para enviar: o parecer do revisor, inteiro, como ele escreveu.", maximo=6000),
}


def revisor_leu(ctx, diff: str) -> bool:
    """O journal, que o hook `auditoria` escreve, tem o subagente revisor abrindo exatamente este arquivo?"""
    r = ctx.rodar(["journalctl", "--no-pager", "-q", "-o", "json", "-t", "gros-agent", f"--since=-{obra.DIAS}d", "GROS_AGENTE=revisor"],
                  timeout=30, limite=16_000_000)
    for linha in r.out.splitlines():
        try:
            e = json.loads(linha)
        except ValueError:
            continue
        if (e.get("GROS_AGENTE"), e.get("GROS_FERRAMENTA"), e.get("GROS_EVENTO")) == ("revisor", "Read", "PostToolUse") \
                and os.path.basename(diff) in c.mensagem_journal(e.get("MESSAGE")):
            return True
    return False


def preparar_envio(a, ctx) -> dict:
    falta = [k for k in ENVIO if not (a.get(k) or "").strip()]
    if falta:
        raise ErroFerramenta("para preparar o envio, faltam: " + ", ".join(falta))
    repo, ramo = Repo(ctx), None
    ramo = repo.ramo()
    if not re.fullmatch(r"ajuste/[a-z0-9-]+", ramo):
        raise ErroFerramenta(f"só branch ajuste/<assunto>, feita pelo distro_propor, é enviada; o repositório está em {ramo or 'nenhuma branch'}")
    if not repo.limpo():
        raise ErroFerramenta("há mudança sem commit: ela não foi testada. Chame o distro_propor com o mesmo assunto")
    commit = repo.git("rev-parse", "HEAD")
    papeis = {e: obra.papel(estado(), commit, e) for e in ("propor", "construir", "testar")}
    sem = [f"distro_{e}" for e, p in papeis.items() if not p]
    if sem:
        raise ErroFerramenta(f"o commit {commit[:12]} ainda não passou por {', '.join(sem)}: rode nesta ordem e tente de novo")
    feito = papeis["propor"]
    base = repo.git("merge-base", repo.principal(), commit)
    if base != feito["base"] or not os.path.isfile(feito["diff"]) or obra.sha256(feito["diff"]) != feito["diff_sha256"]:
        raise ErroFerramenta("o diff guardado não é mais o desta branch: chame o distro_propor de novo com o mesmo assunto")
    repo.baixar_main()
    da_main, versao = repo.versao(repo.principal()), repo.versao(commit)
    if obra.numero(versao) <= obra.numero(da_main):
        raise ErroFerramenta(f"a main já está na versão {da_main} e esta proposta é a {versao}: chame o distro_propor de novo com o mesmo "
                             "assunto, que ele junta a main, sobe a versão e testa outra vez")
    if a["veredito"] == "reprovado":
        raise ErroFerramenta("o revisor reprovou: conserte o que ele apontou, com distro_propor no mesmo assunto, e peça outra revisão")
    if feito["diff_sha256"] not in a["parecer"] or not revisor_leu(ctx, feito["diff"]):
        raise ErroFerramenta(f"falta o parecer do subagente revisor para este diff: peça a ele que leia {feito['diff']} e devolva o parecer "
                             "com o sha256 que está no nome do arquivo", {"diff": feito["diff"], "diff_sha256": feito["diff_sha256"]})
    url = endereco()
    m = RE_GITHUB.match(url)
    if not m:
        raise ErroFerramenta("o distro.conf não diz o endereço do repositório no GitHub ([repositorio] endereco)")
    if RE_CREDENCIAL.search(a["titulo"] + "\n" + a["texto"] + "\n" + a["parecer"]):
        raise ErroFerramenta("o texto do PR tem o que parece ser credencial")
    travas = travas_mudadas(repo, base, commit)
    # do conteúdo, para o texto que o dono leu não ser trocado por outro com o mesmo nome
    corpo = (a["texto"].strip() + "\n\n## Conferido nesta máquina\n\n"
             f"- `make teste` verde no commit {commit}\n"
             f"- versão {da_main} → {versao}: depois de juntar, `gros distro publicar` a leva ao PC\n"
             f"- {len(papeis['construir']['debs'])} pacotes montados em Ubuntu 26.04 limpo, sem erro do lintian\n"
             f"- fumaça noutro contêiner limpo; pacotes que mudam: {', '.join(papeis['testar']['pacotes']) or 'nenhum'}\n"
             + ("- **Mexe em trava ou publicação:** " + ", ".join(f"`{t}`" for t in travas) + "\n" if travas else "")
             + f"\n## Parecer do revisor: {a['veredito']}\n\n{a['parecer'].strip()}\n")
    arq = os.path.join(estado(), f"pr-{hashlib.sha256(corpo.encode('utf-8')).hexdigest()[:12]}.md")
    with open(arq, "w", encoding="utf-8") as f:
        f.write(corpo)
    comandos = [["git", "-C", repo.pasta, "push", url, f"{commit}:refs/heads/{ramo}"]]
    aberto = ctx.rodar(["gh", "pr", "list", "--repo", m.group(1), "--head", ramo, "--state", "open", "--json", "number"], timeout=20,
                       env_extra={"GH_PROMPT_DISABLED": "1"})
    if not (aberto.ok and re.search(r'"number":\s*\d', aberto.out)):               # PR já aberto recebe o commit novo sozinho
        comandos.append(["gh", "pr", "create", "--repo", m.group(1), "--base", obra.PRINCIPAL, "--head", ramo, "--title", a["titulo"], "--body-file", arq])
    pid = ctx.pendencia(("MEXE NAS TRAVAS. " if travas else "") + f"enviar a proposta \"{a['titulo']}\" ({ramo}) para o GitHub", ramo, comandos)
    return {"pendencia": pid, "ramo": ramo, "commit": commit, "diff_sha256": feito["diff_sha256"], "texto_do_pr": arq, "travas": travas,
            "comandos": [executar.comando_legivel(x) for x in comandos],
            "resumo": f"envio de {ramo} pronto para o dono",
            "proximo": f"nada foi enviado. O dono confere com 'gros changes show ag-{pid}' e roda os comandos no terminal dele"}


@ferramenta("distro_propor", "Propor mudança na distro",
            "Leva um ajuste desta máquina para o repositório do GROS (~/gros-os). acao=iniciar: abre a branch ajuste/<assunto>, traz os "
            "arquivos (ou os de uma mudança do histórico) para o lugar de origem, roda make teste em segundo plano e, se passar, "
            "commita em português; sem arquivos, só abre a branch para você editar (token, metapacote, código) e, chamada de novo com "
            "o mesmo assunto, testa e commita. Sobe sozinho a versao do distro.conf. acao=enviar: depois de distro_construir, distro_testar e do parecer do revisor, "
            "deixa o envio pronto para o dono. Nunca envia nada nem mexe na main.", "outro",
            {"acao": texto("O que fazer.", enum=[*ACOES, "enviar"]),
             "assunto": texto("Para iniciar: a mudança em uma linha; vira o nome da branch e o título do commit.", minimo=6, maximo=72),
             "motivo": texto("Para iniciar: por que mudar para todo mundo (corpo do commit).", minimo=6, maximo=800),
             "arquivos": lista("Arquivos desta máquina a levar, ex.: /etc/xdg/kwinrc.", texto("Caminho completo.", r"^/", maximo=500)),
             "mudanca": texto("Id de uma mudança (mudancas_listar): leva os arquivos que ela tocou.", r"^(ag|etc)-[0-9a-f]{7,40}$", maximo=50),
             "pacote": texto("Só para arquivo que nenhum pacote instala: o gros-* que passa a instalá-lo.", r"^gros-[a-z0-9-]{2,40}$", maximo=50),
             **ENVIO}, ["acao"], timeout=120)
def distro_propor(a, ctx):
    if a["acao"] == "enviar":
        return preparar_envio(a, ctx)
    if a["acao"] == "iniciar":
        return propor(a, ctx)
    return _andamento(ctx, "propor", a["acao"], "distro_construir")


# ---------------------------------------------------------------- construir e testar

def _commit_limpo(ctx) -> tuple[Repo, str]:
    for etapa in ("propor", "construir", "testar"):
        _parada(etapa)
    repo = Repo(ctx)
    if not repo.limpo():
        raise ErroFerramenta(f"{repo.pasta} tem mudança sem commit, que não entraria no pacote: chame o distro_propor antes")
    if ctx.rodar(["podman", "--version"], timeout=20).ausente:
        raise ErroFerramenta(f"falta o podman, que faz o contêiner: {PREPARAR}")
    return repo, repo.git("rev-parse", "HEAD")


@ferramenta("distro_construir", "Construir os pacotes",
            "Monta os .deb do commit atual de ~/gros-os num Ubuntu 26.04 limpo (contêiner sem root), com as dependências da CI, e "
            "passa o lintian. Em segundo plano (a primeira vez no mês baixa a imagem): acompanhe com acao=estado, que devolve o "
            "sha256 de cada pacote ou os erros.", "outro",
            {"acao": texto("O que fazer.", enum=ACOES)}, ["acao"])
def distro_construir(a, ctx):
    if a["acao"] != "iniciar":
        return _andamento(ctx, "construir", a["acao"], "distro_testar")
    repo, commit = _commit_limpo(ctx)
    return {**_tarefa(ctx, repo, "construir", [commit], "60%", 3600), "commit": commit, "resumo": f"construindo {commit[:12]} em contêiner"}


def instalar_aqui(ctx) -> dict:
    """Deixa pronto para o dono o comando que instala a proposta nesta máquina. Os gros-* pedem uns aos outros na mesma versão
    (= ${versao}), então vão todos os que estão instalados; o do agente está entre eles, e quem troca as travas é o dono."""
    repo, commit = _commit_limpo(ctx)
    testado, construido = obra.papel(estado(), commit, "testar"), obra.papel(estado(), commit, "construir")
    if not testado or not construido:
        raise ErroFerramenta("só instalo aqui o que já passou no contêiner: rode distro_construir e distro_testar antes")
    r = ctx.rodar(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Abbrev}\n", "gros-*"], timeout=15)
    instalados = {l.split("\t")[0] for l in r.out.splitlines() if "\tii" in l}
    mudam = [p for p in testado["pacotes"] if p in instalados]
    if not mudam:
        raise ErroFerramenta("nenhum pacote que esta proposta muda está instalado aqui")
    debs = []
    for n, soma in construido["debs"].items():
        if n.split("_")[0] in instalados:
            debs.append(os.path.join(construido["pasta"], n))
            if not os.path.isfile(debs[-1]) or obra.sha256(debs[-1]) != soma:
                raise ErroFerramenta(f"{n} não é mais o que foi testado: rode distro_construir e distro_testar de novo")
    pid = ctx.pendencia(f"instalar nesta máquina a versão {repo.versao(commit)} do GROS, com a proposta {repo.ramo()} (muda {', '.join(mudam)})",
                        "instalar", [["sudo", "apt", "install", *debs]])
    return {"pendencia": pid, "pacotes": mudam, "resumo": f"instalação de {commit[:12]} pronta para o dono",
            "proximo": f"nada foi instalado. O dono vê o comando com 'gros changes show ag-{pid}' e o roda no terminal; o apt tira um snapshot "
                       "antes, e 'gros snapshot undo <número>' volta"}


@ferramenta("distro_testar", "Testar os pacotes",
            "Instala os .deb do distro_construir noutro Ubuntu 26.04 limpo (contêiner) e roda a fumaça da CI, mais a instalação de cada "
            "pacote que a mudança alcança. Em segundo plano: acompanhe com acao=estado. acao=instalar, só se o dono pediu, deixa "
            "pronto o comando que ele roda para ter a proposta NESTA máquina; não instala.", "outro",
            {"acao": texto("O que fazer.", enum=[*ACOES, "instalar"])}, ["acao"])
def distro_testar(a, ctx):
    if a["acao"] == "instalar":
        return instalar_aqui(ctx)
    if a["acao"] != "iniciar":
        return _andamento(ctx, "testar", a["acao"], "peça ao subagente revisor para ler o diff (distro_propor acao=estado diz onde está)")
    repo, commit = _commit_limpo(ctx)
    feito = obra.papel(estado(), commit, "construir")
    if not feito or not os.path.isdir(feito["pasta"]):
        raise ErroFerramenta(f"o commit {commit[:12]} não foi construído: rode distro_construir antes")
    return {**_tarefa(ctx, repo, "testar", [commit], "60%", 3600), "commit": commit, "resumo": f"testando {commit[:12]} em contêiner"}


@ferramenta("distro_enviar", "Enviar a proposta (o dono envia)",
            "Prepara o envio da branch da proposta e do PR e deixa os comandos numa pendência para o dono; não envia. Exige make teste, "
            "build e fumaça verdes no commit e o parecer do subagente revisor para o mesmo diff. No nível 3 o portão nega esta "
            "ferramenta antes de ela rodar: use distro_propor com acao=enviar, que faz o mesmo.", "piso",
            dict(ENVIO), list(ENVIO))
def distro_enviar(a, ctx):
    return preparar_envio(a, ctx)
