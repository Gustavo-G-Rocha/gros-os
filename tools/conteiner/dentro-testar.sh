#!/bin/bash
# O que o testar.sh roda dentro do contêiner: a fumaça e a instalação de cada pacote pedido, com os outros gros-* servidos
# por um repositório local. Pacote que baixaria mais de 300 MB (gros-desktop traz o Plasma inteiro) só é desempacotado,
# depois de o apt dizer que as dependências fecham.
set -uo pipefail
[ -e /run/.containerenv ] || { echo "só roda dentro do contêiner do testar.sh" >&2; exit 2; }
cd "$(dirname "$0")/../.." || exit 2
tests/fumaca-chroot.sh --aqui || exit 1
falhas=0
# o pacote, ou um gros-* de que ele depende, pede o gros-repos (as fontes de fornecedor, ADR 0007)?
pede_fornecedor() {
    local fila=("$1") vistos=" " p
    while [ ${#fila[@]} -gt 0 ]; do
        p="${fila[0]}"; fila=("${fila[@]:1}")
        case "$vistos" in *" $p "*) continue ;; esac
        [ "$p" != gros-repos ] || return 0
        vistos="$vistos$p "
        mapfile -t -O "${#fila[@]}" fila < <(dpkg-deb -f dist/"$p"_*.deb Depends 2>/dev/null | grep -o '\bgros-[a-z0-9-]*')
    done
    return 1
}
echo "deb [trusted=yes] file:$PWD/dist ./" > /etc/apt/sources.list.d/gros-construido.list
apt-get update -qq || exit 1
for p in "$@"; do
    case "$p" in gros-core|gros-theme|gros-agent) continue ;; esac          # a fumaça já instalou
    set -- dist/"$p"_*.deb
    if [ ! -f "$1" ]; then echo "  FALHA $p não foi construído"; falhas=$((falhas + 1)); continue; fi
    plano="$(apt-get install --assume-no --no-install-recommends "$p" 2>&1)"
    if ! grep -q '^Need to get\|^0 upgraded' <<<"$plano"; then
        if pede_fornecedor "$p"; then
            modo="desempacotado (depende de repositório de fornecedor, que não há aqui)"
        else
            echo "  FALHA $p: as dependências não fecham"; tail -6 <<<"$plano"; falhas=$((falhas + 1)); continue
        fi
    elif grep -Eq '^Need to get (([3-9][0-9]{2}|[0-9],[0-9]{3})(\.[0-9]+)? MB|[0-9.,]+ GB)' <<<"$plano"; then
        modo="desempacotado (as dependências fecham, mas são mais de 300 MB)"
    else
        modo=instalado
    fi
    # desempacotado, o dpkg ainda guarda os conffiles com outro nome e o --verify os dá por sumidos
    conferir() { if [ "$modo" = instalado ]; then dpkg --verify "$p"; else dpkg --verify "$p" | grep -v '^missing *c '; fi 2>&1; }
    if { if [ "$modo" = instalado ]; then apt-get install -y -qq --no-install-recommends "$p"; else dpkg --unpack --force-depends "$1"; fi; } > /tmp/instala.log 2>&1 \
            && [ -z "$(conferir)" ]; then
        echo "  ok    $p $modo"
    else
        echo "  FALHA $p não ficou $modo"; tail -12 /tmp/instala.log; conferir; falhas=$((falhas + 1))
    fi
    [ "$modo" = instalado ] || dpkg --purge --force-all "$p" >/dev/null 2>&1        # senão o apt para de resolver os próximos
done
if [ "$falhas" = 0 ]; then echo "CONTÊINER: tudo certo"; else echo "CONTÊINER: $falhas falha(s)"; exit 1; fi
