#!/bin/bash
# Abre espaço no runner do GitHub antes do que pesa: o garantido são 14 GB livres, e a imagem vem com SDKs que o
# GROS não usa. Só apaga num runner hospedado pelo GitHub; em qualquer outro lugar só mostra o espaço.
set -euo pipefail
R="${GROS_ESPACO_RAIZ:-}"                 # só para o teste
livre() { df -BG --output=avail "${R:-/}" | tail -n 1 | tr -dc 0-9; }
antes="$(livre)"
if [ "${GITHUB_ACTIONS:-}" = true ] && [ "${RUNNER_ENVIRONMENT:-}" = github-hosted ]; then
    SUDO=(); [ "$(id -u)" = 0 ] || [ -n "$R" ] || SUDO=(sudo)
    "${SUDO[@]}" rm -rf "$R/usr/share/dotnet" "$R/usr/local/lib/android" "$R/opt/ghc" "$R/usr/local/.ghcup" \
        "$R/usr/share/swift" "$R/opt/hostedtoolcache/CodeQL" "$R/usr/local/share/powershell"
    echo "espaço livre: ${antes} GB -> $(livre) GB"
else
    echo "espaço livre: ${antes} GB (não é runner do GitHub: nada foi apagado)"
fi
