"""O roteiro lab/vbox/caso-tema-na-entrada.py com uma VM de mentira: aprova a sessão inteira num tema só e reprova a mistura.

O lado de dentro (tema_dentro.py) é respondido pela VM falsa e, no fim deste arquivo, roda com comandos falsos; contra um KWin de
verdade quem o prova é a fumaça.
"""
import base64
import gzip
import hashlib
import importlib.util
import json
import re
import shlex
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
LAB = RAIZ / "lab" / "vbox"
LARG, ALT, ZOOM = 320, 200, 4                           # um quarto da tela que o KWin diz ter: a escala entra na conta
PAINEL, JANELA, MIOLO = (0, 760, 1280, 40), (300, 60, 760, 660), (300, 90, 760, 630)


def png(larg, alt, linha, filtros=(0,)):
    cru, ant = bytearray(), bytes(larg * 3)
    for y in range(alt):
        lin, f = bytes(linha(y)), filtros[y % len(filtros)]
        cru.append(f)
        for i, v in enumerate(lin):
            e, c, ec = (lin[i - 3], ant[i], ant[i - 3]) if i >= 3 else (0, ant[i], 0)
            p = e + c - ec
            paeth = min((abs(p - e), 0, e), (abs(p - c), 1, c), (abs(p - ec), 2, ec))[2]
            cru.append((v - (0, e, c, (e + c) // 2, paeth)[f]) & 255)
        ant = lin

    def parte(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + parte(b"IHDR", struct.pack(">IIBBBBB", larg, alt, 8, 2, 0, 0, 0))
            + parte(b"IDAT", zlib.compress(bytes(cru), 1)) + parte(b"IEND", b""))


@pytest.fixture
def caso(monkeypatch, tmp_path):
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(LAB))
    sys.modules.pop("roteiro", None)
    spec = importlib.util.spec_from_file_location("caso_tema", LAB / "caso-tema-na-entrada.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m, "ESPERA", dict.fromkeys(m.ESPERA, 0))
    yield m
    sys.modules.pop("roteiro", None)


class VMFalsa:
    """Uma VM instalada. defeitos: {momento: {parte que fica no outro tema, ou 'sem-janela', 'arquivos', 'relogio', 'nao-entra'}}"""

    def __init__(self, m, defeitos=None, estado="running"):
        self.m, self.defeitos, self.estado = m, defeitos or {}, estado
        self.sessao, self.hora, self.momento, self.digitado, self.vezes, self.agenda = False, "09:00", "", "", 0, False
        self.b64, self.entradas, self.chamadas = "", [], []

    def __call__(self, acao, nome, *args, checar=True, tempo=None):
        self.chamadas.append((acao, *args))
        saida, cod = "", 0
        if acao == "estado":
            saida = self.estado
        elif acao == "ligar":
            self.estado = "running"
        elif acao == "teclas":
            self.digitado = args[0]
        elif acao == "tecla":
            if args[0] == "enter" and self.digitado == self.m.SENHA and "nao-entra" not in self.ruins():
                self.sessao = True
        elif acao == "tela":
            Path(args[0]).write_bytes(self.foto())
        elif acao == "shell":
            saida, cod = self.shell(args[0])
        return subprocess.CompletedProcess([acao], cod, saida, "")

    def ruins(self):
        return self.defeitos.get(self.momento, set())

    def shell(self, linha):
        if (x := re.search(r"printf %s '([^']*)' >>", linha)):
            self.b64 += x.group(1)
        elif "gunzip" in linha:
            dados = gzip.decompress(base64.b64decode(self.b64))
            assert dados == (LAB / "tema_dentro.py").read_bytes().replace(b"\r\n", b"\n")
            return hashlib.sha256(dados).hexdigest() + "  x", 0
        elif "id -u" in linha:
            return "0", 0
        elif "tema_dentro.py" in linha and "sudo -n bash -c" in linha:
            comando = shlex.split(linha.split("sudo -n bash -c ", 1)[1])[0]
            return "ruido da serial\n@@" + json.dumps(self.dentro(*shlex.split(comando)[2:])), 0
        return "", 0

    def dentro(self, acao, *args):
        if acao == "usuario-novo":
            self.sessao = False
        elif acao == "tela-de-login":
            self.sessao, self.hora = False, args[1]
            self.agenda = args[2:] == ("com-agenda",)
            self.momento = ["primeira-de-dia", "voltou-de-dia", "voltou-com-agenda", "primeira-a-noite"][len(self.entradas)]
            self.entradas.append((self.hora, *args[2:]))
        elif acao == "relogio":
            if args[0] == "certo" and "relogio-preso" in self.ruins():
                return {"ok": False, "erro": "date: sem permissão"}
            self.hora = args[0]
            if self.momento == "primeira-de-dia":
                self.momento = "anoiteceu"
        elif acao == "fatos":
            return self.fatos()
        return {"ok": True, "erro": ""}

    def quer(self):
        return "claro" if self.hora == "12:00" else "escuro"

    def fatos(self):
        ruins, quer = self.ruins(), self.quer()
        if "arquivos" in ruins:
            quer = "claro" if quer == "escuro" else "escuro"
        pacote, esquema, icones = self.m.ARQUIVOS[quer]
        janelas = [{"classe": "plasmashell", "painel": True, "mesa": False, "quadro": PAINEL, "dentro": PAINEL},
                   {"classe": "plasmashell", "painel": False, "mesa": True, "quadro": (0, 0, 1280, 800), "dentro": (0, 0, 1280, 800)}]
        if "sem-janela" not in ruins:
            janelas.append({"classe": "gros-boas-vindas", "painel": False, "mesa": False, "quadro": JANELA, "dentro": MIOLO})
        return {"hora": "09:00" if "relogio" in ruins else self.hora, "plasmashell": self.sessao, "pacote": pacote, "esquema": esquema,
                "icones": icones, "agenda": self.agenda, "tela": [1280, 800], "janelas": janelas if self.sessao else []}

    def foto(self):
        """Cada parte na cor do tema, com 'ícones' na cor oposta por cima: a mediana tem de passar por eles."""
        tons = {"claro": 240, "escuro": 18}
        cor = {}
        for parte in self.m.PARTES:
            t = self.quer()
            cor[parte] = tons["claro" if (t == "claro") != (parte in self.ruins()) else "escuro"]
        partes = [(PAINEL, "painel"), (JANELA, "barra de título"), (MIOLO, "janela das Boas-vindas")]

        def linha(y):
            lin = bytearray([cor["papel de parede"]] * LARG * 3)
            for (x, yy, l, a), parte in partes:
                if yy // ZOOM <= y < (yy + a) // ZOOM:
                    for px in range(x // ZOOM, (x + l) // ZOOM):
                        v = cor[parte] if px % 7 else 255 - cor[parte]
                        lin[px * 3:px * 3 + 3] = bytes([v] * 3)
            return lin
        prontas = {}

        def guardada(y):
            chave = tuple(yy // ZOOM <= y < (yy + a) // ZOOM for (_, yy, _, a), _ in partes)
            return prontas.setdefault(chave, linha(y))
        return png(LARG, ALT, guardada)


def rodar(caso, monkeypatch, tmp_path, *extra, **kw):
    falsa = VMFalsa(caso, **kw)
    monkeypatch.setattr(caso.roteiro, "vm", falsa)
    codigo = caso.main(["--vm", "gros-lab-inst", "--saida", str(tmp_path / "saida"), *extra])
    return falsa, codigo, json.loads((tmp_path / "saida/resultado.json").read_text(encoding="utf-8"))


def test_sessao_inteira_no_tema_da_hora_passa(caso, monkeypatch, tmp_path):
    falsa, codigo, r = rodar(caso, monkeypatch, tmp_path, "--iso", "gros-lite-x.iso")
    assert codigo == 0 and r["passou"] and r["falha"] is None, r["falha"]
    assert falsa.entradas == [("12:00",), ("12:00", "sem-agenda"), ("12:00", "com-agenda"), ("21:00",)]
    assert (r["caso"], r["vm"], r["iso"]) == ("tema-na-entrada", "gros-lab-inst", "gros-lite-x.iso") and r["inicio"] and r["fim"]
    momentos = ["primeira-de-dia", "anoiteceu", "voltou-de-dia", "voltou-com-agenda", "primeira-a-noite"]
    assert [r["numeros"][x]["partes"]["painel"] for x in momentos] == ["claro", "escuro", "claro", "claro", "escuro"]
    for x in momentos:
        assert any(e.endswith(f"-{x}.png") for e in r["evidencias"]), x
    assert "relatorio.md" in r["evidencias"]
    assert not re.fullmatch(r"\d\d:\d\d", falsa.hora)                    # o relógio da VM foi devolvido
    assert ("desligar",) not in falsa.chamadas                          # já estava ligada: não é dele desligar


@pytest.mark.parametrize("momento,defeito,na_falha", [
    ("primeira-de-dia", "barra de título", "primeira-de-dia: barra de título no tema claro"),       # o que a ISO de 22/12 mostrou
    ("primeira-de-dia", "painel", "primeira-de-dia: painel no tema claro"),
    ("anoiteceu", "janela das Boas-vindas", "anoiteceu: janela das Boas-vindas no tema escuro"),
    ("voltou-de-dia", "papel de parede", "voltou-de-dia: papel de parede no tema claro"),
    ("voltou-com-agenda", "arquivos", "voltou-com-agenda: os arquivos dizem claro"),
    ("primeira-a-noite", "sem-janela", "primeira-a-noite: janela das Boas-vindas no tema escuro"),
    ("primeira-a-noite", "relogio", "primeira-a-noite: a VM está mesmo nas 21 horas"),
])
def test_mistura_reprova_e_diz_onde(caso, monkeypatch, tmp_path, momento, defeito, na_falha):
    _, codigo, r = rodar(caso, monkeypatch, tmp_path, defeitos={momento: {defeito}})
    assert codigo == 1 and not r["passou"] and na_falha in r["falha"]
    assert all(x.startswith(momento) for x in r["falha"].split("; "))   # e só ali


def test_sessao_que_nao_abre_reprova_e_devolve_o_relogio(caso, monkeypatch, tmp_path):
    falsa, codigo, r = rodar(caso, monkeypatch, tmp_path, defeitos={"voltou-de-dia": {"nao-entra"}})
    assert codigo == 1 and "voltou-de-dia: a sessão não abriu" in r["falha"] and falsa.hora == "certo"


def test_relogio_que_nao_volta_nao_esconde_o_que_parou_o_caso(caso, monkeypatch, tmp_path):
    _, codigo, r = rodar(caso, monkeypatch, tmp_path, defeitos={"voltou-de-dia": {"nao-entra", "relogio-preso"}})
    assert codigo == 1 and "voltou-de-dia: a sessão não abriu" in r["falha"] and "o relógio da VM voltou" in r["falha"]


def test_vm_que_nao_existe_reprova(caso, monkeypatch, tmp_path):
    _, codigo, r = rodar(caso, monkeypatch, tmp_path, estado="inexistente")
    assert codigo == 1 and "instale com instalar-iso.py" in r["falha"]


def test_leitor_de_png_com_todos_os_filtros(caso, tmp_path):
    tons = [[(x * 5 + y * 11) % 256 for x in range(40)] for y in range(20)]
    (tmp_path / "x.png").write_bytes(png(40, 20, lambda y: [v for t in tons[y] for v in (t, t, t)], (0, 1, 2, 3, 4)))
    assert caso.luzes(tmp_path / "x.png") == (40, 20, [bytes(t) for t in tons])


@pytest.fixture
def dentro(monkeypatch, tmp_path):
    """O tema_dentro.py com comandos falsos: m.feitos guarda o que ele mandou rodar, m.vivos os processos do usuário."""
    if sys.platform == "win32":
        pytest.skip("o lado de dentro só roda no Linux (pwd)")
    import os
    import pwd
    spec = importlib.util.spec_from_file_location("tema_dentro", LAB / "tema_dentro.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.feitos, m.vivos, m.greeter = [], [1], True
    eu = pwd.getpwuid(os.getuid())
    contas = [pwd.struct_passwd(("k44", "x", 1444, 1444, "", str(tmp_path), "/bin/bash")),
              pwd.struct_passwd(("sddm", "x", 1445, 1445, "", "/", "/bin/false"))]

    def rodar(*args, tempo=60, entrada=None):
        m.feitos.append(" ".join(args) + (f" < {entrada}" if entrada else ""))
        if args[:2] == ("loginctl", "terminate-user"):
            m.vivos = []
        return 0, "", ""

    def pids(uid, nome=""):
        return [9] if nome.startswith("sddm-greeter") and m.greeter else [] if nome else m.vivos
    monkeypatch.setattr(m, "rodar", rodar)
    monkeypatch.setattr(m, "pids", pids)
    monkeypatch.setattr(m, "SDDM_ESTADO", str(tmp_path / "state.conf"))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m.shutil, "chown", lambda *a: None)
    monkeypatch.setattr(m.pwd, "getpwnam", lambda n: next(c for c in contas if c.pw_name == n))
    monkeypatch.setattr(m.pwd, "getpwall", lambda: [eu, *contas])
    return m


def test_tela_de_login_encerra_a_sessao_acerta_o_relogio_e_so_entao_volta(dentro, tmp_path):
    assert dentro.tela_de_login("k44", "12:00", "com-agenda")["ok"]
    ordem = [next(i for i, c in enumerate(dentro.feitos) if c.startswith(x)) for x in (
        "systemctl stop sddm", "loginctl terminate-user k44", "timedatectl set-ntp false", "date -s", "systemctl start sddm")]
    assert ordem == sorted(ordem) and re.search(r"date -s \d{4}-\d\d-\d\d 12:00$", "\n".join(dentro.feitos), re.M)
    # usuário e Plasma já escolhidos: a mão que o roteiro tem é só digitar a senha
    assert (tmp_path / "state.conf").read_text() == "[Last]\nSession=/usr/share/wayland-sessions/plasma.desktop\nUser=k44\n"
    agenda = tmp_path / ".local/state/lookandfeelautoswitcherstaterc"
    assert "SerializedSchedule=" in agenda.read_text()
    assert dentro.tela_de_login("k44", "12:00", "sem-agenda")["ok"] and not agenda.exists()
    dentro.greeter = False
    assert dentro.tela_de_login("k44", "12:00") | {"agora": ""} == {"ok": False, "erro": "a tela de login não apareceu", "agora": ""}


def test_o_virtualbox_nao_desfaz_o_relogio_do_teste(dentro):
    """O serviço dos adicionais de convidado acerta a VM pela hora do PC: no meio do caso, a sessão voltaria ao tema de agora."""
    dentro.relogio("20:00")
    assert dentro.feitos.index("systemctl stop virtualbox-guest-utils") < next(
        i for i, c in enumerate(dentro.feitos) if c.startswith("date"))
    dentro.feitos.clear()
    dentro.relogio("certo", "1766500000")
    assert {"date -s @1766500000", "systemctl start virtualbox-guest-utils", "timedatectl set-ntp true"} <= set(dentro.feitos)


def test_usuario_novo_apaga_o_de_antes(dentro):
    assert dentro.usuario_novo("k44", "segredo")["ok"]
    apagou, criou, senha = (next(i for i, c in enumerate(dentro.feitos) if c.startswith(x))
                            for x in ("userdel -r -f k44", "useradd -m", "chpasswd < k44:segredo"))
    assert apagou < criou < senha


@pytest.mark.skipif(sys.platform == "win32", reason="o lado de dentro só roda no Linux (pwd)")
def test_agenda_salva_e_a_que_o_plasma_le():
    """fromState() do KNightTime 6.6.5: versão 1, oito ciclos, meio-dia e as duas transições em milissegundos."""
    from datetime import datetime
    spec = importlib.util.spec_from_file_location("tema_dentro", LAB / "tema_dentro.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    dados = base64.b64decode(m.agenda_salva())
    assert struct.unpack_from(">ii", dados) == (1, 8) and len(dados) == 8 + 8 * 48
    meio, t1, manha, fim_manha, t2, tarde, fim_tarde = struct.unpack_from(">qiqqiqq", dados, 8 + 48)      # o ciclo de hoje
    assert (t1, t2) == (0, 1)
    assert [datetime.fromtimestamp(x / 1000).strftime("%H:%M") for x in (manha, fim_manha, meio, tarde, fim_tarde)] == [
        "06:00", "06:30", "12:00", "18:00", "18:30"]
    assert datetime.fromtimestamp(meio / 1000).date() == datetime.now().date()
