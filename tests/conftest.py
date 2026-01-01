"""Vale para toda a suíte. A parada de emergência derruba tudo o que tem a marca do agente no ambiente, e há teste que a aciona. Com
a marca de verdade, o `make teste` aberto pelo agente (distro_propor) se matava no meio, e o que o dono abre no terminal
derrubaria o Claude que estivesse trabalhando."""
import os

os.environ.setdefault("GROS_MARCA_AGENTE", f"GROS_SUITE_{os.getpid()}=agente")
os.environ.setdefault("GROS_MARCA_MCP", f"GROS_SUITE_{os.getpid()}=mcp")
