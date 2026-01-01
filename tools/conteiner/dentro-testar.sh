#!/bin/bash
# O que o testar.sh roda dentro do contêiner: a fumaça e a instalação de cada pacote pedido, com os outros gros-* servidos
# por um repositório local. Pacote que baixaria mais de 300 MB (gros-desktop traz o Plasma inteiro) só é desempacotado,
# depois de o apt dizer que as dependências fecham.
set -uo pipefail
[ -e /run/.containerenv ] || { echo "só roda dentro do contêiner do testar.sh" >&2; exit 2; }
cd "$(dirname "$0")/../.." || exit 2
tests/fumaca-chroot.sh --aqui || exit 1
falhas=0
echo "deb [trusted=yes] file:$PWD/dist ./" > /etc/apt/sources.list.d/gros-construido.list
apt-get update -qq || exit 1
for p in "$@"; do
    case "$p" in gros-core|gros-theme|gros-agent) continue ;; esac          # a fumaça já instalou
    set -- dist/"$p"_*.deb
    if [ ! -f "$1" ]; then echo "  FALHA $p não foi construído"; falhas=$((falhas + 1)); continue; fi
    plano="$(apt-get install --assume-no --no-install-recommends "$p" 2>&1)"
    if ! grep -q '^Need to get\|^0 upgraded' <<<"$plano"; then
        if dpkg-deb -f "$1" Depends | grep -q '\bgros-repos\b'; then
            modo="desempacotado (depende de repositório de fornecedor, que não há aqui)"
        else
            echo "  FALHA $p: as dependências não fecham"; tail -6 <<<"$plano"; falhas=$((falhas + 1)); continue
        fi
    elif grep -Eq '^Need to get (([3-9][0-9]{2}|[0-9],[0-9]{3})(\.[0-9]+)? MB|[0-9.,]+ GB)' <<<"$plano"; then
        modo="desempacotado (as dependências fecham, mas são mais de 300 MB)"
    else
        modo=instalado
    fi
    if { if [ "$modo" = instalado ]; then apt-get install -y -qq --no-install-recommends "$p"; else dpkg --unpack --force-depends "$1"; fi; } > /tmp/instala.log 2>&1 \
            && [ -z "$(dpkg --verify "$p" 2>&1)" ]; then
        echo "  ok    $p $modo"
    else
        echo "  FALHA $p não ficou $modo"; tail -12 /tmp/instala.log; dpkg --verify "$p"; falhas=$((falhas + 1))
    fi
    [ "$modo" = instalado ] || dpkg --purge --force-all "$p" >/dev/null 2>&1        # senão o apt para de resolver os próximos
done
if [ "$falhas" = 0 ]; then echo "CONTÊINER: tudo certo"; else echo "CONTÊINER: $falhas falha(s)"; exit 1; fi
