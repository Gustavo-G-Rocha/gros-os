#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
raiz systemctl unmask --quiet estacao-base.service 2>/dev/null || true
raiz systemctl disable --quiet --now estacao-base.service 2>/dev/null || true
raiz rm -rf "$R/etc/systemd/system/estacao-base.service" "$R/etc/systemd/system/estacao-base.service.d" \
    "$R/usr/local/bin/estacao-base" "$R/etc/estacao-base.conf" "$R/usr/local/share/estacao-base"
raiz systemctl daemon-reload
raiz systemctl reset-failed estacao-base.service 2>/dev/null || true
