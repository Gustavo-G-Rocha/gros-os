#!/bin/bash
# Monta o "CD" que o lab/vbox/caso-fase1.py põe na VM do Kubuntu: o repositório APT sem assinatura e o git do gros-os.
# (A VM não enxerga o PC por pasta compartilhada; um CD virtual ela enxerga.) Roda no Linux, no commit atual, depois de
#
#   make deb && sudo tools/completar-dist.sh          (o GROS inteiro pede o dist/ros e o dist/extras)
#
# Numa máquina do GitHub quem faz tudo isso, e o portão em seguida, é o lab/qemu/fase1.sh.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SAIDA="${1:-$RAIZ/build/gros-fase1-midia.iso}"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
"$RAIZ/tools/repo-apt.sh" --sem-assinatura --incluir ros,extras --saida "$T/cd/apt"
git -C "$RAIZ" archive --prefix=gros-os/ HEAD | tar -x -C "$T/cd"
git -C "$RAIZ" log -1 --format='%h %s' > "$T/cd/commit"
mkdir -p "$(dirname "$SAIDA")"; rm -f "$SAIDA"
xorriso -as mkisofs -quiet -r -J -joliet-long -V GROS_FASE1 -o "$SAIDA" "$T/cd"
echo "$SAIDA ($(du -h "$SAIDA" | cut -f1), $(cat "$T/cd/commit"))"
