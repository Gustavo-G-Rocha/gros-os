#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
[ -e "$ESTADO/criei" ] || exit 0
if instalado figlet; then raiz apt-get -yq purge figlet >/dev/null; fi
raiz systemctl disable --quiet --now painel-oficina.service 2>/dev/null || true
raiz rm -f "$R/etc/systemd/system/painel-oficina.service"
raiz systemctl daemon-reload
