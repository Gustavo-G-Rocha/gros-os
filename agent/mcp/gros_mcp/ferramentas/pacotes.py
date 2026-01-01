"""Pacotes: buscar, informar, instalar, remover (plano 5.5, "Pacotes"; canais pela ordem do ADR 0001).

Instalar/remover SEMPRE simulam antes (apt-get -s). Recusam se a operação arrastar a remoção de pacote
protegido (base do GROS, travas do agente, kernel, sessão gráfica) e, para qualquer outra remoção em cascata,
exigem que ela venha listada em 'aceitar_remocoes' — o modelo precisa ver e assumir o que vai sair.
Remover também não instala: se o plano de um "remove" traz pacote novo, é recusado.
apt e flatpak nunca são mortos no meio: passou do tempo, a ferramenta volta com em_andamento e o caminho do log.
"""
from __future__ import annotations

import fnmatch
import functools
import glob
import os
import re

from .. import config, portao
from ..registro import ErroFerramenta, booleano, ferramenta, inteiro, lista, texto
from . import _comum as c

# NEEDRESTART_SUSPEND: sem ele o needrestart reiniciaria serviços sozinho no fim do apt
ENV_APT = {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none", "NEEDRESTART_SUSPEND": "1"}
# confdef + confold: conffile que o dono editou fica como está. Sem isso o dpkg pergunta, e sem terminal a
# pergunta vira erro no meio da instalação
APT_OPCOES = ["-q", "-o", "DPkg::Lock::Timeout=300", "-o", "Dpkg::Use-Pty=0",
              "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold"]
PROTEGIDOS_EXATOS = {"apt", "dpkg", "libc6", "base-files", "bash", "coreutils", "dbus", "dbus-broker", "systemd-sysv",
                     "login", "passwd", "util-linux", "python3", "python3-minimal", "init", "sddm", "plasma-desktop",
                     "plasma-workspace", "kwin-wayland", "network-manager", "linux-generic", "linux-image-generic",
                     "openssh-server", "grub-efi-amd64-signed", "grub-pc", "shim-signed", "initramfs-tools", "e2fsprogs"}
PROTEGIDOS_PREFIXO = ("linux-image-", "linux-modules-", "linux-headers-generic")


# todo gros-* é do sistema, menos os metapacotes de área (packages/metapacotes.ini): esses o dono põe e tira
EDICOES = {"gros-full", "gros-lite"}
GROS_DE_AREA = ("gros-dev-*", "gros-eng-*", "gros-extra-*", "gros-embedded", "gros-office", "gros-media", "gros-ciencia",
                "gros-estatistica", "gros-maker", "gros-compat", "gros-claude-desktop", "gros-editor")


def protegido(nome: str) -> bool:
    nome = nome.split(":")[0]
    if nome.startswith("gros-"):
        return not any(fnmatch.fnmatchcase(nome, p) for p in GROS_DE_AREA)
    return nome in PROTEGIDOS_EXATOS or nome in portao.pacotes_trava() or nome.startswith(PROTEGIDOS_PREFIXO)


@functools.cache
def fornecedores() -> tuple[tuple[str, str], ...]:
    """(endereço do repositório, fornecedor) dos arquivos do gros-repos, que são a lista oficial (ADR 0007)."""
    pasta, achados = config.var("GROS_REPOS_DIR", "/usr/share/gros/repos"), []
    for arq in sorted(glob.glob(os.path.join(pasta, "*.sources"))):
        campos = c.rfc822("\n".join(l for l in (c.ler(arq) or "").splitlines() if not l.startswith("#")))
        achados += [(re.sub(r"^\w+://", "", u).rstrip("/").lower() + "/", campos["X-Gros-Fornecedor"])
                    for u in campos.get("URIs", "").split() if campos.get("X-Gros-Fornecedor")]
    return tuple(achados)


def origem(url: str) -> str:
    """De onde vem: local, ubuntu, gros, gros (local), o nome do fornecedor ou outro (um PPA, por exemplo)."""
    u = url.lower()
    if "/var/lib/dpkg/status" in u:
        return "local"
    sem_esquema = re.sub(r"^\w+:/*", "", u).rstrip("/") + "/"
    for inicio, nome in fornecedores():
        if sem_esquema.startswith(inicio):
            return nome
    for chave, nome in (("ubuntu.com", "ubuntu"), ("gros", "gros"), ("file:", "gros (local)")):
        if chave in u:
            return nome
    return "outro"


def ordem_do_canal(origem_: str | None) -> int:
    """A ordem do ADR 0001 dentro do apt: Ubuntu, fornecedor, GROS. Outro repositório não é recomendado."""
    if origem_ == "ubuntu":
        return 0
    if origem_ in {nome for _, nome in fornecedores()}:
        return 1
    return 2 if origem_ in ("gros", "gros (local)") else 9


def indice_vazio() -> bool:
    """A ISO sai sem a lista de pacotes do apt: até o primeiro `apt update`, ele só conhece o que já está instalado.
    Nome que começa com "_" é de repositório local (file:), que não conta."""
    pasta = config.var("GROS_APT_LISTAS", "/var/lib/apt/lists")
    try:
        return not any("_Packages" in n and not n.startswith("_") for n in os.listdir(pasta))
    except OSError:
        return False


INDICE_VAZIO = ("a lista de pacotes do apt está vazia (o GROS sai assim da instalação): por enquanto ele só conhece o que já está "
                "instalado, então \"não achei\" aqui não quer dizer que não existe. Se o dono quer um programa, pacote_instalar "
                "atualiza a lista sozinho; para só procurar, peça a ele: sudo apt update")


def atualizar_indice(ctx, nomes: list[str], para_o_dono: str) -> dict | None:
    """`apt-get update`. None = pronto; dict = passou do tempo e continua."""
    r = ctx.mudar(["apt-get", "-q", "-o", "DPkg::Lock::Timeout=300", "update"], root=True, longo=True, para_o_dono=para_o_dono,
                  env_root=ENV_APT)
    if r.rodando:
        return {"canal": "apt", "em_andamento": True, "log": r.arquivo, "saida": _ultimas(r.out, 5),
                "resumo": "atualizando a lista do apt para instalar " + ", ".join(nomes),
                "proximo": "nada foi instalado ainda: espere a lista terminar de baixar (acompanhe pelo log) e repita o pedido."}
    if indice_vazio():                       # um fornecedor fora do ar não impede: basta a lista ter chegado
        raise ErroFerramenta("não consegui baixar a lista de pacotes do apt; confira a internet (rede_teste). "
                             + r.resumo_erro(), {"saida": _ultimas(r.out)})
    return None


def apt_policy(ctx, nomes: list[str]) -> dict:
    if not nomes:
        return {}
    r = ctx.rodar(["apt-cache", "policy", "--", *nomes], timeout=30)
    d, atual, na_tabela, versao_cand, dentro_cand = {}, None, False, None, False
    for linha in r.out.splitlines():
        if linha and not linha.startswith(" ") and linha.endswith(":"):
            atual, na_tabela = linha[:-1], False
            d[atual] = {"instalado": None, "candidato": None, "origem": None}
            continue
        if atual is None:
            continue
        s = linha.strip()
        if s.startswith("Installed:"):
            v = s.split(":", 1)[1].strip()
            d[atual]["instalado"] = None if v == "(none)" else v
        elif s.startswith("Candidate:"):
            v = s.split(":", 1)[1].strip()
            versao_cand = None if v == "(none)" else v
            d[atual]["candidato"] = versao_cand
        elif s.startswith("Version table:"):
            na_tabela, dentro_cand = True, False
        elif na_tabela:
            partes = s.replace("***", "").split()
            if len(partes) == 2 and partes[1].isdigit():
                dentro_cand = partes[0] == versao_cand
            elif dentro_cand and len(partes) >= 2 and d[atual]["origem"] is None and partes[0].isdigit():
                d[atual]["origem"] = origem(partes[1])
    return d


def conferir_nomes_ambiguos(ctx, nomes: list[str]) -> None:
    """O apt lê "sl-" como remover sl, "nano+" como instalar nano e, sem pacote com o nome exato, trata "." e "+" como
    expressão regular. Nome assim só passa se existir um pacote chamado exatamente isso (g++, python3.14)."""
    for n in nomes:
        if re.search(r"[.+]|-$", n):
            r = ctx.rodar(["apt-cache", "pkgnames", "--", n], timeout=30)
            if n not in r.out.split():
                raise ErroFerramenta(f"não existe pacote chamado exatamente {n}: o apt leria esse nome como outra coisa "
                                     "(instalar, remover ou procurar por padrão). Veja o nome com pacote_buscar.")


def simular(ctx, acao: str, nomes: list[str]) -> dict:
    conferir_nomes_ambiguos(ctx, nomes)
    r = ctx.rodar(["apt-get", "-s", *APT_OPCOES, acao, "--", *nomes], timeout=120)
    plano = {"instalar": [], "remover": [], "atualizar": []}
    for linha in r.out.splitlines():
        m = re.match(r"^(Inst|Remv) (\S+)(?: \[([^\]]+)\])?", linha)
        if m:
            nome = m.group(2)
            if m.group(1) == "Remv":
                plano["remover"].append(nome)
            elif m.group(3):
                plano["atualizar"].append(nome)
            else:
                plano["instalar"].append(nome)
    if not r.ok:
        faltam = re.findall(r"Unable to locate package (\S+)", r.err + r.out)
        if faltam:
            raise ErroFerramenta(f"não existe no apt: {', '.join(faltam)} (tente pacote_buscar)", {"nao_encontrados": faltam})
        raise ErroFerramenta(f"o apt recusou a simulação: {r.resumo_erro()}")
    return plano


def tirar_da_edicao(ctx, sai: list[str], pedidos: list[str]) -> str:
    """O gros-full depende de tudo: tirar um programa dele leva o metapacote da área e o da edição, e o próximo `apt autoremove`
    acharia que o resto (o desktop inclusive) sobrou. O comando do dono segura antes o que fica. O `gros remove` já faz isso,
    mas só sabe tirar gros-*."""
    if all(n.startswith("gros-") for n in pedidos):
        return "gros remove " + " ".join(n[len("gros-"):] for n in pedidos)
    levados = [n for n in sai if n.startswith("gros-") and n not in pedidos]
    r = ctx.rodar(["dpkg-query", "-W", "-f=${Depends}, ${Recommends}\n", *levados], timeout=20)
    deles = {m.group(0) for d in re.split(r"[,|\n]", r.out) if (m := re.match(r"[a-z0-9][a-z0-9+.-]+", d.strip()))} - set(sai)
    r = ctx.rodar(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Status}\n", *sorted(deles)], timeout=20)
    ficam = [p for p, _, estado in (l.partition("\t") for l in r.out.splitlines()) if estado == "installed"]
    return c.para_o_dono([*([["apt-mark", "manual", *ficam]] if ficam else []), ["apt", "remove", *pedidos]])


def conferir_remocoes(plano: dict, pedidos: list[str], aceitas: list[str], instalando: bool) -> None:
    sai = plano["remover"]
    proibidos = [p for p in sai if protegido(p)]
    if proibidos:
        raise ErroFerramenta("recusado: isto removeria pacote protegido do sistema (" + ", ".join(proibidos) + "). "
                             "Remoção de pacote do GROS, das travas, do kernel ou da sessão gráfica não passa por aqui.",
                             {"plano": plano, "protegidos": proibidos})
    extras = sorted(set(sai) - (set() if instalando else set(pedidos)) - set(aceitas))
    if extras:
        raise ErroFerramenta("a operação também removeria: " + ", ".join(extras) + ". Se estiver certo disso, repita "
                             "com esses nomes em 'aceitar_remocoes' (ou use simular=true para ver o plano).",
                             {"plano": plano, "remocoes_nao_aceitas": extras})


def _ultimas(texto: str, n: int = 15) -> list[str]:
    return [l for l in c.sem_credencial(texto).splitlines() if l.strip()][-n:]


def _rodar_gerente(ctx, cmd: list[str], canal: str, acao: str, nomes: list[str], para_o_dono: str, **kw) -> dict | None:
    """apt ou flatpak como root. None = terminou bem; dict = ainda rodando (o resultado da ferramenta); falha levanta."""
    r = ctx.mudar(cmd, root=True, longo=True, para_o_dono=para_o_dono, **kw)
    if r.rodando:
        return {"canal": canal, "em_andamento": True, "log": r.arquivo, "saida": _ultimas(r.out, 5),
                "resumo": f"{acao}: {', '.join(nomes)} (ainda rodando)",
                "proximo": f"não repita o pedido: o {canal} continua sozinho. Acompanhe pelo log e confira com pacote_info."}
    if not r.ok:
        erros = [l for l in r.out.splitlines() if re.match(r"(E|error|dpkg: error)[: ]", l)]
        raise ErroFerramenta(f"{cmd[0]} falhou: {c.sem_credencial(' | '.join(erros[-4:]))[:800] or r.resumo_erro()}",
                             {"saida": _ultimas(r.out)})
    return None


# ---------------------------------------------------------------- buscar / info

def _regex_apt(palavra: str) -> str:
    return re.sub(r"([.+])", r"[\1]", palavra.lower())


@ferramenta("pacote_buscar", "Procurar programa",
            "Procura no apt (Ubuntu, repositórios de fornecedor e do GROS) e no Flathub, e diz o canal recomendado "
            "(ordem do GROS: Ubuntu → fornecedor → GROS → Flatpak).", "leitura",
            {"termo": texto("O que procurar (nome ou palavra da descrição).", c.TERMO_BUSCA, maximo=64),
             "canais": lista("Onde procurar.", texto("Canal.", enum=["apt", "flatpak"]), 1, 2),
             "limite": inteiro("Máximo de resultados por canal.", 1, 50, 15)},
            ["termo"], rede=False)
def pacote_buscar(a, ctx):
    canais = a.get("canais") or ["apt", "flatpak"]
    termo = a["termo"].strip()
    palavras = termo.split()
    res = {"termo": termo, "apt": [], "flatpak": [], "avisos": []}
    sem_lista = "apt" in canais and indice_vazio()
    if sem_lista:
        res["avisos"].append(INDICE_VAZIO)
    if "apt" in canais:
        r = ctx.rodar(["apt-cache", "search", "--", *[_regex_apt(p) for p in palavras]], timeout=30)
        if r.ausente:
            res["avisos"].append("apt-cache não encontrado")
        achados = []
        for linha in r.out.splitlines():
            if " - " in linha:
                nome, desc = linha.split(" - ", 1)
                achados.append((nome.strip(), desc.strip()))
        t = termo.lower()
        achados.sort(key=lambda x: (x[0] != t, not x[0].startswith(t), t not in x[0], len(x[0]), x[0]))
        achados = achados[: a["limite"]]
        pol = apt_policy(ctx, [n for n, _ in achados[:20]])
        for nome, desc in achados:
            p = pol.get(nome, {})
            res["apt"].append({"nome": nome, "descricao": c.cortar(desc, 120), "instalado": p.get("instalado"),
                               "candidato": p.get("candidato"), "origem": p.get("origem")})
    if "flatpak" in canais:
        r = ctx.rodar(["flatpak", "search", "--columns=application,name,version,description", "--", termo], timeout=30)
        if r.ausente:
            res["avisos"].append("flatpak não está instalado")
        elif r.ok:
            for linha in r.out.splitlines():
                cols = linha.split("\t")
                if len(cols) >= 2 and re.match(c.FLATPAK, cols[0].strip()):
                    res["flatpak"].append({"id": cols[0].strip(), "nome": cols[1].strip(),
                                           "versao": cols[2].strip() if len(cols) > 2 else None,
                                           "descricao": c.cortar(cols[3].strip(), 120) if len(cols) > 3 else ""})
            res["flatpak"] = res["flatpak"][: a["limite"]]
    rec = min((p for p in res["apt"] if ordem_do_canal(p["origem"]) < 9 and termo.lower() in p["nome"]),
              key=lambda p: ordem_do_canal(p["origem"]), default=None)
    if rec:
        rec = {"canal": "apt", "nome": rec["nome"], "motivo": f"está no apt ({rec['origem']})"}
    elif res["flatpak"] and not sem_lista:
        f = res["flatpak"][0]
        rec = {"canal": "flatpak", "nome": f["id"], "motivo": "não achei no apt com esse nome; Flatpak é o 2º canal"}
    res["recomendado"] = rec
    return res


@ferramenta("pacote_info", "Detalhes de um pacote",
            "Versão instalada e candidata, origem, tamanho, dependências e quem depende dele (apt) ou dados do Flatpak.",
            "leitura",
            {"nome": texto("Nome do pacote apt ou ID do Flatpak.", c.PACOTE, maximo=255),
             "canal": texto("Canal.", enum=["apt", "flatpak"], default="apt")}, ["nome"])
def pacote_info(a, ctx):
    nome = a["nome"]
    if a["canal"] == "flatpak":
        if not re.match(c.FLATPAK, nome):
            raise ErroFerramenta(f"ID de Flatpak inválido: {nome}")
        r = ctx.rodar(["flatpak", "info", "--", nome], timeout=20)
        instalado = r.ok
        if not r.ok:
            r = ctx.rodar(["flatpak", "remote-info", "flathub", nome], timeout=30)
        if not r.ok:
            raise ErroFerramenta(f"Flatpak não encontrado: {nome} ({r.resumo_erro(2)})")
        campos = c.chave_valor(r.out, ":")
        return {"canal": "flatpak", "id": nome, "instalado": instalado,
                **{k.lower(): v for k, v in campos.items() if k in ("Version", "Branch", "Origin", "Installed", "Download", "Runtime", "License")}}
    if not re.match(c.DEB, nome):
        raise ErroFerramenta(f"nome de pacote apt inválido: {nome}")
    r = ctx.rodar(["apt-cache", "show", "--no-all-versions", "--", nome], timeout=20)
    if not r.ok or not r.out.strip():
        raise ErroFerramenta(f"pacote não encontrado no apt: {nome} "
                             + (f"({INDICE_VAZIO})" if indice_vazio() else "(tente pacote_buscar)"))
    f = c.rfc822(r.out.split("\n\n")[0])
    pol = apt_policy(ctx, [nome]).get(nome, {})
    rd = ctx.rodar(["apt-cache", "rdepends", "--installed", "--no-recommends", "--no-suggests", "--", nome], timeout=20)
    quem = sorted({l.strip().lstrip("|") for l in rd.out.splitlines()[2:] if l.strip() and not l.startswith("Reverse")} - {nome})
    def deps(campo):
        return [d.strip() for d in f.get(campo, "").replace("\n", " ").split(",") if d.strip()]
    return {"canal": "apt", "nome": nome, "versao": f.get("Version"), "instalado": pol.get("instalado"),
            "candidato": pol.get("candidato"), "origem": pol.get("origem"), "secao": f.get("Section"),
            "tamanho_instalado_mb": round(int(f.get("Installed-Size", "0") or 0) / 1024, 1),
            "download_mb": round(int(f.get("Size", "0") or 0) / 2**20, 1),
            "descricao": (f.get("Description") or f.get("Description-en") or "").split("\n")[0],
            "site": f.get("Homepage"),
            "depende": deps("Depends")[:40], "recomenda": deps("Recommends")[:40],
            "quem_depende_instalados": quem[:50], "total_quem_depende": len(quem),
            "protegido": protegido(nome)}


# ---------------------------------------------------------------- instalar / remover

PROPS_ESCRITA = {
    "pacotes": lista("Pacotes apt (ex.: htop) ou IDs do Flatpak (ex.: org.kicad.KiCad).",
                     texto("Nome.", c.PACOTE, maximo=255), 1, 20),
    "canal": texto("Canal.", enum=["apt", "flatpak"], default="apt"),
    "simular": booleano("Só mostra o plano (o que entra e o que sai), sem mudar nada."),
    "aceitar_remocoes": lista("Pacotes que você aceita que saiam junto (depois de ver a simulação).",
                              texto("Nome.", c.DEB, maximo=100), 0, 50),
}


def _validar_nomes(nomes: list[str], canal: str) -> None:
    padrao = c.DEB if canal == "apt" else c.FLATPAK
    ruins = [n for n in nomes if not re.match(padrao, n)]
    if ruins:
        raise ErroFerramenta(f"nome inválido para o canal {canal}: {', '.join(ruins)}")


@ferramenta("pacote_instalar", "Instalar programa",
            "Instala pacotes do apt ou do Flatpak. Atualiza a lista do apt se ela estiver vazia; simula antes; cria snapshot antes de instalar; registra em gros changes.",
            "sistema", PROPS_ESCRITA, ["pacotes"], timeout=1800, rede=True, idempotente=True)
def pacote_instalar(a, ctx):
    nomes, canal = a["pacotes"], a["canal"]
    _validar_nomes(nomes, canal)
    if canal == "flatpak":
        if a["simular"]:
            return {"simulado": True, "canal": "flatpak", "instalar": nomes,
                    "aviso": "o Flatpak não tem simulação; a instalação vai para o sistema (--system), do Flathub"}
        cmd = ["flatpak", "install", "--system", "--noninteractive", "-y", "flathub", *nomes]
        andando = _rodar_gerente(ctx, cmd, "flatpak", "instalar", nomes, "sudo flatpak install flathub " + " ".join(nomes))
        return andando or {"canal": "flatpak", "instalados": nomes, "resumo": "instalou (Flatpak): " + ", ".join(nomes)}
    para_o_dono, atualizou = "sudo apt install " + " ".join(nomes), False
    try:
        plano = simular(ctx, "install", nomes)
    except ErroFerramenta:                   # com a lista vazia o apt não conhece o pacote, nem o nome exato dele
        if not indice_vazio():
            raise
        if a["simular"]:
            raise ErroFerramenta("não dá para simular: " + INDICE_VAZIO, {"indice_vazio": True}) from None
        para_o_dono, atualizou = "sudo apt update && " + para_o_dono, True
        andando = atualizar_indice(ctx, nomes, para_o_dono)
        if andando:
            return andando
        plano = simular(ctx, "install", nomes)
    conferir_remocoes(plano, nomes, a.get("aceitar_remocoes", []), instalando=True)
    if a["simular"]:
        return {"simulado": True, "canal": "apt", **plano, "total_novos": len(plano["instalar"])}
    if not plano["instalar"] and not plano["atualizar"]:
        return {"canal": "apt", "instalados": [], "ja_instalados": nomes, "resumo": "já estava instalado: " + ", ".join(nomes)}
    # entre a simulação e agora o índice pode mudar: se o plano não tira nada, o apt também não pode tirar
    trava = [] if plano["remover"] else ["--no-remove"]
    cmd = ["apt-get", *APT_OPCOES, "-y", *trava, "install", "--", *nomes]
    andando = _rodar_gerente(ctx, cmd, "apt", "instalar", nomes, para_o_dono, env_root=ENV_APT)
    if andando:
        return andando
    pol = apt_policy(ctx, nomes)
    return {"canal": "apt", "instalados": nomes, "versoes": {n: pol.get(n, {}).get("instalado") for n in nomes},
            "junto": sorted(set(plano["instalar"]) - set(nomes)), "removidos": plano["remover"],
            **({"lista_do_apt": "estava vazia; atualizada antes"} if atualizou else {}),
            "resumo": "instalou: " + ", ".join(nomes)}


@ferramenta("pacote_remover", "Remover programa",
            "Remove pacotes do apt (remove, não purge) ou do Flatpak. Simula antes e recusa remoção que arraste "
            "pacote do GROS, das travas, do kernel ou da sessão gráfica. Cria snapshot antes.",
            "sistema", PROPS_ESCRITA, ["pacotes"], timeout=900, destrutiva=True)
def pacote_remover(a, ctx):
    nomes, canal = a["pacotes"], a["canal"]
    _validar_nomes(nomes, canal)
    proibidos = [n for n in nomes if protegido(n)]
    if proibidos:
        raise ErroFerramenta("recusado: pacote protegido (" + ", ".join(proibidos) + ") não é removido por aqui.",
                             {"protegidos": proibidos})
    if canal == "flatpak":
        if a["simular"]:
            return {"simulado": True, "canal": "flatpak", "remover": nomes}
        andando = _rodar_gerente(ctx, ["flatpak", "uninstall", "--system", "--noninteractive", "-y", *nomes], "flatpak",
                                 "remover", nomes, "sudo flatpak uninstall " + " ".join(nomes))
        return andando or {"canal": "flatpak", "removidos": nomes, "resumo": "removeu (Flatpak): " + ", ".join(nomes)}
    plano = simular(ctx, "remove", nomes)
    protegidos = {p for p in plano["remover"] if protegido(p)}
    if protegidos and protegidos <= EDICOES:
        comando = tirar_da_edicao(ctx, plano["remover"], nomes)
        raise ErroFerramenta(f"{', '.join(sorted(protegidos))}, o pacote que junta a edição, sairia junto, e por aqui ele não sai. Os "
                             f"programas da edição que ficam não são afetados. Peça ao dono para rodar no terminal: {comando}",
                             {"plano": plano, "protegidos": sorted(protegidos), "comando_para_o_dono": comando})
    conferir_remocoes(plano, nomes, a.get("aceitar_remocoes", []), instalando=False)
    if plano["instalar"]:
        raise ErroFerramenta("recusado: para remover isto o apt instalaria outros pacotes (" + ", ".join(plano["instalar"])
                             + "). Se é uma troca, peça a instalação do novo com pacote_instalar.", {"plano": plano})
    if a["simular"]:
        return {"simulado": True, "canal": "apt", **plano}
    if not plano["remover"]:
        return {"canal": "apt", "removidos": [], "resumo": "nada a remover (não estava instalado)"}
    andando = _rodar_gerente(ctx, ["apt-get", *APT_OPCOES, "-y", "remove", "--", *nomes], "apt", "remover", nomes,
                             "sudo apt remove " + " ".join(nomes), env_root=ENV_APT)
    if andando:
        return andando
    return {"canal": "apt", "removidos": plano["remover"], "resumo": "removeu: " + ", ".join(plano["remover"]),
            "desfazer": "pacote_instalar " + " ".join(plano["remover"]) + " (ou, pelo dono: gros changes undo <registro>)"}
