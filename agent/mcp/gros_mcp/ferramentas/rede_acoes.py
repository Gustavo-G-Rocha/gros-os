"""Mudar a rede: conexões do NetworkManager e portas do firewall (plano 5.5, `rede_configurar`; ADR 0050).

Mudança que pode derrubar a rede roda dentro de um ponto de volta do próprio NetworkManager (CheckpointCreate): se a internet
não voltar, ou se este servidor morrer no meio, é ele quem desfaz tudo ao fim do prazo. O Claude depende dessa mesma rede.
Senha de Wi-Fi não passa por aqui, nem para ler nem para escrever: conexão nova é o dono quem faz, no ícone de rede.
"""
from __future__ import annotations

import ipaddress
import json
import re
import shlex
import time

from .. import config
from ..registro import ErroFerramenta, ferramenta, inteiro, lista, texto
from . import _comum as c
from .rede import _json, rotas_padrao
from .rede_teste import alcanca_a_internet

NM = ["org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager"]
VOLTA_S = 100                       # o NetworkManager desfaz sozinho depois disto; tem de caber o `up` (30 s) e a espera
ESPERA_S = 25
COM_IP = {"802-3-ethernet", "802-11-wireless"}
LIGAVEIS = COM_IP | {"vpn", "wireguard", "gsm", "bluetooth"}
COMENTARIO = "gros-mcp"             # marca, no ufw, a regra que saiu daqui
IPV4 = r"^\d{1,3}(\.\d{1,3}){3}$"


# ---------------------------------------------------------------- conexões

def _conexoes(ctx) -> list[dict]:
    r = ctx.rodar(["nmcli", "-t", "-f", "UUID,TYPE,DEVICE,NAME", "connection", "show"], timeout=15)
    if r.ausente:
        raise ErroFerramenta("o NetworkManager não está instalado aqui")
    if not r.ok:
        raise ErroFerramenta(f"nmcli falhou: {r.resumo_erro()}")
    saida = []
    for linha in r.out.splitlines():
        p = [x.replace("\\:", ":").replace("\\\\", "\\") for x in re.split(r"(?<!\\):", linha, maxsplit=3)]
        if len(p) == 4:
            saida.append({"uuid": p[0], "tipo": p[1], "interface": p[2] or None, "nome": p[3]})
    return saida


def _achar(ctx, nome: str, tipos: set) -> dict:
    todas = [x for x in _conexoes(ctx) if x["tipo"] in tipos]
    iguais = [x for x in todas if nome in (x["nome"], x["uuid"])]
    if len(iguais) != 1:
        raise ErroFerramenta(f"{'mais de uma conexão se chama' if iguais else 'não há conexão chamada'} {nome}. "
                             "As que existem: " + ("; ".join(f"{x['nome']} ({x['uuid']})" for x in todas) or "nenhuma"))
    return iguais[0]


def _ip_de(ctx, uuid: str) -> dict:
    r = ctx.rodar(["nmcli", "-t", "-f", "ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns,ipv4.ignore-auto-dns", "connection", "show", uuid],
                  timeout=15)
    return {k: v for k, v in c.chave_valor(r.out, ":").items() if v and v != "--"}


def _esperar_internet() -> bool:
    fim = time.monotonic() + float(config.var("GROS_REDE_ESPERA_S") or ESPERA_S)
    while not alcanca_a_internet():
        if time.monotonic() > fim:
            return False
        time.sleep(1)
    return True


def _ponto(ctx) -> str:
    r = ctx.mudar(["busctl", "--json=short", "call", *NM, "CheckpointCreate", "aouu", "0", str(VOLTA_S), "0"], root=True, timeout=15)
    try:
        return json.loads(r.out)["data"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ErroFerramenta("o NetworkManager não criou o ponto de volta, então não mudei nada: " + r.resumo_erro()) from None


def com_volta(ctx, comandos: list[list[str]]) -> bool:
    """Roda os comandos do nmcli e só os confirma se a internet, que funcionava, continuar funcionando."""
    ctx.exigir_root(c.para_o_dono(comandos))          # antes do ponto de volta: ele sozinho, nas mãos do dono, não muda nada
    tinha = alcanca_a_internet()
    ponto = _ponto(ctx)
    porque = ""
    for cmd in comandos:
        r = ctx.mudar(cmd, root=True, timeout=45)
        if not r.ok:
            porque = r.resumo_erro()
            if "secrets were required" in porque.lower() or "password" in porque.lower():
                porque = "a conexão pede uma senha que não está guardada: o dono conecta pelo ícone de rede"
            break
    if not porque and tinha and not _esperar_internet():
        porque = "a internet caiu com a mudança"
    acao = "CheckpointRollback" if porque else "CheckpointDestroy"
    r = ctx.mudar(["busctl", "call", *NM, acao, "o", ponto], root=True, timeout=30)
    if porque:
        como = "voltei a rede como estava" if r.ok else f"o NetworkManager volta a rede sozinho em até {VOLTA_S} s"
        raise ErroFerramenta(f"não deu: {porque}. Desfeito: {como}.", {"voltou": True})
    if not r.ok:                    # sem confirmar, ele desfaria no fim do prazo: melhor desfazer já do que mentir que ficou
        raise ErroFerramenta(f"a mudança funcionou, mas não consegui confirmá-la ({r.resumo_erro()}): o NetworkManager a desfaz "
                             f"em até {VOLTA_S} s.", {"voltou": True})
    return tinha


def _endereco(a: dict) -> tuple[str, str]:
    if "endereco" not in a or "roteador" not in a:
        raise ErroFerramenta("ip_fixo precisa de endereco (192.168.0.50/24) e roteador (192.168.0.1)")
    try:
        eu, gw = ipaddress.IPv4Interface(a["endereco"]), ipaddress.IPv4Address(a["roteador"])
    except ValueError as e:
        raise ErroFerramenta(f"endereço inválido: {e}") from None
    rede = eu.network
    if not 8 <= rede.prefixlen <= 30:
        raise ErroFerramenta("diga o tamanho da rede no endereço, entre /8 e /30 (em casa costuma ser /24)")
    if gw not in rede or gw == eu.ip or {eu.ip, gw} & {rede.network_address, rede.broadcast_address}:
        raise ErroFerramenta(f"o endereço {eu.ip} e o roteador {gw} não formam uma rede {rede} que funcione")
    return str(eu), str(gw)


def _dns(a: dict) -> list[str]:
    try:
        return [str(ipaddress.IPv4Address(x)) for x in a.get("dns", [])]
    except ValueError as e:
        raise ErroFerramenta(f"DNS inválido: {e}") from None


def _conexao(a, ctx) -> dict:
    acao = a["acao"]
    if "conexao" not in a:
        raise ErroFerramenta("diga qual conexão. As que existem: " + "; ".join(x["nome"] for x in _conexoes(ctx) if x["tipo"] in LIGAVEIS))
    x = _achar(ctx, a["conexao"], LIGAVEIS if acao in ("ativar", "desativar") else COM_IP)
    if acao == "desativar" and not x["interface"]:
        return {"mudou": False, "resumo": f"{x['nome']} já estava desligada"}
    antes = _ip_de(ctx, x["uuid"])
    subir = ["nmcli", "-w", "30", "connection", "up", x["uuid"]]
    modificar = ["nmcli", "connection", "modify", x["uuid"]]
    dns = _dns(a)
    com_dns = ["ipv4.dns", " ".join(dns), "ipv4.ignore-auto-dns", "yes" if dns else "no"]
    if acao == "ativar":
        comandos = [subir]
    elif acao == "desativar":
        comandos = [["nmcli", "-w", "30", "connection", "down", x["uuid"]]]
    elif acao == "ip_fixo":
        eu, gw = _endereco(a)
        comandos = [[*modificar, "ipv4.addresses", eu, "ipv4.gateway", gw, "ipv4.method", "manual", "ipv4.dns", " ".join(dns or [gw])]]
    elif acao == "dhcp":
        comandos = [[*modificar, "ipv4.method", "auto", "ipv4.gateway", "", "ipv4.addresses", "", *com_dns]]
    else:
        if not dns and antes.get("ipv4.method") == "manual":
            raise ErroFerramenta("esta conexão tem IP fixo: sem DNS ela não resolve nomes. Diga ao menos um servidor")
        comandos = [[*modificar, *com_dns]]
    if acao in ("ip_fixo", "dhcp", "dns"):
        if not x["interface"]:                       # fora do ar: só guarda, não há rede para cair
            r = ctx.mudar(comandos[0], root=True, timeout=30)
            if not r.ok:
                raise ErroFerramenta(f"nmcli não aceitou: {r.resumo_erro()}")
            return {"conexao": x["nome"], "antes": antes, "depois": _ip_de(ctx, x["uuid"]), "conferida": False,
                    "resumo": f"{acao} em {x['nome']}, que está desligada: vale quando ela ligar"}
        comandos.append(subir)
    conferida = com_volta(ctx, comandos)
    return {"conexao": x["nome"], "antes": antes, "depois": _ip_de(ctx, x["uuid"]), "conferida": conferida,
            "resumo": f"{acao} em {x['nome']}" + ("" if conferida else " (já não havia internet antes: não deu para conferir)")}


# ---------------------------------------------------------------- portas

def _rede_local(ctx) -> str:
    interfaces = {r["interface"] for r in rotas_padrao(ctx) if r.get("interface")}
    for i in _json(ctx, ["ip", "-j", "addr"]):
        for e in i.get("addr_info") or []:
            if i.get("ifname") in interfaces and e.get("family") == "inet":
                rede = ipaddress.IPv4Interface(f"{e['local']}/{e['prefixlen']}").network
                if rede.is_private and 8 <= rede.prefixlen <= 30:
                    return str(rede)
    raise ErroFerramenta("não achei uma rede local: este PC está sem rede ou ligado direto na internet, e aí não abro porta")


def _ufw(ctx, *args) -> str:
    r = ctx.rodar(["ufw", *args], root=True, timeout=20)
    if r.ausente:
        raise ErroFerramenta("o firewall (ufw) não está instalado: nenhuma porta está fechada por ele")
    if not r.ok:
        raise ErroFerramenta(f"ufw falhou: {r.resumo_erro()}")
    return r.out


def _porta(a, ctx) -> dict:
    if "porta" not in a:
        raise ErroFerramenta("diga qual porta")
    porta, proto = a["porta"], a["protocolo"]
    abrir = a["acao"] == "porta_abrir"
    rede = _rede_local(ctx) if abrir else ""
    regra = ["ufw", "allow", "proto", proto, "from", rede, "to", "any", "port", str(porta), "comment", COMENTARIO]
    ctx.exigir_root(c.para_o_dono([regra]) if abrir else
                    f"sudo ufw status numbered, e sudo ufw delete <número> na regra da porta {porta}/{proto} com o comentário {COMENTARIO}")
    ligado = re.search(r"^Status: active", _ufw(ctx, "status"), re.M) is not None
    if not abrir:
        regras = [shlex.split(l) for l in _ufw(ctx, "show", "added").splitlines() if l.startswith("ufw ")]
        minhas = [r[1:-2] for r in regras if r[-2:] == ["comment", COMENTARIO]
                  and ["port", str(porta)] == r[r.index("port"):r.index("port") + 2] and ["proto", proto] == r[r.index("proto"):r.index("proto") + 2]]
        if not minhas:
            raise ErroFerramenta(f"não fui eu que abri a porta {porta}/{proto}. As regras do dono ele fecha: sudo ufw status numbered")
        for m in minhas:
            r = ctx.mudar(["ufw", "delete", *m], root=True, timeout=30)
            if not r.ok:
                raise ErroFerramenta(f"ufw não apagou a regra: {r.resumo_erro()}")
        return {"porta": porta, "protocolo": proto, "aberta": False, "resumo": f"fechou a porta {porta}/{proto}"}
    if not ligado:
        return {"mudou": False, "porta": porta, "resumo": "o firewall está desligado: a porta já está aberta para quem alcançar este PC"}
    if not ctx.confirmar(f"Abrir a porta {porta}/{proto} do firewall?",
                         f"Quem estiver na rede {rede} vai alcançar o programa que atende nessa porta.\nA internet continua de fora.\n"
                         f"Motivo: {a.get('motivo') or 'não disse'}\nPara fechar: peça ao Claude, ou sudo ufw status numbered e sudo ufw delete <número>",
                         f"{porta}/{proto}"):
        raise ErroFerramenta(f"não abri: {ctx.resposta}")
    r = ctx.mudar(regra, root=True, timeout=30)
    if not r.ok:
        raise ErroFerramenta(f"ufw não aceitou: {r.resumo_erro()}")
    return {"porta": porta, "protocolo": proto, "aberta": True, "para": rede, "resumo": f"abriu a porta {porta}/{proto} para {rede}"}


@ferramenta("rede_configurar", "Configurar a rede",
            "Liga ou desliga uma conexão que já existe, põe IP fixo, volta ao automático (dhcp) ou troca o DNS; se a internet cair, volta sozinho "
            "ao que era. porta_abrir abre uma porta do firewall só para a rede local, com o clique do dono; porta_fechar fecha o que foi aberto "
            "por aqui. Wi-Fi novo, que pede senha, é com o dono, no ícone de rede.", "sensivel",
            {"acao": texto("O que fazer.", enum=["ativar", "desativar", "ip_fixo", "dhcp", "dns", "porta_abrir", "porta_fechar"]),
             "conexao": texto("Nome ou UUID da conexão (as primeiras cinco ações).", r"^[^-]", maximo=100),
             "endereco": texto("ip_fixo: o endereço deste PC com o tamanho da rede (192.168.0.50/24).", r"^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$", maximo=18),
             "roteador": texto("ip_fixo: o endereço do roteador (192.168.0.1).", IPV4, maximo=15),
             "dns": lista("Servidores DNS. Sem nada em dhcp ou dns: volta aos do roteador.", texto("Endereço IPv4.", IPV4, maximo=15), 1, 3),
             "porta": inteiro("porta_abrir e porta_fechar: número da porta.", 1, 65535),
             "protocolo": texto("Protocolo da porta.", enum=["tcp", "udp"], default="tcp")},
            ["acao"], timeout=60)
def rede_configurar(a, ctx):
    return (_porta if a["acao"].startswith("porta") else _conexao)(a, ctx)
