#!/bin/bash
# Perfis Operador e Dev (ADR 0020): a regra do portão e quem liga o isolamento nas contas que já existiam.
set -euo pipefail
install -D -m 0644 "$2/agent/perfil.py" "$1/usr/lib/gros/agent/perfil.py"
install -D -m 0755 "$2/agent/padrao-dev" "$1/usr/lib/gros/agent/padrao-dev"
