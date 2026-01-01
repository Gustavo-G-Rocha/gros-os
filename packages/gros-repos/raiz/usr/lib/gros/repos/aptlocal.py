"""aptlocal — o repositório APT do GROS que mora neste PC (ADR 0018). Parte do pacote gros-repos.

    aptlocal.py publicar PASTA [--sim] [--simular] [--chave IMPRESSÃO] [--do-zero] [--de TEXTO]
                                     põe os .deb novos da PASTA no repositório (ou os do repositório exportado por outro PC)
    aptlocal.py desfazer [--sim]     tira a última publicação e volta os pacotes instalados para a versão anterior
    aptlocal.py iniciar              gera a chave desta máquina, assina e liga a fonte do apt (primeiro boot; repetir não muda nada)
    aptlocal.py estado               o que há nele (qualquer usuário)
    aptlocal.py problemas            "nível<TAB>texto" por problema, para o gros doctor
    aptlocal.py exportar PASTA       cópia assinada em PASTA/gros-apt, para outro PC (qualquer usuário)
    aptlocal.py conferir PASTA       confere a assinatura de uma pasta exportada e diz a chave de quem assinou (instalar.sh)
    aptlocal.py esquecer             na montagem da ISO: tira a chave, a assinatura e a fonte (chaves-da-maquina apagar)
    aptlocal.py semear DEB...        na montagem da ISO, com --raiz: o repositório ainda sem assinatura
    aptlocal.py montar PASTA DEB...  repositório avulso sem assinatura (tools/repo-apt.sh)

Quem chama é sempre o Python do sistema, com -I, e o arquivo não tem bit de execução: assim o portão do agente barra a
chamada direta como root. A chave privada fica em CASA e só o root a lê. A assinatura cobre o índice e o estado (que
lembra toda versão já publicada): mexeu por fora, o apt e este programa recusam.
--raiz DIR trabalha noutra raiz. Só biblioteca padrão, dpkg e gpg.
"""
from __future__ import annotations

import argparse
import contextlib
import email.utils
import errno
import fcntl
import functools
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

REPO = "/usr/share/gros/apt-local"
CHAVEIRO = "/usr/share/keyrings/gros-local.gpg"
FONTE = "/etc/apt/sources.list.d/gros-local.sources"
CASA = "/root/.gnupg/gros-apt"
ARQ = "amd64"
INDICE, ESTADO = f"main/binary-{ARQ}/Packages", "gros-estado.json"
EXPORTADO, CHAVE_EXPORTADA = "gros-apt", "chave-publica.gpg"
# quantas versões de cada pacote ficam: a de agora e as que dá para voltar. Programa grande guarda só a anterior
VERSOES, VERSOES_GRANDE, GRANDE = 5, 2, 20 * 2**20
FOLGA_EXPORTAR = 8 * 2**20                              # o índice e o que o sistema de arquivos gasta por arquivo
RE_NOME = re.compile(r"[a-z0-9][a-z0-9+.-]+")
RE_VERSAO = re.compile(r"[0-9][A-Za-z0-9.+~:-]*")
GPG_ENV = {"PATH": os.defpath, "LC_ALL": "C.UTF-8"}


class Recusa(Exception):
    """Mensagem para a pessoa; nada foi publicado."""


def rodar(args, **kw):
    return subprocess.run([str(a) for a in args], capture_output=True, **kw)


def sha256(arq: str) -> str:
    with open(arq, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def comparar(a: str, b: str) -> int:
    if a == b:
        return 0
    return -1 if rodar(["dpkg", "--compare-versions", a, "lt", b]).returncode == 0 else 1


por_versao = functools.cmp_to_key(comparar)


def falha_do_disco(e: OSError) -> str:
    porque = {errno.ENOSPC: "o disco encheu", errno.EDQUOT: "a sua cota de disco acabou", errno.EROFS: "o disco é só de leitura",
              errno.EACCES: "sem permissão", errno.EPERM: "sem permissão", errno.EIO: "o disco falhou, ou foi tirado no meio",
              errno.ENODEV: "o disco foi tirado no meio", errno.ENOENT: "não existe, ou o disco foi tirado no meio"}
    return f"{porque.get(e.errno, e.strerror or e)}" + (f": {e.filename}" if e.filename else "")


# ------------------------------------------------------------------ .deb

class Deb:
    """Um pacote do índice: os campos do control e onde o arquivo está."""

    def __init__(self, texto: str):
        self.texto = texto.strip("\n")
        c = dict(re.findall(r"^([A-Za-z0-9-]+):[ \t]*(.*)$", re.sub(r"\n[ \t]+", " ", self.texto), re.M))
        self.nome, self.versao, self.arq = c.get("Package", ""), c.get("Version", ""), c.get("Architecture", "")
        self.sha, self.tam, self.onde = c.get("SHA256", ""), int(c.get("Size") or 0), c.get("Filename", "")
        self.externos = {x.split("=")[0] for x in c.get("Gros-Externo", "").split()}
        if not (RE_NOME.fullmatch(self.nome) and RE_VERSAO.fullmatch(self.versao)):
            raise Recusa(f"pacote com nome ou versão inválida: {self.nome!r} {self.versao!r}")
        if self.arq not in ("all", ARQ):
            raise Recusa(f"{self.nome} é de {self.arq}; este repositório só tem {ARQ} e all")
        self.id = f"{self.nome} {self.versao} {self.arq}"
        # a época fica no nome (1:2.0 vira 1_2.0): sem ela, 1:2.0 e 2:2.0 seriam o mesmo arquivo
        self.destino = f"pool/main/{self.nome[0]}/{self.nome}/{self.nome}_{self.versao.replace(':', '_')}_{self.arq}.deb"

    def __str__(self):
        return f"{self.nome} {self.versao}"


def ler_deb(arq: str) -> Deb:
    r = rodar(["dpkg-deb", "-f", arq])
    if r.returncode:
        raise Recusa(f"{arq} não é um .deb válido")
    control = "\n".join(l for l in r.stdout.decode("utf-8", "replace").splitlines()
                        if l.strip() and not re.match(r"(Filename|Size|SHA256|MD5sum|SHA1|SHA512):", l))
    d = Deb(control)
    return Deb(f"{control}\nFilename: {d.destino}\nSize: {os.path.getsize(arq)}\nSHA256: {sha256(arq)}")


def debs_da_pasta(pasta: str) -> list[str]:
    achados = [os.path.join(p, n) for p, _, nomes in os.walk(pasta) for n in nomes if n.endswith(".deb")]
    return sorted(a for a in achados if stat.S_ISREG(os.lstat(a).st_mode))


def mais_novos(debs):
    """{nome: o de maior versão}. Uma pasta dist/ antiga guarda mais de uma versão."""
    melhor = {}
    for arq, d in debs:
        ja = melhor.get(d.nome)
        c = comparar(d.versao, ja[1].versao) if ja else 1
        if ja and c == 0 and d.sha != ja[1].sha:
            raise Recusa(f"há dois .deb diferentes de {d} em {os.path.dirname(arq)}")
        if c > 0:
            melhor[d.nome] = (arq, d)
    return dict(sorted(melhor.items()))


def copiar(origem: str, destino: str) -> None:
    fd = os.open(origem, os.O_RDONLY | os.O_NOFOLLOW)
    with open(fd, "rb") as f, open(destino, "wb") as g:
        shutil.copyfileobj(f, g, 2**20)
    os.chmod(destino, 0o644)


# ------------------------------------------------------------------ assinatura

@contextlib.contextmanager
def gpg(casa: str):
    """Função que roda o gpg nesta pasta; o agente dele morre no fim."""
    def chamar(*args, entrada=None):
        r = rodar(["gpg", "--homedir", casa, "--batch", "--yes", "--no-tty", "--pinentry-mode", "loopback", "--passphrase", "",
                   *args], input=entrada, env=GPG_ENV)
        if r.returncode:
            raise Recusa("o gpg falhou: " + r.stderr.decode("utf-8", "replace").strip()[-400:])
        return r.stdout
    try:
        yield chamar
    finally:
        rodar(["gpgconf", "--homedir", casa, "--kill", "all"], env=GPG_ENV)


def assinado(arq: str, chaveiro: str) -> tuple[str, str]:
    """(o texto que a assinatura cobre, impressão digital de quem assinou). Recusa se não confere."""
    if not os.path.exists(arq):
        raise Recusa("sem assinatura")
    with tempfile.TemporaryDirectory(prefix="gros-gpgv.") as t:
        saida = os.path.join(t, "texto")
        r = rodar(["gpgv", "--homedir", t, "--status-fd", "1", "--keyring", os.path.abspath(chaveiro), "--output", saida, arq], env=GPG_ENV)
        m = re.search(r"^\[GNUPG:\] VALIDSIG (?:\S+ ){9}([0-9A-F]{40,64})$", r.stdout.decode("utf-8", "replace"), re.M)
        if r.returncode or not m:
            raise Recusa("a assinatura não confere")
        with open(saida, encoding="utf-8") as f:
            return f.read(), m.group(1)


# ------------------------------------------------------------------ o repositório

class Repositorio:
    """Uma pasta com pool/ e dists/. abrir() confere a assinatura e só então lê."""

    def __init__(self, pasta: str, suite: str):
        self.pasta, self.suite, self.dists = pasta, suite, os.path.join(pasta, "dists", suite)
        self.debs: list[Deb] = []
        self.estado = {"versoes": {}, "publicacoes": [], "confiadas": []}
        self.fpr = ""

    def _ler(self, nome: str, somas: dict[str, str]) -> str:
        try:
            with open(os.path.join(self.dists, nome), "rb") as f:
                dados = f.read()
        except OSError as e:
            raise Recusa(f"falta {nome}: {e.strerror}") from None
        if hashlib.sha256(dados).hexdigest() != somas.get(nome):
            raise Recusa(f"{nome} foi mudado depois de assinado")
        return dados.decode("utf-8")

    def abrir(self, chaveiro: str | None) -> "Repositorio":
        """chaveiro None = o que a ISO deixou, ainda sem assinatura (só vale antes de a máquina ter chave)."""
        if chaveiro:
            texto, self.fpr = assinado(os.path.join(self.dists, "InRelease"), chaveiro)
        else:
            with open(os.path.join(self.dists, "Release"), encoding="utf-8") as f:
                texto = f.read()
        somas = {n: s for s, n in re.findall(r"^ ([0-9a-f]{64}) +\d+ (\S+)$", texto, re.M)}
        self.debs = [Deb(b) for b in self._ler(INDICE, somas).split("\n\n") if b.strip()]
        self.estado = json.loads(self._ler(ESTADO, somas))
        return self

    def versoes(self, nome: str) -> list[Deb]:
        """As do índice, da mais nova para a mais velha."""
        return sorted((d for d in self.debs if d.nome == nome), key=lambda d: por_versao(d.versao), reverse=True)

    def nomes(self) -> list[str]:
        return sorted({d.nome for d in self.debs})

    def acrescentar(self, novos: list[tuple[str, Deb]], de: str) -> None:
        """Os arquivos entram no pool e no índice (em memória: quem grava é o gravar)."""
        entraram = []
        for arq, d in novos:
            anterior = self.versoes(d.nome)
            destino = os.path.join(self.pasta, d.destino)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            os.replace(arq, destino)
            self.debs.append(d)
            self.estado["versoes"][d.id] = d.sha
            entraram.append([d.nome, d.versao, anterior[0].versao if anterior else ""])
        self.estado["publicacoes"].append({"quando": int(time.time()), "de": de, "entraram": entraram})
        for nome in {d.nome for _, d in novos}:
            todas = self.versoes(nome)
            for d in todas[VERSOES_GRANDE if todas[0].tam > GRANDE else VERSOES:]:
                self.debs.remove(d)

    def gravar(self, casa: str | None) -> None:
        """Escreve o índice ao lado e troca no fim; só depois apaga do pool o que saiu dele."""
        novo = os.path.join(self.pasta, "dists.novo")
        shutil.rmtree(novo, ignore_errors=True)
        base = os.path.join(novo, self.suite)
        os.makedirs(os.path.dirname(os.path.join(base, INDICE)))
        os.makedirs(os.path.join(self.pasta, "pool"), exist_ok=True)
        somas = ""
        indice = "".join(d.texto + "\n\n" for n in self.nomes() for d in self.versoes(n))
        for nome, texto in ((INDICE, indice), (ESTADO, json.dumps(self.estado, ensure_ascii=False, indent=1, sort_keys=True) + "\n")):
            dados = texto.encode()
            with open(os.path.join(base, nome), "wb") as f:
                f.write(dados)
            somas += f" {hashlib.sha256(dados).hexdigest()} {len(dados)} {nome}\n"
        agora = int(os.environ.get("SOURCE_DATE_EPOCH") or time.time())
        release = os.path.join(base, "Release")
        with open(release, "w", encoding="utf-8") as f:
            f.write(f"Origin: GROS\nLabel: GROS\nSuite: {self.suite}\nCodename: {self.suite}\nDate: {email.utils.formatdate(agora, usegmt=True)}\n"
                    f"Architectures: {ARQ}\nComponents: main\nDescription: pacotes do GROS neste PC\nSHA256:\n{somas}")
        if casa:
            with gpg(casa) as g:
                g("--digest-algo", "SHA512", "--clearsign", "-o", os.path.join(base, "InRelease"), release)
        velho = os.path.join(self.pasta, "dists.velho")
        shutil.rmtree(velho, ignore_errors=True)
        dists = os.path.join(self.pasta, "dists")
        os.sync()                                       # faltou luz: fica o de antes ou o de depois; entre os dois rename, a trava() conserta
        if os.path.isdir(dists):
            os.rename(dists, velho)
        os.rename(novo, dists)
        shutil.rmtree(velho, ignore_errors=True)
        limpar_pool(self)


def limpar_pool(repo: Repositorio) -> None:
    ficam = {os.path.join(repo.pasta, d.onde) for d in repo.debs}
    pool = os.path.join(repo.pasta, "pool")
    for pasta, _, nomes in os.walk(pool, topdown=False):
        for n in nomes:
            if os.path.join(pasta, n) not in ficam:
                os.unlink(os.path.join(pasta, n))
        if pasta != pool and not os.listdir(pasta):
            os.rmdir(pasta)


# ------------------------------------------------------------------ esta máquina

class Maquina:
    def __init__(self, raiz: str):
        self.raiz = os.path.abspath(raiz)
        self.pasta, self.chaveiro, self.fonte, self.casa = (os.path.join(self.raiz, p.lstrip("/")) for p in (REPO, CHAVEIRO, FONTE, CASA))
        try:
            with open(os.path.join(self.raiz, "etc/os-release"), encoding="utf-8") as f:
                self.suite = re.search(r'^VERSION_CODENAME="?([a-z]+)', f.read(), re.M).group(1)
        except (OSError, AttributeError):
            self.suite = "resolute"

    def exigir_root(self) -> None:
        if self.raiz == "/" and os.geteuid() != 0:
            raise Recusa("só o administrador mexe no repositório: use o gros distro publicar, que pede a senha")

    def abrir(self) -> Repositorio:
        """O repositório, conferido. Sem chaveiro a máquina ainda não tem chave: vale o que a ISO trouxe."""
        r = Repositorio(self.pasta, self.suite)
        if self.caiu_na_troca():
            raise Recusa("uma publicação foi interrompida no meio. Para voltar ao que estava: sudo gros repos sincronizar")
        if not os.path.exists(self.chaveiro):
            return r.abrir(None) if os.path.exists(os.path.join(r.dists, "Release")) else r
        try:
            return r.abrir(self.chaveiro)
        except Recusa as e:
            raise Recusa(f"o repositório deste PC ({REPO}) foi mexido por fora: {e}.\nVolte o arquivo por um snapshot, ou refaça o "
                         "repositório com: gros distro publicar PASTA --do-zero") from None

    def gravar(self, repo: Repositorio) -> None:
        """Assina e liga a fonte. A chave nasce aqui, na primeira vez; o chaveiro só aparece com o índice já assinado."""
        os.makedirs(self.casa, mode=0o700, exist_ok=True)
        for p in (os.path.dirname(self.casa), self.casa):
            os.chmod(p, 0o700)
        with gpg(self.casa) as g:
            if b"sec:" not in g("--with-colons", "--list-secret-keys"):
                g("--quick-gen-key", "GROS deste PC <gros@localhost>", "ed25519", "sign", "never")
            publica = g("--export")
        repo.gravar(self.casa)
        for arq, dados in ((self.chaveiro, publica), (self.fonte, (
                f"# Pacotes do GROS que moram neste PC (ADR 0018): gros distro publicar.\nTypes: deb\nURIs: file:{REPO}\nSuites: {self.suite}\n"
                f"Components: main\nArchitectures: {ARQ}\nSigned-By: {CHAVEIRO}\n"
                "# o relógio do PC pode atrasar, e a fonte é do próprio disco\nCheck-Date: no\n").encode())):
            os.makedirs(os.path.dirname(arq), exist_ok=True)
            with open(arq + ".novo", "wb") as f:
                f.write(dados)
            os.chmod(arq + ".novo", 0o644)
            os.replace(arq + ".novo", arq)

    def caiu_na_troca(self) -> bool:
        """Faltou luz entre os dois rename do gravar: o índice de antes está inteiro em dists.velho."""
        return not os.path.exists(os.path.join(self.pasta, "dists")) and os.path.isdir(os.path.join(self.pasta, "dists.velho"))

    @contextlib.contextmanager
    def trava(self):
        """Uma publicação por vez, com uma pasta de entrada que só o root abre."""
        os.makedirs(self.pasta, exist_ok=True)
        fd = os.open(self.pasta, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if self.caiu_na_troca():
                os.rename(os.path.join(self.pasta, "dists.velho"), os.path.join(self.pasta, "dists"))
            for n in os.listdir(self.pasta):            # sobra de uma publicação que caiu no meio
                if n.startswith(".entrada."):
                    shutil.rmtree(os.path.join(self.pasta, n), ignore_errors=True)
            with tempfile.TemporaryDirectory(prefix=".entrada.", dir=self.pasta) as entrada:
                yield entrada
        finally:
            os.close(fd)

    def atualizar_lista(self) -> None:
        """O apt relê só esta fonte, sem rede: o Discover e o apt upgrade já mostram. Se ele ainda não conhece nem o Ubuntu,
        não: o gros install veria uma lista e acharia que o apt está em dia."""
        if self.raiz == "/" and rodar(["apt-cache", "madison", "base-files"]).stdout.strip():
            rodar(["apt-get", "update", "-q", "-o", f"Dir::Etc::SourceList={FONTE}", "-o", "Dir::Etc::SourceParts=-",
                   "-o", "APT::Get::List-Cleanup=0", "-o", "DPkg::Lock::Timeout=60"])


def perguntar(pergunta: str, sim: bool) -> None:
    if sim:
        return
    if not sys.stdin.isatty():
        raise Recusa("a confirmação precisa de um terminal (ou de --sim, se você já decidiu)")
    if input(f"\n{pergunta} [s/N] ").strip().lower() not in ("s", "sim"):
        raise Recusa("nada foi mudado")


# ------------------------------------------------------------------ comandos

def do_outro_pc(m: Maquina, repo: Repositorio, pasta: str, entrada: str, a) -> list[tuple[str, Deb]]:
    """Os .deb de um repositório exportado, pelo índice assinado dele. A chave é conferida uma vez, por quem conhece o outro PC."""
    suites = os.listdir(os.path.join(pasta, "dists"))
    if suites != [m.suite]:
        raise Recusa(f"{pasta} é um repositório para {', '.join(suites) or 'nenhum sistema'}; este PC é {m.suite}")
    copia = os.path.join(entrada, "outro")
    os.makedirs(os.path.join(copia, "dists", m.suite, os.path.dirname(INDICE)))
    for n in ("InRelease", INDICE, ESTADO):             # lê sempre da cópia: a pasta pode mudar no meio
        try:
            copiar(os.path.join(pasta, "dists", m.suite, n), os.path.join(copia, "dists", m.suite, n))
        except OSError:
            raise Recusa(f"{pasta} não é um repositório exportado pelo GROS: falta {n}") from None
    chave = os.path.join(copia, CHAVE_EXPORTADA)
    try:
        copiar(os.path.join(pasta, CHAVE_EXPORTADA), chave)
        outro = Repositorio(copia, m.suite).abrir(chave)
    except (OSError, Recusa) as e:
        raise Recusa(f"{pasta} foi mexido depois de exportado, ou a cópia está incompleta: {e}") from None
    if outro.fpr not in (repo.fpr, *repo.estado["confiadas"]):
        if a.chave:
            if re.sub(r"\s", "", a.chave).upper() != outro.fpr:
                raise Recusa(f"quem assinou {pasta} foi {outro.fpr}, e não a chave que você disse")
        else:
            print(f"Estes pacotes vêm de outro PC, com a chave\n    {outro.fpr}\nÉ a que o 'gros distro exportar' mostrou lá?")
            perguntar("Confiar nos pacotes daquele PC?", False)
        repo.estado["confiadas"].append(outro.fpr)
    return [(os.path.join(pasta, d.onde), d) for d in outro.debs if ".." not in d.onde.split("/") and d.onde == d.destino]


def escolher(repo: Repositorio, oferta: dict) -> tuple[list, list]:
    """(novos, linhas para mostrar). Recusa versão repetida com outro conteúdo e pacote que não é do GROS."""
    do_gros = set(repo.nomes()).union(*(d.externos for d in [*repo.debs, *(d for _, d in oferta.values())] if d.nome.startswith("gros-")))
    novos, linhas, repetidas, estranhos, iguais, velhos = [], [], [], [], 0, []
    for nome, (arq, d) in oferta.items():
        ja, atual = repo.estado["versoes"].get(d.id), repo.versoes(nome)
        if ja and ja != d.sha:
            repetidas.append(str(d))
        elif ja and any(x.versao == d.versao for x in atual):
            iguais += 1
        elif atual and comparar(d.versao, atual[0].versao) < 0:
            velhos.append(f"{d} (já há a {atual[0].versao})")
        elif nome not in do_gros and not nome.startswith(("gros-", "ros-")):
            estranhos.append(nome)
        else:
            novos.append((arq, d))
            linhas.append(f"  {nome:<32} {atual[0].versao if atual else '(novo)'} -> {d.versao}")
    if repetidas:
        raise Recusa("esta versão já foi publicada com outro conteúdo, e quem a tem nunca receberia a mudança: "
                     + ", ".join(repetidas[:8]) + (f" e mais {len(repetidas) - 8}" if len(repetidas) > 8 else "")
                     + ".\nSuba a versão ([distro] versao, no distro.conf; num programa de externos/, a revisao da receita), monte e publique de novo.")
    if estranhos:
        raise Recusa(f"não são pacotes do GROS: {', '.join(estranhos)}. Tire-os da pasta: eles entrariam no lugar dos do Ubuntu.")
    if iguais:
        linhas.append(f"  {iguais} já publicado(s), sem mudança")
    linhas += [f"  fica de fora, é mais velho: {v}" for v in velhos]
    return novos, linhas


def cmd_publicar(m: Maquina, a) -> int:
    m.exigir_root()
    pasta = os.path.abspath(a.pasta)
    if not os.path.isdir(pasta):
        raise Recusa(f"{pasta} não é uma pasta")
    with m.trava() as entrada:
        repo = Repositorio(m.pasta, m.suite) if a.do_zero else m.abrir()
        exportado = os.path.isdir(os.path.join(pasta, "dists"))
        if not exportado and os.path.exists(os.path.join(pasta, CHAVE_EXPORTADA)):
            raise Recusa(f"{pasta} é uma cópia que não terminou. Repita no outro PC: gros distro exportar")
        oferta = mais_novos(do_outro_pc(m, repo, pasta, entrada, a) if exportado else ((arq, ler_deb(arq)) for arq in debs_da_pasta(pasta)))
        if not oferta:
            raise Recusa(f"nenhum .deb em {pasta}")
        novos, linhas = escolher(repo, oferta)
        print("Repositório do GROS neste PC:\n" + "\n".join(linhas))
        if not novos:
            print("nada novo para publicar")
            return 0
        precisa, livre = sum(d.tam for _, d in novos), shutil.disk_usage(m.pasta).free
        if precisa + 2**30 > livre:
            raise Recusa(f"não cabe: são {precisa // 2**20} MB e há {livre // 2**20} MB livres")
        if a.simular:
            return 0
        perguntar("Apagar o repositório de agora e publicar só isto?" if a.do_zero else "Publicar?", a.sim)
        prontos = []
        for i, (arq, d) in enumerate(novos):            # o que vale é a cópia que só o root alcança
            copia = os.path.join(entrada, f"{i}.deb")
            try:
                copiar(arq, copia)
            except OSError as e:
                raise Recusa(f"não consegui ler {arq}: {e.strerror}") from None
            conferido = ler_deb(copia)
            if (conferido.sha, conferido.id) != (d.sha, d.id):
                raise Recusa(f"{arq} não é o que o índice diz, ou mudou durante a cópia")
            prontos.append((copia, conferido))
        repo.acrescentar(prontos, re.sub(r"[^\w ./:@()-]", "", a.de or pasta)[:120])
        m.gravar(repo)
    m.atualizar_lista()
    print(f"\npublicado: {len(novos)} pacote(s). Chegam na atualização semanal, no Discover ou agora com: sudo apt upgrade\n"
          "Para voltar atrás: gros distro publicar --desfazer")
    return 0


def instalada(nome: str) -> str:
    r = rodar(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", nome], text=True)
    return r.stdout.split()[1] if r.returncode == 0 and r.stdout.startswith("installed ") else ""


def cmd_desfazer(m: Maquina, a) -> int:
    m.exigir_root()
    with m.trava():
        repo = m.abrir()
        pubs = repo.estado["publicacoes"]
        if len(pubs) < 2:
            raise Recusa("não há publicação para desfazer: o repositório está como nasceu")
        ultima = pubs[-1]
        sem_volta = [n for n, _, ant in ultima["entraram"] if ant and not any(d.versao == ant for d in repo.versoes(n))]
        if sem_volta:
            raise Recusa(f"a versão anterior já saiu do repositório: {', '.join(sem_volta)}")
        voltam, orfaos = [], []
        for n, v, ant in ultima["entraram"]:
            if m.raiz == "/" and instalada(n) == v:
                (voltam if ant else orfaos).append(f"{n}={ant}" if ant else n)
        print(f"Desfaz a publicação de {time.strftime('%d/%m/%Y %H:%M', time.localtime(ultima['quando']))} ({ultima['de']}):")
        print("\n".join(f"  {n:<32} {v} -> {ant or '(sai do repositório)'}" for n, v, ant in ultima["entraram"]))
        perguntar("Voltar?", a.sim)
        saem = {(n, v) for n, v, _ in ultima["entraram"]}
        repo.debs = [d for d in repo.debs if (d.nome, d.versao) not in saem]
        pubs.pop()                                      # as versões continuam na memória: não voltam com outro conteúdo
        m.gravar(repo)
    m.atualizar_lista()
    if orfaos:
        print(f"continuam instalados, sem versão anterior: {' '.join(orfaos)}. Para tirar: sudo apt remove {' '.join(orfaos)}")
    if voltam:
        r = subprocess.run(["apt-get", "install", "-y", "--allow-downgrades", "-o", "DPkg::Lock::Timeout=300",
                            "-o", "Dpkg::Options::=--force-confold", "--", *voltam], env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
        if r.returncode:
            raise Recusa("a publicação foi desfeita, mas o apt não voltou os pacotes instalados (mensagem acima). Repita com:\n"
                         f"  sudo apt install --allow-downgrades {' '.join(voltam)}")
    print("pronto: a publicação foi desfeita")
    return 0


def cmd_iniciar(m: Maquina, a) -> int:
    m.exigir_root()
    with m.trava():
        repo = m.abrir()
        if repo.fpr and os.path.exists(m.fonte) and os.path.isdir(os.path.join(m.casa, "private-keys-v1.d")):
            return 0
        m.gravar(repo)
    print(f"repositório do GROS neste PC ligado: {len(repo.nomes())} pacotes")
    return 0


def cmd_estado(m: Maquina, a) -> int:
    repo = m.abrir()
    if not repo.fpr:
        print("repositório do GROS neste PC: ainda não foi ligado" if repo.debs else "repositório do GROS neste PC: não existe")
        return 0
    core, pubs = repo.versoes("gros-core"), repo.estado["publicacoes"]
    print(f"repositório do GROS neste PC: {len(repo.nomes())} pacotes" + (f", gros-core {core[0].versao}" if core else ""))
    print(f"  chave desta máquina: {repo.fpr}")
    if pubs:
        print(f"  última publicação: {time.strftime('%d/%m/%Y %H:%M', time.localtime(pubs[-1]['quando']))}, {len(pubs[-1]['entraram'])} pacote(s) "
              f"({pubs[-1]['de']})" + ("; dá para desfazer" if len(pubs) > 1 else ""))
    return 0


def cmd_problemas(m: Maquina, a) -> int:
    if not os.path.isdir(m.pasta) or os.path.isdir(os.path.join(m.raiz, "run/casper")):
        return 0                                        # sessão ao vivo: a chave só nasce na máquina instalada
    try:
        repo = m.abrir()
    except Recusa as e:
        print("falha\t" + str(e).replace("\n", " "))
        return 0
    if not repo.fpr or not os.path.exists(m.fonte):
        print("aviso\to repositório do GROS neste PC está desligado: os gros-* não atualizam. Rode: sudo gros repos sincronizar")
    return 0


def cmd_exportar(m: Maquina, a) -> int:
    repo = m.abrir()
    if not repo.fpr:
        raise Recusa("o repositório deste PC ainda não foi ligado. Rode: sudo gros repos sincronizar")
    destino = os.path.join(os.path.abspath(a.pasta), EXPORTADO)
    if os.path.isdir(destino) and os.listdir(destino) and not os.path.exists(os.path.join(destino, CHAVE_EXPORTADA)):
        raise Recusa(f"{destino} já existe e não foi feito por este comando: não vou mexer nele")
    os.makedirs(destino, exist_ok=True)
    # a chave vai primeiro: é a marca de que a pasta é deste comando, e deixa retomar uma cópia interrompida
    shutil.copyfile(m.chaveiro, os.path.join(destino, CHAVE_EXPORTADA))
    faltam = []
    for d in repo.debs:
        alvo = os.path.join(destino, d.onde)
        if not (os.path.exists(alvo) and os.path.getsize(alvo) == d.tam and sha256(alvo) == d.sha):
            faltam.append((d, alvo))
    precisa = sum(d.tam - (os.path.getsize(alvo) if os.path.exists(alvo) else 0) for d, alvo in faltam) + FOLGA_EXPORTAR
    livre = shutil.disk_usage(destino).free
    if faltam and precisa > livre:
        raise Recusa(f"não cabe em {destino}: faltam copiar {precisa // 2**20} MB e há {livre // 2**20} MB livres")
    for d, alvo in faltam:
        os.makedirs(os.path.dirname(alvo), exist_ok=True)
        shutil.copyfile(os.path.join(m.pasta, d.onde), alvo)
        if sha256(alvo) != d.sha:
            raise Recusa(f"{d.onde} não confere com o índice: o repositório foi mexido por fora, ou o disco está falhando")
    novo, dists = os.path.join(destino, "dists.novo"), os.path.join(destino, "dists")
    shutil.rmtree(novo, ignore_errors=True)
    shutil.copytree(os.path.join(m.pasta, "dists"), novo, copy_function=shutil.copyfile)
    shutil.rmtree(dists, ignore_errors=True)
    os.rename(novo, dists)
    limpar_pool(Repositorio(destino, m.suite).abrir(m.chaveiro))
    print(f"exportado para {destino}: {len(repo.debs)} pacotes, {len(faltam)} copiados agora\n"
          f"No outro PC com GROS:  gros distro publicar {destino}\nEle vai mostrar a chave deste PC, que é\n    {repo.fpr}")
    return 0


def cmd_conferir(m: Maquina, a) -> int:
    pasta = os.path.abspath(a.pasta)
    print(Repositorio(pasta, a.suite or m.suite).abrir(os.path.join(pasta, CHAVE_EXPORTADA)).fpr)
    return 0


def avulso(pasta: str, suite: str, debs: list[str]) -> Repositorio:
    """Repositório novo, sem assinatura, com a maior versão de cada .deb. Copia: os originais ficam."""
    repo = Repositorio(pasta, suite)
    oferta = mais_novos((arq, ler_deb(arq)) for arq in debs)
    if "gros-core" not in oferta:
        raise Recusa("falta o gros-core (rode 'make deb')")
    os.makedirs(pasta, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".entrada.", dir=pasta) as t:
        novos = []
        for i, (arq, d) in enumerate(oferta.values()):
            copiar(arq, os.path.join(t, str(i)))
            novos.append((os.path.join(t, str(i)), d))
        repo.acrescentar(novos, "a instalação")
    repo.gravar(None)
    os.chmod(pasta, 0o755)
    print(f"{len(novos)} pacotes em {pasta} ({sum(d.tam for d in repo.debs) // 2**20} MB)")
    return repo


def cmd_semear(m: Maquina, a) -> int:
    m.exigir_root()
    if os.path.exists(m.chaveiro):
        raise Recusa("esta máquina já tem o repositório dela")
    shutil.rmtree(m.pasta, ignore_errors=True)
    avulso(m.pasta, m.suite, a.debs)
    return 0


def cmd_esquecer(m: Maquina, a) -> int:
    m.exigir_root()
    shutil.rmtree(m.casa, ignore_errors=True)
    for arq in (m.fonte, os.path.join(m.pasta, "dists", m.suite, "InRelease"), m.chaveiro):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(arq)
    return 0


def cmd_montar(m: Maquina, a) -> int:
    pasta = os.path.abspath(a.pasta)
    if os.path.isdir(pasta) and os.listdir(pasta):
        if not os.path.exists(os.path.join(pasta, "dists", a.suite or m.suite, ESTADO)):
            raise Recusa(f"{pasta} não está vazia e não foi feita por este programa: não vou apagar")
        shutil.rmtree(pasta)
    avulso(pasta, a.suite or m.suite, a.debs)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raiz", default="/")
    s = ap.add_subparsers(dest="acao", required=True)
    p = s.add_parser("publicar")
    p.add_argument("pasta")
    for o in ("--sim", "--simular", "--do-zero"):
        p.add_argument(o, action="store_true")
    p.add_argument("--chave", default="")
    p.add_argument("--de", default="")
    s.add_parser("desfazer").add_argument("--sim", action="store_true")
    for n in ("iniciar", "estado", "problemas", "esquecer"):
        s.add_parser(n)
    s.add_parser("exportar").add_argument("pasta")
    p = s.add_parser("conferir")
    p.add_argument("--suite", default="")
    p.add_argument("pasta")
    s.add_parser("semear").add_argument("debs", nargs="+")
    p = s.add_parser("montar")
    p.add_argument("--suite", default="")
    p.add_argument("pasta")
    p.add_argument("debs", nargs="+")
    a = ap.parse_args(argv)
    os.umask(0o022)
    try:
        return globals()["cmd_" + a.acao](Maquina(a.raiz), a)
    except Recusa as e:
        print(f"gros: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"gros: parei no meio: {falha_do_disco(e)}. O repositório deste PC continua inteiro; resolva e repita o comando.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ngros: interrompido", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
