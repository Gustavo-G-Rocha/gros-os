"""Snapshots no `gros doctor` (via CHECAGENS_EXTRAS; plano 12): quantos há, o mais antigo, as raízes guardadas pelas voltas do
sistema e o espaço livre. Os números só o root vê (/.snapshots é 0750): sem ele, a linha diz como ver.
"""
import os
import shutil

gros = None
SUBVOLUMES = (("snapshots da raiz", "/", "root"), ("snapshots do /home", "/home", "home"))
CONFIGS = "/etc/snapper/configs"


def _limite(config):
    """O FREE_LIMIT da configuração: abaixo dele o snapper apaga além do normal."""
    try:
        with open(os.path.join(CONFIGS, config), encoding="utf-8", errors="replace") as f:
            for linha in f:
                if linha.startswith("FREE_LIMIT="):
                    return float(linha.partition("=")[2].strip().strip('"'))
    except (OSError, ValueError):
        pass
    return 0.2


def _guardadas():
    """Nomes em @gros-antigos, ou [] (o topo do btrfs não fica montado: quem diz é a lista de subvolumes)."""
    linhas = (gros.saida(["btrfs", "subvolume", "list", "/"]) or "").splitlines()
    nomes = {l.split(f" path {gros.SNAP_ANTIGOS}/", 1)[1].split("/")[0] for l in linhas if f" path {gros.SNAP_ANTIGOS}/" in l}
    return sorted(n for n in nomes if n.startswith("@-"))


def checagens_snapshots():
    if not os.path.exists(os.path.join(CONFIGS, "root")):
        return                                                      # a checagem "snapshots" do gros já disse que falta
    uso = shutil.disk_usage("/")
    limite = _limite("root")
    if uso.free < limite * uso.total:
        yield ("aviso", "espaço para snapshots",
               f"{uso.free / uso.total:.0%} livre, abaixo de {limite:.0%}: os snapshots velhos saem antes da hora. Apague o que não "
               "usa; as raízes antigas saem com: gros snapshot limpar-antigos")
    else:
        yield ("ok", "espaço para snapshots", f"{uso.free / uso.total:.0%} livre (abaixo de {limite:.0%} eles saem antes da hora)")
    if os.path.ismount("/home") and gros.saida(["findmnt", "-no", "FSTYPE", "/home"]) == "btrfs" \
            and not os.path.exists(os.path.join(CONFIGS, "home")):
        yield ("aviso", "snapshots do /home", "sem configuração do snapper: o que o Claude mudar nos seus arquivos não tem volta, e "
               "ele pergunta antes. Para ligar: sudo /usr/lib/gros/primeiro-boot")
    if gros.__dict__.get("DOCTOR_BREVE"):
        return
    if os.geteuid() != 0:
        yield ("info", "snapshots", "quantos há e o mais antigo só aparecem com: sudo gros doctor")
        return
    for titulo, base, config in SUBVOLUMES:
        if not os.path.exists(os.path.join(CONFIGS, config)):
            continue
        infos = gros.listar_infos(os.path.join(base, ".snapshots"))
        velho = min(infos, key=lambda i: i["data"], default=None)
        yield ("ok", titulo, f"{len(infos)}; o mais antigo é o {velho['num']}, de {velho['data'][:10]} "
               f"({velho['descricao'] or 'sem descrição'})" if velho else "nenhum ainda")
    antigas = _guardadas()
    if antigas:
        yield ("info", "raízes antigas", f"{len(antigas)} guardada(s) pelas voltas do sistema: "
               + ", ".join(gros.quando_guardada(n) for n in antigas) + ". Para liberar o espaço: gros snapshot limpar-antigos")


def registrar(sub, principal):
    global gros
    gros = principal
    extras = principal.__dict__.setdefault("CHECAGENS_EXTRAS", [])
    if checagens_snapshots not in extras:
        extras.append(checagens_snapshots)
    return []
