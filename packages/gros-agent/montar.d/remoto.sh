#!/bin/bash
# gros agent remote (ADR 0029). A unidade gros-remote.service vem em raiz/ e NÃO ganha link em .wants: quem liga é o dono.
set -euo pipefail
install -D -m 0644 "$2/agent/remoto.py" "$1/usr/lib/gros/agent/remoto.py"
