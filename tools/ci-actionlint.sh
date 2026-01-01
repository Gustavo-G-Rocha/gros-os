#!/bin/bash
# Confere os workflows com o actionlint: versão fixada e sha256 conferido (ADR 0048). Com o shellcheck instalado, ele
# confere também os scripts dos passos. Uso: tools/ci-actionlint.sh [arquivo.yml...]
set -euo pipefail
VERSAO=1.7.12
SHA=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
cd "$(dirname "$0")/.."
bin="build/ferramentas/actionlint-$VERSAO"
if [ ! -x "$bin" ]; then
    t="$(mktemp -d)"; trap 'rm -rf "$t"' EXIT
    curl -fsSL --retry 3 -o "$t/a.tar.gz" \
        "https://github.com/rhysd/actionlint/releases/download/v$VERSAO/actionlint_${VERSAO}_linux_amd64.tar.gz"
    echo "$SHA  $t/a.tar.gz" | sha256sum -c --quiet
    tar -xzf "$t/a.tar.gz" -C "$t" actionlint
    install -D -m 0755 "$t/actionlint" "$bin"
fi
"$bin" -color=false "$@"
echo "actionlint $VERSAO: workflows sem erro"
