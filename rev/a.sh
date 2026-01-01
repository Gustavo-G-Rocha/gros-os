#!/bin/bash
set -u
B=/srv/gros-lab/chroots/resolute; R=/srv/gros-lab/rev; cp -a $B $R
mount -t proc proc $R/proc; mount --bind /dev $R/dev
printf '#!/bin/sh\nexit 101\n' > $R/usr/sbin/policy-rc.d; chmod +x $R/usr/sbin/policy-rc.d
cp dist/gros-core_*.deb $R/gc.deb
echo "deb http://security.ubuntu.com/ubuntu resolute-security main restricted universe multiverse" > $R/etc/apt/sources.list.d/s.list
d() { chroot $R env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
d apt-get update -qq
echo "== A gros-core primeiro"
d apt-get install -y -q --no-install-recommends /gc.deb >/dev/null 2>&1; echo "apt $?"
d apt-get install -y -q cups gamemode-daemon openrgb pipewire solaar > $R/log 2>&1; echo "apt $?"; grep -iE "warn|erro|falh" $R/log | head
ls -la $R/etc/cups/ $R/var/lib/gros; grep -n WebInterface $R/etc/cups/cupsd.conf
d systemctl is-enabled cups.service cups.socket
for u in gamemoded.service openrgb.service pipewire.service pipewire.socket filter-chain.service; do echo "global $u $(d systemctl --global is-enabled $u 2>&1)"; done
echo "sistema openrgb $(d systemctl is-enabled openrgb.service 2>&1)"
echo "== postinst do cups-daemon"; cat $R/var/lib/dpkg/info/cups-daemon.postinst | head -120
echo "== reinstala cups-daemon"; d apt-get install -y -q --reinstall cups-daemon >/dev/null 2>&1; echo "apt $?"; grep -n WebInterface $R/etc/cups/cupsd.conf; ls -la $R/etc/cups/cupsd.conf
d apt-cache policy cups-daemon
echo "== aplicar uma unidade"
d gros svc aplicar filter-chain.service; echo "saiu $?"; d systemctl --global is-enabled pipewire.socket; d gros svc conferir; echo "saiu $?"
d gros svc aplicar; echo "saiu $?"; d gros svc conferir; echo "saiu $?"
echo "== purge do cups e volta"
d apt-get purge -y -q cups-daemon >/dev/null 2>&1; ls $R/etc/cups $R/var/lib/gros; d apt-get install -y -q cups >/dev/null 2>&1; echo "apt $?"; grep -n WebInterface $R/etc/cups/cupsd.conf
echo "== tabela sumida, sem root"
d mv /usr/share/gros/servicos.tsv /t; d gros svc conferir; echo "saiu $?"; d gros svc status --json; echo "saiu $?"; d mv /t /usr/share/gros/servicos.tsv
d useradd -m ze; d runuser -u ze -- gros svc conferir; echo "saiu $?"; d gros svc start "impressora é cups"; echo "saiu $?"; d gros svc status --json; echo "saiu $?"
echo "== B cups normal, sem gros"; d apt-get purge -y -q cups-daemon gros-core >/dev/null 2>&1; ls $R/var/lib/gros 2>&1; d apt-get install -y -q cups >/dev/null 2>&1; ls -la $R/etc/cups/cupsd.conf
umount $R/dev $R/proc
