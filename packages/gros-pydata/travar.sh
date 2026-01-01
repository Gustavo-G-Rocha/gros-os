#!/bin/bash
# Refaz a trava do ambiente de dados (ADR 0041): packages/gros-pydata/travar.sh [arquivo-de-saída]
#
# Resolve o pedido.txt com o uv nas versões de hoje, baixa a roda que a máquina do GROS vai usar (Python do Ubuntu
# 26.04, x86-64) e escreve uma linha por roda, com o sha256 dela. Rode num Ubuntu 26.04 com python3-venv e rede; não
# precisa de root nem instala nada fora de uma pasta temporária. Depois: tests/fumaca-pydata.sh.
set -euo pipefail

AQUI="$(cd "$(dirname "$0")" && pwd)"
SAIDA="${1:-$AQUI/raiz/usr/share/gros/pydata/trava.txt}"
# o uv só resolve versões aqui; não vai para o sistema. Soma publicada pelo PyPI em 22/12/2026
UV='uv==0.14.0 --hash=sha256:db600d1278ae358b79cad74f956e1e147a9d234303dbf67c2749bb9f0446bb66'
VERSAO="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
[ "$VERSAO" = 3.14 ] || { echo "travar: o Python do Ubuntu 26.04 é o 3.14; aqui é o $VERSAO" >&2; exit 1; }

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
python3 -m venv "$T/v"
pip() { "$T/v/bin/python" -m pip --isolated --disable-pip-version-check --quiet "$@"; }
echo "$UV" > "$T/uv.txt"
pip install --require-hashes --only-binary=:all: -r "$T/uv.txt"
"$T/v/bin/uv" pip compile --quiet --no-config --no-cache --python "$T/v/bin/python" --only-binary :all: --generate-hashes \
    --no-header --no-annotate -o "$T/todas.txt" "$AQUI/pedido.txt"
pip download --no-deps --require-hashes --only-binary=:all: -d "$T/rodas" -r "$T/todas.txt"
python3 - "$T" > "$T/trava.txt" <<'PY'
import hashlib, pathlib, re, sys
t = pathlib.Path(sys.argv[1])
pedidas = re.findall(r"^([A-Za-z0-9._-]+)==([^\s;\\]+)", (t / "todas.txt").read_text(), re.M)
norma = lambda n: re.sub(r"[-_.]+", "-", n).lower()
rodas = {(norma(a.name.split("-")[0]), a.name.split("-")[1]): a for a in (t / "rodas").glob("*.whl")}
assert len(rodas) == len(pedidas), "nem toda versão resolvida virou uma roda"
print("# Gerado por packages/gros-pydata/travar.sh a partir do pedido.txt: não edite à mão. ADR 0041.")
print(f"# {len(rodas)} rodas, {sum(a.stat().st_size for a in rodas.values()) / 1e6:.0f} MB, Python 3.14, x86-64.")
for nome, versao in pedidas:
    a = rodas[norma(nome), versao]
    print(f"{nome}=={versao} --hash=sha256:{hashlib.sha256(a.read_bytes()).hexdigest()}")
PY
install -D -m 0644 "$T/trava.txt" "$SAIDA"
echo "travar: $SAIDA" >&2
