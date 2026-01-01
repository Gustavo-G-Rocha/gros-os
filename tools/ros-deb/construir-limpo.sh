#!/bin/bash
# Compila as receitas de tools/ros-deb num Ubuntu 26.04 limpo (chroot descartável) com o repositório do ROS e deixa os
# .deb em dist/ros/ e, na forja, em /srv/gros-lab/artefatos/ros, de onde a ISO os pega (ADR 0017).
#
# Uso (root, com rede): tools/ros-deb/construir-limpo.sh [receita...]        (sem argumento: todas as do fontes.ini)
#   GROS_CHROOT_BASE   chroot base (padrão /srv/gros-lab/chroots/resolute; criado se faltar)
#   GROS_FUMACA_TRAB   onde criar a cópia descartável (padrão /srv/gros-lab)
#   GROS_JOBS          tarefas paralelas (padrão: uma a cada 2 GB de RAM, no máximo uma por CPU)
#
# Por que não direto no sistema, como o construir.py: uma máquina com a variante amd64v3 do Ubuntu (as do GitHub) tem um
# gcc que gera x86-64-v3 sem nenhuma flag no log, e bibliotecas assim também. Aqui dentro tudo é x86-64 básico (regra 10).
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
GUARDADOS="${GROS_ARTEFATOS:-/srv/gros-lab/artefatos}/ros"
REPOS="$RAIZ/packages/gros-repos/raiz/usr/share"
ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c["distro"][sys.argv[2]])' "$RAIZ/distro.conf" "$1"; }
ROS="$(ler ros)"; CODINOME="$(ler codinome_base)"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
"$RAIZ/tests/base-chroot.sh" "$BASE"
# shellcheck source=tools/trava-pesado.sh
. "$RAIZ/tools/trava-pesado.sh"
pegar_trava_pesado

jobs=$(( $(awk '/^MemTotal:/ {print $2}' /proc/meminfo) / (2 * 1024 * 1024) ))
[ "$jobs" -le "$(nproc)" ] || jobs="$(nproc)"
[ "$jobs" -ge 1 ] || jobs=1

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/ros-deb.XXXXXX")"
limpar() {
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in dev/pts proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
echo ">> chroot de compilação em $T"
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 HOME=/root "$@"; }

echo ">> repositório do ROS e ferramentas"
install -m 0644 "$REPOS/keyrings/gros-ros.gpg" "$T/usr/share/keyrings/gros-ros.gpg"
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/gros-ros.gpg] http://packages.ros.org/ros2/ubuntu $CODINOME main" \
    > "$T/etc/apt/sources.list.d/ros2.list"
dentro apt-get update -qq
# as dependências de cada pacote não entram aqui: quem as acha e instala é o construir.py, pelo debian/control
dentro apt-get install -y -q --no-install-recommends sudo git patch build-essential fakeroot debhelper dpkg-dev dh-python binutils \
    python3-bloom python3-rosdep "ros-$ROS-ros-workspace" > "$T/tmp/apt.log" 2>&1 \
    || { tail -n 30 "$T/tmp/apt.log"; echo "ROS-DEB: FALHA nas ferramentas"; exit 1; }

# um usuário comum: o construir.py só usa o sudo para o apt e para tirar a rede da compilação
dentro useradd -m -s /bin/bash obra
echo 'obra ALL=(ALL) NOPASSWD: ALL' > "$T/etc/sudoers.d/obra"; chmod 0440 "$T/etc/sudoers.d/obra"
G="$T/home/obra/gros"
mkdir -p "$G/tools" "$G/dist/ros"
cp -r "$RAIZ/tools/ros-deb" "$G/tools/"; cp "$RAIZ/distro.conf" "$G/"
cp "$RAIZ"/dist/ros/*.deb "$G/dist/ros/" 2>/dev/null || true          # uma receita pode depender de outra já compilada
dentro chown -R obra: /home/obra/gros

echo ">> compilando: ${*:-todas as receitas} ($jobs tarefa(s))"
r=0
dentro setpriv --reuid=obra --regid=obra --init-groups env HOME=/home/obra USER=obra \
    python3 /home/obra/gros/tools/ros-deb/construir.py --instalar-deps --isolar-rede --jobs "$jobs" "$@" || r=$?
dono="${SUDO_USER:-root}"
mkdir -p "$RAIZ/build/ros-deb" "$RAIZ/dist/ros"
if [ -d "$G/build/ros-deb/logs" ]; then rm -rf "$RAIZ/build/ros-deb/logs"; cp -r "$G/build/ros-deb/logs" "$RAIZ/build/ros-deb/"; fi
[ "$r" = 0 ] || { chown -R "$dono": "$RAIZ/build/ros-deb"; echo "ROS-DEB: FALHA (logs em build/ros-deb/logs)"; exit "$r"; }

# o conjunto de lá já é o daqui com o que foi refeito no lugar
rm -f "$RAIZ"/dist/ros/*.deb
cp "$G"/dist/ros/*.deb "$G/dist/ros/MANIFESTO.txt" "$RAIZ/dist/ros/"
chown -R "$dono": "$RAIZ/build/ros-deb" "$RAIZ/dist/ros"; chown "$dono": "$RAIZ/build" "$RAIZ/dist"
if [ -d "$GUARDADOS" ]; then
    for deb in "$RAIZ"/dist/ros/*.deb; do
        nome="$(basename "$deb")"
        cp "$deb" "$GUARDADOS/.$nome.novo"; rm -f "$GUARDADOS/${nome%%_*}"_*.deb; mv "$GUARDADOS/.$nome.novo" "$GUARDADOS/$nome"
    done
    echo "   guardados em $GUARDADOS"
fi
ls -la "$RAIZ/dist/ros"
echo "ROS-DEB: tudo certo"
