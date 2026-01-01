#!/bin/bash
# Deixa num sistema em montagem o repositório local do GROS (ADR 0018 e 0024), para o `gros install` e o reinstalar
# funcionarem sem internet. Quem usa: o gancho gros-30 da ISO e as fumaças.
#
#   tools/repo-local.sh RAIZ [DIST]     RAIZ = raiz do sistema (chroot da montagem); DIST = dist/ deste repositório
#
# Entram os gros-*, os que compilamos (DIST/ros) e os programas de fornecedor (DIST/extras). Fica sem assinatura e com a
# fonte do apt desligada: a chave é de cada máquina, e nasce no primeiro boot (aptlocal.py iniciar).
set -euo pipefail
R="${1:?uso: $0 RAIZ [DIST]}"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
DIST="${2:-$RAIZ/dist}"
shopt -s nullglob
debs=("$DIST"/gros-*.deb "$DIST"/ros/*.deb "$DIST"/extras/*.deb)
[ ${#debs[@]} -gt 0 ] || { echo "repo-local: nenhum .deb em $DIST (rode 'make deb')" >&2; exit 1; }
rm -f "${R%/}/etc/apt/preferences.d/gros-local"         # de uma árvore montada antes do ADR 0018 novo
exec python3 -I "$RAIZ/packages/gros-repos/raiz/usr/lib/gros/repos/aptlocal.py" --raiz "$R" semear "${debs[@]}"
