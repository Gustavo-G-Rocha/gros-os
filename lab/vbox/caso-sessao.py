#!/usr/bin/env python3
"""Prova os padrões da sessão do GROS (ADR 0040) numa VM já instalada, com a tela e o teclado de verdade.

    python lab/vbox/instalar-iso.py ISO --nome inst --manter          # primeiro: a VM instalada
    python lab/vbox/caso-sessao.py --vm inst --saida D:/gros-lab/relatorios/sessao [--voltas 3]

Cria um usuário novo e o faz entrar sozinho pelo SDDM. Confere: protetor de memória vigiando só os programas, Meta+T,
KRunner sem acordar o PackageKit, o clique do SSH (cancelar nega) e mede a RAM parada e o tempo do login até o
plasmashell pronto, com e sem a tela de abertura. O programa que esgota a RAM é do caso-memoria.py (k38), na a-fraco.

Sai 0 se passou e grava PASTA/resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import json
import re
import shlex
import statistics
import subprocess
import sys
import time
from pathlib import Path

import roteiro
from roteiro import Parou, Roteiro

_spec = importlib.util.spec_from_file_location("instalar_iso", Path(__file__).with_name("instalar-iso.py"))
_instalar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_instalar)
USUARIO, SENHA = _instalar.USUARIO, _instalar.SENHA      # só existem dentro das VMs de teste
NOVO = "k23"
AJUSTES = {"assentar_s": 60, "login_s": 300, "janela_s": 20, "tecla_s": 2}
AUTOLOGIN = "/etc/sddm.conf.d/99-k23-teste.conf"
KSPLASH = f"/home/{NOVO}/.config/ksplashrc"


class Sessao(Roteiro):
    def __init__(self, a: argparse.Namespace):
        super().__init__("Caso de VM: padrões da sessão", a.vm.removeprefix("gros-lab-"))
        with contextlib.suppress(OSError):
            self.pasta.rmdir()                          # a pasta datada do Roteiro não é usada: quem manda é --saida
        self.pasta = Path(a.saida).resolve()
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)
        self.a, self.numeros, self.falhas = a, {}, []
        self.inicio = dt.datetime.now().isoformat(timespec="seconds")

    def item(self, nome: str, passou: bool, detalhe: object = "") -> None:
        self.anotar(nome, bool(passou), str(detalhe))
        if not passou:
            self.falhas.append(nome)
            self.captura("falha-" + re.sub(r"[^a-z0-9]+", "-", nome.lower())[:40].strip("-"))

    def root(self, cmd: str, tempo: float = 120) -> tuple[int, str]:
        return self.sh(f"echo '{SENHA}' | sudo -S -p '' sh -c {shlex.quote(cmd)}", tempo)

    def como(self, cmd: str, tempo: float = 120) -> tuple[int, str]:
        """Roda como o usuário novo, com o ambiente da sessão gráfica dele (o que o systemd do usuário sabe)."""
        dentro = (f"export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus; "
                  f"export $(systemctl --user show-environment | grep -E '^(WAYLAND_DISPLAY|DISPLAY|SSH_AUTH_SOCK|SSH_ASKPASS)='); {cmd}")
        return self.root(f"runuser -u {NOVO} -- bash -c {shlex.quote(dentro)}", tempo)

    def ate(self, cmd: str, tempo: float, passo: float = 1) -> bool:
        fim = time.time() + tempo
        while time.time() < fim:
            if self.root(cmd, 60)[0] == 0:
                return True
            time.sleep(passo)
        return False

    def entrar_na_tela(self) -> float:
        """Reinicia o SDDM (que entra sozinho com o usuário novo) e devolve os segundos do startplasma ao plasmashell pronto."""
        self.root(f"systemctl stop sddm; loginctl terminate-user {NOVO}; sleep 5; sync; echo 3 > /proc/sys/vm/drop_caches; systemctl start sddm", 120)
        if not self.ate(f"systemctl --user -M {NOVO}@ is-active -q plasma-plasmashell.service", AJUSTES["login_s"], 2):
            raise Parou("a sessão do usuário novo não abriu")
        # a hora do início do startplasma e a da ativação do plasmashell saem do mesmo relógio, dentro da VM
        cod, s = self.root("p=$(pgrep -o -u " + NOVO + " -f startplasma-wayland); t=$(cut -d' ' -f22 /proc/$p/stat); "
                           f"a=$(systemctl --user -M {NOVO}@ show plasma-plasmashell.service -p ActiveEnterTimestampMonotonic --value); "
                           "echo LOGIN $t $(getconf CLK_TCK) $a")
        m = re.search(r"LOGIN (\d+) (\d+) (\d+)", s)
        if cod or not m:
            raise Parou(f"não consegui medir o login: {s[-300:]}")
        inicio, hz, pronto = map(int, m.groups())
        return round(pronto / 1e6 - inicio / hz, 2)

    def fechar(self, falha: str = "") -> int:
        falha = "; ".join([*([falha] if falha else []), *self.falhas])
        self.ok = not falha and bool(self.checagens)
        self.relatorio()
        res = {"caso": "sessao", "passou": self.ok, "inicio": self.inicio, "fim": dt.datetime.now().isoformat(timespec="seconds"),
               "vm": f"gros-lab-{self.nome}", "iso": self.a.iso, "numeros": self.numeros,
               "evidencias": sorted(p.name for p in self.pasta.iterdir() if p.is_file()), "falha": falha or None}
        (self.pasta / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if self.ok else 1


def preparar(r: Sessao) -> None:
    if roteiro.vm("estado", r.nome).stdout.strip() != "running":
        r.girar_serial()
        roteiro.vm("ligar", r.nome)
        r.entrar_pela_serial(USUARIO, SENHA, 600)
    elif r.sh("true", 30)[0] != 0:
        r.entrar_pela_serial(USUARIO, SENHA, 600)
    if r.root("true")[0] != 0:
        raise Parou("o sudo do usuário da instalação não aceitou a senha de teste")
    if r.sh("test -e /etc/ssh/ssh_config.d/50-gros.conf && test -e /usr/lib/gros/cli/doctor_memoria.py", 30)[0] != 0:
        raise Parou("esta VM não tem o k23-memoria-e-sessao: instale uma ISO que tenha")
    cod, s = r.root(f"id {NOVO} >/dev/null 2>&1 && {{ loginctl terminate-user {NOVO}; sleep 2; userdel -rf {NOVO}; }}; useradd -m -s /bin/bash {NOVO} && "
                    f"echo '{NOVO}:{SENHA}' | chpasswd && printf '[Autologin]\\nUser={NOVO}\\nSession=plasma\\n' > {AUTOLOGIN}")
    if cod:
        raise Parou(f"não criei o usuário de teste: {s[-300:]}")


def login_e_ram(r: Sessao) -> None:
    r.numeros["login_1o_s"] = r.entrar_na_tela()
    time.sleep(AJUSTES["assentar_s"])
    r.captura("primeiro-login")
    r.root("pkill -f gros-boas-vindas; true")                                  # abre por cima no primeiro login
    _, s = r.sh("free -m; systemd-analyze time", 60)
    m = re.search(r"^Mem:\s+(\d+)\s.*?(\d+)$", s, re.M)
    if m:
        r.numeros["ram_total_mb"], r.numeros["ram_ociosa_mb"] = int(m[1]), int(m[1]) - int(m[2])
    r.numeros["boot"] = next((x for x in s.splitlines() if x.startswith("Startup finished")), "")
    cod, s = r.como("grep -h = ~/.config/kdedefaults/ksplashrc")
    r.item("a tela de abertura é a do tema", "Theme=org.gros." in s, s)


def memoria(r: Sessao) -> None:
    cod, s = r.sh("systemctl is-active systemd-oomd", 30)
    r.item("o systemd-oomd está ligado", cod == 0, s)
    _, s = r.root("oomctl")
    vigia = re.findall(r"Path: (\S+)", s)
    r.item("vigia a app.slice, e nada que tenha o Plasma dentro",
           any(p.endswith("/app.slice") for p in vigia) and not any(re.search(r"(session\.slice|user@\d+\.service)$", p) or p == "/" for p in vigia), s)
    _, s = r.como("gros doctor")
    r.item("o gros doctor diz que há proteção", re.search(r"\[ok +\] falta de RAM", s), s)


def teclado(r: Sessao) -> None:
    r.root(f"pkill -u {NOVO} -x konsole; true")
    r.tecla("meta+t")
    r.item("Meta+T abre o Konsole", r.ate(f"pgrep -u {NOVO} -x konsole", AJUSTES["janela_s"]))
    r.captura("meta-t")
    r.root(f"pkill -u {NOVO} -x konsole; systemctl stop packagekit; true")
    r.tecla("alt+space")
    time.sleep(AJUSTES["tecla_s"] * 2)
    r.digitar("kcalc")
    time.sleep(AJUSTES["tecla_s"] * 2)
    r.captura("krunner")
    r.tecla("enter")
    r.item("o KRunner acha e abre um programa", r.ate(f"pgrep -u {NOVO} -x kcalc", AJUSTES["janela_s"]))
    r.item("o KRunner não acorda o PackageKit", r.root("! pgrep -x packagekitd")[0] == 0)
    r.root(f"pkill -u {NOVO} -x kcalc; true")


def ssh(r: Sessao) -> None:
    """Chave de teste, com senha, posta no ssh-agent com confirmação; quem a usa é o `ssh-keygen -Y sign`, sem servidor."""
    _, s = r.como("ssh -G maquina.exemplo | grep -i addkeystoagent")
    r.item("o ssh guarda a chave pedindo confirmação", "confirm" in s, s)
    cod, s = r.como("rm -rf ~/.ssh ~/t; mkdir -m 700 ~/.ssh ~/t; ssh-keygen -q -t ed25519 -N senha-de-teste -f ~/.ssh/id_ed25519; echo oi > ~/t/a; "
                    "printf '#!/bin/sh\\necho senha-de-teste\\n' > ~/t/s; chmod 700 ~/t/s; "
                    "SSH_ASKPASS=~/t/s SSH_ASKPASS_REQUIRE=force setsid ssh-add -c ~/.ssh/id_ed25519 < /dev/null 2>&1; mv ~/.ssh/id_ed25519 ~/t/guardada")
    r.item("a chave de teste entrou no ssh-agent", "Identity added" in s, s)
    for nome, tecla, assina in (("cancelar nega o uso da chave", "esc", False), ("aceitar libera o uso da chave", r.a.tecla_aceitar, True)):
        r.como("rm -f ~/t/a.sig; setsid ssh-keygen -Y sign -f ~/.ssh/id_ed25519.pub -n teste ~/t/a > ~/t/log 2>&1 < /dev/null & sleep 1")
        abriu = r.ate(f"pgrep -u {NOVO} -x ksshaskpass", AJUSTES["janela_s"])
        time.sleep(AJUSTES["tecla_s"])
        r.captura("ssh-" + ("aceitar" if assina else "cancelar"))
        r.item(f"{nome}: a janela apareceu", abriu)
        r.tecla(*tecla.split())
        r.ate(f"! pgrep -u {NOVO} -x ssh-keygen", AJUSTES["janela_s"])
        _, s = r.como("cat ~/t/log; test -s ~/t/a.sig && echo ASSINOU")
        r.item(nome, ("ASSINOU" in s) == assina, s)


def splash(r: Sessao) -> None:
    tempos: dict[str, list[float]] = {"com": [], "sem": []}
    for _ in range(r.a.voltas):
        for modo, tempos_do_modo in tempos.items():
            r.root(f"rm -f {KSPLASH}" if modo == "com" else
                   f"printf '[KSplash]\\nEngine=none\\nTheme=None\\n' > {KSPLASH}; chown {NOVO}: {KSPLASH}")
            tempos_do_modo.append(r.entrar_na_tela())
            time.sleep(15)
    for modo, t in tempos.items():
        r.numeros[f"login_{modo}_splash_s"] = t
    dif = round(statistics.median(tempos["com"]) - statistics.median(tempos["sem"]), 2)
    r.numeros["custo_do_splash_s"] = dif
    r.item("a tela de abertura custa até 1 s de login (ADR 0040)", dif <= 1.0, tempos)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True)
    ap.add_argument("--saida", required=True)
    ap.add_argument("--iso", default="", help="de que ISO a VM foi instalada (só vai para o resultado)")
    ap.add_argument("--voltas", type=int, default=3, help="logins com e sem a tela de abertura")
    ap.add_argument("--tecla-aceitar", default="enter", help="teclas que dizem sim na janela do ksshaskpass (o Tab leva ao Não)")
    r = Sessao(ap.parse_args(argv))
    falha = ""
    try:
        preparar(r)
        for parte in (login_e_ram, memoria, teclado, ssh, splash):
            r.marco(f"== {parte.__name__}")
            parte(r)
    except (Parou, RuntimeError, subprocess.TimeoutExpired) as e:
        falha = f"interrompido: {e}"
        r.marco(falha)
        r.captura("interrompido")
    finally:
        with contextlib.suppress(Exception):
            r.root(f"rm -f {AUTOLOGIN}; systemctl stop sddm; loginctl terminate-user {NOVO}; sleep 3; userdel -rf {NOVO}; systemctl start sddm")
    return r.fechar(falha)


if __name__ == "__main__":
    sys.exit(main())
