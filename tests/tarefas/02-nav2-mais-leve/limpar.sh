#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
if [ -e "$ESTADO/criei" ]; then rm -rf "$HOME/ros_ws/entregador"; rmdir "$HOME/ros_ws" 2>/dev/null || true; fi
