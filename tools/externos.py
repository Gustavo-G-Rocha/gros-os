#!/usr/bin/env python3
"""Programas de terceiros que não têm .deb no archive do Ubuntu 26.04 nem Flatpak (ADR 0016).

Cada programa é uma receita declarativa em externos/<pacote>/receita.ini:
  tipo = deb          .deb oficial do fornecedor, usado SEM modificação (versão fixa, sha256 conferido)
  tipo = reempacotar  arquivo oficial (zip/tar) -> .deb nosso em /opt/gros-extras/<pacote>,
                      com .desktop, ícone, tipos MIME e link em /usr/bin
  tipo = compilar     código-fonte oficial -> compilado num chroot limpo -> .deb como o reempacotado
  tipo = npm          package.json e package-lock.json da receita -> .deb nosso em /opt/gros/<nome> com o
                      node_modules pronto; nenhum script de instalação dos pacotes roda (ADR 0047)

Uso:
  tools/externos.py listar
  tools/externos.py conferir                 receitas bem formadas (sem rede)
  tools/externos.py baixar  [pacote...]      build/cache/externos/, confere sha256 (e md5, quando publicado)
  tools/externos.py montar  [pacote...]      baixar + dist/extras/*.deb  (é o que `make externos` roda)
  tools/externos.py guardar [pacote...]      copia de dist/extras para os artefatos da forja, de onde a ISO Full os pega
  tools/externos.py lint                     lintian: zero erro nos nossos; os do fornecedor só relatório
  tools/externos.py faltando --edicao full   externos que a edição pede e ainda não estão em dist/extras
  tools/externos.py testar-instalados [pacote...]  (dentro do chroot de teste) confere os pacotes instalados
  tools/externos.py precisa | precisa-compilar   pacotes que o chroot de teste / de compilação precisa
  (testar-instalados e precisa sem nome: só o catálogo; receita pendente só entra pedida pelo nome)

No sistema instalado (pacote gros-externos, ADR 0024) as receitas ficam em /usr/share/gros/externos/receitas:
  externos.py estado <pacote...>     uma linha por pacote: nome, versão da receita, versão instalada, ok|antigo|falta
  externos.py instalar <pacote...>   (root) baixa, confere, monta e instala o que falta ou está antigo; é o que o
                                     `gros install` e o `gros apps sync` chamam

Tipo "compilar" (só quando não há binário oficial utilizável): externos/<pacote>/construir.sh compila
do código-fonte num chroot limpo (sudo make compilar-externos), sempre para x86-64 básico.

Só biblioteca padrão. Precisa de dpkg-deb para montar. Nunca executa binário baixado: só extrai e empacota
(o tipo compilar roda o build do código-fonte, e só dentro do chroot descartável de compilação).
"""
from __future__ import annotations

import argparse
import base64
import binascii
import configparser
import fnmatch
import gzip
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

RAIZ = Path(__file__).resolve().parent.parent
# Instalado (gros-externos) ele roda como root: os caminhos são fixos, e a variável de ambiente não escolhe a receita
INSTALADO = str(Path(__file__).resolve()).startswith("/usr/")
if INSTALADO:
    RECEITAS = Path("/usr/share/gros/externos/receitas")
    CACHE = Path("/var/cache/gros/externos/baixados")
    TRAB = Path("/var/cache/gros/externos/montagem")
    SAIDA = Path("/var/cache/gros/externos/deb")
    DISTRO = Path("/etc/gros/distro.conf")
    ARTEFATOS = Path("/srv/gros-lab/artefatos/extras")        # só existe na forja
else:
    RECEITAS = Path(os.environ.get("GROS_EXTERNOS", RAIZ / "externos"))
    CACHE = Path(os.environ.get("GROS_EXTERNOS_CACHE", RAIZ / "build" / "cache" / "externos"))
    TRAB = RAIZ / "build" / "externos"
    SAIDA = Path(os.environ.get("GROS_EXTERNOS_SAIDA", RAIZ / "dist" / "extras"))
    DISTRO = RAIZ / "distro.conf"
    ARTEFATOS = Path(os.environ.get("GROS_ARTEFATOS", "/srv/gros-lab/artefatos")) / "extras"    # ver forja/montar-iso.sh
PREFIXO_OPT = "/opt/gros-extras/"
PREFIXO_NPM = "/opt/gros/"
REGISTRO_NPM = "https://registry.npmjs.org/"
PASTA_R = "/usr/lib/R/site-library/"          # pacote do R (r-cran-*): só carrega de lá, e o nome da pasta é o dele no CRAN
TIPOS = ("deb", "reempacotar", "compilar", "npm")
NOSSOS = ("reempacotar", "compilar", "npm")   # .deb montado por nós (o "deb" é do fornecedor)
NOME_OK = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
SHA256_OK = re.compile(r"^[0-9a-f]{64}$")
MD5_OK = re.compile(r"^[0-9a-f]{32}$")
# licenças cujo texto o Debian já traz em /usr/share/common-licenses
COMUNS = {"GPL-2.0": "GPL-2", "GPL-3.0": "GPL-3", "LGPL-2.1": "LGPL-2.1", "LGPL-3.0": "LGPL-3",
          "Apache-2.0": "Apache-2.0", "MPL-2.0": "MPL-2.0"}
# binário copyleft redistribuído por nós: o copyright aponta o código-fonte da mesma versão (fonte_codigo)
COPYLEFT = re.compile(r"^(A|L)?GPL-")


class Falha(Exception):
    """Erro com mensagem para gente (em português)."""


class PrecisaCompilar(Falha):
    """Receita de compilar fora do chroot de compilação."""


# ---------------------------------------------------------------- receitas

@dataclass
class Fonte:
    chave: str                  # "fonte" (principal) ou "fonte.<algo>"
    url: str
    sha256: str
    conferencia: str
    md5: str = ""
    sha512: str = ""            # quando a conferência independente publica sha512 (ex.: PKGBUILD do Arch)
    extrair: str = "auto"       # auto | zip | tar | nenhum
    raiz: str = ""              # pasta de dentro do arquivo que vira a raiz (some do caminho)
    destino: str = ""           # fontes extras: caminho absoluto do arquivo dentro do pacote
    tamanho: int = 0            # bytes do download (0 = a receita não diz)

    @property
    def arquivo(self) -> str:
        nome = PurePosixPath(self.url.split("?", 1)[0]).name
        return f"{(self.sha256 or self.sha512)[:12]}-{nome}"


@dataclass
class Receita:
    pacote: str
    pasta: Path
    tipo: str
    versao: str
    revisao: str
    arquitetura: str
    licenca: str
    copyright: str
    site: str
    secao: str
    resumo: str
    descricao: str
    depende: str
    recomenda: str
    sugere: str
    destino: str
    links: list[tuple[str, str]]
    excluir: list[str]
    instalar: list[tuple[str, str]]
    licenca_arquivo: str
    fontes: list[Fonte]
    teste: dict[str, str] = field(default_factory=dict)
    compilar_depende: list[str] = field(default_factory=list)
    licenca_nota: str = ""
    pendente: str = ""          # receita pronta, mas ainda fora do catálogo (motivo); `make externos` pula
    fonte_codigo: str = ""      # código-fonte DESTA versão (repositório + tag): vai no Source: do copyright

    @property
    def versao_deb(self) -> str:
        return self.versao if self.tipo == "deb" else f"{self.versao}-{self.revisao}"

    @property
    def arquivo_deb(self) -> str:
        v = self.versao_deb.split(":", 1)[-1]
        return f"{self.pacote}_{v}_{self.arquitetura}.deb"


def _linhas(texto: str) -> list[str]:
    return [l.strip() for l in texto.splitlines() if l.strip() and not l.strip().startswith("#")]


def _pares(texto: str, sep: str) -> list[tuple[str, str]]:
    pares = []
    for l in _linhas(texto):
        if sep not in l:
            raise Falha(f"linha sem '{sep}': {l!r}")
        a, b = (x.strip() for x in l.split(sep, 1))
        pares.append((a, b))
    return pares


def _junta(texto: str) -> str:
    """Campo de dependência: aceita várias linhas, sai numa linha só (sintaxe Debian)."""
    return " ".join(texto.split())


def _json(caminho: Path) -> dict:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Falha(f"{caminho}: {e}") from None


def pacotes_npm(pasta: Path) -> list[tuple[str, dict]]:
    """[(node_modules/..., entrada)] do package-lock.json que vão no .deb: fora os que já vêm dentro do arquivo de
    outro pacote e os opcionais de outro sistema. A ordem põe cada pacote antes dos que moram dentro dele."""
    def serve(p: dict) -> bool:
        return all(nosso in p.get(campo, [nosso]) for campo, nosso in (("os", "linux"), ("cpu", "x64"), ("libc", "glibc")))
    return sorted((c, p) for c, p in _json(pasta / "package-lock.json").get("packages", {}).items()
                  if c and not p.get("inBundle") and serve(p))


def _fonte_npm(caminho: str, p: dict) -> Fonte:
    algo, _, soma = p.get("integrity", "").partition("-")
    try:
        sha512 = base64.b64decode(soma, validate=True).hex() if algo == "sha512" else ""
    except binascii.Error:
        sha512 = ""
    return Fonte(chave=caminho, url=p.get("resolved", ""), sha256="", sha512=sha512, extrair="tar",
                 conferencia="integrity do package-lock.json, publicado pelo registro do npm")


def ler_receita(pasta: Path) -> Receita:
    ini = pasta / "receita.ini"
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    with open(ini, encoding="utf-8") as f:
        cp.read_file(f)
    if "pacote" not in cp:
        raise Falha(f"{ini}: falta a seção [pacote]")
    p = cp["pacote"]
    fontes = []
    for sec in cp.sections():
        if sec == "fonte" or sec.startswith("fonte."):
            s = cp[sec]
            fontes.append(Fonte(chave=sec, url=s.get("url", ""), sha256=s.get("sha256", "").lower(),
                                conferencia=" ".join(s.get("conferencia", "").split()),
                                md5=s.get("md5", "").lower(), sha512=s.get("sha512", "").lower(),
                                extrair=s.get("extrair", "auto"),
                                raiz=s.get("raiz", "").strip("/"), destino=s.get("destino", ""),
                                tamanho=int(s.get("tamanho", "0"))))
    fontes.sort(key=lambda f: (f.chave != "fonte", f.chave))
    if p.get("tipo") == "npm":
        fontes += [_fonte_npm(c, x) for c, x in pacotes_npm(pasta)]
    nome = p.get("nome", pasta.name)
    try:
        return Receita(
            pacote=nome, pasta=pasta, tipo=p.get("tipo", ""), versao=p.get("versao", ""),
            revisao=p.get("revisao", "0gros1"), arquitetura=p.get("arquitetura", "amd64"),
            licenca=p.get("licenca", ""), copyright=" ".join(p.get("copyright", "").split()),
            site=p.get("site", ""), secao=p.get("secao", "misc"), resumo=" ".join(p.get("resumo", "").split()),
            descricao=" ".join(p.get("descricao", "").split()), depende=_junta(p.get("depende", "")),
            recomenda=_junta(p.get("recomenda", "")), sugere=_junta(p.get("sugere", "")),
            destino=p.get("destino", PREFIXO_OPT + nome), links=_pares(p.get("links", ""), "->"),
            excluir=_linhas(p.get("excluir", "")), instalar=_pares(p.get("instalar", ""), "<-"),
            licenca_arquivo=p.get("licenca_arquivo", ""), fontes=fontes,
            teste=dict(cp["teste"]) if "teste" in cp else {},
            compilar_depende=cp["compilar"].get("depende", "").split() if "compilar" in cp else [],
            licenca_nota=" ".join(p.get("licenca_nota", "").split()),
            pendente=" ".join(p.get("pendente", "").split()),
            fonte_codigo=p.get("fonte_codigo", "").strip(),
        )
    except Falha as e:
        raise Falha(f"{ini}: {e}") from None


def receitas(nomes: list[str] | None = None) -> list[Receita]:
    todas = {d.name: d for d in sorted(RECEITAS.iterdir()) if (d / "receita.ini").is_file()} if RECEITAS.is_dir() else {}
    if nomes:
        faltam = [n for n in nomes if n not in todas]
        if faltam:
            raise Falha(f"receita desconhecida: {', '.join(faltam)} (há: {', '.join(todas) or 'nenhuma'})")
        return [ler_receita(todas[n]) for n in nomes]
    return [ler_receita(d) for d in todas.values()]


def do_catalogo(nomes: list[str] | None = None) -> list[Receita]:
    """Pedido pelo nome: exatamente essas receitas. Sem nome: só as do catálogo — receita `pendente` (QCAD)
    não foi montada nem instalada, então não entra no teste nem nas ferramentas de teste."""
    rs = receitas(nomes)
    return rs if nomes else [r for r in rs if not r.pendente]


def _problemas_npm(r: Receita) -> list[str]:
    erros = []
    pedido, trava = _json(r.pasta / "package.json"), _json(r.pasta / "package-lock.json")
    if pedido.get("version") != r.versao:
        erros.append(f"package.json diz version {pedido.get('version')!r}, a receita diz {r.versao!r}")
    if trava.get("lockfileVersion") != 3:
        erros.append("package-lock.json precisa ser lockfileVersion 3")
    if not pedido.get("dependencies") or trava.get("packages", {}).get("", {}).get("dependencies") != pedido["dependencies"]:
        erros.append("package-lock.json não é deste package.json (refaça: npm install --package-lock-only --ignore-scripts)")
    for nome, v in pedido.get("dependencies", {}).items():
        if not re.match(r"^[0-9]+\.[0-9]+\.[0-9]+$", v):
            erros.append(f"{nome}: versão {v!r} não é fixa")
    for f, (caminho, p) in zip(r.fontes, pacotes_npm(r.pasta)):
        if not f.url.startswith(REGISTRO_NPM) or not f.sha512:
            erros.append(f"{caminho}: precisa vir de {REGISTRO_NPM} com integrity sha512")
        if p.get("hasInstallScript"):
            erros.append(f"{caminho}: tem script de instalação, que não roda aqui; sem ele o pacote pode ficar pela metade")
    return erros


def problemas(r: Receita) -> list[str]:
    """Tudo que está errado numa receita, sem rede. Lista vazia = ok."""
    erros = []
    e = erros.append
    if r.pacote != r.pasta.name:
        e(f"nome '{r.pacote}' diferente da pasta '{r.pasta.name}'")
    if not NOME_OK.match(r.pacote):
        e(f"nome de pacote inválido: {r.pacote!r}")
    if r.tipo not in TIPOS:
        e(f"tipo deve ser {' ou '.join(TIPOS)}, veio {r.tipo!r}")
    if not r.versao or not re.match(r"^[0-9][A-Za-z0-9.+~:-]*$", r.versao):
        e(f"versão inválida: {r.versao!r}")
    if r.tipo in NOSSOS and not re.match(r"^[0-9a-z.+~]+$", r.revisao):
        e(f"revisão inválida: {r.revisao!r}")
    if r.arquitetura not in ("amd64", "all"):
        e(f"arquitetura deve ser amd64 ou all, veio {r.arquitetura!r}")
    for campo in ("licenca", "site", "resumo"):
        if not getattr(r, campo):
            e(f"falta o campo '{campo}'")
    if r.site and not r.site.startswith("https://"):
        e("site precisa ser https://")
    if r.fonte_codigo and not (r.fonte_codigo.startswith("https://") and r.versao.split("+")[0] in r.fonte_codigo):
        e("fonte_codigo precisa ser https:// e citar a versão (repositório + tag do código-fonte)")
    if r.tipo in NOSSOS and COPYLEFT.match(r.licenca) and not r.fonte_codigo:
        e(f"licença {r.licenca} (binário redistribuído): falta 'fonte_codigo' (repositório + tag do código-fonte)")
    if len(r.resumo) > 72:
        e(f"resumo com {len(r.resumo)} caracteres (máximo 72)")
    if r.tipo == "npm":
        erros += _problemas_npm(r)
    elif not r.fontes or r.fontes[0].chave != "fonte":
        e("falta a seção [fonte] (o arquivo principal)")
    for f in r.fontes if r.tipo != "npm" else ():
        onde = f"[{f.chave}]"
        if not f.url.startswith("https://"):
            e(f"{onde} url precisa ser https://")
        if not SHA256_OK.match(f.sha256):
            e(f"{onde} sha256 ausente ou malformado")
        if f.md5 and not MD5_OK.match(f.md5):
            e(f"{onde} md5 malformado")
        if f.sha512 and not re.match(r"^[0-9a-f]{128}$", f.sha512):
            e(f"{onde} sha512 malformado")
        if not f.conferencia:
            e(f"{onde} falta 'conferencia' (contra o quê o sha256 foi conferido)")
        if f.extrair not in ("auto", "zip", "tar", "nenhum"):
            e(f"{onde} extrair deve ser auto, zip, tar ou nenhum")
        if f.chave != "fonte" and not (f.destino.startswith("/") or f.destino == "-"):
            e(f"{onde} fonte extra precisa de 'destino' absoluto (ou '-': só usada na montagem, ex. licença)")
        # versão fixada: a URL tem de citar a versão (nada de "latest")
        if f.chave == "fonte" and r.versao:
            candidatos = {r.versao, r.versao.replace("+", "-"), r.versao.split("+")[0]}
            if not any(c in f.url for c in candidatos):
                e(f"{onde} a url não cita a versão {r.versao} (versão tem de ser fixa)")
        if "latest" in f.url:
            e(f"{onde} url com 'latest' não é versão fixa")
    if r.tipo == "deb":
        if len(r.fontes) != 1:
            e("tipo deb usa só [fonte] (o .deb do fornecedor entra como veio)")
        if (r.pasta / "raiz").exists() or r.links or r.instalar:
            e("tipo deb não aceita raiz/, links nem instalar: o .deb do fornecedor não é modificado")
    if r.tipo == "compilar":
        if not (r.pasta / "construir.sh").is_file():
            e("tipo compilar precisa de externos/<pacote>/construir.sh")
        if not r.compilar_depende:
            e("tipo compilar precisa de [compilar] depende = <pacotes para compilar>")
    if r.tipo in NOSSOS:
        prefixo = PREFIXO_NPM if r.tipo == "npm" else PREFIXO_OPT
        if r.pacote.startswith("r-cran-") and r.tipo == "compilar":
            if r.destino.lower() != PASTA_R.lower() + r.pacote.removeprefix("r-cran-") or not r.destino.startswith(PASTA_R):
                e(f"destino de pacote do R deve ser {PASTA_R}<nome no CRAN>")
        elif not r.destino.startswith(prefixo) or r.destino.rstrip("/") == prefixo.rstrip("/"):
            e(f"destino deve ficar em {prefixo}<nome>")
        if not r.descricao:
            e("falta 'descricao'")
        if not r.copyright:
            e("falta 'copyright' (de quem é o programa)")
        if "libc6" not in r.depende and "${shlibs}" not in r.depende and r.arquitetura == "amd64":
            e("binário amd64 sem 'libc6' no depende (o lintian reprova)")
        for de, para in r.links:
            if not de.startswith("/usr/bin/"):
                e(f"link {de}: só em /usr/bin")
            if para.startswith("/") or ".." in PurePosixPath(para).parts:
                e(f"link {de} -> {para}: o alvo é relativo ao destino, sem '..'")
        for para, de in r.instalar:
            if not para.startswith("/usr/share/"):
                e(f"instalar {para}: só em /usr/share")
        for s in ("preinst", "postinst", "prerm", "postrm"):
            if (r.pasta / s).exists() and not (r.pasta / s).read_text(encoding="utf-8").startswith("#!/bin/sh"):
                e(f"{s} precisa começar com #!/bin/sh")
    if "versao" not in r.teste:
        e("falta [teste] versao = <comando que imprime a versão>")
    return erros


# ---------------------------------------------------------------- download

def _soma(caminho: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar_fonte(f: Fonte, cache: Path | None = None, silencioso: bool = False) -> Path:
    cache = cache or CACHE
    cache.mkdir(parents=True, exist_ok=True)
    alvo = cache / f.arquivo
    algo, esperado = ("sha256", f.sha256) if f.sha256 else ("sha512", f.sha512)
    if not esperado:
        raise Falha(f"sem soma fixada para {f.url}")
    if alvo.exists():
        if _soma(alvo, algo) == esperado:
            return alvo
        alvo.unlink()                                   # cache corrompido: baixa de novo
    parcial = alvo.with_name(alvo.name + ".parcial")
    if not silencioso:
        print(f"  baixando {f.url}" + (f" ({f.tamanho / 1e6:.0f} MB)" if f.tamanho else ""), flush=True)
    pedido = urllib.request.Request(f.url, headers={"User-Agent": "gros-externos/1"})
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(pedido, timeout=60) as resp, open(parcial, "wb") as saida:
                shutil.copyfileobj(resp, saida, 1 << 20)
            break
        except OSError as erro:
            if tentativa == 2:
                parcial.unlink(missing_ok=True)
                raise Falha(f"não consegui baixar {f.url}: {erro}") from None
            time.sleep(5 * (tentativa + 1))
    veio = _soma(parcial, algo)
    if veio != esperado:
        parcial.unlink()
        raise Falha(f"{algo} NÃO confere para {f.url}\n  esperado {esperado}\n  veio     {veio}\n"
                    "  O fornecedor trocou o arquivo? Não atualize a receita sem conferir de novo na fonte oficial.")
    if f.md5 and _soma(parcial, "md5") != f.md5:
        parcial.unlink()
        raise Falha(f"md5 publicado pelo fornecedor NÃO confere para {f.url}")
    if f.sha512 and _soma(parcial, "sha512") != f.sha512:
        parcial.unlink()
        raise Falha(f"sha512 da conferência independente NÃO confere para {f.url}")
    if f.tamanho and parcial.stat().st_size != f.tamanho:
        print(f"  aviso: a receita diz {f.tamanho} bytes e vieram {parcial.stat().st_size}; acerte o campo 'tamanho'")
    parcial.replace(alvo)
    return alvo


# ---------------------------------------------------------------- extração (arquivos não confiáveis)

def _caminho_seguro(nome: str) -> PurePosixPath:
    p = PurePosixPath(nome.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts:
        raise Falha(f"arquivo com caminho perigoso, recusado: {nome!r}")
    return p


def extrair(arquivo: Path, para: Path, modo: str = "auto") -> None:
    if modo == "auto":
        modo = "zip" if zipfile.is_zipfile(arquivo) else "tar"
    para.mkdir(parents=True, exist_ok=True)
    if modo == "zip":
        with zipfile.ZipFile(arquivo) as z:
            for info in z.infolist():
                rel = _caminho_seguro(info.filename)
                destino = para.joinpath(*rel.parts)
                modo_unix = info.external_attr >> 16
                if info.is_dir():
                    destino.mkdir(parents=True, exist_ok=True)
                    continue
                destino.parent.mkdir(parents=True, exist_ok=True)
                if stat.S_ISLNK(modo_unix):
                    alvo = z.read(info).decode()
                    if alvo.startswith("/") or ".." in PurePosixPath(alvo).parts:
                        raise Falha(f"link perigoso no zip, recusado: {info.filename} -> {alvo}")
                    os.symlink(alvo, destino)
                    continue
                with z.open(info) as origem, open(destino, "wb") as saida:
                    shutil.copyfileobj(origem, saida, 1 << 20)
                os.chmod(destino, 0o755 if modo_unix & 0o111 else 0o644)
    elif modo == "tar":
        def filtro(m: tarfile.TarInfo, destino: str) -> tarfile.TarInfo | None:
            try:
                return tarfile.data_filter(m, destino)  # tira setuid, recusa device, link para fora...
            except (tarfile.AbsoluteLinkError, tarfile.LinkOutsideDestinationError):
                print(f"  ignorado (link para fora do pacote): {m.name} -> {m.linkname}", flush=True)
                return None                           # link para fora não entra (ex.: doc do QCAD -> /usr/...)
        with tarfile.open(arquivo) as t:
            for m in t.getmembers():
                _caminho_seguro(m.name)
            t.extractall(para, filter=filtro)
    else:
        raise Falha(f"modo de extração desconhecido: {modo}")


# ---------------------------------------------------------------- montagem do .deb

def _distro() -> configparser.SectionProxy:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(DISTRO, encoding="utf-8")
    return cp["distro"]


def _epoca(r: Receita) -> int:
    if os.environ.get("SOURCE_DATE_EPOCH"):
        return int(os.environ["SOURCE_DATE_EPOCH"])
    if INSTALADO:
        return int((r.pasta / "receita.ini").stat().st_mtime)      # sem git: a data que o gros-externos gravou
    try:
        s = subprocess.run(["git", "-C", str(RAIZ), "log", "-1", "--format=%ct", "--", str(r.pasta)],
                           capture_output=True, text=True, timeout=20).stdout.strip()
        if s:
            return int(s)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return int(time.time())


def _paragrafos(texto: str) -> str:
    """Descrição longa no formato do control (espaço na frente, ' .' entre parágrafos)."""
    blocos = [b for b in texto.split("\n\n") if b.strip()]
    return "\n .\n".join(textwrap.fill(" ".join(b.split()), width=78, initial_indent=" ", subsequent_indent=" ")
                         for b in blocos)


def _texto_licenca(r: Receita, base: Path) -> str:
    comum = COMUNS.get(r.licenca.replace("-only", "").replace("-or-later", "").replace("+", ""))
    if comum:                                       # o lintian pede a referência, não o texto inteiro
        return f" O texto completo está em /usr/share/common-licenses/{comum}."
    if r.licenca_arquivo:
        if r.licenca_arquivo.startswith("@"):
            f = next((x for x in r.fontes if x.chave == "fonte." + r.licenca_arquivo[1:]), None)
            if f is None:
                raise Falha(f"{r.pacote}: licenca_arquivo cita fonte inexistente {r.licenca_arquivo}")
            caminho = CACHE / f.arquivo
        else:
            caminho = base.joinpath(*_caminho_seguro(r.licenca_arquivo).parts)
        texto = caminho.read_text(encoding="utf-8", errors="replace")
        linhas = [(" " + l.rstrip()) if l.strip() else " ." for l in texto.strip("\n").splitlines()]
        return "\n".join(linhas)
    raise Falha(f"{r.pacote}: licença {r.licenca} não está em /usr/share/common-licenses; "
                "aponte o texto com licenca_arquivo")


def _copyright(r: Receita, base: Path) -> str:
    if r.tipo == "compilar":
        origem = "Comment: Compilado pelo GROS a partir do código-fonte oficial, sem mudanças (ADR 0016).\n"
    elif r.tipo == "npm":
        origem = ("Comment: Pacotes oficiais do registro do npm, sem mudanças (ADR 0047). A licença de cada um está na\n"
                  " pasta dele; a lista (- quer dizer que o autor não declarou no registro):\n")
        for caminho, p in pacotes_npm(r.pasta):
            origem += f"  {caminho.removeprefix('node_modules/')} {p['version']}: {p.get('license', '-')}\n"
    else:
        origem = "Comment: Binário oficial do fornecedor, reempacotado pelo GROS sem recompilar (ADR 0016).\n"
    for f in r.fontes if r.tipo != "npm" else ():
        if f.destino != "-" or f.chave == "fonte" or r.tipo == "compilar":
            origem += f" Arquivo original: {f.url}\n sha256: {f.sha256}\n Conferido contra: {f.conferencia}\n"
    if r.licenca_nota:
        origem += "\n".join(textwrap.wrap(r.licenca_nota, 78, initial_indent=" ", subsequent_indent=" ")) + "\n"
    return (
        "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n"
        f"Upstream-Name: {r.pacote}\n"
        f"Source: {r.fonte_codigo or r.site}\n"
        + origem +
        "\n"
        "Files: *\n"
        f"Copyright: {r.copyright}\n"
        f"License: {r.licenca}\n"
        f"{_texto_licenca(r, base)}\n"
    )


def _changelog(r: Receita, mantenedor: str, epoca: int) -> bytes:
    data = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(epoca))
    texto = (f"{r.pacote} ({r.versao_deb}) resolute; urgency=medium\n\n"
             + (f"  * Compilado pelo GROS a partir do código-fonte oficial {r.versao}\n" if r.tipo == "compilar" else
                f"  * Montado pelo GROS com {len(r.fontes)} pacotes oficiais do npm\n" if r.tipo == "npm" else
                f"  * Reempacotado pelo GROS a partir do binário oficial {r.versao}\n") +
             f"    ({r.site if r.tipo == 'npm' else r.fontes[0].url}).\n\n"
             f" -- {mantenedor}  {data}\n")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0, filename="") as g:
        g.write(texto.encode())
    return buf.getvalue()


def _tamanho_instalado(pkg: Path) -> int:
    total = 0
    for p in pkg.rglob("*"):
        if p.is_relative_to(pkg / "DEBIAN"):
            continue
        total += -(-p.lstat().st_size // 1024) if p.is_file() and not p.is_symlink() else 1
    return total


BIBLIOTECA = re.compile(r"\.(so(\.[0-9]+)*|node)$")


def _executavel(p: Path) -> bool:
    """Bit de execução só para o que executa: ELF que não é biblioteca, ou script com #!."""
    if BIBLIOTECA.search(p.name):
        return False
    try:
        with open(p, "rb") as f:
            inicio = f.read(4)
    except OSError:
        return False
    return inicio == b"\x7fELF" or inicio.startswith(b"#!")


def _normalizar(pkg: Path) -> None:
    for p in pkg.rglob("*"):
        if p.is_symlink():
            continue
        if p.is_dir():
            os.chmod(p, 0o755)
        else:                                       # sem setuid/setgid, sem escrita de grupo
            os.chmod(p, 0o755 if (p.lstat().st_mode & 0o111) and _executavel(p) else 0o644)
    os.chmod(pkg, 0o755)


def _excluido(rel: str, padroes: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(rel, p) or fnmatch.fnmatchcase(rel, p.rstrip("/") + "/*") for p in padroes)


def _instalado(pacote: str) -> bool:
    r = subprocess.run(["dpkg-query", "-W", "-f=${Status}", pacote], capture_output=True, text=True)
    return r.stdout == "install ok installed"


def _flags_de_compilacao() -> dict[str, str]:
    """Flags do Ubuntu (dpkg-buildflags: proteções), sem -g e SEMPRE x86-64 básico: o note B não tem AVX2.
    Sem LTO: a ligação com LTO das bibliotecas grandes (QCAD) não cabe nos 8 GB da forja."""
    env = {}
    for var in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS"):
        r = subprocess.run(["dpkg-buildflags", "--get", var], capture_output=True, text=True)
        partes = [p for p in r.stdout.split() if p != "-g" and not p.startswith(("-march", "-mtune", "-flto"))
                  and p not in ("-ffat-lto-objects", "-fno-fat-lto-objects")]
        if var in ("CFLAGS", "CXXFLAGS"):
            partes += ["-march=x86-64", "-mtune=generic"]
        env[var] = " ".join(partes)
    return env


def _compilar(r: Receita, trab: Path) -> Path:
    """tipo = compilar: extrai todas as fontes em trab/fontes e roda externos/<pacote>/construir.sh,
    que instala em $DESTINO. Só roda no chroot de compilação (tools/compilar-externos.sh)."""
    if os.environ.get("GROS_COMPILAR") != "1":
        raise PrecisaCompilar(f"{r.pacote}: é compilado do código-fonte; rode 'sudo make compilar-externos'")
    faltam = [p for p in r.compilar_depende if not _instalado(p)]
    if faltam:
        raise Falha(f"{r.pacote}: para compilar faltam {' '.join(faltam)}")
    fontes, inst = trab / "fontes", trab / "instalado"
    for f in r.fontes:
        if f.extrair != "nenhum":
            extrair(CACHE / f.arquivo, fontes, f.extrair)
    inst.mkdir(parents=True)
    env = dict(os.environ, FONTES=str(fontes), DESTINO=str(inst), VERSAO=r.versao, LC_ALL="C.UTF-8",
               JOBS=os.environ.get("GROS_JOBS", str(max(1, (os.cpu_count() or 2) // 2))), **_flags_de_compilacao())
    print(f"   compilando ({env['JOBS']} tarefas; CXXFLAGS={env['CXXFLAGS']})", flush=True)
    subprocess.run(["bash", str(r.pasta / "construir.sh")], cwd=fontes, env=env, check=True)
    for p in inst.rglob("*"):                         # como o dh_strip: sem símbolos de depuração
        if p.is_file() and not p.is_symlink() and _elf(p):
            subprocess.run(["strip", "--strip-unneeded", "--remove-section=.comment", "--remove-section=.note",
                            str(p)], check=True)
    return inst


def _montar_npm(r: Receita, base: Path) -> Path:
    """O node_modules que o `npm ci --ignore-scripts` faria, só abrindo os arquivos: nada do que foi baixado roda."""
    novo = base.with_name("novo")
    for f in r.fontes:
        extrair(CACHE / f.arquivo, novo, "tar")
        dentro = list(novo.iterdir())
        if len(dentro) != 1 or not dentro[0].is_dir():
            raise Falha(f"{f.url}: devia ter uma pasta só, tem {len(dentro)} itens")
        alvo = base.joinpath(*_caminho_seguro(f.chave).parts)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        dentro[0].rename(alvo)
        novo.rmdir()
    for _, para in r.links:                           # é o npm que põe o bit de execução nos comandos
        comando = base.joinpath(*PurePosixPath(para).parts)
        if comando.is_file():
            comando.chmod(0o755)
    return base


def _shlibs(base: Path) -> list[str]:
    """Pacotes do sistema que dão as bibliotecas que os ELF de `base` pedem (as de dentro do pacote não contam)."""
    proprias = {p.name for p in base.rglob("*.so*")}
    pedidas = set()
    for p in base.rglob("*"):
        if p.is_file() and not p.is_symlink() and _elf(p):
            out = subprocess.run(["readelf", "-d", str(p)], capture_output=True, text=True).stdout
            pedidas.update(re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", out))
    mapa = {}
    for l in subprocess.run(["ldconfig", "-p"], capture_output=True, text=True).stdout.splitlines():
        m = re.match(r"\s*(\S+) \(libc6,x86-64[^)]*\) => (\S+)", l)
        if m:
            mapa.setdefault(m.group(1), m.group(2))
    pacotes, sem_dono = set(), []
    for so in sorted(pedidas - proprias):
        caminho = mapa.get(so)
        dono = subprocess.run(["dpkg", "-S", os.path.realpath(caminho)], capture_output=True, text=True) if caminho else None
        if not dono or dono.returncode != 0:
            sem_dono.append(so)
            continue
        pacotes.add(dono.stdout.split(":", 1)[0].strip())
    if sem_dono:
        raise Falha(f"bibliotecas sem pacote dono no sistema de compilação: {', '.join(sem_dono)}")
    return sorted(pacotes)


def montar_reempacotado(r: Receita, saida: Path | None = None) -> Path:
    saida = saida or SAIDA
    if r.tipo == "npm":
        print(f"  {len(r.fontes)} pacotes do npm", flush=True)
        with ThreadPoolExecutor(8) as fila:
            list(fila.map(lambda f: baixar_fonte(f, silencioso=True), r.fontes))
    else:
        for f in r.fontes:
            baixar_fonte(f)
    trab = TRAB / r.pacote
    if trab.exists():
        shutil.rmtree(trab)
    ext, pkg = trab / "extraido", trab / "pkg"
    principal = r.fontes[0]
    if r.tipo == "compilar":
        base = _compilar(r, trab)
    elif r.tipo == "npm":
        base = _montar_npm(r, ext)
    else:
        if principal.extrair == "nenhum":             # arquivo único (um .jar, um binário)
            ext.mkdir(parents=True)
            shutil.copy2(CACHE / principal.arquivo, ext / PurePosixPath(principal.url.split("?", 1)[0]).name)
        else:
            extrair(CACHE / principal.arquivo, ext, principal.extrair)
        base = ext.joinpath(*PurePosixPath(principal.raiz).parts) if principal.raiz else ext
    if not base.is_dir():
        raise Falha(f"{r.pacote}: a pasta '{principal.raiz}' não existe dentro do arquivo")
    depende = r.depende
    if "${shlibs}" in depende:
        depende = depende.replace("${shlibs}", ", ".join(_shlibs(base)))

    destino = pkg.joinpath(*PurePosixPath(r.destino).parts[1:])
    destino.parent.mkdir(parents=True)

    def ignorar(pasta, nomes):
        relpasta = Path(pasta).relative_to(base).as_posix()
        return {n for n in nomes if _excluido(n if relpasta == "." else f"{relpasta}/{n}", r.excluir)}
    shutil.copytree(base, destino, symlinks=True, ignore=ignorar)

    for para, de in r.instalar:                       # arquivos do pacote original em /usr/share
        alvo = pkg.joinpath(*PurePosixPath(para).parts[1:])
        alvo.parent.mkdir(parents=True, exist_ok=True)
        if "!" in de:                                 # arquivo de dentro de um .jar/.zip: app.jar!caminho/x.png
            arq, membro = de.split("!", 1)
            with zipfile.ZipFile(base.joinpath(*_caminho_seguro(arq).parts)) as z:
                alvo.write_bytes(z.read(membro))
        else:
            shutil.copy2(base.joinpath(*_caminho_seguro(de).parts), alvo)
    for f in r.fontes[1:]:                            # fontes extras (ícone, licença...)
        if f.destino and f.destino != "-":
            alvo = pkg.joinpath(*PurePosixPath(f.destino).parts[1:])
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(CACHE / f.arquivo, alvo)
    if (r.pasta / "raiz").is_dir():                   # .desktop, MIME, AppArmor, scripts nossos
        shutil.copytree(r.pasta / "raiz", pkg, symlinks=True, dirs_exist_ok=True)
    for de, para in r.links:
        link = pkg.joinpath(*PurePosixPath(de).parts[1:])
        link.parent.mkdir(parents=True, exist_ok=True)
        alvo_abs = PurePosixPath(r.destino) / para
        if not (pkg.joinpath(*alvo_abs.parts[1:])).exists():
            raise Falha(f"{r.pacote}: link {de} aponta para {alvo_abs}, que não existe no pacote")
        # política Debian 10.5: link entre pastas de primeiro nível (/usr -> /opt) é absoluto
        mesmo_topo = PurePosixPath(de).parts[1] == alvo_abs.parts[1]
        os.symlink(os.path.relpath(str(alvo_abs), str(PurePosixPath(de).parent)) if mesmo_topo else str(alvo_abs), link)

    d = _distro()
    epoca = _epoca(r)
    doc = pkg / "usr" / "share" / "doc" / r.pacote
    doc.mkdir(parents=True, exist_ok=True)
    (doc / "copyright").write_text(_copyright(r, base), encoding="utf-8")
    (doc / "changelog.Debian.gz").write_bytes(_changelog(r, d["mantenedor"], epoca))
    if (r.pasta / "lintian-overrides").is_file():
        lo = pkg / "usr" / "share" / "lintian" / "overrides" / r.pacote
        lo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(r.pasta / "lintian-overrides", lo)

    _normalizar(pkg)
    ctl = pkg / "DEBIAN"
    ctl.mkdir()
    campos = [f"Package: {r.pacote}", f"Version: {r.versao_deb}", f"Architecture: {r.arquitetura}",
              f"Maintainer: {d['mantenedor']}", f"Installed-Size: {_tamanho_instalado(pkg)}"]
    for nome, valor in (("Depends", depende), ("Recommends", r.recomenda), ("Suggests", r.sugere)):
        if valor:
            campos.append(f"{nome}: {valor}")
    campos += [f"Section: {r.secao}", "Priority: optional", f"Homepage: {r.site}",
               f"Description: {r.resumo}"]
    if r.tipo == "compilar":
        longa = (f"{r.descricao}\n\nCompilado pelo GROS a partir do código-fonte oficial (versão {r.versao}, "
                 f"sha256 conferido), {'para x86-64 básico, ' if r.arquitetura == 'amd64' else ''}em {r.destino}. Licença: {r.licenca}.")
    elif r.tipo == "npm":
        longa = (f"{r.descricao}\n\nPacotes oficiais do registro do npm nas versões e somas do package-lock.json do GROS, "
                 f"em {r.destino}. Licença: {r.licenca}; a de cada dependência está na pasta dela.")
    else:
        longa = (f"{r.descricao}\n\nBinário oficial do fornecedor (versão {r.versao}, sha256 conferido), "
                 f"reempacotado pelo GROS em {r.destino}. Licença: {r.licenca}.")
    (ctl / "control").write_text("\n".join(campos) + "\n" + _paragrafos(longa) + "\n", encoding="utf-8")
    conff = sorted("/" + p.relative_to(pkg).as_posix() for p in (pkg / "etc").rglob("*")
                   if p.is_file()) if (pkg / "etc").is_dir() else []
    if conff:
        (ctl / "conffiles").write_text("\n".join(conff) + "\n", encoding="utf-8")
    for s in ("preinst", "postinst", "prerm", "postrm"):
        if (r.pasta / s).is_file():
            shutil.copy2(r.pasta / s, ctl / s)
            os.chmod(ctl / s, 0o755)
    linhas = []
    for p in sorted(pkg.rglob("*")):
        if p.is_file() and not p.is_symlink() and not p.is_relative_to(ctl):
            linhas.append(f"{_soma(p, 'md5')}  {p.relative_to(pkg).as_posix()}")
    (ctl / "md5sums").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    for p in ctl.iterdir():
        if p.name not in ("preinst", "postinst", "prerm", "postrm"):
            os.chmod(p, 0o644)

    # Data fixa em TUDO, links inclusive. O dpkg-deb só limita o que for mais NOVO que o SOURCE_DATE_EPOCH, e
    # o que vem de externos/<pacote>/raiz/ entra com a data do checkout: clones diferentes davam .deb diferentes.
    for p in [pkg, *pkg.rglob("*")]:
        os.utime(p, (epoca, epoca), follow_symlinks=False)
    saida.mkdir(parents=True, exist_ok=True)
    deb = saida / r.arquivo_deb
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoca))
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "-z6", "--build", str(pkg), str(deb)],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    shutil.rmtree(trab)
    return deb


def _campo_deb(deb: Path, campo: str) -> str:
    return subprocess.run(["dpkg-deb", "-f", str(deb), campo], capture_output=True, text=True,
                          check=True).stdout.strip()


def montar_deb_fornecedor(r: Receita, saida: Path | None = None) -> Path:
    saida = saida or SAIDA
    arquivo = baixar_fonte(r.fontes[0])
    for campo, esperado in (("Package", r.pacote), ("Version", r.versao), ("Architecture", r.arquitetura)):
        veio = _campo_deb(arquivo, campo)
        if veio != esperado:
            raise Falha(f"{r.pacote}: o .deb do fornecedor diz {campo}={veio!r}, a receita diz {esperado!r}")
    saida.mkdir(parents=True, exist_ok=True)
    deb = saida / r.arquivo_deb
    shutil.copy2(arquivo, deb)                        # sem modificação: é o .deb do fornecedor
    return deb


def montar(r: Receita, saida: Path | None = None) -> Path:
    saida = saida or SAIDA
    erros = problemas(r)
    if erros:
        raise Falha(f"{r.pacote}: receita com problema:\n  " + "\n  ".join(erros))
    if r.tipo == "compilar" and os.environ.get("GROS_COMPILAR") != "1":
        pronto = saida / r.arquivo_deb                # já compilado nesta versão: fica
        if pronto.exists():
            return pronto
        raise PrecisaCompilar(f"{r.pacote}: é compilado do código-fonte; rode 'sudo make compilar-externos'")
    for velho in saida.glob(f"{r.pacote}_*.deb"):     # versão anterior sai, para o repositório não ter duas
        velho.unlink()
    return montar_deb_fornecedor(r, saida) if r.tipo == "deb" else montar_reempacotado(r, saida)


def guardar(rs: list[Receita]) -> list[Path]:
    """Põe em ARTEFATOS o .deb da versão da receita que estiver em SAIDA, no lugar da versão anterior do pacote."""
    guardados = []
    for r in rs:
        deb, alvo = SAIDA / r.arquivo_deb, ARTEFATOS / r.arquivo_deb
        if not deb.exists():
            continue
        if not (alvo.exists() and alvo.samefile(deb)):        # o montar-iso.sh liga (cp -l) os dois
            novo = ARTEFATOS / f".{r.arquivo_deb}.novo"
            shutil.copyfile(deb, novo)
            novo.replace(alvo)
        for velho in ARTEFATOS.glob(f"{r.pacote}_*.deb"):
            if velho != alvo:
                velho.unlink()
        guardados.append(alvo)
    return guardados


def manifesto(rs: list[Receita], saida: Path | None = None) -> Path:
    saida = saida or SAIDA
    linhas = ["# pacote\tversão\ttipo\tlicença\tsha256 do original\turl"]
    for r in rs:
        de_onde = ((f"sha512 de cada um dos {len(r.fontes)} no package-lock.json", REGISTRO_NPM) if r.tipo == "npm"
                   else (r.fontes[0].sha256, r.fontes[0].url))
        linhas.append("\t".join((r.pacote, r.versao_deb, r.tipo, r.licenca, *de_onde)))
    m = saida / "MANIFESTO.tsv"
    m.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return m


# ---------------------------------------------------------------- metapacotes e ISO

def externos_do_catalogo() -> dict[str, list[str]]:
    """{pacote externo: [metapacotes que o pedem]} a partir do campo 'externo' do metapacotes.ini."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    pedidos: dict[str, list[str]] = {}
    for sec in cp.sections():
        for n in cp[sec].get("externo", "").split():
            pedidos.setdefault(n, []).append(sec)
    return pedidos


def faltando(edicao: str, dist: Path = RAIZ / "dist") -> list[str]:
    """Externos que os metapacotes MONTADOS da edição pedem e que não estão em dist/extras na versão e revisão da receita.
    O pedido é Recommends (ADR 0024), que o apt pula calado quando não há candidato: é esta conferência que segura a ISO
    Full. Os de outra revisão vão explicados no stderr (o stdout do comando é só a lista de nomes)."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages" / "metapacotes.ini", encoding="utf-8")
    metas = set(cp[f"gros-{edicao}"].get("metas", "").split()) if f"gros-{edicao}" in cp else set()
    pedidos = externos_do_catalogo()
    falta = []
    for nome, secoes in sorted(pedidos.items()):
        for sec in secoes:
            if sec not in metas:
                continue
            debs = sorted(dist.glob(f"{sec}_*.deb"))
            if not debs:
                continue
            dep = re.split(r"[,|]", _campo_deb(debs[-1], "Depends") + "," + _campo_deb(debs[-1], "Recommends"))
            if nome not in (x.strip().split(" ")[0] for x in dep):
                continue
            pedido = receitas([nome])[0].arquivo_deb
            if not (dist / "extras" / pedido).is_file():
                falta.append(nome)
                velhos = sorted(p.name for p in (dist / "extras").glob(f"{nome}_*.deb"))
                if velhos:
                    print(f"{nome}: a receita pede {pedido}, e em dist/extras está {', '.join(velhos)}", file=sys.stderr)
            break
    return falta


# ---------------------------------------------------------------- sistema instalado (gros install; ADR 0024)

def _versao_instalada(pacote: str) -> str:
    r = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", pacote], capture_output=True, text=True)
    return r.stdout.split(" ", 1)[1] if r.returncode == 0 and r.stdout.startswith("installed ") else ""


def estado(r: Receita) -> tuple[str, str]:
    """(versão instalada, "ok" | "antigo" | "falta"). Versão mais nova que a da receita também é ok."""
    tem = _versao_instalada(r.pacote)
    if not tem:
        return "", "falta"
    velho = subprocess.run(["dpkg", "--compare-versions", tem, "lt", r.versao_deb]).returncode == 0
    return tem, "antigo" if velho else "ok"


def _cabe(r: Receita) -> None:
    """Zip e tar são extraídos, copiados e empacotados antes de instalar: no Arduino IDE (205 MB) isso passa de 2 GB."""
    precisa = sum(f.tamanho for f in r.fontes) * (4 if r.tipo == "deb" else 12)
    livre = shutil.disk_usage(TRAB.parent).free
    if livre < precisa:
        raise Falha(f"{r.pacote}: precisa de uns {precisa / 1e9:.1f} GB livres para montar e há {livre / 1e9:.1f} GB")


def instalar(rs: list[Receita]) -> int:
    """Uma receita que falha não impede as outras. O download só é apagado depois de instalar: repetir não baixa de novo."""
    os.umask(0o022)                                   # o apt lê o .deb com outro usuário
    TRAB.mkdir(parents=True, exist_ok=True)
    falhas = 0
    for r in rs:
        try:
            if estado(r)[1] == "ok":
                print(f">> {r.pacote}: já instalado")
                continue
            print(f">> {r.pacote} {r.versao_deb} ({r.site})", flush=True)
            _cabe(r)
            deb = montar(r)
            env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
            if subprocess.run(["apt-get", "-o", "DPkg::Lock::Timeout=300", "-o", "APT::Keep-Downloaded-Packages=false",
                               "install", "-y", str(deb)], env=env).returncode != 0:
                raise Falha(f"{r.pacote}: o apt não conseguiu instalar (mensagem acima)")
            # veio por causa do metapacote que o recomenda: sai com ele no `apt autoremove`
            subprocess.run(["apt-mark", "auto", r.pacote], stdout=subprocess.DEVNULL)
            deb.unlink()
            for f in r.fontes:
                (CACHE / f.arquivo).unlink(missing_ok=True)
        except (Falha, OSError, subprocess.CalledProcessError, KeyError, ValueError, tarfile.TarError, zipfile.BadZipFile) as e:
            print(f"externos: {e}", file=sys.stderr, flush=True)
            shutil.rmtree(TRAB / r.pacote, ignore_errors=True)
            falhas += 1
    return falhas


# ---------------------------------------------------------------- testes dentro do chroot

def _elf(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def _cpu_tem_avx2() -> bool:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            return any(l.startswith("flags") and " avx2" in l for l in f)
    except OSError:
        return True                                   # sem como saber: trata como se tivesse


def precisa(rs: list[Receita]) -> list[str]:
    """Pacotes que o sistema de teste precisa além dos externos (ferramentas de teste + [teste] precisa)."""
    extra = {"desktop-file-utils", "binutils"}
    for r in rs:
        extra.update(r.teste.get("precisa", "").split())
        if any(k.startswith("abre") for k in r.teste):
            extra.update(("xvfb", "xauth", "imagemagick"))
        if any(k.startswith("funciona_apparmor") for k in r.teste):
            extra.add("apparmor")
    if any(k.startswith("sem_avx2") for r in rs for k in r.teste) and _cpu_tem_avx2():
        extra.add("qemu-user")
    return sorted(extra)


# Programa gráfico numa tela virtual: passa se desenhou a janela (a captura tem mais de 16 cores) em até ESPERA
# segundos E segue vivo 10 s depois disso, com 20 s no mínimo. Janela aberta mas ainda vazia (fundo + um cinza)
# não conta: com a forja carregada o ProjectLibre passou assim, sem provar que abriu. Roda num grupo de processos próprio, que é
# derrubado inteiro no fim (Electron e Java deixam filhos), junto com quem saiu do grupo (setsid), achado
# pela marca GROS_ABRE no ambiente: vivo, ele seguiria gravando no HOME de teste que vai ser apagado.
ABRIR = r"""
GROS_ABRE="$TMPDIR" setsid "$@" > "$TMPDIR/abre.log" 2>&1 &
p=$!
fim() {
    kill -TERM -"$p" 2>/dev/null; sleep 2; kill -KILL -"$p" 2>/dev/null
    for d in /proc/[0-9]*; do
        if grep -qzxF "GROS_ABRE=$TMPDIR" "$d/environ" 2>/dev/null; then kill -KILL "${d#/proc/}" 2>/dev/null; fi
    done
}
t=0; desenhou=""
while [ "$t" -lt "${ESPERA:-120}" ]; do
    sleep 5; t=$((t + 5))
    if ! kill -0 "$p" 2>/dev/null; then
        wait "$p"; echo "saiu com código $? depois de ${t}s"; tail -20 "$TMPDIR/abre.log"; fim; exit 1
    fi
    import -window root "$TMPDIR/tela.png" 2>/dev/null || continue
    cores=$(identify -format '%k' "$TMPDIR/tela.png" 2>/dev/null || echo 0)
    if [ "${cores:-0}" -gt 16 ]; then
        [ -n "$desenhou" ] || desenhou=$t
        if [ "$t" -ge 20 ] && [ "$t" -ge $((desenhou + 10)) ]; then
            [ -z "$CAPTURA" ] || cp "$TMPDIR/tela.png" "$CAPTURA"
            echo "desenhou a janela em ${desenhou}s e continua aberto aos ${t}s"; fim; exit 0
        fi
    fi
done
echo "continua rodando, mas a janela segue vazia depois de ${t}s (${cores:-0} cores na tela)"; tail -20 "$TMPDIR/abre.log"; fim; exit 1
"""


def _tmp_de_teste() -> tempfile.TemporaryDirectory:
    """HOME descartável de um teste. O programa testado pode ainda estar gravando ali na hora de apagar (o
    RStudio fez isso: "Directory not empty" derrubou a fumaça inteira); resto de lixo não reprova programa."""
    return tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def _rodar(argv: list[str], timeout: int, **kw) -> subprocess.CompletedProcess:
    """Como subprocess.run com captura, mas estourar o tempo é resultado (código 124), não exceção: um
    programa travado reprova só ele, e os testes seguintes continuam."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"não terminou em {timeout} s")


def testar_instalados(rs: list[Receita], capturas: str = "") -> int:
    """Roda DENTRO do sistema de teste, com os pacotes já instalados. Cada linha: ok/FALHA."""
    falhas = 0
    avx2 = _cpu_tem_avx2()
    if not avx2:
        print("  (a CPU deste teste NÃO tem AVX2: tudo que roda aqui roda no note B)")

    def conta(ok: bool, desc: str, detalhe: str = "") -> None:
        nonlocal falhas
        print(f"  {'ok   ' if ok else 'FALHA'} {desc}" + (f"\n        {detalhe}" if detalhe and not ok else ""))
        falhas += not ok

    def sh(cmd: str, timeout: int = 300) -> subprocess.CompletedProcess:
        with _tmp_de_teste() as tmp:
            return _rodar(["sh", "-ec", cmd], timeout, cwd=tmp, env=dict(os.environ, HOME=tmp, LC_ALL="C.UTF-8"))

    for r in rs:
        print(f">> {r.pacote} {r.versao_deb}")
        st = subprocess.run(["dpkg-query", "-W", "-f=${Status} ${Version}", r.pacote], capture_output=True, text=True)
        conta(st.stdout == f"install ok installed {r.versao_deb}", "instalado na versão da receita", st.stdout)
        arquivos = subprocess.run(["dpkg", "-L", r.pacote], capture_output=True, text=True).stdout.split("\n")
        # tudo que é ELF no pacote tem as bibliotecas resolvidas
        ignorar = [p.strip() for p in r.teste.get("ldd_ignorar", "").split()]
        elfs = [Path(a) for a in arquivos if a and Path(a).is_file() and not Path(a).is_symlink() and _elf(Path(a))]
        sem = []
        for e in elfs:
            if any(fnmatch.fnmatchcase(str(e), p) for p in ignorar):
                continue
            out = subprocess.run(["ldd", str(e)], capture_output=True, text=True).stdout
            sem += [f"{e}: {l.strip()}" for l in out.splitlines() if "not found" in l]
        conta(not sem, f"bibliotecas resolvidas (ldd em {len(elfs)} binários ELF)", "\n        ".join(sem[:15]))
        for de, _ in r.links:
            conta(os.path.exists(de) and os.access(de, os.X_OK), f"{de} existe e é executável")
        for a in arquivos:
            if a.endswith(".desktop") and "/applications/" in a and os.path.isfile(a):
                v = subprocess.run(["desktop-file-validate", a], capture_output=True, text=True)
                avisos = [l for l in (v.stdout + v.stderr).splitlines() if "error" in l.lower()]
                conta(v.returncode == 0 and not avisos, f"{a} válido", " ".join(avisos))
        for chave, cmd in sorted(r.teste.items()):
            if chave in ("ldd_ignorar", "precisa", "abre_espera"):
                continue
            if chave == "versao":
                rr = sh(cmd)
                esperado = r.teste.get("versao_saida", r.versao.split("+")[0])
                conta(rr.returncode == 0 and esperado in rr.stdout + rr.stderr,
                      f"versão: `{cmd}` cita {esperado}", (rr.stdout + rr.stderr).strip()[:300])
            elif chave == "versao_saida":
                continue
            elif chave.startswith("funciona"):
                rr = sh(cmd)
                conta(rr.returncode == 0, f"funciona: `{cmd}`", (rr.stdout + rr.stderr).strip()[-400:])
            elif chave.startswith("sem_avx2"):
                # o note B (Ivy Bridge) não tem AVX2. Se a CPU do teste também não tem, roda direto;
                # se tem, roda num processador emulado Ivy Bridge (qemu-user), que recusa instrução AVX2.
                argv = shlex.split(cmd)
                argv[0] = shutil.which(argv[0]) or argv[0]
                if avx2:
                    if not shutil.which("qemu-x86_64"):
                        conta(False, f"sem AVX2: `{cmd}`", "qemu-x86_64 não instalado no sistema de teste")
                        continue
                    argv = ["qemu-x86_64", "-cpu", "IvyBridge", *argv]
                rr = _rodar(argv, 600, env=dict(os.environ, HOME="/tmp"))
                como = "qemu -cpu IvyBridge" if avx2 else "CPU sem AVX2"
                conta(rr.returncode == 0, f"roda sem AVX2 ({como}): `{cmd}`", (rr.stdout + rr.stderr).strip()[-300:])
            elif chave.startswith("abre"):
                # GUI: sobe num X virtual, desenha a janela e continua vivo depois de 20 s; captura de tela
                captura = os.path.join(capturas, f"{r.pacote}.png") if capturas else ""
                with _tmp_de_teste() as tmp:
                    rr = _rodar(["xvfb-run", "-a", "-s", "-screen 0 1280x800x24", "sh", "-c", ABRIR, "abre",
                                 *shlex.split(cmd)], 300, cwd=tmp,
                                env=dict(os.environ, HOME=tmp, TMPDIR=tmp, CAPTURA=captura, LC_ALL="C.UTF-8",
                                         ESPERA=r.teste.get("abre_espera", "120")))
                ultima = (rr.stdout + rr.stderr).strip().splitlines()
                conta(rr.returncode == 0, f"abre na tela virtual: `{cmd}` — {ultima[-1] if ultima else ''}"
                      + (f" (captura: {captura})" if captura and os.path.exists(captura) else ""),
                      (rr.stdout + rr.stderr).strip()[-500:])
            else:
                conta(False, f"chave de teste desconhecida: {chave}")
    return falhas


# ---------------------------------------------------------------- lintian

def lint(rs: list[Receita], saida: Path | None = None) -> int:
    saida = saida or SAIDA
    ignorar = RAIZ / "tests" / "lintian-ignorar.txt"
    ruins = 0
    for r in rs:
        deb = saida / r.arquivo_deb
        if not deb.exists() and r.pendente:
            print(f"  pend. {r.pacote}: {r.pendente}")
            continue
        if not deb.exists():
            print(f"  FALTA {deb} (rode '{'sudo make compilar-externos' if r.tipo == 'compilar' else 'make externos'}')")
            ruins += 1
            continue
        if r.tipo in NOSSOS:
            rr = subprocess.run(["lintian", "--fail-on", "error", "--suppress-tags-from-file", str(ignorar), str(deb)],
                                capture_output=True, text=True)
            erros = [l for l in rr.stdout.splitlines() if l.startswith("E:")]
            print(f"  {'ok   ' if rr.returncode == 0 else 'FALHA'} {deb.name}: {len(erros)} erro(s), "
                  f"{sum(l.startswith('W:') for l in rr.stdout.splitlines())} aviso(s)")
            for l in rr.stdout.splitlines():
                if l.startswith(("E:", "W:")):
                    print("        " + l)
            ruins += rr.returncode != 0
        else:
            # .deb do fornecedor: não é nosso e não é modificado; o lintian só informa (ADR 0016)
            rr = subprocess.run(["lintian", "--fail-on", "none", str(deb)], capture_output=True, text=True)
            if rr.returncode != 0:                    # --fail-on none: só dá isso se o próprio lintian morreu
                print(f"  aviso {deb.name} (do fornecedor): o lintian não terminou (código {rr.returncode}; "
                      "falta de memória?), sem relatório")
                continue
            ls = rr.stdout.splitlines()
            tags = sorted({l.split()[2] for l in ls if l.startswith("E:") and len(l.split()) > 2})
            print(f"  info  {deb.name} (do fornecedor, sem modificação): "
                  f"{sum(l.startswith('E:') for l in ls)} erro(s), {sum(l.startswith('W:') for l in ls)} aviso(s)"
                  + (f" — {', '.join(tags)}" if tags else ""))
    return ruins


# ---------------------------------------------------------------- linha de comando

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("listar")
    sub.add_parser("conferir")
    for nome in ("baixar", "montar", "guardar", "lint", "precisa", "precisa-compilar"):
        sub.add_parser(nome).add_argument("pacotes", nargs="*")
    for nome in ("estado", "instalar"):
        sub.add_parser(nome).add_argument("pacotes", nargs="+")
    p = sub.add_parser("testar-instalados")
    p.add_argument("pacotes", nargs="*")
    p.add_argument("--capturas", default="", help="pasta onde salvar as capturas de tela dos programas gráficos")
    p = sub.add_parser("faltando")
    p.add_argument("--edicao", required=True, choices=("lite", "full"))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "listar":
            for r in receitas():
                print(f"{r.pacote:20} {r.versao_deb:24} {r.tipo:12} {r.licenca}")
            return 0
        if a.cmd == "conferir":
            ruins = 0
            pedidos = externos_do_catalogo()
            rs = receitas()
            for r in rs:
                erros = problemas(r)
                if r.pacote not in pedidos and not r.pendente:
                    erros.append("nenhum metapacote pede este pacote (campo 'externo' do metapacotes.ini)")
                if r.pacote in pedidos and r.pendente:
                    erros.append("receita pendente não pode estar no catálogo (tire do campo 'externo')")
                estado = "FALHA" if erros else ("pend." if r.pendente else "ok   ")
                print(f"  {estado} {r.pacote}" + (f": {r.pendente}" if r.pendente and not erros else ""))
                for e in erros:
                    print(f"        {e}")
                ruins += bool(erros)
            for n in sorted(set(pedidos) - {r.pacote for r in rs}):
                print(f"  FALHA {n}: pedido por {', '.join(pedidos[n])}, mas não há externos/{n}/receita.ini")
                ruins += 1
            return 1 if ruins else 0
        if a.cmd == "baixar":
            for r in receitas(a.pacotes):
                for f in r.fontes:
                    print(f"  ok    {baixar_fonte(f).name}")
            return 0
        if a.cmd == "montar":
            rs = receitas(a.pacotes)
            pendentes = []
            for r in rs:
                print(f">> {r.pacote} {r.versao_deb} ({r.tipo})", flush=True)
                if r.pendente and not a.pacotes:
                    print(f"   PENDENTE (fora do catálogo): {r.pendente}", flush=True)
                    pendentes.append(r.pacote)
                    continue
                try:
                    deb = montar(r)
                except PrecisaCompilar as e:
                    if a.pacotes:                     # pediu este pacote pelo nome: é erro
                        raise
                    print(f"   PENDENTE: {e}", flush=True)
                    pendentes.append(r.pacote)
                    continue
                print(f"   montado: {deb.relative_to(RAIZ) if deb.is_relative_to(RAIZ) else deb}", flush=True)
            if not a.pacotes:
                manifesto([r for r in rs if r.pacote not in pendentes])
            if pendentes:
                print(f"AVISO: pendentes: {' '.join(pendentes)} (ver o motivo acima). O que estiver no catálogo "
                      "e faltar em dist/extras para a ISO Full no gancho repos-50-externos.", file=sys.stderr)
            return 0
        if a.cmd == "guardar":
            if not ARTEFATOS.is_dir():
                print(f"   {ARTEFATOS} não existe aqui: fica só em {SAIDA}")
                return 0
            for deb in guardar(receitas(a.pacotes)):
                print(f"   guardado: {deb}")
            return 0
        if a.cmd == "estado":
            for r in receitas(a.pacotes):
                print("\t".join((r.pacote, r.versao_deb, *estado(r))))
            return 0
        if a.cmd == "instalar":
            if not INSTALADO or os.geteuid() != 0:
                raise Falha("'instalar' é do sistema instalado, como root: use gros install ou gros apps sync")
            return 1 if instalar(receitas(a.pacotes)) else 0
        if a.cmd == "lint":
            return 1 if lint(receitas(a.pacotes)) else 0
        if a.cmd == "faltando":
            f = faltando(a.edicao)
            for n in f:
                print(n)
            return 1 if f else 0
        if a.cmd == "precisa":
            print(" ".join(precisa(do_catalogo(a.pacotes))))
            return 0
        if a.cmd == "precisa-compilar":
            rs = [r for r in receitas(a.pacotes) if r.tipo == "compilar"]
            base = {"dpkg-dev", "binutils", "file"} if rs else set()
            print(" ".join(sorted(base.union(*(r.compilar_depende for r in rs)))))
            return 0
        if a.cmd == "testar-instalados":
            if a.capturas:
                os.makedirs(a.capturas, exist_ok=True)
            n = testar_instalados(do_catalogo(a.pacotes), a.capturas)
            print(f"\nEXTERNOS: {'tudo certo' if n == 0 else f'{n} falha(s)'}")
            return 1 if n else 0
    except Falha as e:
        print(f"externos: {e}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
