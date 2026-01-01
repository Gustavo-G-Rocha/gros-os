"""Repositório APT do GROS (ADR 0018): tools/repo-apt.sh, gros-archive-keyring e o job da CI.

As chaves OpenPGP daqui são de TESTE, geradas na hora num GNUPGHOME temporário e apagadas no fim.
O teste com chroot, http e instalação de verdade é tests/repo-apt-chroot.sh (root, na forja).
"""
from __future__ import annotations

import configparser
import getpass
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "packages" / "gros-archive-keyring"
REPO_APT = RAIZ / "tools" / "repo-apt.sh"
LINUX = sys.platform.startswith("linux")
MARCA_PRIVADA = "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----"


def tem(*programas: str) -> bool:
    return LINUX and all(shutil.which(p) for p in programas)


def chave_mod():
    spec = importlib.util.spec_from_file_location("gros_chave_keyring", PACOTE / "chave.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def raiz_falsa(tmp: Path, endereco: str | None = None, ligado: str | None = None, fixada: str = "",
               chave: str | None = None) -> Path:
    """Cópia mínima do repositório: distro.conf, o diretório do pacote (com a chave dada, ou sem) e o repo-apt.sh.

    fixada = distro.conf [apt] impressao_digital da cópia (a do repositório de verdade é do Gustavo).
    """
    r = tmp / "raiz"
    (r / "packages").mkdir(parents=True)
    shutil.copytree(PACOTE, r / "packages" / "gros-archive-keyring",
                    ignore=shutil.ignore_patterns("chave-publica.asc", "__pycache__"))
    conf = (RAIZ / "distro.conf").read_text(encoding="utf-8")
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(conf)
    if endereco is not None:
        conf = conf.replace(f"endereco = {cp['apt']['endereco']}", f"endereco = {endereco}")
    if ligado is not None:
        conf = conf.replace(f"ligado = {cp['apt']['ligado']}", f"ligado = {ligado}")
    conf = re.sub(r"(?m)^impressao_digital =.*$", f"impressao_digital = {fixada}", conf)
    (r / "distro.conf").write_text(conf, encoding="utf-8")
    if chave is not None:
        (r / "packages" / "gros-archive-keyring" / "chave-publica.asc").write_text(chave, encoding="ascii")
    (r / "tools").mkdir()
    shutil.copy(REPO_APT, r / "tools" / "repo-apt.sh")
    return r


# ---------------------------------------------------------------- sem gpg (rodam em qualquer lugar)

def test_distro_conf_apt_coerente():
    endereco, ligado, suite = chave_mod().conf_apt(RAIZ)
    assert suite == "resolute"
    assert endereco.startswith("https://")
    if "CONTA-GITHUB" in endereco:
        assert not ligado, "endereço provisório não pode estar ligado"


def test_ligado_com_endereco_provisorio_recusado(tmp_path):
    m = chave_mod()
    r = raiz_falsa(tmp_path, ligado="sim")
    with pytest.raises(m.Recusa, match="provisório"):
        m.conf_apt(r)
    r2 = raiz_falsa(tmp_path / "b", endereco="ftp://exemplo", ligado="nao")
    with pytest.raises(m.Recusa, match="URL"):
        m.conf_apt(r2)


def test_fonte_deb822_desligada_e_ligada():
    m = chave_mod()
    desligada = m.fonte("https://exemplo.invalid/apt", False, "resolute", ["ABCD"])
    campos = dict(l.split(": ", 1) for l in desligada.splitlines() if l and not l.startswith("#"))
    assert campos["Enabled"] == "no"
    assert campos["Signed-By"] == "/usr/share/keyrings/gros-archive-keyring.gpg"
    assert campos["Suites"] == "resolute" and campos["Components"] == "main" and campos["Types"] == "deb"
    assert campos["X-Gros-Impressao"] == "ABCD"              # o mesmo campo das fontes do gros-repos (ADR 0007)
    ligada = m.fonte("https://exemplo.invalid/apt", True, "resolute", ["ABCD"])
    assert "Enabled" not in ligada


def test_chave_privada_nunca_vira_pacote(tmp_path):
    m = chave_mod()
    f = tmp_path / "chave-publica.asc"
    f.write_text(MARCA_PRIVADA + "\n\nlixo\n-----END PGP PRIVATE KEY BLOCK-----\n")
    with pytest.raises(m.Recusa, match="PRIVADA"):
        m.ler_chave(f)
    f.write_text("isto não é chave\n")
    with pytest.raises(m.Recusa):
        m.ler_chave(f)


def test_sem_chave_o_pacote_nao_e_montado_e_avisa(tmp_path, capsys):
    m = chave_mod()
    r = raiz_falsa(tmp_path)
    meta = tmp_path / "meta"
    meta.mkdir()
    assert m.preparar(meta, r) is False
    assert not (meta / "gros-archive-keyring").exists()
    assert "AVISO" in capsys.readouterr().err


def test_pacote_nao_tem_control_fixo():
    """Com control no diretório o tools/build-deb.sh montaria o pacote mesmo sem a chave."""
    assert not (PACOTE / "control").exists()
    assert (PACOTE / "control.modelo").read_text(encoding="utf-8").startswith("Package: gros-archive-keyring\n")


def test_nenhuma_chave_privada_no_git():
    if not shutil.which("git") or not (RAIZ / ".git").exists():
        pytest.skip("sem git")
    r = subprocess.run(["git", "-C", str(RAIZ), "ls-files", "-z"], capture_output=True, check=True)
    for nome in filter(None, r.stdout.decode().split("\0")):
        p = RAIZ / nome
        if p.is_file() and not p.is_symlink():
            dados = p.read_bytes()
            assert MARCA_PRIVADA.encode() not in dados, f"chave PRIVADA no git: {nome}"
            if p.suffix in (".gpg", ".pgp", ".key", ".asc") and dados and dados[0] & 0x80:   # OpenPGP binário
                tag = dados[0] & 0x3F if dados[0] & 0x40 else (dados[0] >> 2) & 0x0F
                assert tag not in (5, 7), f"chave PRIVADA (binária) no git: {nome}"


def test_gitignore_barra_os_segredos_e_deixa_a_chave_publica():
    if not shutil.which("git") or not (RAIZ / ".git").exists():
        pytest.skip("sem git")

    def ignorado(nome):
        return subprocess.run(["git", "-C", str(RAIZ), "check-ignore", "-q", "--no-index", nome]).returncode == 0
    adr = next((RAIZ / "docs/adr").glob("0018-*.md")).read_text(encoding="utf-8")
    citados = set(re.findall(r"[\w-]+\.asc", adr)) - {"chave-publica.asc"}
    assert {"gros-apt-completa.asc", "revogacao.asc"} <= citados
    for nome in citados:                                       # todo arquivo secreto que o ADR manda criar
        assert ignorado(nome) and ignorado(f"packages/gros-archive-keyring/{nome}"), nome
    assert not ignorado("packages/gros-archive-keyring/chave-publica.asc")
    assert not ignorado("chave-publica.asc")


def test_adr_manda_ir_para_o_pendrive_antes_de_criar_arquivo_secreto():
    adr = next((RAIZ / "docs/adr").glob("0018-*.md")).read_text(encoding="utf-8")
    passos = adr[adr.index("Passos do Gustavo"):]
    ida = passos.index("cd /e/")
    for cmd in ("--output revogacao.asc", "> gros-apt-completa.asc", "> gros-apt-subchave-secreta.asc"):
        assert ida < passos.index(cmd), cmd


def test_job_da_ci_cuida_do_segredo():
    y = (RAIZ / ".github" / "workflows" / "apt.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in y
    assert y.count("secrets.GROS_APT_CHAVE_PRIVADA") == 1          # só no passo que importa a chave
    assert "set -x" not in y
    assert "if: always()" in y and 'rm -rf "$GNUPGHOME"' in y       # a chave sai do runner mesmo se falhar
    assert "pages: write" in y and "id-token: write" in y
    assert "tools/repo-apt.sh" in y and "gros-archive-keyring" in y
    assert "--publicado conf" in y                                  # mesma versão com outro conteúdo não é publicada


def test_dependencias_da_ci_num_lugar_so():
    """O apt.yml ficou sem as da identidade visual quando o ci.yml ganhou as dele: a lista agora é uma só."""
    for nome in ("ci.yml", "apt.yml"):
        y = (RAIZ / ".github" / "workflows" / nome).read_text(encoding="utf-8")
        assert "run: tools/ci-dependencias.sh" in y, nome
        passos = re.sub(r"(?m)^\s*#.*$", "", y)                     # o comentário pode falar de "apt install"; o passo, não
        assert not re.search(r"\bapt(-get)?\b[^\n]*\binstall\b", passos), f"{nome}: dependência fora do tools/ci-dependencias.sh"
    script = RAIZ / "tools" / "ci-dependencias.sh"
    if not LINUX:
        return
    assert os.access(script, os.X_OK)
    lista = subprocess.run([str(script), "--listar"], capture_output=True, text=True, check=True).stdout.split()
    assert {"python3-pytest", "lintian", "fakeroot", "debootstrap", "librsvg2-bin", "imagemagick", "grub-common",
            "fonts-inter", "fonts-jetbrains-mono", "apt-utils", "gnupg", "gpgv", "xz-utils", "curl", "rclone"} <= set(lista)


def test_impressao_digital_fixada_no_distro_conf(tmp_path):
    m = chave_mod()
    a, b = "A1" * 20, "B2" * 20
    assert m.impressoes_fixadas(raiz_falsa(tmp_path / "0")) == []
    com_espacos = " ".join(a[i:i + 4] for i in range(0, 40, 4)).lower()
    assert m.impressoes_fixadas(raiz_falsa(tmp_path / "1", fixada=com_espacos)) == [a]
    assert m.impressoes_fixadas(raiz_falsa(tmp_path / "2", fixada=f"{a}, {b}")) == [a, b]
    for ruim in ("ABCD", a + b, a[:-1] + "G"):
        with pytest.raises(m.Recusa, match="impressão digital completa"):
            m.impressoes_fixadas(raiz_falsa(tmp_path / f"r{len(ruim)}{ruim[-1]}", fixada=ruim))
    # o do repositório: vazio até o Gustavo dizer a dele, ou válido
    m.impressoes_fixadas(RAIZ)


def test_conferir_chaves_contra_as_fixadas(tmp_path):
    m = chave_mod()
    a, b = "A1" * 20, "B2" * 20
    uma = raiz_falsa(tmp_path / "1", fixada=a)
    assert m.conferir([a], uma, "x") == [a]
    for primarias in ([a, b], [b], []):
        with pytest.raises(m.Recusa, match="não são as fixadas"):
            m.conferir(primarias, uma, "x")
    with pytest.raises(m.Recusa, match="vazio"):
        m.conferir([a], raiz_falsa(tmp_path / "0"), "x")
    troca = raiz_falsa(tmp_path / "2", fixada=f"{a}, {b}")
    assert m.conferir([b, a], troca, "x") == [a, b]
    with pytest.raises(m.Recusa, match="fixada que falta"):
        m.conferir([a], troca, "x")


# ---------------------------------------------------------------- postinst (DPKG_ROOT = árvore de teste)

FONTE_NOSSA = "https://conta.github.io/gros-os/apt"


@pytest.fixture
def sistema(tmp_path):
    if not tem("sh", "awk"):
        pytest.skip("precisa de sh e awk (Linux)")
    r = tmp_path / "sis"
    (r / "etc/apt/sources.list.d").mkdir(parents=True)
    (r / "usr/share/gros/apt").mkdir(parents=True)

    def configurar(ligado=True, **fontes):
        (r / "usr/share/gros/apt/gros.sources").write_text(
            chave_mod().fonte(FONTE_NOSSA, ligado, "resolute", ["A1" * 20]), encoding="utf-8")
        for nome, texto in fontes.items():
            nome = nome.replace("__", ".")
            alvo = r / "etc/apt" / nome if nome == "sources.list" else r / "etc/apt/sources.list.d" / nome
            alvo.write_text(texto, encoding="utf-8")
        p = subprocess.run(["sh", str(PACOTE / "postinst"), "configure"], capture_output=True, text=True,
                           env=dict(os.environ, DPKG_ROOT=str(r)))
        assert p.returncode == 0, p.stderr
        link = r / "etc/apt/sources.list.d/gros.sources"
        return link.is_symlink() and os.readlink(link) == "/usr/share/gros/apt/gros.sources", p.stderr
    configurar.raiz = r
    return configurar


def deb822(uri, suite="resolute", extra=""):
    return f"# fonte de alguém\nTypes: deb\nURIs: {uri}\nSuites: {suite}\nComponents: main\n{extra}"


FORA_DO_CAMINHO = [
    {},
    {"teste__sources": deb822(FONTE_NOSSA + "-teste")},                         # endereço que só começa igual
    {"espelho__sources": deb822("https://espelho.invalid/x?" + FONTE_NOSSA)},
    {"outra__sources": deb822(FONTE_NOSSA, suite="stonking")},                   # outra suíte
    {"desligada__sources": deb822(FONTE_NOSSA, extra="Enabled: no\n")},
    {"fonte__sources": deb822(FONTE_NOSSA).replace("Types: deb", "Types: deb-src")},
    {"comentada__list": f"# deb {FONTE_NOSSA} resolute main\n"},
    {"sem-extensao": f"deb {FONTE_NOSSA} resolute main\n"},                     # o apt ignora
    {"sources__list": "deb http://archive.ubuntu.com/ubuntu resolute main\n"},
    {"com espaço__sources": deb822(FONTE_NOSSA)},                                # nome que o apt também ignora
    {"copia~__list": f"deb {FONTE_NOSSA} resolute main\n"},
]


@pytest.mark.parametrize("fontes", FORA_DO_CAMINHO, ids=lambda f: "+".join(f) or "nada")
def test_postinst_liga_quando_o_repositorio_nao_esta_em_outra_fonte(sistema, fontes):
    ligou, err = sistema(**fontes)
    assert ligou, err


MESMO_REPOSITORIO = [
    {"igual__sources": deb822(FONTE_NOSSA)},
    {"barra__sources": deb822(FONTE_NOSSA.replace("conta.github.io", "Conta.GitHub.io") + "/")},
    {"http__sources": deb822(FONTE_NOSSA.replace("https", "http"))},
    {"varias__sources": deb822("https://outro.invalid/apt") + "\n" + deb822(f"https://a.invalid {FONTE_NOSSA}", "noble resolute")},
    {"continua__sources": f"types: deb\nuris:\n https://a.invalid\n {FONTE_NOSSA}\nsuites: resolute\ncomponents: main\n"},
    {"uma-linha__list": f"deb [arch=amd64 signed-by=/x.gpg] {FONTE_NOSSA}/ resolute main  # nota\n"},
    {"sources__list": f"deb {FONTE_NOSSA} resolute main\n"},
]


@pytest.mark.parametrize("fontes", MESMO_REPOSITORIO, ids=lambda f: "+".join(f))
def test_postinst_sai_da_frente_de_outra_fonte_do_mesmo_repositorio(sistema, fontes):
    ligou, err = sistema(**fontes)
    assert not ligou and "já está em outra fonte" in err
    assert not (sistema.raiz / "etc/apt/sources.list.d/gros.sources").is_symlink()


@pytest.mark.parametrize("fontes", FORA_DO_CAMINHO + MESMO_REPOSITORIO, ids=lambda f: "+".join(f) or "nada")
def test_postinst_e_gros_repos_concordam(sistema, monkeypatch, fontes):
    """"Já está em outra fonte?" tem uma conta em awk (o postinst, que não depende de nada) e uma em Python (gros-repos)."""
    ligou, _ = sistema(**fontes)
    monkeypatch.setenv("GROS_RAIZ", str(sistema.raiz))
    codigo = (RAIZ / "packages/gros-repos/raiz/usr/lib/gros/repos/fontes").read_text(encoding="utf-8")
    m = types.ModuleType("gros_fontes")
    exec(compile(codigo, "fontes", "exec"), m.__dict__)
    meu = (m.normalizar(FONTE_NOSSA), "resolute")
    assert ligou != any(meu in x["pares"] and "deb" in x["tipos"] for _, entradas in m.fontes_do_sistema() for x in entradas)


def test_postrm_tira_o_link_da_raiz_certa(sistema):
    assert sistema()[0]
    subprocess.run(["sh", str(PACOTE / "postrm"), "remove"], check=True, env=dict(os.environ, DPKG_ROOT=str(sistema.raiz)))
    assert not (sistema.raiz / "etc/apt/sources.list.d/gros.sources").is_symlink()


def test_postinst_le_fonte_que_e_link(sistema):
    alvo = sistema.raiz / "fora.sources"
    alvo.write_text(deb822(FONTE_NOSSA))
    (sistema.raiz / "etc/apt/sources.list.d/link.sources").symlink_to(alvo)
    assert not sistema()[0]


def test_postinst_na_atualizacao(sistema):
    assert sistema(ligado=False)[0]
    assert sistema(ligado=True)[0]                                              # a versão nova mantém o link
    assert not sistema(ligado=True, admin__sources=deb822(FONTE_NOSSA))[0]      # e sai da frente se surgiu outra
    (sistema.raiz / "etc/apt/sources.list.d/admin.sources").unlink()
    meu = sistema.raiz / "etc/apt/sources.list.d/gros.sources"
    meu.write_text("Enabled: no\n")                                             # arquivo do administrador no lugar
    ligou, err = sistema()
    assert not ligou and "não é do pacote" in err and meu.read_text() == "Enabled: no\n"


# ---------------------------------------------------------------- com gpg (chaves de teste)

@pytest.fixture
def gpg_casa():
    if not tem("gpg", "gpgconf"):
        pytest.skip("sem gpg")
    casa = tempfile.mkdtemp(prefix="gpg", dir="/tmp")        # caminho curto: o socket do gpg-agent mora aqui
    os.chmod(casa, 0o700)
    try:
        yield casa
    finally:
        subprocess.run(["gpgconf", "--homedir", casa, "--kill", "all"], capture_output=True)
        shutil.rmtree(casa, ignore_errors=True)


def gerar_chave(casa: str, email: str, algo: str = "ed25519") -> tuple[str, str]:
    env = dict(os.environ, GNUPGHOME=casa)
    subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "",
                    "--quick-gen-key", f"GROS TESTE <{email}>", algo, "sign", "1d"],
                   env=env, check=True, capture_output=True)
    out = subprocess.run(["gpg", "--batch", "--with-colons", "--list-secret-keys", email],
                         env=env, check=True, capture_output=True, text=True).stdout
    fpr = next(l.split(":")[9] for l in out.splitlines() if l.startswith("fpr"))
    pub = subprocess.run(["gpg", "--batch", "--armor", "--export", fpr], env=env, check=True,
                         capture_output=True, text=True).stdout
    return fpr, pub


def test_com_chave_o_pacote_e_preparado_e_montado(tmp_path, gpg_casa, capfd):
    m = chave_mod()
    fpr, pub = gerar_chave(gpg_casa, "teste@gros.invalid")
    r = raiz_falsa(tmp_path, fixada=fpr, chave=pub)
    meta = tmp_path / "meta"
    meta.mkdir()
    assert m.preparar(meta, r) is True
    d = meta / "gros-archive-keyring"
    assert (d / "control").read_text(encoding="utf-8").startswith("Package: gros-archive-keyring\n")
    assert os.access(d / "postinst", os.X_OK) and os.access(d / "postrm", os.X_OK)
    assert 'chave.py" montar' in (d / "montar").read_text(encoding="utf-8")
    pacote = tmp_path / "pacote"
    m.montar(pacote, r)
    anel = pacote / "usr/share/keyrings/gros-archive-keyring.gpg"
    assert not anel.read_bytes().startswith(b"-----")          # binário (dearmor): serve ao apt e ao gpgv
    vista = subprocess.run(["gpg", "--batch", "--with-colons", "--show-keys", str(anel)],
                           env=dict(os.environ, GNUPGHOME=gpg_casa), capture_output=True, text=True).stdout
    assert f":{fpr}:" in vista
    fonte = (pacote / "usr/share/gros/apt/gros.sources").read_text(encoding="utf-8")
    assert "Enabled: no" in fonte and f"X-Gros-Impressao: {fpr}\n" in fonte
    # chave que vence logo (a de teste dura 1 dia): um aviso por build, não um no preparar e outro no montar
    assert capfd.readouterr().err.count("vence em") == 1


def test_chave_que_nao_e_a_fixada_nao_vira_pacote(tmp_path, gpg_casa):
    """Uma segunda chave ("intrusa") na chave-publica.asc iria para o Signed-By de todos os sistemas."""
    m = chave_mod()
    fpr, pub = gerar_chave(gpg_casa, "teste@gros.invalid")
    intrusa, pub_intrusa = gerar_chave(gpg_casa, "intrusa@gros.invalid")
    juntas = subprocess.run(["gpg", "--batch", "--armor", "--export", fpr, intrusa], check=True, capture_output=True,
                            text=True, env=dict(os.environ, GNUPGHOME=gpg_casa)).stdout
    casos = {"junto": (fpr, juntas), "trocada": (fpr, pub_intrusa), "sem-fixada": ("", pub),
             "falta-uma": (f"{fpr}, {intrusa}", pub)}
    for nome, (fixada, chave) in casos.items():
        r = raiz_falsa(tmp_path / nome, fixada=fixada, chave=chave)
        meta = tmp_path / nome / "meta"
        with pytest.raises(m.Recusa):
            m.preparar(meta, r)
        assert not (meta / "gros-archive-keyring").exists(), nome
        with pytest.raises(m.Recusa):
            m.montar(tmp_path / nome / "pacote", r)
        assert not (tmp_path / nome / "pacote").exists(), nome
    # a troca de chave de verdade: as duas fixadas
    troca = raiz_falsa(tmp_path / "troca", fixada=f"{fpr}, {intrusa}", chave=juntas)
    assert m.preparar(tmp_path / "troca" / "meta", troca) is True
    m.montar(tmp_path / "troca" / "pacote", troca)
    fonte = (tmp_path / "troca" / "pacote/usr/share/gros/apt/gros.sources").read_text(encoding="utf-8")
    assert f"X-Gros-Impressao: {fpr}, {intrusa}\n" in fonte


# ---------------------------------------------------------------- gancho da ISO

def deb_do_keyring(destino: Path, casa: str, pub: str, ligado: bool = False) -> Path:
    """Um gros-archive-keyring de teste com a chave dada, sem passar pela conferência do chave.py."""
    anel = subprocess.run(["gpg", "--batch", "--dearmor"], input=pub.encode(), capture_output=True, check=True,
                          env=dict(os.environ, GNUPGHOME=casa)).stdout
    return montar_deb(destino, "gros-archive-keyring", "1.0", "all", arquivos={
        "usr/share/keyrings/gros-archive-keyring.gpg": anel,
        "usr/share/gros/apt/gros.sources": chave_mod().fonte(FONTE_NOSSA, ligado, "resolute", []).encode()})


def rodar_gancho(raiz: Path, sis: Path):
    (sis / "tmp").mkdir(parents=True, exist_ok=True)
    # dentro() falso: o dpkg -i só desempacota, o apt-get só registra que foi chamado
    script = r"""set -euo pipefail
log() { echo "LOG $*"; }
dentro() {
    echo "DENTRO $*"
    case "$1 $2" in
        "dpkg -i") dpkg-deb -x "$R$3" "$R" ;;
        "dpkg --purge") rm "$R/usr/share/keyrings/gros-archive-keyring.gpg" ;;
        grep*) command grep "$2" "$3" "$R$4" ;;
    esac
}
. "$GANCHO"
echo FIM
"""
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=dict(
        os.environ, R=str(sis), REPO=str(raiz), GANCHO=str(RAIZ / "iso/ganchos/gros-20-chave-apt.sh")))


def test_gancho_da_iso_confere_a_impressao_digital(tmp_path, gpg_casa):
    if not tem("dpkg-deb"):
        pytest.skip("sem dpkg-deb")
    fpr, pub = gerar_chave(gpg_casa, "teste@gros.invalid")
    _, pub_intrusa = gerar_chave(gpg_casa, "intrusa@gros.invalid")
    anel = "usr/share/keyrings/gros-archive-keyring.gpg"

    boa = raiz_falsa(tmp_path / "boa", fixada=fpr)
    deb_do_keyring(boa / "dist", gpg_casa, pub)
    r = rodar_gancho(boa, tmp_path / "s1")
    assert r.returncode == 0 and "FIM" in r.stdout, r.stdout + r.stderr
    assert (tmp_path / "s1" / anel).is_file()
    assert "DESLIGADO" in r.stdout and "à mão" in r.stdout           # quem instalar por esta ISO não recebe pelo apt

    for nome, fixada, chave in (("intrusa", fpr, pub_intrusa), ("sem-fixada", "", pub)):
        ruim = raiz_falsa(tmp_path / nome, fixada=fixada)
        deb_do_keyring(ruim / "dist", gpg_casa, chave)
        r = rodar_gancho(ruim, tmp_path / f"s-{nome}")
        assert r.returncode != 0 and "FIM" not in r.stdout, nome
        assert "dpkg -i" not in r.stdout and not (tmp_path / f"s-{nome}" / anel).exists(), nome

    # etapa refeita sem o pacote: a chave da montagem anterior sai do sistema
    sem = raiz_falsa(tmp_path / "sem", fixada=fpr)
    (sem / "dist").mkdir()
    r = rodar_gancho(sem, tmp_path / "s1")
    assert r.returncode == 0 and "AVISO" in r.stdout
    assert not (tmp_path / "s1" / anel).exists()


def test_rsa_2048_recusada(gpg_casa):
    m = chave_mod()
    _, pub = gerar_chave(gpg_casa, "rsa@gros.invalid", algo="rsa2048")
    with pytest.raises(m.Recusa, match="RSA >= 3072"):
        m.inspecionar(pub)


# ---------------------------------------------------------------- tools/repo-apt.sh

def montar_deb(destino: Path, nome: str, versao: str, arq: str, extra: str = "", arquivos: dict | None = None) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    d = destino.parent / f"_{nome}_{versao.replace(':', '%')}_{arq}_{len(extra)}"
    (d / "DEBIAN").mkdir(parents=True)
    (d / "usr/share/doc" / nome).mkdir(parents=True)
    (d / "usr/share/doc" / nome / "leia").write_text(f"{nome} {extra}\n")
    for caminho, dados in (arquivos or {}).items():
        (d / caminho).parent.mkdir(parents=True, exist_ok=True)
        (d / caminho).write_bytes(dados)
    (d / "DEBIAN/control").write_text(
        f"Package: {nome}\nVersion: {versao}\nArchitecture: {arq}\nMaintainer: Teste <t@gros.invalid>\n"
        f"Description: pacote de teste\n teste\n")
    destino.mkdir(parents=True, exist_ok=True)
    saida = destino / f"{nome}_{versao}_{arq}.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(d), str(saida)], check=True, capture_output=True)
    shutil.rmtree(d)
    return saida


def repo_apt(*args, env=None, raiz=RAIZ):
    return subprocess.run(["bash", str(raiz / "tools" / "repo-apt.sh"), *map(str, args)], capture_output=True, text=True,
                          env=dict(os.environ, **(env or {})))


@pytest.fixture
def dist(tmp_path):
    if not tem("dpkg-deb", "apt-ftparchive", "xz", "gzip"):
        pytest.skip("sem dpkg-deb/apt-ftparchive")
    d = tmp_path / "dist"
    montar_deb(d, "gros-teste-a", "1.0", "all")
    montar_deb(d, "gros-teste-b", "2:3.1-1", "amd64")          # com época
    return d


def campos_release(texto: str) -> dict:
    return {l.split(":", 1)[0]: l.split(":", 1)[1].strip() for l in texto.splitlines() if l and not l.startswith(" ")}


def test_repositorio_sem_assinatura(tmp_path, dist):
    import hashlib
    saida = tmp_path / "repo"
    r = repo_apt("--sem-assinatura", "--origem", dist, "--saida", saida)
    assert r.returncode == 0, r.stderr
    rel = (saida / "dists/resolute/Release").read_text(encoding="utf-8")
    c = campos_release(rel)
    assert c["Origin"] == "GROS" and c["Suite"] == "resolute" and c["Codename"] == "resolute"
    assert c["Components"] == "main" and c["Architectures"] == "amd64" and c["Acquire-By-Hash"] == "yes"
    assert "MD5Sum" not in c and "SHA1" not in c and "SHA512" in c
    assert not (saida / "dists/resolute/InRelease").exists()
    assert (saida / "pool/main/g/gros-teste-a/gros-teste-a_1.0_all.deb").is_file()
    assert (saida / "pool/main/g/gros-teste-b/gros-teste-b_3.1-1_amd64.deb").is_file()
    pk = (saida / "dists/resolute/main/binary-amd64/Packages").read_text()
    assert "Package: gros-teste-a" in pk and "Package: gros-teste-b" in pk and "Version: 2:3.1-1" in pk
    for idx in ("main/binary-amd64/Packages", "main/binary-amd64/Packages.xz", "main/Contents-amd64.gz"):
        dado = (saida / "dists/resolute" / idx).read_bytes()
        for h in ("sha256", "sha512"):
            soma = hashlib.new(h, dado).hexdigest()
            assert soma in rel
            assert (saida / "dists/resolute" / Path(idx).parent / "by-hash" / h.upper() / soma).read_bytes() == dado
    # refazer por cima do que ele mesmo fez é permitido
    assert repo_apt("--sem-assinatura", "--origem", dist, "--saida", saida).returncode == 0


def test_recusas_do_repo_apt(tmp_path, dist):
    alheio = tmp_path / "alheio"
    alheio.mkdir()
    (alheio / "importante.txt").write_text("não apague")
    r = repo_apt("--sem-assinatura", "--origem", dist, "--saida", alheio)
    assert r.returncode != 0 and (alheio / "importante.txt").exists()
    r = repo_apt("--origem", dist, "--saida", tmp_path / "x", env={"GROS_APT_CHAVE": ""})
    assert r.returncode != 0 and "GROS_APT_CHAVE" in r.stderr
    i386 = tmp_path / "d386"
    montar_deb(i386, "gros-teste-c", "1", "i386")
    r = repo_apt("--sem-assinatura", "--origem", i386, "--saida", tmp_path / "y")
    assert r.returncode != 0 and "i386" in r.stderr
    dup = tmp_path / "dup"
    montar_deb(dup, "gros-teste-d", "1", "all", extra="a")
    montar_deb(dup / "dois", "gros-teste-d", "1", "all", extra="bb")
    r = repo_apt("--sem-assinatura", "--origem", dup, "--incluir", "dois", "--saida", tmp_path / "z")
    assert r.returncode != 0 and "suba a versão" in r.stderr
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    assert repo_apt("--sem-assinatura", "--origem", vazio, "--saida", tmp_path / "w").returncode != 0


def test_so_entram_os_gros_e_o_que_for_pedido(tmp_path, dist):
    """dist/extras (AGPL, CPAL...) e dist/ros não vão para um endereço público sem alguém pedir."""
    montar_deb(dist / "extras", "rstudio", "1", "amd64")
    montar_deb(dist / "ros", "ros-lyrical-x", "1", "amd64")
    montar_deb(dist, "intruso", "1", "all")
    saida = tmp_path / "repo"

    def nomes(*op):
        r = repo_apt("--sem-assinatura", "--origem", dist, "--saida", saida, *op)
        assert r.returncode == 0, r.stderr
        pk = (saida / "dists/resolute/main/binary-amd64/Packages").read_text()
        return set(re.findall(r"(?m)^Package: (.*)$", pk)), r.stderr
    achados, err = nomes()
    assert achados == {"gros-teste-a", "gros-teste-b"}
    assert "extras/rstudio" in err and "ros/ros-lyrical-x" in err and "intruso" in err
    assert nomes("--incluir", "ros")[0] == {"gros-teste-a", "gros-teste-b", "ros-lyrical-x"}
    assert nomes("--incluir", "extras,ros")[0] == {"gros-teste-a", "gros-teste-b", "ros-lyrical-x", "rstudio"}
    for ruim in ("nao-existe", "../dist", ""):
        r = repo_apt("--sem-assinatura", "--origem", dist, "--saida", saida, "--incluir", f"ros,{ruim},")
        assert r.returncode != 0 and "--incluir" in r.stderr, ruim


def test_mesma_versao_com_outro_conteudo_e_recusada(tmp_path, dist):
    www = tmp_path / "www"
    assert repo_apt("--sem-assinatura", "--origem", dist, "--saida", www / "apt").returncode == 0
    nova = tmp_path / "nova"

    def comparar(onde, origem=dist):
        return repo_apt("--sem-assinatura", "--origem", origem, "--saida", nova, "--publicado", onde)
    assert comparar(www / "apt").returncode == 0                     # nada mudou
    assert comparar(tmp_path / "nao-existe").returncode != 0

    mudado = tmp_path / "mudado"
    montar_deb(mudado, "gros-teste-a", "1.0", "all", extra="outro conteúdo")
    montar_deb(mudado, "gros-teste-b", "2:3.2-1", "amd64")           # versão nova: pode
    shutil.rmtree(nova)
    r = comparar(www / "apt", mudado)
    assert r.returncode != 0 and "suba a versão" in r.stderr and "gros-teste-a 1.0" in r.stderr
    assert "gros-teste-b" not in r.stderr and not nova.exists()

    if not shutil.which("curl"):
        return
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(www)))
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_port}"
        assert comparar(url + "/apt/", mudado).returncode != 0
        assert comparar(url + "/apt").returncode == 0
        r = comparar(url + "/ainda-nao", mudado)                      # 404: primeira publicação
        assert r.returncode == 0 and "primeira publicação" in r.stderr
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert comparar(url + "/apt").returncode != 0                     # fora do ar: não dá para comparar, não monta


def test_publicado_conf_exige_endereco_de_verdade(tmp_path, dist):
    r = repo_apt("--sem-assinatura", "--origem", dist, "--saida", tmp_path / "r", "--publicado", "conf",
                 raiz=raiz_falsa(tmp_path, endereco="https://CONTA-GITHUB.github.io/gros-os/apt"))
    assert r.returncode != 0 and "provisório" in r.stderr


def test_so_assina_com_a_chave_fixada(tmp_path, dist, gpg_casa):
    if not tem("gpgv"):
        pytest.skip("sem gpgv")
    fpr, pub = gerar_chave(gpg_casa, "teste@gros.invalid")
    intrusa, pub_intrusa = gerar_chave(gpg_casa, "intrusa@gros.invalid")
    juntas = tmp_path / "juntas.asc"
    juntas.write_text(pub + pub_intrusa)

    def assinar(chave, raiz):
        return repo_apt("--origem", dist, "--saida", tmp_path / "repo", raiz=raiz, env={
            "GNUPGHOME": gpg_casa, "GROS_APT_CHAVE": chave, "GROS_APT_CHAVE_PUBLICA": str(juntas)})
    boa = raiz_falsa(tmp_path / "boa", fixada=fpr)
    r = assinar(intrusa, boa)                      # está na chave-publica.asc e no GNUPGHOME, mas não foi fixada
    assert r.returncode != 0 and "não está fixada" in r.stderr
    r = assinar(fpr, raiz_falsa(tmp_path / "vazia"))
    assert r.returncode != 0 and "vazio" in r.stderr
    assert not (tmp_path / "repo").exists()
    # .deb do keyring que sobrou de uma montagem com outra chave
    velho = deb_do_keyring(dist, gpg_casa, pub_intrusa)
    r = assinar(fpr, boa)
    assert r.returncode != 0 and "não é a fixada" in r.stderr
    velho.unlink()
    deb_do_keyring(dist, gpg_casa, pub)
    r = assinar(fpr, boa)
    assert r.returncode == 0, r.stderr


def test_repositorio_assinado_e_o_apt_aceita(tmp_path, dist, gpg_casa):
    if not tem("gpgv", "apt-get", "apt-cache"):
        pytest.skip("sem gpgv/apt")
    fpr, pub = gerar_chave(gpg_casa, "teste@gros.invalid")
    pub_f = tmp_path / "chave.asc"
    pub_f.write_text(pub)
    env = {"GNUPGHOME": gpg_casa, "GROS_APT_CHAVE": fpr, "GROS_APT_CHAVE_PUBLICA": str(pub_f)}
    raiz = raiz_falsa(tmp_path, fixada=fpr)
    saida = tmp_path / "repo"
    r = repo_apt("--origem", dist, "--saida", saida, env=env, raiz=raiz)
    assert r.returncode == 0, r.stderr
    assert fpr in r.stdout
    anel = tmp_path / "anel.gpg"
    anel.write_bytes(subprocess.run(["gpg", "--batch", "--dearmor"], input=pub.encode(), capture_output=True,
                                    env=dict(os.environ, GNUPGHOME=gpg_casa), check=True).stdout)
    d = saida / "dists/resolute"
    assert subprocess.run(["gpgv", "--keyring", str(anel), str(d / "InRelease")], capture_output=True).returncode == 0
    assert subprocess.run(["gpgv", "--keyring", str(anel), str(d / "Release.gpg"), str(d / "Release")],
                          capture_output=True).returncode == 0

    # outra chave no lugar da do gros-archive-keyring: recusado antes de publicar
    _, outra = gerar_chave(gpg_casa, "outra@gros.invalid")
    outra_f = tmp_path / "outra.asc"
    outra_f.write_text(outra)
    r = repo_apt("--origem", dist, "--saida", tmp_path / "repo2", raiz=raiz,
                 env=dict(env, GROS_APT_CHAVE_PUBLICA=str(outra_f)))
    assert r.returncode != 0 and "NÃO está em" in r.stderr

    # o apt de verdade (sem root): raiz própria, fonte deb822 com Signed-By só nesta chave
    cli = tmp_path / "cliente"
    for sub in ("etc/apt/sources.list.d", "etc/apt/apt.conf.d", "etc/apt/preferences.d", "etc/apt/trusted.gpg.d",
                "var/lib/apt/lists/partial", "var/cache/apt/archives/partial", "var/lib/dpkg", "var/log/apt"):
        (cli / sub).mkdir(parents=True)
    (cli / "var/lib/dpkg/status").write_text("")
    usuario = "root" if os.geteuid() == 0 else getpass.getuser()
    (cli / "apt.conf").write_text(
        f'Dir "{cli}/";\nDir::State::status "{cli}/var/lib/dpkg/status";\nDebug::NoLocking "true";\n'
        f'APT::Sandbox::User "{usuario}";\nAcquire::Languages "none";\nAPT::Architecture "amd64";\n'
        'APT::Architectures { "amd64"; };\n')
    (cli / "etc/apt/sources.list.d/gros.sources").write_text(
        f"Types: deb\nURIs: file:{saida}\nSuites: resolute\nComponents: main\nSigned-By: {anel}\n"
        f"X-Gros-Impressao: {fpr}\n")
    apt_env = dict(os.environ, APT_CONFIG=str(cli / "apt.conf"), LC_ALL="C.UTF-8")
    u = subprocess.run(["apt-get", "update"], env=apt_env, capture_output=True, text=True)
    saida_apt = u.stdout + u.stderr
    assert u.returncode == 0, saida_apt
    ruins = [l for l in saida_apt.splitlines() if l.startswith(("W:", "E:", "N:", "Err:", "Ign:"))]
    assert ruins == [], saida_apt
    p = subprocess.run(["apt-cache", "policy", "gros-teste-b"], env=apt_env, capture_output=True, text=True).stdout
    assert "Candidate: 2:3.1-1" in p, p

    # Release adulterado depois de assinado: o apt recusa
    (d / "InRelease").write_text((d / "InRelease").read_text().replace("Label: GROS", "Label: GR0S"))
    u = subprocess.run(["apt-get", "update"], env=apt_env, capture_output=True, text=True)
    assert "BADSIG" in u.stdout + u.stderr or "invalid" in u.stdout + u.stderr


def test_subchave_exportada_como_na_ci(tmp_path, dist, gpg_casa):
    """O caminho da CI: primária só de certificação fica com o Gustavo; o Secret leva só a subchave de assinatura."""
    if not tem("gpgv"):
        pytest.skip("sem gpgv")
    env = dict(os.environ, GNUPGHOME=gpg_casa)
    g = ["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "senha-de-teste"]
    subprocess.run(g + ["--quick-gen-key", "GROS APT TESTE <apt@gros.invalid>", "ed25519", "cert", "1d"],
                   env=env, check=True, capture_output=True)
    out = subprocess.run(["gpg", "--batch", "--with-colons", "--list-secret-keys", "apt@gros.invalid"],
                         env=env, check=True, capture_output=True, text=True).stdout
    fpr = next(l.split(":")[9] for l in out.splitlines() if l.startswith("fpr"))
    subprocess.run(g + ["--quick-add-key", fpr, "ed25519", "sign", "1d"], env=env, check=True, capture_output=True)
    out = subprocess.run(["gpg", "--batch", "--with-colons", "--list-secret-keys", fpr],
                         env=env, check=True, capture_output=True, text=True).stdout
    sub = [l.split(":")[9] for l in out.splitlines() if l.startswith("fpr")][1]
    pub = subprocess.run(["gpg", "--batch", "--armor", "--export", fpr], env=env, check=True,
                         capture_output=True, text=True).stdout
    secreta = subprocess.run(g + ["--armor", "--export-secret-subkeys", sub + "!"], env=env, check=True,
                             capture_output=True).stdout
    # o "runner": outro GNUPGHOME só com a subchave (a primária é um esboço sem parte secreta)
    runner = tempfile.mkdtemp(prefix="gpr", dir="/tmp")
    os.chmod(runner, 0o700)
    try:
        subprocess.run(["gpg", "--batch", "--quiet", "--import"], input=secreta, check=True, capture_output=True,
                       env=dict(os.environ, GNUPGHOME=runner))
        pub_f = tmp_path / "chave.asc"
        pub_f.write_text(pub)
        r = repo_apt("--origem", dist, "--saida", tmp_path / "repo", raiz=raiz_falsa(tmp_path, fixada=fpr),
                     env={"GNUPGHOME": runner, "GROS_APT_CHAVE": fpr, "GROS_APT_SENHA": "senha-de-teste",
                          "GROS_APT_CHAVE_PUBLICA": str(pub_f)})
        assert r.returncode == 0, r.stderr
        assert chave_mod().inspecionar(pub)[0]["fpr"] == sub          # o keyring aceita: quem assina é a subchave
    finally:
        subprocess.run(["gpgconf", "--homedir", runner, "--kill", "all"], capture_output=True)
        shutil.rmtree(runner, ignore_errors=True)


def test_impressao_digital_com_espacos(tmp_path, dist, gpg_casa):
    fpr, _ = gerar_chave(gpg_casa, "espaco@gros.invalid")
    com_espacos = " ".join(fpr[i:i + 4] for i in range(0, 40, 4))
    r = repo_apt("--origem", dist, "--saida", tmp_path / "repo", raiz=raiz_falsa(tmp_path, fixada=com_espacos),
                 env={"GNUPGHOME": gpg_casa, "GROS_APT_CHAVE": com_espacos, "GROS_APT_CHAVE_PUBLICA": str(tmp_path / "nao-existe")})
    assert r.returncode == 0, r.stderr
    assert "AVISO" in r.stderr and fpr in r.stdout          # sem a chave do keyring: avisa que não conferiu
