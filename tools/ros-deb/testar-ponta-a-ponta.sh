#!/bin/bash
# Ponta a ponta do micro-ROS agent SEM placa (ADR 0017): um cliente XRCE-DDS de verdade — os exemplos do
# Micro-XRCE-DDS-Client da eProsima, a mesma pilha que roda no ESP32 — fala com o micro_ros_agent instalado:
#   1. UDP: um cliente publica, outro assina; os dados passam pelo agente e pelo Fast DDS do ROS;
#   2. serial: o agente numa "porta serial" (par de pseudo-terminais no lugar do cabo USB) e o cliente faz ping;
#   3. pseudoterminal: o agente cria o pty (modo de testar com simulador/QEMU) e o cliente faz ping.
# Também exercita o remendo de fmt 10 (o agente loga o endereço de cada sessão).
#
# Uso: tools/ros-deb/testar-ponta-a-ponta.sh     (sistema com ROS + ros-<ros>-micro-ros-agent instalados)
# Rede: só para baixar o cliente e o Micro-CDR (commits fixados abaixo). Nada disso vai para o .deb.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
ROS="$(python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1]); print(c["distro"]["ros"])' "$RAIZ/distro.conf")"
CLIENTE_REPO=https://github.com/eProsima/Micro-XRCE-DDS-Client.git
CLIENTE_COMMIT=bdfa28090efc8c0e89aa5c95cdf0878c8289a18b      # v3.0.1 (par do agente v3.0.2)
CDR_REPO=https://github.com/eProsima/Micro-CDR.git
CDR_COMMIT=99672492c5ef9fc378a8835b0bce9b2f7fa41306          # v2.0.2 (a que o cliente v3.0.1 pede)
PORTA="${GROS_XRCE_PORTA:-18888}"
T="$RAIZ/build/ros-deb/ponta-a-ponta"
[ -f "/opt/ros/$ROS/share/micro_ros_agent/package.xml" ] || { echo "instale ros-$ROS-micro-ros-agent antes" >&2; exit 1; }

baixar() {   # repo commit destino — busca o commit exato e confere
    [ -d "$3/.git" ] || git init -q "$3"
    git -C "$3" cat-file -e "$2^{commit}" 2>/dev/null || git -C "$3" fetch -q --depth 1 "$1" "$2"
    git -C "$3" checkout -q --detach "$2"
    [ "$(git -C "$3" rev-parse HEAD)" = "$2" ] || { echo "commit errado em $3" >&2; exit 1; }
}
mkdir -p "$T"
if [ ! -x "$T/cliente/b/examples/PublishHelloWorld/PublishHelloWorldClient" ]; then
    echo ">> compilando o Micro-CDR e o cliente XRCE-DDS (só para o teste)"
    baixar "$CDR_REPO" "$CDR_COMMIT" "$T/microcdr"
    baixar "$CLIENTE_REPO" "$CLIENTE_COMMIT" "$T/cliente"
    export CMAKE_POLICY_VERSION_MINIMUM=3.5           # os exemplos pedem CMake < 3.5; o 26.04 tem o 4.x
    cmake -S "$T/microcdr" -B "$T/microcdr/b" -DCMAKE_BUILD_TYPE=Release -DUCDR_SUPERBUILD=OFF \
        -DUCDR_ISOLATED_INSTALL=OFF -DCMAKE_INSTALL_PREFIX="$T/prefixo" >"$T/build.log" 2>&1
    cmake --build "$T/microcdr/b" --target install -j2 >>"$T/build.log" 2>&1
    cmake -S "$T/cliente" -B "$T/cliente/b" -DCMAKE_BUILD_TYPE=Release -DUCLIENT_SUPERBUILD=OFF \
        -DUCLIENT_BUILD_EXAMPLES=ON -DCMAKE_PREFIX_PATH="$T/prefixo" >>"$T/build.log" 2>&1
    cmake --build "$T/cliente/b" -j2 >>"$T/build.log" 2>&1 || { tail -n 30 "$T/build.log"; exit 1; }
fi
EX="$T/cliente/b/examples"

# domínio próprio e só localhost: não conversa com simulações de outros na mesma máquina
set +u
# shellcheck source=/dev/null
source "/opt/ros/$ROS/setup.bash"
set -u
export ROS_DOMAIN_ID=77 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOG_DIR="$T/roslog"
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
limpa() { sed -e 's/\x1b\[[0-9;]*m//g' "$1"; }
# SIGTERM direto no agente: processo em segundo plano de script nasce com SIGINT IGNORADO (o bash faz isso),
# então SIGINT não para ninguém aqui. O timeout de fora (com -k) é só a rede de segurança.
parar_agente() { pkill -TERM -f "lib/micro_ros_agent/micro_ros_agent $1" 2>/dev/null || true; wait "$agente" 2>/dev/null || true; }
trap 'pkill -TERM -f "lib/micro_ros_agent/micro_ros_agent (udp4 -p $PORTA|pseudoterminal|serial --dev)" 2>/dev/null || true' EXIT

echo ">> UDP: publicador -> agente -> Fast DDS -> agente -> assinante"
: >"$T/agente-udp.log"
timeout -k 5 90 ros2 run micro_ros_agent micro_ros_agent udp4 -p "$PORTA" >"$T/agente-udp.log" 2>&1 &
agente=$!
sleep 3
# os exemplos esperam só 1 s pela criação das entidades; numa máquina carregada o 1º participante do
# Fast DDS demora mais que isso. Aquecimento + até 3 tentativas — o que se mede é o dado passar.
timeout 20 "$EX/PublishHelloWorld/PublishHelloWorldClient" 127.0.0.1 "$PORTA" 1 >/dev/null 2>&1 || true
for _ in 1 2 3; do
    : >"$T/assinante.log"
    timeout 40 stdbuf -oL "$EX/SubscribeHelloWorld/SubscribeHelloWorldClient" 127.0.0.1 "$PORTA" 8 >"$T/assinante.log" 2>&1 &
    assinante=$!
    sleep 3
    grep -q "Error at create entities" "$T/assinante.log" || break
    wait "$assinante" 2>/dev/null || true
done
for _ in 1 2 3; do
    timeout 25 stdbuf -oL "$EX/PublishHelloWorld/PublishHelloWorldClient" 127.0.0.1 "$PORTA" 15 >"$T/publicador.log" 2>&1 || true
    grep -q "Send topic" "$T/publicador.log" && break
done
wait "$assinante" 2>/dev/null || true
parar_agente "udp4 -p $PORTA"
enviados=$(grep -c "Send topic: Hello DDS world" "$T/publicador.log" || true)
recebidos=$(grep -c "Received topic: Hello DDS world" "$T/assinante.log" || true)
sessoes=$(limpa "$T/agente-udp.log" | grep -c "session established.*address: 127.0.0.1:[0-9]" || true)
if [ "$enviados" -ge 10 ] && [ "$recebidos" -ge 3 ]; then
    ok "dados passaram pelo agente: $enviados enviados, $recebidos recebidos"
else
    falha "dados pelo agente: $enviados enviados, $recebidos recebidos"; limpa "$T/agente-udp.log" | tail -n 10
fi
if [ "$sessoes" -ge 2 ]; then ok "2 sessões, endereço formatado no log (remendo fmt 10)"; else falha "sessões no log: $sessoes"; fi

AGENTE="/opt/ros/$ROS/lib/micro_ros_agent/micro_ros_agent"
# (grep sem -q: com pipefail, o -q sai cedo, o sed toma SIGPIPE e o "achou" vira "falhou")
esperar_log() { for _ in $(seq 1 120); do limpa "$1" 2>/dev/null | grep "$2" >/dev/null && return 0; sleep 0.5; done; return 1; }
ping_serial() {   # dispositivo descrição — o cliente faz ping no agente pela "porta serial"
    if timeout 20 stdbuf -oL "$EX/PingAgent/Serial/PingAgentSerial" "$1" >"$T/ping.log" 2>&1 \
       && grep -q "Success! Agent is up on device .* within a session" "$T/ping.log"; then
        ok "$2: ping com e sem sessão respondido ($1)"
    else
        falha "$2 (dev='$1')"; tail -n 5 "$T/ping.log" 2>/dev/null
    fi
}

echo ">> serial, como uma placa no USB: agente em 'serial --dev', ligado ao cliente por dois pseudo-terminais"
# ponte no lugar do cabo: dois pares de pty em modo cru, um repassando para o outro (o que o socat faria)
rm -f "$T/ponte.txt"              # nunca ler os nomes de pty de uma rodada anterior
python3 - "$T/ponte.txt" <<'PY' &
import os, pty, select, sys, time, tty
m1, s1 = pty.openpty()
m2, s2 = pty.openpty()
for fd in (s1, s2):
    tty.setraw(fd)
with open(sys.argv[1] + ".tmp", "w") as f:          # escrita atômica: o shell só vê o arquivo pronto
    f.write(f"{os.ttyname(s1)} {os.ttyname(s2)}\n")
os.replace(sys.argv[1] + ".tmp", sys.argv[1])
fim = time.time() + 150
while time.time() < fim:
    prontos, _, _ = select.select([m1, m2], [], [], 0.5)
    for fd in prontos:
        try:
            os.write(m2 if fd == m1 else m1, os.read(fd, 4096))
        except OSError:
            pass
PY
ponte=$!
for _ in $(seq 1 120); do [ -s "$T/ponte.txt" ] && break; sleep 0.5; done
read -r lado_agente lado_placa < "$T/ponte.txt"
# (aqui o binário direto: o "ros2 run" já foi provado no UDP e, com a forja carregada, demora a subir)
: >"$T/agente-serial.log"
timeout -k 5 90 "$AGENTE" serial --dev "$lado_agente" -b 115200 >"$T/agente-serial.log" 2>&1 &
agente=$!
esperar_log "$T/agente-serial.log" "running..." || true
ping_serial "$lado_placa" "serial (TermiosAgent, o caminho do ESP32)"
parar_agente "serial --dev"
kill "$ponte" 2>/dev/null || true; wait "$ponte" 2>/dev/null || true

echo ">> pseudoterminal: o agente cria o pty e o cliente fala por ele (remendo 0002 do agente XRCE)"
: >"$T/agente-pty.log"     # zera ANTES: o ">" do job em segundo plano só trunca depois do fork (corrida)
timeout -k 5 90 "$AGENTE" pseudoterminal >"$T/agente-pty.log" 2>&1 &
agente=$!
esperar_log "$T/agente-pty.log" "Pseudoterminal opened at" || true
dev="$(limpa "$T/agente-pty.log" | sed -n 's/.*Pseudoterminal opened at.*dev: \(\/dev\/pts\/[0-9]*\).*/\1/p' | head -n 1)"
ping_serial "$dev" "pseudoterminal"
parar_agente "pseudoterminal"

echo
if [ "$falhas" -eq 0 ]; then echo "PONTA A PONTA micro-ROS: tudo certo"; else echo "PONTA A PONTA micro-ROS: $falhas falha(s)"; exit 1; fi
