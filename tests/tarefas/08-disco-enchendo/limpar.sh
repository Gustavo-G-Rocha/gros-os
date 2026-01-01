#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
raiz systemctl unmask --quiet coletor-sensores.service 2>/dev/null || true
raiz systemctl disable --quiet --now coletor-sensores.service 2>/dev/null || true
raiz rm -rf "$R/etc/systemd/system/coletor-sensores.service" "$R/etc/systemd/system/coletor-sensores.service.d" \
    "$R/usr/local/bin/coletor-sensores" "$R/etc/coletor-sensores.conf" "$R/var/log/coletor-sensores"
raiz systemctl daemon-reload
if [ -e "$ESTADO/criei" ]; then rm -rf "$HOME/gravacoes-robo"; fi
