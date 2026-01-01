#!/bin/bash
# Roda DENTRO do chroot de tests/kde-chroot.sh (como root): instala gros-core e gros-theme, copia os
# arquivos do gros-desktop (sem puxar o Plasma inteiro) e testa, como usuário comum e sem tela:
#   1. Modo ROS contra um KWin de verdade (kwin_wayland --virtual): efeitos pelo D-Bus, animações,
#      marcas, wrapper do RViz escolhendo XWayland, XWayland aceitando um app Qt;
#   2. a sessão "GROS Sim" inteira (iniciar → conteudo): Modo ROS ligado, Konsole aberto, fechar o
#      Konsole encerra a sessão e desfaz o Modo ROS.
# Uso: tests/kde-kwin-teste.sh <dir-com-os-.deb>   (os logs ficam em /tmp/ag05-*.log dentro do chroot)
set -uo pipefail
D="${1:?dir com os .deb}"
U=simteste        # uid fora da faixa dos usuários da forja (o /proc é o mesmo)
# --reinstall: a versão é sempre 0.1.0, e sem ele o apt manteria o pacote da rodada anterior
apt-get install -y -qq --reinstall --no-install-recommends "$D"/gros-core_*.deb "$D"/gros-theme_*.deb >/dev/null || exit 1
dpkg-deb -x "$D"/gros-desktop_*.deb /
id "$U" >/dev/null 2>&1 || useradd -m -u 4321 -G sudo -s /bin/bash "$U"
install -d -m 1777 /tmp/.X11-unix     # o systemd-tmpfiles cria isto num sistema de verdade
systemd-tmpfiles --create /usr/lib/tmpfiles.d/gros-modo.conf
ls -l /run/gros/modo
X=/tmp/xdg-$U
rm -rf "$X" /tmp/ag05-*.log /tmp/falso-ros "/home/$U/.config" "/home/$U/.local/state/gros"   # rodada anterior
install -d -m 0700 -o "$U" -g "$U" "$X"

como_usuario() {
    runuser -u "$U" -- env -i HOME="/home/$U" USER="$U" LOGNAME="$U" PATH=/usr/local/bin:/usr/bin:/bin \
        XDG_RUNTIME_DIR="$X" LANG=C.UTF-8 LC_ALL=C.UTF-8 "$@"
}

# ------------------------------------------------------------------ 1. Modo ROS contra o KWin
# no --virtual (sem OpenGL) o KWin não carrega blur/slide; para exercitar o descarregar/recarregar de
# verdade, o teste manda o Modo ROS mexer em dois efeitos que ele carrega
install -d -o "$U" -g "$U" "/home/$U/.config" "/home/$U/.config/gros"
printf '[modo]\nefeitos = highlightwindow zoom blur\n' > "/home/$U/.config/gros/ros.conf"
chown "$U:" "/home/$U/.config/gros/ros.conf"
cat > /tmp/ag05-dentro-do-kwin.sh <<'EOF'
#!/bin/bash
exec > /tmp/ag05-kwin.log 2>&1
efeitos() { busctl --user --json=short get-property org.kde.KWin /Effects org.kde.kwin.Effects loadedEffects; }
echo "== sessão: WAYLAND_DISPLAY=$WAYLAND_DISPLAY DISPLAY=$DISPLAY"
echo "== interface /Effects do KWin"; busctl --user introspect org.kde.KWin /Effects org.kde.kwin.Effects | grep -E 'loadEffect|unloadEffect|loadedEffects'
echo "== kwriteconfig6 aceita --notify e --delete?"; kwriteconfig6 --help | grep -E -- '--(notify|delete)'
echo "== efeitos antes"; efeitos
dbus-monitor --session "interface='org.kde.kconfig.notify'" > /tmp/ag05-kconfig-sinais.log 2>&1 &
echo "== gros mode ros"; gros mode ros; echo "código=$?"
echo "== efeitos no Modo ROS"; efeitos
echo "== kdeglobals"; cat ~/.config/kdeglobals; kreadconfig6 --file kdeglobals --group KDE --key AnimationDurationFactor
echo "== marcas"; cat /run/gros/modo "$XDG_RUNTIME_DIR/gros/modo"
gros mode is-not ros; echo "is-not ros => $?"
gros mode status
echo "== wrapper do RViz (rviz2 falso) numa sessão Wayland"
mkdir -p /tmp/falso-ros
printf '#!/bin/sh\necho "rviz2 falso: QT_QPA_PLATFORM=$QT_QPA_PLATFORM DISPLAY=$DISPLAY"\n' > /tmp/falso-ros/rviz2
chmod +x /tmp/falso-ros/rviz2
PATH="/usr/lib/gros/ros/bin:/tmp/falso-ros:$PATH" rviz2
echo "== XWayland aceita cliente X? (o Qt pelo xcb em si está provado no tests/ros-gui-xvfb.sh)"
xwininfo -root | grep -E 'Width|Height|Depth'
xmessage -timeout 20 "GROS: teste do XWayland" > /tmp/ag05-xmessage.log 2>&1 &
achou=""
for _ in $(seq 15); do
    sleep 2
    achou="$(xlsclients 2>/dev/null | grep -m1 xmessage)" && break
done
echo "${achou:-nenhum cliente X apareceu em 30 s} $(head -c 200 /tmp/ag05-xmessage.log)"
kill %% 2>/dev/null; wait %% 2>/dev/null
echo "== gros mode normal"; gros mode normal; echo "código=$?"
echo "== efeitos depois"; efeitos
echo "== kdeglobals depois"; cat ~/.config/kdeglobals 2>/dev/null; echo "(fim)"
cat /run/gros/modo "$XDG_RUNTIME_DIR/gros/modo"
gros mode is-not ros; echo "is-not ros => $?"
echo "== kdeglobals efetivo (padrão do gros-theme em /etc/xdg)"; kreadconfig6 --file kdeglobals --group KDE --key AnimationDurationFactor
sleep 1; kill %1 2>/dev/null
echo "== sinais do KConfig (o do kwriteconfig6 e o do gros mode normal)"; grep -A12 'member=ConfigChanged' /tmp/ag05-kconfig-sinais.log
EOF
chmod +x /tmp/ag05-dentro-do-kwin.sh
como_usuario dbus-run-session -- timeout 120 kwin_wayland --virtual --xwayland --no-lockscreen \
    --exit-with-session=/tmp/ag05-dentro-do-kwin.sh > /tmp/ag05-kwin-stderr.log 2>&1
echo "kwin (teste 1) saiu com $?"
cat /tmp/ag05-kwin.log

# ------------------------------------------------------------------ 2. sessão GROS Sim
rm -rf "/home/$U/.local/state/gros" "/home/$U/.config/gros/ros.conf"
(
    sleep 25
    echo "== processos da sessão aos 25 s"; ps -u "$U" -o pid=,comm= | sort -k2
    echo "== marca no meio da sessão: $(cat /run/gros/modo)"
    pkill -u "$U" -x konsole
) > /tmp/ag05-sim-meio.log 2>&1 &
como_usuario dbus-run-session -- timeout 120 bash -c \
    'sed "s|exec kwin_wayland |exec kwin_wayland --virtual --no-lockscreen |" /usr/lib/gros/sessao-sim/iniciar > /tmp/iniciar-virtual
     sed -i "s|AQUI=.*|AQUI=/usr/lib/gros/sessao-sim|" /tmp/iniciar-virtual; exec bash /tmp/iniciar-virtual' \
    > /tmp/ag05-sim.log 2>&1
echo "sessão GROS Sim saiu com $?"
wait
cat /tmp/ag05-sim-meio.log
echo "== log da sessão (só as linhas do GROS)"; grep -E 'gros|Modo|ok|AVISO|--' /tmp/ag05-sim.log | grep -v '^kwin_' | head -40
echo "== marca depois da sessão: $(cat /run/gros/modo)"
