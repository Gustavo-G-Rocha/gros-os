#!/bin/bash
# Gancho do tools/build-deb.sh: complementos do ROS (ADR 0049) — launch dos níveis 2 e 3 do TurtleBot 4, contêineres do
# ROS 2 Humble e Jazzy e o modelo de placa com micro-ROS.
# Uso: bash packages/gros-ros-lite/montar.d/70-complementos.sh <dir-do-pacote> <raiz-do-repo>
set -euo pipefail
d="$1"
raiz="$2"
install -D -m 0644 -t "$d/usr/share/gros/ros/perfis/nivel2" "$raiz"/ros/perfis/nivel2/*.py
install -D -m 0644 -t "$d/usr/share/gros/ros" "$raiz/ros/complementos/distrobox.ini"
install -D -m 0644 -t "$d/usr/share/gros/ros/micro-ros" "$raiz/ros/complementos/micro-ros/LEIA-ME.md"
install -D -m 0644 -t "$d/usr/share/gros/ros/micro-ros/gros_placa" "$raiz"/ros/complementos/micro-ros/gros_placa/*
install -D -m 0755 -t "$d/usr/lib/gros/ros" "$raiz/ros/complementos/antigo"
