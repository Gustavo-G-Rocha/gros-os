"""gros install, remove e apps (comandos da casa: ver "comandos da casa" em tools/gros/gros). ADR 0024.

Um metapacote gros-* pede programas de quatro canais: o apt instala os dele, e o que não é do apt (Flatpak, pipx e
programa de fornecedor) entra logo depois, aqui. A lista vem de dois lugares: antes de instalar, dos campos Gros-* do
control (`apt-cache show`); depois, de /usr/share/gros/{flatpak,pipx,externos}/<metapacote>.list.
"""
import difflib
import json
import os
import re
import subprocess
import sys
import time

gros = None      # o módulo principal, posto pelo carregador

FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
_NOME = re.compile(r"^gros-[a-z0-9][a-z0-9+.-]*[a-z0-9]$")      # sem "-" no fim: para o apt, "pacote-" é remover
_UM_DIA = 24 * 3600

# Pacote que só some de verdade levando outros junto: nome -> função que devolve o que está instalado dele.
# Cada módulo de cli/ registra os seus no registrar() (o hw.py põe o driver da NVIDIA, ADR 0014).
REMOCAO_COMPLETA = {}

# O que o `gros remove` nunca leva: a base, as travas do agente, o kernel e a sessão gráfica. Contém a lista do gros-mcp
# (agent/mcp/gros_mcp/ferramentas/pacotes.py; o pytest confere), que o gros-core não pode importar: ele é removível.
_PROTEGIDOS = {"apt", "dpkg", "libc6", "base-files", "bash", "coreutils", "dbus", "dbus-broker", "systemd", "systemd-sysv",
               "login", "passwd", "util-linux", "python3", "python3-minimal", "init", "sddm", "plasma-desktop",
               "plasma-workspace", "kwin-wayland", "network-manager", "linux-generic", "linux-image-generic",
               "openssh-server", "grub-efi-amd64-signed", "grub-pc", "shim-signed", "initramfs-tools", "e2fsprogs",
               "gros-core", "gros-agent", "gros-mcp", "gros-desktop", "gros-theme",
               "snapper", "etckeeper", "btrfs-progs", "gros-grub-btrfs", "sudo", "sudo-rs", "auditd", "apparmor"}
_PROTEGIDOS_PREFIXO = ("linux-image-", "linux-modules-", "linux-headers-generic")
_EDICOES = ("gros-lite", "gros-full")


# ---------------------------------------------------------------- leitura do sistema (nada aqui muda nada)

def _ler(args):
    """Roda um comando de consulta em inglês (a saída é lida aqui); programa ausente vira código 127."""
    try:
        return subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              encoding="utf-8", errors="replace", env=dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE="C"))
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 127, "", f"{args[0]}: não instalado")


def _sistema(*partes):
    return os.path.join(gros.ajuste("GROS_SISTEMA", "/"), *partes)


def _nomes(pedidos):
    nomes = list(dict.fromkeys(n if n.startswith("gros-") else f"gros-{n}" for n in pedidos))
    ruins = [n for n in nomes if not _NOME.match(n)]
    if ruins:
        gros.erro(f"nome de pacote inválido: {', '.join(ruins)}", 2)
    return nomes


def _instalados(nomes):
    """{nome: versão} dos que estão instalados."""
    if not nomes:
        return {}
    r = _ler(["dpkg-query", "-W", "-f=${Package}\t${db:Status-Status}\t${Version}\n", *nomes])
    linhas = [l.split("\t") for l in r.stdout.splitlines()]
    return {l[0]: l[2] for l in linhas if len(l) == 3 and l[1] == "installed"}


def _candidatos(nomes):
    """Os nomes que o apt sabe instalar."""
    tem, atual = set(), None
    for linha in _ler(["apt-cache", "policy", *nomes] if nomes else ["true"]).stdout.splitlines():
        if linha and not linha.startswith(" "):
            atual = linha.rstrip(":")
        elif linha.strip().startswith("Candidate:") and "(none)" not in linha:
            tem.add(atual)
    return tem


def _fichas(nomes):
    """{nome: campos do control} pela versão candidata do apt."""
    fichas = {}
    if nomes:
        for bloco in _ler(["apt-cache", "show", "--no-all-versions", *nomes]).stdout.split("\n\n"):
            campos, atual = {}, None
            for linha in bloco.splitlines():
                if linha[:1] in (" ", "\t") and atual:
                    campos[atual] += " " + linha.strip()
                elif ":" in linha:
                    atual, valor = linha.split(":", 1)
                    campos[atual] = valor.strip()
            if "Package" in campos:
                fichas.setdefault(campos["Package"], campos)
    return fichas


def _simular(verbo, nomes):
    """(entram, saem, erro) do apt-get, sem mudar nada."""
    r = _ler(["apt-get", "-s", "-o", "Debug::NoLocking=1", verbo, "--", *nomes])
    if r.returncode != 0:
        return [], [], (r.stdout + r.stderr).strip() or "o apt-get falhou"
    achados = re.findall(r"^(Inst|Remv|Purg) ([^\s:]+)", r.stdout, re.M)
    entram = [n for v, n in achados if v == "Inst"]
    return entram, list(dict.fromkeys(n for v, n in achados if v != "Inst" and n not in entram)), ""


def _citados(ficha):
    """Os gros-* que um pacote puxa (Depends e Recommends)."""
    return set(re.findall(r"(?:^|[,|]\s*)(gros-[a-z0-9+.-]+)", f"{ficha.get('Depends', '')}, {ficha.get('Recommends', '')}"))


# ---------------------------------------------------------------- o que não é do apt

def _listas(tipo):
    base = os.path.join(gros.ajuste("GROS_SHARE", "/usr/share/gros"), tipo)
    itens = []
    try:
        for nome in sorted(os.listdir(base)):
            if nome.endswith(".list"):
                with open(os.path.join(base, nome), encoding="utf-8") as f:
                    itens += [(l.strip(), nome[:-5]) for l in f if l.strip() and not l.startswith("#")]
    except OSError:
        pass
    return itens


def _numeros(versao):
    return [int(n) for n in re.findall(r"\d+", versao)]


def _estado_flatpak(apps):
    r = _ler(["flatpak", "list", "--app", "--columns=application"]) if apps else None
    tem = set(r.stdout.split()) if r else set()
    return {a: "ok" if a in tem else "falta" for a in apps}


def _estado_pipx(apps):
    """Só o pipx global (/opt/pipx) conta: o que está na conta de um usuário não serve aos outros nem às rotinas."""
    est = {}
    for a in apps:
        nome, _, pedida = a.partition("==")
        try:
            with open(_sistema("opt/pipx/venvs", nome, "pipx_metadata.json"), encoding="utf-8") as f:
                tem = json.load(f)["main_package"]["package_version"]
            est[a] = "antigo" if pedida and _numeros(tem) < _numeros(pedida) else "ok"
        except (OSError, ValueError, KeyError, TypeError):
            est[a] = "falta"
    return est


def _externos_py():
    return os.path.join(gros.LIB, "externos", "externos.py")


def _estado_externo(apps):
    est = {}
    if apps and os.path.exists(_externos_py()):
        for linha in _ler([sys.executable, "-I", _externos_py(), "estado", *apps]).stdout.splitlines():
            campos = linha.split("\t")
            if len(campos) == 4:
                est[campos[0]] = campos[3]
    tem = _instalados([a for a in apps if a not in est])
    return {a: est.get(a) or ("ok" if a in tem else "falta") for a in apps}


_CANAIS = (("flatpak", "flatpak", "Gros-Flatpak", _estado_flatpak), ("pipx", "pipx", "Gros-Pipx", _estado_pipx),
           ("externo", "externos", "Gros-Externo", _estado_externo))


def _instalar_flatpak(apps):
    if not gros.tem("flatpak"):
        print("gros: o flatpak não está instalado (sudo apt install flatpak).", file=sys.stderr)
        return apps
    gros.rodar(gros.root(["flatpak", "remote-add", "--system", "--if-not-exists", "flathub", FLATHUB]))
    return [a for a in apps if gros.rodar(gros.root(["flatpak", "install", "--system", "--noninteractive", "-y",
                                                     "flathub", a])).returncode != 0]


def _instalar_pipx(apps):
    if not gros.tem("pipx"):
        print("gros: o pipx não está instalado (sudo apt install pipx).", file=sys.stderr)
        return apps
    return [a for a in apps if gros.rodar(gros.root(["pipx", "install", "--global", "--force", a])).returncode != 0]


def _instalar_externo(apps):
    if not os.path.exists(_externos_py()):
        print("gros: faltam as receitas dos programas de fornecedor (gros install externos).", file=sys.stderr)
        return apps
    if gros.rodar(gros.root([sys.executable, "-I", _externos_py(), "instalar", *apps])).returncode == 0:
        return []
    est = _estado_externo(apps)
    return [a for a in apps if est[a] != "ok"]


def _instalar_extras(faltam):
    """faltam: {canal: [apps]}. Devolve os que não entraram; a falha de um não impede os outros."""
    ficaram = []
    for canal, instalar in (("flatpak", _instalar_flatpak), ("pipx", _instalar_pipx), ("externo", _instalar_externo)):
        if faltam.get(canal):
            print(f"\n>> {canal}: {', '.join(faltam[canal])}", flush=True)
            ficaram += instalar(faltam[canal])
    return ficaram


# ---------------------------------------------------------------- tamanhos

def _tam(b):
    if b >= 1e9:
        return f"{b / 1e9:.1f} GB".replace(".", ",")
    return f"{max(b, 1e6) / 1e6:.0f} MB"


def _bytes(texto):
    m = re.match(r"\s*([\d.,]+)\s*([kMGT]?)", texto)
    return float(m.group(1).replace(",", ".")) * {"": 1, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m.group(2)] if m else 0


def _tamanho_flatpak(apps):
    """(bytes a baixar, bytes no disco) com a base (runtime) que ainda não estiver no sistema; None se não der para saber."""
    r = _ler(["flatpak", "remote-ls", "--system", "--columns=ref,runtime,download-size,installed-size", "flathub"])
    remoto = {}
    for linha in r.stdout.splitlines():
        c = [x.strip() for x in linha.split("\t")]
        if len(c) == 4:
            remoto[re.sub(r"^(app|runtime)/", "", c[0])] = (re.sub(r"^runtime/", "", c[1]), _bytes(c[2]), _bytes(c[3]))
    tem = {re.sub(r"^(app|runtime)/", "", l.strip()) for l in _ler(["flatpak", "list", "--system", "--columns=ref"]).stdout.splitlines()}
    refs = {next((ref for ref in remoto if ref.split("/")[0] == a), None) for a in apps}
    if r.returncode != 0 or None in refs:
        return None
    refs |= {remoto[ref][0] for ref in refs if remoto[ref][0] in remoto} - tem
    return sum(remoto[x][1] for x in refs), sum(remoto[x][2] for x in refs)


def _soma(fichas, campo, vezes):
    return sum(int(f.get(campo, "0") or 0) for f in fichas.values()) * vezes


# ---------------------------------------------------------------- perguntas

def _confirma(pergunta, padrao):
    """Pergunta no terminal. Sem terminal (agente, script) quem chama decide antes: aqui a resposta é o padrão."""
    if not sys.stdin.isatty():
        return padrao
    try:
        resposta = input(f"{pergunta} [{'S/n' if padrao else 's/N'}] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return resposta in ("s", "sim") if resposta else padrao


def _protegido(nome):
    return nome in _PROTEGIDOS or nome.startswith(_PROTEGIDOS_PREFIXO)


def _recusar_protegidos(saem, liberados=()):
    presos = [n for n in saem if _protegido(n) and n not in liberados]
    if presos:
        gros.erro(f"recusado: isto tiraria {', '.join(presos)}, que sustenta o sistema. Nada foi mudado.\n"
                  "Se é isso mesmo que você quer, faça pelo apt: sudo apt remove <pacote>.")


def _apt(*args):
    return gros.rodar(gros.root(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=300",
                                "-o", "APT::Keep-Downloaded-Packages=false", *args]))      # os .deb não ficam no disco


# ---------------------------------------------------------------- install

def _listas_velhas():
    """As listas do apt estão vazias (a ISO sai assim) ou têm mais de um dia?"""
    base = _sistema("var/lib/apt")
    try:
        if not any("_Packages" in n for n in os.listdir(os.path.join(base, "lists"))):
            return True
    except OSError:
        return True
    datas = []
    for n in ("periodic/update-success-stamp", "lists", "lists/partial"):
        try:
            datas.append(os.stat(os.path.join(base, n)).st_mtime)
        except OSError:
            pass
    return not datas or time.time() - max(datas) > _UM_DIA


def _atualizar_listas():
    print("Atualizando as listas do apt...", flush=True)
    if _apt("update", "-q").returncode != 0:
        print("gros: o apt não atualizou todas as listas (sem internet?); sigo com o que há.", file=sys.stderr)


def _explicar_ausentes(ausentes, pedidos_crus):
    """Diz por que o apt não tem o pacote e o que fazer."""
    if not _ler(["apt-cache", "madison", "gros-core"]).stdout.strip():        # só lista o que vem de alguma fonte
        local = _sistema("usr/share/gros/apt-local")
        if not os.path.isdir(local):
            fazer = "Traga os pacotes de um PC com GROS (lá: gros distro exportar PASTA) e rode aqui: gros distro publicar PASTA/gros-apt"
        elif os.path.isdir(_sistema("run/casper")):
            fazer = "Esta é a sessão ao vivo: instale o GROS no disco primeiro."
        else:
            fazer = "O repositório do GROS neste PC está desligado. Ligue com  sudo gros repos sincronizar  e repita."
        gros.erro(f"não dá para instalar {', '.join(ausentes)}: o apt desta máquina não tem nenhuma fonte com os pacotes "
                  f"do GROS.\n{fazer}")
    todos = [n for n in _ler(["apt-cache", "pkgnames", "gros-"]).stdout.split() if n not in ausentes]
    comuns = _candidatos([p for p in pedidos_crus if f"gros-{p}" in ausentes])
    linhas = []
    for n in ausentes:
        linhas.append(f"não existe o pacote {n}.")
        if n[5:] in comuns:
            linhas.append(f"  {n[5:]} é um programa do Ubuntu, não do GROS: sudo apt install {n[5:]}")
        parecidos = difflib.get_close_matches(n, todos, 3, 0.7)
        if parecidos:
            linhas.append("  parecidos: " + ", ".join(p[5:] for p in parecidos))
    gros.erro("\n".join(linhas) + "\nPara ver todos: apt list 'gros-*'")


def _explicar_apt(texto):
    i = texto.find("The following packages have unmet dependencies")
    detalhe = "\n".join((texto[i:] if i >= 0 else texto).splitlines()[:12])
    dica = "Confira a internet e os repositórios de fornecedor: gros repos estado" if i >= 0 else "Veja a mensagem do apt acima."
    gros.erro(f"o apt não consegue instalar isto:\n{detalhe}\n{dica}")


def _alcance(pedidos, entram):
    """Fichas dos pedidos e dos gros-* que eles puxam, contando só o que está ou vai ficar instalado."""
    fichas, fila = {}, set(pedidos)
    while fila:
        novas = _fichas(sorted(fila))
        fichas.update(novas)
        citados = set().union(*map(_citados, novas.values())) - set(fichas) if novas else set()
        fila = {n for n in citados if n in entram} | set(_instalados(sorted(citados)))
    return fichas


def _extras_que_faltam(fichas, entram):
    faltam, tamanhos = {}, {}
    for canal, _, campo, estado in _CANAIS:
        apps = []
        for f in fichas.values():
            for item in f.get(campo, "").split():
                app, _, tam = item.partition("=") if canal == "externo" else (item, "", "")
                tamanhos[app] = int(tam or 0)
                if app not in entram and app not in apps:      # o apt já traz o externo onde há o .deb
                    apps.append(app)
        est = estado(apps)
        faltam[canal] = [a for a in apps if est[a] != "ok"]
    return faltam, tamanhos


def cmd_install(a):
    pedidos = _nomes(a.pacotes)
    atualizou = _listas_velhas()
    if atualizou:
        _atualizar_listas()
    ausentes = set(pedidos) - _candidatos(pedidos)
    if ausentes and not atualizou:
        _atualizar_listas()
        ausentes = set(pedidos) - _candidatos(pedidos)
    if ausentes:
        _explicar_ausentes(sorted(ausentes), a.pacotes)

    entram, saem, erro = _simular("install", pedidos)
    if erro:
        _explicar_apt(erro)
    _recusar_protegidos(saem)
    fichas = _alcance(pedidos, entram)
    faltam, tamanhos = _extras_que_faltam(fichas, entram)
    if not entram and not saem and not any(faltam.values()):
        print(f"já instalado: {', '.join(pedidos)}")
        return

    print(f"\ngros install {' '.join(n[5:] for n in pedidos)}")
    no_disco = 0
    if entram:
        do_apt = _fichas(entram)
        no_disco += _soma(do_apt, "Installed-Size", 1024)
        print(f"  apt         {len(entram)} pacotes: {_tam(_soma(do_apt, 'Size', 1))} para baixar, {_tam(no_disco)} no disco")
    if faltam["flatpak"]:
        t = _tamanho_flatpak(faltam["flatpak"])
        no_disco += t[1] if t else 0
        print(f"  Flatpak     {', '.join(faltam['flatpak'])}: "
              + (f"até {_tam(t[0])} para baixar, {_tam(t[1])} no disco" if t else "tamanho desconhecido (sem internet, ou o Flathub ainda não está cadastrado)"))
    if faltam["pipx"]:
        print(f"  pipx        {', '.join(faltam['pipx'])}")
    for app in faltam["externo"]:
        no_disco += tamanhos[app] * 3
        print(f"  fornecedor  {app}: " + (f"{_tam(tamanhos[app])} para baixar" if tamanhos[app] else "tamanho não informado"))
    if saem:
        print(f"  SAEM        {', '.join(saem)}")
    st = os.statvfs("/")
    livre = st.f_bavail * st.f_frsize
    print(f"  livre no disco: {_tam(livre)}" + (" — PODE NÃO CABER" if no_disco > livre * 0.9 else ""))
    for nome, f in fichas.items():
        if f.get("Gros-Aviso") and nome in entram:
            print(f"\nAVISO ({nome}): {f['Gros-Aviso']}")
    print(flush=True)
    if not a.sim:
        if saem and not sys.stdin.isatty():
            gros.erro("a instalação tira outros pacotes; para aceitar, repita com --sim.")
        if not _confirma("Instalar?", padrao=not saem):
            gros.erro("nada foi mudado.")

    if entram or saem:
        r = _apt("install", "-y", "--", *pedidos)
        if r.returncode != 0:
            gros.erro("o apt não terminou a instalação (mensagem acima); os outros programas não foram baixados.", r.returncode)
    ficaram = _instalar_extras(faltam)
    if ficaram:
        print(f"\nAVISO: {', '.join(pedidos)} está instalado, mas ficou faltando: {', '.join(ficaram)}.\n"
              "Para tentar de novo: gros apps sync")
    else:
        print(f"\npronto: {', '.join(pedidos)}")


# ---------------------------------------------------------------- remove

def _segurar_o_resto(saem):
    """gros-full depende de tudo: tirar uma parte leva a edição, e sem ela o próximo `apt autoremove` acharia que o resto
    inteiro (o desktop inclusive) sobrou. O que a edição trazia e fica passa a constar como escolhido por você."""
    for edicao in set(_EDICOES) & set(saem):
        deps = _ler(["dpkg-query", "-W", "-f=${Depends}, ${Recommends}", edicao]).stdout
        ficam = sorted(set(_instalados(sorted(_citados({"Depends": deps})))) - set(saem))
        if ficam:
            print(f"{edicao} é só o pacote que junta a edição: ele sai, os outros {len(ficam)} pacotes dela ficam.")
            gros.rodar(gros.root(["apt-mark", "manual", *ficam]), stdout=subprocess.DEVNULL)


def _oferecer_orfaos(antes, saem, perguntar):
    """Flatpak e pipx que só os metapacotes removidos pediam."""
    for canal, pasta, _, estado in _CANAIS[:2]:
        ainda = {app for app, de in antes[canal] if de not in saem}
        apps = sorted({app for app, de in antes[canal] if de in saem} - ainda)
        est = estado(apps)
        apps = [app.partition("==")[0] for app in apps if est[app] != "falta"]
        if not apps:
            continue
        comandos = ([["flatpak", "uninstall", "--system", "--noninteractive", "-y", *apps]] if canal == "flatpak" else
                    [["pipx", "uninstall", "--global", app] for app in apps])
        print(f"\nNinguém mais pede: {', '.join(apps)} ({canal}).")
        if perguntar and _confirma("Tirar também?", padrao=False):
            for c in comandos:
                gros.rodar(gros.root(c))
        else:
            print("Para tirar: " + " ; ".join("sudo " + " ".join(c) for c in comandos))


def cmd_remove(a):
    pedidos = _nomes(a.pacotes)
    tem = _instalados([n for n in pedidos if n not in REMOCAO_COMPLETA])
    grupos = [("purge", REMOCAO_COMPLETA[n](), n) for n in pedidos if n in REMOCAO_COMPLETA]
    if tem:
        grupos.append(("remove", list(tem), ", ".join(tem)))
    for n in pedidos:
        if n not in tem and not any(alvos and quem == n for _, alvos, quem in grupos):
            print(f"{n}: não está instalado.")

    antes = {canal: _listas(pasta) for canal, pasta, _, _ in _CANAIS}
    for verbo, alvos, quem in grupos:
        if not alvos:
            continue
        _, saem, erro = _simular(verbo, alvos)
        if erro:
            gros.erro(f"o apt recusou:\n{erro}")
        # o agente é opcional (plano 4): pedido pelo nome, ele e as ferramentas dele saem. O resto protegido, nunca
        liberados = set(alvos) if verbo == "purge" else set()
        if "gros-agent" in alvos:
            liberados |= {"gros-agent", "gros-mcp"}
        elif "gros-mcp" in alvos:
            liberados.add("gros-mcp")
        _recusar_protegidos(saem, liberados)
        junto = [n for n in saem if n not in alvos]
        print(f"Sai: {', '.join(n for n in saem if n in alvos)}")
        if junto:
            print(f"Sai junto, porque depende: {', '.join(junto)}")
        if not a.sim:
            if junto and not sys.stdin.isatty():
                gros.erro("a remoção leva outros pacotes; para aceitar, repita com --sim. Nada foi mudado.")
            if not _confirma(f"Remover {quem}?", padrao=not sys.stdin.isatty()):
                gros.erro("nada foi mudado.")
        _segurar_o_resto(saem)
        r = _apt(verbo, "-y", "--", *alvos)
        if r.returncode != 0:
            sys.exit(r.returncode)
        _oferecer_orfaos(antes, saem, perguntar=not a.sim)


# ---------------------------------------------------------------- apps

def cmd_apps(a):
    linhas, faltam = [], {}
    for canal, pasta, _, estado in _CANAIS:
        itens = _listas(pasta)
        est = estado(list(dict.fromkeys(app for app, _ in itens)))
        faltam[canal] = [app for app, e in est.items() if e != "ok"]
        linhas += [f"{canal:<8} {dict(ok='instalado', antigo='ANTIGO   ', falta='FALTA    ')[est[app]]}  {app}  ({de})" for app, de in itens]
    if a.acao == "list":
        print("\n".join(linhas) or "nenhum metapacote instalado pede Flatpak, pipx ou programa de fornecedor.")
        return
    ficaram = _instalar_extras(faltam)
    print("apps em dia." if not ficaram else f"não instalaram: {', '.join(ficaram)} (veja as mensagens acima).")
    sys.exit(1 if ficaram else 0)


def registrar(sub, gros):
    p = sub.add_parser("install", help="instala pacotes gros-*, com os Flatpaks e programas de fornecedor deles")
    p.add_argument("pacotes", nargs="+")
    p.add_argument("--sim", action="store_true", help="não pergunta")
    p.set_defaults(f=cmd_install)
    p = sub.add_parser("remove", help="remove pacotes gros-*")
    p.add_argument("pacotes", nargs="+")
    p.add_argument("--sim", action="store_true", help="não pergunta, mesmo que saiam outros pacotes junto")
    p.set_defaults(f=cmd_remove)
    p = sub.add_parser("apps", help="Flatpaks, ferramentas pipx e programas de fornecedor pedidos pelos metapacotes")
    p.add_argument("acao", choices=["list", "sync"])
    p.set_defaults(f=cmd_apps)
    return ["install", "remove", "apps"]
