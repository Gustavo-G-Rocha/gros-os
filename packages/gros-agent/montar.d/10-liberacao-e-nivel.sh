#!/bin/bash
# Módulos do `gros agent pendencias|liberar|resolver` e do `gros agent level` (ADR 0038).
set -euo pipefail
for m in pendencias.py nivel.py; do
    install -D -m 0644 "$2/agent/$m" "$1/usr/lib/gros/agent/$m"
done
