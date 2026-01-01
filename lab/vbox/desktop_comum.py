"""Base dos roteiros caso-desktop.py, caso-janelas.py, caso-discos.py e caso-memoria.py.

Cada caso roda numa VM gros-lab-* JÁ INSTALADA (instalar-iso.py --manter), sem ninguém na tela:

    python lab/vbox/caso-X.py --vm NOME --saida PASTA [--iso ARQ] [--so item1,item2] [--manter]

e grava PASTA/resultado.json (o contrato que o lab/noite.py lê), relatorio.md e as capturas. Sai 0 só se passou.
Item cujo pacote ainda não entrou sai "nao se aplica", com o nome do pacote; um caso em que nada foi provado reprova.

Por dentro: o shell da serial é do usuário da instalação (roteiro.py); o que se vê na tela é de um usuário NOVO, criado
a cada rodada (USUARIO_TELA), que entra pelo SDDM. Assim derrubar a sessão gráfica não derruba a serial, e todo teste é de
primeiro login. O que precisa olhar por dentro da sessão está em lab/vbox/na-vm/, levado pela serial.

Tempos e teclas que dependem da tela estão em AJUSTES: se um roteiro errar o passo na VM, é ali que se mexe.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import gzip
import hashlib
import importlib.util
import json
import re
import shlex
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import roteiro
from roteiro import Parou, Roteiro

_spec = importlib.util.spec_from_file_location("instalar_iso", Path(__file__).with_name("instalar-iso.py"))
_instalar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_instalar)
USUARIO, SENHA = _instalar.USUARIO, _instalar.SENHA      # só existem dentro das VMs de teste
USUARIO_TELA = "k38"

NA_VM = Path(__file__).with_name("na-vm")
PASTA_VM = "/var/tmp/k38"

AJUSTES = {
    # tela de login (theme/modelos/sddm/Main.qml): o foco nasce na senha; Tab leva ao botão e à caixa de sessão
    "teclas_ate_a_sessao": ("tab", "tab"),
    "teclas_volta_a_senha": ("shift+tab", "shift+tab"),
    "login_desenhar_s": 10,
    "plasma_subir_s": 300,
    "plasma_assentar_s": 45,       # painel, papel de parede e autostart do primeiro login
    "senha_polkit_s": 60,          # quanto esperar a janela de senha aparecer
    "linha_serial": 900,           # caracteres por comando ao levar arquivo
}

PASSOU, FALHOU, NAO_SE_APLICA, INFO = "passou", "falhou", "nao se aplica", "info"


class Caso(Roteiro):
    def __init__(self, caso: str, titulo: str, a: argparse.Namespace):
        nome = a.vm.removeprefix("gros-lab-")
        super().__init__(titulo, nome)
        with contextlib.suppress(OSError):
            self.pasta.rmdir()                    # a pasta datada do Roteiro não é usada: quem manda é --saida
        self.pasta = Path(a.saida).resolve()
        self.pasta.mkdir(parents=True, exist_ok=True)
        (self.pasta / "resultado.json").unlink(missing_ok=True)      # nunca deixar um verde velho para trás
        self.caso, self.a = caso, a
        self.inicio = agora()
        self.iso = a.iso or ""
        self.itens: list[dict] = []
        self.numeros: dict = {}
        self.liguei = False
        self.tela = (1280, 800)
        self.so = {x.strip() for x in (a.so or "").split(",") if x.strip()}

    # ---- itens e resultado
    def item(self, nome: str, passou: bool, detalhe: object = "", dono: str = "", *, obrigatorio: bool = True) -> bool:
        """dono: de quem é o conserto se falhar (pacote do sistema e, se houver, a ordem de serviço)."""
        texto = detalhe if isinstance(detalhe, str) else json.dumps(detalhe, ensure_ascii=False)
        situacao = PASSOU if passou else FALHOU if obrigatorio else INFO
        self.itens.append({"item": nome, "situacao": situacao, "detalhe": texto[-2000:],
                           "de_quem": "" if passou else dono})
        self.anotar(nome, passou, texto, obrigatorio)
        if not passou and obrigatorio:
            self.captura("falha-" + re.sub(r"[^a-z0-9]+", "-", nome.lower())[:50].strip("-"))
        return passou

    def nao_se_aplica(self, nome: str, motivo: str, pacote: str = "") -> None:
        texto = (f"espera o {pacote}: " if pacote else "") + motivo
        self.itens.append({"item": nome, "situacao": NAO_SE_APLICA, "detalhe": texto, "de_quem": pacote})
        self.marco(f"NÃO SE APLICA  {nome}: {texto}")

    def quer(self, bloco: str) -> bool:
        return not self.so or bloco in self.so

    @contextlib.contextmanager
    def bloco(self, nome: str, dono: str = ""):
        """Um item que quebra vira falha com o motivo; os outros seguem."""
        self.linhas.append(f"\n## {nome}\n")
        self.marco(f"== {nome}")
        try:
            yield
        except (Parou, RuntimeError, subprocess.TimeoutExpired, KeyError, IndexError, ValueError, OSError) as e:
            self.item(f"{nome}: roteiro chegou ao fim", False, f"{type(e).__name__}: {e}", dono or "roteiro k38 (ver a captura)")

    def resultado(self) -> dict:
        falhas = [i for i in self.itens if i["situacao"] == FALHOU]
        provados = [i for i in self.itens if i["situacao"] == PASSOU]
        fora = [i for i in self.itens if i["situacao"] == NAO_SE_APLICA]
        falha = "; ".join(f"{i['item']}" + (f" [de quem: {i['de_quem']}]" if i["de_quem"] else "") for i in falhas)
        if not falhas and not provados:
            falha = "nada foi provado" + (": " + "; ".join(f"{i['item']} ({i['detalhe']})" for i in fora) if fora else "")
        self.numeros["itens"] = {PASSOU: len(provados), FALHOU: len(falhas), NAO_SE_APLICA: len(fora),
                                 INFO: len(self.itens) - len(provados) - len(falhas) - len(fora)}
        return {"caso": self.caso, "passou": not falha, "inicio": self.inicio, "fim": agora(),
                "vm": f"gros-lab-{self.nome}", "iso": self.iso, "numeros": self.numeros,
                "evidencias": sorted(p.relative_to(self.pasta).as_posix() for p in self.pasta.rglob("*")
                                     if p.is_file() and p.name != "resultado.json"),
                "falha": falha or None, "itens": self.itens}

    def fechar(self) -> int:
        self.ok = self.resultado()["passou"]
        self.relatorio()
        res = self.resultado()                    # de novo, agora com o relatório entre as evidências
        tmp = self.pasta / "resultado.json.tmp"
        tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.pasta / "resultado.json")
        for i in self.itens:
            if i["situacao"] == NAO_SE_APLICA:
                print(f"   não se aplica: {i['item']} ({i['detalhe']})")
        return 0 if res["passou"] else 1

    # ---- a VM
    def comecar(self) -> None:
        estado = roteiro.vm("estado", self.nome).stdout.strip()
        if estado == "inexistente":
            raise Parou(f"a VM gros-lab-{self.nome} não existe: instale com instalar-iso.py ISO --nome {self.nome} --manter")
        if estado != "running":
            self.girar_serial()
            roteiro.vm("ligar", self.nome)
            self.liguei = True
            self.entrar_pela_serial(USUARIO, SENHA, 420)
        elif self.sh("true", 30)[0] != 0:
            self.religar()
        self.preparar()

    def religar(self) -> None:
        """Desliga na marra (como faltar energia) e volta até o shell da serial."""
        self.girar_serial()
        roteiro.vm("desligar", self.nome, "--forcar", checar=False)
        time.sleep(3)
        roteiro.vm("ligar", self.nome)
        self.entrar_pela_serial(USUARIO, SENHA, 420)

    def preparar(self) -> None:
        # mensagem do kernel no console da serial cairia no meio das respostas
        cod, saida = self.root("dmesg -n 1; id -u", 60)
        if cod != 0 or saida.split()[-1:] != ["0"]:
            raise Parou(f"sem root pela serial: {saida[-300:]}")
        if not self.iso:
            self.iso = self.sh("cat /var/log/installer/media-info 2>/dev/null", 60)[1].strip() or "desconhecida"
        for arq in sorted(NA_VM.glob("*.py")):
            self.levar(arq)
        self.numeros["ram_mb"] = int(self.na_vm("desktop.py", "ram")["mb"])

    def acabar(self) -> None:
        if self.liguei and not self.a.manter:
            roteiro.vm("desligar", self.nome, checar=False)

    def root(self, comando: str, tempo: float = 120) -> tuple[int, str]:
        # a senha a cada chamada: o caso dura horas (o sudo esquece) e um deles troca o relógio
        return self.sh(f"echo '{SENHA}' | sudo -S -v 2>/dev/null; sudo -n bash -c {shlex.quote(comando)} </dev/null", tempo)

    def levar(self, arq: Path) -> None:
        dados = arq.read_bytes().replace(b"\r\n", b"\n")
        texto = base64.b64encode(gzip.compress(dados, mtime=0)).decode()
        destino, passo = f"{PASTA_VM}/{arq.name}", AJUSTES["linha_serial"]
        for _ in range(3):
            self.sh(f"mkdir -p {PASTA_VM} && : > {destino}.b64", 60)
            for i in range(0, len(texto), passo):
                self.sh(f"printf %s '{texto[i:i + passo]}' >> {destino}.b64", 60)
            _, saida = self.sh(f"base64 -d {destino}.b64 | gunzip > {destino}; sha256sum {destino}", 60)
            if hashlib.sha256(dados).hexdigest() in saida:
                return
        raise Parou(f"não consegui levar {arq.name} pela serial: {saida[-200:]}")

    def na_vm(self, programa: str, *args: object, tempo: float = 120) -> dict:
        """Roda um programa de na-vm/ como root e devolve o JSON da última linha '@@'."""
        linha = " ".join(shlex.quote(str(x)) for x in args)
        cod, saida = self.root(f"python3 {PASTA_VM}/{programa} {linha}", tempo)
        achado = re.findall(r"^@@(\{.*\})\s*$", saida, re.M)
        if not achado:
            raise RuntimeError(f"{programa} {linha[:120]} saiu com {cod} sem resposta: {saida[-600:]}")
        return json.loads(achado[-1])

    def desktop(self, *args: object, tempo: float = 120) -> dict:
        return self.na_vm("desktop.py", *args, tempo=tempo)

    def ate(self, teste, tempo: float, passo: float = 5):
        """Repete teste() até devolver algo verdadeiro; devolve o último valor."""
        fim = time.time() + tempo
        while True:
            valor = teste()
            if valor or time.time() >= fim:
                return valor
            time.sleep(passo)

    # ---- sessão gráfica
    def usuario_novo(self) -> None:
        r = self.desktop("usuario-novo", USUARIO_TELA, SENHA, tempo=180)
        if not r["ok"]:
            raise RuntimeError(f"não criei o usuário {USUARIO_TELA}: {r['erro']}")
        self.marco(f"usuário {USUARIO_TELA} criado do zero")

    def entrar_na_tela(self, sessao: str = "plasma.desktop", *, assentar: bool = True) -> dict:
        """Sai de qualquer sessão, escolhe `sessao` na caixa do SDDM pelo teclado e entra com a senha."""
        tl = self.desktop("tela-de-login", USUARIO_TELA, tempo=180)
        if sessao not in tl["sessoes"]:
            raise Parou(f"o SDDM não oferece {sessao}: {tl['sessoes']}")
        time.sleep(AJUSTES["login_desenhar_s"])
        self.tecla(*AJUSTES["teclas_ate_a_sessao"])
        self.tecla(*["up"] * len(tl["sessoes"]), *["down"] * tl["sessoes"].index(sessao))
        self.captura(f"login-{sessao.split('.')[0]}")
        self.tecla(*AJUSTES["teclas_volta_a_senha"])
        self.digitar(SENHA)
        self.tecla("enter")
        alvo = "konsole" if sessao == "gros-sim.desktop" else "plasmashell"
        if not assentar:
            return tl
        quem = self.ate(lambda: (lambda q: q if q.get(alvo) else None)(self.quem()), AJUSTES["plasma_subir_s"])
        if not quem:
            self.captura("sessao-nao-abriu")
            raise Parou(f"a sessão {sessao} não abriu em {AJUSTES['plasma_subir_s']} s")
        time.sleep(AJUSTES["plasma_assentar_s"])
        self.desktop("matar", USUARIO_TELA, "boas-vindas")      # o assistente abre por cima no primeiro login
        self.marco(f"sessão {sessao} aberta")
        return self.quem()

    def quem(self) -> dict:
        return self.desktop("quem", USUARIO_TELA)

    def janelas(self) -> list[dict]:
        d = self.desktop("janelas", USUARIO_TELA)
        self.tela = tuple(d["tela"])
        return d["janelas"]

    def achar_janela(self, regex: str, tempo: float, *, normal: bool = True) -> dict | None:
        r = re.compile(regex, re.I)

        def procurar():
            try:
                todas = self.janelas()
            except RuntimeError:                  # o KWin ainda não subiu
                return None
            achadas = [j for j in todas if (j["normal"] or not normal)
                       and r.search(f"{j['classe']} {j['cmd']}" + ("" if j["classe"].endswith("konsole") else f" {j['titulo']}"))]
            return max(achadas, key=lambda j: j["l"] * j["a"], default=None)
        return self.ate(procurar, tempo)

    def responder_senha(self, tempo: float | None = None) -> bool:
        """Espera a janela de senha do polkit, captura e responde. False se ela não apareceu."""
        j = self.achar_janela(r"polkit-kde", tempo or AJUSTES["senha_polkit_s"], normal=False)
        if not j:
            return False
        self.captura("janela-de-senha")
        self.desktop("janela", USUARIO_TELA, j["id"], "ativar")
        time.sleep(1)
        self.digitar(SENHA)
        self.tecla("enter")
        time.sleep(3)
        return True


# ---------------------------------------------------------------- imagem (só biblioteca padrão)

class Imagem:
    """PNG de captura do VirtualBox (8 bits, RGB ou RGBA). ret = (x, y, largura, altura)."""

    def __init__(self, arq: Path):
        dados = Path(arq).read_bytes()
        if dados[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"não é PNG: {arq}")
        pos, idat = 8, bytearray()
        while pos < len(dados):
            n, tipo = struct.unpack(">I4s", dados[pos:pos + 8])
            corpo = dados[pos + 8:pos + 8 + n]
            pos += 12 + n
            if tipo == b"IHDR":
                self.l, self.a, bits, cor, _, _, entre = struct.unpack(">IIBBBBB", corpo)
                if bits != 8 or cor not in (2, 6) or entre:
                    raise ValueError(f"PNG fora do esperado ({bits} bits, tipo {cor}): {arq}")
                self.n = 3 if cor == 2 else 4
            elif tipo == b"IDAT":
                idat += corpo
        cru, passo, n = zlib.decompress(bytes(idat)), self.l * self.n, self.n
        ant, self.linhas = bytearray(passo), []
        for y in range(self.a):
            ini = y * (passo + 1)
            filtro, lin = cru[ini], bytearray(cru[ini + 1:ini + 1 + passo])
            if filtro == 1:
                for i in range(n, passo):
                    lin[i] = (lin[i] + lin[i - n]) & 255
            elif filtro == 2:
                lin = bytearray((a + b) & 255 for a, b in zip(lin, ant))
            elif filtro == 3:
                for i in range(passo):
                    lin[i] = (lin[i] + (((lin[i - n] if i >= n else 0) + ant[i]) >> 1)) & 255
            elif filtro == 4:
                for i in range(passo):
                    a, b, c = (lin[i - n], ant[i], ant[i - n]) if i >= n else (0, ant[i], 0)
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    lin[i] = (lin[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            self.linhas.append(lin)
            ant = lin

    def pontos(self, ret: tuple[int, int, int, int] | None = None, pulo: int = 2):
        x, y, l, a = ret or (0, 0, self.l, self.a)
        x0, x1 = max(0, int(x)), min(self.l, int(x + l))
        for yy in range(max(0, int(y)), min(self.a, int(y + a)), pulo):
            lin = bytes(self.linhas[yy])
            for i in range(x0 * self.n, x1 * self.n, pulo * self.n):
                yield lin[i:i + 3]

    def cores(self, ret=None) -> int:
        """Quantas cores diferentes há: janela que não desenhou é uma cor só (ou quase)."""
        return len(set(self.pontos(ret)))

    def luz(self, ret=None) -> float:
        """Claridade média, de 0 (preto) a 255."""
        soma = n = 0
        for r, g, b in self.pontos(ret, 4):
            soma += 0.2126 * r + 0.7152 * g + 0.0722 * b
            n += 1
        return soma / n if n else 0.0

    def mudou(self, outra: "Imagem", ret=None, folga: int = 24) -> float:
        """Fração (0 a 1) dos pontos que mudaram mais que `folga` em algum canal."""
        dif = n = 0
        for p, q in zip(self.pontos(ret), outra.pontos(ret)):
            n += 1
            if p != q and max(abs(p[0] - q[0]), abs(p[1] - q[1]), abs(p[2] - q[2])) > folga:
                dif += 1
        return dif / n if n else 0.0


# ---------------------------------------------------------------- linha de comando

def agora() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def argumentos(doc: str, blocos: tuple[str, ...]) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vm", required=True, help="VM gros-lab-* já instalada")
    ap.add_argument("--saida", required=True, help="pasta do resultado.json e das capturas")
    ap.add_argument("--iso", help="nome da ISO instalada, para o resultado (padrão: o que a instalação anotou)")
    ap.add_argument("--so", help="só estes blocos, separados por vírgula: " + ", ".join(blocos))
    ap.add_argument("--manter", action="store_true", help="não desliga no fim a VM que este roteiro ligou")
    ap.set_defaults(blocos=blocos)
    return ap


def executar(caso: str, titulo: str, a: argparse.Namespace, corpo) -> int:
    """Abre a VM, roda corpo(c) e grava o resultado aconteça o que acontecer."""
    if a.so and (ruins := {x.strip() for x in a.so.split(",")} - set(a.blocos)):
        print(f"bloco desconhecido: {', '.join(sorted(ruins))} (há: {', '.join(a.blocos)})", file=sys.stderr)
        return 2
    c = Caso(caso, titulo, a)
    try:
        pronta = False
        with c.bloco("preparo da VM"):
            c.comecar()
            pronta = True
        if pronta:
            corpo(c)
    except BaseException as e:                     # Ctrl+C ou defeito do roteiro: o resultado sai vermelho, nunca some
        c.item("roteiro sem defeito", False, f"{type(e).__name__}: {e}", "roteiro k38")
        if not isinstance(e, Exception):
            raise
    finally:
        with contextlib.suppress(Exception):
            c.captura("final")
        codigo = c.fechar()
        with contextlib.suppress(Exception):
            c.acabar()
    return codigo
