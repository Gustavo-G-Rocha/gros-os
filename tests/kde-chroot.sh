#!/bin/bash
# Prepara/usa um chroot Ubuntu 26.04 com o KWin (sem Plasma inteiro) para testar o Modo ROS e a sessão
# "GROS Sim" de verdade contra o KWin, sem tela: kwin_wayland --virtual (ADR 0010).
# NÃO é parte do `make teste` (precisa de root e de ~600 MB de download). Uso (root, na forja):
#   tests/kde-chroot.sh preparar <dir>          # copia a base limpa e instala KWin, Konsole e afins
#   tests/kde-chroot.sh rodar <dir> <comando>   # roda <comando> dentro (proc/sys/dev montados)
#   tests/kde-chroot.sh raiz <dir> <comando>    # o mesmo, com <dir> como raiz de verdade: o bwrap (Flatpak) não roda em chroot
#   tests/kde-chroot.sh apagar <dir>            # desmonta e apaga
set -euo pipefail
acao="${1:?preparar|rodar|raiz|apagar}"; T="${2:?dir}"; shift 2
BASE="${GROS_BASE:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$T" in /srv/gros-lab/ag-*/*) ;; *) echo "dir tem de ficar em /srv/gros-lab/ag-*/" >&2; exit 1 ;; esac

montar() {
    for m in proc sys dev dev/pts; do mountpoint -q "$T/$m" && continue
        case $m in proc) mount -t proc proc "$T/proc" ;; sys) mount -t sysfs sys "$T/sys" ;;
                   dev) mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev" ;; dev/pts) mount --bind /dev/pts "$T/dev/pts" ;; esac
    done
}
desmontar() { for m in dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done; }
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }

case "$acao" in
    preparar)
        [ -x "$T/usr/bin/apt-get" ] || { mkdir -p "$T"; cp -a --reflink=auto "$BASE/." "$T/"; }
        printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
        cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true
        montar; trap desmontar EXIT
        dentro apt-get -o DPkg::Lock::Timeout=900 update -qq
        dentro apt-get -o DPkg::Lock::Timeout=900 install -y -qq --no-install-recommends \
            kwin-wayland xwayland konsole qt6-wayland libxcb-cursor0 libkf6config-bin dbus dbus-bin dbus-daemon libnotify-bin \
            procps iproute2 python3 fonts-inter breeze x11-utils >/dev/null
        echo "preparado: $T"
        ;;
    rodar)
        montar; trap desmontar EXIT
        dentro "$@"
        ;;
    raiz)
        montar; trap desmontar EXIT
        # shellcheck disable=SC2016
        unshare --mount --propagation private sh -c 'mount --rbind "$1" "$1" && cd "$1" && pivot_root . . && umount -l . && cd / && shift &&
            exec /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"' sh "$T" "$@"
        ;;
    apagar)
        desmontar
        rm -rf --one-file-system "$T"
        echo "apagado: $T"
        ;;
    *) echo "ação desconhecida: $acao" >&2; exit 2 ;;
esac
