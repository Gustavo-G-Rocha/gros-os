#!/usr/bin/env python3
"""Confere as associações de arquivo do GROS contra o corpus de teste (plano mestre 8.3 e 11).

    tools/checar-mime.py estatico [--relatorio X.md] [--contents C.gz ...] [--dep11 D.yml.gz ...] [--flathub A.xml.gz]
        Roda na CI/forja, sem instalar nada. Para cada arquivo do corpus: o tipo esperado existe no Ubuntu 26.04
        (foto em mime/tipos-resolute.tsv) ou no gros-ros.xml, o nome do arquivo leva a ele pelos globs, há
        aplicativo padrão no mimeapps.list, e o .desktop pertence a um pacote/Flatpak que a edição Full instala.
        Com --contents (índice Contents-amd64 do archive) confere que o pacote tem mesmo aquele .desktop; com
        --dep11/--flathub (AppStream) mostra se o aplicativo declara o tipo.

    tools/checar-mime.py sistema [--corpus DIR] [--grupo G] [--edicao lite|full] [--abrir 8] [--relatorio X.md]
        Roda DENTRO do GROS instalado: gera o corpus, e para cada arquivo pergunta ao sistema
        (xdg-mime query filetype -> xdg-mime query default -> o .desktop existe e o programa está instalado).
        Com --abrir, abre cada um e exige a janela com o nome do arquivo (mime/abrir.py, exceções em mime/abertura.ini).

    tools/checar-mime.py programas --grupo gros-eng-cad [--abrir 8] [--relatorio X.md]
        Roda DENTRO do GROS instalado, com o Plasma: abre cada programa que o metapacote põe no menu (deb, externo e
        Flatpak) e reprova o que não mostrar janela, mostrar erro ou não estiver instalado (plano 8.4).

    Com --relatorio X.md saem também X.md.json e, ao abrir, uma captura por item em X.md.capturas/.

    tools/checar-mime.py tipos --xml DIR [--xml DIR ...] --saida mime/tipos-resolute.tsv
        Refaz a foto dos tipos MIME a partir dos XMLs do shared-mime-info (forja).

Sai com 1 se houver problema. Só biblioteca padrão.
"""
from __future__ import annotations

import argparse
import configparser
import fnmatch
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
INSTALADO = Path("/usr/lib/gros/mime")
for _p in (RAIZ / "mime", INSTALADO):
    if (_p / "corpus.py").exists():
        sys.path.insert(0, str(_p))
        break
import abrir as AB  # noqa: E402
import corpus  # noqa: E402

NS = "{http://www.freedesktop.org/standards/shared-mime-info}"
NO_REPO = (RAIZ / "packages" / "gros-mime").is_dir()     # rodando do repositório ou instalado (/usr/lib/gros/mime)
SHARE = Path("/usr/share/gros/mime")
MIMEAPPS = RAIZ / "packages/gros-desktop/raiz/etc/xdg/mimeapps.list" if NO_REPO else Path("/etc/xdg/mimeapps.list")
GROS_XML = (RAIZ / "packages/gros-mime/raiz/usr/share/mime/packages/gros-ros.xml" if NO_REPO
            else Path("/usr/share/mime/packages/gros-ros.xml"))
TIPOS = RAIZ / "mime/tipos-resolute.tsv" if NO_REPO else SHARE / "tipos-resolute.tsv"
APPS = RAIZ / "mime/aplicativos.ini" if NO_REPO else SHARE / "aplicativos.ini"
# programas externos reempacotados pelo GROS (ADR 0016): XMLs de tipo e .desktop ficam em externos/<pacote>/raiz/
EXTERNOS = RAIZ / "externos"
METAPACOTES = RAIZ / "packages/metapacotes.ini" if NO_REPO else SHARE / "metapacotes.ini"
ABERTURA = RAIZ / "mime/abertura.ini" if NO_REPO else SHARE / "abertura.ini"
SISTEMA_XML = Path("/usr/share/mime/packages")          # o que os pacotes instalados definem de verdade
RE_MIME = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]*$")


# ---------------------------------------------------------------- base de tipos

@dataclass
class Tipo:
    nome: str
    origem: str
    apelidos: list[str] = field(default_factory=list)
    pais: list[str] = field(default_factory=list)
    globs: list[tuple[str, int]] = field(default_factory=list)


class Tipos:
    def __init__(self):
        self.t: dict[str, Tipo] = {}
        self.apelido: dict[str, str] = {}

    def juntar(self, tipo: Tipo):
        if tipo.nome in self.t:          # o mesmo tipo em dois XMLs: soma (é o que o update-mime-database faz)
            velho = self.t[tipo.nome]
            velho.apelidos += [a for a in tipo.apelidos if a not in velho.apelidos]
            velho.pais += [p for p in tipo.pais if p not in velho.pais]
            velho.globs += [g for g in tipo.globs if g not in velho.globs]
            if tipo.origem not in velho.origem.split("+"):
                velho.origem += "+" + tipo.origem
        else:
            self.t[tipo.nome] = tipo
        for a in tipo.apelidos:
            self.apelido[a] = tipo.nome

    def normalizar(self):
        """Um XML de aplicativo que define um tipo que é apelido de outro (ex.: application/x-gerber do KiCad)
        soma os globs no tipo canônico — é como o Qt e o GIO resolvem na hora de procurar."""
        for nome in [n for n in self.t if n in self.apelido and self.apelido[n] != n]:
            alvo = self.t.get(self.apelido[nome])
            if alvo is None:
                continue
            velho = self.t.pop(nome)
            alvo.globs += [g for g in velho.globs if g not in alvo.globs]
            alvo.pais += [p for p in velho.pais if p not in alvo.pais and p != alvo.nome]
            if velho.origem not in alvo.origem.split("+"):
                alvo.origem += "+" + velho.origem

    def canonico(self, nome: str) -> str:
        return self.apelido.get(nome, nome)

    def existe(self, nome: str) -> bool:
        return self.canonico(nome) in self.t

    def herda(self, filho: str, pai: str) -> bool:
        vistos, fila = set(), [self.canonico(filho)]
        pai = self.canonico(pai)
        while fila:
            x = fila.pop()
            if x == pai:
                return True
            if x in vistos:
                continue
            vistos.add(x)
            t = self.t.get(x)
            if t:
                fila += [self.canonico(p) for p in t.pais]
        return False

    def por_nome(self, arquivo: str) -> list[str]:
        """Tipos pelo nome do arquivo, com a regra do shared-mime-info: maior peso, depois padrão mais longo."""
        nome = os.path.basename(arquivo)
        achados = []
        for t in self.t.values():
            for padrao, peso in t.globs:
                if fnmatch.fnmatchcase(nome, padrao) or fnmatch.fnmatchcase(nome.lower(), padrao.lower()):
                    achados.append((peso, len(padrao), t.nome))
        if not achados:
            return []
        maior = max(p for p, _, _ in achados)
        achados = [a for a in achados if a[0] == maior]
        longo = max(n for _, n, _ in achados)
        return sorted({self.canonico(t) for _, n, t in achados if n == longo})


def ler_xml(caminho: Path, origem: str) -> list[Tipo]:
    tipos = []
    for mt in ET.parse(caminho).getroot().findall(NS + "mime-type"):
        tipos.append(Tipo(
            mt.get("type"), origem,
            [a.get("type") for a in mt.findall(NS + "alias")],
            [s.get("type") for s in mt.findall(NS + "sub-class-of")],
            [(g.get("pattern"), int(g.get("weight", "50"))) for g in mt.findall(NS + "glob")]))
    return tipos


def ler_tsv(caminho: Path) -> Tipos:
    base = Tipos()
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if not linha or linha.startswith("#"):
            continue
        nome, origem, apelidos, pais, globs = (linha.split("\t") + [""] * 5)[:5]
        base.juntar(Tipo(nome, origem, apelidos.split() if apelidos else [], pais.split() if pais else [],
                         [(g.rsplit(":", 1)[0], int(g.rsplit(":", 1)[1])) for g in globs.split()] if globs else []))
    return base


def gravar_tsv(base: Tipos, saida: Path):
    linhas = ["# Foto dos tipos MIME do Ubuntu 26.04 (shared-mime-info + XMLs dos aplicativos da Full).",
              "# Gerada por: tools/checar-mime.py tipos. Não edite à mão.",
              "# tipo\torigem\tapelidos\tpais\tglobs(padrão:peso)"]
    for nome in sorted(base.t):
        t = base.t[nome]
        globs = " ".join(f"{p}:{w}" for p, w in t.globs if " " not in p and "\t" not in p)
        linhas.append("\t".join([nome, t.origem, " ".join(t.apelidos), " ".join(t.pais), globs]))
    saida.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def carregar_tipos(tsv: Path = TIPOS, gros_xml: Path = GROS_XML, sistema: bool = False) -> Tipos:
    base = ler_tsv(tsv) if tsv.exists() else Tipos()
    xmls = [(x, "gros-mime") for x in sorted(gros_xml.parent.glob("gros-*.xml"))] if gros_xml.parent.exists() else []
    if NO_REPO:      # externos da Full (ADR 0016): .ino, .dig, .mpp/.pod — direto do repositório, sem baixar nada
        xmls += [(x, "externo:" + x.parts[-7]) for x in sorted(EXTERNOS.glob("*/raiz/usr/share/mime/packages/*.xml"))]
    if sistema and SISTEMA_XML.is_dir():
        # no sistema instalado vale o que os pacotes de fato definem (ex.: o RStudio, .deb do fornecedor,
        # define text/x-r-source, filho de text/plain): subtipo de aplicativo não vira "tipo errado"
        xmls += [(x, x.stem) for x in sorted(SISTEMA_XML.glob("*.xml"))]
    for xml, origem in xmls:
        for t in ler_xml(xml, origem):
            base.juntar(t)
    base.normalizar()
    return base


def externos_full() -> set[str]:
    """Programas externos (ADR 0016) que a edição Full pede: o campo `externo` dos metapacotes dela."""
    return conjunto("full")[3]


# ---------------------------------------------------------------- mimeapps.list e catálogo

def ler_mimeapps(caminho: Path = MIMEAPPS) -> tuple[dict[str, dict[str, list[str]]], list[str]]:
    secoes: dict[str, dict[str, list[str]]] = {}
    problemas, atual = [], None
    for n, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        if linha.startswith("["):
            atual = linha.strip("[]")
            secoes.setdefault(atual, {})
            continue
        if "=" not in linha or atual is None:
            problemas.append(f"mimeapps.list:{n}: linha inválida: {linha}")
            continue
        chave, valor = (x.strip() for x in linha.split("=", 1))
        if chave in secoes[atual]:
            problemas.append(f"mimeapps.list:{n}: {chave} repetido em [{atual}]")
        if not RE_MIME.match(chave):
            problemas.append(f"mimeapps.list:{n}: tipo malformado: {chave}")
        apps = [a for a in valor.split(";") if a]
        for a in apps:
            if not a.endswith(".desktop"):
                problemas.append(f"mimeapps.list:{n}: {a} não termina em .desktop")
        secoes[atual][chave] = apps
    return secoes, problemas


def ler_aplicativos(caminho: Path = APPS) -> dict[str, tuple[str, str]]:
    """desktop-id -> (canal, pacote|id-flatpak)."""
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cp.optionxform = str
    cp.read(caminho, encoding="utf-8")
    saida = {}
    for canal in cp.sections():
        for desktop, dono in cp[canal].items():
            saida[desktop] = (canal, dono.split("#")[0].strip())
    return saida


def conjunto_full() -> tuple[set[str], set[str], set[str]]:
    """(pacotes deb, IDs Flatpak, pacotes gros-* reais) que a edição Full pede, sem expandir dependências do apt."""
    return conjunto("full")[:3]


def ler_metapacotes() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(METAPACOTES, encoding="utf-8")
    return cp


def dependencias_do_gros(nome: str) -> str | None:
    """Depends e Recommends de um pacote gros-* que não é metapacote: do repositório ou, no sistema instalado, do dpkg."""
    if NO_REPO:
        control = RAIZ / "packages" / nome / "control"
        if not control.exists():
            return None
        texto = control.read_text(encoding="utf-8")
        campos = [re.search(rf"^{c}:(.*?)(?=^\S|\Z)", texto, re.S | re.M) for c in ("Depends", "Recommends")]
        return ",".join(m.group(1).replace("\n", " ") for m in campos if m)
    r = subprocess.run(["dpkg-query", "-W", "-f=${Depends}, ${Recommends}", nome], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def conjunto(edicao: str) -> tuple[set[str], set[str], set[str], set[str]]:
    """(pacotes deb, IDs Flatpak, pacotes gros-* reais, externos) que a edição pede, sem expandir dependências do apt."""
    cp = ler_metapacotes()
    debs, flats, gros, externos, fila, vistos = set(), set(), set(), set(), ["gros-" + edicao], set()
    while fila:
        nome = fila.pop()
        if nome in vistos:
            continue
        vistos.add(nome)
        if nome in cp.sections():
            s = cp[nome]
            debs |= set(s.get("depende", "").split()) | set(s.get("fornecedor", "").split())
            flats |= set(s.get("flatpak", "").split())
            externos |= set(s.get("externo", "").split())
            fila += s.get("metas", "").split() + s.get("metas_opcionais", "").split()
        elif (deps := dependencias_do_gros(nome)) is not None:
            gros.add(nome)
            for item in deps.split(","):
                for alt in item.split("|"):
                    n = alt.strip().split(" ")[0]
                    if not n or "${" in n:
                        continue
                    if n.startswith("gros-"):
                        fila.append(n)
                    else:
                        debs.add(n)
    return debs, flats, gros, externos


def da_edicao(amostras: list, edicao: str) -> list:
    """As amostras cujo aplicativo padrão vem da edição. Na Full, tipo sem padrão entra também: lá isso é defeito."""
    padroes = ler_mimeapps(MIMEAPPS)[0].get("Default Applications", {})
    apps = ler_aplicativos()
    debs, flats, gros, externos = conjunto(edicao)

    def vem(desktop: str) -> bool:
        canal, dono = apps.get(desktop, ("", ""))
        if canal == "deb":
            pacote, _, via = (x.strip() for x in dono.partition(" via "))
            return (via or pacote) in debs
        return dono in {"flatpak": flats, "gros": gros, "externo": externos}.get(canal, ())
    saida = []
    for am in amostras:
        lista = padroes.get(am.mime)
        if vem(lista[0]) if lista else edicao == "full":
            saida.append(am)
    return saida


def desktop_do_repo(desktop: str) -> tuple[str, Path] | None:
    for p in (RAIZ / "packages").glob(f"*/raiz/usr/share/applications/{desktop}"):
        return p.parts[-6], p
    for p in EXTERNOS.glob(f"*/raiz/usr/share/applications/{desktop}"):     # externos (ADR 0016)
        return p.parts[-6], p
    return None


def ler_desktop(caminho: Path) -> dict[str, str]:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    cp.read(caminho, encoding="utf-8")
    return dict(cp["Desktop Entry"]) if cp.has_section("Desktop Entry") else {}


# ---------------------------------------------------------------- índices (forja)

def indice_contents(arquivos: list[Path]) -> dict[str, set[str]]:
    """usr/share/applications/<id> -> pacotes, a partir dos Contents-amd64.gz do archive."""
    donos: dict[str, set[str]] = {}
    for arq in arquivos:
        with gzip.open(arq, "rt", errors="replace") as f:
            for linha in f:
                if not linha.startswith("usr/share/applications/"):
                    continue
                caminho, _, pacotes = linha.rstrip("\n").rpartition(" ")
                nome = caminho.strip().rsplit("/", 1)[-1]
                donos.setdefault(nome, set()).update(p.rsplit("/", 1)[-1] for p in pacotes.split(","))
    return donos


def indice_dep11(arquivos: list[Path]) -> dict[str, set[str]]:
    """desktop-id -> tipos MIME declarados (Provides/mediatypes do AppStream DEP-11)."""
    tipos: dict[str, set[str]] = {}
    for arq in arquivos:
        with gzip.open(arq, "rt", errors="replace") as f:
            ids, mimes, em, bloco_launch = [], [], None, False
            for linha in f:
                if linha.startswith("---"):
                    for i in ids:
                        tipos.setdefault(i, set()).update(mimes)
                    ids, mimes, em = [], [], None
                    continue
                s = linha.rstrip("\n")
                if s.startswith("ID: "):
                    ids.append(s[4:].strip() if s[4:].strip().endswith(".desktop") else s[4:].strip() + ".desktop")
                elif s.startswith("Launchable:"):
                    em = "launch"
                elif s.startswith("Provides:"):
                    em = "provides"
                elif s and not s.startswith(" "):
                    em = None
                elif em == "launch" and s.strip().startswith("- "):
                    ids.append(s.strip()[2:].strip())
                elif em == "provides":
                    if s.strip().startswith("mediatypes:"):
                        bloco_launch = True
                    elif s.startswith("  ") and not s.startswith("  -") and not s.startswith("    "):
                        bloco_launch = False
                    elif bloco_launch and s.strip().startswith("- "):
                        mimes.append(s.strip()[2:].strip())
            for i in ids:
                tipos.setdefault(i, set()).update(mimes)
    return tipos


def indice_flathub(arquivo: Path) -> dict[str, set[str]]:
    """desktop-id do Flathub -> tipos MIME declarados (appstream.xml do repositório)."""
    tipos: dict[str, set[str]] = {}
    with gzip.open(arquivo, "rb") as f:
        for _, el in ET.iterparse(f):
            if el.tag != "component":
                continue
            ids = [l.text.strip() for l in el.findall("launchable") if l.get("type") == "desktop-id" and l.text]
            cid = (el.findtext("id") or "").strip()
            ids.append(cid if cid.endswith(".desktop") else cid + ".desktop")
            mimes = {m.text.strip() for m in el.findall("provides/mediatype") if m.text}
            mimes |= {m.text.strip() for m in el.findall("mimetypes/mimetype") if m.text}
            for i in ids:
                tipos.setdefault(i, set()).update(mimes)
            el.clear()
    return tipos


# ---------------------------------------------------------------- modo estático

@dataclass
class Linha:
    arquivo: str
    grupo: str
    esperado: str
    pelo_nome: str
    padrao: str
    origem: str
    edicao: str
    declara: str
    ok: bool
    obs: str


def estatico(a) -> int:
    base = carregar_tipos(Path(a.tipos))
    secoes, problemas = ler_mimeapps(Path(a.mimeapps))
    padroes = secoes.get("Default Applications", {})
    adicionais = secoes.get("Added Associations", {})
    apps = ler_aplicativos(Path(a.aplicativos))
    debs, flats, gros = conjunto_full()
    contents = indice_contents([Path(c) for c in a.contents]) if a.contents else None
    declarados: dict[str, set[str]] = {}
    for d in a.dep11 or []:
        declarados.update(indice_dep11([Path(d)]))
    if a.flathub:
        declarados.update(indice_flathub(Path(a.flathub)))
    avisos: list[str] = []
    if not base.t:
        problemas.append(f"sem a foto dos tipos ({a.tipos}): rode 'tools/checar-mime.py tipos' na forja")

    # 1. todo tipo citado no mimeapps.list existe e tem o nome canônico
    for secao, mapa in secoes.items():
        for tipo in mapa:
            if tipo.startswith(("x-scheme-handler/", "inode/")):
                continue
            if not base.existe(tipo):
                avisos.append(f"[{secao}] {tipo}: tipo que o Ubuntu 26.04 não conhece (só um app de fora definiria)")
            elif base.canonico(tipo) != tipo and mapa.get(base.canonico(tipo)) != mapa[tipo]:
                # apelido só passa quando o nome canônico está na lista com o mesmo aplicativo (tipo que muda de
                # nome conforme o pacote instalado: certificados com e sem o gcr)
                problemas.append(f"[{secao}] {tipo} é apelido; o nome do Ubuntu 26.04 é {base.canonico(tipo)}")

    # 2. todo .desktop citado vem de algo que a Full instala
    def origem_de(desktop: str) -> tuple[bool, str, str]:
        if desktop not in apps:
            return False, "?", f"{desktop} não está em mime/aplicativos.ini"
        canal, dono = apps[desktop]
        if canal == "deb":
            dono, _, via = (x.strip() for x in dono.partition(" via "))
            if (via or dono) not in debs:
                return False, f"deb:{dono}", f"o pacote {via or dono} não faz parte da edição Full"
            if contents is not None and dono not in contents.get(desktop, set()):
                quem = ", ".join(sorted(contents.get(desktop, set()))) or "nenhum pacote"
                return False, f"deb:{dono}", f"no archive, {desktop} é de {quem} (não de {dono})"
            return True, f"deb:{dono}" + (f" via {via}" if via else ""), ""
        if canal == "flatpak":
            if dono not in flats:
                return False, f"flatpak:{dono}", f"o Flatpak {dono} não faz parte da edição Full"
            if desktop != dono + ".desktop":
                return False, f"flatpak:{dono}", f"Flatpak exporta {dono}.desktop, não {desktop}"
            if a.flathub and desktop not in declarados:
                return False, f"flatpak:{dono}", f"{desktop} não aparece no AppStream do Flathub"
            return True, f"flatpak:{dono}", ""
        if canal == "gros":
            achado = desktop_do_repo(desktop)
            if not achado or achado[0] != dono:
                return False, f"gros:{dono}", f"{desktop} não está em packages/{dono}/raiz/usr/share/applications"
            if dono not in gros:
                return False, f"gros:{dono}", f"o pacote {dono} não faz parte da edição Full"
            return True, f"gros:{dono}", ""
        if canal == "externo":                  # programa de terceiro reempacotado pelo GROS (ADR 0016)
            if not (EXTERNOS / dono / "raiz/usr/share/applications" / desktop).is_file():
                return False, f"externo:{dono}", f"{desktop} não está em externos/{dono}/raiz/usr/share/applications"
            if dono not in externos_full():
                return False, f"externo:{dono}", f"o externo {dono} não faz parte da edição Full (campo 'externo')"
            return True, f"externo:{dono}", ""
        return False, canal, f"canal desconhecido: {canal}"

    citados = sorted({d for m in (padroes, adicionais) for apps_ in m.values() for d in apps_})
    origem_ok = {}
    for d in citados:
        ok, origem, motivo = origem_de(d)
        origem_ok[d] = (ok, origem)
        if not ok:
            problemas.append(f"{d}: {motivo}")

    def declara(desktop: str, tipo: str) -> str:
        if desktop in declarados:
            ts = declarados[desktop]
            return "sim" if any(base.herda(tipo, t) or base.canonico(t) == base.canonico(tipo) for t in ts) else "não"
        achado = desktop_do_repo(desktop)
        if achado:
            mt = ler_desktop(achado[1]).get("MimeType", "")
            return "sim" if any(base.herda(tipo, t) for t in mt.split(";") if t) else "não"
        return "?"

    # 3. corpus: cada arquivo tem tipo conhecido, o nome leva ao tipo e há padrão
    linhas: list[Linha] = []
    lacunas = []
    for am in corpus.AMOSTRAS:
        obs = [am.nota] if am.nota else []
        ok = True
        if am.lacuna:
            lacunas.append(am)
            continue
        if not base.existe(am.mime):
            obs.append("tipo não existe no 26.04 nem no gros-ros.xml")
            ok = False
        pelo_nome = base.por_nome(am.arquivo)
        if am.mime in pelo_nome and len(pelo_nome) == 1:
            pn = "="
        elif am.mime in pelo_nome:
            pn = "conteúdo decide"
        elif not pelo_nome:
            pn = "conteúdo decide" if am.mime != "text/plain" else "texto"
        else:
            pn = ", ".join(pelo_nome)
            if not any(base.herda(t, am.mime) for t in pelo_nome):
                ok = False
                obs.append(f"pelo nome o sistema acha {pn}")
        lista = padroes.get(am.mime) or padroes.get(base.canonico(am.mime)) or []
        if not lista:
            ok = False
            obs.append("sem aplicativo padrão")
            linhas.append(Linha(am.arquivo, am.grupo, am.mime, pn, "—", "—", "—", "—", ok, "; ".join(obs)))
            continue
        d = lista[0]
        origem = origem_ok.get(d, (False, "?"))
        ok = ok and origem[0]
        for outro in am.tambem:                    # o outro nome possível do tipo tem de abrir no mesmo programa
            if (padroes.get(outro) or ["—"])[0] != d:
                ok = False
                obs.append(f"{outro} não abre com {d}")
        edicao = "Full"
        linhas.append(Linha(am.arquivo, am.grupo, am.mime, pn, d, origem[1], edicao, declara(d, am.mime), ok, "; ".join(obs)))
        if not origem[0]:
            obs.append("origem do .desktop não confere")

    falhas = [l for l in linhas if not l.ok]
    for l in falhas:
        problemas.append(f"corpus {l.arquivo}: {l.obs or 'falhou'}")

    # 4. tipos do gros-ros.xml: comentário em pt_BR e glob
    if GROS_XML.exists():
        for mt in ET.parse(GROS_XML).getroot().findall(NS + "mime-type"):
            nome = mt.get("type")
            if not any(c.get("{http://www.w3.org/XML/1998/namespace}lang") == "pt_BR" for c in mt.findall(NS + "comment")):
                problemas.append(f"gros-ros.xml: {nome} sem comentário em pt_BR")
            if not mt.findall(NS + "glob"):
                problemas.append(f"gros-ros.xml: {nome} sem glob")
            if nome not in padroes:
                problemas.append(f"gros-ros.xml: {nome} sem aplicativo padrão no mimeapps.list")

    sem_amostra = sorted(set(padroes) - {am.mime for am in corpus.AMOSTRAS} - {base.canonico(am.mime) for am in corpus.AMOSTRAS})
    relatorio = relatorio_estatico(linhas, problemas, avisos, sem_amostra, padroes, origem_ok, a, base, lacunas)
    if a.relatorio:
        Path(a.relatorio).parent.mkdir(parents=True, exist_ok=True)
        Path(a.relatorio).write_text(relatorio, encoding="utf-8")
    print(relatorio if a.mostrar else resumo(linhas, problemas, avisos, lacunas))
    return 1 if problemas else 0


def resumo(linhas, problemas, avisos, lacunas=()) -> str:
    ok = sum(l.ok for l in linhas)
    saida = [f"corpus: {ok}/{len(linhas)} arquivos com tipo conhecido e aplicativo padrão da Full"
             + (f" (+{len(lacunas)} lacuna(s) conhecida(s), ver relatório)" if lacunas else "")]
    saida += [f"  PROBLEMA {p}" for p in problemas]
    saida += [f"  aviso    {x}" for x in avisos]
    saida.append("ESTÁTICO: tudo certo" if not problemas else f"ESTÁTICO: {len(problemas)} problema(s)")
    return "\n".join(saida)


def relatorio_estatico(linhas, problemas, avisos, sem_amostra, padroes, origem_ok, a, base, lacunas=()) -> str:
    ok = sum(l.ok for l in linhas)
    out = ["# Corpus de arquivos — conferência estática", "",
           "Gerado por `tools/checar-mime.py estatico`" + (" com os índices do archive (Contents/AppStream)" if a.contents else "")
           + ". Não instala nada: confere o `mimeapps.list` do `gros-desktop`, os tipos do Ubuntu 26.04 "
           "(`mime/tipos-resolute.tsv`) e do `gros-ros.xml`, e de onde vem cada aplicativo (`mime/aplicativos.ini`).", "",
           f"**Resultado: {ok}/{len(linhas)} arquivos do corpus com tipo conhecido e aplicativo padrão vindo da edição Full.** "
           f"{len(problemas)} problema(s), {len(avisos)} aviso(s).", "",
           "Colunas: *pelo nome* = o que os globs do sistema dão só pelo nome (\"=\" bate; \"conteúdo decide\" = empate "
           "resolvido pelos bytes do arquivo, conferido no modo sistema); *declara* = o aplicativo lista o tipo no "
           "`.desktop`/AppStream (\"não\" ainda abre, porque o padrão do `mimeapps.list` vale assim mesmo).", ""]
    for chave, titulo in corpus.GRUPOS.items():
        do_grupo = [l for l in linhas if l.grupo == chave]
        if not do_grupo:
            continue
        out += [f"## {titulo}", "", "| Arquivo | Tipo esperado | Pelo nome | Abre com | Origem | Declara | OK | Observação |",
                "|---|---|---|---|---|---|---|---|"]
        for l in do_grupo:
            out.append(f"| `{l.arquivo}` | `{l.esperado}` | {l.pelo_nome} | `{l.padrao}` | {l.origem} | {l.declara} | "
                       f"{'sim' if l.ok else '**NÃO**'} | {l.obs} |")
        out.append("")
    out += ["## Lacunas conhecidas (decisão do Gustavo)", "",
            "Arquivos do corpus cujo tipo a edição Full ainda não sabe abrir com dois cliques. Não contam como falha; "
            "a sugestão para cada um está no ADR 0019.", ""]
    out += [f"- `{am.arquivo}` (`{am.mime}`): {am.lacuna}" for am in lacunas] or ["- nenhuma"]
    out.append("")
    out += ["## Problemas", ""] + ([f"- {p}" for p in problemas] or ["- nenhum"]) + [""]
    out += ["## Avisos", ""] + ([f"- {x}" for x in avisos] or ["- nenhum"]) + [""]
    out += ["## Tipos com padrão no mimeapps.list mas sem arquivo no corpus", "",
            ", ".join(f"`{t}`" for t in sem_amostra) or "nenhum", ""]
    out += ["## De onde vem cada aplicativo citado", "", "| .desktop | Origem | Confere |", "|---|---|---|"]
    for d, (okd, origem) in sorted(origem_ok.items()):
        out.append(f"| `{d}` | {origem} | {'sim' if okd else '**NÃO**'} |")
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- modo sistema

def dirs_aplicativos() -> list[Path]:
    casa = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    dados = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    extra = ["/var/lib/flatpak/exports/share", str(Path.home() / ".local/share/flatpak/exports/share")]
    vistos, saida = set(), []
    for d in [str(casa)] + dados.split(":") + extra:
        p = Path(d) / "applications"
        if d and str(p) not in vistos:
            vistos.add(str(p))
            saida.append(p)
    return saida


def achar_desktop(desktop: str) -> Path | None:
    for d in dirs_aplicativos():
        p = d / desktop
        if p.is_file():
            return p
        # IDs com '-' podem morar em subpasta (kde4-foo.desktop = kde4/foo.desktop)
        if "-" in desktop:
            q = d / desktop.replace("-", "/", 1)
            if q.is_file():
                return q
    return None


def programa_existe(entrada: dict[str, str]) -> tuple[bool, str]:
    alvo = entrada.get("TryExec") or (entrada.get("Exec", "").split() or [""])[0]
    if not alvo:
        return False, "sem Exec"
    if alvo in ("flatpak", "/usr/bin/flatpak"):
        return bool(shutil.which("flatpak")), alvo
    ok = os.access(alvo, os.X_OK) if alvo.startswith("/") else shutil.which(alvo) is not None
    return ok, alvo


def argv_do_exec(entrada: dict[str, str], arquivo: str | None, caminho_desktop: str = "") -> list[str]:
    """Exec= do .desktop -> argv, pela especificação (aspas, %f/%F/%u/%U = o arquivo; resto some). Sem shell.
    Sem arquivo, é o programa aberto pelo menu."""
    import shlex
    from urllib.parse import quote
    partes = shlex.split(entrada.get("Exec", ""), posix=True)
    # "@@ ... @@" e "@@u ... @@" dizem ao `flatpak run --file-forwarding` quais argumentos são arquivos de fora da
    # caixa: sem eles o programa não enxerga o arquivo. No @@u o argumento é uma URI.
    repassa, uri, posto = arquivo is not None and "--file-forwarding" in partes, False, False
    saida = []
    for p in partes:
        if p in ("%f", "%F", "%u", "%U"):
            if arquivo is not None:
                saida.append("file://" + quote(arquivo) if uri else arquivo)
                posto = True
        elif p == "%i":
            if entrada.get("Icon"):
                saida += ["--icon", entrada["Icon"]]
        elif p == "%c":
            saida.append(entrada.get("Name", ""))
        elif p == "%k":
            saida.append(caminho_desktop)
        elif p in ("@@", "@@u", "@@f"):
            uri = p == "@@u" and repassa
            if repassa:
                saida.append(p)
        elif re.fullmatch(r"%[dDnNvm]", p):
            continue
        else:
            saida.append(p.replace("%%", "%"))
    if arquivo is not None and not posto:          # Exec sem código de arquivo: o arquivo vai no fim
        saida.append(arquivo)
    if entrada.get("Terminal", "").lower() == "true":
        saida = ["konsole", "-e", *saida]
    return saida


def xdg(*args: str) -> str:
    try:
        r = subprocess.run(["xdg-mime", *args], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def sistema(a) -> int:
    if not shutil.which("xdg-mime"):
        print("checar-mime: xdg-mime não está instalado (pacote xdg-utils)", file=sys.stderr)
        return 2
    exigir = a.exigir or ("abre" if a.abrir else "tudo")
    if exigir == "abre" and not a.abrir:
        print("checar-mime: --exigir abre precisa de --abrir SEGUNDOS", file=sys.stderr)
        return 2
    amostras = [am for am in corpus.AMOSTRAS if (not a.so or am.arquivo in a.so) and (not a.grupo or am.grupo == a.grupo)]
    if desconhecidos := sorted(set(a.so or []) - {am.arquivo for am in corpus.AMOSTRAS}):
        print("checar-mime: não existe no corpus: " + ", ".join(desconhecidos) + " (veja 'corpus.py listar')", file=sys.stderr)
        return 2
    if a.edicao:
        amostras = da_edicao(amostras, a.edicao)
    if not amostras:                                # "0 de 0, tudo certo" não prova nada
        print("checar-mime: nenhum arquivo do corpus com este recorte", file=sys.stderr)
        return 2
    try:
        aberturas = Aberturas(a) if a.abrir else None
    except AB.SemKWin as e:
        print(f"checar-mime: {e}. O --abrir precisa da sessão do Plasma", file=sys.stderr)
        return 2
    base = carregar_tipos(Path(a.tipos), sistema=True) if Path(a.tipos).exists() else Tipos()
    tmp = None
    if a.corpus:
        pasta = Path(a.corpus)
        if not pasta.exists():
            corpus.gerar(pasta, a.so)
    else:
        tmp = tempfile.TemporaryDirectory(prefix="gros-corpus-")
        pasta = Path(tmp.name)
        corpus.gerar(pasta, a.so)
    linhas, itens, problemas, contagem = [], [], 0, {"deteccao": 0, "padrao": 0, "tudo": 0, "abre": 0}
    # fixo que não veio no pacote (ou corpus antigo sem o arquivo): fica de fora da conta, com aviso
    ausentes = [am for am in amostras if not (pasta / am.arquivo).is_file()]
    for am in ausentes:
        print(f"checar-mime: aviso: {am.arquivo} não está no corpus (fixo ausente?); fica de fora", file=sys.stderr)
    amostras = [am for am in amostras if am not in ausentes]
    for am in amostras:
        arq = pasta / am.arquivo
        detectado = xdg("query", "filetype", str(arq)).split(";")[0].strip()
        bate = bool(detectado) and (detectado == am.mime or detectado in am.tambem or (bool(base.t) and (
            base.canonico(detectado) == base.canonico(am.mime) or base.herda(detectado, am.mime))))
        padrao = xdg("query", "default", detectado) if detectado else ""
        caminho = achar_desktop(padrao) if padrao else None
        entrada = ler_desktop(caminho) if caminho else {}
        prog_ok, prog = programa_existe(entrada) if caminho else (False, "—")
        niveis = {"deteccao": bate, "padrao": bool(bate and padrao and caminho), "tudo": bool(bate and padrao and caminho and prog_ok)}
        obs = [f"lacuna conhecida: {am.lacuna}"] if am.lacuna else []
        ab = None
        if aberturas and niveis["tudo"] and not am.lacuna:
            ab = aberturas.abrir(padrao, argv_do_exec(entrada, str(arq), str(caminho)), am.arquivo, str(arq))
            obs += aberturas.notas(padrao, ab)
        abriu = ab.passou if ab else None
        niveis["abre"] = bool(niveis["tudo"] and (abriu if a.abrir else True))
        if not bate:
            obs.append(f"esperado {am.mime}")
        if not padrao:
            obs.append("sem padrão")
        elif not caminho:
            obs.append(f"{padrao} não está instalado")
        elif not prog_ok:
            obs.append(f"programa {prog} ausente")
        if not am.lacuna:
            for n, v in niveis.items():
                contagem[n] += v
            problemas += not niveis[exigir]
        marca = lambda v: "sim" if v else "não"  # noqa: E731
        linhas.append((am.arquivo, detectado or "?", padrao or "—", marca(bate), marca(niveis["padrao"]),
                       marca(prog_ok and niveis["padrao"]), "—" if abriu is None else marca(abriu), "; ".join(obs)))
        itens.append({"arquivo": am.arquivo, "grupo": am.grupo, "esperado": am.mime, "detectado": detectado, "padrao": padrao,
                      "lacuna": am.lacuna, "passou": None if am.lacuna else niveis[exigir], "obs": "; ".join(obs),
                      "abertura": asdict(ab) if ab else None})
    total = sum(1 for am in amostras if not am.lacuna)
    ambiente = (f"XDG_CURRENT_DESKTOP={os.environ.get('XDG_CURRENT_DESKTOP', '') or '(vazio)'} · "
                f"KDE_SESSION_VERSION={os.environ.get('KDE_SESSION_VERSION', '') or '(vazio)'} · {xdg('--version') or 'xdg-mime ?'}")
    out = ["# Corpus de arquivos — conferência no sistema", "",
           f"Gerado por `checar-mime sistema` em `{os.uname().nodename}` ({ambiente}). Exigido: **{exigir}**."
           + (f" Só o grupo **{corpus.GRUPOS[a.grupo]}**." if a.grupo else "")
           + (f" Só os tipos cujo padrão vem da edição **{a.edicao}**." if a.edicao else ""), "",
           f"**Tipo detectado certo: {contagem['deteccao']}/{total} · com aplicativo padrão instalado: "
           f"{contagem['padrao']}/{total} · com o programa presente: {contagem['tudo']}/{total}"
           + (f" · abriu com a janela certa: {contagem['abre']}/{total}" if a.abrir else "") + "** "
           f"(fora {len(amostras) - total} lacuna(s) conhecida(s)"
           + (f" e {len(ausentes)} arquivo(s) ausente(s): {', '.join(am.arquivo for am in ausentes)}" if ausentes else "")
           + ").", "",
           "| Arquivo | Tipo detectado | Padrão (xdg-mime) | Tipo certo | .desktop instalado | Programa | Abriu | Observação |",
           "|---|---|---|---|---|---|---|---|"]
    out += [f"| `{x[0]}` | `{x[1]}` | `{x[2]}` | {x[3]} | {x[4]} | {x[5]} | {x[6]} | {x[7]} |" for x in linhas]
    out += secao_stderr((x["arquivo"], x["abertura"]) for x in itens)
    texto = "\n".join(out) + "\n"
    passou = not problemas and bool(total)
    if a.relatorio:
        gravar_relatorio(a.relatorio, texto, {
            "modo": "sistema", "passou": passou, "exigir": exigir, "grupo": a.grupo, "edicao": a.edicao,
            "abrir_s": a.abrir, "numeros": {"total": total, "ausentes": len(ausentes), **contagem}, "itens": itens})
    print(texto if a.mostrar else
          f"sistema: tipo certo {contagem['deteccao']}/{total} · padrão instalado {contagem['padrao']}/{total} · "
          f"programa presente {contagem['tudo']}/{total}" + (f" · {len(ausentes)} ausente(s)" if ausentes else "")
          + (f" · abriu {contagem['abre']}/{total}" if a.abrir else "")
          + f" — exigido: {exigir} → {'ok' if passou else 'FALHOU'}")
    if tmp:
        tmp.cleanup()
    return 0 if passou else 1


# ---------------------------------------------------------------- abrir de verdade e relatar

class Aberturas:
    """Abre um item por vez, com a regra do .desktop, e guarda a captura ao lado do relatório."""

    def __init__(self, a):
        self.a, self.regras, self.tela, self.morreu = a, AB.ler_regras(ABERTURA), AB.Tela(), ""
        self.capturas = Path(a.relatorio + ".capturas") if a.relatorio else None
        self.tela.janelas()                         # sem KWin, melhor saber antes de começar
        if self.capturas and self.capturas.is_dir() and not self.capturas.is_symlink():
            for velha in self.capturas.glob("*.png"):       # de outra rodada: mostraria o que não aconteceu nesta
                velha.unlink()

    def abrir(self, desktop: str, argv: list[str], nome: str, arquivo: str | None = None) -> AB.Abertura:
        if self.morreu:
            return AB.Abertura(False, self.morreu)
        captura = self.capturas / (re.sub(r"[^\w.+-]", "-", nome) + ".png") if self.capturas else None
        try:
            ab = AB.abrir(argv, self.tela, arquivo, self.regras.get(desktop, AB.Regra()), self.a.abrir, self.a.limite, captura)
        except AB.SemKWin as e:
            self.morreu = str(e)
            ab = AB.Abertura(False, self.morreu)
        print(f"  {'ok   ' if ab.passou else 'FALHA'} {nome}: {ab.motivo} ({ab.segundos:g} s)", file=sys.stderr, flush=True)
        return ab

    def notas(self, desktop: str, ab: AB.Abertura) -> list[str]:
        obs = [f"{ab.motivo} em {ab.segundos:g} s" if ab.passou else ab.motivo]
        if ab.criterio == "critério próprio":
            obs.append(f"critério próprio: {self.regras[desktop].motivo}")
        elif ab.criterio == "nome sem extensão":
            obs.append(ab.criterio)
        if ab.passou and ab.dialogos:
            obs.append("abriu também: " + "; ".join(ab.dialogos))
        if ab.fechados:
            obs.append("pergunta de primeira vez, fechada pelo conferidor: " + "; ".join(ab.fechados))
        if ab.captura:
            obs.append(f"[tela]({self.capturas.name}/{ab.captura})")
        elif ab.sem_captura:
            obs.append(f"sem captura ({ab.sem_captura})")
        return [o.replace("|", "\\|") for o in obs]


def secao_stderr(itens) -> list[str]:
    out = []
    for nome, ab in itens:
        if ab and not ab["passou"] and ab["stderr"]:
            out += [f"### {nome}", "", "```", ab["stderr"][-1500:].replace("```", "'" * 3), "```", ""]
    return ["", "## O que os reprovados disseram (stderr)", "", *out] if out else []


def nome_de_relatorio(texto: str) -> str:
    """Só .md: assim o .json que sai ao lado nunca cai num settings.json, que o portão do agente não veria."""
    if not texto.endswith(".md"):
        raise argparse.ArgumentTypeError(f"{texto}: o relatório tem de terminar em .md")
    if Path(texto + ".capturas").is_symlink():
        raise argparse.ArgumentTypeError(f"{texto}.capturas é um link: apague ou escolha outro nome")
    return texto


def gravar_relatorio(caminho: str, texto: str, dados: dict) -> None:
    AB.gravar(Path(caminho), texto)
    AB.gravar(Path(caminho + ".json"), json.dumps(dados, ensure_ascii=False, indent=1) + "\n")


# ---------------------------------------------------------------- modo programas

@dataclass
class Pacote:
    fonte: str
    depende: set[str]


def pacotes_instalados() -> dict[str, Pacote]:
    r = subprocess.run(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Status}\t${source:Package}\t${Depends}\n"],
                       capture_output=True, text=True, check=True)
    saida = {}
    for linha in r.stdout.splitlines():
        nome, estado, fonte, deps = (linha.split("\t") + [""] * 4)[:4]
        if estado == "installed":
            saida[nome] = Pacote(fonte, {re.split(r"[ :(]", alt.strip())[0] for d in deps.split(",") for alt in d.split("|")} - {""})
    return saida


def desktops_do_pacote(nome: str) -> list[Path]:
    r = subprocess.run(["dpkg-query", "-L", nome], capture_output=True, text=True)
    return [Path(l) for l in r.stdout.splitlines() if re.fullmatch(r"/usr/(local/)?share/applications/.+\.desktop", l)]


def aparece_no_menu(entrada: dict[str, str]) -> bool:
    sim = lambda c: entrada.get(c, "").lower() == "true"  # noqa: E731
    so, menos = entrada.get("OnlyShowIn", ""), entrada.get("NotShowIn", "")
    return (entrada.get("Type") == "Application" and not sim("NoDisplay") and not sim("Hidden")
            and (not so or "KDE" in so.split(";")) and "KDE" not in menos.split(";"))


def lancadores(grupo: configparser.SectionProxy) -> tuple[dict[str, tuple[str, Path]], list[str], list[str]]:
    """O que o metapacote põe no menu: ({.desktop: (origem, caminho)}, o que falta instalar, pacotes sem lançador)."""
    instalados = pacotes_instalados()
    achados: dict[str, tuple[str, Path]] = {}
    faltam, mudos = [], []
    for campo in ("depende", "fornecedor", "nosso", "externo"):
        for pacote in grupo.get(campo, "").split():
            if pacote not in instalados:
                faltam.append(f"o pacote {pacote} não está instalado")
                continue
            # o lançador às vezes mora num pacote irmão (gretl -> gretl-common): segue as dependências da mesma fonte
            fila, vistos, antes = [pacote], set(), len(achados)
            while fila:
                p = fila.pop()
                if p in vistos or p not in instalados:
                    continue
                vistos.add(p)
                fila += [d for d in instalados[p].depende if d in instalados and instalados[d].fonte == instalados[pacote].fonte]
                for d in desktops_do_pacote(p):
                    if d.is_file() and aparece_no_menu(ler_desktop(d)):
                        achados.setdefault(d.name, (f"{'externo' if campo == 'externo' else 'deb'}:{pacote}", d))
            if len(achados) == antes:
                mudos.append(pacote)
    for ident in grupo.get("flatpak", "").split():
        caminho = achar_desktop(ident + ".desktop")
        if caminho is None:
            faltam.append(f"o Flatpak {ident} não está instalado (gros apps sync)")
        elif aparece_no_menu(ler_desktop(caminho)):
            achados.setdefault(caminho.name, (f"flatpak:{ident}", caminho))
        else:
            mudos.append(ident)
    return achados, faltam, mudos


def programas(a) -> int:
    cp = ler_metapacotes()
    if a.grupo not in cp.sections():
        print(f"checar-mime: não conheço o metapacote {a.grupo}. Há: {' '.join(cp.sections())}", file=sys.stderr)
        return 2
    achados, faltam, mudos = lancadores(cp[a.grupo])
    if not achados:
        print(f"checar-mime: o {a.grupo} não pôs nenhum programa no menu" + ("; " + "; ".join(faltam) if faltam else ""), file=sys.stderr)
        return 2
    try:
        aberturas = Aberturas(a)
    except AB.SemKWin as e:
        print(f"checar-mime: {e}. Precisa da sessão do Plasma", file=sys.stderr)
        return 2
    itens = []
    for desktop, (origem, caminho) in sorted(achados.items()):
        entrada = ler_desktop(caminho)
        ok, prog = programa_existe(entrada)
        ab = aberturas.abrir(desktop, argv_do_exec(entrada, None, str(caminho)), desktop) if ok else \
            AB.Abertura(False, f"programa {prog} ausente")
        itens.append({"desktop": desktop, "nome": entrada.get("Name[pt_BR]") or entrada.get("Name", ""), "origem": origem,
                      "passou": ab.passou, "obs": "; ".join(aberturas.notas(desktop, ab)), "abertura": asdict(ab)})
    bons = sum(x["passou"] for x in itens)
    passou = bons == len(itens) and not faltam
    out = [f"# Programas do {a.grupo} — conferência de abertura", "",
           f"Gerado por `checar-mime programas` em `{os.uname().nodename}`. {cp[a.grupo].get('descricao', '')}.", "",
           f"**Abriram {bons} de {len(itens)}" + (f"; {len(faltam)} item(ns) sem instalar" if faltam else "") + ".**", "",
           "| Programa | Lançador | Origem | Abriu | Observação |", "|---|---|---|---|---|"]
    out += [f"| {x['nome']} | `{x['desktop']}` | {x['origem']} | {'sim' if x['passou'] else '**NÃO**'} | {x['obs']} |" for x in itens]
    if faltam:
        out += ["", "## Falta instalar", "", *[f"- {f}" for f in faltam]]
    if mudos:
        out += ["", "Sem lançador no menu (só terminal ou biblioteca), não conferidos aqui: " + ", ".join(mudos) + "."]
    out += secao_stderr((x["desktop"], x["abertura"]) for x in itens)
    texto = "\n".join(out) + "\n"
    if a.relatorio:
        gravar_relatorio(a.relatorio, texto, {
            "modo": "programas", "passou": passou, "grupo": a.grupo, "abrir_s": a.abrir,
            "numeros": {"total": len(itens), "abre": bons, "sem_instalar": len(faltam)}, "faltam": faltam,
            "sem_lancador": mudos, "itens": itens})
    print(texto if a.mostrar else "\n".join(
        [f"programas do {a.grupo}: abriram {bons}/{len(itens)} → {'ok' if passou else 'FALHOU'}", *[f"  FALTA {f}" for f in faltam]]))
    return 0 if passou else 1


# ---------------------------------------------------------------- foto dos tipos

def fazer_tipos(a) -> int:
    base = Tipos()
    for d in a.xml:
        for arq in sorted(Path(d).glob("*.xml")):
            origem = "shared-mime-info" if arq.name == "freedesktop.org.xml" else arq.stem
            for t in ler_xml(arq, origem):
                base.juntar(t)
    base.normalizar()
    gravar_tsv(base, Path(a.saida))
    print(f"tipos: {len(base.t)} gravados em {a.saida}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="modo", required=True)
    e = sub.add_parser("estatico")
    e.add_argument("--relatorio")
    e.add_argument("--mostrar", action="store_true", help="imprime o relatório inteiro")
    e.add_argument("--tipos", default=str(TIPOS))
    e.add_argument("--mimeapps", default=str(MIMEAPPS))
    e.add_argument("--aplicativos", default=str(APPS))
    e.add_argument("--contents", nargs="*", default=[])
    e.add_argument("--dep11", nargs="*", default=[])
    e.add_argument("--flathub")
    s = sub.add_parser("sistema")
    s.add_argument("--corpus")
    s.add_argument("--exigir", choices=["deteccao", "padrao", "tudo", "abre"],
                   help="o que precisa dar certo: só o tipo, o .desktop instalado, o programa presente (padrão) "
                        "ou abrir de verdade (padrão com --abrir)")
    s.add_argument("--grupo", choices=list(corpus.GRUPOS), help="só este grupo da tabela 8.3")
    s.add_argument("--edicao", choices=["lite", "full"], help="só os tipos cujo aplicativo padrão vem desta edição")
    s.add_argument("--so", nargs="*", metavar="ARQUIVO", help="só estes arquivos do corpus (ex.: imagem/foto.jpg)")
    s.add_argument("--tipos", default=str(TIPOS))
    g = sub.add_parser("programas")
    g.add_argument("--grupo", required=True, metavar="METAPACOTE")
    for p, padrao in ((s, None), (g, 8.0)):
        p.add_argument("--abrir", type=float, metavar="SEGUNDOS", default=padrao,
                       help="abre cada um na sessão do Plasma e observa por este tempo, no mínimo")
        p.add_argument("--limite", type=float, metavar="SEGUNDOS", default=AB.LIMITE,
                       help="quanto esperar a janela aparecer (padrão: %(default)g)")
        p.add_argument("--relatorio", type=nome_de_relatorio)
        p.add_argument("--mostrar", action="store_true")
    t = sub.add_parser("tipos")
    t.add_argument("--xml", action="append", required=True)
    t.add_argument("--saida", required=True)
    a = ap.parse_args(argv)
    return {"estatico": estatico, "sistema": sistema, "programas": programas, "tipos": fazer_tipos}[a.modo](a)


if __name__ == "__main__":
    sys.exit(main())
