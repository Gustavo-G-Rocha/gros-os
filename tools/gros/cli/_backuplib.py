"""Motor do `gros backup` (ADR 0044): varre a pasta pessoal, copia o que mudou e devolve qualquer versão.

O destino, disco ou nuvem, tem sempre a mesma forma, e os arquivos ficam lá como arquivos comuns:

    <base>/atual/          a pasta pessoal como estava na última cópia
    <base>/versoes/<id>/   o que a cópia <id> trocou ou tirou de atual/ (como era ANTES dela)
    <base>/indice/<id>.jsonl.gz   tudo o que a versão <id> tem: caminho, tamanho, data, permissão e sha256

Um arquivo da versão V está na primeira versoes/<id> com id > V que o tenha; se nenhuma tem, está em atual/.
A cópia interrompida só não deixa índice: o que ela afastou continua sendo achado por essa mesma regra, e a cópia
seguinte confere atual/ arquivo por arquivo antes de confiar nele.

Só biblioteca padrão. Quem fala com o usuário, com o systemd e com a configuração é o backup.py.
"""
import errno
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time

RE_ID = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")
FORMATO_ID = "%Y-%m-%d_%H%M%S"
TEMPORARIO = ".gros-novo-"
BLOCO = 1 << 20
RESERVA = 200 * 1000 * 1000                  # não encher o disco até a borda (índices, arredondamento de bloco)
# não aceitam : * ? " < > |, juntam Maiúscula com minúscula e perdem permissão
FS_WINDOWS = {"vfat", "msdos", "exfat", "ntfs", "ntfs3", "fuseblk"}
FS_FAT = {"vfat", "msdos"}
SUMICO_MINIMO = 100                          # abaixo disso, apagar metade dos arquivos é uso normal


class Problema(Exception):
    """Algo que o dono precisa saber; a mensagem já está pronta para a tela."""


class DestinoAusente(Problema):
    """O disco não está ligado ou a nuvem não respondeu: tenta de novo mais tarde."""


class Interrompida(Problema):
    """Parou no meio de propósito (Modo ROS, bateria). A próxima cópia continua daqui."""


def humano(n):
    for un in ("B", "kB", "MB", "GB"):
        if abs(n) < 1000 or un == "GB":
            return f"{n:.0f} {un}" if un in ("B", "kB") else f"{n:.1f} {un}".replace(".", ",")
        n /= 1000


MOTIVOS = {errno.EACCES: "sem permissão", errno.EPERM: "sem permissão", errno.ENOENT: "não existe mais",
           errno.EEXIST: "já existe outra coisa com esse nome", errno.ENOTDIR: "já existe um arquivo no lugar da pasta",
           errno.EISDIR: "já existe uma pasta com esse nome", errno.EIO: "erro de leitura do disco",
           errno.ENAMETOOLONG: "nome comprido demais", errno.EINVAL: "nome não aceito", errno.EFBIG: "arquivo grande demais"}


def motivo_de(ex):
    return MOTIVOS.get(ex.errno) or ex.strerror or str(ex)


def caminho_seguro(p):
    """O índice vem de um disco que pode ter passado por outras mãos: nada de sair da pasta pessoal por ele."""
    return bool(p) and "\0" not in p and all(s not in ("", ".", "..") for s in p.split("/"))


# ---------------------------------------------------------------- o que fica de fora

def _regex(padrao):
    return "".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in padrao)


class Regras:
    """Lista de exclusões. Uma por linha; o cabeçalho de excluir.txt explica o formato para o usuário."""

    def __init__(self, linhas, sem_caixa=False):
        grupos = {"nome": [], "nome_pasta": [], "caminho": [], "caminho_pasta": []}
        self._contendo = []
        fl = re.I if sem_caixa else 0
        for linha in linhas:
            linha = linha.strip()
            if not linha or linha.startswith("#"):
                continue
            if " contendo " in linha:
                pasta, _, marca = linha.partition(" contendo ")
                self._contendo.append((re.compile(_regex(pasta.strip().strip("/")), fl), marca.strip()))
                continue
            so_pasta = linha.endswith("/")
            corpo = linha.strip("/")
            grupo = ("caminho" if "/" in linha.rstrip("/") else "nome") + ("_pasta" if so_pasta else "")
            grupos[grupo].append(_regex(corpo))
        self._re = {g: re.compile("|".join(f"(?:{p})" for p in ps), fl) if ps else None for g, ps in grupos.items()}

    def _casa(self, grupo, texto):
        return self._re[grupo] is not None and self._re[grupo].fullmatch(texto) is not None

    def fora(self, rel, nome, pasta):
        if self._casa("nome", nome) or self._casa("caminho", rel):
            return True
        return pasta and (self._casa("nome_pasta", nome) or self._casa("caminho_pasta", rel))

    def fora_pelo_conteudo(self, nome, dentro):
        return any(marca in dentro and r.fullmatch(nome) for r, marca in self._contendo)


def varrer(raiz, regras, pular=()):
    """({caminho: entrada}, {caminho: motivo do que não deu para ler}). Não segue atalhos.

    pular: caminhos absolutos que são ponto de montagem (outro disco, sshfs): não são a pasta pessoal."""
    entradas, falhas, pilha = {}, {}, [""]
    while pilha:
        rel = pilha.pop()
        try:
            with os.scandir(os.path.join(raiz, rel) if rel else raiz) as it:
                itens = list(it)
        except FileNotFoundError:
            entradas.pop(rel, None)
            continue
        except OSError as e:
            falhas[rel] = motivo_de(e)
            continue
        if rel and regras.fora_pelo_conteudo(rel.rpartition("/")[2], {i.name for i in itens}):
            entradas.pop(rel, None)
            continue
        for i in itens:
            p = f"{rel}/{i.name}" if rel else i.name
            try:
                st = i.stat(follow_symlinks=False)
                e = {"m": stat.S_IMODE(st.st_mode), "ns": st.st_mtime_ns}
                if stat.S_ISLNK(st.st_mode):
                    if not regras.fora(p, i.name, False):
                        entradas[p] = {"t": "l", "a": os.readlink(i.path)}
                elif stat.S_ISDIR(st.st_mode):
                    if not regras.fora(p, i.name, True) and i.path not in pular:
                        entradas[p] = {"t": "d", "m": e["m"]}
                        pilha.append(p)
                elif stat.S_ISREG(st.st_mode) and not regras.fora(p, i.name, False):
                    entradas[p] = {"t": "f", **e, "n": st.st_size}
            except FileNotFoundError:
                continue
            except OSError as ex:
                falhas[p] = motivo_de(ex)
    return entradas, falhas


# ---------------------------------------------------------------- arquivos e índice

def abrir_leitura(caminho):
    return os.fdopen(os.open(caminho, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                             | getattr(os, "O_BINARY", 0)), "rb", buffering=0)


def sha_de(caminho, parar=lambda: None):
    h = hashlib.sha256()
    with abrir_leitura(caminho) as f:
        while True:
            b = f.read(BLOCO)
            if not b:
                return h.hexdigest()
            h.update(b)
            parar()


def gravar_indice(caminho, cabecalho, entradas):
    with gzip.open(caminho, "wt", encoding="ascii", compresslevel=6) as f:
        f.write(json.dumps(cabecalho) + "\n")
        for p in sorted(entradas):
            f.write(json.dumps({"p": p, **entradas[p]}, separators=(",", ":")) + "\n")


def ler_indice(caminho, so_cabecalho=False):
    """(cabeçalho, {caminho: entrada}). Problema se o arquivo está estragado ou tenta sair da pasta."""
    try:
        with gzip.open(caminho, "rt", encoding="ascii") as f:
            cab = json.loads(f.readline())
            entradas = {}
            if not so_cabecalho:
                for linha in f:
                    e = json.loads(linha)
                    p = e.pop("p")
                    if not caminho_seguro(p) or not caminho_seguro(e.get("g", p)) or e["t"] not in "fdl":
                        raise ValueError(f"caminho suspeito: {p!r}")
                    entradas[p] = e
            return cab, entradas
    except (OSError, EOFError, ValueError, KeyError, TypeError) as e:
        raise Problema(f"índice estragado ({os.path.basename(caminho)}): {e}") from e


def guardado(p, e):
    """Nome com que o arquivo está no destino (só difere do caminho em disco formatado para o Windows)."""
    return e.get("g", p)


RESERVADOS = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)


def nome_para_windows(p):
    partes = []
    for s in p.split("/"):
        s = "".join(f"%{ord(c) & 0xFF:02X}" if c in '<>:"\\|?*' or ord(c) < 32 or 0xDC80 <= ord(c) <= 0xDCFF else c for c in s)
        if s[-1] in ". ":
            s = s[:-1] + f"%{ord(s[-1]):02X}"
        if RESERVADOS.match(s):
            s = f"%{ord(s[0]):02X}" + s[1:]
        partes.append(s)
    return "/".join(partes)


def nome_livre(g, usados):
    """Em disco do Windows, Leia.txt e leia.txt são o mesmo arquivo: o segundo ganha um número."""
    base, n = g, 2
    while g.casefold() in usados:
        pasta, barra, nome = base.rpartition("/")
        raiz, ext = os.path.splitext(nome)
        g, n = f"{pasta}{barra}{raiz}~{n}{ext}", n + 1
    usados.add(g.casefold())
    return g


# ---------------------------------------------------------------- destino: disco

class Disco:
    """Pasta num disco montado. Copia com sha256 calculado na mesma leitura, para um nome temporário, e só então
    troca: o arquivo antigo vai para versoes/<id> e nunca há metade de arquivo em atual/."""

    def __init__(self, base, fs=""):
        self.base, self.fs = base, fs
        self.windows = fs in FS_WINDOWS
        self.confere_data = fs not in FS_FAT             # a FAT guarda hora local, com 2 s de folga
        self.dev = None

    def _c(self, *partes):
        return os.path.join(self.base, *partes)

    def preparar(self, leia_me=""):
        try:
            for d in ("", "atual", "versoes", "indice"):
                os.makedirs(self._c(d), mode=0o700, exist_ok=True)
            prova = self._c(TEMPORARIO + "prova")
            with open(prova, "w", encoding="utf-8") as f:
                f.write(leia_me)
            marca = 1_600_000_000 * 10**9
            try:                                       # disco que não guarda a data: a conferência fica só no tamanho
                os.utime(prova, ns=(marca, marca))
                self.confere_data = self.confere_data and abs(os.stat(prova).st_mtime_ns - marca) < 2 * 10**9
                os.utime(prova)
            except OSError:
                self.confere_data = False
            os.replace(prova, self._c("LEIA-ME.txt"))
            self.dev = os.stat(self.base).st_dev
        except OSError as e:
            raise Problema(f"não consigo gravar em {self.base}: {motivo_de(e)}. Confira se o disco não está só para "
                           "leitura e se a pasta é sua.") from e

    def _ainda_montado(self):
        try:
            if os.stat(self.base).st_dev == self.dev:
                return
        except OSError:
            pass
        raise Problema("o disco de backup sumiu no meio da cópia. Ligue de novo: a próxima cópia continua daqui.")

    def _ids(self, sub, sufixo=""):
        try:
            nomes = os.listdir(self._c(sub))
        except FileNotFoundError:
            return []
        except OSError as e:
            raise Problema(f"não consigo ler {self._c(sub)}: {motivo_de(e)}") from e
        return sorted(n[:len(n) - len(sufixo)] for n in nomes if n.endswith(sufixo) and RE_ID.match(n[:len(n) - len(sufixo)]))

    def indices(self):
        return self._ids("indice", ".jsonl.gz")

    def versoes(self):
        return self._ids("versoes")

    def abrir_indice(self, ident):
        return self._c("indice", ident + ".jsonl.gz")

    def listar(self, sub, com_sha=False):
        """{nome guardado: (tamanho, data, None)}; de passagem apaga temporários de uma cópia interrompida."""
        out, pilha = {}, [""]
        while pilha:
            rel = pilha.pop()
            try:
                with os.scandir(self._c(sub, rel) if rel else self._c(sub)) as it:
                    for i in it:
                        p = f"{rel}/{i.name}" if rel else i.name
                        if i.is_dir(follow_symlinks=False):
                            pilha.append(p)
                        elif i.name.startswith(TEMPORARIO):
                            try:
                                os.unlink(i.path)
                            except OSError:
                                pass
                        else:
                            st = i.stat(follow_symlinks=False)
                            out[p] = (st.st_size, st.st_mtime_ns, None)
            except FileNotFoundError:
                continue
            except OSError as e:
                raise Problema(f"não consigo ler {self._c(sub, rel)}: {motivo_de(e)}. O disco pode estar com defeito.") from e
        return out

    def confere(self, tem, g, e):
        """O arquivo guardado parece ser o desta entrada? (tamanho e data; o conteúdo é com o sha256)"""
        t = tem.get(g)
        return bool(t) and t[0] == e["n"] and (not self.confere_data or abs(t[1] - e["ns"]) < 2 * 10**9)

    def livre(self):
        return shutil.disk_usage(self.base).free

    def nomear(self, copiar, antes):
        """Escolhe o nome guardado de cada arquivo; quem já tem um fica com ele."""
        if not self.windows:
            return
        usados = {guardado(p, e).casefold() for p, e in antes.items() if e["t"] == "f"}
        for p, e in sorted(copiar.items()):
            a = antes.get(p)
            g = guardado(p, a) if a and a["t"] == "f" else nome_livre(nome_para_windows(p), usados)
            if g != p:
                e["g"] = g

    def _mover(self, g, ident):
        antigo, destino = self._c("atual", g), self._c("versoes", ident, g)
        if os.path.lexists(antigo):
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            os.replace(antigo, destino)

    def afastar(self, nomes, ident, parar):
        try:
            for g in nomes:
                parar()
                self._mover(g, ident)
                pasta = os.path.dirname(g)
                while pasta:                           # a pasta que ficou vazia pode virar arquivo nesta mesma cópia
                    try:
                        os.rmdir(self._c("atual", pasta))
                    except OSError:
                        break
                    pasta = os.path.dirname(pasta)
        except OSError as e:
            self._ainda_montado()
            raise Problema(f"não consegui guardar a versão antiga de {g}: {motivo_de(e)}") from e

    def guardar(self, origem, copiar, ident, tem, novos, refazer, parar, andou):
        """Copia cada {caminho: entrada}; gera (caminho, entrada ou None, motivo). Completa a entrada com o sha256.
        O que está em `refazer` já se sabe estragado no destino: é trocado no lugar, sem virar versão antiga."""
        for p, e in copiar.items():
            parar()
            self._ainda_montado()
            g = guardado(p, e)
            de, para = os.path.join(origem, p), self._c("atual", g)
            tmp = os.path.join(os.path.dirname(para), TEMPORARIO + str(os.getpid()))
            if self.fs in FS_FAT and e["n"] >= 4 * 2**30:
                yield p, None, "passa de 4 GB, o limite do formato deste disco (FAT32)"
                continue
            try:
                if p in novos and self.confere(tem, g, e):       # veio de uma cópia interrompida: vale se for igual
                    s = sha_de(de, parar)
                    if s == sha_de(para, parar):
                        andou(e["n"])
                        yield p, {**e, "s": s}, ""
                        continue
                f = abrir_leitura(de)
            except OSError as ex:
                yield p, None, motivo_de(ex)
                continue
            erro_leitura = None
            try:
                with f:
                    st = os.fstat(f.fileno())
                    e = {**e, "m": stat.S_IMODE(st.st_mode), "ns": st.st_mtime_ns}
                    os.makedirs(os.path.dirname(para), exist_ok=True)
                    h, n = hashlib.sha256(), 0
                    with open(tmp, "wb") as t:
                        while True:
                            try:
                                b = f.read(BLOCO)
                            except OSError as ex:
                                erro_leitura = motivo_de(ex)
                                break
                            if not b:
                                break
                            t.write(b)
                            h.update(b)
                            n += len(b)
                            andou(len(b))
                            parar()
                if erro_leitura:
                    os.unlink(tmp)
                    yield p, None, erro_leitura
                    continue
                for ajuste in (lambda: os.chmod(tmp, e["m"] | (0o200 if self.windows else 0)), lambda: os.utime(tmp, ns=(e["ns"], e["ns"]))):
                    try:
                        ajuste()
                    except OSError:
                        pass                             # FAT/exFAT/NTFS: a permissão e a data estão no índice
                if p not in refazer:
                    self._mover(g, ident)
                os.replace(tmp, para)
            except OSError as ex:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                self._ainda_montado()
                if ex.errno == errno.ENOSPC:
                    raise Problema("o disco de backup encheu no meio da cópia. Libere espaço nele ou guarde versões por "
                                   "menos tempo: gros backup configurar guardar 30") from ex
                if ex.errno in (errno.EIO, errno.EROFS, errno.ENODEV):
                    raise Problema(f"o disco de backup deu erro de gravação ({motivo_de(ex)}). Ele pode estar com defeito.") from ex
                yield p, None, f"o disco de backup não aceitou: {motivo_de(ex)}"
                continue
            yield p, {**e, "n": n, "s": h.hexdigest()}, ""

    def ainda_tem(self, g, e):
        try:
            st = os.stat(self._c("atual", g))
            return self.confere({g: (st.st_size, st.st_mtime_ns)}, g, e)
        except OSError:
            return False

    def gravar_indice(self, local, ident):
        sincronizar = getattr(os, "sync", lambda: None)
        try:
            sincronizar()                               # primeiro os arquivos, depois o índice que jura que estão lá
            tmp = self._c("indice", TEMPORARIO + ident)
            shutil.copyfile(local, tmp)
            os.replace(tmp, self.abrir_indice(ident))
            sincronizar()
        except OSError as e:
            self._ainda_montado()
            raise Problema(f"não consegui gravar o índice da cópia: {motivo_de(e)}") from e

    def apagar_indice(self, ident):
        os.unlink(self.abrir_indice(ident))

    def apagar_versao(self, ident):
        if RE_ID.match(ident):
            shutil.rmtree(self._c("versoes", ident))

    def tamanho(self):
        return sum(t[0] for sub in ("atual", "versoes", "indice") for t in self.listar(sub).values())

    def trazer(self, sub, nomes, _tmp, _parar):
        return {g: self._c(sub, g) for g in nomes}

    def sha_guardado(self, sub, g, _achado, parar):
        return sha_de(self._c(sub, g), parar)


# ---------------------------------------------------------------- destino: nuvem (rclone)

class Nuvem:
    """Pasta num remoto que o dono criou no `rclone config`. O GROS nunca abre a configuração do rclone nem responde
    a pergunta de senha: --ask-password=false faz o rclone falhar em vez de perguntar."""

    windows = False

    def __init__(self, base, cache):
        self.base, self.cache = base, cache
        self._depois, self._afastados = {}, []

    def _rclone(self, *args, lista=None, parar=lambda: None, ok=(0,)):
        """(código, saída, erros [(objeto, mensagem)]). Levanta DestinoAusente fora dos códigos aceitos."""
        with tempfile.TemporaryDirectory(prefix="gros-backup-") as d:
            cmd = ["rclone", "--ask-password=false", "--use-json-log", "--log-level", "ERROR", *args]
            if lista is not None:
                arq = os.path.join(d, "lista")
                with open(arq, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                    f.writelines(x + "\n" for x in lista)
                cmd += ["--files-from-raw", arq]
            with open(os.path.join(d, "saida"), "w+", encoding="utf-8", errors="surrogateescape") as so, \
                    open(os.path.join(d, "erro"), "w+", encoding="utf-8", errors="replace") as se:
                try:
                    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=so, stderr=se)
                except FileNotFoundError:
                    raise Problema("o rclone não está instalado. Para instalar: gros install files") from None
                try:
                    while True:
                        try:
                            proc.wait(1)
                            break
                        except subprocess.TimeoutExpired:
                            parar()
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait()
                so.seek(0)
                se.seek(0)
                saida, erros = so.read(), []
                for linha in se:
                    try:
                        j = json.loads(linha)
                        erros.append((j.get("object", ""), j.get("msg", "").strip()))
                    except ValueError:
                        if linha.strip():
                            erros.append(("", linha.strip()))
        if proc.returncode not in ok:
            raise DestinoAusente("a nuvem não respondeu: " + (erros[-1][1][:300] if erros else f"rclone saiu com {proc.returncode}"))
        return proc.returncode, saida, erros

    def preparar(self, leia_me=""):
        if not self.indices() and leia_me:             # falha aqui = sem rede ou sem login: nada foi mexido
            with tempfile.TemporaryDirectory(prefix="gros-backup-") as d:
                arq = os.path.join(d, "LEIA-ME.txt")
                with open(arq, "w", encoding="utf-8") as f:
                    f.write(leia_me)
                self._rclone("copyto", "--checksum", arq, f"{self.base}/LEIA-ME.txt")

    def _nomes(self, sub, *args):
        cod, saida, _ = self._rclone("lsf", *args, f"{self.base}/{sub}", ok=(0, 3))        # 3 = a pasta não existe
        return saida.splitlines() if cod == 0 else []

    def indices(self):
        fim = ".jsonl.gz"
        return sorted(n[:-len(fim)] for n in self._nomes("indice", "--files-only") if n.endswith(fim) and RE_ID.match(n[:-len(fim)]))

    def versoes(self):
        return sorted(n.rstrip("/") for n in self._nomes("versoes", "--dirs-only") if RE_ID.match(n.rstrip("/")))

    def abrir_indice(self, ident):
        local = os.path.join(self.cache, ident + ".jsonl.gz")
        if not os.path.exists(local):
            os.makedirs(self.cache, mode=0o700, exist_ok=True)
            self._rclone("copyto", f"{self.base}/indice/{ident}.jsonl.gz", local)
        return local

    def listar(self, sub, com_sha=False):
        extra = ["--hash", "--hash-type", "sha256"] if com_sha else []
        cod, saida, _ = self._rclone("lsjson", "-R", "--files-only", "--no-mimetype", *extra, f"{self.base}/{sub}", ok=(0, 3))
        out = {}
        for o in json.loads(saida or "[]") if cod == 0 else []:
            somas = {k.lower().replace("-", ""): v for k, v in (o.get("Hashes") or {}).items()}
            out[o["Path"]] = (o["Size"], None, somas.get("sha256") or None)
        return out

    def confere(self, tem, g, e):
        return g in tem and tem[g][0] == e["n"]

    def livre(self):
        try:
            _, saida, _ = self._rclone("about", "--json", self.base.partition(":")[0] + ":")
            return json.loads(saida).get("free")
        except (DestinoAusente, ValueError):
            return None                                # muitos serviços não informam

    def nomear(self, copiar, antes):
        pass                                           # o rclone já traduz os nomes que cada serviço não aceita

    def afastar(self, nomes, ident, parar):
        if nomes:
            self._rclone("move", f"{self.base}/atual", f"{self.base}/versoes/{ident}", lista=nomes, parar=parar)
            self._afastados = nomes

    def guardar(self, origem, copiar, ident, tem, novos, refazer, parar, andou):
        for pasta in {x for g in self._afastados for x in _pais(g)} & set(copiar):
            self._rclone("rmdirs", f"{self.base}/atual/{pasta}", ok=(0, 3))      # era pasta, agora é arquivo
        prontos, falhou = {}, {}
        for p, e in copiar.items():
            parar()
            if "\n" in p or "\r" in p:
                falhou[p] = "nome com quebra de linha não vai para a nuvem"
                continue
            try:
                st = os.stat(os.path.join(origem, p), follow_symlinks=False)
                prontos[p] = {**e, "m": stat.S_IMODE(st.st_mode), "ns": st.st_mtime_ns, "n": st.st_size,
                              "s": sha_de(os.path.join(origem, p), parar)}
            except OSError as ex:
                falhou[p] = motivo_de(ex)
        # novo: o rclone pula o que uma cópia interrompida já enviou. Mudado: vai sempre, porque nem todo serviço
        # guarda a data, e aí uma mudança de mesmo tamanho passaria por igual
        antigas, geral = ["--backup-dir", f"{self.base}/versoes/{ident}"], "sem detalhe do rclone"
        for extra, lista in ((["--ignore-times", *antigas], [p for p in prontos if p not in novos and p not in refazer]),
                             (["--ignore-times"], [p for p in prontos if p in refazer]),
                             (antigas, [p for p in prontos if p in novos])):
            if not lista:
                continue
            _, _, erros = self._rclone("copy", *extra, origem, f"{self.base}/atual", lista=lista, parar=parar,
                                       ok=range(-255, 256))
            for objeto, mensagem in erros:
                if objeto in prontos:
                    falhou[objeto] = mensagem[:200]
                else:
                    geral = mensagem[:300]
        self._depois = self.listar("atual")
        if sum(1 for p in prontos if p in falhou or p not in self._depois) * 2 > len(prontos):
            raise DestinoAusente(f"a nuvem parou de responder no meio da cópia ({geral}). A próxima continua daqui.")
        for p, e in prontos.items():
            if p in falhou:
                continue
            try:
                st = os.stat(os.path.join(origem, p), follow_symlinks=False)
                mudou = (st.st_size, st.st_mtime_ns) != (e["n"], e["ns"])
            except OSError:
                mudou = True
            if p not in self._depois or (self._depois[p][0] != e["n"] and not mudou):
                falhou[p] = "não chegou inteiro na nuvem"
                continue
            if mudou:                                  # não sei qual conteúdo subiu: sem sha256, a próxima cópia refaz
                e = {k: v for k, v in e.items() if k != "s"} | {"n": self._depois[p][0]}
            andou(e["n"])
            yield p, e, ""
        for p, motivo in falhou.items():
            yield p, None, motivo

    def ainda_tem(self, g, e):
        return self.confere(self._depois, g, e)

    def gravar_indice(self, local, ident):
        self._rclone("copyto", local, f"{self.base}/indice/{ident}.jsonl.gz")
        os.makedirs(self.cache, mode=0o700, exist_ok=True)
        shutil.copyfile(local, os.path.join(self.cache, ident + ".jsonl.gz"))

    def apagar_indice(self, ident):
        self._rclone("deletefile", f"{self.base}/indice/{ident}.jsonl.gz")
        try:
            os.unlink(os.path.join(self.cache, ident + ".jsonl.gz"))
        except OSError:
            pass

    def apagar_versao(self, ident):
        if RE_ID.match(ident):
            self._rclone("purge", f"{self.base}/versoes/{ident}", ok=(0, 3))

    def tamanho(self):
        return sum(t[0] for t in self.listar("").values())

    def trazer(self, sub, nomes, tmp, parar):
        pasta = tempfile.mkdtemp(dir=tmp)
        self._rclone("copy", f"{self.base}/{sub}", pasta, lista=list(nomes), parar=parar, ok=range(-255, 256))
        return {g: os.path.join(pasta, g) for g in nomes}

    def sha_guardado(self, sub, g, achado, _parar):
        return achado[2]                               # o que o serviço informa; None = só o tamanho foi conferido


def _pais(g):
    while "/" in g:
        g = g.rpartition("/")[0]
        yield g


# ---------------------------------------------------------------- copiar

def ultima_legivel(destino):
    """(id, entradas, estragados) da versão mais nova que dá para ler; (None, {}, …) se não há nenhuma."""
    estragados = []
    for ident in reversed(destino.indices()):
        try:
            return ident, ler_indice(destino.abrir_indice(ident))[1], estragados
        except DestinoAusente:
            raise
        except Problema:
            estragados.append(ident)
    return None, {}, estragados


def novo_id(ids, agora=None):
    """Data e hora, sempre depois da última: o relógio pode ter voltado, e a ordem das versões depende do nome."""
    t, ultimo = time.time() if agora is None else agora, max(ids, default="")
    if time.strftime(FORMATO_ID, time.localtime(t)) <= ultimo:
        t = time.mktime(time.strptime(ultimo, FORMATO_ID)) + 1
    while (ident := time.strftime(FORMATO_ID, time.localtime(t))) <= ultimo:
        t += 1
    return ident


def aposentar(destino, atual, dias, agora=None):
    """Apaga versões com mais de `dias` dias; a última legível fica sempre."""
    corte = time.strftime(FORMATO_ID, time.localtime(max(86400, (time.time() if agora is None else agora) - dias * 86400)))
    ids = destino.indices()
    velhas = [i for i in ids if i < corte and atual is not None and i < atual]
    if not velhas:
        return 0
    for i in velhas:
        destino.apagar_indice(i)
    primeira = min(i for i in ids if i not in velhas)
    for v in destino.versoes():
        if v <= primeira:                              # só servia às versões que acabaram de sair
            try:
                destino.apagar_versao(v)
            except OSError:
                pass                                   # sobra espaço ocupado, não falta arquivo
    return len(velhas)


def copiar(destino, origem, regras, *, dias=90, refazer=(), pular=(), cabecalho=None, leia_me="", tmp=None,
           confirma_sumico=lambda sumiram, total: False, parar=lambda: None, andou=lambda n: None, dizer=lambda t: None):
    """Uma cópia. Devolve {id, nova, arquivos, bytes, copiados, copiados_bytes, tirados, falhas, estragados}."""
    destino.preparar(leia_me)
    ant_id, antes, estragados = ultima_legivel(destino)
    dizer("procurando o que mudou…")
    entradas, falhas = varrer(origem, regras, pular)
    parar()
    if "" in falhas:
        raise Problema(f"não consigo ler a sua pasta pessoal ({origem}): {falhas['']}")
    for p, a in antes.items():                         # pasta que hoje não abre não é pasta apagada
        if p not in entradas and (p in falhas or any(x in falhas for x in _pais(p))):
            entradas[p] = a
    eram = [p for p, a in antes.items() if a["t"] == "f"]
    sumiram = sum(1 for p in eram if p not in entradas)
    if sumiram > SUMICO_MINIMO and sumiram * 2 > len(eram) and not confirma_sumico(sumiram, len(eram)):
        raise Problema(f"{sumiram} dos {len(eram)} arquivos da última cópia não existem mais na sua pasta. Parei para "
                       "você conferir. Se é isso mesmo, rode num terminal: gros backup agora")
    tem = destino.listar("atual")
    novo, fazer = {}, {}
    for p, e in entradas.items():
        a = antes.get(p)
        if e["t"] != "f":
            novo[p] = e
        elif (a and a["t"] == "f" and a.get("s") and (a["n"], a["ns"]) == (e["n"], e["ns"]) and p not in refazer
              and destino.confere(tem, guardado(p, a), a)):
            novo[p] = {**a, "m": e["m"]}
        else:
            fazer[p] = {k: v for k, v in e.items() if k in ("t", "m", "ns", "n")}
    destino.nomear(fazer, antes)
    ficam = {guardado(p, e) for d in (novo, fazer) for p, e in d.items() if e["t"] == "f"}
    sobras = sorted(g for g in tem if g not in ficam)
    res = {"id": ant_id, "nova": False, "copiados": 0, "copiados_bytes": 0, "tirados": sumiram, "falhas": falhas,
           "estragados": estragados}
    if fazer or sobras or novo != antes or ant_id is None:
        aposentar(destino, ant_id, dias)
        novos = {p for p in fazer if p not in antes}
        falta = sum(e["n"] for p, e in fazer.items() if not (p in novos and destino.confere(tem, guardado(p, e), e)))
        livre = destino.livre()
        if livre is not None and falta + RESERVA > livre:
            raise Problema(f"falta espaço no destino: a cópia precisa de {humano(falta + RESERVA)} e há {humano(livre)} livres. "
                           "Libere espaço ou guarde versões por menos tempo: gros backup configurar guardar 30")
        ident = novo_id(sorted({*destino.indices(), *destino.versoes()}))
        dizer(f"copiando {len(fazer)} arquivos ({humano(falta)})…")
        destino.afastar(sobras, ident, parar)
        for p, e, motivo in destino.guardar(origem, fazer, ident, tem, novos, refazer, parar, andou):
            a = antes.get(p)
            if e is not None:
                novo[p] = e
                res["copiados"] += 1
                res["copiados_bytes"] += e["n"]
                continue
            if not os.path.lexists(os.path.join(origem, p)):
                continue                               # apagado durante a cópia
            falhas[p] = motivo
            if a and a["t"] == "f" and destino.ainda_tem(guardado(p, a), a):
                novo[p] = a                            # a versão anterior dele continua valendo
        if novo != antes or ant_id is None:            # igual à última (só refez um arquivo ou não leu outro): sem versão
            fd, local = tempfile.mkstemp(suffix=".gz", dir=tmp)
            os.close(fd)
            try:
                gravar_indice(local, {"formato": 1, "id": ident, **(cabecalho or {}), "falhas": len(falhas),
                                      "arquivos": sum(e["t"] == "f" for e in novo.values()),
                                      "bytes": sum(e.get("n", 0) for e in novo.values())}, novo)
                destino.gravar_indice(local, ident)
            finally:
                os.unlink(local)
            res.update(id=ident, nova=True)
    res["arquivos"] = sum(e["t"] == "f" for e in novo.values())
    res["bytes"] = sum(e.get("n", 0) for e in novo.values())
    return res


# ---------------------------------------------------------------- conferir e restaurar

def lugares(destino, com_sha=False):
    """({id: {nome: achado}}, {nome: achado}) do que há em versoes/ e em atual/."""
    porver = {}
    for caminho, achado in destino.listar("versoes", com_sha).items():
        ident, _, g = caminho.partition("/")
        if RE_ID.match(ident) and g:
            porver.setdefault(ident, {})[g] = achado
    return dict(sorted(porver.items())), destino.listar("atual", com_sha)


def onde_esta(ident, g, e, porver, atual):
    """Lugares em que o arquivo da versão pode estar, do mais provável para o menos: [(subpasta, achado)]."""
    out = [(f"versoes/{v}", nomes[g]) for v, nomes in porver.items() if v > ident and g in nomes]
    if g in atual:
        out.append(("atual", atual[g]))
    return [x for x in out if x[1][0] == e["n"]]


def conferir(destino, parar=lambda: None, andou=lambda n: None):
    """Relê tudo o que está guardado, de todas as versões. {conferidos, so_tamanho, problemas [(versão, caminho,
    motivo)], refazer [caminhos da última versão]}"""
    ids = destino.indices()
    porver, atual = lugares(destino, com_sha=True)
    feitos, problemas, refazer, so_tamanho = {}, [], [], 0
    for ident in reversed(ids):
        try:
            _, entradas = ler_indice(destino.abrir_indice(ident))
        except DestinoAusente:
            raise
        except Problema as e:
            problemas.append((ident, "", str(e)))
            continue
        for p, e in entradas.items():
            if e["t"] != "f" or not e.get("s"):
                continue
            g = guardado(p, e)
            achados = onde_esta(ident, g, e, porver, atual)
            motivo = "não está mais na cópia"
            for sub, achado in achados[:1]:
                chave = (sub, g)
                if chave not in feitos:
                    parar()
                    try:
                        feitos[chave] = destino.sha_guardado(sub, g, achado, parar)
                    except OSError as ex:
                        feitos[chave] = f"erro: {motivo_de(ex)}"
                    so_tamanho += feitos[chave] is None
                    andou(e["n"])
                motivo = "" if feitos[chave] in (None, e["s"]) else "o conteúdo guardado está estragado"
            if motivo:
                problemas.append((ident, p, motivo))
                if ident == ids[-1]:
                    refazer.append(p)
    return {"conferidos": len(feitos), "so_tamanho": so_tamanho, "problemas": problemas, "refazer": refazer}


def recorte(entradas, alvo):
    """As entradas do caminho pedido e do que há dentro dele ("" = a pasta pessoal inteira)."""
    if not alvo:
        return dict(entradas)
    return {p: e for p, e in entradas.items() if p == alvo or p.startswith(alvo + "/")}


def conflitos(pedido, raiz):
    """O que já existe hoje, diferente do que está na cópia: seria sobrescrito."""
    out = []
    for p, e in pedido.items():
        alvo = os.path.join(raiz, p)
        try:
            st = os.lstat(alvo)
        except OSError:
            continue
        if e["t"] == "d":
            igual = stat.S_ISDIR(st.st_mode)
        elif e["t"] == "l":
            igual = stat.S_ISLNK(st.st_mode) and os.readlink(alvo) == e["a"]
        else:
            igual = stat.S_ISREG(st.st_mode) and st.st_size == e["n"]
            if igual and st.st_mtime_ns != e["ns"]:
                try:
                    igual = sha_de(alvo) == e.get("s")
                except OSError:
                    igual = False
        if not igual:
            out.append(p)
    return out


def restaurar(destino, ident, pedido, raiz, *, tmp=None, parar=lambda: None, andou=lambda n: None):
    """Põe as entradas `pedido` da versão em `raiz`, por cima do que houver. Só entra arquivo com o sha256 certo.
    Devolve (quantos, {caminho: motivo})."""
    falhas, feitos = {}, 0
    real = os.path.realpath(raiz)

    def pai_certo(p):
        """Cria a pasta do arquivo; recusa se um atalho no caminho levaria a gravação para outro lugar."""
        pasta = os.path.dirname(p)
        os.makedirs(os.path.join(raiz, pasta), exist_ok=True)
        if os.path.realpath(os.path.join(raiz, pasta)) != os.path.normpath(os.path.join(real, pasta)):
            raise OSError(errno.ELOOP, "a pasta hoje é um atalho para outro lugar")

    porver, atual = lugares(destino)
    fila = {}
    for p, e in pedido.items():
        if e["t"] == "f":
            fila[p] = [sub for sub, _ in onde_esta(ident, guardado(p, e), e, porver, atual)]
    pastas_novas = []
    for p in sorted(p for p, e in pedido.items() if e["t"] == "d"):
        try:
            if not os.path.isdir(os.path.join(raiz, p)):
                pai_certo(p + "/x")
                pastas_novas.append(p)
        except OSError as ex:
            falhas[p] = motivo_de(ex)
    with tempfile.TemporaryDirectory(prefix="gros-restaurar-", dir=tmp) as trab:
        while fila:
            rodada = {}
            for p, subs in list(fila.items()):
                if subs:
                    rodada.setdefault(subs.pop(0), []).append(p)
                else:
                    falhas.setdefault(p, "não está mais na cópia")
                    del fila[p]
            for sub, ps in rodada.items():
                veio = destino.trazer(sub, [guardado(p, pedido[p]) for p in ps], trab, parar)
                for p in ps:
                    parar()
                    e, alvo = pedido[p], os.path.join(raiz, p)
                    novo = os.path.join(os.path.dirname(alvo), TEMPORARIO + str(os.getpid()))
                    try:
                        pai_certo(p)
                        h = hashlib.sha256()
                        with abrir_leitura(veio[guardado(p, e)]) as f, \
                                os.fdopen(os.open(novo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                                                  | getattr(os, "O_BINARY", 0), 0o600), "wb") as t:
                            while True:
                                b = f.read(BLOCO)
                                if not b:
                                    break
                                t.write(b)
                                h.update(b)
                                andou(len(b))
                        if e.get("s") and h.hexdigest() != e["s"]:
                            falhas[p] = "o conteúdo guardado está estragado"
                            os.unlink(novo)
                            continue                   # tenta o próximo lugar, se houver
                        os.chmod(novo, e["m"] & 0o777)
                        os.utime(novo, ns=(e["ns"], e["ns"]))
                        os.replace(novo, alvo)
                    except OSError as ex:
                        falhas[p] = motivo_de(ex)
                        try:
                            os.unlink(novo)
                        except OSError:
                            pass
                        if ex.errno == errno.ENOSPC:
                            raise Problema("falta espaço no seu disco para restaurar isso.") from ex
                        continue
                    falhas.pop(p, None)
                    fila.pop(p)
                    feitos += 1
    for p, e in pedido.items():
        if e["t"] != "l":
            continue
        alvo = os.path.join(raiz, p)
        try:
            pai_certo(p)
            if os.path.islink(alvo) and os.readlink(alvo) == e["a"]:
                continue
            novo = os.path.join(os.path.dirname(alvo), TEMPORARIO + str(os.getpid()))
            os.symlink(e["a"], novo)
            os.replace(novo, alvo)
            feitos += 1
        except OSError as ex:
            falhas[p] = motivo_de(ex)
    for p in reversed(pastas_novas):                   # a permissão por último: a pasta pode ser só leitura
        try:
            os.chmod(os.path.join(raiz, p), pedido[p]["m"] & 0o777)
        except OSError:
            pass
    return feitos, falhas
