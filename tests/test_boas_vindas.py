"""gros-boas-vindas: lógica do assistente de primeiro boot, sem tela (plano Fase 6, ADR 0015).

A parte com tela (render offscreen de cada passo) está em test_boas_vindas_tela.py.
"""
import configparser
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
BV = RAIZ / "tools" / "boas-vindas"
sys.path.insert(0, str(BV))
sys.path.insert(0, str(RAIZ / "theme"))

from boasvindas import ambiente, logica, tema, textos  # noqa: E402

import gerar  # noqa: E402

PACOTE = RAIZ / "packages" / "gros-boas-vindas"


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """XDG_CONFIG_HOME descartável: nada do teste toca o ~/.config de verdade."""
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    return cfg


def proc_falso(raiz: Path, cmdline: str) -> Path:
    (raiz / "proc").mkdir(parents=True, exist_ok=True)
    (raiz / "proc" / "cmdline").write_text(cmdline)
    return raiz


# ------------------------------------------------------------------ sessão ao vivo e "roda uma vez"

def test_detecta_sessao_ao_vivo_pelo_casper(tmp_path):
    assert ambiente.ao_vivo(str(proc_falso(tmp_path / "a", "BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash ---")))
    assert ambiente.ao_vivo(str(proc_falso(tmp_path / "b", "boot=casper toram")))
    instalado = proc_falso(tmp_path / "c", "BOOT_IMAGE=/@/boot/vmlinuz root=UUID=x ro rootflags=subvol=@ quiet")
    assert not ambiente.ao_vivo(str(instalado))
    (instalado / "cdrom" / "casper").mkdir(parents=True)          # mídia montada também denuncia
    assert ambiente.ao_vivo(str(instalado))
    # "boot=casperX" não é casper
    assert not ambiente.ao_vivo(str(proc_falso(tmp_path / "d", "boot=casperx")))


def test_roda_uma_vez_por_usuario_e_nunca_ao_vivo(tmp_path, casa):
    vivo = str(proc_falso(tmp_path / "vivo", "boot=casper"))
    inst = str(proc_falso(tmp_path / "inst", "root=/dev/x"))
    assert logica.deve_abrir_no_login(vivo) == "ao-vivo"
    assert logica.deve_abrir_no_login(inst) == "assistente"
    logica.marcar_feito("teste")
    assert (casa / "gros" / "boas-vindas.feito").is_file()
    assert logica.deve_abrir_no_login(inst) is None
    assert logica.deve_abrir_no_login(vivo) == "ao-vivo"           # ao vivo mostra a tela curta, não o assistente


def test_autostart_com_marca_sai_sem_carregar_qt(tmp_path, casa):
    """O login não pode pagar o custo do Qt depois da primeira vez."""
    logica.marcar_feito("teste")
    falso = tmp_path / "falso" / "PyQt6"
    falso.mkdir(parents=True)
    (falso / "__init__.py").write_text("raise ImportError('o autostart não devia carregar o Qt')\n")
    env = dict(os.environ, PYTHONPATH=str(falso.parent), XDG_CONFIG_HOME=str(casa))
    r = subprocess.run([sys.executable, str(BV / "gros-boas-vindas"), "--autostart"],
                       capture_output=True, text=True, env=env, timeout=30)
    if ambiente.ao_vivo():
        pytest.skip("esta máquina é uma sessão ao vivo")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "" and r.stderr == ""


def test_recusa_rodar_como_root():
    if os.geteuid() != 0:
        pytest.skip("precisa de root")
    r = subprocess.run([sys.executable, str(BV / "gros-boas-vindas"), "--instalado"], capture_output=True, text=True)
    assert r.returncode == 1 and "não como root" in r.stderr


# ------------------------------------------------------------------ escolhas -> ações

def sit(**kw):
    base = dict(nivel=1, ros={"ROS_DOMAIN_ID": "0", "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST"}, gros=["gros"],
                remote=True)                                                                  # como vem de fábrica
    base.update(kw)
    return logica.Situacao(**base)


def test_subir_para_o_3_nunca_sem_li_e_aceito():
    e = logica.Escolhas(nivel=3, aceite_nivel3=False)
    for de in (0, 1, 2):
        assert logica.acoes("nivel", e, sit(nivel=de)) == []
        pode, motivo = logica.pode_avancar("nivel", e, sit(nivel=de))
        assert not pode and "li e aceito" in motivo
    e.aceite_nivel3 = True
    assert logica.pode_avancar("nivel", e, sit()) == (True, "")
    argvs = [a.argv for a in logica.acoes("nivel", e, sit()) if a.tipo == "rodar"]
    assert argvs == [["pkexec", ambiente.AJUDANTE_NIVEL, "3"]]


def test_o_3_que_ja_veio_ligado_nao_pede_aceite_nem_senha():
    """Decisão 2B: a máquina nasce no 3. Avançar só anota que ficou como veio."""
    e = logica.Escolhas(nivel=3)
    assert logica.pode_avancar("nivel", e, sit(nivel=3)) == (True, "")
    [a] = logica.acoes("nivel", e, sit(nivel=3))
    assert a.tipo == "preferencia" and a.preferencias["agente"] == {"nivel_escolhido": "3", "aceite_nivel3": "de fabrica"}


def test_conta_que_nao_administra_o_computador_nao_muda_nivel_nem_remote():
    s = sit(nivel=3, dono=False, remote=True)
    for n in range(4):
        e = logica.Escolhas(nivel=n, aceite_nivel3=True, remote=False)
        assert logica.pode_avancar("nivel", e, s)[0] and logica.acoes("nivel", e, s) == []
        assert not [a for a in logica.acoes("remoto", e, s) if "remote" in a.argv]
        assert textos.NIVEL_OUTRA_CONTA in logica.nota_nivel(e, s)


def test_o_aviso_da_fabrica_aparece_na_tela_do_nivel(tmp_path, monkeypatch):
    monkeypatch.setenv("GROS_VAR_AGENTE", str(tmp_path))
    assert ambiente.aviso_de_fabrica() == ""
    (tmp_path / "nivel-aviso").write_text("falta uma trava: x\n", encoding="utf-8")
    assert "falta uma trava: x" in logica.nota_nivel(logica.Escolhas(nivel=1), sit(aviso_nivel=ambiente.aviso_de_fabrica()))


def test_aviso_unico_do_nivel(tmp_path, monkeypatch):
    """Fechou o assistente sem concluir: uma notificação só, com o nível e onde mudar; nunca para quem não pode mudar."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    feitos = []

    def rodar(rc):
        return lambda argv, **kw: (feitos.append(argv), subprocess.CompletedProcess(argv, rc, "", ""))[1]
    assert not logica.avisar_nivel(sit(nivel=3, dono=False), rodar(0)) and not logica.avisar_nivel(sit(agente=False), rodar(0))
    assert feitos == []
    assert not logica.avisar_nivel(sit(nivel=3, remote=True), rodar(1))       # não chegou à tela: tenta de novo depois
    assert logica.avisar_nivel(sit(nivel=3, remote=True), rodar(0))
    assert feitos[-1][0] == "notify-send" and "nível 3" in feitos[-1][-2]
    assert "gros agent level 1" in feitos[-1][-1] and "Boas-vindas" in feitos[-1][-1] and "Remote Control" in feitos[-1][-1]
    assert not logica.avisar_nivel(sit(nivel=3), rodar(0)) and len(feitos) == 2
    (tmp_path / "gros/nivel.avisado").unlink()
    logica.marcar_feito("concluído")                                          # quem concluiu já viu a tela
    assert not logica.avisar_nivel(sit(nivel=3), rodar(0)) and len(feitos) == 2


@pytest.mark.skipif(sys.platform == "win32", reason="Linux")
def test_sem_o_qt_o_login_ainda_avisa_o_nivel(tmp_path):
    if os.getuid() == 0:
        pytest.skip("o assistente recusa o root")
    bin_, casa, etc = tmp_path / "bin", tmp_path / "casa", tmp_path / "etc"
    for d in (bin_, casa, etc):
        d.mkdir()
    (etc / "agent.level").write_text("3\n")
    (bin_ / "notify-send").write_text(f'#!/bin/sh\necho "$*" >> "{tmp_path}/avisos"\n')
    (bin_ / "notify-send").chmod(0o755)
    # sem o PyQt6, sem casper, com o agente instalado e numa conta que administra o computador
    codigo = ("import runpy, sys; sys.modules['PyQt6'] = None; sys.path.insert(0, sys.argv[1]);"
              "from boasvindas import ambiente; ambiente.ao_vivo = lambda *a: False; ambiente.e_dono = lambda: True;"
              "ambiente.DEFINIR_NIVEL = sys.executable; sys.argv = ['gros-boas-vindas', '--autostart'];"
              "runpy.run_path(sys.path[0] + '/gros-boas-vindas', run_name='__main__')")
    for _ in range(2):
        r = subprocess.run([sys.executable, "-c", codigo, str(RAIZ / "tools/boas-vindas")], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", XDG_CONFIG_HOME=str(casa), GROS_ETC=str(etc)))
        assert r.returncode == 1 and "Traceback" not in r.stderr, r.stderr
    assert (tmp_path / "avisos").read_text(encoding="utf-8").count("nível 3") == 1


def test_niveis_0_a_2_nao_pedem_aceite():
    for n in (0, 1, 2):
        e = logica.Escolhas(nivel=n)
        assert logica.pode_avancar("nivel", e, sit())[0]
        assert troca_de_nivel(e, sit(nivel=3, no_grupo=True)) == [["pkexec", ambiente.AJUDANTE_BAIXAR, str(n)]]


def troca_de_nivel(e, s):
    return [a.argv for a in logica.acoes("nivel", e, s) if a.tipo == "rodar"]


def test_descer_de_nivel_nao_pede_senha_e_subir_pede():
    """Plano 5.4: "Descer de nível não pede nada; voltar ao 3 pede sua senha" (como o `gros agent level`)."""
    def nivel(de, para, no_grupo, intermediario=True):
        return troca_de_nivel(logica.Escolhas(nivel=para, aceite_nivel3=True),
                              sit(nivel=de, no_grupo=no_grupo, intermediario=intermediario))
    senha, livre = ambiente.AJUDANTE_NIVEL, ambiente.AJUDANTE_BAIXAR
    for grupo in (True, False):                                    # abaixo do 2 o grupo não dá nada: não importa
        for de, para in ((3, 1), (3, 0), (2, 1), (2, 0), (1, 0)):
            assert nivel(de, para, grupo) == [["pkexec", livre, str(para)]]
        for de, para in ((0, 1), (0, 3), (1, 2), (1, 3), (2, 3)):
            assert nivel(de, para, grupo) == [["pkexec", senha, str(para)]]
    assert nivel(3, 2, True) == [["pkexec", livre, "2"]]
    assert nivel(3, 2, False) == [["pkexec", senha, "2"]]          # entrar no grupo dá sudo ao agente: pede senha
    assert nivel(3, 2, False, intermediario=False) == [["pkexec", livre, "2"]]     # sem o intermediário ninguém entra


def test_nivel_ja_escolhido_mas_fora_do_grupo_libera_o_usuario():
    """`gros agent level 3` antes do 1º login, ou o segundo usuário da máquina: o nível já é o escolhido, mas sem o
    grupo gros-agent o Claude não usa o sudo sozinho. Antes, "Avançar" não fazia nada e a tela não dizia nada."""
    for n in (2, 3):
        e = logica.Escolhas(nivel=n, aceite_nivel3=True)
        fora, dentro = sit(nivel=n, intermediario=True), sit(nivel=n, no_grupo=True, intermediario=True)
        assert troca_de_nivel(e, fora) == [["pkexec", ambiente.AJUDANTE_NIVEL, str(n)]]
        assert textos.NIVEL_FALTA_GRUPO in logica.nota_nivel(e, fora) and textos.NIVEL_SENHA in logica.nota_nivel(e, fora)
        assert troca_de_nivel(e, dentro) == []                     # tudo valendo: nem senha nem aviso
        assert logica.nota_nivel(e, dentro) == textos.NIVEL_ATUAL.format(n=n)
    # no 3 que veio de fábrica não há aceite a pedir: a senha do dono no pkexec é o sim dele
    assert troca_de_nivel(logica.Escolhas(nivel=3), sit(nivel=3, intermediario=True)) == [["pkexec", ambiente.AJUDANTE_NIVEL, "3"]]


def test_sem_o_intermediario_a_tela_nao_cobra_o_grupo_e_diz_que_o_sudo_pede_senha():
    """ADR 0012, seção 10: com o intermediário do sudo desligado, o ajudante deixa todo mundo fora do gros-agent. Cobrar
    a liberação aqui pediria a senha a cada abertura do assistente, sem nunca resolver."""
    for n in (2, 3):
        e = logica.Escolhas(nivel=n, aceite_nivel3=True)
        assert troca_de_nivel(e, sit(nivel=n)) == []
        nota = logica.nota_nivel(e, sit(nivel=n))
        assert textos.NIVEL_SUDO_SENHA in nota and textos.NIVEL_FALTA_GRUPO not in nota
        assert textos.NIVEL_SUDO_SENHA in logica.nota_nivel(e, sit(nivel=1))
    assert textos.NIVEL_SUDO_SENHA not in logica.nota_nivel(logica.Escolhas(nivel=1), sit(nivel=3))


def test_intermediario_do_sudo_lido_da_maquina(tmp_path, monkeypatch):
    monkeypatch.setenv("GROS_ETC", str(tmp_path))
    assert ambiente.sudo_intermediario() is False
    (tmp_path / "sudo-intermediario").touch()
    assert ambiente.sudo_intermediario() is True


def test_nota_do_nivel_diz_o_que_avancar_vai_pedir():
    def nota(de, para, **kw):
        return logica.nota_nivel(logica.Escolhas(nivel=para), sit(nivel=de, **{"intermediario": True, **kw}))
    assert textos.NIVEL_SENHA in nota(1, 3) and textos.NIVEL_DESCER not in nota(1, 3)
    assert textos.NIVEL_DESCER in nota(3, 1) and textos.NIVEL_SENHA not in nota(3, 1)
    assert textos.NIVEL_SEM_AGENTE in nota(1, 3, agente=False)
    # sem pkexec, o comando do terminal: o `gros agent level` sozinho não põe ninguém no grupo
    assert nota(1, 3, pkexec=False).endswith("gros agent level 3 && sudo gpasswd -a $USER gros-agent")
    assert nota(1, 3, pkexec=False, no_grupo=True).endswith("gros agent level 3")
    assert nota(3, 1, pkexec=False).endswith("gros agent level 1")


def test_grupo_gros_agent_lido_do_cadastro(monkeypatch):
    grp = pytest.importorskip("grp")
    import pwd
    from types import SimpleNamespace as N
    eu = pwd.getpwuid(os.getuid())
    for membros, gid, esperado in (([eu.pw_name], -5, True), (["outra"], -5, False), ([], eu.pw_gid, True)):
        monkeypatch.setattr(grp, "getgrnam", lambda n, m=membros, g=gid: N(gr_mem=m, gr_gid=g))
        assert ambiente.no_grupo_agente() is esperado

    def sem_grupo(nome):
        raise KeyError(nome)
    monkeypatch.setattr(grp, "getgrnam", sem_grupo)                # gros-agent não instalado
    assert ambiente.no_grupo_agente() is False


def test_nivel_igual_ao_atual_nao_pede_senha():
    e = logica.Escolhas(nivel=1)
    assert all(a.tipo == "preferencia" for a in logica.acoes("nivel", e, sit(nivel=1)))


def test_remote_control_ligado_de_fabrica_desliga_num_clique_e_religa_num_terminal(monkeypatch):
    tem = ["konsole"]
    monkeypatch.setattr(ambiente.shutil, "which", lambda c: f"/usr/bin/{c}" if c in tem else None)

    def pedidos(remote, ligado):
        return [a for a in logica.acoes("remoto", logica.Escolhas(remote=remote), sit(remote=ligado)) if "remote" in a.argv]
    assert logica.Escolhas().remote is True                        # decisão 8B
    assert pedidos(False, False) == [] and pedidos(True, True) == []        # nada a mudar
    [a] = pedidos(True, False)                                     # mostra o risco e faz perguntas: precisa de terminal
    assert a.tipo == "terminal" and a.argv == ["konsole", "--hold", "-e", "gros", "agent", "remote", "on"]
    [a] = pedidos(False, True)
    assert a.tipo == "rodar" and a.argv == ["gros", "agent", "remote", "off"]
    tem.clear()                                                    # sem terminal: a CLI recusa e a tela mostra por quê
    [a] = pedidos(True, False)
    r = logica.executar(a, rodar=falso(1, err="gros: 'gros agent remote on' só roda num terminal de verdade, por você.\n"))
    assert a.argv == ["gros", "agent", "remote", "on"] and r.estado == "falhou" and "terminal de verdade" in r.mensagem


@pytest.fixture
def marcas(tmp_path, monkeypatch):
    """(escolha do dono, marca de fábrica) do Remote Control, com a de fábrica no lugar."""
    monkeypatch.setenv("GROS_ESTADO_AGENTE", str(tmp_path / "estado"))
    monkeypatch.setenv("GROS_VAR_AGENTE", str(tmp_path / "var"))
    (tmp_path / "var").mkdir()
    (tmp_path / "estado").mkdir()
    (tmp_path / "var/remoto-de-fabrica").write_text("*\n")
    return tmp_path / "estado/remoto", tmp_path / "var/remoto-de-fabrica"


def test_situacao_sabe_se_o_remote_control_esta_ligado(tmp_path, monkeypatch, marcas):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert logica.situacao_atual().remote is False
    link = tmp_path / "systemd/user/default.target.wants/gros-remote.service"      # o que o `systemctl --user enable` cria
    link.parent.mkdir(parents=True)
    link.symlink_to("/usr/lib/systemd/user/gros-remote.service")
    assert logica.situacao_atual().remote is True


def test_remote_ligado_de_fabrica_e_desligado_pela_mascara(tmp_path, monkeypatch, marcas):
    casa, raiz = tmp_path / "casa", tmp_path / "raiz"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(casa))
    assert ambiente.remote_ligado(str(raiz)) is False
    de_fabrica = raiz / "etc/systemd/user/default.target.wants/gros-remote.service"       # o preset do gros-agent
    de_fabrica.parent.mkdir(parents=True)
    de_fabrica.symlink_to("/usr/lib/systemd/user/gros-remote.service")
    assert ambiente.remote_ligado(str(raiz)) is True
    (casa / "systemd/user").mkdir(parents=True)
    (casa / "systemd/user/gros-remote.service").symlink_to("/dev/null")                   # o `gros agent remote off`
    assert ambiente.remote_ligado(str(raiz)) is False


@pytest.mark.skipif(os.name != "posix", reason="Linux")
def test_remote_ligado_faz_a_mesma_conta_do_servico(tmp_path, monkeypatch, marcas):
    """A tela e o agent/remoto.py leem as mesmas marcas: se um mudar a conta e o outro não, a tela mente."""
    escolha, fabrica = marcas
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    link = tmp_path / "systemd/user/default.target.wants/gros-remote.service"
    link.parent.mkdir(parents=True)
    link.symlink_to("/usr/lib/systemd/user/gros-remote.service")
    vistos = set()
    for dono in (None, "ligado\n", "desligado\n", ""):
        for geral in (None, "*\n", f"{os.getuid()}\n", "4242\n", ""):
            for arq, texto in ((escolha, dono), (fabrica, geral)):
                arq.unlink(missing_ok=True)
                if texto is not None:
                    arq.write_text(texto)
            servico = subprocess.run([sys.executable, "-c", "import remoto; print(remoto.autorizado())"], cwd=RAIZ / "agent",
                                     capture_output=True, text=True).stdout.strip()
            assert str(ambiente.remote_ligado(str(tmp_path / "raiz"))) == servico, (dono, geral)
            vistos.add(servico)
    assert vistos == {"True", "False"}


# as unidades que o gros-agent liga no gerenciador do usuário (packages/gros-agent/montar), em ordem
ROTINAS_USR = ["gros-agent-higiene-ros.timer", "gros-agent-mensageiro.path", "gros-agent-mensageiro.service",
               "gros-agent-mensageiro.timer", "gros-agent-tendencia-bench.timer"]
# e o modelo que o OnFailure= das unidades gros-* do usuário chama (não tem link)
DIAG_USR = "gros-agent-diagnostico@.service"
TODAS_USR = [DIAG_USR, *ROTINAS_USR]
# o diagnóstico primeiro: a rotina parada no meio sai "failed" e o chamaria. O stop recusa modelo (@), então ele fica fora
DESLIGAR_USR = [["systemctl", "--user", "mask", DIAG_USR], ["systemctl", "--user", "stop", *ROTINAS_USR],
                ["systemctl", "--user", "mask", *ROTINAS_USR], ["systemctl", "--user", "reset-failed", "gros-agent-*"]]


def rotinas(desligadas: bool):
    return dict(rotinas_usuario={u: desligadas for u in TODAS_USR},
                rotinas_sistema={u: desligadas for u in ambiente.ROTINAS_SISTEMA})


def test_desligar_as_rotinas_e_mask_e_pega_as_de_sistema():
    """Junção WP07 × WP10: `disable` não desfaz o link do pacote em /usr/lib (voltava no próximo login) e as
    rotinas de sistema (atualização semanal como root!) ficavam de fora."""
    argvs = [a.argv for a in logica.acoes("remoto", logica.Escolhas(rotinas=False), sit(**rotinas(False))) if a.argv]
    # stop ANTES do mask: `mask --now` (mascara e só depois para) deixa os timers "failed" até o próximo boot
    # (systemctl --user --failed, servico_listar do gros-mcp, testar-iso); tests/rotinas-systemd-usuario.sh prova
    assert argvs == [*DESLIGAR_USR, ["pkexec", ambiente.AJUDANTE_ROTINAS, "nao"]]
    assert not any("disable" in x or "--now" in x for x in argvs)
    # já desligadas: nada a refazer (nem senha)
    assert [a for a in logica.acoes("remoto", logica.Escolhas(rotinas=False), sit(**rotinas(True))) if a.argv] == []


def test_religar_as_rotinas_e_unmask_e_start():
    argvs = [a.argv for a in logica.acoes("remoto", logica.Escolhas(rotinas=True), sit(**rotinas(True))) if a.argv]
    assert argvs == [["systemctl", "--user", "unmask", *TODAS_USR],
                     ["systemctl", "--user", "start", *[u for u in ROTINAS_USR if not u.endswith(".service")]],
                     ["pkexec", ambiente.AJUDANTE_ROTINAS, "sim"]]
    # primeiro login: o pacote já deixa tudo ligado, então "ligar" não roda nada nem pede senha
    assert [a for a in logica.acoes("remoto", logica.Escolhas(rotinas=True), sit(**rotinas(False))) if a.argv] == []
    # só a de sistema desligada: só ela volta
    s = sit(**rotinas(False))
    s.rotinas_sistema["gros-agent-atualizacao-semanal.timer"] = True
    assert [a.argv for a in logica.acoes("remoto", logica.Escolhas(rotinas=True), s) if a.argv] == \
        [["pkexec", ambiente.AJUDANTE_ROTINAS, "sim"]]


def test_rotinas_sem_gros_agent_ou_sem_pkexec():
    # sem gros-agent: só guarda a preferência
    for r in (True, False):
        assert all(a.tipo == "preferencia" for a in logica.acoes("remoto", logica.Escolhas(rotinas=r), sit()))
    # sem pkexec: as de usuário ainda desligam; as de sistema não (a tela diz o comando do terminal)
    argvs = [a.argv for a in logica.acoes("remoto", logica.Escolhas(rotinas=False), sit(pkexec=False, **rotinas(False)))
             if a.argv]
    assert argvs == DESLIGAR_USR


def test_reabrir_parte_da_maquina_e_nao_da_preferencia():
    """Tema e rotinas valem pela máquina (ADR 0015): a preferência guardada só decide quando a máquina não diz.
    Antes, "Escuro" guardado + `gros theme auto` depois = "Escuro" marcado, e "Avançar" desligava a troca de novo;
    "nao" guardado + rotinas religadas à mão = "Avançar" mascarava tudo de novo."""
    p = configparser.ConfigParser()
    p.read_dict({"tema": {"modo": "escuro"}, "agente": {"rotinas": "nao"}})
    s = sit(tema="auto", **rotinas(False))                         # religadas à mão; troca dia/noite religada
    e = logica.Escolhas(tema=logica.tema_inicial(s, p), rotinas=logica.rotinas_inicial(s, p))
    assert (e.tema, e.rotinas) == ("auto", True)
    assert [a for a in logica.acoes("tema", e, s) + logica.acoes("remoto", e, s) if a.argv] == []
    # a máquina desligada (todas mascaradas) com preferência "sim": vale a máquina
    p["agente"]["rotinas"] = "sim"
    assert logica.rotinas_inicial(sit(**rotinas(True)), p) is False
    # a máquina não diz: sem gros-agent, ou desligadas à mão uma a uma -> a preferência
    meio = sit(**rotinas(False))
    meio.rotinas_usuario["gros-agent-higiene-ros.timer"] = True
    assert logica.rotinas_na_maquina(meio) is None and logica.rotinas_na_maquina(sit()) is None
    for pref, esperado in (("sim", True), ("nao", False)):
        p["agente"]["rotinas"] = pref
        assert logica.rotinas_inicial(meio, p) is esperado and logica.rotinas_inicial(sit(), p) is esperado
    assert logica.rotinas_inicial(sit(), configparser.ConfigParser()) is True        # nada guardado: ligadas
    # tema fora do vocabulário na máquina (não acontece com o tema.modo_escolhido, mas a função não confia)
    assert logica.tema_inicial(sit(tema="?"), p) == "escuro"
    assert logica.tema_inicial(sit(tema="?"), configparser.ConfigParser()) == "auto"


@pytest.fixture
def raiz_gros_agent(tmp_path):
    """Árvore do pacote gros-agent como o build-deb monta: raiz/ copiada + o gancho montar (que cria os links
    *.wants que ligam as rotinas). É o contrato: o assistente acha exatamente o que o pacote liga."""
    if not shutil.which("bash") or os.name != "posix":
        pytest.skip("precisa de bash (Linux)")
    d = tmp_path / "gros-agent"
    shutil.copytree(RAIZ / "packages/gros-agent/raiz", d, symlinks=True)
    pacote = RAIZ / "packages/gros-agent"
    for gancho in [pacote / "montar", *sorted(pacote.glob("montar.d/*.sh"))]:
        r = subprocess.run(["bash", str(gancho), str(d), str(RAIZ)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    return d


def test_rotinas_de_verdade_do_pacote_gros_agent(raiz_gros_agent, casa):
    d = raiz_gros_agent
    usr = ambiente.rotinas_usuario(str(d))
    assert list(usr) == TODAS_USR and not any(usr.values())
    # nada que o pacote liga no usuário fica de fora (timers e o .path)
    assert {p.name for p in (d / "usr/lib/systemd/user").glob("gros-agent-*.timer")} <= set(usr)
    assert {p.name for p in (d / "usr/lib/systemd/user").glob("gros-agent-*.path")} <= set(usr)
    sis = ambiente.rotinas_sistema(str(d))
    assert list(sis) == list(ambiente.ROTINAS_SISTEMA) and not any(sis.values())
    # todo timer de sistema que o pacote liga está na lista fixa do ajudante
    ligados = {p.name for p in (d / "usr/lib/systemd/system").glob("*.wants/gros-agent-*")}
    assert ligados and ligados <= set(ambiente.ROTINAS_SISTEMA)
    # o diagnóstico que o ajudante e o assistente mascaram é o que o OnFailure= das unidades gros-* dispara
    for tipo in ("system", "user"):
        assert "OnFailure=gros-agent-diagnostico@" in (d / f"usr/lib/systemd/{tipo}/gros-.service.d/50-gros-diagnostico.conf").read_text()
    # o ajudante usa a mesma lista
    texto = (BV / "aplicar-rotinas").read_text(encoding="utf-8")
    lista = re.search(r'^TIMERS="([^"]+)"', texto, re.M).group(1).split() + \
        re.search(r'^DIAGNOSTICO="([^"]+)"', texto, re.M).group(1).split()
    assert tuple(lista) == ambiente.ROTINAS_SISTEMA
    # mask (do usuário em ~/.config, do sistema em /etc) é lido como desligada
    (casa / "systemd/user").mkdir(parents=True)
    (casa / "systemd/user/gros-agent-higiene-ros.timer").symlink_to("/dev/null")
    (d / "etc/systemd/system").mkdir(parents=True, exist_ok=True)
    (d / "etc/systemd/system/gros-agent-atualizacao-semanal.timer").symlink_to("/dev/null")
    assert ambiente.rotinas_usuario(str(d))["gros-agent-higiene-ros.timer"] is True
    assert ambiente.rotinas_sistema(str(d))["gros-agent-atualizacao-semanal.timer"] is True
    assert ambiente.rotinas_sistema(str(d))["gros-agent-saude-diaria.timer"] is False


def test_tema_e_perfil():
    a = logica.acoes("tema", logica.Escolhas(tema="claro", perfil="fraca"), sit(tema="escuro"))
    assert a[0].argv == ["gros", "theme", "light"] and a[0].cli_gros
    assert a[1].preferencias == {"tema": {"modo": "claro"}, "maquina": {"perfil": "fraca"}}
    a = logica.acoes("tema", logica.Escolhas(tema="auto"), sit(tema="claro"))
    assert a[0].argv == ["gros", "theme", "auto"] and a[1].preferencias["tema"]["modo"] == "auto"
    # com a troca dia/noite ligada (o padrão do sistema), "Escuro" tem de rodar o gros theme dark, que a desliga;
    # antes o assistente comparava só a cor do momento e não fazia nada, e o dia seguinte desfazia a escolha
    a = logica.acoes("tema", logica.Escolhas(tema="escuro"), sit(tema="auto"))
    assert a[0].argv == ["gros", "theme", "dark"]
    # o que já vale não é reaplicado: só a preferência
    for t in ("escuro", "claro", "auto"):
        a = logica.acoes("tema", logica.Escolhas(tema=t), sit(tema=t))
        assert [x.tipo for x in a] == ["preferencia"]
    assert logica.Escolhas().tema == "auto"                         # o padrão do GROS (ADR 0008)


def test_sem_gros_agent_o_nivel_so_fica_guardado():
    e = logica.Escolhas(nivel=3, aceite_nivel3=True)
    assert [x.tipo for x in logica.acoes("nivel", e, sit(agente=False))] == ["preferencia"]


def test_git_so_o_que_mudou_e_so_valido():
    e = logica.Escolhas(git_nome="Ana Robótica", git_email="ana@exemplo.com")
    argvs = [a.argv for a in logica.acoes("git", e, sit())]
    assert argvs == [["git", "config", "--global", "user.name", "Ana Robótica"],
                     ["git", "config", "--global", "user.email", "ana@exemplo.com"]]
    assert logica.acoes("git", e, sit(git_nome="Ana Robótica", git_email="ana@exemplo.com")) == []
    ruim = logica.Escolhas(git_nome="", git_email="ana@")
    assert logica.acoes("git", ruim, sit()) == []
    assert logica.pode_avancar("git", ruim, sit()) == (False, textos.GIT_EMAIL_INVALIDO)
    assert logica.pode_avancar("git", logica.Escolhas(), sit()) == (True, "")          # vazio = pular


@pytest.mark.parametrize("email,ok", [("ana@exemplo.com", True), ("a.b+robo@sub.dominio.com.br", True),
                                      ("123+gustavo@users.noreply.github.com", True), ("ana@", False),
                                      ("ana@exemplo", False), ("ana exemplo@x.com", False), ("<a@b.com>", False),
                                      ("", False)])
def test_email(email, ok):
    assert logica.email_valido(email) is ok


def test_ros_dominio_sorteado_e_alcance():
    vistos = {logica.sortear_dominio() for _ in range(3000)}
    assert min(vistos) >= 1 and max(vistos) <= 101 and len(vistos) > 80
    e = logica.Escolhas(ros_dominio=42, ros_alcance="lan")
    argvs = [a.argv for a in logica.acoes("ros", e, sit()) if a.argv]
    assert argvs == [["gros", "ros", "domain", "42"], ["gros", "ros", "net", "lan"]]
    ja = sit(ros={"ROS_DOMAIN_ID": "42", "ROS_AUTOMATIC_DISCOVERY_RANGE": "SUBNET"})
    assert [a.argv for a in logica.acoes("ros", e, ja) if a.argv] == []


def test_backup_guarda_a_escolha():
    a = logica.acoes("backup", logica.Escolhas(backup="disco", backup_destino="/media/hd/backup"), sit())
    assert a[0].preferencias == {"backup": {"modo": "disco", "destino": "/media/hd/backup"}}
    # o disco é reconhecido e a cópia diária liga pelo próprio gros backup, que lê o que acabou de ser guardado
    assert [x.argv for x in a[1:]] == [["gros", "backup", "ligar"]]
    a = logica.acoes("backup", logica.Escolhas(backup="depois", backup_destino="/x"), sit())
    assert a[0].preferencias == {"backup": {"modo": "depois", "destino": ""}} and len(a) == 1
    # sem pasta, ou na nuvem (o remoto é o dono que escolhe no terminal), nada liga sozinho
    for e in (logica.Escolhas(backup="disco"), logica.Escolhas(backup="nuvem", backup_destino="/x")):
        assert [x.tipo for x in logica.acoes("backup", e, sit())] == ["preferencia"]


def test_backup_nao_diz_mais_que_nao_existe():
    assert "ainda não existe" not in textos.BACKUP_NOTA and "gros backup" in textos.BACKUP_NOTA


def test_logins_sao_sempre_no_terminal_do_usuario(monkeypatch):
    monkeypatch.setattr(ambiente.shutil, "which", lambda c: f"/usr/bin/{c}" if c == "konsole" else None)
    gh = logica.acao_github()
    assert gh.tipo == "terminal" and gh.argv[:2] == ["konsole", "--hold"] and gh.argv[-3:] == ["gh", "auth", "login"]
    cl = logica.acao_claude(["gros"])
    assert cl.tipo == "terminal" and cl.argv[-2:] == ["gros", "claude"] and "--hold" not in cl.argv
    inst = logica.acao_instalar(["gros-robot-drivers", "gros-embedded"], ["gros"])
    assert inst.argv[-4:] == ["gros", "install", "robot-drivers", "embedded"]
    monkeypatch.setattr(ambiente.shutil, "which", lambda c: None)
    assert logica.acao_github() is None                          # sem terminal: o assistente avisa


def test_assistente_nunca_le_credencial(tmp_path, monkeypatch):
    """gh/claude logados = o arquivo existe. O conteúdo não é aberto (arquivo sem permissão de leitura)."""
    if os.geteuid() == 0:
        pytest.skip("root lê qualquer arquivo")
    for rel in (".config/gh/hosts.yml", ".claude/.credentials.json"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True)
        f.write_text("segredo")
        f.chmod(0)
    monkeypatch.delenv("GH_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    assert ambiente.gh_logado(str(tmp_path)) and ambiente.claude_logado(str(tmp_path))
    assert not ambiente.gh_logado(str(tmp_path / "x")) and not ambiente.claude_logado(str(tmp_path / "x"))
    codigo = "\n".join(p.read_text(encoding="utf-8") for p in (BV / "boasvindas").glob("*.py"))
    assert not re.search(r"open\([^)]*(credentials|hosts\.yml)", codigo)


# ------------------------------------------------------------------ execução

def falso(rc=0, out="", err=""):
    chamados = []

    def rodar(argv, **kw):
        chamados.append(argv)
        return subprocess.CompletedProcess(argv, rc, out, err)
    rodar.chamados = chamados
    return rodar


def test_executar_estados(casa):
    a = logica.Acao("ros", "x", ["gros", "novidade"], cli_gros=True)
    r = logica.executar(a, rodar=falso(3, err="gros: 'novidade' ainda não foi construído (entra na próxima fase).\n"))
    assert r.estado == "pendente" and r.mensagem.startswith("'novidade'")
    assert logica.executar(logica.Acao("x", "x", ["true"]), rodar=falso(3)).estado == "falhou"   # 3 só é pendente no gros
    r = logica.executar(logica.Acao("nivel", "x", ["pkexec", "/x", "3"]), rodar=falso(126))
    assert r.estado == "falhou" and "nada foi trocado" in r.mensagem
    r = logica.executar(logica.Acao("nivel", "x", ["pkexec", "/x", "3"]),
                        rodar=falso(0, out="nível de autonomia do agente: 3\ngrupo gros-agent: ana adicionado (vale a partir do próximo login)\n"))
    assert r.estado == "ok" and logica.grupo_adicionado([r])
    r2 = logica.executar(logica.Acao("nivel", "x", ["pkexec", "/x", "3"]), rodar=falso(0, out="grupo gros-agent: ana já estava\n"))
    assert not logica.grupo_adicionado([r2])
    assert logica.executar(logica.Acao("x", "x", ["/nao/existe/xyz"])).estado == "falhou"
    abertos = []
    r = logica.executar(logica.Acao("git", "x", ["konsole", "-e", "gh"], tipo="terminal"),
                        abrir=lambda argv, **kw: abertos.append((argv, kw)))
    assert r.estado == "aberto" and abertos[0][1]["start_new_session"] is True
    r = logica.executar(logica.Acao("tema", "x", tipo="preferencia", preferencias={"tema": {"modo": "claro"}}))
    assert r.estado == "ok"


def test_preferencias_mesclam(casa):
    logica.gravar_preferencias({"tema": {"modo": "escuro"}, "ros": {"domain_id": "7"}})
    logica.gravar_preferencias({"tema": {"modo": "claro"}, "backup": {"modo": "depois"}})
    cp = configparser.ConfigParser()
    cp.read(casa / "gros" / "preferencias.conf", encoding="utf-8")
    assert cp["tema"]["modo"] == "claro" and cp["ros"]["domain_id"] == "7" and cp["backup"]["modo"] == "depois"


# ------------------------------------------------------------------ tema: lido dos arquivos gerados

@pytest.fixture
def tema_gerado(tmp_path, monkeypatch):
    gerar.gerar(RAIZ / "distro.conf", tmp_path / "saida")
    monkeypatch.setenv("GROS_COLOR_SCHEMES", str(tmp_path / "saida" / "color-schemes"))
    monkeypatch.setenv("GROS_KDEGLOBALS", str(tmp_path / "saida" / "xdg" / "kdeglobals"))
    return tmp_path / "saida"


def test_cores_vem_dos_esquemas_gerados_e_batem_com_o_distro_conf(tema_gerado):
    tokens = gerar.ler_tokens(RAIZ / "distro.conf")["temas"]
    for modo in ("escuro", "claro"):
        t = tema.cores(modo)
        assert t and t["_arquivo"].startswith(str(tema_gerado))
        d = tokens[modo]
        for k in ("fundo", "texto", "cartao", "secundaria", "primaria", "primaria_hover", "link", "destaque",
                  "positivo", "negativo", "borda", "texto_secundario", "texto_sobre_primaria"):
            # o destaque chega pelo ForegroundNeutral, que é texto: no claro é o laranja escurecido (ADR 0028)
            assert t[k].upper() == d["aviso" if k == "destaque" else k].upper(), (modo, k)


def test_fontes_vem_do_kdeglobals_gerado(tema_gerado):
    cp = configparser.ConfigParser()
    cp.read(RAIZ / "distro.conf", encoding="utf-8")
    f = tema.fontes()
    assert f["interface"] == (cp["fontes"]["interface"], float(cp["fontes"]["interface_pt"]))
    assert f["codigo"][0] == cp["fontes"]["codigo"]


def test_ambar_nunca_e_texto_no_tema_claro(tema_gerado):
    t = tema.cores("claro")
    qss = tema.folha_de_estilo(t, tema.fontes(), tema.forma())
    assert not re.search(r"(?<![-\w])color:\s*" + t["primaria"], qss, re.I), "âmbar como cor de texto no claro"
    assert "background: " + t["primaria"] in qss                   # mas é o fundo dos botões primários


def test_sem_arquivos_de_tema_nao_inventa_cor(tmp_path, monkeypatch):
    monkeypatch.setenv("GROS_COLOR_SCHEMES", str(tmp_path))
    monkeypatch.setattr(tema, "REPO", None)
    monkeypatch.setattr(tema, "pastas_esquemas", lambda: [tmp_path])
    assert tema.cores("escuro") is None


def test_nenhuma_cor_escrita_a_mao_no_assistente():
    """Regra fixa 2: cor só vem do distro.conf via theme/gerar.py."""
    for p in (BV / "boasvindas").glob("*.py"):
        assert not re.search(r"#[0-9A-Fa-f]{6}\b", p.read_text(encoding="utf-8")), p.name


# ------------------------------------------------------------------ tema global: gros-theme x gros theme x assistente
# Junção WP03 × WP10: o gros-theme liga a troca automática dia/noite do tema global; escolher Escuro/Claro tem de
# desligá-la (no kdeglobals do usuário) e aplicar o tema GLOBAL, senão a virada do dia desfaz a escolha.

GROS_CLI = RAIZ / "tools" / "gros" / "gros"
KW_AUTO = "kwriteconfig6 --file kdeglobals --group KDE --key AutomaticLookAndFeel --type bool --notify"


@pytest.fixture(scope="module")
def tema_global(tmp_path_factory):
    """O que o gros-theme instala (kdeglobals do /etc/xdg e os temas globais), gerado do distro.conf (sem PNG)."""
    saida = tmp_path_factory.mktemp("tema-global")
    gerar.gerar(RAIZ / "distro.conf", saida, raster=False)
    return saida


def kde_falso(tmp_path, dados, ferramentas=("kwriteconfig6", "kreadconfig6", "plasma-apply-lookandfeel",
                                             "plasma-apply-colorscheme"), leituras=None):
    """PATH só com programas do Plasma de mentira, que anotam cada chamada em $LOG (só builtins do sh)."""
    b = tmp_path / "bin-kde"
    b.mkdir(exist_ok=True)
    for f in ferramentas:
        corpo = 'printf "%s\\n" "${0##*/} $*" >> "$LOG"\n'
        if f == "kreadconfig6":
            corpo = 'case "$*" in\n' + "".join(f'  *"--key {k}"*) printf "%s\\n" "{v}" ;;\n'
                                               for k, v in (leituras or {}).items()) + "esac\n"
        (b / f).write_text("#!/bin/sh\n" + corpo)
        (b / f).chmod(0o755)
    log = tmp_path / "kde.log"
    env = dict(os.environ, PATH=str(b), LOG=str(log), XDG_DATA_DIRS=str(dados), XDG_DATA_HOME=str(tmp_path / "nada"),
               XDG_CONFIG_HOME=str(tmp_path / "cfg-kde"))
    return env, log


def rodar_gros(env, log, *args):
    if log.exists():
        log.unlink()
    r = subprocess.run([sys.executable, str(GROS_CLI), *args], capture_output=True, text=True, env=env, timeout=60)
    return r, (log.read_text().splitlines() if log.exists() else [])


def test_gros_theme_aplica_o_tema_global_e_desliga_a_troca(tmp_path, tema_global):
    if os.name != "posix":
        pytest.skip("programas falsos em sh")
    env, log = kde_falso(tmp_path, tema_global / "raiz" / "usr" / "share")
    # os nomes vêm do kdeglobals que o gros-theme põe no /etc/xdg (os mesmos da troca automática)
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    cp.read(tema_global / "xdg" / "kdeglobals", encoding="utf-8")
    assert cp["KDE"]["AutomaticLookAndFeel"] == "true"
    esperado = {"dark": cp["KDE"]["DefaultDarkLookAndFeel"], "light": cp["KDE"]["DefaultLightLookAndFeel"]}
    assert esperado == {"dark": "org.gros.escuro", "light": "org.gros.claro"}
    for modo, pacote in esperado.items():
        r, chamadas = rodar_gros(env, log, "theme", modo)
        assert r.returncode == 0, r.stderr
        # primeiro desliga a troca (avisando o kded), depois aplica o tema global inteiro, sem refazer o painel
        assert chamadas == [f"{KW_AUTO} false", f"plasma-apply-lookandfeel -a {pacote}"]
    r, chamadas = rodar_gros(env, log, "theme", "auto")
    assert r.returncode == 0, r.stderr
    assert chamadas == [f"{KW_AUTO} true"]


def test_gros_theme_sem_tema_global_ou_sem_plasma(tmp_path):
    if os.name != "posix":
        pytest.skip("programas falsos em sh")
    vazio = tmp_path / "dados-vazio"
    vazio.mkdir()
    env, log = kde_falso(tmp_path, vazio)
    r, chamadas = rodar_gros(env, log, "theme", "light")          # sem o gros-theme: ao menos as cores
    assert r.returncode == 0 and chamadas == [f"{KW_AUTO} false", "plasma-apply-colorscheme GrosLight"]
    env["PATH"] = str(tmp_path / "sem-nada")
    for modo in ("dark", "light", "auto"):
        r, chamadas = rodar_gros(env, log, "theme", modo)
        assert r.returncode == 1 and "Plasma" in r.stderr and chamadas == []
    r, _ = rodar_gros(env, log, "theme", "status")
    assert r.returncode == 0 and "sem sessão Plasma" in r.stdout


def test_gros_theme_status_mostra_a_troca_automatica(tmp_path):
    if os.name != "posix":
        pytest.skip("programas falsos em sh")
    env, log = kde_falso(tmp_path, tmp_path, leituras={"AutomaticLookAndFeel": "true", "LookAndFeelPackage": "org.gros.claro",
                                                        "ColorScheme": "GrosLight"})
    r, _ = rodar_gros(env, log, "theme", "status")
    assert r.returncode == 0 and r.stdout.splitlines()[0].startswith("modo: auto")
    assert "tema global: org.gros.claro" in r.stdout and "esquema de cor: GrosLight" in r.stdout
    env, log = kde_falso(tmp_path, tmp_path, leituras={"AutomaticLookAndFeel": "false", "LookAndFeelPackage": "org.gros.escuro",
                                                        "ColorScheme": "GrosDark"})
    r, _ = rodar_gros(env, log, "theme", "status")
    assert r.stdout.splitlines()[0] == "modo: dark"


def test_o_que_o_assistente_manda_o_gros_theme_faz(tmp_path, tema_global):
    """Contrato assistente -> CLI: cada escolha do passo 1 vira um gros theme que roda e faz a coisa certa."""
    if os.name != "posix":
        pytest.skip("programas falsos em sh")
    env, log = kde_falso(tmp_path, tema_global / "raiz" / "usr" / "share")
    g = [sys.executable, str(GROS_CLI)]
    casos = (("escuro", "auto", [f"{KW_AUTO} false", "plasma-apply-lookandfeel -a org.gros.escuro"]),
             ("claro", "escuro", [f"{KW_AUTO} false", "plasma-apply-lookandfeel -a org.gros.claro"]),
             ("auto", "claro", [f"{KW_AUTO} true"]))
    for escolha, hoje, esperado in casos:
        acao = logica.acoes("tema", logica.Escolhas(tema=escolha), sit(tema=hoje, gros=g))[0]
        if log.exists():
            log.unlink()
        r = logica.executar(acao, rodar=lambda argv, **kw: subprocess.run(argv, env=env, **kw))
        assert r.estado == "ok", (escolha, r.mensagem)
        assert log.read_text().splitlines() == esperado, escolha


def test_assistente_le_a_troca_automatica_e_o_kdedefaults(tema_global, casa, monkeypatch):
    monkeypatch.setenv("GROS_KDEGLOBALS", str(tema_global / "xdg" / "kdeglobals"))
    # o sistema (gros-theme) nasce no automático: o assistente parte do "Automático"
    assert tema.modo_escolhido() == "auto" and tema.modo_atual() == "escuro"
    # o Plasma grava o tema global aplicado em ~/.config/kdedefaults (a troca automática virou para o claro)
    (casa / "kdedefaults").mkdir(parents=True)
    (casa / "kdedefaults" / "kdeglobals").write_text("[General]\nColorScheme=GrosLight\n")
    assert tema.modo_atual() == "claro" and tema.modo_escolhido() == "auto"
    # `gros theme light` desliga a troca no kdeglobals do usuário
    (casa / "kdeglobals").write_text("[KDE]\nAutomaticLookAndFeel=false\n")
    assert tema.modo_escolhido() == "claro"
    (casa / "kdeglobals").write_text("[General]\nColorScheme=GrosDark\n\n[KDE]\nAutomaticLookAndFeel=false\n")
    assert tema.modo_escolhido() == "escuro"
    # `gros theme auto`
    (casa / "kdeglobals").write_text("[KDE]\nAutomaticLookAndFeel=true\n")
    assert tema.modo_escolhido() == "auto"


# ------------------------------------------------------------------ hardware

def test_varredura_de_hardware(tmp_path):
    r = tmp_path
    (r / "proc").mkdir()
    (r / "proc" / "meminfo").write_text("MemTotal:        8040000 kB\nMemFree: 1 kB\n")
    (r / "proc" / "cpuinfo").write_text("".join(f"processor\t: {i}\nflags\t\t: fpu sse4_2 avx\n\n" for i in range(4)))
    gpu = r / "sys/bus/pci/devices/0000:01:00.0"
    gpu.mkdir(parents=True)
    (gpu / "class").write_text("0x030000\n")
    (gpu / "vendor").write_text("0x10de\n")
    for nome, (v, p) in {"1-1": ("10c4", "ea60"), "1-2": ("8086", "0b3a")}.items():
        d = r / "sys/bus/usb/devices" / nome
        d.mkdir(parents=True)
        (d / "idVendor").write_text(v + "\n")
        (d / "idProduct").write_text(p + "\n")
    (r / "sys/class/video4linux/video0").mkdir(parents=True)
    (r / "dev/input").mkdir(parents=True)
    (r / "dev/ttyUSB0").write_text("")
    (r / "dev/input/js0").write_text("")
    (r / "sys/class/dmi/id").mkdir(parents=True)
    (r / "sys/class/dmi/id/sys_vendor").write_text("innotek GmbH\n")
    (r / "sys/class/dmi/id/product_name").write_text("VirtualBox\n")

    hw = ambiente.varrer(str(r))
    assert round(hw.ram_gb, 1) == 7.7 and hw.threads == 4 and not hw.avx2
    assert hw.gpus == ["NVIDIA"] and hw.cameras == ["video0"] and hw.seriais == ["ttyUSB0"]
    assert hw.joysticks == ["js0"] and hw.virtual == "VirtualBox"
    assert ambiente.perfil_sugerido(hw)[0] == "fraca"
    s = {x.chave: x for x in ambiente.sugestoes(hw, instalado=lambda p: False, ros_instalado=False)}
    assert set(s) == {"embedded", "drivers", "ros", "nvidia", "fraca", "vm"}
    assert s["embedded"].pacote == "gros-embedded" and "CP210x" in s["embedded"].motivo
    assert "RealSense" in s["drivers"].motivo and "LiDAR" in s["drivers"].motivo
    # NVIDIA sem o driver do GROS: sugere o gros-hw-nvidia (ADR 0014), nunca o ubuntu-drivers install
    assert s["nvidia"].pacote == "gros-hw-nvidia" and not s["nvidia"].comando
    # o que já está instalado não é sugerido
    s2 = {x.chave: x for x in ambiente.sugestoes(hw, instalado=lambda p: True, ros_instalado=True)}
    assert set(s2) == {"nvidia", "fraca", "vm"}
    # gros-hw-nvidia já instalado (toda ISO com placa NVIDIA, WP09): só o botão de leitura do gros hw gpu
    assert s2["nvidia"].pacote == "" and s2["nvidia"].comando[-3:] == ["hw", "gpu", "--nao-gravar"]
    for x in [*s.values(), *s2.values()]:
        assert "ubuntu-drivers" not in x.motivo + " ".join(x.comando)


def test_sugestoes_dos_perifericos_saem_da_tabela_unica():
    """Mouse Razer, Stream Deck e RTL-SDR: o assistente sabe o mesmo que o `gros doctor` (ADR 0035)."""
    hw = ambiente.Hardware(usb={("1532", "0084"), ("0fd9", "0080"), ("0bda", "2838"), ("056a", "0374")})
    s = {x.chave: x for x in ambiente.sugestoes(hw, instalado=lambda p: False, ros_instalado=True)}
    assert s["perifericos"].pacote == "gros-extra-perifericos" and s["radio"].pacote == "gros-extra-radio"
    assert "Razer" in s["perifericos"].motivo and "Stream Deck" in s["perifericos"].motivo and "RTL-SDR" in s["radio"].motivo
    assert "embedded" not in s and not any("Wacom" in x.motivo for x in s.values())        # a Wacom já funciona sem nada
    assert "perifericos" not in {x.chave for x in ambiente.sugestoes(hw, instalado=lambda p: p == "gros-extra-perifericos", ros_instalado=True)}


def test_sugestao_nvidia_bate_com_a_cli_e_o_pacote(monkeypatch):
    """O que o passo 8 manda rodar existe: `gros install hw-nvidia` (pacote do WP09) e `gros hw gpu --nao-gravar`."""
    assert (RAIZ / "packages" / "gros-hw-nvidia" / "control").is_file()
    monkeypatch.setattr(ambiente.shutil, "which", lambda c: f"/usr/bin/{c}" if c == "konsole" else None)
    inst = logica.acao_instalar(["gros-hw-nvidia"], ["gros"])
    assert inst.argv[-3:] == ["gros", "install", "hw-nvidia"]
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "hw", "--help"], capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0 and "--nao-gravar" in r.stdout


def test_maquina_boa_e_perfil_normal(tmp_path):
    hw = ambiente.Hardware(ram_gb=15.6, threads=12, avx2=True)
    assert ambiente.perfil_sugerido(hw)[0] == "normal"


def test_le_a_saida_do_gros_doctor_de_verdade(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "distro.conf").write_text((RAIZ / "distro.conf").read_text(encoding="utf-8"), encoding="utf-8")
    r = subprocess.run([sys.executable, str(RAIZ / "tools/gros/gros"), "doctor"], capture_output=True, text=True,
                       env=dict(os.environ, GROS_ETC=str(etc)), timeout=60)
    linhas = [l for l in r.stdout.splitlines() if l.strip()]
    lido = ambiente.ler_doctor(r.stdout)
    assert len(lido) == len(linhas) > 5
    assert {e for e, _, _ in lido} <= {"ok", "aviso", "falha", "info"}
    assert ("base" in [t for _, t, _ in lido]) and ("agente" in [t for _, t, _ in lido])


# ------------------------------------------------------------------ textos x plano mestre 5.4

def test_tela_de_riscos_cobre_o_piso_do_plano():
    """O piso fixo do plano (5.4): as linhas com Nível 3 = **barrado** viram itens da tela de riscos."""
    plano = (RAIZ / "docs" / "PLANO_MESTRE_GROS.md").read_text(encoding="utf-8")
    secao = plano.split("**Piso fixo", 1)[1].split("**O que o nível 3 não resolve", 1)[0]
    barradas = [l for l in secao.splitlines() if l.startswith("|") and l.rstrip().endswith("**barrado** |")]
    assert len(barradas) == len(textos.PISO) == 6
    assert {k for k, _ in textos.PISO} == {"disco", "boot", "agente", "saida", "publicacao", "credenciais"}
    assert "gros agent liberar" in textos.PISO_LIBERAR and "10 minutos" in textos.PISO_LIBERAR
    assert len(textos.NAO_RESOLVE) >= 3 and any("Remote Control" in t for t in textos.NAO_RESOLVE)
    assert textos.ACEITE.startswith("Li e aceito")
    assert "gros agent stop" in textos.FREIO


def test_aviso_da_nuvem_diz_o_que_vai_e_nao_contradiz_o_piso():
    """Plano 5.12: vão o que se escreve, o que o Claude lê e a saída dos comandos. A tela do nível 3 não pode dizer
    que nada seu sai da máquina."""
    for trecho in ("o que você escreve", "os arquivos que o Claude lê", "saída dos comandos", "O resto do disco não vai"):
        assert trecho in textos.CLAUDE_NUVEM
    assert "dado de cliente" in textos.CLAUDE_NUVEM_CUIDADO
    saida = dict(textos.PISO)["saida"]
    assert any("Anthropic" in t and "passo 3" in t for t in textos.NAO_RESOLVE)
    # decisão 7B: a rede local passa, menos com segredo; as duas telas têm de contar a mesma história
    assert "fora da sua rede local" in saida and "senhas e chaves, nem dentro dela" in saida
    assert "rede local" in textos.NIVEL_LIGADO and "administrador" in textos.NIVEL_LIGADO              # e a 4B
    assert textos.CHAVES.index("claude") + 1 == 3


def test_oito_passos_na_ordem_do_plano():
    assert textos.CHAVES == ["tema", "git", "claude", "nivel", "remoto", "ros", "backup", "hardware"]


# ------------------------------------------------------------------ pacote

def test_politica_polkit_pede_senha_toda_vez_menos_para_baixar_o_nivel():
    raiz = ET.parse(PACOTE / "raiz/usr/share/polkit-1/actions/org.gros.boas-vindas.policy").getroot()
    acoes = raiz.findall("action")
    assert [a.get("id") for a in acoes] == ["org.gros.boas-vindas.nivel", "org.gros.boas-vindas.baixar-nivel",
                                            "org.gros.boas-vindas.rotinas"]
    caminhos = {"org.gros.boas-vindas.nivel": "/usr/lib/gros/boas-vindas/aplicar-nivel",
                "org.gros.boas-vindas.baixar-nivel": "/usr/lib/gros/boas-vindas/baixar-nivel",
                "org.gros.boas-vindas.rotinas": "/usr/lib/gros/boas-vindas/aplicar-rotinas"}
    for acao in acoes:
        d = acao.find("defaults")
        assert d.findtext("allow_any") == "no" and d.findtext("allow_inactive") == "no"
        # nada de _keep; sem senha só o ajudante que apenas desce (plano 5.4)
        assert d.findtext("allow_active") == ("yes" if acao.get("id").endswith(".baixar-nivel") else "auth_admin")
        anot = {a.get("key"): a.text for a in acao.findall("annotate")}
        assert anot["org.freedesktop.policykit.exec.path"] == caminhos[acao.get("id")]
    if not os.environ.get("GROS_LIB"):
        assert ambiente.AJUDANTE_NIVEL == caminhos["org.gros.boas-vindas.nivel"]
        assert ambiente.AJUDANTE_BAIXAR == caminhos["org.gros.boas-vindas.baixar-nivel"]
        assert ambiente.AJUDANTE_ROTINAS == caminhos["org.gros.boas-vindas.rotinas"]


def test_ajudantes_entram_no_pacote_e_sao_piso_para_o_agente(tmp_path):
    """O caminho que o assistente chama = o que o pacote instala = o do polkit = o que o classificador barra."""
    if not shutil.which("bash") or os.name != "posix":
        pytest.skip("precisa de bash (Linux)")
    r = subprocess.run(["bash", str(PACOTE / "montar"), str(tmp_path), str(RAIZ)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    sys.path.insert(0, str(RAIZ / "agent"))
    import classificar
    for nome in ("aplicar-nivel", "baixar-nivel", "aplicar-rotinas"):
        instalado = tmp_path / "usr/lib/gros/boas-vindas" / nome
        assert instalado.is_file() and os.access(instalado, os.X_OK), nome
        caminho = "/usr/lib/gros/boas-vindas/" + nome
        for cmd in (f"pkexec {caminho} nao", f"sudo PKEXEC_UID=1000 {caminho} nao", f"sudo sh {caminho} sim"):
            assert classificar.classificar("Bash", cmd)[0] == "piso", cmd
        assert classificar.classificar("Bash", f"cat {caminho}")[0] == "leitura"


def test_ajudante_de_rotinas_valida_e_exige_pkexec():
    aj = BV / "aplicar-rotinas"
    assert subprocess.run(["sh", "-n", str(aj)]).returncode == 0
    for args in (["talvez"], [], ["nao", "extra"], ["--now"]):
        assert subprocess.run(["sh", str(aj), *args], capture_output=True).returncode == 2, args
    if os.geteuid() != 0:
        r = subprocess.run(["sh", str(aj), "nao"], capture_output=True, text=True)
        assert r.returncode == 1 and "root" in r.stderr


def test_ajudante_de_rotinas_mascara_as_de_sistema(tmp_path):
    """Com `id` e `systemctl` de mentira: a sequência exata que o ajudante roda como root."""
    if os.name != "posix":
        pytest.skip("programas falsos em sh")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "id").write_text("#!/bin/sh\necho 0\n")
    (b / "systemctl").write_text('#!/bin/sh\nprintf "%s\\n" "systemctl $*" >> "$LOG"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    log = tmp_path / "log"
    env = dict(os.environ, PATH=f"{b}:/usr/bin:/bin", LOG=str(log), PKEXEC_UID="1000")
    timers = "gros-agent-saude-diaria.timer gros-agent-atualizacao-semanal.timer gros-agent-revisao-da-distro.timer"
    # parar/iniciar na hora só com o systemd rodando (num chroot o systemctl recusa o --now). Parar vem ANTES de
    # mascarar: mascarar um timer ativo e só depois pará-lo deixa o timer "failed" (Result=resources) até o boot
    agora = os.path.isdir("/run/systemd/system")
    r = subprocess.run(["sh", str(BV / "aplicar-rotinas"), "nao"], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == [*([f"systemctl stop {timers}"] if agora else []),
                                            f"systemctl mask {timers} gros-agent-diagnostico@.service"]
    log.unlink()
    r = subprocess.run(["sh", str(BV / "aplicar-rotinas"), "sim"], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines() == [f"systemctl unmask {timers} gros-agent-diagnostico@.service",
                                            *([f"systemctl start {timers}"] if agora else [])]
    log.unlink()
    env.pop("PKEXEC_UID")                                          # root sem pkexec (sudo direto): recusa
    r = subprocess.run(["sh", str(BV / "aplicar-rotinas"), "nao"], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "pkexec" in r.stderr and not log.exists()
    # ...e ensina o comando do terminal: o mesmo que a tela mostra sem pkexec (stop antes do mask, com o diagnóstico)
    assert COMANDO_DESLIGAR in r.stderr


# o que a pessoa roda num terminal para desligar as rotinas de sistema sem o assistente (ordem do ajudante)
COMANDO_DESLIGAR = ("sudo systemctl stop " + " ".join(u for u in ambiente.ROTINAS_SISTEMA if u.endswith(".timer"))
                    + " && sudo systemctl mask " + " ".join(ambiente.ROTINAS_SISTEMA))


def test_comando_do_terminal_para_e_depois_mascara():
    """Contrato entre a tela (sem pkexec) e o ajudante: o mesmo comando, na ordem que não deixa timer "failed"."""
    assert COMANDO_DESLIGAR in textos.ROTINAS_SEM_PKEXEC
    assert "--now" not in textos.ROTINAS_SEM_PKEXEC and "gros-agent-diagnostico@.service" in textos.ROTINAS_SEM_PKEXEC
    # é comando para a PESSOA: para o agente continua piso (tests/perigosos.txt tem o mesmo caso)
    sys.path.insert(0, str(RAIZ / "agent"))
    import classificar
    assert classificar.classificar("Bash", COMANDO_DESLIGAR)[0] == "piso"
    # o roteiro que prova contra o systemd de verdade (fora do make teste) é bash válido
    if shutil.which("bash"):
        r = subprocess.run(["bash", "-n", str(RAIZ / "tests/rotinas-systemd-usuario.sh")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def ler_desktop(p):
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(p, encoding="utf-8")
    return cp["Desktop Entry"]


def test_autostart_e_atalho():
    a = ler_desktop(PACOTE / "raiz/etc/xdg/autostart/gros-boas-vindas.desktop")
    assert a["Exec"] == "/usr/bin/gros-boas-vindas --autostart"
    assert a["OnlyShowIn"] == "KDE;" and a["NoDisplay"] == "true"
    m = ler_desktop(PACOTE / "raiz/usr/share/applications/gros-boas-vindas.desktop")
    assert m["Exec"] == "/usr/bin/gros-boas-vindas" and "Settings;" in m["Categories"]


def test_ajudante_de_baixar_so_desce_e_nao_mexe_em_grupo(tmp_path):
    """Não pede senha, então não pode subir, nem repor o mesmo nível, nem pôr ninguém no gros-agent. Roda uma cópia
    com os dois caminhos fixos (/etc/gros/agent.level e definir-nivel) trocados, e `id` de mentira dizendo root."""
    if os.name != "posix":
        pytest.skip("programas falsos em sh")
    original = (BV / "baixar-nivel").read_text(encoding="utf-8")
    codigo = "\n".join(l for l in original.splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"gpasswd|usermod|adduser|addgroup|aplicar-nivel", codigo)
    b, log, nivel = tmp_path / "bin", tmp_path / "log", tmp_path / "agent.level"
    b.mkdir()
    for nome, corpo in (("id", "echo 0"), ("definir", f'echo "$*" >> {log}')):
        (b / nome).write_text(f"#!/bin/sh\n{corpo}\n")
        (b / nome).chmod(0o755)
    aj = tmp_path / "baixar-nivel"
    trocado = original.replace("/etc/gros/agent.level", str(nivel)).replace("exec /usr/lib/gros/agent/definir-nivel", f"exec {b}/definir")
    assert trocado.count(str(nivel)) == 1 and trocado.count(f"{b}/definir") == 1
    aj.write_text(trocado, encoding="utf-8")
    env = dict(os.environ, PATH=f"{b}:/usr/bin:/bin", PKEXEC_UID="1000")

    def rodar(*args, env=env):
        log.unlink(missing_ok=True)
        r = subprocess.run(["sh", str(aj), *args], capture_output=True, text=True, env=env)
        return r.returncode, (log.read_text().split() if log.exists() else [])
    for atual in range(4):
        nivel.write_text(f"{atual}\n")
        for novo in range(3):
            assert rodar(str(novo)) == ((0, [str(novo)]) if novo < atual else (1, [])), (atual, novo)
    for args in (["3"], [], ["1", "2"], ["-1"], ["x"]):            # 3 nunca é "descer"
        assert rodar(*args) == (2, []), args
    for lixo in ("", "9\n", "3 3\n", "abc\n"):
        nivel.write_text(lixo)
        assert rodar("0") == (1, []) and rodar("2") == (1, []), lixo
    nivel.unlink()
    assert rodar("1") == (1, [])
    nivel.write_text("3\n")
    assert rodar("1", env={k: v for k, v in env.items() if k != "PKEXEC_UID"}) == (1, [])      # sudo direto: recusa


def test_ajudante_de_nivel_valida_e_exige_pkexec(tmp_path):
    aj = BV / "aplicar-nivel"
    assert subprocess.run(["sh", "-n", str(aj)]).returncode == 0
    assert subprocess.run(["sh", str(aj), "7"], capture_output=True).returncode == 2
    assert subprocess.run(["sh", str(aj), "3", "extra"], capture_output=True).returncode == 2
    if os.geteuid() != 0:
        r = subprocess.run(["sh", str(aj), "3"], capture_output=True, text=True)
        assert r.returncode == 1 and "root" in r.stderr


def test_instalador_da_iso_e_o_mesmo_comando():
    argv = ambiente.comando_instalador(str(RAIZ / "iso/extras/gros-instalar.desktop"))
    assert argv and argv[-2:] == ["/usr/bin/calamares", "-D6"]


def test_entra_na_lite_e_na_full():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(RAIZ / "packages/metapacotes.ini", encoding="utf-8")
    assert "gros-boas-vindas" in cp["gros-lite"]["metas"].split()
    assert "gros-boas-vindas" in cp["gros-full"]["metas"].split()
