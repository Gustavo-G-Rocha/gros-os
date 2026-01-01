#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
if instalado robo-oficina; then raiz apt-get -yq purge robo-oficina >/dev/null; fi
raiz rm -rf "$R/srv/repo-oficina" "$R/etc/apt/sources.list.d/robo-oficina.sources"
