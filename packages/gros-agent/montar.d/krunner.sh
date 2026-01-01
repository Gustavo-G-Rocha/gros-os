#!/bin/bash
# Terminal do Meta+C e runner do KRunner (ADR 0043). Chamado por tools/build-deb.sh: <dir-do-pacote> <raiz-do-repo>
set -euo pipefail
for x in terminal.py krunner-claude; do
    install -D -m 0755 "$2/agent/$x" "$1/usr/lib/gros/agent/$x"
done
