"""A internet funciona daqui? Testa por partes, e só contra os endereços desta lista (plano 5.5, `rede_teste`; ADR 0050)."""
from __future__ import annotations

import email.utils
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import struct
import time
from concurrent.futures import ThreadPoolExecutor

from .. import config
from ..registro import ferramenta
from .rede import rotas_padrao, servidores_dns

# (o que é, host, porta, com TLS). O packages.ros.org só serve http: o certificado dele não vale para esse nome (22/12/2026), e o
# apt usa http ali. Quem garante o pacote é a assinatura
ALVOS = [("programas do Ubuntu", "archive.ubuntu.com", 443, True), ("ROS 2", "packages.ros.org", 80, False),
         ("Claude", "downloads.claude.ai", 443, True), ("Flathub", "dl.flathub.org", 443, True)]
PORTAL = ("connectivity-check.ubuntu.com", 80)       # responde 204; um portal de Wi-Fi responde outra coisa no lugar dele
NOME_CONHECIDO = "archive.ubuntu.com"
PRAZO = 5
RELOGIO_S = 300                                      # menos que isso não atrapalha certificado nem apt


def _alvos() -> tuple[list, tuple, str | None]:
    """Os da lista; no teste, os servidores que ele abriu (GROS_REDE_ALVOS: um arquivo JSON)."""
    arq = config.var("GROS_REDE_ALVOS")
    if not arq:
        return ALVOS, PORTAL, None
    with open(arq, encoding="utf-8") as f:
        d = json.load(f)
    return d["alvos"], tuple(d["portal"]), d.get("ca")


def _ms(desde: float) -> float:
    return round((time.monotonic() - desde) * 1000, 1)


def _conectar(enderecos: list[tuple]) -> socket.socket:
    """O primeiro que atender (IPv6 anunciado e sem saída é comum)."""
    erro: OSError = OSError("sem endereço")
    for e in enderecos[:4]:
        try:
            return socket.create_connection(e, timeout=PRAZO)
        except OSError as x:
            erro = x
    raise erro


def pedir(host: str, porta: int, tls: bool, ca: str | None = None) -> dict:
    """Um GET /, com o tempo de cada etapa: {ok, dns_ms, tcp_ms, tls_ms, http, data, cabecalhos} ou {ok: False, falhou_em, erro}."""
    r: dict = {"ok": False}
    etapa, s = "dns", None
    try:
        t = time.monotonic()
        enderecos = socket.getaddrinfo(host, porta, type=socket.SOCK_STREAM)
        r["dns_ms"] = _ms(t)
        etapa, t = "tcp", time.monotonic()
        s = _conectar([e[4][:2] for e in enderecos])
        r["tcp_ms"] = _ms(t)
        if tls:
            etapa, t = "tls", time.monotonic()
            s = ssl.create_default_context(cafile=ca).wrap_socket(s, server_hostname=host)
            r["tls_ms"] = _ms(t)
        etapa = "http"
        s.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: gros-rede-teste\r\nConnection: close\r\n\r\n".encode())
        resp = http.client.HTTPResponse(s, method="HEAD")          # só o cabeçalho interessa
        resp.begin()
        r.update(ok=True, http=resp.status, data=resp.headers.get("Date"), cabecalhos=resp.headers)
    except ssl.SSLCertVerificationError as e:
        r.update(falhou_em="tls", erro=e.verify_message, certificado=e.verify_code)
    except (OSError, http.client.HTTPException) as e:
        r.update(falhou_em=etapa, erro=str(getattr(e, "strerror", None) or e or type(e).__name__))
    finally:
        if s is not None:
            s.close()
    return r


def perguntar_dns(servidor: str, nome: str = NOME_CONHECIDO) -> dict:
    """Pergunta direto a este servidor, por UDP. `servidor` como o resolvectl mostra: 1.1.1.1, fe80::1%wlan0, 9.9.9.9:53#dns.quad9.net"""
    ip = servidor.split("#")[0]
    m = re.fullmatch(r"\[(.+)\]:(\d+)|([\d.]+):(\d+)", ip)
    ip, porta = (m.group(1) or m.group(3), int(m.group(2) or m.group(4))) if m else (ip, 53)
    ident = os.urandom(2)
    pedido = ident + struct.pack(">HHHHH", 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(p)]) + p.encode() for p in nome.split(".")) + b"\0\0\1\0\1"
    t = time.monotonic()
    try:
        familia, _, _, _, destino = socket.getaddrinfo(ip, porta, type=socket.SOCK_DGRAM, flags=socket.AI_NUMERICHOST)[0]
        with socket.socket(familia, socket.SOCK_DGRAM) as s:
            s.settimeout(3)
            s.connect(destino)
            s.send(pedido)
            resp = s.recv(2048)
    except OSError as e:
        return {"servidor": servidor, "ok": False, "erro": "não respondeu em 3 s" if isinstance(e, TimeoutError) else str(e.strerror or e)}
    if len(resp) < 12 or resp[:2] != ident:
        return {"servidor": servidor, "ok": False, "erro": "resposta que não é de DNS"}
    codigo, respostas = resp[3] & 0x0F, struct.unpack(">H", resp[6:8])[0]
    if codigo or not respostas:
        return {"servidor": servidor, "ok": False, "erro": f"não resolveu {nome} (código {codigo})"}
    return {"servidor": servidor, "ok": True, "ms": _ms(t)}


def _gateway(ctx, rota: dict) -> dict:
    ip = str(rota.get("via") or "")
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return {**rota, "ok": None, "erro": "rota sem endereço (VPN ou modem)"}
    r = ctx.rodar(["ping", "-n", "-c", "3", "-i", "0.3", "-W", "1", ip], timeout=10)
    if r.ausente:
        return {**rota, "ok": None, "erro": "sem o programa ping"}
    m = re.search(r"= [\d.]+/([\d.]+)/", r.out)
    perda = re.search(r"([\d.]+)% packet loss", r.out)
    return {**rota, "ok": bool(m), "ms": float(m.group(1)) if m else None, "perda_pct": float(perda.group(1)) if perda else None}


def alcanca_a_internet() -> bool:
    """Um dos endereços da lista atende? É o "a rede caiu?" do rede_configurar."""
    alvos, _, _ = _alvos()

    def abre(a):
        try:
            socket.create_connection((a[1], a[2]), timeout=3).close()
            return True
        except OSError:
            return False
    with ThreadPoolExecutor(max_workers=len(alvos)) as ex:
        return any(ex.map(abre, alvos))


def _relogio(respostas: list[dict], agora: float) -> int | None:
    """Quantos segundos o relógio daqui está adiantado (negativo: atrasado), pela hora que os servidores dizem."""
    difs = []
    for r in respostas:
        try:
            difs.append(agora - email.utils.parsedate_to_datetime(r["data"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return round(sorted(difs)[len(difs) // 2]) if difs else None


def concluir(gateways, dns, alvos, portal: dict, desvio: int | None) -> list[str]:
    """O que está errado, do mais provável de ser a causa para o resto. Lista vazia: tudo certo."""
    p = []
    cativo = portal.get("ok") and portal.get("http") != 204
    if not gateways:
        return ["sem rota para fora: o cabo está solto ou o Wi-Fi não conectou"]
    if desvio is not None and abs(desvio) > RELOGIO_S and not cativo:
        p.append(f"o relógio deste PC está {'adiantado' if desvio > 0 else 'atrasado'} {abs(desvio) // 60} min: sites e programas recusam o "
                 "certificado. Confira data e hora no sistema (na VM, também na máquina de fora)")
    if cativo:
        p.append("a rede pede login numa página (hotel, faculdade, aeroporto): abra o navegador e entre por lá")
    maus = [d["servidor"] for d in dns if not d["ok"]]
    if maus:
        p.append(f"DNS sem resposta: {', '.join(maus)}" + ("" if len(maus) < len(dns) else ". Nenhum resolve nomes"))
    fora = [a for a in alvos if not a["ok"]]
    for a in fora:
        p.append(f"{a['nome']} ({a['host']}) falhou em {a['falhou_em']}: {a['erro']}")
    if fora and len(fora) == len(alvos) and all(g["ok"] is False for g in gateways):
        p.append("o roteador não responde ao ping: pode ser ele, ou só não responder a isso")
    return p


@ferramenta("rede_teste", "Testar a internet",
            "Testa a conexão por partes, com o tempo de cada uma: roteador, cada servidor DNS, e os endereços de que o GROS precisa (Ubuntu, "
            "ROS, Claude, Flathub). Diz se a rede pede login numa página e se o relógio errado quebra o TLS. Os endereços são fixos.",
            "leitura", rede=True, timeout=45)
def rede_teste(a, ctx):
    alvos, portal, ca = _alvos()
    rotas = rotas_padrao(ctx)
    dns = list(dict.fromkeys(s for d in servidores_dns(ctx) for s in d["servidores"]))[:6]
    with ThreadPoolExecutor(max_workers=12) as ex:
        f_gw = [ex.submit(_gateway, ctx, r) for r in rotas[:4]]
        f_dns = [ex.submit(perguntar_dns, s) for s in dns]
        f_alvos = [ex.submit(pedir, h, p, tls, ca) for _, h, p, tls in alvos]
        f_portal = ex.submit(pedir, portal[0], portal[1], False)
        gateways, r_dns, r_portal = [f.result() for f in f_gw], [f.result() for f in f_dns], f_portal.result()
        testados = [{"nome": n, "host": h, **f.result()} for (n, h, _, _), f in zip(alvos, f_alvos)]
    desvio = _relogio([*testados, r_portal], time.time())
    problemas = concluir(gateways, r_dns, testados, r_portal, desvio)
    pagina = r_portal["cabecalhos"].get("Location") if r_portal["ok"] and r_portal["http"] != 204 else None
    for t in testados:
        for k in ("cabecalhos", "data", "certificado"):
            t.pop(k, None)
    return {"ok": not problemas, "problemas": problemas, "roteador": gateways, "dns": r_dns, "enderecos": testados,
            "pede_login": (r_portal["http"] != 204) if r_portal["ok"] else None, **({"pagina_de_login": pagina[:300]} if pagina else {}),
            "relogio_adiantado_s": desvio}
