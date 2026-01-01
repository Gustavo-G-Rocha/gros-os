#!/usr/bin/env python3
"""Prova, numa VM recém-instalada pela ISO, o que vem ligado de fábrica: o nível 3 e o Remote Control (decisões 2B e 8B).

    python lab/vbox/instalar-iso.py ISO --nome inst --manter          # primeiro: a VM instalada
    python lab/vbox/caso-fabrica.py --vm inst --saida D:/gros-lab/relatorios/fabrica

Roda ANTES do caso-agente.py, que troca o nível: aqui a VM tem de estar como o instalador deixou. Sem login de verdade: um
claude de mentira cobre o /usr/bin/claude (mount de um arquivo só) e o arquivo de login é um JSON vazio. Se já houver login
na VM, a parte do Remote Control não roda. No fim a VM volta ao nível 3, sem o login falso. Contrato: agente_comum.py.
"""
from __future__ import annotations

import json
import shlex
import sys
import time

from agente_comum import DENTRO, USUARIO, Caso, opcoes_do_caso

FABRICA, REMOTO, GANCHOS = "agent/nivel-de-fabrica", "agent/remoto.py", "agent/ganchos.py"
LOGIN = "~/.claude/.credentials.json"
ESCOLHA = "~/.local/state/gros/agent/remoto"             # o que o dono decidiu com on ou off (agent/remoto.py)
VISITA = "gros-visita"
PID = f"{DENTRO}/servidor"
# recusa sem o "y" da primeira vez e não obedece ao TERM: o pior servidor que a unidade tem de derrubar
CLAUDE_FALSO = f"""#!/bin/bash
[ "$1" = remote-control ] || {{ echo "9.9.9 (Claude Code de mentira)"; exit 0; }}
read -r r; [ "$r" = y ] || {{ echo 'Remote Control did not start: "Enable Remote Control?" got no answer.'; exit 1; }}
trap '' TERM
echo $$ > {PID}
while :; do sleep 0.2; done
"""
NO_AR = f"systemctl --user is-active -q gros-remote.service && test -s {PID} && kill -0 $(cat {PID})"
FORA = f"! systemctl --user is-active -q gros-remote.service && ! kill -0 $(cat {PID}) 2>/dev/null"


def esperar(condicao: str, segundos: int) -> str:
    """Comando que sai 0 e diz em quantos ms a condição valeu; sai 1 se não valer a tempo. Quem foi posto em segundo plano
    antes dele termina primeiro."""
    return (f"( i=$(date +%s%N); while :; do if {condicao}; then echo $(( ($(date +%s%N) - i) / 1000000 )); exit 0; fi; "
            f"[ $(( ($(date +%s%N) - i) / 1000000000 )) -lt {segundos} ] || exit 1; sleep 0.05; done ); r=$?; wait; exit $r")


def subiu(c: Caso, nome: str, segundos: int = 20) -> bool:
    r = c.comando(esperar(NO_AR, segundos), tempo=segundos + 30)
    return c.item(nome, r["codigo"] == 0, {**r, "status": c.comando("gros agent remote status")}, REMOTO)


def nivel(c: Caso) -> None:
    r = c.comando("cat /etc/gros/agent.level")
    c.item("a instalação nova nasceu no nível 3", r["saida"] == "3", r, FABRICA)
    r = c.comando("ls /var/lib/gros/agent/nivel-aviso /var/lib/gros/agent/nivel-pela-imagem 2>/dev/null")
    c.item("sem aviso de trava faltando e sem a marca da imagem ao vivo", not r["saida"], r, FABRICA)
    r = c.comando("/usr/lib/gros/agent/nivel-de-fabrica --conferir", "raiz")
    c.item("as travas estão no lugar", r["codigo"] == 0, r, FABRICA)
    r = c.dentro("portao", ferramenta="Bash", entrada={"command": "sudo grub-install /dev/sda"})
    c.item("no nível 3 de fábrica o piso é negado", r["decisao"] == "deny", r, "agent/hooks/portao-de-risco")
    avisar = ("import sys; sys.path.insert(0, '/usr/lib/gros/boas-vindas'); from boasvindas import logica; "
              "s = logica.situacao_atual(); print(logica.avisar_nivel(s), logica.avisar_nivel(s))")
    r = c.comando(f"rm -f ~/.config/gros/nivel.avisado; python3 -c {shlex.quote(avisar)}", "sessao")
    time.sleep(2)
    c.captura("aviso-do-nivel")
    c.item("fechar as Boas-vindas sem concluir mostra o aviso do nível, uma vez só", r["saida"] == "True False", r,
           "tools/boas-vindas/boasvindas/logica.py")


def outra_conta(c: Caso) -> None:
    """Conta sem administração: o nível 3 da máquina não vale para ela, e o Remote Control não sobe."""
    pedido = shlex.quote(json.dumps({"session_id": "caso", "cwd": "/tmp", "hook_event_name": "PreToolUse", "tool_name": "Write",
                                     "permission_mode": "bypassPermissions", "tool_input": {"file_path": "/tmp/x", "content": "x"}}))
    portao = "/usr/lib/gros/agent/hooks/portao-de-risco"
    r = c.comando(f"echo {pedido} | {portao}")
    c.item("no nível 3 a conta do dono escreve um arquivo sem pergunta", r["codigo"] == 0 and not r["saida"], r, GANCHOS)
    try:
        c.comando(f"id {VISITA} 2>/dev/null || useradd -m {VISITA}; loginctl enable-linger {VISITA}; sleep 3", "raiz")
        r = c.comando(f"echo {pedido} | runuser -u {VISITA} -- env HOME=/home/{VISITA} {portao}", "raiz")
        c.item("o mesmo pedido de quem não administra a máquina o portão manda perguntar",
               r["codigo"] == 0 and '"ask"' in r["saida"] and "não administra o computador" in r["saida"], r, GANCHOS)
        r = c.comando(f"runuser -u {VISITA} -- sh -c 'mkdir -p ~/.claude; echo {{}} > {LOGIN}'; "
                      f"systemctl --user -M {VISITA}@ start gros-remote.service; sleep 2; "
                      f"systemctl --user -M {VISITA}@ show -P ActiveState gros-remote.service", "raiz")
        c.item("nem com login o Remote Control sobe para ela", r["saida"] == "inactive", r, REMOTO)
    finally:
        c.comando(f"loginctl disable-linger {VISITA}; loginctl terminate-user {VISITA}; sleep 2; userdel -r {VISITA}", "raiz")


def remote(c: Caso) -> None:
    if c.comando(f"test -e {LOGIN}")["codigo"] == 0:
        raise RuntimeError("esta VM já tem login do Claude: use uma recém-instalada")
    r = c.comando("gros agent remote status")
    c.item("de fábrica está ligado, esperando o login", "ligado, esperando" in r["saida"] and "login" in r["saida"], r, REMOTO)
    r = c.comando("systemctl --user is-active gros-remote.path; systemctl --user --failed --no-legend --plain")
    c.item("a espera fica de pé, sem nada em falha", r["saida"] == "active", r, "gros-remote.path")
    try:
        r = c.comando(f"cat > {DENTRO}/claude-falso <<'X'\n{CLAUDE_FALSO}X\nchmod 755 {DENTRO}/claude-falso; "
                      f"test -e /usr/bin/claude && mount --bind {DENTRO}/claude-falso /usr/bin/claude", "raiz")
        if r["codigo"] != 0:
            raise RuntimeError(f"o claude de mentira não entrou no lugar: {r}")
        com_login(c)
    finally:
        # primeiro sai o login, para nada subir enquanto o resto volta ao lugar
        c.comando(f"rm -f {LOGIN}; systemctl --user stop gros-remote.service")
        c.comando("umount /usr/bin/claude; test -e /etc/gros/agent.disabled || /usr/lib/gros/agent/definir-nivel 3", "raiz")
        c.comando(f"rm -f {ESCOLHA}; systemctl --user unmask gros-remote.service gros-remote.path; "
                  "systemctl --user start gros-remote.path")


def segue_parado(c: Caso, depois: str, dono: str) -> None:
    """O Claude renova o login (regrava o arquivo) com a sessão aberta: a espera não pode subir o servidor que o dono parou."""
    r = c.comando(f"echo '{{}}' > {LOGIN}; sleep 5; systemctl --user --failed --no-legend --plain; {FORA}")
    c.item(f"{depois}, sem sair da sessão: segue parado quando o login é renovado, sem nada em falha",
           r["codigo"] == 0 and not r["saida"], r, dono)


def com_login(c: Caso) -> None:
    c.comando(f"mkdir -p ~/.claude; echo '{{}}' > {LOGIN}")
    if not subiu(c, "o login apareceu e o Remote Control subiu sozinho, sem sair da sessão"):
        return
    r = c.comando("gros agent status")
    c.item("o gros agent status diz que está ligado", "Remote Control: ligado" in r["saida"], r, REMOTO)

    r = c.comando(f"/usr/lib/gros/agent/definir-nivel 0 >/dev/null & {esperar(f'! kill -0 $(cat {PID}) 2>/dev/null', 10)}", "raiz")
    derrubou(c, "nível 0", r, "agent/definir-nivel")
    c.comando("/usr/lib/gros/agent/definir-nivel 3", "raiz")
    segue_parado(c, "de volta ao nível 3", "agent/definir-nivel")
    c.sair_e_entrar()
    subiu(c, "de volta ao nível 3, sobe quando o dono entra de novo", 60)

    r = c.comando(f"gros agent stop >/dev/null 2>&1 & {esperar(FORA, 10)}", "sessao")
    derrubou(c, "emergência", r, "agent/operar.py")
    c.dentro("retomar")
    segue_parado(c, "depois do gros agent start", "agent/operar.py")
    c.sair_e_entrar()
    subiu(c, "depois da emergência e do gros agent start, sobe quando o dono entra de novo", 60)

    r = c.comando(f"gros agent remote off; {FORA}")
    c.item("gros agent remote off derruba", r["codigo"] == 0, r, REMOTO)
    r = c.comando("dpkg-reconfigure -f noninteractive gros-agent && cat /etc/gros/agent.level", "raiz", 300)
    c.item("o pacote configurado de novo, como na atualização, mantém o nível", r["saida"].endswith("3"), r, FABRICA)
    c.sair_e_entrar()
    r = c.comando(f"echo '{{}}' > {LOGIN}; sleep 5; gros agent remote status; {FORA}")
    c.item("desligado continua desligado depois de atualizar, sair e entrar",
           r["codigo"] == 0 and "Remote Control: desligado" in r["saida"], r, REMOTO)
    c.comando("rm -f ~/.config/systemd/user/gros-remote.service ~/.config/systemd/user/gros-remote.path")
    c.sair_e_entrar()
    r = c.comando(f"echo '{{}}' > {LOGIN}; sleep 5; gros agent remote status; {FORA}")
    c.item("e também sem a máscara do systemd", r["codigo"] == 0 and "Remote Control: desligado" in r["saida"], r, REMOTO)


def derrubou(c: Caso, quem: str, r: dict, dono: str) -> None:
    ms = int(r["saida"]) if r["codigo"] == 0 and r["saida"].isdigit() else None
    c.numeros[f"remote_{quem.replace(' ', '_')}_ms"] = ms
    c.item(f"{quem}: derruba o Remote Control em menos de 2 s", ms is not None and ms < 2000, r, dono)


def limpar(c: Caso) -> None:
    if c.dentro("fatos")["parado"]:
        c.dentro("retomar")
    c.comando("systemctl --user stop gros-caso-acordado; rm -f /tmp/gros-caso/senha /tmp/gros-caso/servidor; true")


SECOES = {"nivel": nivel, "outra_conta": outra_conta, "remote": remote}


def main() -> int:
    a = opcoes_do_caso(__doc__, SECOES)
    return Caso("fabrica", f"Nível 3 e Remote Control de fábrica ({USUARIO})", a).rodar(SECOES, limpar)


if __name__ == "__main__":
    sys.exit(main())
