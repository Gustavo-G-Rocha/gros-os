#!/bin/bash
# Prova o MCP de desktop contra o KWin, o Plasma e o Spectacle de verdade, sem VM (ADR 0036): instala os .deb do GROS num
# chroot descartável e roda lá dentro, num kwin_wayland --virtual, o mesmo lab/vbox/desktop_dentro.py do roteiro de VM.
# NÃO faz parte do `make teste` (root, rede e ~3 GB de disco). Depois do `make deb` e do `sudo tests/base-chroot.sh`:
#   sudo tests/desktop-kwin.sh /srv/gros-lab/k33/kde [blocos]
# Aqui não há systemd do usuário (o guardião da tela é um script no lugar do systemd-run) nem bloqueio de tela: isso é da VM.
# A foto só sai com um /dev/dri/renderD*. O módulo vgem do kernel faz um sem placa nenhuma; nas máquinas do GitHub ele vem no
# linux-modules-extra-$(uname -r).
# O chroot fica para a próxima rodada; apague-o com rm -rf --one-file-system quando terminar.
set -uo pipefail
T="${1:?dir do chroot}"
SO="${2:-}"
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
case "$T" in /srv/gros-lab/*/*) ;; *) echo "o chroot tem de ficar em /srv/gros-lab/<algo>/" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 2; }
ls "$R"/dist/gros-mcp_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 2; }
# montagens e processos em espaços de nomes próprios: somem sozinhos quando o script sai
ls /dev/dri/renderD* >/dev/null 2>&1 || modprobe vgem 2>/dev/null || true
[ "${GROS_ISOLADO:-}" = 1 ] || GROS_ISOLADO=1 exec unshare -m -p -f --kill-child --propagation private bash "$0" "$@"

[ -x "$T/usr/bin/apt-get" ] || { mkdir -p "$T"; cp -a --reflink=auto "${GROS_BASE:-/srv/gros-lab/chroots/resolute}/." "$T/"; }
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount -t tmpfs tmpfs "$T/dev"; mount -t tmpfs tmpfs "$T/run"
# nós próprios, e não os da forja: um pacote que recriasse o /dev/null aqui dentro o tiraria de todo mundo
while read -r n maior menor; do mknod -m 666 "$T/dev/$n" c "$maior" "$menor"; done \
    <<< $'null 1 3\nzero 1 5\nfull 1 7\nrandom 1 8\nurandom 1 9\ntty 5 0'
mkdir "$T/dev/pts" "$T/dev/shm"; mount -t devpts -o newinstance,ptmxmode=0666,mode=620 devpts "$T/dev/pts"
ln -s pts/ptmx "$T/dev/ptmx"; ln -s /proc/self/fd "$T/dev/fd"; mount -t tmpfs tmpfs "$T/dev/shm"
for no in /dev/dri/*[0-9]; do
    [ -c "$no" ] || continue
    mkdir -p "$T/dev/dri"; mknod -m 666 "$T$no" c $((16#$(stat -c %t "$no"))) $((16#$(stat -c %T "$no")))
done
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
PACOTES="kwin-wayland xwayland konsole kdialog plasma-workspace plasma-desktop breeze breeze-icon-theme qt6-wayland kate okular
    kde-spectacle kscreen libkscreen-bin libnotify-bin python3-dbus python3-gi python3-pyqt6 xdg-utils qdbus-qt6 dbus dbus-bin
    dbus-user-session procps fonts-inter shared-mime-info libgl1-mesa-dri libglib2.0-bin"
rm -rf "$T/tmp/g"; install -d -m 1777 "$T/tmp/g" "$T/tmp/.X11-unix"; chmod 1777 "$T/tmp"
cp "$R"/dist/gros-{core,theme,agent,mcp}_*.deb "$R/lab/vbox/desktop_dentro.py" "$T/tmp/g/"
{ [ "$(cat "$T/.desktop-pronto" 2>/dev/null)" = "$PACOTES" ] || {
      dentro apt-get -o DPkg::Lock::Timeout=900 update -qq && dentro apt-get install -y -qq --no-install-recommends $PACOTES &&
      printf %s "$PACOTES" > "$T/.desktop-pronto"; }
  dentro sh -c 'apt-get install -y -qq --no-install-recommends --reinstall --allow-downgrades /tmp/g/*.deb'; } > "$T.apt.log" 2>&1 ||
    { tail -20 "$T.apt.log"; exit 1; }

U=mesa
dentro id "$U" >/dev/null 2>&1 || dentro useradd -m -u 4333 -s /bin/bash "$U"
dentro usermod -aG gros-agent,sudo "$U"                       # sudo: só quem administra entra na pasta do Operador (ADR 0020)
dentro systemd-tmpfiles --create gros-agent.conf 2>/dev/null
rm -rf "$T/tmp/xdg" "$T/home/$U"/.[a-z]*
dentro install -d -m 0700 -o "$U" -g "$U" /tmp/xdg
# o guardião de verdade é um timer do systemd do usuário, que aqui não existe: este espera e roda o mesmo comando
for f in systemd-run systemctl; do
    [ -e "$T/usr/bin/$f.verdade" ] || [ ! -e "$T/usr/bin/$f" ] || mv "$T/usr/bin/$f" "$T/usr/bin/$f.verdade"
done
cat > "$T/usr/bin/systemd-run" <<'EOF2'
#!/bin/bash
echo "$*" >> /tmp/g/guardiao.log
while [ "$1" != -- ]; do case "$1" in --on-active=*) s="${1#*=}" ;; esac; shift; done; shift
setsid sh -c 'echo $$ > /tmp/g/guardiao.pid; sleep "$0"; rm -f /tmp/g/guardiao.pid; exec "$@"' "$s" "$@" >/dev/null 2>&1 < /dev/null &
EOF2
cat > "$T/usr/bin/systemctl" <<'EOF2'
#!/bin/bash
p="$(cat /tmp/g/guardiao.pid 2>/dev/null)"
case "$*" in
    *stop*gros-tela-volta*) [ -n "$p" ] && kill -- "-$p"; rm -f /tmp/g/guardiao.pid ;;
    *is-active*gros-tela-volta*) [ -n "$p" ] && echo active || { echo inactive; exit 3; } ;;
    *) exit 1 ;;
esac
EOF2
chmod 755 "$T/usr/bin/systemd-run" "$T/usr/bin/systemctl"
FOTO=(); compgen -G "$T/dev/dri/renderD*" >/dev/null || FOTO=(--sem-foto "sem /dev/dri/renderD o KWin sem tela não fotografa")
cat > "$T/tmp/g/sessao.sh" <<EOF
#!/bin/bash
plasmashell >/tmp/g/plasmashell.log 2>&1 &
for _ in \$(seq 60); do qdbus6 org.kde.plasmashell /PlasmaShell >/dev/null 2>&1 && break; sleep 1; done
sleep 8
konsole -e sh -c 'python3 /tmp/g/desktop_dentro.py /tmp/g/saida ${SO:+--so $SO} ${FOTO:+--sem-foto "${FOTO[1]}"} --sem-bloqueio "o chroot não tem logind" > /tmp/g/saida.log 2>&1'
echo FIM >> /tmp/g/saida.log
EOF
chmod 755 "$T/tmp/g/sessao.sh"
# o que o startplasma põe numa sessão de verdade: a pasta onde o tema global grava as cores e o menu do Plasma, sem o qual
# o KWin não acha o .desktop do Spectacle e nega a foto
dentro runuser -u "$U" -- env -i HOME="/home/$U" USER="$U" PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/tmp/xdg LC_ALL=C.UTF-8 \
    XDG_CONFIG_DIRS="/home/$U/.config/kdedefaults:/etc/xdg" XDG_MENU_PREFIX=plasma- \
    XDG_CURRENT_DESKTOP=KDE KDE_FULL_SESSION=true KDE_SESSION_VERSION=6 XDG_SESSION_TYPE=wayland dbus-run-session -- timeout 600 \
    kwin_wayland --virtual --width 1280 --height 800 --xwayland --exit-with-session=/tmp/g/sessao.sh > "$T.kwin.log" 2>&1
cat "$T/tmp/g/saida.log"
grep -qx FIM "$T/tmp/g/saida.log" && dentro python3 -c "
import json, sys
f = json.load(open('/tmp/g/saida/fatos.json'))
ruins = [d for d, p, _ in f['itens'] if not p]
print(len(f['itens']) - len(ruins), 'passaram,', len(ruins), 'falharam,', len(f['pulados']), 'não provados aqui; números:', f['numeros'])
sys.exit(bool(ruins or not f['itens']))"
