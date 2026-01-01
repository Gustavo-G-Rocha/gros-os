#!/bin/bash
# Gancho de montagem do gros-ros-lite: 50-ajudantes-mcp.sh <dir-do-pacote> <raiz-do-repo>.
# Leva o gerador dos perfis para junto deles: o ros_nav2_perfil do gros-mcp aplica as mesmas transformações ao
# nav2_params.yaml do robô do usuário (ADR 0034). Precisa do python3-yaml, que vem com o ROS.
set -euo pipefail
install -D -m 0644 "$2/ros/perfis/gerar.py" "$1/usr/share/gros/ros/perfis/gerar.py"
