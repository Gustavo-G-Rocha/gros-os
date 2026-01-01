#!/bin/bash
# Prova o lab/vbox/galeria_convidado.py contra o KWin e o plasmashell de verdade, sem VM (ADR 0042): num chroot
# descartável, com kwin_wayland --virtual, acha e arruma janelas (Qt, GTK 3, GTK 4) e abre o widget do agente no painel.
# NÃO faz parte do `make teste` (root, rede e ~2 GB de disco). Na forja:
#   sudo flock -w 7200 /srv/gros-lab/pesado.lock tests/galeria-kwin.sh /srv/gros-lab/k29/kde
# O chroot fica para a próxima rodada; apague-o com rm -rf --one-file-system quando terminar.
set -uo pipefail
T="${1:?dir do chroot}"
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
case "$T" in /srv/gros-lab/*/*) ;; *) echo "o chroot tem de ficar em /srv/gros-lab/<algo>/" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 2; }
# montagens e processos em espaços de nomes próprios: somem sozinhos quando o script sai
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
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
PACOTES="kwin-wayland xwayland konsole kdialog plasma-workspace plasma-desktop breeze breeze-icon-theme qt6-wayland
    dbus dbus-bin python3-dbus python3-gi qdbus-qt6 gtk-3-examples gtk-4-examples procps fonts-inter
    adwaita-icon-theme shared-mime-info librsvg2-common gsettings-desktop-schemas"
if [ "$(cat "$T/.galeria-pronto" 2>/dev/null)" != "$PACOTES" ]; then
    { dentro apt-get -o DPkg::Lock::Timeout=900 update -qq && dentro apt-get install -y -qq --no-install-recommends $PACOTES; } \
        > "$T.apt.log" 2>&1 || { tail -20 "$T.apt.log"; exit 1; }
    printf %s "$PACOTES" > "$T/.galeria-pronto"
fi

U=galeria
dentro id "$U" >/dev/null 2>&1 || dentro useradd -m -u 4329 -s /bin/bash "$U"
rm -rf "$T/tmp/g" "$T/tmp/xdg" "$T/home/$U/.config" "$T/home/$U/.local" "$T/home/$U/.cache"
install -d -m 1777 "$T/tmp/g" "$T/tmp/.X11-unix"; chmod 1777 "$T/tmp"
dentro install -d -m 0700 -o "$U" -g "$U" /tmp/xdg
cp "$R/lab/vbox/galeria_convidado.py" "$T/tmp/g/convidado.py"
cp -r "$R/packages/gros-agent/raiz/usr/share/plasma/plasmoids" "$T/usr/share/plasma/"
cat > "$T/tmp/g/sessao.sh" <<'EOF'
#!/bin/bash
exec > /tmp/g/saida.log 2>&1
falhas=0
C() { python3 /tmp/g/convidado.py "$@"; }
# confere <descrição> <código esperado> <texto esperado na saída> <comando...>
confere() {
    local desc="$1" cod="$2" texto="$3" out r; shift 3
    out="$("$@" 2>&1)"; r=$?
    if [ "$r" = "$cod" ] && grep -q -- "$texto" <<<"$out"; then echo "ok    $desc: $out"; else echo "FALHA $desc (código $r): $out"; falhas=1; fi
}
confere "sem janela, avisa e sai 1" 1 "não apareceu janela" C janela konsole --tempo 2
konsole >/dev/null 2>&1 &
confere "Konsole no lugar pedido" 0 '"em": \[60, 30, 1160, 690\]' C janela '^[^|]*konsole' --em 60,30,1160,690 --tempo 60
kdialog --title "GROS — o Claude pede permissão" --warningyesnocancel "pedido de teste" >/dev/null 2>&1 &
confere "diálogo achado pelo título, com o Konsole aberto" 0 '"classe": "[^"]*kdialog' C janela 'o Claude pede' --tempo 60
for n in 3 4; do
    gtk$n-widget-factory >/tmp/g/gtk$n.log 2>&1 & p=$!
    confere "GTK $n" 0 '"achou": true' C janela 'widget.?factory' --em 60,30,1160,690 --tempo 60
    kill $p || tail -5 /tmp/g/gtk$n.log; sleep 1
done
kill %1 %2
plasmashell >/tmp/g/plasmashell.log 2>&1 &
for _ in $(seq 60); do qdbus6 org.kde.plasmashell /PlasmaShell >/dev/null 2>&1 && break; sleep 1; done
sleep 15
confere "widget fora do painel, avisa e sai 1" 1 "não está no painel" C popup org.gros.agente
qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript \
    'var p = new Panel; p.location = "bottom"; p.height = 40; p.addWidget("org.gros.agente"); p.addWidget("org.kde.plasma.digitalclock")'
sleep 8
confere "popup do widget do agente" 0 '"classe": "[^"]*plasmashell' C popup org.gros.agente
echo "FIM $falhas"
EOF
chmod 755 "$T/tmp/g/sessao.sh"
dentro runuser -u "$U" -- env -i HOME="/home/$U" USER="$U" PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/tmp/xdg LC_ALL=C.UTF-8 \
    XDG_CURRENT_DESKTOP=KDE KDE_FULL_SESSION=true XDG_SESSION_TYPE=wayland GSK_RENDERER=cairo dbus-run-session -- timeout 400 \
    kwin_wayland --virtual --width 1280 --height 800 --xwayland --no-lockscreen --exit-with-session=/tmp/g/sessao.sh \
    > "$T.kwin.log" 2>&1
cat "$T/tmp/g/saida.log"
grep -qx 'FIM 0' "$T/tmp/g/saida.log"
