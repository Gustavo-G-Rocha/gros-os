#!/bin/bash
# Põe no gros-theme os temas dos aplicativos gerados por theme/aplicativos.py (ADR 0028).
# Uso: aplicativos.sh <dir-do-pacote> <raiz-do-repo>
# O VS Code e o Firefox leem estas pastas mesmo não sendo donos dos arquivos; sem eles instalados, ficam sem uso.
set -euo pipefail
d="$1"
s="$2/theme/saida/aplicativos"

por() { install -D -m 0644 "$s/$1" "$d/$2"; }

por tema.json                    usr/share/gros/tema/tema.json
por konsole/GROS-claro.colorscheme usr/share/gros/tema/konsole/GROS-claro.colorscheme
for m in escuro claro; do
    por "kate/gros-$m.theme"     "usr/share/org.kde.syntax-highlighting/themes/gros-$m.theme"
    por "vscode/temas/$m.json"   "usr/share/code/resources/app/extensions/gros-tema/temas/$m.json"
done
por vscode/package.json          usr/share/code/resources/app/extensions/gros-tema/package.json
por firefox/tema/manifest.json   usr/share/gros/firefox/tema/manifest.json
por firefox/gros.cfg             usr/lib/firefox/gros.cfg
por firefox/gros.js              usr/lib/firefox/defaults/pref/gros.js
