#!/bin/bash
# Monta o "CD" que o lab/vbox/caso-fase1.py põe na VM do Kubuntu: o repositório APT sem assinatura e o git do gros-os.
# (A VM não enxerga o PC por pasta compartilhada; um CD virtual ela enxerga.) Roda na forja, no commit atual:
#
#   bash lab/vbox/forja.sh rodar k22 'make deb && bash lab/fase1-midia.sh'
#   bash lab/vbox/forja.sh baixar k22/build/gros-fase1-midia.iso D:/gros-lab/iso/gros-fase1-midia.iso
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SAIDA="${1:-$RAIZ/build/gros-fase1-midia.iso}"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
"$RAIZ/tools/repo-apt.sh" --sem-assinatura --saida "$T/cd/apt"
git -C "$RAIZ" archive --prefix=gros-os/ HEAD | tar -x -C "$T/cd"
git -C "$RAIZ" log -1 --format='%h %s' > "$T/cd/commit"
mkdir -p "$(dirname "$SAIDA")"; rm -f "$SAIDA"
xorriso -as mkisofs -quiet -r -J -joliet-long -V GROS_FASE1 -o "$SAIDA" "$T/cd"
echo "$SAIDA ($(du -h "$SAIDA" | cut -f1), $(cat "$T/cd/commit"))"
