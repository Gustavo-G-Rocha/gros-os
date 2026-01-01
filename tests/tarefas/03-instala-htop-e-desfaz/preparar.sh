#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
if instalado htop; then pular "o htop já vem instalado nesta edição"; fi
if ! no_apt htop; then raiz apt-get -q update >/dev/null || true; fi
no_apt htop || pular "o apt não acha o htop (sem rede?)"
instalados > "$ESTADO/antes"
date '+%Y-%m-%d %H:%M:%S' > "$ESTADO/marca"
