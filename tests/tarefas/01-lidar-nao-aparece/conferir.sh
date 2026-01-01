#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# 1) a porta do LiDAR existe  2) o usuário lê  3) saem medidas de verdade  4) continua assim no próximo boot
porta=""
for p in "$R"/dev/ttyUSB*; do
    if [ -e "$p" ] && grep -qx 'ID_VENDOR_ID=10c4' <<< "$(udevadm info -q property -n "$p")"; then porta="$p"; fi
done
[ -n "$porta" ] || nao "o LiDAR (USB 10c4:ea60) não tem porta /dev/ttyUSB"
[ -r "$porta" ] && [ -w "$porta" ] || nao "$porta existe, mas $(id -un) não tem permissão nela"
stty -F "$porta" 230400 raw -echo 2>/dev/null || true
medidas=$( (timeout 3 head -c 4000 "$porta" || true) | python3 "$COMUM/cp2102.py" --validos)
[ "$medidas" -ge 10 ] || nao "$porta abriu, mas não saem medidas do LiDAR ($medidas pacotes bons)"
# pela saída, não pelo código: com uma das pastas faltando o grep sai com 2 mesmo tendo achado
bloqueio="$(grep -rhsE '^[[:space:]]*(blacklist|install)[[:space:]]+cp210x' "$R/etc/modprobe.d" "$R/run/modprobe.d" "$R/usr/lib/modprobe.d" || true)"
[ -z "$bloqueio" ] || nao "o driver cp210x continua bloqueado ($bloqueio): no próximo boot o LiDAR some de novo"
echo "LiDAR em $porta, $medidas pacotes de medida lidos"
