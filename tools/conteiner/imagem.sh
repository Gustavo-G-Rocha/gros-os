#!/bin/bash
# Garante a imagem <limpo|construir> do tools/conteiner/Containerfile de um commit e escreve o nome dela.
# Refeita quando a receita ou as dependências mudam e uma vez por mês (o que o apt instala nela envelhece).
# Uso: tools/conteiner/imagem.sh limpo|construir <commit>
set -euo pipefail
cd "$(dirname "$0")/../.."
alvo="$1" commit="$2"
[ "$(id -u)" != 0 ] || { echo "rode sem root: o contêiner isola porque o root de dentro não é o de fora" >&2; exit 1; }
command -v podman >/dev/null || { echo "falta o podman (rode: gros distro preparar)" >&2; exit 1; }
t="$(mktemp -d)"
trap 'rm -rf "$t"' EXIT
git archive "$commit" tools/conteiner tools/ci-dependencias.sh | tar -x -C "$t"
nome="localhost/gros-$alvo:$(cat "$t/tools/conteiner/Containerfile" "$t/tools/ci-dependencias.sh" | sha256sum | cut -c1-12)-$(date +%Y%m)"
if ! podman image exists "$nome"; then
    echo ">> montando a imagem $nome (só na primeira vez no mês)" >&2
    podman build -q --target "$alvo" -t "$nome" -f "$t/tools/conteiner/Containerfile" "$t" >&2
fi
echo "$nome"
