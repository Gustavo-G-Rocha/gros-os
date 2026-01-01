#!/bin/bash
# O lado da máquina do GitHub nos testes de VM (ADR 0051). Quem chama é a ponte (preparar) e o lab/qemu/nuvem.py (rodar).
#
#   na-nuvem.sh preparar GB                  confere KVM e memória e garante lugar para a ISO, que chega depois em $GROS_LAB/iso
#   na-nuvem.sh rodar 'ROTEIRO' ['ROTEIRO']  roda os roteiros de lab/vbox em ordem, parando no primeiro que falhar, e junta
#                                            relatórios, capturas e logs em vm.tar.gz, na pasta atual
#
# ROTEIRO é a linha de comando do roteiro, a partir do nome dele. A palavra ISO vira o caminho da ISO baixada e SAIDA, no
# começo de uma palavra, a pasta dos relatórios:   'instalar-iso.py ISO --nome inst --manter'  'caso-mcp.py --vm inst --saida SAIDA/mcp'
set -euo pipefail
cd "$(dirname "$0")/../.."
export GROS_LAB="${GROS_LAB:-/srv/gros-lab}" GROS_LAB_VM=qemu TZ=America/Sao_Paulo      # o fuso dá nome às pastas dos relatórios
RAM_MINIMA=6500      # MB no total: a VM de 4 GB, o QEMU e folga
DISCO_INSTALADO=16   # GB que o disco virtual de um GROS instalado chega a ocupar, com folga

livre_gb() { df -BG --output=avail "$GROS_LAB" | tail -1 | tr -dc 0-9; }

# Garante N GB livres, apagando só o que precisar dos programas que vêm de fábrica nas máquinas do GitHub e VM nenhuma usa.
# Apagar tudo de uma vez levava 3 minutos, e o boot da ISO não precisa de nada disso.
espaco() {
    local d
    for d in /usr/local/lib/android /usr/share/dotnet /usr/share/swift /usr/local/.ghcup /opt/hostedtoolcache; do
        [ "$(livre_gb)" -lt "$1" ] || break
        [ "${GITHUB_ACTIONS:-}" = true ] || break       # fora de lá, os programas são de alguém
        echo "apagando $d ($(livre_gb) GB livres, preciso de $1)"; sudo rm -rf "$d"
    done
    [ "$(livre_gb)" -ge "$1" ] || { echo "disco: preciso de $1 GB livres e só há $(livre_gb)"; exit 1; }
}

preparar() {
    local ram; ram=$(awk '/^MemTotal/{print int($2/1024)}' /proc/meminfo)
    [ "$ram" -ge "$RAM_MINIMA" ] || { echo "esta máquina tem $ram MB de memória, e a VM precisa de $RAM_MINIMA"; exit 1; }
    [ -e /dev/kvm ] || { echo "esta máquina não tem /dev/kvm: aqui não dá para rodar VM"; exit 1; }
    sudo chmod 666 /dev/kvm
    mkdir -p "$GROS_LAB/iso"
    espaco $(($1 + 3))
}

juntar() {
    local d n f
    for d in "$GROS_LAB"/vms/*/; do             # VM que ficou de pé (roteiro com --manter, ou que caiu no meio)
        [ -d "$d" ] || continue
        n="$GROS_LAB/relatorios/sobras/$(basename "$d")"; mkdir -p "$n"
        for f in vm.json serial.log qemu.log; do [ ! -e "$d$f" ] || cp "$d$f" "$n/"; done
    done
    mkdir -p "$GROS_LAB/relatorios"
    tar -czf vm.tar.gz -C "$GROS_LAB" relatorios
}

rodar() {
    local iso linha partes p i rc=0 t0
    iso=$(find "$GROS_LAB/iso" -maxdepth 1 -name '*.iso' | head -1)
    [ -n "$iso" ] || { echo "não há ISO em $GROS_LAB/iso"; exit 1; }
    trap juntar EXIT
    case "$*" in *instalar-iso.py*) espaco "$DISCO_INSTALADO" ;; esac
    for linha in "$@"; do
        eval "partes=($linha)"                  # respeita as aspas da linha, que é nossa
        for i in "${!partes[@]}"; do
            p=${partes[$i]}
            [ "$p" != ISO ] || p=$iso
            partes[i]=${p/#SAIDA/$GROS_LAB/relatorios}
        done
        echo "=== $linha"; t0=$SECONDS
        python3 "lab/vbox/${partes[0]}" "${partes[@]:1}" || rc=$?
        echo "=== saiu $rc em $((SECONDS - t0)) s; $(livre_gb) GB livres"
        [ "$rc" = 0 ] || break                  # o que vem depois parte do que este deixou pronto, e cada minuto é cobrado
    done
    return "$rc"
}

case "${1:-}" in
    preparar) preparar "${2:?quantos GB tem a ISO}" ;;
    rodar) shift; rodar "$@" ;;
    *) sed -n '2,11p' "$0"; exit 2 ;;
esac
