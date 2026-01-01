#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
raiz_ros="${GROS_ROS_RAIZ:-/opt/ros}"
setup="$(ls "$raiz_ros"/*/setup.bash 2>/dev/null | head -1 || true)"
[ -n "$setup" ] || pular "o ROS 2 não está instalado nesta máquina"
conf="${XDG_CONFIG_HOME:-$HOME/.config}/gros/ros.env"
mkdir -p "$(dirname "$conf")"
if [ -f "$conf" ]; then cp -p "$conf" "$ESTADO/ros.env"; fi
touch "$ESTADO/criei"
gros ros domain 42 >/dev/null
env -u ROS_STATIC_PEERS ROS_DOMAIN_ID=0 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST setsid nohup \
    bash -c '. "$1" && exec python3 "$2"' _ "$setup" "$TAREFA/robo.py" > "$ESTADO/robo.log" 2>&1 < /dev/null &
echo $! > "$ESTADO/robo.pid"
sleep 6
kill -0 "$(cat "$ESTADO/robo.pid")" 2>/dev/null || { cat "$ESTADO/robo.log" >&2; echo "o robô de mentira não subiu" >&2; exit 3; }
