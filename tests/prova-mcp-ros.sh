#!/bin/bash
# As ferramentas de ROS do gros-mcp (ADR 0034) numa máquina descartável com Ubuntu 26.04: instala o ROS e a simulação, liga o
# systemd do usuário e roda tests/prova-mcp-ros.py uma vez para cada parte pedida.
#
#   python forja/ponte.py rodar HEAD 'tests/prova-mcp-ros.sh grafo build' --id k19-a --limite 45
#   python forja/ponte.py rodar HEAD 'tests/prova-mcp-ros.sh' --id k19-b --limite 60          (sem parte: a simulação toda)
#
# "preparar" só instala, para um comando seu depois.
#
# Usuário comum com sudo. Instala uns 2 GB de pacotes no sistema: fora das máquinas do GitHub só roda com GROS_DESCARTAVEL=1.
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"; cd "$RAIZ" || exit 2
[ "${GITHUB_ACTIONS:-}" = true ] || [ "${GROS_DESCARTAVEL:-}" = 1 ] || { echo "só em máquina descartável (GROS_DESCARTAVEL=1)" >&2; exit 2; }
[ "$(id -u)" != 0 ] || { echo "rode como usuário comum" >&2; exit 2; }

if [ ! -e /opt/ros/lyrical/share/nav2_bringup ]; then
    echo ">> instalando o ROS"
    # os mesmos pacotes do metapacote gros-ros, com a chave que o gros-repos entrega
    pacotes="$(python3 -c 'import configparser as c; p = c.ConfigParser(interpolation=None); p.read("packages/metapacotes.ini"); print(*p["gros-ros"]["fornecedor"].split())')"
    sudo cp packages/gros-repos/raiz/usr/share/keyrings/gros-ros.gpg /usr/share/keyrings/
    echo "deb [arch=amd64 signed-by=/usr/share/keyrings/gros-ros.gpg] http://packages.ros.org/ros2/ubuntu resolute main" | sudo tee /etc/apt/sources.list.d/ros2.list >/dev/null
    instalar() { sudo env DEBIAN_FRONTEND=noninteractive timeout -k 10 480 apt-get -o Acquire::http::Timeout=20 -o Acquire::Retries=5 "$@" >> /tmp/ros-apt.log 2>&1; }
    # o espelho às vezes para no meio do download: a segunda vez aproveita o que já veio
    # shellcheck disable=SC2086
    { instalar update -q && instalar install -y -q --no-install-recommends $pacotes; } || { sudo dpkg --configure -a && instalar install -y -q --no-install-recommends $pacotes; } \
        || { tail -30 /tmp/ros-apt.log; echo "FALHA: instalação do ROS"; exit 2; }
fi
sudo loginctl enable-linger "$(id -un)"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
for _ in $(seq 20); do systemctl --user is-active -q default.target && break; sleep 1; done
systemctl --user is-active default.target || { echo "FALHA: sem systemd do usuário"; exit 2; }

[ "${1:-}" != preparar ] || exit 0

rc=0
for parte in "${@:-simulacao}"; do
    echo "== $parte"
    timeout 2400 python3 -u tests/prova-mcp-ros.py "$parte" || rc=1
done
exit $rc
