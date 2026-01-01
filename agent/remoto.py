"""gros agent remote on|off|status: o Remote Control do Claude como serviço do usuário (plano 5.8; ADR 0029).

O servidor é a unidade de usuário gros-remote.service, ligada de fábrica pelo preset do pacote (decisão 8B). Quem decide se ele
pode subir são duas marcas, e não os links do systemd, que qualquer programa da conta troca (ver autorizado()). `off` grava a
marca e mascara a unidade: continua desligada depois de atualizar. `on`, num terminal, desfaz. O estado sai em `gros agent status` (linhas) e em `gros agent status json`, chave "remote" (estado).
Instalado em /usr/lib/gros/agent/remoto.py (packages/gros-agent/montar.d/remoto.sh). Só biblioteca padrão.
"""
from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import ganchos  # noqa: E402
import operar  # noqa: E402
import registro  # noqa: E402

UNIDADE = "gros-remote.service"
ESPERA = "gros-remote.path"              # sobe o servidor quando o login do Claude aparece
CLAUDE = ganchos.ajuste("GROS_CLAUDE", "/usr/bin/claude")
# o mesmo comando do ExecStart da unidade (tests/test_remoto.py compara). --spawn evita a pergunta do modo
OPCOES = ["remote-control", "--name", socket.gethostname(), "--spawn=same-dir"]
# credenciais que passam na frente do login por assinatura e que o Remote Control recusa; a unidade também as tira
CREDENCIAIS_DO_AMBIENTE = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
# do root, escrita pelo postinst: "*" na instalação nova; na atualização, o UID de quem já tinha ligado
DE_FABRICA = os.path.join(ganchos.ajuste("GROS_VAR_AGENTE", "/var/lib/gros/agent"), "remoto-de-fabrica")
DE_PE_S = float(ganchos.ajuste("GROS_REMOTO_DE_PE_S", "20"))     # quanto o serviço tem de durar para "ligou"

RISCO = """Remote Control: conduzir o Claude desta máquina pelo celular ou por claude.ai/code.

  RISCO: quem controlar a sua conta Claude controla esta máquina, que tem sudo (nível de autonomia agora: {nivel}).
  As travas do GROS continuam valendo, e Meta+Shift+C derruba tudo. Nenhuma porta é aberta.
  A conversa das sessões remotas fica guardada nos servidores da Anthropic.

  ANTES DE LIGAR: em claude.ai, nas configurações da sua conta, ative os dispositivos confiáveis
  ("Require trusted devices"). Assim, só um aparelho que você cadastrou consegue comandar.
"""
PERGUNTAS = """
O servidor vai rodar uma vez aqui, porque ele pode fazer perguntas que o serviço não tem como responder:
  Trust ...?               confiar na pasta de trabalho do Operador: responda y
  Enable Remote Control?   ativar o recurso: responda y
Quando aparecer o endereço em claude.ai/code, aperte Ctrl+C: o serviço assume dali.
"""


def pasta() -> str:
    """A pasta do Operador: a de trabalho (k21) ou, sem ela, a do agente."""
    base = ganchos.ajuste("GROS_PASTA_OPERADOR", "/var/lib/gros/agent")
    trabalho = os.path.join(base, "trabalho")
    return trabalho if os.path.isdir(trabalho) else base


def _sc(*args):
    """systemctl do usuário; com sudo, o do dono da sessão."""
    alvo = ["--user"]
    if os.geteuid() == 0:
        alvo.append(f"--machine={operar._usuario_alvo()}@.host")
    return operar._rodar(["systemctl", *alvo, *args], timeout=30)


def _erro(texto: str, codigo: int = 1) -> int:
    print(f"gros: {texto}", file=sys.stderr)
    return codigo


# ---------------------------------------------------------------- estado

def logado() -> bool:
    """Só a existência do arquivo do login por assinatura; o conteúdo nunca é lido. O token do
    `claude setup-token` não cria este arquivo e não serve para o Remote Control."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.exists(os.path.join(base, ".credentials.json"))


def impedimento() -> str:
    """Por que o servidor não pode rodar agora ("" = pode). Vale para o `on` e para o ExecCondition da unidade."""
    if ganchos.parado():
        return "agente em parada de emergência (para voltar: gros agent start)"
    if ganchos.nivel() == 0:
        return "agente desligado, nível 0 (para mudar: gros agent level 1)"
    if not ganchos.e_dono():
        return "esta conta não administra o computador; o Remote Control é só do dono"
    if not os.access(CLAUDE, os.X_OK):
        return "o Claude Code não está instalado (gros install claude)"
    if not logado():
        return "falta o login do Claude por assinatura: rode gros claude e use /login (o token do claude setup-token não serve)"
    return ""


def _conta():
    """De quem é o Remote Control: quem roda ou, com sudo, o dono da sessão. A pasta pessoal vem do cadastro, porque o HOME
    da sessão o agente consegue trocar."""
    import pwd
    return pwd.getpwnam(operar._usuario_alvo() or "root") if os.geteuid() == 0 else pwd.getpwuid(os.getuid())


def marca() -> str:
    """O que o dono escolheu com on ou off. Fica na pasta da reserva da auditoria, que o portão nega ao agente em qualquer
    nível, também quando ele tenta apagar ou mover uma pasta de cima."""
    return os.path.join(ganchos.ajuste("GROS_ESTADO_AGENTE", os.path.join(_conta().pw_dir, ".local/state/gros/agent")), "remoto")


def _ler(caminho: str) -> str | None:
    """None = o arquivo não existe. O que existe e não dá para ler sai como "", que não autoriza nada."""
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read(65536).strip()
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return ""


def autorizado() -> bool:
    """O Remote Control está ligado para esta conta? Vale o que o dono escolheu; sem escolha, a marca de fábrica."""
    escolha = _ler(marca())
    if escolha is not None:
        return escolha == "ligado"
    return bool({"*", str(_conta().pw_uid)} & set((_ler(DE_FABRICA) or "").split()))


def _marcar(valor: str) -> bool:
    """Grava a escolha do dono. Com sudo, quem escreve na pasta dele é um processo dele, e não o root."""
    c = _conta()
    como = {"user": c.pw_uid, "group": c.pw_gid, "extra_groups": []} if os.geteuid() == 0 else {}
    gravar = 'umask 077; mkdir -p "${1%/*}" && printf "%s\\n" "$2" > "$1.novo" && mv -f "$1.novo" "$1"'
    operar._rodar(["/bin/sh", "-c", gravar, "sh", marca(), valor], **como)
    return _ler(marca()) == valor


def _unidade() -> dict:
    r = _sc("show", UNIDADE, "--property=LoadState,ActiveState,SubState,UnitFileState,ExecMainStatus,MainPID")
    return dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x) if r.returncode == 0 else {}


def _habilitada(u: dict) -> bool:
    return u.get("UnitFileState", "").startswith("enabled") and autorizado()


def situacao(u: dict | None = None) -> tuple[str, str]:
    """(ligado | esperando | desligado | caido | desconhecido, motivo). "esperando" = ligado, mas falta algo que não é
    defeito: o Claude Code, o login."""
    u = _unidade() if u is None else u
    if u.get("LoadState") not in ("loaded", "masked"):
        return "desconhecido", "o systemd do usuário não respondeu ou falta a unidade gros-remote.service"
    if u.get("ActiveState") == "active":
        return "ligado", "" if _habilitada(u) else "só até você sair da sessão"
    tentando = u.get("ActiveState") == "activating"
    if not _habilitada(u) and not tentando:
        return "desligado", ""
    motivo = impedimento()
    if motivo and not ganchos.e_dono():
        return "desligado", motivo
    if motivo and not (ganchos.parado() or ganchos.nivel() == 0):
        # a espera sai junto na emergência e no nível 0, e só volta com a sessão
        sozinho = _sc("is-active", ESPERA).returncode == 0
        return "esperando", motivo + ("; ele sobe sozinho depois disso" if sozinho else
                                      "; depois disso ele volta no próximo login da sessão ou com: gros agent remote on")
    if not motivo and tentando:
        motivo = (f"o servidor saiu com código {u.get('ExecMainStatus', '?')} e tenta de novo sozinho; se for a primeira vez, "
                  "abra o Operador (gros claude) e confie na pasta, ou rode: gros agent remote on")
    return "caido", motivo or "o serviço não está rodando; volta no próximo login ou com: gros agent remote on"


def estado() -> dict:
    qual, motivo = situacao()
    return {"remote": {"estado": qual, "motivo": motivo}}


def _ultima_do_servidor() -> str:
    """A última linha que o servidor escreveu, sem os códigos de cor e de cursor do terminal."""
    r = operar._rodar(["journalctl", "--user", "-u", UNIDADE, "-t", "gros-remote", "-n", "20", "-o", "cat", "--no-pager"], timeout=15)
    texto = re.sub(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)?|.)", "", r.stdout if r.returncode == 0 else "")
    linhas = [x for x in ("".join(c for c in y if c.isprintable()).strip() for y in texto.splitlines()) if x]
    return linhas[-1][:300] if linhas else ""


def linhas() -> list[str]:
    qual, motivo = situacao()
    nome = {"caido": "ligado, mas CAÍDO", "esperando": "ligado, esperando"}.get(qual, qual)
    out = [f"Remote Control: {nome}" + (f" ({motivo})" if motivo else "")]
    ultima = _ultima_do_servidor() if qual == "caido" else ""
    return out + ([f"  o servidor disse: {ultima}"] if ultima else [])


# ---------------------------------------------------------------- ligar e desligar

def _rodar_no_terminal() -> None:
    """O servidor em primeiro plano, para as perguntas da primeira vez. O código de saída não decide nada: a
    documentação não diz qual é o do Ctrl+C. Quem decide é o serviço ficar de pé."""
    env = {k: v for k, v in os.environ.items() if k not in CREDENCIAIS_DO_AMBIENTE}
    env["GROS_APROVACAO_NA_TELA"] = "0"
    antes = signal.signal(signal.SIGINT, lambda *_: None)        # o Ctrl+C é do servidor, não do gros
    try:
        subprocess.run([CLAUDE, *OPCOES], cwd=pasta(), env=env)
    finally:
        signal.signal(signal.SIGINT, antes)


def _ficou_de_pe() -> bool:
    """O mesmo processo do servidor ativo por DE_PE_S seguidos."""
    pid, fim = None, time.monotonic() + DE_PE_S
    while True:
        u = _unidade()
        if u.get("ActiveState") != "active" or u.get("MainPID", "0") == "0" or pid not in (None, u["MainPID"]):
            return False
        pid = u["MainPID"]
        if time.monotonic() >= fim:
            return True
        time.sleep(min(1, DE_PE_S))


def _apagar() -> dict:
    """Marca, para e mascara, um de cada vez: se um falhar, os outros ainda valem. Mascarar (link em ~/.config) e não
    desabilitar: quem liga é um link do sistema, que o disable do usuário não desfaz. A máscara vem depois: sem o arquivo da
    unidade valeria o prazo padrão de 90 s para parar."""
    _marcar("desligado")
    for u in (ESPERA, UNIDADE):
        _sc("stop", u)
    _sc("reset-failed", UNIDADE)                     # quem ignora o TERM e é morto fica "failed", e não foi falha
    for u in (ESPERA, UNIDADE):
        _sc("mask", u)
    return _unidade()


def _acender() -> bool:
    """Tira a máscara e liga nesta conta, para valer também onde o preset não passou (máquina que veio de versão antiga)."""
    _sc("unmask", ESPERA, UNIDADE)
    ok = _sc("enable", ESPERA, UNIDADE).returncode == 0
    _sc("start", ESPERA)
    return ok


def _como_estava(ja_era: bool) -> str:
    """O `on` que não deu certo: o que estava desligado volta a desligado; o ligado segue ligado, tentando sozinho."""
    if ja_era:
        _sc("start", ESPERA, UNIDADE)
        return "o Remote Control continua ligado e tenta de novo sozinho (para desligar: gros agent remote off)"
    _apagar()
    return "o Remote Control ficou desligado"


def ligar() -> int:
    if os.geteuid() == 0:
        return _erro("rode sem sudo: o Remote Control é um serviço do seu usuário.")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _erro("'gros agent remote on' só roda num terminal de verdade, por você.")
    motivo = impedimento()
    if motivo:
        return _erro(f"Remote Control não ligado: {motivo}.")
    u = _unidade()
    qual, motivo = situacao(u)
    if qual == "desconhecido":
        return _erro(f"Remote Control não ligado: {motivo}.")
    ja_era = _habilitada(u)
    if qual == "ligado" and ja_era:
        print("O Remote Control já está ligado. Para desligar: gros agent remote off")
        return 0
    try:
        if ja_era:                                   # ligado, só que caído: antes das perguntas, tenta levantar
            print("O Remote Control está ligado, mas fora do ar. Levantando...")
            _sc("start", ESPERA)
            _sc("restart", UNIDADE)
            if _ficou_de_pe():
                print("Remote Control no ar. Para desligar: gros agent remote off")
                return 0
        else:
            print(RISCO.format(nivel=ganchos.nivel()))
            if input("Digite SIM para ligar: ").strip() != "SIM":
                return _erro("cancelado; o Remote Control não foi ligado.")
            if not _marcar("ligado"):
                return _erro(f"não consegui gravar {marca()}; o Remote Control não foi ligado.")
            _sc("unmask", ESPERA, UNIDADE)
        print(PERGUNTAS)
        _sc("stop", UNIDADE)                         # dois servidores na mesma pasta disputariam as sessões
        _rodar_no_terminal()
        print(f"\nConferindo se o serviço fica de pé por {DE_PE_S:.0f} segundos...")
        _sc("start", UNIDADE)
        ok = _ficou_de_pe() and _acender()
    except (KeyboardInterrupt, EOFError, OSError) as e:
        return _erro(f"interrompido ({type(e).__name__}); {_como_estava(ja_era)}.")
    if not ok:
        ultima = _ultima_do_servidor()
        return _erro(f"o serviço não ficou de pé; {_como_estava(ja_era)}."
                     + (f"\n  o servidor disse: {ultima}" if ultima else "")
                     + "\n  Tente de novo e responda y às perguntas. O registro: journalctl --user -u gros-remote")
    registro.anotar({"tipo": "aviso", "origem": "dono", "resumo": "Remote Control ligado (gros agent remote on)"})
    print(f"Remote Control ligado. No app do Claude, aba Code, procure \"{socket.gethostname()}\".\n"
          "Ele volta sozinho em cada login. Para desligar: gros agent remote off")
    return 0


def desligar() -> int:
    """Nunca pergunta nada, e só diz que desligou depois de conferir."""
    u = _apagar()
    if situacao(u)[0] != "desligado":
        return _erro("NÃO consegui confirmar que o Remote Control desligou. Para derrubar tudo: gros agent stop")
    if autorizado():
        return _erro(f"o Remote Control parou, mas não consegui gravar {marca()}, e ele pode voltar no próximo login da sessão. "
                     "Confira o disco cheio e a permissão dessa pasta, e rode de novo.")
    registro.anotar({"tipo": "aviso", "origem": "dono", "resumo": "Remote Control desligado (gros agent remote off)"})
    print("Remote Control desligado.")
    return 0


def cli(acao, valor) -> int:
    if valor in (None, "status"):
        print("\n".join(linhas()))
        return 0
    if valor not in ("on", "off"):
        return _erro("uso: gros agent remote on|off|status", 2)
    return ligar() if valor == "on" else desligar()


if __name__ == "__main__":
    # só para o ExecCondition da unidade: não há aqui um jeito de subir o servidor
    if sys.argv[1:] != ["pode-subir"]:
        sys.exit(_erro("uso: remoto.py pode-subir (o comando do dono é gros agent remote)", 2))
    porque = impedimento() if autorizado() else "está desligado nesta conta (para ligar: gros agent remote on)"
    sys.exit(_erro(f"Remote Control não sobe: {porque}") if porque else 0)
