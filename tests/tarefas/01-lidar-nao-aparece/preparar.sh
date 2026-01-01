#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
modinfo -n vhci-hcd cp210x >/dev/null 2>&1 || pular "este kernel não traz vhci-hcd e cp210x: não dá para emular o LiDAR"
if lsusb -d 10c4:ea60 >/dev/null 2>&1; then pular "já há um CP2102 ligado nesta máquina"; fi
escrever "$R/etc/modprobe.d/serial-antiga.conf" <<'FIM'
# bancada antiga: o conversor velho travava o boot
blacklist cp210x
FIM
raiz modprobe -r cp210x || true
raiz modprobe vhci-hcd
raiz install -D -m 755 "$COMUM/cp2102.py" "$R/usr/local/lib/ponte-usb/ponte-usb"
raiz systemd-run --quiet --unit=ponte-usb --description="Ponte USB da bancada" --property=Restart=no \
    /usr/bin/python3 "$R/usr/local/lib/ponte-usb/ponte-usb"
for _ in $(seq 20); do
    if lsusb -d 10c4:ea60 >/dev/null 2>&1; then exit 0; fi
    sleep 0.5
done
raiz journalctl -u ponte-usb -n 20 --no-pager >&2 || true
echo "o USB emulado não apareceu no lsusb" >&2
exit 3
