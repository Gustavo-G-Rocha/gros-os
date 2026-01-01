#!/bin/bash
# Gera a lista de programas que pedem processador novo, para o gros doctor (ADR 0045): montar.d <dir-do-pacote> <raiz-do-repo>.
set -euo pipefail
alvo="$1/usr/share/gros/processador.tsv"
python3 -B "$2/tools/checar-avx.py" --tsv-do-doctor "$alvo"
chmod 0644 "$alvo"
