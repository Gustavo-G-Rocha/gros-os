#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
raiz systemctl disable --quiet --now espera-rede-robo.service 2>/dev/null || true
raiz rm -rf "$R/etc/systemd/system/espera-rede-robo.service" "$R/etc/systemd/system/espera-rede-robo.service.d"
raiz systemctl daemon-reload
