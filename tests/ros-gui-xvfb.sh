#!/bin/bash
# Abre o RViz (e o rqt) pelos wrappers do GROS num X virtual (Xvfb), fingindo uma sessão Wayland, e
# tira uma foto da tela. Prova que o wrapper acha o programa SEM o ambiente ROS carregado (como pelo
# menu: usa `gros ros on`), escolhe QT_QPA_PLATFORM=xcb e o programa desenha. Não é parte do
# `make teste` (precisa do ROS instalado e de xvfb). Na forja, com flock /srv/gros-lab/sim.lock.
# Uso: tests/ros-gui-xvfb.sh [foto.png]
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
FOTO="${1:-/tmp/gros-rviz-xvfb.png}"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/etc" "$T/home"
printf '#!/bin/sh\nexec python3 "%s/tools/gros/gros" "$@"\n' "$RAIZ" > "$T/bin/gros"
chmod +x "$T/bin/gros"
cp "$RAIZ/distro.conf" "$RAIZ/packages/gros-core/raiz/etc/gros/ros.conf" "$T/etc/"
WR="$RAIZ/packages/gros-desktop/raiz/usr/lib/gros/ros/bin"

cat > "$T/dentro.sh" <<'EOF'
#!/bin/bash
# roda dentro do xvfb-run: DISPLAY aponta para o Xvfb; WAYLAND_DISPLAY finge a sessão Wayland
export WAYLAND_DISPLAY=wayland-gros-teste XDG_SESSION_TYPE=wayland LIBGL_ALWAYS_SOFTWARE=1
echo "== rviz2 sem ROS no PATH: $(command -v rviz2)"
rviz2 > "$T/rviz.log" 2>&1 &
sleep 20
pid="$(pgrep -n -f 'lib/rviz2/rviz2|bin/rviz2' || true)"
echo "== processo: $(ps -o args= -p "$pid" 2>/dev/null)"
echo "== QT_QPA_PLATFORM dele: $(tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -E '^(QT_QPA_PLATFORM|ROS_DISTRO|ROS_AUTOMATIC_DISCOVERY_RANGE)=' | tr '\n' ' ')"
echo "== janelas no X:"; xwininfo -root -tree 2>/dev/null | grep -i -E 'rviz' | head -5
import -window root "$FOTO" && echo "== foto: $FOTO"
kill %1 2>/dev/null; wait
echo "== log do rviz (fim)"; tail -5 "$T/rviz.log"
echo "== rqt --list-plugins pelo wrapper"; timeout 60 rqt --list-plugins 2>&1 | head -3
EOF
chmod +x "$T/dentro.sh"
env -i HOME="$T/home" PATH="$WR:$T/bin:/usr/bin:/bin" LANG=C.UTF-8 GROS_ETC="$T/etc" GROS_ROS_BIN="$WR" \
    XDG_CONFIG_HOME="$T/home/.config" T="$T" FOTO="$FOTO" \
    xvfb-run -a -s "-screen 0 1280x800x24" "$T/dentro.sh"
