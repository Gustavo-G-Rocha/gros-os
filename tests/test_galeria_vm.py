"""Galeria tirada em VM (lab/vbox/galeria.py) e o comparador de telas (theme/comparar.py). ADR 0042.

A VM é falsa: responde aos comandos que o roteiro manda pela serial e desenha telas simples. O que só a VM de verdade
prova (KWin, SDDM, programas) está em tests/galeria-kwin.sh e no roteiro rodando no laboratório.
"""
import importlib.util
import json
import random
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
import types
import zlib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
for _d in (RAIZ / "theme", RAIZ / "tests", RAIZ / "lab" / "vbox"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

import _png  # noqa: E402
import comparar  # noqa: E402
import imagem  # noqa: E402
import roteiro  # noqa: E402

# lab/vbox/galeria.py e theme/galeria.py têm o mesmo nome: este entra por caminho, para não trocar um pelo outro
_spec = importlib.util.spec_from_file_location("galeria_em_vm", RAIZ / "lab" / "vbox" / "galeria.py")
galeria = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(galeria)

FUNDO, AMBAR, AZUL = b"\x0f\x0f\x10", b"\xfd\xb9\x13", b"\x6f\xa8\xdc"


def tela(w=200, h=100, fundo=FUNDO, *blocos) -> imagem.Imagem:
    """Tela chapada com blocos (x, y, largura, altura, cor)."""
    rgb = bytearray(fundo * (w * h))
    for x, y, lw, lh, cor in blocos:
        for yy in range(y, y + lh):
            rgb[(yy * w + x) * 3:(yy * w + x + lw) * 3] = cor * lw
    return imagem.Imagem(w, h, bytes(rgb))


def png_com_filtro(img: imagem.Imagem, filtro: int, alfa: bool) -> bytes:
    """O mesmo desenho, com um filtro de linha escolhido (o VirtualBox usa os cinco)."""
    bpp = 4 if alfa else 3
    cru = b"".join(img.rgb[i:i + 3] + b"\xff" * alfa for i in range(0, len(img.rgb), 3))
    passo, ant, out = img.w * bpp, bytes(img.w * bpp), bytearray()
    for y in range(img.h):
        lin = cru[y * passo:(y + 1) * passo]
        out.append(filtro)
        for x, v in enumerate(lin):
            a, b, c = (lin[x - bpp] if x >= bpp else 0), ant[x], (ant[x - bpp] if x >= bpp else 0)
            p = a + b - c
            paeth = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            out.append((v - [0, a, b, (a + b) // 2, paeth][filtro]) & 255)
        ant = lin

    def bloco(n, d):
        return struct.pack(">I", len(d)) + n + d + struct.pack(">I", zlib.crc32(n + d))
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", img.w, img.h, 8, 6 if alfa else 2, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(bytes(out))) + bloco(b"IEND", b""))


def ruido(w, h, semente=1) -> imagem.Imagem:
    return imagem.Imagem(w, h, random.Random(semente).randbytes(w * h * 3))


# ---------------------------------------------------------------- PNG

@pytest.mark.parametrize("alfa", [False, True])
@pytest.mark.parametrize("filtro", range(5))
def test_leitor_entende_todo_filtro(tmp_path, filtro, alfa):
    img, arq = ruido(23, 11), tmp_path / "a.png"
    arq.write_bytes(png_com_filtro(img, filtro, alfa))
    assert imagem.ler(arq) == img
    assert b"".join(bytes(p[:3]) for p in _png.pixels(arq)) == img.rgb      # o outro leitor do repositório concorda


def test_caber_copia_sem_perda_ou_arredonda_com_erro_conhecido(tmp_path):
    pequena, grande, saida = tmp_path / "p.png", tmp_path / "g.png", tmp_path / "s.png"
    imagem.escrever(pequena, tela())
    imagem.caber(pequena, saida)
    assert saida.read_bytes() == pequena.read_bytes()
    img = ruido(100, 100)
    imagem.escrever(grande, img)
    assert imagem.caber(grande, saida, limite=25000) == saida.stat().st_size < 25000 < grande.stat().st_size
    lida = imagem.ler(saida)
    assert 0 < max(abs(a - b) for a, b in zip(img.rgb, lida.rgb)) <= lida.erro
    assert _png.dimensoes(saida) == (100, 100)
    assert comparar.comparar_imagens(img, lida).pixels == 0                 # encolher não pode virar "mudou"
    with pytest.raises(ValueError, match="continua com"):
        imagem.caber(grande, saida, limite=100)


def test_png_cortado_da_erro_claro(tmp_path):
    arq = tmp_path / "a.png"
    imagem.escrever(arq, ruido(50, 50))
    arq.write_bytes(arq.read_bytes()[:3000])
    with pytest.raises(ValueError, match="a.png"):
        imagem.ler(arq)


# ---------------------------------------------------------------- comparador

def pasta(tmp_path, nome, imagens, mascaras=(), estados=None) -> Path:
    d = tmp_path / nome
    d.mkdir()
    telas = [{"arquivo": n, "estado": "ok", "mascaras": list(mascaras)} for n in imagens]
    for n, img in imagens.items():
        imagem.escrever(d / n, img)
    telas += [{"arquivo": n, "estado": e, "motivo": m, "mascaras": []} for n, (e, m) in (estados or {}).items()]
    (d / "telas.json").write_text(json.dumps({"telas": telas}), encoding="utf-8")
    return d


def rodar_comparador(*args):
    return subprocess.run([sys.executable, str(RAIZ / "theme" / "comparar.py"), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


BOTAO = (80, 40, 40, 16)
HORA_A, HORA_B = (170, 85, 20, 10, AMBAR), (175, 85, 10, 10, AZUL)


def test_iguais_passam(tmp_path):
    imagens = {"a.png": tela(200, 100, FUNDO, (*BOTAO, AMBAR))}
    r = rodar_comparador(pasta(tmp_path, "base", imagens), pasta(tmp_path, "nova", imagens))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (tmp_path / "nova" / "diferencas").exists()


def test_relogio_diferente_passa_pela_mascara_e_so_por_ela(tmp_path):
    base = pasta(tmp_path, "base", {"a.png": tela(200, 100, FUNDO, HORA_A)}, [[-40, -20, 40, 20]])
    nova = pasta(tmp_path, "nova", {"a.png": tela(200, 100, FUNDO, HORA_B)})
    assert rodar_comparador(base, nova).returncode == 0
    (base / "telas.json").unlink()
    assert rodar_comparador(base, nova).returncode == 1


def test_botao_de_outra_cor_reprova_com_a_imagem_da_diferenca(tmp_path):
    base = pasta(tmp_path, "base", {"a.png": tela(200, 100, FUNDO, (*BOTAO, AMBAR)), "b.png": tela()}, [[-40, -20, 40, 20]])
    nova = pasta(tmp_path, "nova", {"a.png": tela(200, 100, FUNDO, (*BOTAO, AZUL)), "b.png": tela()})
    r = rodar_comparador(base, nova, "--saida", tmp_path / "dif")
    assert r.returncode == 1
    assert re.search(r"^mudou +a\.png +640 pixels .*\(80, 40\) e \(120, 56\)", r.stdout, re.M), r.stdout
    assert re.search(r"^igual +b\.png", r.stdout, re.M)
    assert [p.name for p in (tmp_path / "dif").iterdir()] == ["a.png"]
    px = _png.pixels(tmp_path / "dif" / "a.png")
    assert px[45 * 200 + 100][:3] == (255, 0, 255)           # dentro do botão
    assert px[36 * 200 + 76][:3] == (255, 0, 255)            # canto da caixa em volta
    assert px[10 * 200 + 10][:3] == (6, 6, 6)                # o resto, escurecido
    assert px[95 * 200 + 190][:3] == (0x60, 0x60, 0x60)      # a máscara aparece


def test_cursor_de_texto_nao_reprova_e_icone_pequeno_reprova(tmp_path):
    a = tela()
    assert comparar.comparar_imagens(a, tela(200, 100, FUNDO, (10, 10, 2, 19, AMBAR))).pixels <= comparar.AREA
    assert comparar.comparar_imagens(a, tela(200, 100, FUNDO, (10, 10, 16, 16, AMBAR))).pixels > comparar.AREA


def test_token_pouco_mudado_ainda_aparece():
    assert comparar.comparar_imagens(tela(), tela(fundo=b"\x12\x12\x13")).pixels == 200 * 100


def test_tela_que_some_que_nasce_e_que_nao_se_aplica(tmp_path):
    base = pasta(tmp_path, "base", {"some.png": tela(), "full.png": tela()})
    nova = pasta(tmp_path, "nova", {"nasce.png": tela()}, estados={"full.png": ("nao_se_aplica", "só na Full")})
    linhas = {r["arquivo"]: r["estado"] for r in comparar.comparar_pastas(base, nova, tmp_path / "dif")}
    assert linhas == {"some.png": "falta", "full.png": "nao_se_aplica", "nasce.png": "nova"}
    assert rodar_comparador(base, nova).returncode == 1


def test_tamanho_diferente_reprova(tmp_path):
    base = pasta(tmp_path, "base", {"a.png": tela(200, 100)})
    nova = pasta(tmp_path, "nova", {"a.png": tela(100, 100)})
    r = rodar_comparador(base, nova)
    assert r.returncode == 1 and "era 200x100, agora é 100x100" in r.stdout


def test_sem_base_nao_compara_nem_cria_uma(tmp_path):
    nova = pasta(tmp_path, "nova", {"a.png": tela()})
    r = rodar_comparador(tmp_path / "aprovada", nova)
    assert r.returncode == 2 and "ok do Gustavo" in r.stderr
    assert not (tmp_path / "aprovada").exists()


# ---------------------------------------------------------------- o roteiro contra uma VM falsa

class VMFalsa:
    """Guarda o que está na tela e responde aos comandos do roteiro. `ajustes` estraga uma coisa de cada vez."""

    def __init__(self, tmp: Path, **ajustes):
        self.tmp, self.aj = tmp, ajustes
        self.ligadas, self.chamadas, self.comandos = {"inst"}, [], []
        self.tema, self.onde, self.aberto, self.b64, self.fotos = "escuro", "mesa", "", "", 0
        self.logada = "inst"

    # ---- vm.py
    def __call__(self, *args, checar=True, tempo=None):
        cmd, nome, *resto = args
        self.chamadas.append(args)
        cod, saida = 0, ""
        if cmd == "estado":
            saida = "running" if nome in self.ligadas else "poweroff"
        elif cmd in ("ligar", "desligar", "destruir"):
            (self.ligadas.add if cmd == "ligar" else self.ligadas.discard)(nome)
            if cmd == "ligar":
                assert len(self.ligadas) == 1, f"duas VMs ligadas: {self.ligadas}"
                self.logada, self.onde, self.aberto = nome, "mesa" if nome.endswith("-vivo") else "login", ""
        elif cmd == "esperar":                                      # o de verdade imprime o que casou na serial
            m = re.search(resto[0], "GNU GRUB\nLinux version 7.0\ngros login: ", re.M)
            cod, saida = (0, m.group(0) + "\n") if m else (1, "")
        elif cmd in ("teclas", "tecla"):
            self.teclado(resto)
        elif cmd == "tela":
            self.fotografar(Path(resto[0]))
        elif cmd == "shell":
            assert nome in self.ligadas
            self.comandos.append(resto[0])
            cod, saida = self.shell(resto[0])
        r = subprocess.CompletedProcess(args, cod, saida, "")
        if checar and cod:
            raise RuntimeError(saida)
        return r

    def teclado(self, resto):
        if "enter" in resto and self.onde == "login":
            self.onde = "mesa"
        elif "meta" in resto and not self.aj.get("lancador_nao_abre"):
            self.aberto = "lancador"
        elif "esc" in resto:
            self.aberto = ""

    def shell(self, c):
        aj = self.aj
        if ".b64" in c and "printf %s" in c:
            self.b64 += shlex.split(c)[2]
        elif c.startswith("python3 -c") and "b64decode" in c:       # o descompactador roda de verdade
            _, _, codigo, _, soma = shlex.split(c)
            (self.tmp / "convidado.b64").write_text(self.b64)
            self.b64 = ""
            r = subprocess.run([sys.executable, "-c", codigo, str(self.tmp / "convidado"), soma], capture_output=True, text=True)
            return r.returncode, r.stderr
        elif "gros-full" in c:
            return (0 if aj.get("full") else 1), ""
        elif c.startswith("dpkg -s"):
            return (0 if aj.get("tem_apps") else 1), ""
        elif "Shutdown.logout" in c:
            self.onde = "login"
        elif "restart sddm" in c:
            self.onde, self.tema = "login", re.search(r"variante=(\w+)", c)[1]
        elif "gros theme" in c:
            self.tema = {"dark": "escuro", "light": "claro"}[re.search(r"gros theme (\w+)", c)[1]]
        elif "plasmashell" in c and "pgrep" in c and "convidado" not in c and "systemd-run" not in c and "kstart" not in c \
                and "SESSION" not in c:
            return (0 if (self.onde == "mesa") != c.startswith("!") else 1), ""
        elif "systemd-run" in c:
            self.aberto = c.split(" -- ", 1)[1]
        elif "gros-instalar" in c:
            assert self.logada.endswith("-vivo"), "instalador aberto no sistema instalado"
            self.aberto = "calamares"
        elif "convidado.py janela" in c:
            if not self.aberto or (aj.get("sem_janela") and aj["sem_janela"] in self.aberto):
                return 1, "não apareceu janela"
            return 0, json.dumps({"achou": True, "em": [30, 15, 580, 345]})
        elif "convidado.py popup" in c:
            self.aberto = "widget"
        elif "loginctl lock-sessions" in c:
            self.aberto = "bloqueio"
        elif "unlock-sessions" in c or "pkill -x calamares" in c or f"stop {galeria.UNIDADE}" in c:
            self.aberto = ""
        elif "decisao.json" in c:
            return 0, aj.get("decisao", "")
        elif "kscreenlocker_greet" in c or "pgrep -x calamares" in c:
            na_tela = self.aberto in ("bloqueio", "calamares")
            return (0 if na_tela != c.startswith("!") else 1), ""
        return 0, ""

    def fotografar(self, arq):
        self.fotos += 1
        w, h = self.aj.get("resolucao", galeria.RESOLUCAO)
        fundo = {"escuro": FUNDO, "claro": b"\xfa\xf9\xf5"}[self.tema]
        blocos = [(w - 100, h - 40, 20 + self.fotos % 40, 10, AZUL)]              # o relógio anda a cada foto
        if self.onde == "login":
            blocos = [(250, 190, 140, 20, AMBAR)]
        elif self.aberto:
            blocos.append((30, 15, 580, 345, b"\x80\x80\x80"))
            if not (self.aj.get("em_branco") and self.aj["em_branco"] in self.aberto):
                blocos += [(50 + 20 * i, 150, 18, 40, bytes([10 * i, zlib.crc32(self.aberto.encode()) % 200, 90])) for i in range(20)]
                blocos.append((300, 200, 100, 20, self.aj.get("primaria", AMBAR)))
            if self.aj.get("inquieta") and self.aj["inquieta"] in self.aberto:
                blocos.append((100, 230, 100 + self.fotos % 50, 100, AZUL))
        imagem.escrever(arq, tela(w, h, fundo, *blocos))


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """Devolve rodar(**ajustes, args=[...]) -> (código, resultado.json, saída, vm falsa)."""
    monkeypatch.setattr(roteiro, "LAB", tmp_path / "lab")
    monkeypatch.setattr(galeria, "APROVADAS", tmp_path / "aprovadas")
    monkeypatch.setattr(galeria, "RESOLUCAO", (640, 400))                   # um quarto da tela: o teste fica leve
    (tmp_path / "lab" / "iso").mkdir(parents=True)
    for ed in ("lite", "full"):
        (tmp_path / "lab" / "iso" / f"gros-{ed}-0.1.0-amd64.iso").write_bytes(b"")
    pulo, relogio = [0.0], time.time
    monkeypatch.setattr(time, "sleep", lambda s: pulo.__setitem__(0, pulo[0] + s))
    monkeypatch.setattr(time, "time", lambda: relogio() + pulo[0])

    def rodar(args=(), **ajustes):
        vm = VMFalsa(tmp_path, **ajustes)
        monkeypatch.setattr(roteiro, "vm", vm)
        saida = tmp_path / "saida"
        cod = galeria.main(["--vm", "inst", "--saida", str(saida), *args])
        return cod, json.loads((saida / "resultado.json").read_text(encoding="utf-8")), saida, vm
    return rodar


def test_galeria_completa_na_lite(lab, tmp_path):
    cod, res, saida, vm = lab()
    assert cod == 0, res["falha"]
    assert set(res) == {"caso", "passou", "inicio", "fim", "vm", "iso", "numeros", "evidencias", "falha"}
    assert res["passou"] is True and res["falha"] is None and res["vm"] == "inst"
    assert res["iso"] == "gros-lite-0.1.0-amd64.iso"
    fora = {f"{t}-{m}.png" for t in ("vscode", "libreoffice") for m in ("escuro", "claro")}
    esperadas = {f"{t.id}-{m}.png" for t in galeria.TELAS for m in ("escuro", "claro")} - fora
    pngs = {p.name for p in saida.glob("*.png")}
    assert pngs == esperadas and len(pngs) == 40
    assert all(p.stat().st_size < 300 * 1024 for p in saida.glob("*.png"))
    assert res["numeros"] == {"telas": 44, "sairam": 40, "nao_se_aplica": 4, "falharam": 0, "comparadas": 0, "mudaram": 0}
    leia = (saida / "LEIA-ME.md").read_text(encoding="utf-8")
    assert "**aprovado** ou **muda X**" in leia and "| Imagem | O quê | Tipo | O que olhar |" in leia
    assert all(f"| [`{n}`]({n}) |" in leia and f"]({n})\n" in leia for n in pngs)
    assert leia.count("vscode: code só vem na edição Full") == 2
    assert all(Path(e).exists() for e in res["evidencias"])
    # cada tema é o tema, e a VM instalada continua existindo
    escuro, claro = (imagem.ler(saida / f"area-de-trabalho-{m}.png").rgb[:3] for m in ("escuro", "claro"))
    assert (escuro, claro) == (FUNDO, b"\xfa\xf9\xf5")
    assert ("destruir", "inst") not in vm.chamadas and vm.chamadas[-1] == ("destruir", "inst-vivo")
    # os arquivos de exemplo chegam inteiros pela serial
    d = tmp_path / "convidado"
    assert (d / "convidado.py").read_text(encoding="utf-8") == (RAIZ / "lab/vbox/galeria_convidado.py").read_text(encoding="utf-8")
    assert json.loads((d / "pedido.json").read_text(encoding="utf-8"))["hook_event_name"] == "PermissionRequest"
    assert max(map(len, vm.comandos)) < 4000                                # linha que o terminal da serial aguenta


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="precisa do bash")
def test_comandos_mandados_sao_bash_valido(lab):
    _, _, _, vm = lab(full=True)
    for c in set(vm.comandos):
        r = subprocess.run(["bash", "-n", "-c", c], capture_output=True, text=True)
        assert r.returncode == 0, f"{c}\n{r.stderr}"


def test_relogio_timers_e_login_voltam_no_fim(lab):
    _, _, _, vm = lab(["--telas", "kate"], sem_janela="kate")
    juntos = "\n".join(vm.comandos)
    assert "timedatectl set-ntp false" in juntos and "date -s" in juntos
    fim = next(c for c in reversed(vm.comandos) if "set-ntp true" in c)
    assert "theme.conf.user" in fim and "timers.target" in fim


def test_na_full_programa_que_falta_reprova(lab):
    cod, res, saida, _ = lab(["--telas", "vscode", "--temas", "escuro"], full=True, sem_janela="code")
    assert cod == 1 and "vscode-escuro.png" in res["falha"] and res["iso"].startswith("gros-full")


def test_uma_tela_que_nao_abre_nao_para_as_outras_e_nao_deixa_foto_velha(lab, tmp_path):
    (tmp_path / "saida").mkdir()
    imagem.escrever(tmp_path / "saida" / "kate-escuro.png", tela())
    cod, res, saida, _ = lab(["--telas", "dolphin,kate,gtk3", "--temas", "escuro"], sem_janela="kate")
    assert cod == 1 and res["passou"] is False and "kate-escuro.png" in res["falha"]
    assert {p.name for p in saida.glob("*.png")} == {"dolphin-escuro.png", "gtk3-escuro.png"}
    assert "- kate: não apareceu janela" in (saida / "LEIA-ME.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("ajuste, telas, motivo", [
    ({"em_branco": "kate"}, "kate", "não desenhou"),
    ({"lancador_nao_abre": True}, "lancador", "área de trabalho vazia"),
    ({"inquieta": "kate"}, "kate", "não parou de mudar"),
    ({"decisao": '{"behavior": "allow"}'}, "aprovacao", "sem ninguém clicar"),
])
def test_foto_que_nao_e_da_tela_pedida_reprova(lab, ajuste, telas, motivo):
    cod, res, saida, _ = lab(["--telas", telas, "--temas", "escuro"], **ajuste)
    assert cod == 1
    assert motivo in json.loads((saida / "telas.json").read_text(encoding="utf-8"))["telas"][0]["motivo"]
    assert not list(saida.glob("*.png"))


def test_resolucao_errada_reprova(lab):
    cod, res, saida, _ = lab(["--telas", "kate", "--temas", "escuro"], resolucao=(1024, 768))
    assert cod == 1 and "1024x768" in res["falha"] and not list(saida.glob("*.png"))


def test_sem_iso_o_resto_sai_e_o_instalador_reprova(lab, tmp_path):
    (tmp_path / "lab" / "iso" / "gros-lite-0.1.0-amd64.iso").unlink()
    (tmp_path / "saida").mkdir()
    imagem.escrever(tmp_path / "saida" / "instalador-claro.png", tela())    # de outra rodada
    cod, res, saida, vm = lab(["--telas", "kate,instalador", "--temas", "claro"])
    assert cod == 1 and "sem ISO" in res["falha"] and "instalador-claro.png" in res["falha"]
    assert [p.name for p in saida.glob("*.png")] == ["kate-claro.png"] and not any(c[0] == "criar" for c in vm.chamadas)


def test_compara_com_a_aprovada_mais_nova_e_acusa_so_o_que_mudou(lab, tmp_path, capsys):
    pedir = ["--telas", "login,kate", "--temas", "escuro"]
    assert lab([*pedir, "--comparar"])[0] == 0                              # sem aprovação ainda: nada a comparar
    assert "sem galeria aprovada" in capsys.readouterr().out
    assert not (tmp_path / "aprovadas").exists()                            # e ela não nasce sozinha
    shutil.copytree(tmp_path / "saida", tmp_path / "aprovadas" / "lite-2027-02-01")
    pasta_velha = tmp_path / "aprovadas" / "lite-2026-12-31"
    pasta_velha.mkdir()
    imagem.escrever(pasta_velha / "login-escuro.png", tela())
    cod, res, _, _ = lab([*pedir, "--comparar"])
    assert cod == 0 and (res["numeros"]["comparadas"], res["numeros"]["mudaram"]) == (2, 0)
    cod, res, saida, _ = lab([*pedir, "--comparar"], primaria=b"\xfd\xa9\x13")
    assert cod == 1 and "kate-escuro.png" in res["falha"] and "login-escuro.png" not in res["falha"]
    assert str(saida / "diferencas" / "kate-escuro.png") in res["evidencias"]
    assert lab(pedir, primaria=b"\xfd\xa9\x13")[0] == 0                     # sem --comparar, só avisa


def test_nao_escreve_na_pasta_das_aprovadas(monkeypatch, tmp_path):
    monkeypatch.setattr(galeria, "APROVADAS", tmp_path / "aprovadas")
    with pytest.raises(SystemExit):
        galeria.main(["--vm", "inst", "--saida", str(tmp_path / "aprovadas" / "lite-2027-01-01")])
    assert not (tmp_path / "aprovadas").exists()


def test_telas_apontam_para_o_que_o_gros_tem():
    gerar = (RAIZ / "theme" / "gerar.py").read_text(encoding="utf-8")
    ids = [t.id for t in galeria.TELAS]
    assert len(set(ids)) == len(ids)
    perfis = [m for t in galeria.TELAS for m in re.findall(r"--profile '([^']+)'", t.abrir) if t.id.startswith("konsole")]
    assert len(perfis) == 4 and all(f'perfil_konsole("{p}"' in gerar for p in perfis)
    desktop = RAIZ / "packages/gros-desktop/raiz"
    for t in galeria.TELAS:
        if t.como == "janela":
            re.compile(t.janela)
            assert t.abrir and t.janela, t.id
        for wrapper in re.findall(r"/usr/lib/gros/ros/bin/\w+", t.abrir):
            assert (desktop / wrapper.lstrip("/")).exists(), wrapper
    assert (RAIZ / "agent/hooks/aprovacao-na-tela").exists()
    assert (RAIZ / "packages/gros-agent/raiz/usr/share/plasma/plasmoids/org.gros.agente").is_dir()


# ---------------------------------------------------------------- a metade que roda dentro da VM

@pytest.fixture
def convidado(monkeypatch):
    """O galeria_convidado.py com o D-Bus trocado por nada: o teste diz o que o KWin responde a cada pergunta."""
    mods = {n: types.ModuleType(n) for n in ("dbus", "dbus.service", "dbus.mainloop", "dbus.mainloop.glib", "gi", "gi.repository")}
    mods["dbus"].service, mods["dbus"].mainloop = mods["dbus.service"], mods["dbus.mainloop"]
    mods["dbus.mainloop"].glib = mods["dbus.mainloop.glib"]
    mods["dbus.service"].Object = type("Object", (), {"__init__": lambda self, *a: None})
    mods["dbus.service"].method = lambda *a, **k: lambda f: f
    mods["gi.repository"].GLib = types.SimpleNamespace(MainLoop=lambda: None)
    for n, m in mods.items():
        monkeypatch.setitem(sys.modules, n, m)
    spec = importlib.util.spec_from_file_location("galeria_convidado", RAIZ / "lab" / "vbox" / "galeria_convidado.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    relogio = [0.0]
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(
        monotonic=lambda: relogio[0], time_ns=lambda: 0, sleep=lambda s: relogio.__setitem__(0, relogio[0] + s)))
    return mod


def test_convidado_espera_a_janela_parar_no_lugar(convidado, monkeypatch, capsys):
    """No KWin de verdade o Konsole ainda estava em 184,152 (911x496) logo depois do pedido: no Wayland quem muda o
    tamanho é o programa."""
    lugares = iter([None, [184, 152, 911, 496], [60, 30, 1160, 690], [60, 30, 1160, 690]])

    def kwin(bus, volta, roteiro):
        em = next(lugares)
        return {"achou": em is not None, "outras": [], "em": em}
    monkeypatch.setattr(convidado, "perguntar_ao_kwin", kwin)
    pedido = types.SimpleNamespace(expressao="konsole", em="60,30,1160,690", tempo=30)
    assert convidado.janela(None, pedido) == 0
    assert json.loads(capsys.readouterr().out)["em"] == [60, 30, 1160, 690]


@pytest.mark.parametrize("no_painel, baloes, codigo, texto", [
    ("17", [{"classe": "org.kde.plasmashell", "em": [800, 300, 400, 400]}], 0, "plasmashell"),
    ("17", [], 1, "não abriu"),
    ("", [], 1, "não está no painel"),
])
def test_convidado_so_diz_que_o_widget_abriu_se_o_balao_existe(convidado, monkeypatch, capsys, no_painel, baloes, codigo, texto):
    atalhos = []
    monkeypatch.setattr(convidado, "servico", lambda *a: types.SimpleNamespace(
        evaluateScript=lambda js: no_painel + "\n", invokeShortcut=atalhos.append))
    monkeypatch.setattr(convidado, "perguntar_ao_kwin", lambda *a: baloes)
    assert convidado.popup(None, types.SimpleNamespace(widget="org.gros.agente")) == codigo
    assert texto in capsys.readouterr().out
    assert atalhos == (["activate widget 17"] if no_painel else [])
