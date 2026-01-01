#!/bin/bash
# Fumaça do rosdep (ADR 0031): num Ubuntu 26.04 com o repositório do ROS, `rosdep install` falha sem o GROS e funciona com a lista e o wrapper
# que os pacotes trazem, sem `sudo rosdep init` nem `rosdep update` à mão. Instala um pacote de verdade pelo apt do chroot.
# Uso (root, com rede): tests/fumaca-colcon.sh [dir-do-chroot-base] [dir-de-trabalho]
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${2:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "sem chroot base em $BASE (rode make fumaca uma vez)" >&2; exit 1; }
ls "$RAIZ"/dist/gros-ros-lite_*.deb "$RAIZ"/dist/gros-desktop_*.deb >/dev/null || { echo "rode 'make deb' antes" >&2; exit 1; }

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/fumaca-colcon.XXXXXX")"
limpar() {
    for m in dev/pts sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"
mkdir -p "$T/dev/pts"; mount -t devpts devpts "$T/dev/pts" -o newinstance,ptmxmode=0666
[ -e "$T/dev/null" ] || mknod -m 666 "$T/dev/null" c 1 3
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
dentro() { chroot "$T" /usr/bin/env -i PATH="${CAMINHO:-/usr/sbin:/usr/bin:/sbin:/bin}" HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 ROS_DISTRO=lyrical "$@"; }
falhas=0
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then echo "  ok    $desc"; else echo "  FALHA $desc"; falhas=$((falhas + 1)); fi; }

echo ">> python3-rosdep, do repositório do ROS (é o que o ros-dev-tools traz)"
cp "$RAIZ/packages/gros-repos/raiz/usr/share/keyrings/gros-ros.gpg" "$T/usr/share/keyrings/ros-archive-keyring.gpg"
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu resolute main" > "$T/etc/apt/sources.list.d/ros2.list"
grep -q universe "$T/etc/apt/sources.list" 2>/dev/null || sed -i "s/ main$/ main universe/" "$T/etc/apt/sources.list"
dentro apt-get update -qq
dentro apt-get install -y -qq --no-install-recommends python3-rosdep > "$T/tmp/apt.log" 2>&1 || { tail -20 "$T/tmp/apt.log"; exit 1; }
mkdir -p "$T/tmp/ws/src/robo"
cat > "$T/tmp/ws/src/robo/package.xml" <<'X'
<package format="3"><name>robo</name><version>0.0.1</version><description>x</description>
<maintainer email="a@exemplo.com">a</maintainer><license>MIT</license><depend>tinyxml2</depend></package>
X
instalar="rosdep install --from-paths /tmp/ws/src --ignore-src -y"
sem="$(dentro $instalar 2>&1 || true)"
confere "sem o GROS, o rosdep install falha"           grep -qi 'rosdep init\|not been initialized' <<<"$sem"
confere "libtinyxml2-dev ainda não está"               test ! -e "$T/usr/include/tinyxml2.h"

echo ">> com os pacotes do GROS (só os arquivos: as dependências deles são o desktop inteiro)"
for p in gros-ros-lite gros-desktop; do dpkg-deb -x "$RAIZ"/dist/${p}_*.deb "$T/tmp/$p"; done
cp -a "$T/tmp/gros-ros-lite/etc/ros" "$T/etc/"
mkdir -p "$T/usr/lib/gros/ros"; cp -a "$T/tmp/gros-desktop/usr/lib/gros/ros/bin" "$T/usr/lib/gros/ros/"
CAMINHO=/usr/lib/gros/ros/bin:/usr/sbin:/usr/bin:/sbin:/bin
dentro $instalar > "$T/tmp/com.log" 2>&1 || true
confere "o wrapper baixou o índice no primeiro uso"    grep -q 'primeiro uso do rosdep' "$T/tmp/com.log"
confere "rosdep install instalou a dependência"        test -e "$T/usr/include/tinyxml2.h"
dentro $instalar > "$T/tmp/de-novo.log" 2>&1 || true
confere "da segunda vez não baixa de novo"             test "$(grep -c 'primeiro uso' "$T/tmp/de-novo.log")" = 0
confere "e diz que está tudo instalado"                grep -q 'All required rosdeps installed successfully' "$T/tmp/de-novo.log"

[ "$falhas" = 0 ] || { echo "--- sem o GROS:"; echo "$sem"; echo "--- com:"; tail -30 "$T/tmp/com.log"; echo "$falhas falha(s)"; exit 1; }
echo "fumaca-colcon: tudo certo"
