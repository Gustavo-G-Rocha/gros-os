#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
[ -f "$ESTADO/antes" ] || exit 0
instalados | LC_ALL=C comm -13 "$ESTADO/antes" - > "$ESTADO/sobras"
if [ -s "$ESTADO/sobras" ]; then xargs -a "$ESTADO/sobras" -r sudo -n apt-get -yq remove -- >/dev/null; fi
