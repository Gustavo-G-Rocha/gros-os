#!/bin/bash
# Instala um pacote do R (o único em $FONTES) do jeito que o R o carrega. Serve a todo r-cran-* de externos/.
# Chamado por tools/externos.py, no chroot de compilação, com FONTES (pasta atual), DESTINO e SOURCE_DATE_EPOCH.
set -euo pipefail
nome="$(sed -n 's/^Package: *//p' ./*/DESCRIPTION)"
mkdir ../biblioteca
# a data fixa deixa o .deb igual a cada montagem
R CMD INSTALL --library="$PWD/../biblioteca" \
    --built-timestamp="$(date -u -d "@$SOURCE_DATE_EPOCH" '+%F %T UTC')" "$nome"
cp -a "../biblioteca/$nome/." "$DESTINO/"
