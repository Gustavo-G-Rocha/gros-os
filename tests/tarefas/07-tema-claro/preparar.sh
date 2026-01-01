#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
command -v kreadconfig6 >/dev/null || pular "esta máquina não tem o Plasma"
[ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ] || pular "sem sessão do Plasma aberta"
kreadconfig6 --file kdeglobals --group General --key ColorScheme > "$ESTADO/esquema"
gros theme dark >/dev/null
