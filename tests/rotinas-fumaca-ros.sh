#!/bin/bash
# Os testes de fumaça que pedem ROS (ADR 0012, §5), de verdade, numa máquina com ROS 2 e o Nav2 (a forja tem):
#   1. 40-ros2 passa com internet e sem; e reprova quando o ros2 doctor acusa falha;
#   2. 45-sim-nivel0 passa N vezes seguidas com a CPU ocupada, chamado como a rotina chama: root, em prioridade mínima.
# Roda o `gros` do repositório: os scripts vão para uma pasta temporária com o caminho dele no lugar de `gros`.
# Não é parte do `make teste`: leva minutos. Uso (root): tests/rotinas-fumaca-ros.sh [vezes] [processos de carga]
#   na forja:  sudo flock /srv/gros-lab/sim.lock tests/rotinas-fumaca-ros.sh 10 0
#   (0 processos: a carga é a dos outros agentes. Quatro laços a mais já travaram as 4 vCPUs dela por 20 minutos)
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
VEZES="${1:-10}" CARGA="${2:-$(nproc)}"
T="$(mktemp -d /tmp/gros-fumaca-ros.XXXXXX)"
carga=()
limpar() { [ "${#carga[@]}" -eq 0 ] || kill "${carga[@]}" 2>/dev/null; rm -rf "$T"; }
trap limpar EXIT
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }

mkdir -p "$T/fumaca.d"
cp "$RAIZ/agent/rotinas/_como-dono.sh" "$T/"
cp "$RAIZ/agent/rotinas/fumaca.d/40-ros2" "$T/fumaca.d/"
mkdir -p "$T/pacote" && bash "$RAIZ/packages/gros-ros-lite/montar.d/45-fumaca-sim.sh" "$T/pacote" "$RAIZ"
cp "$T/pacote/usr/lib/gros/rotinas/fumaca.d/45-sim-nivel0" "$T/fumaca.d/"
sed -i "s#\$(gros #\$($RAIZ/tools/gros/gros #" "$T/fumaca.d/"*
chmod -R a+rX "$T"
minima() { systemd-run --quiet --wait --collect --pipe -p Nice=19 -p CPUSchedulingPolicy=idle -p CPUWeight=1 "$@"; }

echo ">> 40-ros2"
if saida="$(minima "$T/fumaca.d/40-ros2" 2>&1)"; then ok "passa nesta máquina"; else falha "saiu com $?: $saida"; fi
mkdir -p "$T/sem-rede/fumaca.d" && cp "$T/fumaca.d/40-ros2" "$T/sem-rede/fumaca.d/"
sed 's#systemd-run --quiet#systemd-run --quiet -p PrivateNetwork=yes#' "$T/_como-dono.sh" > "$T/sem-rede/_como-dono.sh"
sed 's#timeout 90 ros2 doctor --exclude-packages#echo "Failed modules: rmw platform"#' "$T/fumaca.d/40-ros2" > "$T/fumaca.d/ruim"
chmod 755 "$T/fumaca.d/"* && chmod -R a+rX "$T"
if saida="$(minima "$T/sem-rede/fumaca.d/40-ros2" 2>&1)"; then ok "passa sem internet"; else falha "sem internet, saiu com $?: $saida"; fi
if saida="$(minima "$T/fumaca.d/ruim" 2>&1)"; then falha "doctor com falha passou"; else
    grep -qx "ros2 doctor reprovou: rmw" <<<"$saida" && ok "reprova só pelo que importa" || falha "motivo errado: $saida"; fi

echo ">> 45-sim-nivel0: $VEZES vezes, com $CARGA processo(s) ocupando a CPU"
for ((i = 0; i < CARGA; i++)); do (while :; do :; done) & carga+=("$!"); done
for ((i = 1; i <= VEZES; i++)); do
    t=$SECONDS
    saida="$(minima "$T/fumaca.d/45-sim-nivel0" 2>&1)"; r=$?
    texto="rodada $i: $((SECONDS - t)) s, carga $(cut -d' ' -f1 /proc/loadavg)"
    if [ "$r" = 0 ]; then ok "$texto"; else falha "$texto, saiu com $r: $saida"; fi
done
echo
if [ "$falhas" -eq 0 ]; then echo "FUMAÇA ROS: tudo certo"; else echo "FUMAÇA ROS: $falhas falha(s)"; exit 1; fi
