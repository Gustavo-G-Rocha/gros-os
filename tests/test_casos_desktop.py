"""Roteiros de VM do desktop (k38): caso-desktop, caso-janelas, caso-discos e caso-memoria contra uma VM falsa.

A VM falsa entra pela linha de comando do vm.py DE VERDADE (o mesmo argparse, com as ações trocadas): opção que o vm.py não
tem reprova aqui. Por trás há um GROS de mentira com o que importa: a ordem do foco na tela de login, os menus lidos dos
.desktop do gros-mime, o Modo ROS, o banco e as janelas. O que roda dentro da VM de verdade é ensaiado à parte
(tests/casos-desktop-chroot.sh).
"""
import base64
import contextlib
import functools
import gzip
import hashlib
import importlib.util
import io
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
VBOX = RAIZ / "lab" / "vbox"
MIME = {"gravacao.mcap": "application/x-mcap", "robo.urdf": "application/x-urdf+xml", "mundo.sdf": "application/x-sdf+xml",
        "mapa.pgm": "image/x-portable-graymap", "mapa.yaml": "application/yaml", "teste.launch.py": "text/x-ros2-launch-python",
        "pasta-comum": "inode/directory", "notas.txt": "text/plain"}
CHAVES = {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}


def carregar(nome, arquivo):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def png(l, a, linha, filtros=(0,)):
    """PNG RGB com a linha y dada por linha(y); usa os filtros pedidos, um por linha, em rodízio."""
    cru, ant, n = bytearray(), bytes(l * 3), 3
    for y in range(a):
        lin, f = bytes(linha(y)), filtros[y % len(filtros)]
        cru.append(f)
        for i, v in enumerate(lin) if f else ():
            e, c, ec = (lin[i - n], ant[i], ant[i - n]) if i >= n else (0, ant[i], 0)
            p = e + c - ec
            paeth = min((abs(p - e), 0, e), (abs(p - c), 1, c), (abs(p - ec), 2, ec))[2]
            cru.append((v - {1: e, 2: c, 3: (e + c) // 2, 4: paeth}[f]) & 255)
        if not f:
            cru += lin
        ant = lin

    def parte(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + parte(b"IHDR", struct.pack(">IIBBBBB", l, a, 8, 2, 0, 0, 0))
            + parte(b"IDAT", zlib.compress(bytes(cru), 1)) + parte(b"IEND", b""))


@functools.lru_cache
def foto(claro, desenhada, zoom):
    fundo = bytes([240 if claro else 15] * 3 * 1280)
    faixas = [b"".join(bytes([(x // 4 * 7 + zoom * 91 + t * 30) % 256] * 3) for x in range(1280)) for t in range(8)]
    return png(1280, 800, lambda y: faixas[y // 8 % 8] if desenhada and y > 300 else fundo)


def menus_do_pacote(tipo):
    """O menu que o Dolphin montaria para o tipo, lido dos .desktop do gros-mime: [{nome, itens?}] e {caminho: ação}."""
    menu, acoes = [{"nome": "Abrir com o Kate"}, {"nome": "Propriedades"}], {}
    for arq in sorted((RAIZ / "packages/gros-mime/raiz/usr/share/kio/servicemenus").glob("*.desktop")):
        t = arq.read_text(encoding="utf-8")
        chave = lambda k: (re.search(rf"^{re.escape(k)}=(.*)$", t, re.M) or [0, ""])[1]  # noqa: E731
        if tipo not in chave("MimeType").split(";") and "all/all" not in chave("MimeType"):
            continue
        for nome, ex in re.findall(r"^\[Desktop Action \w+\]\nName=(.*)\n(?:.*\n)*?Exec=\S+ (\S+) %f", t, re.M):
            sub = chave("X-KDE-Submenu")
            if sub:
                pai = next((m for m in menu if m["nome"] == sub), None) or menu.append({"nome": sub, "itens": []}) or menu[-1]
                pai["itens"].append({"nome": nome})
            else:
                menu.append({"nome": nome})
            acoes[f"{sub}/{nome}" if sub else nome] = ex
    return menu, acoes


class VMFalsa:
    """Um GROS instalado de mentira. `defeitos` liga as falhas que os roteiros têm de pegar."""

    SESSOES = ["gros-sim.desktop", "plasma.desktop", "plasmax11.desktop"]

    def __init__(self, tmp, *, defeitos=(), pacotes=(), ram=4000, full=False):
        self.tmp, self.defeitos, self.pacotes, self.ram, self.full = tmp, set(defeitos), set(pacotes), ram, full
        self.estado, self.arquivos, self.pedidos = "running", {}, []
        self.sessao, self.tela_login, self.boot, self.proximo = None, False, 1, 100
        self.banco, self.cliente = False, False
        self.usuario_novo()

    # ---- o sistema
    def usuario_novo(self):
        self.sair()
        self.ros, self.nota, self.avisos, self.energia, self.qt = False, [], [], "balanced", ""
        self.perfis, self.chamadas, self.hora, self.zoom = ["balanced", "power-saver"], [], 12, 0

    def sair(self):
        self.sessao, self.janelas, self.digitado, self.pendente = None, [], "", None

    def janela(self, classe, titulo="", cmd="", normal=True, plataforma="xcb"):
        self.proximo += 1
        self.janelas.append(dict(id=str(self.proximo), titulo=titulo, classe=classe, pid=self.proximo, x=10, y=10, l=700, a=500,
                                 cx=10, cy=40, normal=normal, ativa=True, cmd=cmd or classe, plataforma=plataforma))

    def abrir_programa(self, linha):
        if linha == "exit":
            self.trocar_modo(False)
            self.sair()
            self.tela_login = "nao-volta" not in self.defeitos
            return
        plat = "wayland" if self.qt == "wayland" else "xcb"
        for prog, classe in (("rviz", "rviz2"), ("gz", "gz-sim-gui"), ("gazebo", "gz-sim-gui"), ("--gui", "rviz2"),
                             ("--level 3", "gz-sim-gui"), ("rqt", "rqt_gui")):
            if prog in linha and f"{classe}-nao-abre-{plat}" not in self.defeitos:
                self.janela(classe, plataforma=plat)
                return

    def trocar_modo(self, ligar):
        if ligar and self.banco and not self.cliente and "nao-pede-senha" not in self.defeitos:
            self.pendente = "ros"
            self.janela("polkit-kde-authentication-agent-1", normal=False)
            return
        self.ros = ligar
        self.nota = ["efeitos", "animacoes", "energia"] if ligar or "sobra" in self.defeitos else []
        if not ligar and self.pendente == "religar":
            self.banco, self.pendente = True, None
        self.energia = "performance" if ligar and "performance" in self.perfis else "balanced"
        self.avisos.append(["GROS", "Modo ROS " + ("ligado" if ligar else "desligado"), "3 ajuste(s)"])

    def efeitos(self):
        return ["zoom"] if self.ros and "efeitos-ficam" not in self.defeitos else ["blur", "slide", "zoom"]

    def entrar(self, sessao):
        self.sessao, self.tela_login = sessao, False
        if "sobra-no-reinicio" not in self.defeitos:
            self.ros, self.nota, self.energia = False, [], "balanced"
        if sessao == "gros-sim.desktop":
            self.janela("rviz2")
            self.janela("org.kde.konsole")
            self.trocar_modo(True)

    # ---- o que o vm.py manda
    def tecla(self, a):
        for t in a.teclas:
            if self.tela_login:
                ordem = ["usuario", "senha", "botao", "sessao"]
                if t in ("tab", "shift+tab"):
                    self.foco = ordem[ordem.index(self.foco) + (1 if t == "tab" else -1)]
                elif t in ("up", "down") and self.foco == "sessao":
                    self.indice = min(max(self.indice + (1 if t == "down" else -1), 0), len(self.SESSOES) - 1)
                elif t == "enter" and self.foco == "senha" and self.digitado == "gros-teste-1":
                    self.digitado = ""
                    self.entrar(self.SESSOES[self.indice])
            elif t == "meta+r" and self.sessao:
                if "spectacle" not in self.defeitos:
                    self.trocar_modo(not self.ros)
            elif t == "enter" and self.pendente == "ros":
                assert self.digitado == "gros-teste-1"
                self.janelas = [j for j in self.janelas if "polkit" not in j["classe"]]
                self.banco, self.pendente, self.digitado = False, None, ""
                self.trocar_modo(True)
                self.nota.append("servicos")
                self.pendente = "religar"
            elif t == "enter":
                linha, self.digitado = self.digitado, ""
                self.abrir_programa(linha)

    def teclas(self, a):
        assert a.abnt2
        self.digitado += a.texto

    def tela(self, a):
        """Fundo claro ou escuro no alto; embaixo, um desenho que muda a cada giro da roda."""
        claro = not (self.hora == 20 and "papel-nao-troca" not in self.defeitos)
        Path(a.arq).write_bytes(foto(claro, "nao-desenha" not in self.defeitos, self.zoom % 2))

    def shell(self, a):
        cmd = a.comando
        if m := re.fullmatch(r"printf %s '(\S+)' >> (\S+)", cmd):
            self.arquivos[m[2]] = self.arquivos.get(m[2], "") + m[1]
        elif m := re.fullmatch(r"mkdir -p \S+ && : > (\S+)", cmd):
            self.arquivos[m[1]] = ""
        elif m := re.match(r"base64 -d (\S+) \| gunzip > (\S+);", cmd):
            self.arquivos[m[2]] = gzip.decompress(base64.b64decode(self.arquivos[m[1]]))
            print(hashlib.sha256(self.arquivos[m[2]]).hexdigest(), m[2])
        elif "sudo -n bash -c" in cmd:
            interno = shlex.split(cmd)[shlex.split(cmd).index("-c") + 1]
            p = shlex.split(interno)
            if p[0] != "python3":
                print("0")
            else:
                assert p[1] in self.arquivos, f"{p[1]} não foi levado para a VM"
                self.pedidos.append(p[2:])
                r = getattr(self, Path(p[1]).stem + "_" + p[2].replace("-", "_"))(*p[3:])
                print("[ruído do kernel]\n@@" + json.dumps(r, ensure_ascii=False))
        elif "gros-files" in cmd:
            sys.exit(0 if self.full else 1)
        elif "media-info" in cmd:
            print('GROS 0.1.0 "lite" - amd64 (20261222)')
        elif "pgrep" in cmd:
            vivo = "guloso-sobrevive" in self.defeitos
            sys.exit(int(not vivo) if not cmd.startswith("!") else int(vivo))
        elif cmd.startswith("tail -1"):
            print("3904 MB")
        elif "fim-" in cmd:
            print("0")

    # ---- desktop.py
    def desktop_ram(self): return {"mb": self.ram}
    def desktop_usuario_novo(self, u, s): self.usuario_novo(); return {"ok": True}
    def desktop_acessibilidade(self, u): return {"ok": True}
    def desktop_vigiar_avisos(self, u): self.avisos = []; return {"ok": True}
    def desktop_avisos(self): return {"avisos": self.avisos if "sem-aviso" not in self.defeitos else self.avisos and [["x", "outro", ""]] * len(self.avisos)}
    def desktop_preparar_arquivos(self, u): return {"ok": True, "erro": "", "pasta": "/home/k38/k38-tipos"}
    def desktop_plataforma_qt(self, u, p): self.qt = p; return {"ok": True}
    def desktop_energia_falsa(self): self.perfis = ["performance", *self.perfis]; return {"ok": True}

    def desktop_tela_de_login(self, u):
        self.sair()
        self.tela_login, self.foco, self.indice = True, "senha", 1
        return {"ok": True, "sessoes": self.SESSOES}

    def desktop_quem(self, u):
        s = self.sessao
        return {"plasmashell": 11 * self.boot if s and "plasma" in s else 0, "kwin_wayland": 12 if s and "x11" not in s else 0,
                "kwin_x11": 0, "Xwayland": 14, "konsole": int(any("konsole" in j["classe"] for j in self.janelas)), "spectacle": 0,
                "sddm": 5, "greeter": int(self.tela_login), "tipo": "wayland", "sessao_escolhida": s or ""}

    def desktop_matar(self, u, *grupos):
        if "janelas" in grupos:
            self.janelas = []
        return {"mortos": 0}

    def desktop_janelas(self, u):
        assert self.sessao, "sem KWin: a sessão não está aberta"
        return {"tela": [1280, 800], "janelas": self.janelas}

    def desktop_janela(self, u, ident, fazer, *geo):
        j = next(j for j in self.janelas if j["id"] == ident)
        if fazer == "geometria":
            j["x"], j["y"], j["l"], j["a"] = map(int, geo)
        return self.desktop_janelas(u)

    def desktop_mouse(self, fazer, *resto):
        self.zoom += "sem-zoom" not in self.defeitos
        return {"ok": True}

    def desktop_comando(self, u, modo, *args):
        if "kstart" in args:
            self.abrir_programa(args[-1])
        elif args[0] == "gros":
            self.trocar_modo(False)
        else:
            self.janela(args[0])
        return {"codigo": 0, "saida": ""}

    def desktop_modo(self, u):
        return {"marca": "ros" if self.ros else "normal", "marca_sistema": "ros" if self.ros else "normal", "nota": bool(self.nota),
                "spectacle": "spectacle" in self.defeitos, "feito": self.nota, "efeitos": self.efeitos(),
                "animacao": "0" if self.ros else "0.5", "energia": self.energia, "perfis": self.perfis, "gravar_regiao": "Meta+Shift+R"}

    def desktop_banco(self, fazer):
        if "sem-rede" in self.defeitos:
            return {"ok": False, "erro": "apt: sem rede"}
        self.banco = {"instalar": True, "ligar": True, "desligar": False}.get(fazer, self.banco)
        self.cliente = {"ocupar": True, "soltar": False}.get(fazer, self.cliente)
        return {"ok": True, "ativo": self.banco, "cliente": self.cliente}

    def desktop_registrar_acoes(self, fazer):
        antes, self.chamadas = self.chamadas, []
        return {"ok": True, "chamadas": antes}

    def desktop_menu(self, u, arquivo, escolher=""):
        itens, acoes = menus_do_pacote(MIME[arquivo])
        if escolher:
            vezes = 2 if "roda-duas-vezes" in self.defeitos else 1
            self.chamadas += [[acoes[escolher], f"/home/k38/k38-tipos/{arquivo}"]] * vezes
            self.janela("org.kde.konsole")
        if "menu-a-mais" in self.defeitos and arquivo == "notas.txt":
            itens.append({"nome": "ROS 2", "itens": [{"nome": "Reproduzir"}]})
        return {"ok": True, "itens": itens, "acionado": bool(escolher)}

    def desktop_relogio(self, quando):
        if not quando.startswith("certo"):
            self.hora = int(quando[11:13])
        return {"ok": True}

    def desktop_tema(self, u):
        noite = self.hora == 20
        return {"hora": str(self.hora), "pacote": "org.gros." + ("escuro" if noite else "claro"), "cores": "GrosDark" if noite else "GrosLight",
                "icones": "breeze-dark" if noite else "breeze", "cursor": "Breeze_Light" if noite else "breeze_cursors", "papel": "GROS",
                "gtk3": {"icones": "breeze-dark" if noite else "breeze"}, "gtk4": {}, "gtk_fundo": "#0f0f10" if noite else "#f4f2ed",
                "preferencia": "prefer-dark" if noite else "prefer-light", "plasmashell": 11, "kwin_wayland": 12}

    # ---- discos.py e memoria.py
    def discos_fs(self, tipo, u):
        if tipo in ("hfs+", "xfs", "f2fs", "udf") and "sem-ferramentas" in self.defeitos:
            return {"situacao": "falta", "falta": "mkfs", "detalhe": "não há mkfs nesta VM"}
        return {"situacao": "falhou" if f"{tipo}-ruim" in self.defeitos else "passou", "detalhe": tipo}

    def discos_apfs(self, u): return self.discos_fs("hfs+", u)
    def discos_luks(self, u): return {"situacao": "passou", "detalhe": ""}
    def discos_rede(self, p, u): return {"situacao": "passou", "detalhe": ""}
    def discos_limpar(self): return {"situacao": "passou", "detalhe": "sem sobras"}

    def discos_bitlocker(self, u):
        return {"situacao": "falta", "falta": "imagem de exemplo (apt-get update: sem rede)", "detalhe": "não há imagem de exemplo"}

    def memoria_estado(self):
        return {"k20": "k20" in self.pacotes, "k23": "k23" in self.pacotes, "protetor": ["systemd-oomd"] if "k23" in self.pacotes else []}

    def memoria_preparar(self, u): return {"ok": True, "ws": "/home/k38/k38-ws", "versao": "1.5.2"}

    def memoria_vigiar(self, u, fazer, nome):
        if fazer == "ligar":
            return {"ok": True}
        return {"amostras": 9, "trocaram": ["plasmashell"] if "sessao-cai" in self.defeitos else [], "livre_min_mb": 90, "swap_max_mb": 1500}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """rodar(caso, vm_falsa, *opções) -> (código de saída, resultado.json)"""
    monkeypatch.setenv("GROS_LAB", str(tmp_path / "lab"))
    monkeypatch.syspath_prepend(str(VBOX))
    for m in ("roteiro", "desktop_comum"):
        monkeypatch.delitem(sys.modules, m, raising=False)
    import roteiro
    import desktop_comum  # noqa: F401
    vmpy = carregar("vm_de_verdade", VBOX / "vm.py")
    relogio = [1_797_000_000.0]
    monkeypatch.setattr("time.sleep", lambda s: relogio.__setitem__(0, relogio[0] + s))
    monkeypatch.setattr("time.time", lambda: relogio[0])

    def rodar(caso, falsa, *opcoes):
        for nome in ("shell", "tela", "teclas", "tecla"):
            monkeypatch.setattr(vmpy, nome, getattr(falsa, nome))
        monkeypatch.setattr(vmpy, "estado", lambda n: falsa.estado)
        # o cmd_esperar é o de verdade: imprime o que casou no log da serial, e o roteiro só segue se foi o login
        monkeypatch.setattr(vmpy.comum, "ler_log", lambda pasta: "GROS 0.1 gros ttyS0\n\ngros login: ")
        monkeypatch.setattr(vmpy, "serial", lambda a: None)
        monkeypatch.setattr(vmpy, "ligar", lambda a: setattr(falsa, "estado", "running"))

        def desligar(a):
            falsa.estado, falsa.sessao, falsa.janelas = "poweroff", None, []
            falsa.boot += 1
        monkeypatch.setattr(vmpy, "desligar", desligar)

        def vm(*args, checar=True, tempo=None):
            fora, codigo = io.StringIO(), 0
            monkeypatch.setattr(sys, "argv", ["vm.py", *args])
            with contextlib.redirect_stdout(fora), contextlib.redirect_stderr(fora):
                try:
                    vmpy.main()
                except SystemExit as e:
                    codigo = e.code if isinstance(e.code, int) else 1
                except AssertionError as e:          # a VM falsa recusou o pedido: como um comando que quebra lá dentro
                    codigo = 1
                    print(f"recusado: {e}")
            r = subprocess.CompletedProcess(args, codigo, fora.getvalue(), "")
            if checar and codigo:
                raise RuntimeError(r.stdout)
            return r
        monkeypatch.setattr(roteiro, "vm", vm)
        mod = carregar("caso_" + caso, VBOX / f"caso-{caso}.py")
        ap = mod.argumentos(mod.__doc__, getattr(mod, "BLOCOS", None) or tuple(mod.PLATAFORMAS))
        ap.add_argument("--programas", default="rviz,gazebo,rqt")
        ap.add_argument("--voltas", type=int, default=1)
        ap.add_argument("--tempo-build", type=float, default=100)
        saida = tmp_path / "saida"
        codigo = mod.executar(caso, "teste", ap.parse_args(["--vm", "gros-lab-x", "--saida", str(saida), *opcoes]), mod.corpo)
        r = json.loads((saida / "resultado.json").read_text(encoding="utf-8"))
        assert CHAVES <= set(r) and r["caso"] == caso and r["vm"] == "gros-lab-x"
        assert (codigo == 0) == r["passou"] == (r["falha"] is None)
        assert "relatorio.md" in r["evidencias"] and all((saida / e).exists() for e in r["evidencias"])
        return r
    return rodar


def situacoes(r, trecho=""):
    return {i["item"]: i["situacao"] for i in r["itens"] if trecho in i["item"]}


# ---------------------------------------------------------------- caso-desktop

def test_desktop_inteiro_passa(lab, tmp_path):
    r = lab("desktop", VMFalsa(tmp_path))
    assert r["passou"], r["falha"]
    assert set(situacoes(r).values()) == {"passou"}, situacoes(r)
    assert r["iso"].startswith("GROS 0.1.0")
    assert any(e.endswith("-janela-de-senha.png") for e in r["evidencias"])
    d = carregar("cd1", VBOX / "caso-desktop.py")
    assert len(situacoes(r, "roda uma vez")) == sum(map(len, d.MENUS.values())), "toda ação da tabela é acionada"


@pytest.mark.parametrize("bloco, defeito, item", [
    ("modo", "spectacle", "Meta+R não abre o Spectacle"),
    ("modo", "efeitos-ficam", "os efeitos do KWin somem"),
    ("modo", "sem-aviso", "o aviso 'Modo ROS ligado' aparece"),
    ("modo", "sobra", "Meta+R de novo desliga e não deixa sobra"),
    ("banco", "nao-pede-senha", "banco ocioso: pede a senha"),
    ("reinicio", "sobra-no-reinicio", "depois do reinício o modo está normal e sem sobra"),
    ("menus", "roda-duas-vezes", "notas.txt: Perguntar ao Claude sobre isto roda uma vez e abre janela"),
    ("menus", "menu-a-mais", "menu de notas.txt: itens certos"),
    ("dia-noite", "papel-nao-troca", "papel de parede claro de dia e escuro à noite"),
    ("gros-sim", "nao-volta", "fechar o Konsole volta ao login"),
])
def test_desktop_pega_cada_defeito(lab, tmp_path, bloco, defeito, item):
    r = lab("desktop", VMFalsa(tmp_path, defeitos=[defeito]), "--so", bloco)
    assert not r["passou"] and situacoes(r)[item] == "falhou"
    assert item in r["falha"] and "de quem" in r["falha"]
    assert any("falha-" in e for e in r["evidencias"]), "falha tem de vir com captura"


def test_desktop_sem_rede_o_banco_nao_se_aplica(lab, tmp_path):
    r = lab("desktop", VMFalsa(tmp_path, defeitos=["sem-rede"]), "--so", "banco,gros-sim")
    assert situacoes(r)["Modo ROS com PostgreSQL"] == "nao se aplica"
    assert situacoes(r)["GROS Sim: a janela de senha aparece e o banco para"] == "nao se aplica"
    assert r["passou"], r["falha"]


def test_so_nao_se_aplica_nunca_e_verde(lab, tmp_path):
    r = lab("desktop", VMFalsa(tmp_path, defeitos=["sem-rede"]), "--so", "banco")
    assert not r["passou"] and "nada foi provado" in r["falha"]


def test_vm_que_nao_existe_reprova_com_motivo(lab, tmp_path):
    f = VMFalsa(tmp_path)
    f.estado = "inexistente"
    r = lab("desktop", f)
    assert not r["passou"] and "não existe" in r["itens"][0]["detalhe"]


def test_bloco_que_quebra_nao_impede_o_seguinte(lab, tmp_path):
    f = VMFalsa(tmp_path)
    f.desktop_preparar_arquivos = lambda u: {"ok": False, "erro": "sem corpus", "pasta": ""}
    r = lab("desktop", f, "--so", "menus,dia-noite")
    assert situacoes(r)["menus: roteiro chegou ao fim"] == "falhou"
    assert situacoes(r)["às 20h o tema vira org.gros.escuro"] == "passou"


# ---------------------------------------------------------------- caso-janelas

def test_janelas_matriz_e_conclusao(lab, tmp_path):
    r = lab("janelas", VMFalsa(tmp_path), "--programas", "rviz")
    assert r["passou"], r["falha"]
    m = r["numeros"]["matriz"]
    assert set(m) == {"xwayland", "wayland", "x11"} and set(m["x11"]) == {"rviz/menu", "rviz/terminal", "rviz/launch", "rviz/sim"}
    assert m["wayland"]["rviz/menu"]["zoom"] is True
    texto = (tmp_path / "saida/matriz.md").read_text(encoding="utf-8")
    assert "| wayland | rviz/terminal | sim |" in texto and "rodada parcial" in texto


@pytest.mark.parametrize("defeito, plataforma, passo", [("nao-desenha", "xwayland", "desenha"), ("sem-zoom", "xwayland", "zoom"),
                                                        ("rviz2-nao-abre-xcb", "x11", "abre")])
def test_janelas_pega_defeito(lab, tmp_path, defeito, plataforma, passo):
    r = lab("janelas", VMFalsa(tmp_path, defeitos=[defeito]), "--programas", "rviz", "--so", plataforma)
    assert not r["passou"] and r["numeros"]["matriz"][plataforma]["rviz/terminal"][passo] is False


def test_wayland_nativo_ruim_e_medicao_nao_reprova(lab, tmp_path):
    r = lab("janelas", VMFalsa(tmp_path, defeitos=["rviz2-nao-abre-wayland"]), "--programas", "rviz")
    assert r["passou"] and situacoes(r)["wayland: rviz pelo menu"] == "info"


def test_conclusao_do_spike(lab):
    j = carregar("cj", VBOX / "caso-janelas.py")
    bom, ruim = ({**dict.fromkeys(j.PASSOS, True), "abre": a, "nota": ""} for a in (True, False))
    def m(x, w, z):
        return {"xwayland": {"rviz/menu": x}, "wayland": {"rviz/menu": w}, "x11": {"rviz/menu": z}}
    assert j.concluir(m(bom, ruim, bom)).startswith("Manter o XWayland") and "nativo falhou em: rviz/menu" in j.concluir(m(bom, ruim, bom))
    assert j.concluir(m(ruim, bom, bom)).startswith("Trocar o padrão para Wayland nativo")
    assert "só na sessão Plasma X11" in j.concluir(m(ruim, ruim, bom))
    assert j.concluir(m(ruim, ruim, ruim)).startswith("Nenhum caminho passou inteiro. Falhas")
    assert "A reserva X11 falhou" in j.concluir(m(bom, bom, ruim))
    assert j.concluir({"xwayland": {"rviz/menu": bom}}).startswith("Sem conclusão")


# ---------------------------------------------------------------- caso-discos

def test_discos_na_full_passa(lab, tmp_path):
    f = VMFalsa(tmp_path, full=True)
    f.discos_bitlocker = lambda u: {"situacao": "passou", "detalhe": ""}
    r = lab("discos", f)
    assert r["passou"] and r["numeros"]["edicao"] == "full" and set(situacoes(r).values()) == {"passou"}
    assert len(situacoes(r)) == 9 + 1 + 2 + 5 + 1


def test_discos_falta_na_lite_nao_se_aplica_e_na_full_reprova(lab, tmp_path):
    lite = lab("discos", VMFalsa(tmp_path, defeitos=["sem-ferramentas"]), "--so", "arquivos,apfs")
    assert lite["passou"] and situacoes(lite)["xfs: grava e relê"] == "nao se aplica"
    full = lab("discos", VMFalsa(tmp_path, defeitos=["sem-ferramentas"], full=True), "--so", "arquivos,apfs")
    assert not full["passou"] and situacoes(full)["xfs: grava e relê"] == "falhou"


def test_discos_falha_e_exemplo_que_nao_baixou(lab, tmp_path):
    r = lab("discos", VMFalsa(tmp_path, defeitos=["ntfs-ruim"], full=True), "--so", "arquivos,cifrados")
    assert situacoes(r)["ntfs: grava e relê"] == "falhou" and "gros-files" in r["falha"]
    assert situacoes(r)["BitLocker: abre com senha e lê"] == "nao se aplica"


# ---------------------------------------------------------------- caso-memoria

def test_memoria_sem_k20_e_k23_nao_se_aplica(lab, tmp_path):
    f = VMFalsa(tmp_path)
    r = lab("memoria", f)
    assert not r["passou"] and set(situacoes(r).values()) == {"nao se aplica"}
    assert "k20-colcon-e-workspace" in r["falha"] and "k23-memoria-e-sessao" in r["falha"]
    assert ["usuario-novo", "k38", "gros-teste-1"] not in f.pedidos, "sem nada para provar, nem abre a sessão"


def test_memoria_passa_e_pega_sessao_que_cai(lab, tmp_path):
    r = lab("memoria", VMFalsa(tmp_path, pacotes=["k20", "k23"]))
    assert r["passou"], r["falha"]
    assert r["numeros"]["colcon-1"]["fim"] == "0" and r["numeros"]["colcon-com-sim-1"]["livre_min_mb"] == 90
    r = lab("memoria", VMFalsa(tmp_path, pacotes=["k20", "k23"], defeitos=["sessao-cai"]))
    assert not r["passou"] and situacoes(r)["a sessão sobrevive ao programa guloso"] == "falhou"
    r = lab("memoria", VMFalsa(tmp_path, pacotes=["k23"], defeitos=["guloso-sobrevive"]))
    assert situacoes(r)["o programa que pede 8 GB é morto"] == "falhou" and situacoes(r)["colcon"] == "nao se aplica"


def test_memoria_exige_a_fraco(lab, tmp_path):
    r = lab("memoria", VMFalsa(tmp_path, pacotes=["k20", "k23"], ram=6000))
    assert not r["passou"] and "a-fraco" in r["falha"]


# ---------------------------------------------------------------- peças

def test_imagem_le_todos_os_filtros_do_png(lab, tmp_path):
    from desktop_comum import Imagem
    def linha(y):
        return bytes((x * 13 + y * 29 + (x * y) % 17) % 256 for x in range(40 * 3))
    (tmp_path / "a.png").write_bytes(png(40, 25, linha, (0, 1, 2, 3, 4)))
    im = Imagem(tmp_path / "a.png")
    assert [bytes(x) for x in im.linhas] == [linha(y) for y in range(25)]
    (tmp_path / "b.png").write_bytes(png(40, 25, lambda y: b"\x10" * 120))
    lisa = Imagem(tmp_path / "b.png")
    assert (lisa.cores(), round(lisa.luz()), lisa.mudou(lisa)) == (1, 16, 0.0) and im.mudou(lisa) > 0.5


def test_foco_da_tela_de_login_e_o_que_o_roteiro_supoe():
    """As teclas do entrar_na_tela dependem disto: foco na senha, Tab para o botão e, dele, para a caixa de sessão."""
    qml = (RAIZ / "theme/modelos/sddm/Main.qml").read_text(encoding="utf-8")
    assert "Component.onCompleted: senha.forceActiveFocus()" in qml and "KeyNavigation.tab: botao" in qml
    ids = [i for i in re.findall(r"^\s+id: (\w+)$", qml, re.M) if i in ("usuario", "senha", "botao", "sessao")]
    assert ids == ["usuario", "senha", "botao", "sessao"]


def test_nomes_que_os_roteiros_usam_existem_no_produto(lab):
    j = carregar("cj2", VBOX / "caso-janelas.py")
    for jeitos in j.JEITOS.values():
        assert (RAIZ / f"packages/gros-desktop/raiz/usr/share/applications/{jeitos['menu'][4:]}.desktop").exists()
    gerador = (RAIZ / "theme/gerar.py").read_text(encoding="utf-8")
    textos = "".join((VBOX / f"caso-{c}.py").read_text(encoding="utf-8") for c in ("janelas", "memoria"))
    for perfil in set(re.findall(r"GROS[\w-]*\.profile", textos)):
        assert f'"konsole/{perfil}"' in gerador, perfil
    d = carregar("cd2", VBOX / "caso-desktop.py")
    lnf = (RAIZ / "theme/identidade.py").read_text(encoding="utf-8")
    assert all(f"'{v}'" in lnf for t in (d.DIA, d.NOITE) for k, v in t.items() if k != "pacote")
    corpus = (RAIZ / "mime/corpus.py").read_text(encoding="utf-8")
    assert all(f'"ros/{a}", "{MIME[a]}"' in corpus for a in d.MENUS if a not in ("pasta-comum", "notas.txt"))


def test_lista_de_pacotes_do_colcon_e_uma_so():
    alvo = "nav2_costmap_2d nav2_controller nav2_planner nav2_mppi_controller"
    assert f'PACOTES = "{alvo}"' in (VBOX / "caso-memoria.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- o que roda dentro da VM (só no Linux)

@pytest.fixture(scope="module")
def dentro():
    pytest.importorskip("pwd")
    sys.path.insert(0, str(VBOX / "na-vm"))
    try:
        yield {n: carregar(f"navm_{n}", VBOX / "na-vm" / f"{n}.py") for n in ("desktop", "discos", "memoria")}
    finally:
        sys.path.remove(str(VBOX / "na-vm"))


def test_na_vm_estado_do_sddm(dentro):
    troca = dentro["desktop"].trocar_no_ini
    antes = "[Last]\nSession=/usr/share/wayland-sessions/plasma.desktop\nUser=teste\n"
    assert troca(antes, "Last", "User", "k38") == antes.replace("teste", "k38")
    assert troca("", "Last", "User", "k38") == "[Last]\nUser=k38\n"
    assert troca("[Last]\nSession=x\n[Outra]\nUser=z\n", "Last", "User", "k38") == "[Last]\nSession=x\nUser=k38\n[Outra]\nUser=z\n"


def test_na_vm_ordem_das_sessoes(dentro, tmp_path):
    for p in ("wayland-sessions/plasma", "wayland-sessions/gros-sim", "wayland-sessions/oculta", "wayland-sessions/sem-programa",
              "xsessions/plasmax11"):
        f = tmp_path / "usr/share" / f"{p}.desktop"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("[Desktop Entry]\nName=x\n" + {"oculta": "Hidden=true\n", "sem-programa": "TryExec=/nao/existe\n"}.get(f.stem, ""))
    ordem = dentro["desktop"].sessoes_do_sddm
    assert ordem(str(tmp_path), dri=True) == ["gros-sim.desktop", "plasma.desktop", "plasmax11.desktop"]
    assert ordem(str(tmp_path), dri=False) == ["plasmax11.desktop"]


def test_na_vm_le_avisos_do_dbus_monitor(dentro):
    texto = ('signal time=1.0 sender=org.freedesktop.DBus -> destination=:1.2 serial=2 path=/; interface=x; member=NameAcquired\n   string ":1.2"\n'
             'method call time=1.1 sender=:1.5 -> destination=:1.9 serial=7 path=/org/freedesktop/Notifications; '
             'interface=org.freedesktop.Notifications; member=Notify\n   string "GROS"\n   uint32 0\n   string "applications-engineering"\n'
             '   string "Modo ROS ligado"\n   string "3 ajuste(s) feitos.\nMeta+R desfaz."\n   array [\n   ]\n   array [\n      dict entry(\n'
             '         string "urgency"\n         variant             byte 1\n      )\n   ]\n   int32 -1\n')
    assert dentro["desktop"].ler_avisos(texto) == [["GROS", "Modo ROS ligado", "3 ajuste(s) feitos.\nMeta+R desfaz."]]


def test_na_vm_resumo_do_vigia(dentro):
    def x(t, plasma, livre, kwin=9):
        return {"t": t, "pids": {"plasmashell": plasma, "kwin_wayland": kwin, "Xwayland": 0, "sddm": 3}, "livre_mb": livre, "swap_mb": 5}
    resumir = dentro["memoria"].resumir
    bom = resumir([x(0, 7, 900), x(2, 7, 40), x(9, 7, 800)])
    assert (bom["trocaram"], bom["livre_min_mb"], bom["maior_buraco_s"]) == ([], 40, 7)
    assert resumir([x(0, 7, 900), x(2, 0, 40), x(4, 7, 40)])["trocaram"] == ["plasmashell"]
    assert resumir([x(0, 0, 900)])["trocaram"] == ["plasmashell"], "sem sessão no começo não é prova"
    assert resumir([])["trocaram"]


def test_na_vm_discos_so_mexe_em_arquivo(dentro):
    d = dentro["discos"]
    assert d.TRAB.startswith("/var/tmp/k38/") and set(d.FS) == {"ntfs", "exfat", "fat", "hfs+", "ext4", "btrfs", "xfs", "f2fs", "udf"}
    for _, cmd, _ in d.FS.values():
        assert not any("/dev/" in x for x in cmd)


def test_na_vm_matar_nao_pega_o_plasma(dentro):
    alvo = dentro["desktop"].MATAR
    for linha in ("/usr/bin/plasmashell --no-respawn", "/usr/bin/kwin_wayland --xwayland", "/usr/lib/x86_64-linux-gnu/libexec/ksmserver"):
        assert not any(re.search(r, linha) for r in alvo.values()), linha
    for linha in ("/opt/ros/lyrical/lib/rviz2/rviz2", "gz sim server", "ruby /opt/ros/lyrical/opt/gz_tools_vendor/bin/gz sim empty.sdf",
                  "/usr/bin/python3 /opt/ros/lyrical/bin/ros2 launch x", "/usr/bin/python3 /usr/bin/gros sim tb3 --gui"):
        assert re.search(alvo["ros"], linha), linha
