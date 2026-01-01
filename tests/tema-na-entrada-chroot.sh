#!/bin/bash
# A sessão Plasma de verdade sobe inteira no tema da hora (ADR 0052): startplasma, kwin, kded, plasmashell e Boas-vindas num
# Ubuntu 26.04 descartável, com a tela virtual do KWin e o relógio posto pelo fuso. O que se confere está em
# tests/tema_na_entrada_dentro.py. Sem logind, sem SDDM e sem systemd de usuário: isso é do lab/vbox/caso-tema-na-entrada.py.
#
# Uso (root, depois de "make deb"):  tests/tema-na-entrada-chroot.sh [chroot-base] [pasta-para-as-capturas]
#   GROS_CHROOT_TMP=/srv/gros-lab/<seu-dir>   onde criar a cópia (1,5 GB; padrão: /srv/gros-lab)
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
CAPTURAS="${2:-}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
"$RAIZ/tests/base-chroot.sh" "$BASE"
for p in gros-core gros-theme gros-boas-vindas; do
    ls "$RAIZ"/dist/${p}_*.deb >/dev/null 2>&1 || { echo "falta dist/$p (rode 'make deb')" >&2; exit 1; }
done

mkdir -p "${GROS_CHROOT_TMP:-/srv/gros-lab}"
T="$(mktemp -d "${GROS_CHROOT_TMP:-/srv/gros-lab}/tema-entrada.XXXXXX")"
limpar() {
    pkill -KILL -u 4344 2>/dev/null || true          # o /proc é o mesmo: 4344 só existe aqui
    sleep 1
    for m in dev/pts dev sys proc; do if mountpoint -q "$T/$m"; then umount -l "$T/$m"; fi; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"
mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"; mount --bind /dev/pts "$T/dev/pts"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
cp -L /etc/resolv.conf "$T/etc/resolv.conf"
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }

echo ">> instalando o Plasma e os pacotes do GROS"
mkdir -p "$T/opt/t/lab" "$T/opt/t/deb"
cp "$RAIZ"/dist/gros-{core,theme,boas-vindas}_*.deb "$T/opt/t/deb/"
cp -r "$RAIZ/lab/vbox" "$T/opt/t/lab/"; cp "$RAIZ/tests/tema_na_entrada_dentro.py" "$T/opt/t/"
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -q --no-install-recommends plasma-workspace plasma-desktop kwin-wayland knighttime \
    dbus dbus-bin tzdata python3-dbus python3-gi python3-pyqt6 xwayland fonts-inter /opt/t/deb/*.deb' > "$T/opt/t/apt.log" 2>&1 \
    || { tail -30 "$T/opt/t/apt.log"; echo "FALHA: instalação"; exit 1; }

codigo=0
dentro python3 /opt/t/tema_na_entrada_dentro.py || codigo=$?
if [ -n "$CAPTURAS" ]; then
    mkdir -p "$CAPTURAS"
    cp "$T"/opt/t/saida/* "$CAPTURAS/"
fi
exit "$codigo"
