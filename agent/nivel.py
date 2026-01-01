"""Nível de autonomia pelo terminal: `gros agent level N` e os avisos do status e do doctor (plano 5.4; ADR 0038).

Quem troca de verdade é o definir-nivel, como root. Aqui se decide como chegar até ele: subir (e repor o 2 ou o 3, que
mexe no grupo) pede terminal e senha; descer não pede senha na sessão gráfica, pelo mesmo ajudante do assistente de
boas-vindas, e fora dela cai no sudo.
"""
from __future__ import annotations

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import ganchos  # noqa: E402
import registro  # noqa: E402

BAIXAR = ganchos.ajuste("GROS_BAIXAR_NIVEL", "/usr/lib/gros/boas-vindas/baixar-nivel")
PKEXEC = ganchos.ajuste("GROS_PKEXEC", "/usr/bin/pkexec")
SUDO = "/usr/bin/sudo" if ganchos.PRODUCAO else "sudo"
# escrito pelo nivel-de-fabrica quando o nível 3 não pôde ser ligado; some quando alguém escolhe um nível (definir-nivel)
AVISO_DE_FABRICA = os.path.join(ganchos.ajuste("GROS_VAR_AGENTE", "/var/lib/gros/agent"), "nivel-aviso")


def _uid() -> int:
    quem = os.environ.get("SUDO_UID", "")
    return int(quem) if os.geteuid() == 0 and quem.isdigit() else os.getuid()


def sessoes(uid: int) -> int:
    """Quantas sessões do Claude Code este usuário tem abertas."""
    pids = set()
    for padrao in (["-x", "claude"], ["-f", "@anthropic-ai/claude-code"]):
        try:
            r = subprocess.run(["pgrep", "-u", str(uid), *padrao], capture_output=True, text=True, timeout=5)
            pids |= set(r.stdout.split())
        except (OSError, subprocess.SubprocessError):
            pass
    return len(pids)


def no_grupo(uid: int) -> tuple[bool, bool]:
    """(no cadastro, nesta sessão). Entrar no grupo só vale depois de sair e entrar de novo."""
    import grp
    import pwd
    try:
        eu, g = pwd.getpwuid(uid), grp.getgrnam("gros-agent")
    except KeyError:
        return False, False
    return eu.pw_name in g.gr_mem or eu.pw_gid == g.gr_gid, uid != os.getuid() or g.gr_gid in (os.getgid(), *os.getgroups())


def situacao(uid: int | None = None) -> tuple[str, str] | None:
    """("aviso" | "info", texto) sobre o sudo do agente nos níveis 2 e 3; None = nada a dizer."""
    n = ganchos.nivel()
    uid = _uid() if uid is None else uid
    if n < 2 or uid == 0:
        return None
    cadastro, sessao = no_grupo(uid)
    if os.path.exists(os.path.join(ganchos.ETC, "sudo-intermediario")):
        if not cadastro:
            return "aviso", (f"nível {n}, mas o seu usuário não está no grupo gros-agent: o sudo do Claude falha pedindo "
                             f"senha. Rode: gros agent level {n}")
        return None if sessao else ("aviso", "o grupo gros-agent só vale no próximo login: saia da sessão e entre de novo")
    if cadastro:
        return "aviso", ("o seu usuário está no grupo gros-agent sem o intermediário do sudo: é sudo sem senha por baixo "
                         f"do piso. Para sair dele: gros agent level {n}")
    return "info", ("o sudo do Claude pede a sua senha: o seu usuário fica fora do grupo gros-agent enquanto o "
                    "intermediário do sudo está desligado")


def avisos() -> list[str]:
    """Para o `gros agent status` e o widget (operar.VIZINHOS)."""
    dito = situacao()
    try:
        with open(AVISO_DE_FABRICA, encoding="utf-8") as f:
            de_fabrica = [" ".join(f.read(2000).split())]
    except (OSError, ValueError):
        de_fabrica = []
    return [x for x in de_fabrica if x] + ([dito[1]] if dito and dito[0] == "aviso" else [])


def linhas() -> list[str]:
    dito, maquina = situacao(), ganchos.nivel_da_maquina()
    outra_conta = [f"a máquina está no nível {maquina}, mas esta conta não administra o computador: para ela vale o "
                   f"{ganchos.nivel()}"] if ganchos.nivel() != maquina else []
    return outra_conta + ([dito[1]] if dito and dito[0] == "info" else [])


def _descer_sem_senha(valor: str) -> bool:
    if not (os.access(BAIXAR, os.X_OK) and os.access(PKEXEC, os.X_OK)):
        return False
    try:                                       # sem sessão ativa (ssh) o polkit recusa; o sudo resolve
        subprocess.run([PKEXEC, BAIXAR, valor], capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return ganchos.nivel_da_maquina() == int(valor)


def trocar(valor: str | None) -> int:
    if valor not in ("0", "1", "2", "3"):
        print("gros: uso: gros agent level 0|1|2|3", file=sys.stderr)
        return 1
    novo, atual = int(valor), ganchos.nivel_da_maquina()
    pede_senha = novo > atual or novo == atual >= 2
    if pede_senha and not sys.stdin.isatty():
        print("gros: subir o nível de autonomia só num terminal de verdade, por você.", file=sys.stderr)
        return 1
    if novo < atual and os.geteuid() != 0 and _descer_sem_senha(valor):
        print(f"nível de autonomia do agente: {novo}")
    else:
        # -k: pede a senha mesmo com uma guardada (ADR 0012 §10)
        prefixo = [] if os.geteuid() == 0 else [SUDO, "-k"] if pede_senha else [SUDO]
        r = subprocess.run([*prefixo, ganchos.ajudante("definir-nivel"), valor])
        if r.returncode != 0:
            return r.returncode
    if novo != atual:
        registro.anotar({"tipo": "aviso", "origem": "dono", "resumo": f"nível de autonomia: {atual} -> {novo}"})
        abertas = sessoes(_uid())
        if abertas:
            print(f"{abertas} sessão(ões) do Claude aberta(s): o portão já segue o nível {novo} nelas, mas o jeito de pedir "
                  "permissão só muda quando você fechar e abrir de novo.")
    return 0


def cli(acao: str, valor: str | None) -> int:
    return trocar(valor)
