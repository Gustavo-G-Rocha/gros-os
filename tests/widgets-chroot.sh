#!/bin/bash
# Prova dos widgets, do KRunner `claude:` e do Meta+C (ADR 0043) com o Plasma 6.6 de verdade, sem tela, num chroot do
# Ubuntu 26.04. NÃO é parte do `make teste`: precisa de root, dos .deb em dist/ e baixa uns 700 MB na primeira vez.
#   sudo flock /srv/gros-lab/pesado.lock tests/widgets-chroot.sh /srv/gros-lab/<pasta>/kde [pasta das capturas]
#   sudo tests/widgets-chroot.sh --apagar /srv/gros-lab/<pasta>/kde
set -euo pipefail
apagar=0; [ "${1:-}" = --apagar ] && { apagar=1; shift; }
T="${1:?dir do chroot}"; CAP="${2:-}"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$T" in *..*) exit 1 ;; /srv/gros-lab/?*/?*) ;; *) echo "o chroot tem de ficar em /srv/gros-lab/<pasta>/" >&2; exit 1 ;; esac
desmontar() { for m in dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done; }
if [ $apagar = 1 ]; then desmontar; rm -rf --one-file-system "$T"; echo "apagado: $T"; exit; fi

[ -x "$T/usr/bin/apt-get" ] || { mkdir -p "$T"; cp -a --reflink=auto "${GROS_BASE:-/srv/gros-lab/chroots/resolute}/." "$T/"; }
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true
trap desmontar EXIT
mountpoint -q "$T/proc" || mount -t proc proc "$T/proc"
mountpoint -q "$T/sys" || mount -t sysfs sys "$T/sys"
mountpoint -q "$T/dev" || { mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"; }
mountpoint -q "$T/dev/pts" || mount -t devpts devpts "$T/dev/pts" -o newinstance,ptmxmode=0666
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }

if ! dentro sh -c 'command -v plasmashell yakuake Xvfb >/dev/null'; then
    dentro apt-get -o DPkg::Lock::Timeout=900 update -qq
    dentro apt-get install -y -qq --no-install-recommends plasma-workspace plasma-desktop plasma-integration milou konsole \
        yakuake kwin-wayland xwayland qt6-declarative-dev-tools python3-dbus python3-gi dbus dbus-bin dbus-daemon \
        libnotify-bin breeze breeze-icon-theme fonts-inter procps xvfb x11-utils imagemagick desktop-file-utils \
        libkf6config-bin plasma-widgets-addons >/dev/null
fi
echo "== quem traz o Qt.labs.folderlistmodel e o pkexec sem os Recommends do GROS"
dentro sh -c 'for p in qml6-module-qt-labs-folderlistmodel pkexec; do printf "%s: " $p; dpkg-query -W -f="\${Status}\n" $p 2>/dev/null || echo ausente; done'
rm -rf "$T/tmp/k30"; mkdir -p "$T/tmp/k30"
cp "$RAIZ"/dist/gros-{core,theme,agent,desktop}_*.deb "$RAIZ/tests/widgets-dentro.sh" "$T/tmp/k30/"
r=0; dentro bash /tmp/k30/widgets-dentro.sh || r=$?
if [ -n "$CAP" ]; then mkdir -p "$CAP"; cp "$T"/tmp/k30/*.png "$CAP/" 2>/dev/null || true; fi
exit $r
