"""Pedaços comuns às ferramentas de hardware: a tabela de aparelhos USB (ADR 0035) e as portas seriais ligadas."""
from __future__ import annotations

import functools
import glob
import importlib.util
import os
import re
import stat

from .. import config
from ..registro import ErroFerramenta, texto
from . import _comum as c

SYS = config.var("GROS_SYS", "/sys")
DEV = config.var("GROS_DEV", "/dev")
RE_PORTA = re.compile(r"(ttyUSB|ttyACM|ttyAMA|ttyTHS|rfcomm)\d+")
PORTA = texto("Porta serial: o dispositivo de hw_serial_listar ou um link para ele (ex.: /dev/ttyUSB0, /dev/ldlidar).",
              r"^/[A-Za-z0-9_./:+,@-]+$", maximo=250)


@functools.cache
def usb():
    """O _usb.py da CLI gros (do gros-core, de que o gros-agent depende): todos leem a mesma tabela do mesmo jeito."""
    pasta = "/usr/lib/gros/cli" if config.INSTALADO else os.path.join(config.AQUI, "..", "..", "..", "tools", "gros", "cli")
    spec = importlib.util.spec_from_file_location("gros_usb", os.path.join(pasta, "_usb.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def provavel(aparelho: dict) -> str | None:
    item = usb().procurar(aparelho.get("vid"), aparelho.get("pid"))
    return item.nome if item else None


def quem_usa(dev: str) -> list[dict]:
    alvo = os.path.realpath(dev)
    usando = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                if os.path.realpath(f"/proc/{pid}/fd/{fd}") == alvo:
                    usando.append({"pid": int(pid), "nome": (c.ler(f"/proc/{pid}/comm", 100) or "?").strip()})
                    break
        except OSError:
            continue                                   # processo de outro usuário: não dá para ver
    return usando


def portas() -> list[dict]:
    """Uma entrada por porta serial ligada; `usb` é o aparelho por trás dela ({} se não for USB)."""
    import grp                           # só no Linux; o --doc roda em qualquer lugar
    por_id = {}
    for link in sorted(glob.glob(os.path.join(DEV, "serial", "by-id", "*"))):
        por_id.setdefault(os.path.realpath(link), []).append(link)
    meus = set(os.getgroups())
    achadas = []
    for t in sorted(glob.glob(os.path.join(SYS, "class", "tty", "*"))):
        nome = os.path.basename(t)
        if not RE_PORTA.fullmatch(nome) or not os.path.exists(os.path.join(t, "device")):
            continue
        dev = os.path.join(DEV, nome)
        u = usb().aparelho(os.path.join(t, "device"), SYS)
        drv = os.path.join(t, "device", "driver")
        try:
            st = os.stat(dev)
            grupo, modo, gid = grp.getgrgid(st.st_gid).gr_name, stat.filemode(st.st_mode), st.st_gid
        except (OSError, KeyError):
            grupo, modo, gid = None, None, None
        achadas.append({"dispositivo": dev, "por_id": por_id.get(os.path.realpath(dev), []),
                        "driver": os.path.basename(os.path.realpath(drv)) if os.path.exists(drv) else None,
                        "usb": u, "provavel": provavel(u), "grupo": grupo, "permissao": modo,
                        "posso_usar": os.access(dev, os.R_OK | os.W_OK), "no_grupo": gid in meus if gid is not None else None,
                        "em_uso_por": quem_usa(dev)})
    return achadas


def achar_porta(pedida: str) -> dict:
    """A porta ligada que o modelo pediu, pelo nome ou por um link. Qualquer outro arquivo é recusado."""
    todas = portas()
    for p in todas:
        if os.path.realpath(p["dispositivo"]) == os.path.realpath(pedida):
            return p
    raise ErroFerramenta(f"{pedida} não é uma porta serial ligada nesta máquina (vistas: "
                         f"{', '.join(p['dispositivo'] for p in todas) or 'nenhuma'})")


def exigir_livre(p: dict) -> None:
    """Dois programas na mesma porta dividem os bytes, e os dois leem lixo."""
    if p["em_uso_por"]:
        raise ErroFerramenta(f"{p['dispositivo']} está em uso por "
                             + ", ".join(f"{q['nome']} (pid {q['pid']})" for q in p["em_uso_por"]) + ": feche o programa antes")
    if not p["posso_usar"]:
        raise ErroFerramenta(f"sem permissão em {p['dispositivo']} ({p['permissao']}, grupo {p['grupo']}): o usuário precisa do "
                             "grupo dialout e de sair e entrar de novo na sessão")


def serie_generica(serie: str | None, p: dict | None = None) -> bool:
    """A série não distingue este aparelho de outro igual: vazia, de fábrica (0001 em todo CP2102) ou repetida agora."""
    if not serie or len(serie) < 4 or re.fullmatch(r"0*1?|(.)\1*|0?123456789?(0|ABCDEF|abcdef)?|1234(5678)?", serie):
        return True
    iguais = [o for o in usb().ligados(SYS) if p and (o["vid"], o["pid"], o["serie"]) == (p["usb"]["vid"], p["usb"]["pid"], serie)]
    return len(iguais) > 1
