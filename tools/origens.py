#!/usr/bin/env python3
"""De onde veio cada arquivo de um .deb do GROS: escreve /usr/share/gros/origens/<pacote>.tsv dentro dele (ADR 0037).

Uso, pelo tools/build-deb.sh:  tools/origens.py <dir-do-pacote> <pacote> <packages/x ou build/meta/x> <prefixo-das-fotos>

O build tira uma "foto" (lista de arquivos com inode, tamanho e data) depois de cada etapa; o que apareceu ou mudou entre
duas fotos é daquela etapa. Cada linha do .tsv: arquivo instalado, origem no gros-os e tipo, separados por tabulação.
  copia    igual a um arquivo do repositório: é nele que se mexe
  token    gerado pelo theme/ a partir do distro.conf: muda-se o token
  meta     de um metapacote: a seção do packages/metapacotes.ini
  gerado   feito pelo script citado (link, texto, arquivo baixado ou transformado)

      no "make lint":  tools/origens.py --conferir dist/*.deb     todo arquivo de cada .deb tem origem, e ela existe
"""
from __future__ import annotations

import configparser
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

FORA = {".git", "dist", "build", "__pycache__", ".pytest_cache", ".claude"}


def ler_foto(caminho: str) -> dict[str, str]:
    """{caminho relativo: marca} de uma saída de `find -printf '%P\\t%y\\t...'`."""
    with open(caminho, encoding="utf-8", errors="surrogateescape") as f:
        return dict(linha.rstrip("\n").split("\t", 1) for linha in f if "\t" in linha)


class Repositorio:
    """Procura arquivo do repositório pelo conteúdo. Só lê os que têm o mesmo tamanho."""

    def __init__(self, raiz: Path):
        self.raiz, self.git, self.tema = raiz, {}, {}
        for pasta, subpastas, nomes in os.walk(raiz):
            rel = Path(pasta).relative_to(raiz).as_posix()
            subpastas[:] = sorted(s for s in subpastas if s not in FORA)
            for n in nomes:
                p = Path(pasta) / n
                if not p.is_symlink() and p.is_file():
                    onde = self.tema if (rel + "/").startswith("theme/saida/") else self.git
                    onde.setdefault(p.stat().st_size, []).append(p)

    def _iguais(self, indice: dict, arquivo: Path) -> list[Path]:
        dados = arquivo.read_bytes()
        return [p for p in indice.get(len(dados), []) if p.read_bytes() == dados]

    def achar(self, arquivo: Path) -> tuple[str, str] | None:
        # arquivo vazio é igual a qualquer outro vazio: só vale com o mesmo nome
        achados = self._iguais(self.git, arquivo)
        mesmo_nome = [p for p in achados if p.name == arquivo.name]
        if mesmo_nome or achados and arquivo.stat().st_size:
            melhor = min(mesmo_nome or achados, key=lambda p: (len(p.parts), str(p)))
            return melhor.relative_to(self.raiz).as_posix(), "copia"
        return ("distro.conf", "token") if self._iguais(self.tema, arquivo) else None


def origens(d: Path, pacote: str, fonte: str, etapas: list[tuple[str, dict]], repo: Path) -> dict[str, tuple[str, str]]:
    de, antes, indice = {}, {}, None
    for etapa, foto in etapas:
        for rel in (r for r, marca in foto.items() if antes.get(r) != marca):
            if etapa == "raiz" and fonte.startswith("packages/"):
                de[rel] = (f"{fonte}/raiz/{rel}", "copia")
            elif etapa == "raiz" and (repo / "packages" / pacote / "preparar").is_file():
                de[rel] = (f"packages/{pacote}/preparar", "gerado")
            elif etapa == "raiz":
                de[rel] = (f"packages/metapacotes.ini [{pacote}]", "meta")
            else:
                indice = indice or Repositorio(repo)
                igual = None if (d / rel).is_symlink() else indice.achar(d / rel)
                de[rel] = igual or (etapa, "gerado")
        antes = foto
    return {r: v for r, v in de.items() if os.path.lexists(d / r)}


def tocados(mapas: dict[str, str], mudados: list[str], secoes: set[str]) -> list[str]:
    """Os pacotes que uma mudança no repositório alcança. mapas: {pacote: texto do .tsv}; secoes: as do metapacotes.ini
    que mudaram (sem isto, mexer num metapacote contaria como mexer em todos)."""
    saida = set(secoes)
    for pacote, tsv in mapas.items():
        fontes = {l.split("\t")[1] for l in tsv.splitlines() if l.count("\t") == 2 and not l.split("\t")[0].startswith("/usr/share/doc/")}
        fontes.discard("tools/origens.py")
        if fontes & set(mudados) or any(m.startswith(f"packages/{pacote}/") for m in mudados) \
                or "distro.conf" in fontes and any(m.startswith("theme/") for m in mudados):
            saida.add(pacote)
    return sorted(saida & set(mapas))


def secoes_mudadas(antes: str, depois: str) -> set[str]:
    def ler(t):
        cp = configparser.ConfigParser(interpolation=None)
        cp.read_string(t)
        return {s: dict(cp[s]) for s in cp.sections()}
    a, b = ler(antes), ler(depois)
    return {s for s in b if a.get(s) != b[s]}


def conferir(debs: list[str], repo: Path) -> list[str]:
    problemas, secoes = [], configparser.ConfigParser(interpolation=None)
    secoes.read(repo / "packages/metapacotes.ini", encoding="utf-8")
    for deb in debs:
        r = subprocess.run(["dpkg-deb", "--fsys-tarfile", deb], stdout=subprocess.PIPE, check=True)
        pacote = os.path.basename(deb).split("_")[0]
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
            arquivos = {m.name.lstrip(".") for m in tar if not m.isdir()}
            try:
                tsv = tar.extractfile(f"./usr/share/gros/origens/{pacote}.tsv").read().decode("utf-8")
            except KeyError:
                problemas.append(f"{pacote}: sem o mapa de origens")
                continue
        mapa = {l.split("\t")[0]: l.split("\t")[1] for l in tsv.splitlines()}
        problemas += [f"{pacote}: {a} sem origem" for a in sorted(arquivos - set(mapa))]
        problemas += [f"{pacote}: {a} está no mapa e não no pacote" for a in sorted(set(mapa) - arquivos)]
        for origem in sorted(set(mapa.values())):
            m = re.fullmatch(r"(.+?)(?: \[(.+)\])?", origem)
            if not (repo / m.group(1)).is_file() or m.group(2) and not secoes.has_section(m.group(2)):
                problemas.append(f"{pacote}: a origem {origem} não existe no repositório")
    return problemas


def main(argv: list[str]) -> int:
    if argv[:1] == ["--conferir"]:
        problemas = conferir(argv[1:], Path(__file__).resolve().parent.parent)
        print("\n".join(problemas) or f"origens: {len(argv) - 1} pacotes conferidos")
        return 1 if problemas or not argv[1:] else 0
    d, pacote, fonte, prefixo = Path(argv[0]), argv[1], argv[2], argv[3]
    repo = Path(__file__).resolve().parent.parent
    nomes = Path(prefixo + ".etapas").read_text(encoding="utf-8").splitlines()
    mapa = origens(d, pacote, fonte, [(n, ler_foto(f"{prefixo}.{i}")) for i, n in enumerate(nomes, 1)], repo)
    rel = f"usr/share/gros/origens/{pacote}.tsv"
    mapa[rel] = ("tools/origens.py", "gerado")
    (d / rel).parent.mkdir(parents=True, exist_ok=True)
    (d / rel).write_text("".join(f"/{r}\t{o}\t{t}\n" for r, (o, t) in sorted(mapa.items())), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
