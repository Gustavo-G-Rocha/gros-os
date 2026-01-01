#!/bin/bash
# Faz o que falta em dist/ para instalar o GROS inteiro: os drivers ROS que o GROS compila (dist/ros) e os programas de terceiros
# (dist/extras). Nada disso vai no git. O que já está pronto fica. Compila sempre no Ubuntu limpo (regra 10).
#
# Uso (root, com rede; de 10 a 20 minutos numa máquina de 4 CPUs): tools/completar-dist.sh [chroot-base]
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ROS="$(python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c["distro"]["ros"])' "$RAIZ/distro.conf")"
mkdir -p "$RAIZ/build"
com_log() {      # com_log NOME COMANDO... -> a saída só aparece se der errado
    local log="$RAIZ/build/$1.log"; shift
    "$@" > "$log" 2>&1 || { tail -40 "$log"; echo "completar-dist: ERRO (inteiro em $log)" >&2; exit 1; }
}

"$RAIZ/tests/base-chroot.sh" "$BASE"
faltam=()
for receita in $(sed -n 's/^\[\(.*\)\]$/\1/p' "$RAIZ/tools/ros-deb/fontes.ini"); do
    compgen -G "$RAIZ/dist/ros/ros-$ROS-${receita//_/-}_*.deb" >/dev/null || faltam+=("$receita")
done
if [ ${#faltam[@]} -gt 0 ]; then
    echo ">> faltam em dist/ros: ${faltam[*]}; compilando"
    com_log ros-deb-limpo env GROS_CHROOT_BASE="$BASE" "$RAIZ/tools/ros-deb/construir-limpo.sh" "${faltam[@]}"
fi
if ! compgen -G "$RAIZ/dist/extras/*.deb" >/dev/null; then
    echo ">> falta dist/extras: montando os programas de terceiros"
    com_log externos-compilados env GROS_BASE_CHROOT="$BASE" "$RAIZ/tools/compilar-externos.sh"
    # como quem chamou: o cache e os .deb não podem ficar do root
    com_log externos-montados sudo -u "${SUDO_USER:-root}" make -C "$RAIZ" externos
fi
echo ">> dist/ros: $(find "$RAIZ/dist/ros" -name '*.deb' | wc -l) pacotes; dist/extras: $(find "$RAIZ/dist/extras" -name '*.deb' | wc -l)"
