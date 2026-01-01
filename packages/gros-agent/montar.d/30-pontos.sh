#!/bin/bash
# Pontos de restauração do agente e a janela da senha do sudo: 30-pontos.sh <dir-do-pacote> <raiz-do-repo>.
set -euo pipefail
install -D -m 0644 "$2/agent/pontos.py" "$1/usr/lib/gros/agent/pontos.py"
for x in snapshot-criar snapshot-limpeza pedir-senha; do
    install -D -m 0755 "$2/agent/$x" "$1/usr/lib/gros/agent/$x"
done
