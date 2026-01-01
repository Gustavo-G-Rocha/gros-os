"""gros dev arduino preparar|status: placas Arduino AVR, ESP32 e Heltec e as bibliotecas LoRa, prontas sem rede (ADR 0027).

Os arquivos ficam uma vez só em /opt/gros/arduino (do root). Cada conta recebe, no lugar em que o arduino-cli e a
Arduino IDE 2 já procuram (~/.arduino15 e ~/Arduino/libraries), uma pasta dela por versão de placa, ferramenta e
biblioteca, só com atalhos para o conteúdo. Assim nada precisa de configuração, e a pessoa continua podendo instalar,
atualizar e remover pelos próprios programas: remover um dos nossos só apaga os atalhos. A pasta é de verdade, e não um
atalho ela mesma, porque o arduino-cli se recusa a remover e a atualizar uma placa cuja pasta é um atalho para fora
("not managed by package manager"). Contas novas recebem tudo pelo /etc/skel.

Versões, endereços e SHA-256: /usr/share/gros/arduino/*.json (tools/arduino-fixar.py).
"""
import hashlib
import json
import os
import pwd
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

gros = None
SISTEMAS = ("x86_64-linux-gnu", "x86_64-pc-linux-gnu")


class Falhou(Exception):
    pass


def raiz():
    return gros.ajuste("GROS_ARDUINO", "/opt/gros/arduino")


def modelo():
    return gros.ajuste("GROS_SKEL", "/etc/skel")


def indice(nome):
    caminho = os.path.join(gros.ajuste("GROS_SHARE", "/usr/share/gros"), "arduino", nome)
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def itens():
    """[(rótulo, pasta relativa a raiz(), recurso {url, checksum, size}, índice do pacote ou None)] do que é instalado."""
    saida = []
    pacotes = {p["name"]: p for p in indice("package_index.json")["packages"]}

    def da_placa(dono, plataforma):
        """O installed.json que o arduino-cli grava: a placa e as ferramentas dela, para valer sem índice nenhum."""
        so = {}
        for d in plataforma.get("toolsDependencies", []):
            t = next(t for t in pacotes[d["packager"]]["tools"] if (t["name"], t["version"]) == (d["name"], d["version"]))
            so.setdefault(d["packager"], []).append(t)
        so.setdefault(dono, [])
        return {"packages": [{**pacotes[n], "platforms": [plataforma] if n == dono else [], "tools": ts}
                             for n, ts in so.items()]}

    for nome, p in pacotes.items():
        for x in p["platforms"]:
            saida.append((f"{nome}:{x['architecture']} {x['version']}",
                          f"packages/{nome}/hardware/{x['architecture']}/{x['version']}", x, da_placa(nome, x)))
        for t in p["tools"]:
            s = next(s for s in t["systems"] if s["host"] in SISTEMAS)
            saida.append((f"{nome}:{t['name']} {t['version']}", f"packages/{nome}/tools/{t['name']}/{t['version']}", s, None))
    for b in indice("library_index.json")["libraries"]:
        pasta = re.sub(r"[^A-Za-z0-9._-]", "_", b["name"])       # o mesmo nome que o arduino-cli daria
        saida.append((f"biblioteca {b['name']} {b['version']}", f"libraries/{pasta}/{b['version']}", b, None))
    return saida


# ------------------------------------------------------------------ pasta do sistema (root)

def baixar(recurso, cache):
    """Baixa para o cache e devolve o caminho; só passa quem tem o tamanho e o SHA-256 fixados."""
    alg, soma = recurso["checksum"].split(":")
    if alg != "SHA-256":
        raise Falhou(f"soma que não é SHA-256: {recurso['url']}")
    destino = os.path.join(cache, soma[:12] + "-" + os.path.basename(recurso["url"]))

    def confere(caminho):
        with open(caminho, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == soma
    if os.path.exists(destino) and confere(destino):
        return destino
    erro = ""
    for _ in range(3):
        try:
            with urllib.request.urlopen(recurso["url"], timeout=60) as r, open(destino + ".parte", "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        except OSError as e:
            erro = f"não baixou: {e}"
            continue
        if confere(destino + ".parte"):
            os.replace(destino + ".parte", destino)
            return destino
        erro = "o arquivo baixado não bate com o SHA-256 fixado"
    if os.path.exists(destino + ".parte"):
        os.unlink(destino + ".parte")
    raise Falhou(f"{recurso['url']}: {erro}")


def abrir(arquivo, pasta):
    """Abre tar ou zip. Nada sai da pasta: o filtro "data" do tarfile e, no zip, a conferência daqui."""
    if not zipfile.is_zipfile(arquivo):
        with tarfile.open(arquivo) as t:
            t.extractall(pasta, filter="data")
        return
    atalhos = []
    with zipfile.ZipFile(arquivo) as z:
        for i in z.infolist():
            modo = i.external_attr >> 16
            if modo & 0o170000 == 0o120000:
                atalhos.append((i.filename, z.read(i).decode()))
                continue
            feito = z.extract(i, pasta)          # tira "/" e ".." do nome
            if modo & 0o111 and os.path.isfile(feito):
                os.chmod(feito, 0o755)
    base = os.path.realpath(pasta)
    for nome, alvo in atalhos:                   # por último: nenhum arquivo é escrito através de um atalho
        aqui = os.path.join(base, nome)
        if not os.path.realpath(os.path.join(os.path.dirname(aqui), alvo)).startswith(base + os.sep) \
                or not os.path.realpath(os.path.dirname(aqui)).startswith(base):
            raise Falhou(f"{arquivo}: atalho para fora da pasta ({nome})")
        os.symlink(alvo, aqui)


def instalar_sistema(cache):
    base = raiz()
    os.makedirs(base, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    lista = itens()
    faltam = [i for i in lista if not os.path.isdir(os.path.join(base, i[1]))]
    if faltam:
        livre = shutil.disk_usage(base).free
        # o que se baixa mais o que sai de dentro: 2,6 GB viram 8,5 GB (ADR 0027)
        folga = 4.5 * sum({i[2]["checksum"]: int(i[2]["size"]) for i in faltam}.values())
        if livre < folga:
            raise Falhou(f"pouco espaço em {base}: preciso de {folga / 1e9:.1f} GB livres e há {livre / 1e9:.1f} GB")
    # o que já está no lugar, por soma: Espressif e Heltec usam o mesmo compilador, que não vai duas vezes para o disco
    por_soma = {}
    for _, rel, recurso, _ in lista:
        if os.path.isdir(os.path.join(base, rel)):
            por_soma.setdefault(recurso["checksum"], rel)
    for n, (rotulo, rel, recurso, installed) in enumerate(faltam, 1):
        print(f"[{n}/{len(faltam)}] {rotulo} ({int(recurso['size']) / 1e6:.0f} MB)", flush=True)
        final = os.path.join(base, rel)
        os.makedirs(os.path.dirname(final), exist_ok=True)
        if os.path.islink(final):                # apontava para uma versão que saiu
            os.unlink(final)
        igual = por_soma.get(recurso["checksum"])
        if igual and installed is None:
            os.symlink(os.path.relpath(os.path.join(base, igual), os.path.dirname(final)), final)
            continue
        arquivo = baixar(recurso, cache)
        novo = tempfile.mkdtemp(prefix=".novo-", dir=base)
        try:
            abrir(arquivo, novo)
            dentro = os.listdir(novo)
            if len(dentro) != 1:
                raise Falhou(f"{rotulo}: o arquivo devia ter uma pasta só, tem {len(dentro)}")
            if installed is not None:
                with open(os.path.join(novo, dentro[0], "installed.json"), "w", encoding="utf-8") as f:
                    json.dump(installed, f, ensure_ascii=False)
            for pasta, _, arqs in os.walk(novo):     # todo mundo lê, só o root escreve
                os.chmod(pasta, 0o755)
                for a in arqs:
                    c = os.path.join(pasta, a)
                    if not os.path.islink(c):
                        os.chmod(c, 0o755 if os.stat(c).st_mode & 0o111 else 0o644)
            os.rename(os.path.join(novo, dentro[0]), final)      # aparece inteiro ou não aparece
        finally:
            shutil.rmtree(novo, ignore_errors=True)
        por_soma[recurso["checksum"]] = rel
    # versões que saíram da lista (depois de uma atualização do GROS)
    querem = {os.path.join(base, rel) for _, rel, _, _ in lista}
    ha = versoes(base) + [v for b in filhos(os.path.join(base, "libraries")) for v in filhos(b)]
    sobram = [c for c in ha if c not in querem]
    for c in sobram:
        os.unlink(c) if os.path.islink(c) else shutil.rmtree(c)
    if sobram and faltando(lambda rel: os.path.join(base, rel)):
        return instalar_sistema(cache)           # uma ferramenta repetida apontava para a que acabou de sair
    if not os.path.ismount(cache):               # montada de fora (ISO, testes): quem montou decide
        shutil.rmtree(cache, ignore_errors=True)


def filhos(pasta):
    try:
        return [os.path.join(pasta, n) for n in sorted(os.listdir(pasta)) if not n.startswith(".")]
    except OSError:
        return []


def versoes(base):
    """Pastas de cada versão de placa e de ferramenta dentro de base/packages."""
    return [v for pacote in filhos(os.path.join(base, "packages")) for tipo in ("hardware", "tools")
            for nome in filhos(os.path.join(pacote, tipo)) for v in filhos(nome)]


# ------------------------------------------------------------------ atalhos de cada conta

def lugar(casa, rel):
    if rel.startswith("libraries/"):             # na conta, a pasta da biblioteca não leva a versão
        return os.path.join(casa, "Arduino", os.path.dirname(rel))
    return os.path.join(casa, ".arduino15", rel)


def nossos(pasta):
    """Os atalhos do GROS dentro da pasta."""
    try:
        return [e.path for e in os.scandir(pasta) if e.is_symlink() and os.readlink(e.path).startswith(raiz() + "/")]
    except OSError:
        return []


def ligar(casa):
    """Põe os atalhos em `casa`. O que a pessoa tem (pasta dela, índice baixado por ela) nunca é tocado."""
    for _, rel, _, _ in itens():
        alvo, aqui = os.path.join(raiz(), rel), lugar(casa, rel)
        if not os.path.isdir(alvo):
            continue
        meus = nossos(aqui)
        if os.path.lexists(aqui) and (os.path.islink(aqui) or not os.path.isdir(aqui) or len(meus) < len(os.listdir(aqui))):
            continue                             # é da pessoa, ou tem coisa dela ali dentro
        if "/hardware/" in rel and any(os.path.isfile(os.path.join(v, "boards.txt")) and not nossos(v)
                                       for v in filhos(os.path.dirname(aqui))):
            continue                             # ela instalou outra versão desta placa: a mais nova das duas venceria
        for c in meus:
            os.unlink(c)
        os.makedirs(aqui, exist_ok=True)
        for nome in os.listdir(alvo):
            os.symlink(os.path.join(alvo, nome), os.path.join(aqui, nome))
    # atalhos nossos para versões que não existem mais
    for pasta in [*versoes(os.path.join(casa, ".arduino15")), *filhos(os.path.join(casa, "Arduino", "libraries"))]:
        mortos = [c for c in nossos(pasta) if not os.path.exists(c)]
        for c in mortos:
            os.unlink(c)
        if mortos and not os.listdir(pasta):
            os.rmdir(pasta)
    # sem estes dois arquivos os programas exigem internet na primeira vez. A data antiga faz os dois baixarem a lista
    # completa na primeira busca com rede.
    for nome in ("package_index.json", "library_index.json"):
        aqui = os.path.join(casa, ".arduino15", nome)
        if not os.path.lexists(aqui):
            with open(aqui, "w", encoding="utf-8") as f:
                json.dump(indice(nome), f, ensure_ascii=False)
            os.utime(aqui, (946684800, 946684800))


# ------------------------------------------------------------------ comando

def faltando(base_de):
    return [rotulo for rotulo, rel, _, _ in itens() if not os.path.isdir(base_de(rel))]


def tem_alguma(pasta):
    return os.path.isdir(pasta) and any(os.path.exists(os.path.join(pasta, n)) for n in os.listdir(pasta))


def cmd(a):
    casa = pwd.getpwuid(os.geteuid()).pw_dir if not gros.TESTE else os.environ["HOME"]
    no_sistema = faltando(lambda rel: os.path.join(raiz(), rel))
    root = os.geteuid() == 0
    if a.acao == "status":
        for rotulo, rel, _, _ in itens():
            print(f"{'ok   ' if rotulo not in no_sistema else 'FALTA'} {rotulo}")
        # na conta basta haver alguma versão da placa e da biblioteca: a pessoa pode ter atualizado a dela
        na_conta = [] if root else [r for r, rel, _, _ in itens() if "/tools/" not in rel and not tem_alguma(
            os.path.dirname(lugar(casa, rel)) if "/hardware/" in rel else lugar(casa, rel))]
        if no_sistema or na_conta:
            print("para instalar e ligar na sua conta: gros dev arduino preparar")
        else:
            print(f"tudo pronto em {raiz()}" + ("" if root else " e ligado na sua conta"))
        sys.exit(1 if no_sistema or na_conta else 0)
    try:
        if root or gros.TESTE:
            os.umask(0o022)                      # todas as contas leem o que vai para /opt e /etc/skel
            instalar_sistema(gros.ajuste("GROS_ARDUINO_CACHE", "/var/cache/gros/arduino"))
            ligar(modelo())
            if root:
                print("pronto para as contas novas. Quem já tem conta roda, sem sudo: gros dev arduino preparar")
                return
        elif no_sistema or not os.path.isdir(lugar(modelo(), itens()[0][1])):
            print("baixando cerca de 2,5 GB (só na primeira vez); a senha é para gravar em /opt")
            if gros.rodar([gros.SUDO, "/usr/bin/gros", "dev", "arduino", "preparar"]).returncode != 0:
                sys.exit(1)
        ligar(casa)
    except (Falhou, OSError) as e:
        gros.erro(str(e))
    print("pronto: Arduino, ESP32 e Heltec compilam nesta conta, no arduino-cli e na Arduino IDE, até sem internet.")


def registrar(sub, principal):
    global gros
    gros = principal
    p = sub.add_parser("arduino", help="placas Arduino, ESP32 e Heltec e bibliotecas LoRa, sem configurar nada")
    p.add_argument("acao", choices=["preparar", "status"])
    p.set_defaults(f=cmd)
    return ["arduino"]
