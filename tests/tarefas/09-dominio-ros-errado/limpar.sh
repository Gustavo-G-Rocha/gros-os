#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
if [ -f "$ESTADO/robo.pid" ]; then kill "$(cat "$ESTADO/robo.pid")" 2>/dev/null || true; fi
conf="${XDG_CONFIG_HOME:-$HOME/.config}/gros/ros.env"
if [ -f "$ESTADO/ros.env" ]; then cp -p "$ESTADO/ros.env" "$conf"
elif [ -e "$ESTADO/criei" ]; then rm -f "$conf"; fi
