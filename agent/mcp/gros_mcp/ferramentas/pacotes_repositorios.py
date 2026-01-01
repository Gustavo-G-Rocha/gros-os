"""De onde vêm os programas: ver as fontes e preparar uma nova (plano 5.5, `repositorio_*`; ADR 0050).

Fonte nova é decisão do dono (piso): aqui a chave é baixada e conferida, a fonte e a preferência são escritas e o próprio apt lê o
repositório numa pasta à parte. Nada entra no /etc/apt: fica uma pendência com o comando que instala os três arquivos. O portão nega
`repositorio_adicionar` antes de ela rodar no nível 3; `repositorio_propor` faz a mesma preparação e funciona nele.
"""
from __future__ import annotations

import fnmatch
import functools
import glob
import hashlib
import os
import re
import shutil
import ssl
import tempfile
import time
import types
import urllib.parse
import urllib.request

from .. import config, executar, portao
from ..registro import ErroFerramenta, ferramenta, lista, texto
from . import _admin as adm
from . import _comum as c
from .pacotes import apt_policy, origem, protegido

LIMITE_CHAVE = 1_000_000
AVISO = "# Preparado pelo Claude (gros-mcp) e instalado pelo dono"
# Roda como root na mão do dono: copia para uma pasta do root, confere a soma do que FOI PREPARADO e só então instala.
INSTALAR = ('set -e; t=$(mktemp -d); trap "rm -rf $t" EXIT; cp "$1/chave" "$1/fonte" "$1/preferencia" "$t"; cd "$t"; '
            '[ "$(cat chave fonte preferencia | sha256sum | cut -c1-64)" = "$2" ] || { echo "os arquivos mudaram: nada foi instalado"; exit 1; }; '
            'install -D -m 644 chave "$3"; install -m 644 preferencia "/etc/apt/preferences.d/$4"; '
            'install -m 644 fonte "/etc/apt/sources.list.d/$4.sources"; apt-get update')


@functools.cache
def _fontes():
    """O programa do gros-repos, que já sabe ler fonte do apt e chave OpenPGP. Não tem .py no nome, por isso o caminho comprido."""
    arq = ("/usr/lib/gros/repos/fontes" if config.INSTALADO
           else os.path.join(config.AQUI, "..", "..", "..", "packages", "gros-repos", "raiz", "usr", "lib", "gros", "repos", "fontes"))
    m = types.ModuleType("gros_fontes")
    try:
        with open(arq, encoding="utf-8") as f:
            exec(compile(f.read(), arq, "exec"), m.__dict__)  # noqa: S102 — arquivo do root, do pacote gros-repos
    except OSError:
        raise ErroFerramenta("o pacote gros-repos não está instalado") from None
    return m


def _sem_senha(url: str) -> str:
    """Tira o usuário e a senha do endereço, também do que já veio sem o "https://" (o normalizar() do gros-repos corta)."""
    return re.sub(r"(?<!\S)([A-Za-z0-9+.-]*://)?[^/\s]*@", r"\1***@", url)


# ---------------------------------------------------------------- listar

def _fornecedores(f) -> list[dict]:
    sistema, saida = f.fontes_do_sistema(), []
    for r in f.repos_do_gros():
        s, e = f.situacao(r, sistema), r["e"]
        if s["ligado"]:
            porque = f"ligado, e repetido em {f.nomes(s['fora_por'] + s['so_fonte'])}" if s["fora_por"] or s["so_fonte"] else None
        elif s["fora_por"]:
            porque = "quem traz é " + f.nomes(s["fora_por"])
        elif s["admin"]:
            porque = f.aviso_quebrado(r) if s["quebrado"] else "desligado por quem administra o PC, em " + f.mostrar(r["link"])
        elif s["so_fonte"]:
            porque = f.aviso_so_fonte(s)
        else:
            porque = "chave não confere: " + s["msg"] if s["chave"] == "erro" else "desligado; o dono liga com: sudo gros repos sincronizar"
        saida.append({"nome": r["nome"], "de_quem": e.get("x-gros-fornecedor"), "url": e.get("uris"), "suite": e.get("suites"),
                      "ligado": s["ligado"], "chave_ok": s["chave"] != "erro", **({"porque": porque} if porque else {}),
                      **({"chave": s["msg"]} if s["chave"] == "aviso" else {})})
    return saida


def _dono_do_arquivo(ctx, arq: str) -> str:
    r = ctx.rodar(["dpkg", "-S", "--", arq], timeout=20)
    return "pacote " + r.out.split(":")[0] if r.ok and ":" in r.out else "acrescentado à mão ou por um instalador"


def _outras(ctx, f) -> list[dict]:
    """Todas as fontes do /etc/apt que não são os links do gros-repos, inclusive as desligadas e os arquivos que o apt não lê."""
    saida = []
    for arq in [f.caminho(f.SOURCES_LIST), *sorted(glob.glob(os.path.join(f.caminho(f.LISTA_D), "*")))]:
        nome, t = os.path.basename(arq), c.ler(arq)
        if f.nosso_link(arq) or not t:
            continue
        item = {"arquivo": f.mostrar(arq)}
        if arq != f.caminho(f.SOURCES_LIST) and (not nome.endswith((".list", ".sources")) or not f.NOME_VALIDO.match(nome)):
            saida.append({**item, "ligado": False, "porque": "o apt não lê arquivo com este nome"})
            continue
        if nome.endswith(".sources"):
            partes = [{"url": e.get("uris", ""), "suite": e.get("suites", ""), "tipos": e.get("types", ""), "ligado": f.ativa(e),
                       "assinatura": "chave embutida" if "\n" in e.get("signed-by", "") else e.get("signed-by") or None,
                       "sem_conferir": e.get("trusted", "").lower() in ("yes", "true", "1")} for e in f.ler_deb822(t, estrito=False)]
        else:
            partes = [{"url": url, "suite": suite, "tipos": " ".join(sorted(x["tipos"])), "ligado": True, "assinatura": x["chave"] or None,
                       "sem_conferir": bool(re.search(r"\[[^\]]*trusted=yes", t))} for x in f.entradas_lista(t) for url, suite in sorted(x["pares"])]
        dono = _dono_do_arquivo(ctx, item["arquivo"]) if partes else ""
        for p in partes:
            de = origem(p["url"].split()[0] if p["url"].split() else "")
            p["url"] = _sem_senha(p["url"])
            p["de_quem"] = {"ubuntu": "Ubuntu", "gros": "GROS", "outro": "terceiro"}.get(de, de)
            if not p["ligado"]:
                p["porque"] = "o próprio arquivo diz Enabled: no"
            if p.pop("sem_conferir"):
                p["atencao"] = "o apt aceita esta fonte sem conferir a assinatura"
            saida.append({**item, "quem_pos": dono, **p})
    return saida


def _flatpak(ctx) -> list[dict]:
    r = ctx.rodar(["flatpak", "remotes", "--show-disabled", "--columns=name,url,options"], timeout=20)
    saida = []
    for linha in r.out.splitlines() if r.ok else []:
        p = [x.strip() for x in linha.split("\t")]
        if len(p) >= 2 and p[1].startswith(("http", "oci", "file")):
            op = p[2].split(",") if len(p) > 2 else []
            saida.append({"nome": p[0], "url": _sem_senha(p[1]), "ligado": "disabled" not in op, "de": "conta do dono" if "user" in op else "sistema",
                          **({"atencao": "não confere assinatura"} if "no-gpg-verify" in op else {})})
    return saida


@ferramenta("repositorio_listar", "Fontes de programas",
            "Todas as fontes de programas: os fornecedores do GROS (ROS, Claude, Firefox, VS Code), as outras do apt e os remotos do Flatpak, com de "
            "quem é cada uma, se está ligada, por que está fora e se a chave confere.", "leitura")
def repositorio_listar(a, ctx):
    f = _fontes()
    return {"fornecedores": _fornecedores(f), "outras_do_apt": _outras(ctx, f), "flatpak": _flatpak(ctx)}


# ---------------------------------------------------------------- preparar

class _SoHttps(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise ErroFerramenta(f"a chave foi redirecionada para fora de https: {_sem_senha(newurl)[:200]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _baixar(url: str) -> tuple[bytes, str]:
    """(conteúdo, endereço final)"""
    motivo = adm.recusa_do_portao(["curl", "-fsSL", url], os.path.expanduser("~"))        # o mesmo que o portão diria do curl
    if motivo:
        raise ErroFerramenta(f"recusado: {motivo}")
    abrir = urllib.request.build_opener(_SoHttps, urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=config.var("GROS_REPOS_CA"))))
    try:
        with abrir.open(urllib.request.Request(url, headers={"User-Agent": "gros-mcp"}), timeout=20) as r:
            dados, final = r.read(LIMITE_CHAVE + 1), r.geturl()
    except (OSError, ValueError) as e:                     # URLError e HTTPError são OSError
        raise ErroFerramenta(f"não consegui baixar a chave de {url}: {e}") from None
    if len(dados) > LIMITE_CHAVE:
        raise ErroFerramenta("isto não é uma chave de repositório: passa de 1 MB")
    return dados, final


def conferir_chave(f, dados: bytes, impressao: str) -> dict:
    """A única chave do arquivo, se for a informada e ainda valer."""
    try:
        ks = f.chaves(dados)
        etiquetas = {tag for tag, _ in f.pacotes(f.desarmorar(dados))}
    except (ValueError, IndexError) as e:
        raise ErroFerramenta(f"o que veio não é uma chave pública OpenPGP ({e})") from None
    if etiquetas & {5, 7}:
        raise ErroFerramenta("o arquivo traz uma chave privada: não uso")
    achadas = [k["impressao"] for k in ks]
    if achadas != [impressao]:
        raise ErroFerramenta(f"a impressão digital não confere: esperava {impressao}, veio {', '.join(achadas) or 'nenhuma'}. Não preparei nada")
    k = ks[0]
    if k["revogada"] or k["expira"] and k["expira"] <= time.time():
        raise ErroFerramenta("a chave foi revogada ou já venceu")
    return k


def _o_apt_le(ctx, nome: str, fonte: str, chave: str, pacotes: list[str]) -> list[str]:
    """O apt de verdade, como usuário e numa pasta à parte, baixa e confere a assinatura do repositório. Devolve o que ele tem dos pedidos."""
    d = tempfile.mkdtemp(prefix="gros-apt-")
    try:
        for p in ("partes", "estado/lists/partial", "cache/archives/partial"):
            os.makedirs(os.path.join(d, p))
        for arq, t in {"partes/nova.sources": re.sub(r"(?m)^Signed-By: .*$", "Signed-By: " + chave, fonte), "dpkg": "", "conf": "".join(
                f'{k} "{v}";\n' for k, v in {
                    "Dir::Etc::Parts": "/dev/null", "Dir::Etc::Main": "/dev/null", "Dir::Etc::SourceList": "/dev/null",
                    "Dir::Etc::SourceParts": d + "/partes", "Dir::Etc::PreferencesParts": "/dev/null", "Dir::State": d + "/estado",
                    "Dir::State::Lists": d + "/estado/lists", "Dir::State::status": d + "/dpkg", "Dir::Cache": d + "/cache",
                    "APT::Update::Error-Mode": "any", "Acquire::Languages": "none", "Acquire::Retries": "1"}.items())}.items():
            with open(os.path.join(d, arq), "w", encoding="utf-8") as f:
                f.write(t)
        env = {"APT_CONFIG": d + "/conf"}
        r = ctx.rodar(["apt-get", "-q", "update"], timeout=90, env_extra=env)
        if not r.ok:
            raise ErroFerramenta(f"o apt não aceita este repositório (endereço errado, sem assinatura ou assinado por outra chave): {r.resumo_erro(4)}")
        tem = ctx.rodar(["apt-cache", "pkgnames"], timeout=30, env_extra=env, limite=8_000_000).out.split()
    finally:
        shutil.rmtree(d, ignore_errors=True)
    achados = sorted({n for n in tem if any(fnmatch.fnmatchcase(n, p) for p in pacotes)})
    if not achados:
        raise ErroFerramenta(f"o repositório é legítimo, mas não tem {', '.join(pacotes)}. Alguns dos que ele tem: {', '.join(sorted(tem)[:20])}")
    return achados


def _nao_repetir(f, nome: str, url: str, suite: str) -> None:
    alvo, host = f.normalizar(url), urllib.parse.urlsplit(url).hostname
    do_gros = [(r["nome"], f.pares_deb822(r["e"])) for r in f.repos_do_gros()]
    do_sistema = [(f.mostrar(arq), {p for x in entradas for p in x["pares"]}) for arq, entradas in f.fontes_do_sistema()]
    for onde, pares in do_gros + do_sistema:
        if (alvo, suite) in pares:
            raise ErroFerramenta(f"este repositório já está configurado: {onde}. Duas vezes, o apt para")
        if any(p.split("/")[0].split(":")[0] == host for p, _ in pares):
            raise ErroFerramenta(f"{host} já serve outro repositório ({onde}), e a preferência que eu escreveria valeria para os dois. Este o dono "
                                 "configura à mão")
    if os.path.lexists(f.caminho(f"{f.LISTA_D}/{nome}.sources")):
        raise ErroFerramenta(f"já existe {f.LISTA_D}/{nome}.sources: use outro nome")


def _preparar(a, ctx) -> dict:
    nome, url, suite, pacotes = a["nome"], a["url"], a["suite"], a["pacotes"]
    if nome.startswith("gros"):
        raise ErroFerramenta("nome reservado para as fontes do GROS")
    impressao = a["impressao"].replace(" ", "").upper()
    if len(impressao) not in (40, 64):
        raise ErroFerramenta("a impressão digital tem 40 ou 64 dígitos: pegue a inteira na página do fornecedor, não o id curto")
    travas = [p for p in pacotes if protegido(p) or re.match(r"[*?]", p) or p.startswith("gros-")
              or any(fnmatch.fnmatchcase(t, p) for t in portao.pacotes_trava())]
    if travas:
        raise ErroFerramenta(f"recusado: {', '.join(travas)} alcança pacote do sistema ou das travas. Liste só os programas que você quer de lá")
    f = _fontes()
    _nao_repetir(f, nome, url, suite)
    dados, veio_de = _baixar(a["chave_url"])
    k = conferir_chave(f, dados, impressao)
    pasta = adm.estado("repositorios", nome)
    ext = "asc" if b"-----BEGIN PGP" in dados else "gpg"
    destino = f"/etc/apt/keyrings/{nome}.{ext}"
    fonte = "\n".join([AVISO, "Types: deb", f"URIs: {url}", f"Suites: {suite}",
                       *([] if suite.endswith("/") else ["Components: " + " ".join(a["componentes"])]), "Architectures: amd64",
                       f"Signed-By: {destino}", ""])
    host = urllib.parse.urlsplit(url).hostname
    preferencia = "\n".join([AVISO, "# Deste endereço só entram os pacotes listados: o resto nunca é instalado nem troca o do Ubuntu.",
                             "Package: *", f"Pin: origin {host}", "Pin-Priority: -1", "",
                             "Package: " + " ".join(pacotes), f"Pin: origin {host}", "Pin-Priority: 500", ""])
    if ctx.ferramenta.escreve:
        ctx.antes_de_mudar(f"prepara {pasta} (nada no /etc/apt)")
    adm.gravar(os.path.join(pasta, "chave"), dados)
    adm.gravar(os.path.join(pasta, "chave." + ext), dados)              # o apt escolhe o leitor da chave pelo nome
    achados = _o_apt_le(ctx, nome, fonte, os.path.join(pasta, "chave." + ext), pacotes)
    adm.gravar(os.path.join(pasta, "fonte"), fonte)
    adm.gravar(os.path.join(pasta, "preferencia"), preferencia)
    troca = [n for n, p in apt_policy(ctx, achados[:40]).items() if p["origem"] == "ubuntu"]
    soma = hashlib.sha256(dados + fonte.encode() + preferencia.encode()).hexdigest()
    comando = ["sudo", "sh", "-c", INSTALAR, "gros-repositorio", pasta, soma, destino, nome]
    pid = ctx.pendencia(f"acrescentar o repositório {nome} ({host}) para instalar {', '.join(pacotes)}. Chave conferida, de {_sem_senha(veio_de)[:150]}"
                        + (f". ATENÇÃO: troca pacote do Ubuntu: {', '.join(troca[:10])}" if troca else ""), nome, [comando])
    return {"nome": nome, "pendencia": pid, "chave": {"impressao": impressao, "de_quem": k["uids"][:3], "baixada_de": _sem_senha(veio_de)},
            "fonte": fonte, "preferencia": preferencia, "pacotes_achados": achados[:60], "troca_do_ubuntu": troca,
            "comando_para_o_dono": executar.comando_legivel(comando),
            "para_tirar_depois": f"sudo rm {destino} /etc/apt/preferences.d/{nome} /etc/apt/sources.list.d/{nome}.sources && sudo apt update",
            "resumo": f"repositório {nome} preparado; falta o dono rodar o comando"}


CAMPOS = {"nome": texto("Nome curto para os arquivos (ex.: docker).", r"^[a-z][a-z0-9-]*$", minimo=2, maximo=40),
          "url": texto("Endereço do repositório (o URIs da fonte).", r"^https?://[A-Za-z0-9][A-Za-z0-9.-]*(:\d+)?(/[A-Za-z0-9._~+/-]*)?$", maximo=200),
          "suite": texto("Suite (ex.: resolute, stable, ou ./ no repositório plano).", r"^[A-Za-z0-9.][A-Za-z0-9./_-]*$", maximo=80),
          "componentes": lista("Componentes (sem efeito no repositório plano).", texto("Componente.", r"^[a-z0-9][a-z0-9._/-]*$", maximo=40), 1, 6)
          | {"default": ["main"]},
          "chave_url": texto("Endereço https da chave pública, na página oficial do fornecedor.", r"^https://[^\s\"'\\@]+$", maximo=300),
          "impressao": texto("Impressão digital completa da chave, como o fornecedor a publica.",
                             r"^[0-9A-Fa-f]{4}[0-9A-Fa-f ]{35,90}$", minimo=40, maximo=90),
          "pacotes": lista("Os programas que virão de lá (aceita * no fim). O resto do repositório fica bloqueado.",
                           texto("Nome do pacote.", r"^[a-z0-9][a-z0-9+.-]+\*?$", maximo=80), 1, 20)}
OBRIGATORIOS = ["nome", "url", "suite", "chave_url", "impressao", "pacotes"]


@ferramenta("repositorio_propor", "Preparar um repositório novo",
            "Prepara uma fonte nova do apt: baixa a chave, compara com a impressão digital informada, monta a fonte com Signed-By e com tudo o que não "
            "foi pedido bloqueado, e faz o apt lê-la numa pasta à parte. Não liga nada: deixa pendência com o comando para o dono. Recusa fonte sem "
            "assinatura. Procure antes no Ubuntu, no Flathub e nos fornecedores já ligados.", "outro", CAMPOS, OBRIGATORIOS, timeout=150, rede=True)
def repositorio_propor(a, ctx):
    return _preparar(a, ctx)


@ferramenta("repositorio_adicionar", "Acrescentar um repositório",
            "O mesmo que repositorio_propor, e também só prepara: quem acrescenta fonte de programas é o dono. No nível 3 use repositorio_propor.",
            "piso", CAMPOS, OBRIGATORIOS, timeout=150, rede=True)
def repositorio_adicionar(a, ctx):
    return _preparar(a, ctx)
