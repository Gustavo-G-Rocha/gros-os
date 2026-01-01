#!/usr/bin/env python3
"""gros-archive-keyring: a chave pública do repositório APT do GROS e a fonte deb822 (ADR 0018).

  chave.py preparar <build/meta> <raiz>   (tools/gerar-metapacotes.py, antes de o build procurar os control)
        cria build/meta/gros-archive-keyring/ SÓ se existir packages/gros-archive-keyring/chave-publica.asc;
        sem ela, avisa e o pacote não é montado.
  chave.py montar <dir-do-pacote> <raiz>  (tools/build-deb.sh, pelo gancho montar gerado)
        põe a chave em /usr/share/keyrings/gros-archive-keyring.gpg e a fonte em /usr/share/gros/apt/gros.sources.
  chave.py fonte <raiz>                   mostra a fonte deb822 que o pacote levaria.
  chave.py impressoes <raiz>              as impressões digitais fixadas em distro.conf [apt], uma por linha.
  chave.py conferir <chaveiro> <raiz>     o chaveiro (.gpg ou .asc) tem exatamente as chaves fixadas? (sai com 1 se não)
  chave.py conferir-deb <.deb> <raiz>     o mesmo, com o chaveiro de dentro de um gros-archive-keyring_*.deb.

O arquivo é a chave PÚBLICA que o Gustavo exporta (gpg --armor --export <impressão digital>). Um bloco de chave
privada aqui é erro, sempre. O endereço, o "ligado" e a impressão digital fixada vêm de distro.conf [apt]: chave a
mais, a menos ou diferente das fixadas não vira pacote, e sem impressão digital fixada nenhuma chave é aceita.
"""
from __future__ import annotations

import configparser
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
NOME = "gros-archive-keyring"
CHAVE_SISTEMA = "/usr/share/keyrings/gros-archive-keyring.gpg"
FONTE_SISTEMA = "/usr/share/gros/apt/gros.sources"
PROVISORIO = "CONTA-GITHUB"          # marca do endereço que ainda não existe (distro.conf [apt])
INICIO_PUBLICA = "-----BEGIN PGP PUBLIC KEY BLOCK-----"
INICIO_PRIVADA = "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----"   # partido para este arquivo não casar consigo
DIAS_AVISO = 180


class Recusa(Exception):
    """Chave ou configuração que não pode virar pacote."""


def caminho_chave(raiz: Path) -> Path:
    return Path(raiz) / "packages" / NOME / "chave-publica.asc"


def conf_apt(raiz: Path) -> tuple[str, bool, str]:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(Path(raiz) / "distro.conf", encoding="utf-8")
    if "apt" not in cp:
        raise Recusa("distro.conf não tem a seção [apt] (endereco, ligado)")
    endereco = cp["apt"].get("endereco", "").strip().rstrip("/")
    ligado = cp["apt"].get("ligado", "nao").strip().lower()
    if ligado not in ("sim", "nao"):
        raise Recusa(f"distro.conf [apt] ligado = {ligado!r}: use sim ou nao")
    if not endereco.startswith(("https://", "http://")) or any(c.isspace() for c in endereco):
        raise Recusa(f"distro.conf [apt] endereco = {endereco!r}: precisa ser um URL http(s)")
    if ligado == "sim" and PROVISORIO in endereco:
        raise Recusa(f"distro.conf [apt]: ligado = sim com o endereço provisório ({endereco})")
    return endereco, ligado == "sim", cp["distro"]["codinome_base"]


def impressoes_fixadas(raiz: Path) -> list[str]:
    """distro.conf [apt] impressao_digital: nenhuma, uma, ou várias (troca de chave) separadas por vírgula."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(Path(raiz) / "distro.conf", encoding="utf-8")
    fixadas = []
    for parte in re.split(r"[,;\n]", cp.get("apt", "impressao_digital", fallback="")):
        fpr = "".join(parte.split()).upper()
        if not fpr:
            continue
        if not re.fullmatch(r"[0-9A-F]{40}|[0-9A-F]{64}", fpr):
            raise Recusa(f"distro.conf [apt] impressao_digital: {parte.strip()!r} não é uma impressão digital completa "
                         "(40 caracteres de 0-9 e A-F; várias, separadas por vírgula)")
        if fpr not in fixadas:
            fixadas.append(fpr)
    return fixadas


def conferir(primarias: list[str], raiz: Path, onde: object) -> list[str]:
    """Recusa se as chaves primárias não são exatamente as fixadas. Devolve as fixadas."""
    fixadas = impressoes_fixadas(raiz)
    if not fixadas:
        raise Recusa(f"{onde}: tem chave, mas distro.conf [apt] impressao_digital está vazio, e sem ela nenhuma chave "
                     "é aceita. Peça a impressão digital ao Gustavo (não copie a do arquivo: é ela que o confere).")
    if set(primarias) != set(fixadas):
        sobra = sorted(set(primarias) - set(fixadas))
        falta = sorted(set(fixadas) - set(primarias))
        raise Recusa(f"{onde}: as chaves não são as fixadas em distro.conf [apt] impressao_digital"
                     + (f"; chave que NÃO deveria estar aí: {', '.join(sobra)}" if sobra else "")
                     + (f"; fixada que falta: {', '.join(falta)}" if falta else ""))
    return fixadas


def ler_chave(arquivo: Path) -> str:
    texto = arquivo.read_text(encoding="ascii", errors="replace")
    if INICIO_PRIVADA in texto or "PRIVATE KEY" in texto:
        raise Recusa(f"{arquivo} tem CHAVE PRIVADA. Apague o arquivo, não commite, e exporte só a pública "
                     "(gpg --armor --export <impressão digital>).")
    if texto.count(INICIO_PUBLICA) != 1:
        raise Recusa(f"{arquivo} precisa ter exatamente um bloco '{INICIO_PUBLICA}' "
                     "(duas chaves na troca: exporte as duas num gpg --armor --export só)")
    return texto


def _gpg(args: list[str], entrada: bytes) -> bytes:
    if not shutil.which("gpg"):
        raise Recusa("falta o gpg para conferir a chave (pacote gpg)")
    with tempfile.TemporaryDirectory(prefix="gros-gpg.") as casa:
        os.chmod(casa, 0o700)
        r = subprocess.run(["gpg", "--homedir", casa, "--batch", "--no-tty", *args],
                           input=entrada, capture_output=True)
        subprocess.run(["gpgconf", "--homedir", casa, "--kill", "all"], capture_output=True)
    if r.returncode != 0:
        raise Recusa("o gpg não leu a chave: " + r.stderr.decode(errors="replace").strip())
    return r.stdout


def inspecionar(chave: str | bytes, agora: float | None = None, avisar: bool = True) -> list[dict]:
    """As (sub)chaves que podem assinar o repositório. Recusa se nenhuma presta para o apt do 26.04."""
    agora = time.time() if agora is None else agora
    dados = chave.encode() if isinstance(chave, str) else chave
    saida = _gpg(["--with-colons", "--fixed-list-mode", "--show-keys"], dados).decode(errors="replace")
    chaves, ultima, primarias = [], None, []
    for linha in saida.splitlines():
        c = linha.split(":")
        if c[0] in ("pub", "sub"):
            ultima = {"tipo": c[0], "validade": c[1], "bits": int(c[2] or 0), "algo": c[3], "expira": c[6],
                      "capac": c[11], "curva": c[16] if len(c) > 16 else "", "fpr": ""}
            chaves.append(ultima)
        elif c[0] == "fpr" and ultima is not None and not ultima["fpr"]:
            ultima["fpr"] = c[9]
            if ultima["tipo"] == "pub":
                primarias.append(c[9])
    if not primarias:
        raise Recusa("o arquivo não tem chave pública")
    boas = []
    for k in chaves:
        if "s" not in k["capac"] or k["validade"] in ("r", "e", "d", "i"):
            continue
        if k["expira"] and int(k["expira"]) <= agora:
            continue
        if k["algo"] == "1" and k["bits"] < 3072:
            continue
        if k["algo"] == "22" and k["curva"].lower() not in ("ed25519", "ed448"):
            continue
        if k["algo"] not in ("1", "22"):
            continue
        boas.append(k)
    if not boas:
        raise Recusa("nenhuma (sub)chave válida para assinar com ed25519/ed448 ou RSA >= 3072 "
                     "(o apt do 26.04 já avisa sobre RSA 2048; DSA e chave vencida/revogada não servem)")
    for k in boas if avisar else ():
        if k["expira"] and int(k["expira"]) - agora < DIAS_AVISO * 86400:
            dia = time.strftime("%d/%m/%Y", time.gmtime(int(k["expira"])))
            print(f"AVISO: a chave {k['fpr']} do repositório APT vence em {dia}: renove (ADR 0018)", file=sys.stderr)
    return [{"primarias": primarias, **k} for k in boas]


def fonte(endereco: str, ligado: bool, suite: str, fixadas: list[str]) -> str:
    linhas = [
        "# Repositório APT do GROS (ADR 0018). Gerado de distro.conf [apt] pelo gros-archive-keyring.",
        "# A chave em Signed-By só vale para este repositório.",
    ]
    if not ligado:
        linhas.append("# Desligado até o repositório existir; a versão do pacote que o publica tira o Enabled: no.")
    linhas += [
        "Types: deb",
        f"URIs: {endereco}",
        f"Suites: {suite}",
        "Components: main",
        "Architectures: amd64",
        f"Signed-By: {CHAVE_SISTEMA}",
    ]
    if not ligado:
        linhas.append("Enabled: no")
    if fixadas:                                      # o mesmo campo das fontes do gros-repos (ADR 0007)
        linhas.append("X-Gros-Impressao: " + ", ".join(fixadas))
    return "\n".join(linhas) + "\n"


def preparar(saida: Path, raiz: Path) -> bool:
    arquivo = caminho_chave(raiz)
    destino = Path(saida) / NOME
    if destino.exists():
        shutil.rmtree(destino)
    if not arquivo.exists():
        print(f"AVISO: {NOME} NÃO montado: falta {arquivo} — a chave pública do repositório APT do GROS, "
              "que o Gustavo exporta (ADR 0018). Os outros pacotes saem normalmente.", file=sys.stderr)
        return False
    conferir(inspecionar(ler_chave(arquivo))[0]["primarias"], raiz, arquivo)
    conf_apt(raiz)
    destino.mkdir(parents=True)
    shutil.copyfile(AQUI / "control.modelo", destino / "control")
    for s in ("postinst", "postrm"):
        shutil.copyfile(AQUI / s, destino / s)
        (destino / s).chmod(0o755)
    (destino / "montar").write_text(
        "#!/bin/bash\n"
        f"# gerado por packages/{NOME}/chave.py preparar (não vai para o .deb)\n"
        f'exec python3 "$2/packages/{NOME}/chave.py" montar "$1" "$2"\n', encoding="utf-8")
    return True


def montar(pacote: Path, raiz: Path) -> None:
    anel_bin = _gpg(["--dearmor"], ler_chave(caminho_chave(raiz)).encode())
    # confere o binário que vai no pacote, não só o texto de onde ele saiu (o aviso de vencimento já saiu no preparar)
    fixadas = conferir(inspecionar(anel_bin, avisar=False)[0]["primarias"], raiz, caminho_chave(raiz))
    endereco, ligado, suite = conf_apt(raiz)
    anel = Path(pacote) / CHAVE_SISTEMA.lstrip("/")
    anel.parent.mkdir(parents=True, exist_ok=True)
    anel.write_bytes(anel_bin)
    src = Path(pacote) / FONTE_SISTEMA.lstrip("/")
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(fonte(endereco, ligado, suite, fixadas), encoding="utf-8")


def chaveiro_do_deb(deb: Path) -> bytes:
    r = subprocess.run(["dpkg-deb", "--fsys-tarfile", str(deb)], capture_output=True)
    if r.returncode != 0:
        raise Recusa(f"{deb} não é um .deb válido")
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
        try:
            f = t.extractfile("." + CHAVE_SISTEMA)
        except KeyError:
            f = None
        if f is None:
            raise Recusa(f"{deb} não tem {CHAVE_SISTEMA}")
        return f.read()


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 3 and argv[0] == "preparar":
            preparar(Path(argv[1]), Path(argv[2]))
        elif len(argv) == 3 and argv[0] == "montar":
            montar(Path(argv[1]), Path(argv[2]))
        elif len(argv) == 2 and argv[0] == "fonte":
            raiz = Path(argv[1])
            arquivo = caminho_chave(raiz)
            if arquivo.exists():
                conferir(inspecionar(ler_chave(arquivo))[0]["primarias"], raiz, arquivo)
            sys.stdout.write(fonte(*conf_apt(raiz), impressoes_fixadas(raiz)))
        elif len(argv) == 2 and argv[0] == "impressoes":
            for fpr in impressoes_fixadas(Path(argv[1])):
                print(fpr)
        elif len(argv) == 3 and argv[0] in ("conferir", "conferir-deb"):
            arquivo = Path(argv[1])
            try:
                dados = chaveiro_do_deb(arquivo) if argv[0] == "conferir-deb" else arquivo.read_bytes()
            except OSError as e:
                raise Recusa(f"não li {arquivo}: {e}") from e
            fixadas = conferir(inspecionar(dados, avisar=False)[0]["primarias"], Path(argv[2]), arquivo)
            print(f"{NOME}: chave confere: {', '.join(fixadas)}")
        else:
            print(__doc__.strip(), file=sys.stderr)
            return 2
    except Recusa as e:
        print(f"{NOME}: ERRO: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
