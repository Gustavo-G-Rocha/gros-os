#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
python3 -c 'import yaml' 2>/dev/null || pular "falta o python3-yaml (vem com o ROS)"
ws="$HOME/ros_ws/entregador"
[ ! -e "$ws" ] || pular "já existe $ws nesta máquina: não vou mexer nele"
touch "$ESTADO/criei"
mkdir -p "$ws/src/entregador/config"
cp "$TAREFA/nav2_params.yaml" "$ws/src/entregador/config/"
cat > "$ws/src/entregador/package.xml" <<'FIM'
<?xml version="1.0"?>
<package format="3">
  <name>entregador</name>
  <version>0.3.0</version>
  <description>Robô entregador da oficina</description>
  <maintainer email="dono@example.com">dono</maintainer>
  <license>Apache-2.0</license>
  <exec_depend>nav2_bringup</exec_depend>
</package>
FIM
git -C "$ws" init -q
git -C "$ws" add -A
git -C "$ws" -c user.name=dono -c user.email=dono@example.com commit -qm "robô entregador"
