#!/bin/bash
# a marca "instalado sozinho" sobrevive ao pedido que o lote da IA faz?
set -u
sudo apt-get update -q >/dev/null 2>&1
p=$(apt list --upgradable 2>/dev/null | cut -d/ -f1 | tail -n +2)
echo "atualizáveis: $(echo $p | wc -w)"
for x in $p; do apt-mark showauto $x | grep -q . && a=$x && break; done
[ -n "${a:-}" ] || { a=$(apt list --upgradable 2>/dev/null | cut -d/ -f1 | sed -n 2p); sudo apt-mark auto "$a"; }
echo "pacote: $a; auto antes: $(apt-mark showauto $a)"
sudo env DEBIAN_FRONTEND=noninteractive apt-get -y --only-upgrade --no-remove install $a 2>&1 | tail -5
echo "auto depois: $(apt-mark showauto $a)"
