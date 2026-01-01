"""O que o git e a CI não podem ter ou esquecer: chave privada e dependência fora do tools/ci-dependencias.sh."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
LINUX = sys.platform.startswith("linux")
MARCA_PRIVADA = "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----"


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


def test_gitignore_barra_chave_secreta():
    if not shutil.which("git") or not (RAIZ / ".git").exists():
        pytest.skip("sem git")
    for nome in ("revogacao.asc", "gros-apt-completa.asc", "minha-secret-key.asc", "root/.gnupg/gros-apt/private-keys-v1.d/A1.key"):
        assert subprocess.run(["git", "-C", str(RAIZ), "check-ignore", "-q", "--no-index", nome]).returncode == 0, nome


def test_dependencias_da_ci_num_lugar_so():
    for nome in ("ci.yml", "noturno.yml"):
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


# chave OpenPGP de teste, para quem monta repositório de mentira (test_mcp_admin.py)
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
