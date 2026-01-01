"""O nível com que a máquina nasce (agent/nivel-de-fabrica, postinst do gros-agent): nova = 3 com o piso conferido;
atualização = o que ela tinha; trava faltando = 1 com aviso; imagem da ISO = 1 até o instalador passar."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "packages/gros-agent"
HOOKS = "usr/lib/gros/agent/hooks"
BASE = "etc/claude-code/managed-settings.d/10-gros-base.json"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Linux")

DEFINIR = r"""#!/bin/sh
echo "$1" >> "$R/definidos"
[ ! -e "$R/falha-$1" ] || { echo 0 > "$GROS_ETC/agent.level"; exit 1; }
echo "$1" > "$GROS_ETC/agent.level"
echo '{}' > "$GROS_ETC_CLAUDE/managed-settings.d/20-gros-nivel.json"
"""


class Maquina:
    def __init__(self, tmp: Path):
        self.r = tmp / "raiz"
        shutil.copytree(PACOTE / "raiz", self.r)
        shutil.copytree(RAIZ / "agent", self.r / "usr/lib/gros/agent", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        for d in ("etc/gros", "var/lib/gros/agent", "var/log/gros/agent/registro", "usr/lib/systemd/system/sockets.target.wants", "lib/agent"):
            (self.r / d).mkdir(parents=True, exist_ok=True)
        (self.r / "usr/lib/systemd/system/sockets.target.wants/gros-registro.socket").symlink_to("../gros-registro.socket")
        for p in (self.r, *self.r.rglob("*")):                         # como o dpkg deixa: só o dono escreve
            if not p.is_symlink():
                executa = p.is_dir() or p.parent.name in ("hooks", "bin") or p.name in ("parar", "registrar", "nivel-de-fabrica")
                p.chmod(0o755 if executa else 0o644)
        (self.r / "lib/agent/definir-nivel").write_text(DEFINIR)
        (self.r / "lib/agent/definir-nivel").chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GROS_", "CLAUDE"))}
        self.env.update(R=str(self.r), GROS_RAIZ=str(self.r), GROS_ETC=str(self.r / "etc/gros"), GROS_LIB=str(self.r / "lib"),
                        GROS_ETC_CLAUDE=str(self.r / "etc/claude-code"), GROS_VAR_AGENTE=str(self.r / "var/lib/gros/agent"),
                        GROS_JOURNAL=str(tmp / "journal"), GROS_ESTADO=str(tmp / "estado"), GROS_FICHAS=str(tmp / "fichas"),
                        GROS_ESTADO_AGENTE=str(tmp / "agente"), GROS_REGISTRO_DIR=str(tmp / "reg"), GROS_REGISTRO_SOCK=str(tmp / "x"))

    def rodar(self, *args):
        r = subprocess.run([sys.executable, "-I", str(RAIZ / "agent/nivel-de-fabrica"), *args], env=self.env, capture_output=True,
                           text=True, timeout=120)
        assert "Traceback" not in r.stderr, r.stderr
        return r

    def guardar(self, n):
        (self.r / "etc/gros/agent.level").write_text(f"{n}\n")
        if n:
            (self.r / "etc/claude-code/managed-settings.d/20-gros-nivel.json").write_text("{}")

    @property
    def nivel(self):
        return int((self.r / "etc/gros/agent.level").read_text())

    @property
    def definidos(self):
        p = self.r / "definidos"
        return p.read_text().split() if p.exists() else []

    @property
    def aviso(self):
        p = self.r / "var/lib/gros/agent/nivel-aviso"
        return p.read_text(encoding="utf-8") if p.exists() else ""


@pytest.fixture
def m(tmp_path):
    return Maquina(tmp_path)


def editar_base(m, f):
    arq = m.r / BASE
    d = json.loads(arq.read_text(encoding="utf-8"))
    f(d)
    arq.write_text(json.dumps(d), encoding="utf-8")


def test_instalacao_nova_nasce_no_3(m):
    r = m.rodar()
    assert r.returncode == 0 and m.nivel == 3 and m.definidos == ["3"] and not m.aviso, r.stderr


QUEBRAS = {
    "sem o portão": lambda m: (m.r / HOOKS / "portao-de-risco").unlink(),
    "portão sem bit de execução": lambda m: (m.r / HOOKS / "portao-de-risco").chmod(0o644),
    "portão que outros escrevem": lambda m: (m.r / HOOKS / "portao-de-risco").chmod(0o777),
    "pasta dos hooks aberta": lambda m: (m.r / HOOKS).chmod(0o777),
    "sem a auditoria": lambda m: (m.r / HOOKS / "auditoria").unlink(),
    "sem o managed-settings": lambda m: (m.r / BASE).unlink(),
    "managed-settings inválido": lambda m: (m.r / BASE).write_text("{"),
    "hooks desligados em outro arquivo": lambda m: (m.r / "etc/claude-code/managed-settings.d/99-x.json").write_text('{"disableAllHooks": true}'),
    "portão que não bloqueia se falhar": lambda m: editar_base(m, lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].pop("onFailure")),
    "portão só para uma ferramenta": lambda m: editar_base(m, lambda d: d["hooks"]["PreToolUse"][0].update(matcher="Bash")),
    "sem o polkit": lambda m: (m.r / "usr/share/polkit-1/actions/org.gros.agente.policy").unlink(),
    "sem o parar": lambda m: (m.r / "usr/lib/gros/agent/parar").unlink(),
    "sem o socket": lambda m: (m.r / "usr/lib/systemd/system/sockets.target.wants/gros-registro.socket").unlink(),
    "socket mascarado": lambda m: ((m.r / "etc/systemd/system").mkdir(parents=True),
                                   (m.r / "etc/systemd/system/gros-registro.socket").symlink_to("/dev/null")),
    "registro que outros escrevem": lambda m: (m.r / "var/log/gros/agent/registro").chmod(0o777),
}


@pytest.mark.parametrize("quebra", QUEBRAS)
def test_trava_quebrada_fica_no_1_e_avisa(m, quebra):
    QUEBRAS[quebra](m)
    r = m.rodar()
    assert r.returncode == 1 and m.nivel == 1 and "3" not in m.definidos          # nem por um instante no 3
    assert "falta uma trava" in m.aviso and "gros agent level 3" in m.aviso and "ATENÇÃO" in r.stderr
    assert m.rodar("--conferir").returncode == 1
    # e uma segunda passada não insiste: agora quem sobe é o dono
    assert m.rodar().returncode == 0 and m.nivel == 1


def test_portao_que_nao_nega_derruba_para_o_1(m):
    """No lugar, com dono e permissão certos, mas aprovando tudo: só rodando se descobre."""
    (m.r / HOOKS / "portao-de-risco").write_text(
        '#!/bin/sh\necho \'{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}}\'\n')
    assert m.rodar("--conferir").returncode == 0
    assert m.rodar().returncode == 1 and m.nivel == 1 and "rm -rf /" in m.aviso


def test_definir_nivel_que_falha_fica_no_1(m):
    (m.r / "falha-3").touch()
    assert m.rodar().returncode == 1 and m.nivel == 1 and "definir-nivel falhou" in m.aviso


@pytest.mark.parametrize("n", [0, 1, 2, 3])
def test_atualizacao_fica_com_o_nivel_da_maquina(m, n):
    m.guardar(n)
    for args in (["--manter"], []):                                     # nem o modo de instalação nova sobe quem já escolheu
        assert m.rodar(*args).returncode == 0 and m.nivel == n and m.definidos == [] and not m.aviso


@pytest.mark.parametrize("n,fica", [(0, 0), (1, 1), (2, 1), (3, 1)])
def test_atualizacao_com_trava_quebrada_nunca_deixa_o_2_nem_o_3(m, n, fica):
    m.guardar(n)
    QUEBRAS["sem o portão"](m)
    m.rodar("--manter")
    assert m.nivel == fica and bool(m.aviso) == (n != fica)


def test_atualizacao_sem_o_arquivo_do_nivel_fica_no_1(m):
    assert m.rodar("--manter").returncode == 0 and m.nivel == 1


def test_reinstalar_devolve_o_modo_que_a_remocao_levou(m):
    m.guardar(2)
    (m.r / "etc/claude-code/managed-settings.d/20-gros-nivel.json").unlink()
    assert m.rodar("--manter").returncode == 0 and m.definidos == ["2"]


def test_imagem_da_iso_fica_no_1_e_o_instalador_sobe_uma_vez_so(m):
    casper = m.r / "usr/share/initramfs-tools/scripts/casper"
    casper.parent.mkdir(parents=True)
    casper.touch()
    assert m.rodar().returncode == 0 and m.nivel == 1
    (m.r / "etc/casper.conf").touch()
    assert m.rodar().returncode == 0 and m.nivel == 1                   # na sessão ao vivo, rodar de novo não sobe
    casper.unlink()
    (m.r / "etc/casper.conf").unlink()                                   # o que o instalador tira do disco
    assert m.rodar().returncode == 0 and m.nivel == 3
    m.guardar(1)                                                         # o dono baixou: ninguém mais sobe por ele
    assert m.rodar().returncode == 0 and m.nivel == 1


def test_postinst_chama_o_modo_certo(tmp_path):
    """`$2` vazio é instalação nova; com a versão anterior, atualização ou reinstalação."""
    texto = (PACOTE / "postinst").read_text(encoding="utf-8")
    trecho = texto[texto.index("remoto=/var/lib/gros/agent/remoto-de-fabrica"):]
    trecho = trecho[:trecho.index("\n        fi\n") + len("\n        fi\n")]
    for nome in ("fabrica", "systemctl"):
        (tmp_path / nome).write_text(f'#!/bin/sh\necho "{nome} $*" >> "{tmp_path}/log"\nexit 1\n')       # falha não derruba o postinst
        (tmp_path / nome).chmod(0o755)
    marca = tmp_path / "remoto-de-fabrica"
    trecho = trecho.replace("/usr/lib/gros/agent/nivel-de-fabrica", str(tmp_path / "fabrica")).replace("/var/lib/gros/agent/remoto-de-fabrica", str(marca))
    # quem tinha ligado o Remote Control na versão sem a marca, quem nunca ligou e uma conta de sistema com o mesmo link
    contas = ""
    for uid, tem in ((1000, True), (1001, False), (900, True), (65534, True)):
        casa = tmp_path / f"casa {uid}"
        if tem:
            (casa / ".config/systemd/user/default.target.wants").mkdir(parents=True)
            (casa / ".config/systemd/user/default.target.wants/gros-remote.service").symlink_to("/usr/lib/x")
        contas += f"c{uid}:x:{uid}:{uid}:Nome, Fulano:{casa}:/bin/bash\n"
    (tmp_path / "getent").write_text(f"#!/bin/sh\ncat <<'X'\n{contas}X\n")
    (tmp_path / "getent").chmod(0o755)
    for versao, quer in (("", ["fabrica ", "systemctl --global preset gros-remote.service gros-remote.path"]), ("0.1", ["fabrica --manter"])):
        (tmp_path / "log").write_text("")
        r = subprocess.run(["sh", "-ec", trecho, "postinst", "configure", versao], env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"))
        assert r.returncode == 0 and (tmp_path / "log").read_text().splitlines() == quer
        assert marca.read_text() == "*\n"                               # a atualização não mexe na marca que já existe
    marca.unlink()
    subprocess.run(["sh", "-ec", trecho, "postinst", "configure", "0.1"], check=True, env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"))
    assert marca.read_text() == "1000\n"


def test_aviso_aparece_no_status(m):
    QUEBRAS["sem o parar"](m)
    m.rodar()
    r = subprocess.run([sys.executable, "-c", "import nivel; print(nivel.avisos())"], cwd=RAIZ / "agent", env=m.env, capture_output=True, text=True)
    assert "falta uma trava" in r.stdout, r.stderr


def test_conta_que_nao_e_do_dono_fica_no_1(m):
    m.guardar(3)
    ver = "import ganchos, nivel; print(ganchos.nivel(), ganchos.nivel_da_maquina(), nivel.linhas())"
    for dono, quer in (("1", "3 3 "), ("0", "1 3 ")):
        r = subprocess.run([sys.executable, "-c", ver], cwd=RAIZ / "agent", env=dict(m.env, GROS_DONO=dono), capture_output=True, text=True)
        if os.getuid() == 0:
            pytest.skip("o root fica com o nível da máquina")
        assert r.stdout.startswith(quer), r.stdout + r.stderr
        assert ("não administra o computador" in r.stdout) == (dono == "0")
