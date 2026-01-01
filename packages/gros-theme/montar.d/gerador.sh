#!/bin/bash
# Leva o gerador de cores para o sistema instalado: a ferramenta tema_token do gros-mcp troca uma cor só na conta do usuário
# (ADR 0036). Uso: gerador.sh <dir-do-pacote> <raiz-do-repo>
# O aplicativos.py entra quando existir: o gerar.py o importa. O identidade.py (logo, boot, login) não vai: não é usado lá.
set -euo pipefail
d="$1/usr/lib/gros/theme"
install -D -m 0755 "$2/theme/gerar.py" "$d/gerar.py"
if [ -f "$2/theme/aplicativos.py" ]; then install -m 0644 "$2/theme/aplicativos.py" "$d/aplicativos.py"; fi
