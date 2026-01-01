#!/bin/bash
# Gancho de montagem do gros-ros-lite: 45-fumaca-sim.sh <dir-do-pacote> <raiz-do-repo>.
# Entrega o teste de fumaça da simulação à atualização semanal (ADR 0012, §5). Mora aqui porque só faz sentido com os
# perfis deste pacote; sem o gros-agent instalado ninguém o chama.
set -euo pipefail
destino="$1/usr/lib/gros/rotinas/fumaca.d/45-sim-nivel0"
install -d "$(dirname "$destino")"
cat > "$destino" <<'EOF'
#!/bin/bash
# fumaça: o robô anda. `gros sim` nível 0 (Nav2 sem Gazebo) leva o TurtleBot3 a uma meta, como o dono.
# A meta fica no corredor reto à frente do robô: a do gros bench (0.5 1.8) passa rente às colunas e, com a CPU ocupada,
# o controlador às vezes desiste, o que aqui viraria uma volta de atualização à toa. Domínio próprio (91) e só esta máquina. Sem ROS, sem o Nav2 ou sem o gros-agent: 77.
comum="$(dirname "$0")/../_como-dono.sh"
[ -f "$comum" ] || exit 77
. "$comum"
# shellcheck disable=SC2016 # é o bash de dentro que expande
como_dono 540 bash -c '
    XDG_STATE_HOME="$(mktemp -d)" && export XDG_STATE_HOME || exit 1
    trap "rm -rf \"$XDG_STATE_HOME\"" EXIT
    export ROS_DOMAIN_ID=91 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
    # até 3 vezes: o Nav2 desiste da meta se um servidor dele leva mais de 20 ms para responder (default_server_timeout),
    # o que acontece de vez em quando com a CPU ocupada. Atualização que quebrou a navegação falha nas três
    for vez in 1 2 3; do
        saida="$(gros sim tb3 --level 0 --meta -0.55 -0.5 --tempo 420 2>&1)"; r=$?
        [ "$r" = 1 ] && [ "$SECONDS" -lt 240 ] || break
    done
    [ "$r" = 0 ] || { echo "gros sim nível 0 saiu com $r"; tail -12 <<<"$saida"; }
    [ "$r" != 4 ] || exit 77            # sem ROS ou sem o Nav2 (Lite sem ROS)
    exit "$r"
'
EOF
chmod 0755 "$destino"
