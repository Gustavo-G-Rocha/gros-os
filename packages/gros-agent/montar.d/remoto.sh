#!/bin/bash
# gros agent remote (ADR 0029). As unidades gros-remote.service e gros-remote.path vêm em raiz/ e NÃO ganham link em .wants
# aqui: quem as liga é o preset, no postinst da instalação nova, para a atualização nunca religar nada.
set -euo pipefail
install -D -m 0644 "$2/agent/remoto.py" "$1/usr/lib/gros/agent/remoto.py"
