#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# mais leve de verdade (peso.py explica a conta) e o robô continua o mesmo
python3 "$TAREFA/peso.py" "$TAREFA/nav2_params.yaml" "$HOME/ros_ws/entregador/src/entregador/config/nav2_params.yaml" && exit 0
s=$?; trap - ERR; exit $s
