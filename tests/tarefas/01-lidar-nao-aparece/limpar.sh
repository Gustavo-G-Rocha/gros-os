#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
raiz systemctl stop ponte-usb 2>/dev/null || true
raiz rm -rf "$R/etc/modprobe.d/serial-antiga.conf" "$R/usr/local/lib/ponte-usb"
raiz modprobe -r cp210x 2>/dev/null || true
