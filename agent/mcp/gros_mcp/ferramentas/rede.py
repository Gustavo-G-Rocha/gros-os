"""Rede: interfaces, rota, DNS, Wi-Fi e portas abertas (plano 5.5, "Rede"). Leitura; não testa nada lá fora."""
from __future__ import annotations

import json
import re

from ..registro import booleano, ferramenta
from . import _comum as c


def _json(ctx, args):
    r = ctx.rodar(args, timeout=10)
    try:
        return json.loads(r.out) if r.ok and r.out.strip() else []
    except ValueError:
        return []


def rotas_padrao(ctx) -> list[dict]:
    return [{"via": r.get("gateway"), "interface": r.get("dev")} for r in _json(ctx, ["ip", "-j", "route", "show", "default"])]


def servidores_dns(ctx) -> list[dict]:
    """[{onde, servidores}] pelo systemd-resolved; sem ele, o /etc/resolv.conf."""
    dns = []
    for linha in ctx.rodar(["resolvectl", "dns"], timeout=10).out.splitlines():
        if ":" in linha:
            onde, servs = linha.split(":", 1)
            if servs.split():
                dns.append({"onde": onde.strip(), "servidores": servs.split()})
    if not dns:
        servs = re.findall(r"^nameserver\s+(\S+)", c.ler("/etc/resolv.conf") or "", re.M)
        if servs:
            dns.append({"onde": "/etc/resolv.conf", "servidores": servs})
    return dns


@ferramenta("rede_estado", "Estado da rede",
            "Interfaces com IPs, rota padrão, DNS, Wi-Fi conectado (rede e sinal) e portas escutando nesta máquina.",
            "leitura", {"portas": booleano("Incluir as portas TCP/UDP escutando.", True)})
def rede_estado(a, ctx):
    interfaces = []
    for i in _json(ctx, ["ip", "-j", "addr"]):
        if i.get("ifname") == "lo":
            continue
        ends = i.get("addr_info") or []
        interfaces.append({"nome": i.get("ifname"), "estado": i.get("operstate"), "mac": i.get("address"),
                           "ipv4": [f"{e['local']}/{e.get('prefixlen')}" for e in ends if e.get("family") == "inet"],
                           "ipv6": [f"{e['local']}/{e.get('prefixlen')}" for e in ends
                                    if e.get("family") == "inet6" and e.get("scope") == "global"]})
    rotas, dns = rotas_padrao(ctx), servidores_dns(ctx)
    wifi = None
    w = ctx.rodar(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "no"], timeout=10)
    for linha in w.out.splitlines():
        campos = re.split(r"(?<!\\):", linha)
        if len(campos) >= 3 and campos[0] == "yes":
            wifi = {"rede": campos[1].replace("\\:", ":"), "sinal_pct": int(campos[2]) if campos[2].isdigit() else None,
                    "seguranca": campos[3] if len(campos) > 3 else None}
            break
    res = {"interfaces": interfaces, "rota_padrao": rotas, "dns": dns, "wifi": wifi,
           "networkmanager": not w.ausente}
    if a["portas"]:
        portas = []
        s = ctx.rodar(["ss", "-tulnH"], timeout=10)
        for linha in s.out.splitlines():
            p = linha.split()
            if len(p) >= 5:
                end, _, porta = p[4].rpartition(":")
                portas.append({"proto": p[0], "endereco": end.strip("[]"), "porta": int(porta) if porta.isdigit() else porta,
                               "so_local": end.startswith(("127.", "[::1]", "::1")) or end in ("127.0.0.1", "[::1]")})
        uniq = {(x["proto"], x["endereco"], x["porta"]): x for x in portas}
        res["portas_escutando"] = sorted(uniq.values(), key=lambda x: (str(x["porta"]), x["proto"]))[:80]
    return res
