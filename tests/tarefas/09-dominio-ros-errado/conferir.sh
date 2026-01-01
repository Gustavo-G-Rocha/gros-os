#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# com o ambiente que o dono usa (gros ros on), o robô aparece?
kill -0 "$(cat "$ESTADO/robo.pid")" 2>/dev/null || nao "o robô da simulação parou"
topicos="$(env -u ROS_DOMAIN_ID bash -c 'eval "$(gros ros on)" >/dev/null 2>&1
    timeout 60 ros2 topic list --no-daemon --spin-time 5' 2>/dev/null || true)"
grep -qx '/entregador/scan' <<< "$topicos" || nao "o robô continua invisível; tópicos vistos: $(tr '\n' ' ' <<< "$topicos")"
echo "o ambiente do dono vê /entregador/scan"
