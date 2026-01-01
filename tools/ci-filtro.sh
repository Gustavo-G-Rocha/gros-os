#!/bin/bash
# Diz quais jobs da CI um PR precisa, pelos arquivos que ele mexe (ADR 0048). Escreve "job=true|false" na saída e
# no $GITHUB_OUTPUT.
#
#   tools/ci-filtro.sh                     na CI: compara o PR com a base (o commit de junção que o GitHub cria)
#   tools/ci-filtro.sh --arquivos A B...   só responde para estes caminhos
#
# Fora de PR roda tudo. Caminho que nenhuma regra conhece também roda tudo: regra que falta nunca vira teste pulado.
# O job "testes" não passa por aqui: roda sempre.
set -euo pipefail
JOBS=(pacotes fumaca agente corpus iso)
declare -A R
for j in "${JOBS[@]}"; do R[$j]=false; done
liga() { for j in "$@"; do R[$j]=true; done; }

if [ "${1:-}" = --arquivos ]; then
    shift; ARQUIVOS=("$@")
elif [ "${GITHUB_EVENT_NAME:-}" = pull_request ] && git rev-parse -q --verify 'HEAD^2' >/dev/null; then
    mapfile -d '' -t ARQUIVOS < <(git diff --name-only --no-renames -z 'HEAD^1' HEAD)
else
    ARQUIVOS=(.github/tudo)
fi

for a in "${ARQUIVOS[@]}"; do
    case "$a" in
        # guias e dados que só o pytest lê
        docs/*|lab/*|forja/*|CLAUDE.md|README.md|STATUS.md|mime/LEIA-ME.md) ;;
        iso/*)                                          liga iso ;;
        mime/*|packages/gros-mime/*|packages/gros-desktop/*|tools/checar-mime.py|tests/corpus-*|tests/validar-corpus.py)
                                                        liga pacotes corpus fumaca ;;
        agent/*|packages/gros-agent/*|packages/gros-mcp/*|tests/fumaca-agente*|tests/perigosos.txt)
                                                        liga pacotes agente fumaca ;;
        theme/*|packages/gros-theme/*|tests/fumaca-chroot.sh)
                                                        liga pacotes fumaca ;;
        # o comando gros está dentro das três instalações
        tools/gros/*|packages/gros-core/*)              liga pacotes fumaca agente corpus ;;
        packages/*|ros/*|externos/*|tools/externos.py|tools/ros-deb/*|tools/repo-apt.sh|tools/repo-local.sh|tests/lintian-ignorar.txt)
                                                        liga pacotes fumaca ;;
        tests/base-chroot.sh)                            liga "${JOBS[@]}" ;;
        tests/*)                                        ;;
        *)                                              liga "${JOBS[@]}" ;;
    esac
done
for j in "${JOBS[@]}"; do
    echo "$j=${R[$j]}"
    if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "$j=${R[$j]}" >> "$GITHUB_OUTPUT"; fi
done
