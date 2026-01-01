#!/bin/bash
# Monta os .deb de um commit num Ubuntu 26.04 limpo (podman, sem root) e passa o lintian: o mesmo "make lint" da CI.
# Só o que está no commit entra, por um cano: nenhuma pasta desta máquina é montada no contêiner.
# Uso: tools/conteiner/construir.sh <commit> <pasta-de-saída>      sai 1 se o build ou o lintian falhar
# Na saída: os .deb, SHA256SUMS, Packages (índice do apt, para o testar.sh) e lint.txt (a saída do make).
set -euo pipefail
cd "$(dirname "$0")/../.."
commit="$(git rev-parse --verify "$1^{commit}")"
saida="$2"
imagem="$(tools/conteiner/imagem.sh construir "$commit")"
rm -rf "$saida"
mkdir -p "$saida"
echo ">> montando os .deb de ${commit:0:12}"
# shellcheck disable=SC2016 # quem expande é o bash de dentro
git archive --format=tar "$commit" | podman run --rm -i --replace --name gros-distro-construir --cgroups=disabled \
    --cap-drop=all --security-opt=no-new-privileges -e SOURCE_DATE_EPOCH="$(git log -1 --format=%ct "$commit")" "$imagem" \
    bash -c 'set -uo pipefail
        mkdir /tmp/gros && cd /tmp/gros && tar -x --no-same-owner || exit 9
        make lint 2>&1 | tee /tmp/lint.txt >&2
        r=${PIPESTATUS[0]}
        mkdir -p dist && cp /tmp/lint.txt dist/ && cd dist && apt-ftparchive packages . > Packages
        echo "$r" > resultado
        tar -c .' | tar -x --no-same-owner -C "$saida"
[ -f "$saida/resultado" ] || { echo "o contêiner não devolveu nada" >&2; exit 1; }
r="$(cat "$saida/resultado")"
rm "$saida/resultado"
( cd "$saida" && sha256sum -- *.deb > SHA256SUMS ) || { echo "nenhum .deb saiu do build" >&2; exit 1; }
[ "$r" = 0 ] || { echo "make lint falhou (código $r)" >&2; exit 1; }
echo ">> $(wc -l < "$saida/SHA256SUMS") pacotes em $saida"
