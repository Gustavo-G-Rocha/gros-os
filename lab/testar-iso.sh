#!/bin/bash
# Dá boot numa ISO do GROS em VM (QEMU) e tira capturas de tela — sem janela, sem tocar em disco real.
#
#   lab/testar-iso.sh <arquivo.iso> [bios|uefi] [--cpu MODELO] [--ram MB] [--tempo SEG] [--cada SEG] [--saida DIR]
#
# Usa KVM se /dev/kvm existir; senão emula por software (TCG), que é MUITO mais lento
# (desktop em ~10-20 min em vez de ~1 min). Exemplos:
#   lab/testar-iso.sh gros-lite.iso uefi
#   lab/testar-iso.sh gros-lite.iso bios --cpu IvyBridge --ram 8192     # imita o note B (sem AVX2)
set -euo pipefail

ISO="${1:?uso: testar-iso.sh <iso> [bios|uefi] [opções]}"; shift
FW="bios"; CPU=""; RAM=4096; TEMPO=1500; CADA=120; SAIDA=""
while [ $# -gt 0 ]; do
    case "$1" in
        bios|uefi) FW="$1"; shift ;;
        --cpu) CPU="$2"; shift 2 ;;
        --ram) RAM="$2"; shift 2 ;;
        --tempo) TEMPO="$2"; shift 2 ;;
        --cada) CADA="$2"; shift 2 ;;
        --saida) SAIDA="$2"; shift 2 ;;
        *) echo "opção desconhecida: $1" >&2; exit 2 ;;
    esac
done
[ -f "$ISO" ] || { echo "não achei $ISO" >&2; exit 1; }
SAIDA="${SAIDA:-$(dirname "$ISO")/teste-$FW${CPU:+-$CPU}}"
mkdir -p "$SAIDA"; rm -f "$SAIDA"/tela-*.png "$SAIDA"/mon.sock

ACEL=(-accel tcg,thread=multi); [ -w /dev/kvm ] && ACEL=(-enable-kvm)
[ -n "$CPU" ] || { [ -w /dev/kvm ] && CPU=host || CPU=max; }
ARGS=(-machine q35 "${ACEL[@]}" -cpu "$CPU" -smp 2 -m "$RAM" -cdrom "$ISO" -boot d
      -display none -vga std -nic none -serial "file:$SAIDA/serial.log"
      -monitor "unix:$SAIDA/mon.sock,server,nowait" -pidfile "$SAIDA/qemu.pid" -daemonize)
if [ "$FW" = uefi ]; then
    cp /usr/share/OVMF/OVMF_VARS_4M.fd "$SAIDA/vars.fd"
    ARGS+=(-drive "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd" -drive "if=pflash,format=raw,file=$SAIDA/vars.fd")
fi

echo ">> $FW · cpu=$CPU · ${RAM} MB · $([ -w /dev/kvm ] && echo KVM || echo 'TCG (emulação, lento)') · capturas em $SAIDA"
qemu-system-x86_64 "${ARGS[@]}"
trap 'kill "$(cat "$SAIDA/qemu.pid" 2>/dev/null)" 2>/dev/null || true' EXIT

monitor() { python3 - "$SAIDA/mon.sock" "$1" <<'EOF'
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); time.sleep(0.3); s.recv(65536)
s.sendall((sys.argv[2] + "\n").encode()); time.sleep(1.5)
try: sys.stdout.write(s.recv(65536).decode(errors="replace"))
except Exception: pass
EOF
}

n=0; inicio=$(date +%s)
while [ $(( $(date +%s) - inicio )) -lt "$TEMPO" ]; do
    sleep "$CADA"
    kill -0 "$(cat "$SAIDA/qemu.pid")" 2>/dev/null || { echo "a VM terminou sozinha"; break; }
    n=$((n + 1)); t=$(( $(date +%s) - inicio ))
    ppm="$SAIDA/tela.ppm"; png="$(printf '%s/tela-%02d-%04ds.png' "$SAIDA" "$n" "$t")"
    monitor "screendump $ppm" >/dev/null || true
    python3 - "$ppm" "$png" <<'EOF' || true
import sys
from PIL import Image
im = Image.open(sys.argv[1]); im.save(sys.argv[2])
cores = len(set(im.resize((160, 100)).getdata()))
print(f"   {sys.argv[2].rsplit('/', 1)[-1]}: {im.size[0]}x{im.size[1]}, {cores} cores distintas")
EOF
done
monitor "info status" | grep -i "VM status" || true
echo ">> fim. Veja as imagens em $SAIDA"
