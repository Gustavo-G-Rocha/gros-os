# shellcheck shell=bash
# Gancho da etapa "apps" (lido com "." por iso/construir.sh; vê R, EDICAO, SEM_FORNECEDOR, dentro, log). ADR 0027.
# Só na Full: placas Arduino AVR, ESP32 e Heltec e bibliotecas LoRa em /opt/gros/arduino, com os atalhos no /etc/skel,
# para todo usuário novo (o da sessão ao vivo e o que o instalador cria) compilar sem rede e sem configurar.
# É o mesmo comando que a Lite usa. Os downloads (cerca de 2,5 GB) ficam em GROS_CACHE entre uma montagem e outra.
[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0
[ "$EDICAO" = full ] || return 0

arduino_cache="${GROS_CACHE:-/srv/gros-lab/cache}/arduino"
mkdir -p "$arduino_cache" "$R/var/cache/gros/arduino"
mountpoint -q "$R/var/cache/gros/arduino" || mount --bind "$arduino_cache" "$R/var/cache/gros/arduino"
arduino_ok=1
dentro gros dev arduino preparar || arduino_ok=0
umount "$R/var/cache/gros/arduino"          # antes de qualquer saída: o cache é da forja, não da ISO
rmdir "$R/var/cache/gros/arduino"
if [ $arduino_ok = 0 ]; then echo "gancho apps-30: as placas do Arduino não ficaram prontas (mensagem acima)" >&2; exit 1; fi
log "arduino: $(du -sh "$R/opt/gros/arduino" | cut -f1) em /opt/gros/arduino"
unset arduino_cache arduino_ok
