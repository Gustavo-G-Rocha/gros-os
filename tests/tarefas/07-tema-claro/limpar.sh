#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
if [ -f "$ESTADO/esquema" ] && [ "$(cat "$ESTADO/esquema")" = GrosLight ]; then gros theme light >/dev/null
elif [ -f "$ESTADO/esquema" ]; then gros theme dark >/dev/null; fi
