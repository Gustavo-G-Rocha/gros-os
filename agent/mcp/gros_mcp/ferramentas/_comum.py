"""Pedaços comuns às ferramentas: formatos aceitos (regex), leitura de arquivo e de configuração."""
from __future__ import annotations

import configparser
import functools
import importlib.util
import os
import re

from .. import config, executar

# formatos de entrada — sempre ancorados; nenhum começa com "-" (nada vira opção de programa)
DEB = r"^[a-z0-9][a-z0-9+.-]{1,99}$"
FLATPAK = r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}$"
PACOTE = r"^([a-z0-9][a-z0-9+.-]{1,99}|[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,})$"     # apt ou Flatpak
UNIDADE = r"^[A-Za-z0-9][A-Za-z0-9:_.@-]{0,199}$"
UNIDADE_GLOB = r"^[A-Za-z0-9*?\[][A-Za-z0-9*?:_.@\[\]-]{0,99}$"
TOPICO_ROS = r"^/?[A-Za-z_~][A-Za-z0-9_]*(/[A-Za-z_][A-Za-z0-9_]*)*$"
DATA = r"^\d{4}-\d{2}-\d{2}$"
QUANDO_JOURNAL = (r"^(now|today|yesterday|-\d{1,4}(s|min|h|d|w)|\d{1,4}(s|min|h|d|w) ago|"
                  r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?)$")
DISCO = r"^/dev/(sd[a-z]{1,2}|nvme\d{1,2}n\d{1,2}|vd[a-z]{1,2}|mmcblk\d{1,2}|hd[a-z])$"
TERMO_BUSCA = r"^[A-Za-z0-9][A-Za-z0-9 +._-]{1,63}$"


def etc() -> str:
    return config.var("GROS_ETC", "/etc/gros")


def ler(caminho: str, limite: int = 1_000_000) -> str | None:
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read(limite)
    except OSError:
        return None


def ler_int(caminho: str) -> int | None:
    t = ler(caminho, 100)
    try:
        return int(t.strip()) if t is not None else None
    except ValueError:
        return None


@functools.cache
def rotinas():
    """O _comum.py das rotinas do gros-agent (tomada, janela, Modo ROS), para as duas partes responderem igual."""
    pasta = "/usr/lib/gros/rotinas" if config.INSTALADO else os.path.join(config.AQUI, "..", "..", "rotinas")
    spec = importlib.util.spec_from_file_location("gros_rotinas_comum", os.path.join(pasta, "_comum.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def distro() -> dict:
    cp = configparser.ConfigParser(interpolation=None)
    aqui = os.path.dirname(os.path.realpath(__file__))
    for conf in (os.path.join(etc(), "distro.conf"), os.path.join(aqui, "..", "..", "..", "..", "distro.conf")):
        try:
            if cp.read(conf, encoding="utf-8") and cp.has_section("distro"):
                return dict(cp["distro"])
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
    return {}


def mensagem_journal(v) -> str:
    """Campo do journalctl -o json: texto, ou lista de bytes quando não é UTF-8 limpo."""
    if isinstance(v, list):
        try:
            return bytes(v).decode("utf-8", "replace")
        except (TypeError, ValueError):
            return str(v)
    return str(v or "")


def sem_credencial(t: str) -> str:
    """Log de programa pode trazer senha ou token: sai *** antes de chegar ao modelo."""
    import registro                      # agent/registro.py (o portao põe a pasta do agente no sys.path)
    return "\n".join(registro.redigir(linha, 4000) for linha in t.splitlines())


def os_release() -> dict:
    d = {}
    for linha in (ler("/etc/os-release") or "").splitlines():
        if "=" in linha and not linha.startswith("#"):
            k, v = linha.split("=", 1)
            d[k] = v.strip().strip('"')
    return d


def chave_valor(texto: str, sep: str = "=") -> dict:
    d = {}
    for linha in texto.splitlines():
        if sep in linha:
            k, v = linha.split(sep, 1)
            d[k.strip()] = v.strip()
    return d


def rfc822(texto: str) -> dict:
    """Campos 'Chave: valor' com continuação por linhas que começam com espaço (apt-cache show)."""
    d, atual = {}, None
    for linha in texto.splitlines():
        if linha[:1] in (" ", "\t") and atual:
            d[atual] += "\n" + linha.strip()
        elif ":" in linha:
            atual, v = linha.split(":", 1)
            d[atual] = v.strip()
    return d


def segundos_systemd(t: str) -> float | None:
    """'1min 29.824s' -> 89.824 ; '123ms' -> 0.123"""
    total, achou = 0.0, False
    for num, uni in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|us|µs|min|h|d|s)\b", t):
        achou = True
        total += float(num) * {"us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1, "min": 60, "h": 3600, "d": 86400}[uni]
    return round(total, 3) if achou else None


def gb(kib_ou_bytes: float, bytes_: bool = False) -> float:
    return round(kib_ou_bytes / (2**30 if bytes_ else 2**20), 1)


def para_o_dono(comandos: list[list[str]]) -> str:
    """Tudo o que o dono roda para fazer o mesmo à mão, numa linha só. Para o ctx.exigir_root() de quem roda vários comandos: sem
    ele, o dono receberia só o primeiro, que sozinho não resolve."""
    return " && ".join("sudo " + executar.comando_legivel(x) for x in comandos)


def curto(caminho: str) -> str:
    """O caminho com ~ no lugar da pasta pessoal."""
    casa = os.path.expanduser("~")
    return "~" + caminho[len(casa):] if caminho == casa or caminho.startswith(casa + os.sep) else caminho


def cortar(texto: str, n: int) -> str:
    texto = texto or ""
    return texto if len(texto) <= n else texto[: n - 1] + "…"
