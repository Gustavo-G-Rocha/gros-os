"""gros-mcp — servidor MCP local do GROS (plano mestre 5.5, ADR 0011).

Somente biblioteca padrão. Organização:
  registro.py   ferramenta = nome + esquema de entrada + classe de risco + função; validação
  executar.py   roda programas SEM shell, com tempo-limite e saída limitada
  auditoria.py  journal e histórico pelo registro.py do gros-agent (o do `gros changes`), snapshot antes de escrita
  portao.py     portão interno: parada de emergência, nível 0 e o mesmo classificador do hook
  servidor.py   JSON-RPC 2.0 por stdio, MCP moderno (2026-07-28) e legado (initialize)
  ferramentas/  as ferramentas, uma área por arquivo
"""
import configparser
import os

NOME = "gros-mcp"


def _etc():
    from .config import var
    return var("GROS_ETC", "/etc/gros")


def versao():
    """Versão do GROS (distro.conf instalado ou o do repositório)."""
    aqui = os.path.dirname(os.path.realpath(__file__))
    for conf in (os.path.join(_etc(), "distro.conf"),
                 os.path.join(aqui, "..", "..", "..", "distro.conf")):
        cp = configparser.ConfigParser(interpolation=None)
        try:
            if cp.read(conf, encoding="utf-8") and cp.has_option("distro", "versao"):
                return cp.get("distro", "versao")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
    return "0"
