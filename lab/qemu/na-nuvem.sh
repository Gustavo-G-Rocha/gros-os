#!/bin/bash
# O lado da máquina do GitHub nos testes de VM (ADR 0051). Quem chama é a ponte (preparar) e o lab/qemu/nuvem.py (o resto).
#
#   na-nuvem.sh preparar GB          confere KVM e memória e garante lugar para a ISO, que chega depois em $GROS_LAB/iso
#   na-nuvem.sh montar [--rapida]    monta a ISO Full do commit aqui mesmo, com tudo que ela leva, e a deixa em $GROS_LAB/iso.
#                                    --rapida: squashfs com pouca compressão, só para teste (o corte sai no relatório)
#                                    Os ganchos de lab/qemu/contornos entram só nesta ISO, e saem no relatório: desviam de
#                                    defeito conhecido que pararia a montagem enquanto o conserto não chega
#   na-nuvem.sh rodar [--seguir] [--minutos N] 'ROTEIRO' ['ROTEIRO' ...]
#                                    roda os roteiros de lab/vbox em ordem (lab/qemu/lote.py explica ROTEIRO e as opções) e
#                                    junta relatórios, capturas e logs em vm.tar.gz, na pasta atual
#   na-nuvem.sh montar-e-rodar [--rapida] MINUTOS [opções do rodar] 'ROTEIRO' ...
#                                    os dois; MINUTOS é o tempo da máquina, contado do começo da montagem
#
# A ISO leva programa fechado: ela, os .deb de terceiros e o disco da VM nunca saem desta máquina.
set -euo pipefail
cd "$(dirname "$0")/../.."
export GROS_LAB="${GROS_LAB:-/srv/gros-lab}" GROS_LAB_VM=qemu TZ=America/Sao_Paulo      # o fuso dá nome às pastas dos relatórios
RAM_MINIMA=6500      # MB no total: a VM de 4 GB, o QEMU e folga
DISCO_INSTALADO=45   # GB que o disco virtual de um GROS instalado chega a ocupar, com folga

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

# Uma etapa da montagem: a saída vai para $GROS_LAB/relatorios/montagem/<nome>.log, as linhas de andamento aparecem na hora (se a
# máquina morrer no meio, é o que resta) e o tempo entra na tabela do relatório
etapa() {
    local nome=$1 t0=$SECONDS rc=0; shift
    "$@" 2>&1 | tee "$MONTAGEM/$nome.log" | { grep --line-buffered -E '^(== |>> )' || true; } || rc=$?
    echo "| $nome | $(((SECONDS - t0 + 30) / 60)) min | $(livre_gb) GB |$([ $rc = 0 ] || echo " saiu $rc |")" >> "$MONTAGEM/tempos"
    echo "== $(date +%T) $nome: saiu $rc em $((SECONDS - t0)) s; $(livre_gb) GB livres"
    [ $rc = 0 ] || { tail -n 40 "$MONTAGEM/$nome.log"; return $rc; }
}

pacotes_vm() { sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends qemu-system-x86 qemu-utils ovmf; }

# O que o GROS compila, sempre no Ubuntu limpo: o gcc e as bibliotecas destas máquinas são x86-64-v3 (tools/ros-deb/LEIA-ME.md)
compilar() { sudo tests/base-chroot.sh && sudo tools/compilar-externos.sh && sudo make ros-deb-limpo; }

# Três vezes: são centenas de arquivos de uns quinze fornecedores, e o que já veio fica no cache
externos() { make externos || make externos || make externos; }

montar() {
    [ "${GITHUB_ACTIONS:-}" = true ] || { echo "montar é só para a máquina do GitHub: apaga programas dela"; exit 2; }
    local p compressao="a da ISO de verdade" t0=$SECONDS iso
    [ "${1:-}" != --rapida ] || { export GROS_SQUASH="-comp zstd -Xcompression-level 3"; compressao="CORTE --rapida: zstd nível 3, só para teste"; }
    MONTAGEM="$GROS_LAB/relatorios/montagem"
    mkdir -p "$MONTAGEM"; : > "$MONTAGEM/tempos"
    etapa pacotes-da-vm pacotes_vm
    etapa pacotes-do-gros make deb
    etapa baixar-externos externos & p=$!
    etapa compilar compilar || { wait $p; return 1; }
    wait $p
    sudo rm -rf build/ros-deb "$GROS_LAB/chroots"       # o que saiu deles está em dist/
    if compgen -G 'lab/qemu/contornos/*.sh' >/dev/null; then cp lab/qemu/contornos/*.sh iso/ganchos/; fi
    etapa iso bash forja/iso-github.sh full
    rm -f iso.log.gz
    mkdir -p "$GROS_LAB/iso"; mv gros-*.iso gros-*.sha256 "$GROS_LAB/iso/"
    iso=$(find "$GROS_LAB/iso" -maxdepth 1 -name '*.iso' | head -1)
    sudo rm -rf dist build
    {
        echo "# ISO montada nesta máquina"; echo
        echo "- Compressão: $compressao"
        echo "- ISO: $(basename "$iso"), $(du -BM --apparent-size "$iso" | cut -f1)B, em $(((SECONDS - t0) / 60)) min"
        sed -n 's/^# contorno:/- CONTORNO:/p' lab/qemu/contornos/*.sh 2>/dev/null || true
        sed -n 's/^medido em/- Medido em/p; s/^== sistema com/- Sistema com/p' "$MONTAGEM/iso.log"
        echo; echo "| Etapa | Tempo | Livre no fim |"; echo "|---|---|---|"; cat "$MONTAGEM/tempos"
        echo; sed -nE 's/^== ([0-9:]+ .*livres.*)/- \1/p; s/^(>> .*pronta.*)/- \1/p' "$MONTAGEM/iso.log"
    } | tee "$GROS_LAB/relatorios/montagem.md"
    rm "$MONTAGEM/tempos"
}

rodar() {
    local iso
    iso=$(find "$GROS_LAB/iso" -maxdepth 1 -name '*.iso' | head -1)
    [ -n "$iso" ] || { echo "não há ISO em $GROS_LAB/iso"; exit 1; }
    trap juntar EXIT
    case "$*" in *instalar-iso.py*) espaco "$DISCO_INSTALADO" ;; esac
    python3 lab/qemu/lote.py --iso "$iso" "$@"
}

montar_e_rodar() {
    local rapida=""
    [ "$1" != --rapida ] || { rapida=$1; shift; }
    local minutos=$1; shift
    trap juntar EXIT                            # se a montagem parar, os logs dela voltam
    preparar 0
    montar "$rapida"
    rodar --minutos $((minutos - SECONDS / 60)) "$@"
}

case "${1:-}" in
    preparar) preparar "${2:?quantos GB tem a ISO}" ;;
    montar) shift; montar "$@" ;;
    rodar) shift; rodar "$@" ;;
    montar-e-rodar) shift; montar_e_rodar "$@" ;;
    *) sed -n '2,17p' "$0"; exit 2 ;;
esac
