#!/bin/bash
# Instala os .deb do construir.sh noutro Ubuntu 26.04 limpo (podman, sem root) e roda a fumaça da CI; depois instala cada
# pacote pedido. Uso: tools/conteiner/testar.sh <commit> <pasta-dos-deb> [pacote...]
set -euo pipefail
cd "$(dirname "$0")/../.."
commit="$(git rev-parse --verify "$1^{commit}")"
debs="$(cd "$2" && pwd)"
shift 2
imagem="$(tools/conteiner/imagem.sh limpo "$commit")"
t="$(mktemp -d)"
trap 'rm -rf "$t"' EXIT
git archive "$commit" tests tools/conteiner | tar -x -C "$t"
mkdir "$t/dist"
cp "$debs"/*.deb "$debs/Packages" "$t/dist/"
# a+rX: a pasta do mktemp é 0700, e lá dentro quem lê os .deb é o usuário _apt
tar -c --mode=a+rX -C "$t" . | podman run --rm -i --replace --name gros-distro-testar --cgroups=disabled "$imagem" \
    bash -c 'mkdir /gros && cd /gros && tar -x --no-same-owner && exec bash tools/conteiner/dentro-testar.sh "$@"' _ "$@"
