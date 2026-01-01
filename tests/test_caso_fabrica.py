"""O caso-fabrica.py contra uma VM de mentira: passa numa instalação boa e reprova, pelo nome, cada coisa que não veio de
fábrica. As condições de espera rodam num bash de verdade."""
import re
import subprocess
import sys

import pytest

from test_casos_agente import GrosFalso, carregar, rodar  # noqa: F401 — `rodar` é a fixture

fabrica = carregar("caso-fabrica")


class Fabrica(GrosFalso):
    """Uma instalação nova: nível 3, Remote Control ligado esperando o login."""

    def __init__(self, *defeitos, login=False):
        super().__init__(*defeitos, novo=True)
        self.nivel = 1 if "nasce_no_1" in self.defeitos else 3
        self.login, self.no_ar, self.desligado, self.avisou, self.coberto = login, False, False, False, False
        self.mascara = False

    def sobe(self):
        self.no_ar = self.login and self.coberto and not self.desligado and not self.parado and self.nivel > 0

    def vm_esperar(self, *_):
        return 0, "login:"

    def vm_serial(self, texto):
        r = super().vm_serial(texto)
        if "terminate-user" in texto:
            self.desligado = self.desligado and ("so_a_mascara" not in self.defeitos or self.mascara)
            self.sobe()
        return r

    def parar(self):
        super().parar()
        self.no_ar = False

    def ac_comando(self, a):
        c, sim = a["comando"], lambda v, s="": {"codigo": 0 if v else 1, "saida": s, "erro": ""}
        tempo = "3100" if "lento" in self.defeitos else "400"
        if "definir-nivel 0" in c:
            self.nivel, self.no_ar = 0, "nivel_0_deixa" in self.defeitos
            return sim(not self.no_ar, "" if self.no_ar else tempo)
        if "gros agent stop" in c:
            self.parar()
            return sim(True, tempo)
        if "umount" in c:
            self.coberto, self.nivel = False, 3
        elif "mount --bind" in c:
            self.coberto = True
        elif "definir-nivel 3" in c:
            self.nivel = 3
        elif c.startswith("mkdir -p ~/.claude"):
            self.login = True
            if "login_nao_acorda" not in self.defeitos:
                self.sobe()
        elif c.startswith("test -e ~/.claude"):
            return sim(self.login)
        elif c.startswith("rm -f ~/.claude"):
            self.login = self.no_ar = False
        elif "remote off" in c:
            self.desligado, self.no_ar = "off_nao_pega" not in self.defeitos, False
            self.mascara = self.desligado
            return sim(True)
        elif "unmask" in c:
            self.mascara, self.desligado = False, "rm -f ~/.local/state/gros/agent/remoto;" not in c
        elif c.startswith("rm -f ~/.config/systemd/user/gros-remote.service"):
            self.mascara = False
        elif "sleep 5; systemctl --user --failed" in c:
            if "espera_viva" in self.defeitos:
                self.sobe()
            return sim(not self.no_ar, "gros-remote.service loaded failed failed" if "fica_em_falha" in self.defeitos else "")
        elif "dpkg-reconfigure" in c:
            self.desligado = self.desligado and "atualizar_religa" not in self.defeitos
            return sim(True, str(self.nivel))
        elif "sleep 5; gros agent remote status" in c:
            return sim(not self.no_ar, "Remote Control: " + ("ligado" if self.no_ar else "desligado"))
        elif "gros agent remote status" in c:
            return sim(True, "Remote Control: " + ("ligado" if self.no_ar else "desligado" if "remote_desligado" in self.defeitos
                                                    else "ligado, esperando (falta o login do Claude)"))
        elif "gros agent status" in c:
            return sim(True, "Remote Control: ligado")
        elif "is-active -q gros-remote.service" in c:
            return sim(self.no_ar, "900")
        elif "gros-remote.path" in c:
            return sim(True, "active")
        elif "nivel-aviso" in c:
            return sim(True, "/var/lib/gros/agent/nivel-aviso" if "nasce_no_1" in self.defeitos else "")
        elif "--conferir" in c:
            return sim("trava_faltando" not in self.defeitos)
        elif "avisar_nivel" in c:
            return sim(True, "True True" if "aviso_repete" in self.defeitos else "True False")
        elif "portao-de-risco" in c:                      # o portão de verdade: cala para o dono, e nega sudo a qualquer conta
            if '"Write"' not in c or "bypassPermissions" not in c:
                return sim(True, '{"permissionDecision": "deny", "permissionDecisionReason": "nada roda como administrador"}')
            if "runuser -u gros-visita" not in c:
                return sim(True, '{"permissionDecision": "ask"}' if "dono_no_1" in self.defeitos else "")
            return sim(True, "" if "visita_no_3" in self.defeitos else
                       '{"permissionDecision": "ask", "permissionDecisionReason": "GROS: esta conta não administra o computador"}')
        elif "-M gros-visita@ start" in c:
            return sim(True, "active" if "visita_com_remote" in self.defeitos else "inactive")
        else:
            return super().ac_comando(a)
        return sim(True)


def test_instalacao_boa_passa_e_a_vm_volta_como_estava(rodar):  # noqa: F811
    vm = Fabrica()
    cod, r, _ = rodar(fabrica, vm)
    assert cod == 0, r["falha"]
    assert not r["nao_se_aplica"] and len(r["itens"]) >= 22
    assert (r["numeros"]["remote_nível_0_ms"], r["numeros"]["remote_emergência_ms"]) == (400, 400)
    assert (vm.nivel, vm.login, vm.coberto, vm.desligado, vm.parado) == (3, False, False, False, False)


@pytest.mark.parametrize("defeito,item", [
    ("nasce_no_1", "nasceu no nível 3"), ("trava_faltando", "travas estão no lugar"), ("portao_aberto", "piso é negado"),
    ("aviso_repete", "uma vez só"), ("visita_no_3", "não administra a máquina"),
    ("dono_no_1", "conta do dono escreve"), ("espera_viva", "de volta ao nível 3, sem sair da sessão"),
    ("espera_viva", "depois do gros agent start, sem sair da sessão"), ("fica_em_falha", "sem nada em falha"),
    ("so_a_mascara", "sem a máscara do systemd"), ("visita_com_remote", "sobe para ela"),
    ("remote_desligado", "ligado, esperando"), ("login_nao_acorda", "subiu sozinho"), ("nivel_0_deixa", "nível 0: derruba"),
    ("lento", "emergência: derruba"), ("off_nao_pega", "desligado continua desligado"),
    ("atualizar_religa", "desligado continua desligado")])
def test_defeito_reprova_pelo_nome(rodar, defeito, item):  # noqa: F811
    cod, r, _ = rodar(fabrica, Fabrica(defeito))
    assert cod == 1 and item in r["falha"], r["falha"]


def test_login_de_verdade_na_vm_nao_e_tocado(rodar):  # noqa: F811
    vm = Fabrica(login=True)
    cod, r, _ = rodar(fabrica, vm)
    assert cod == 1 and vm.login and "'remote' chegou ao fim" in r["falha"]


@pytest.mark.skipif(sys.platform == "win32", reason="bash de verdade: só no Linux")
def test_a_espera_mede_e_deixa_terminar_quem_ficou_em_segundo_plano(tmp_path):
    def bash(c):
        r = subprocess.run(["bash", "-c", c], cwd=tmp_path, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout.strip()
    cod, ms = bash("(sleep 0.3; touch x; sleep 0.5; touch fim) & " + fabrica.esperar("test -e x", 5))
    assert cod == 0 and 250 < int(ms) < 1500 and (tmp_path / "fim").exists()
    assert bash(fabrica.esperar("false", 1)) == (1, "")
    for condicao in (fabrica.NO_AR, fabrica.FORA, f"! kill -0 $(cat {fabrica.PID}) 2>/dev/null"):
        assert subprocess.run(["bash", "-n", "-c", fabrica.esperar(condicao, 1)]).returncode == 0
    assert re.search(r"^trap '' TERM$", fabrica.CLAUDE_FALSO, re.M)
    assert subprocess.run(["bash", "-n"], input=fabrica.CLAUDE_FALSO, text=True).returncode == 0
