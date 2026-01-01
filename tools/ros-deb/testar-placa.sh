#!/bin/bash
# micro-ROS de ponta a ponta com uma placa simulada (ADR 0049): o programa modelo do GROS e a biblioteca do pacote
# micro-ros-arduino, sem mudar nada neles, rodam num Cortex-M3 do QEMU ligado pela "serial" ao micro_ros_agent.
# É o que decide se a versão da biblioteca conversa com o agente do Lyrical.
#
# Uso: tools/ros-deb/testar-placa.sh PASTA-DA-BIBLIOTECA     (padrão: /opt/gros-extras/micro-ros-arduino)
# Precisa do ROS com ros-<ros>-micro-ros-agent, e de: qemu-system-arm gcc-arm-none-eabi libnewlib-arm-none-eabi
#   libstdc++-arm-none-eabi-newlib. Não usa rede.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
LIB="${1:-/opt/gros-extras/micro-ros-arduino}"
ROS="$(python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c["distro"]["ros"])' "$RAIZ/distro.conf")"
AGENTE="/opt/ros/$ROS/lib/micro_ros_agent/micro_ros_agent"
[ -f "$LIB/src/cortex-m3/libmicroros.a" ] || { echo "biblioteca não encontrada em $LIB" >&2; exit 2; }
[ -x "$AGENTE" ] || { echo "instale ros-$ROS-micro-ros-agent antes" >&2; exit 2; }
T="$(mktemp -d)"; qemu=; agente=
limpar() { [ -z "$agente" ] || kill "$agente" 2>/dev/null || true; [ -z "$qemu" ] || kill "$qemu" 2>/dev/null || true; rm -rf "$T"; }
trap limpar EXIT

sed -n 's/^version=/biblioteca: /p' "$LIB/library.properties"
op=(-mcpu=cortex-m3 -mthumb -Os -ffunction-sections -fdata-sections -fno-exceptions -fno-rtti -w "-I$RAIZ/tools/ros-deb/placa" "-I$LIB/src")
arm-none-eabi-g++ "${op[@]}" -x c++ -include Arduino.h -nostartfiles --specs=nano.specs --specs=nosys.specs \
    "$RAIZ/tools/ros-deb/placa/placa.cpp" "$RAIZ/ros/complementos/micro-ros/gros_placa/gros_placa.ino" "$LIB/src/default_transport.cpp" \
    -x none "$LIB/src/cortex-m3/libmicroros.a" -Wl,--gc-sections -T "$RAIZ/tools/ros-deb/placa/placa.ld" -lm -o "$T/placa.elf"
arm-none-eabi-size "$T/placa.elf"

qemu-system-arm -M mps2-an385 -display none -monitor none -serial pty -kernel "$T/placa.elf" >"$T/qemu.log" 2>&1 &
qemu=$!
porta=
for _ in $(seq 40); do
    porta="$(grep -o '/dev/pts/[0-9]*' "$T/qemu.log" || true)"; [ -z "$porta" ] || break; sleep 0.25
done
[ -n "$porta" ] || { cat "$T/qemu.log"; echo "FALHA: o QEMU não abriu a serial"; exit 1; }

set +u
# shellcheck source=/dev/null
source "/opt/ros/$ROS/setup.bash"
set -u
export ROS_DOMAIN_ID=0 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOG_DIR="$T/roslog"
falhas=0
# duas vezes: na segunda o agente reiniciou, e a placa tem de se reconectar sozinha
for vez in 1 2; do
    "$AGENTE" serial --dev "$porta" -b 115200 -v4 >"$T/agente.log" 2>&1 &
    agente=$!
    timeout 60 ros2 topic echo --once /gros/placa std_msgs/msg/Int32 >"$T/eco.log" 2>&1 || true
    if grep -q '^data: [1-9]' "$T/eco.log"; then
        echo "  ok    vez $vez: a placa publicou em /gros/placa pelo agente ($(grep -m1 '^data' "$T/eco.log"))"
    else
        echo "  FALHA vez $vez: nada em /gros/placa"; tail -5 "$T/eco.log"; sed 's/\x1b\[[0-9;]*m//g' "$T/agente.log" | tail -20; falhas=1
    fi
    if [ "$vez" = 1 ]; then
        ros2 node list 2>/dev/null | grep -x /gros_placa || { echo "  FALHA /gros_placa não aparece no ros2 node list"; falhas=1; }
    fi
    kill "$agente"; wait "$agente" 2>/dev/null || true; agente=
    sleep 3
done
if [ $falhas = 0 ]; then echo "PLACA micro-ROS: tudo certo"; else echo "PLACA micro-ROS: falhou"; exit 1; fi
