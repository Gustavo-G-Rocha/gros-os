#!/bin/bash
# Prova dos complementos do ROS (ADR 0049) com o ROS 2 de verdade, por um usuário comum, numa máquina DESCARTÁVEL: instala
# os .deb deste commit, o ROS e programas de teste no sistema em que roda.
#
#   GROS_DESCARTAVEL=1 tests/complementos-ros.sh PARTE...          (pede sudo sem senha e rede; ~2 GB de download)
#
#   tb4           gros sim tb4 nos níveis 0, 1 e 2, sem rede: o robô tem de chegar à meta
#   plotjuggler   compila e instala o plugin; o PlotJuggler lista e assina um tópico, e abre o .db3 avulso do corpus
#   layout        gros mode ros --abrir numa sessão X virtual: Konsole com dois painéis do ROS e RViz com a tela leve
#   placa         micro-ROS: compila o agente, monta a biblioteca Arduino e roda o programa modelo numa placa simulada
#   antigo        ROS 2 Humble e Jazzy em contêiner: criam, conversam com o Lyrical no mesmo domínio e abrem o RViz
#
# As capturas de tela ficam em build/complementos-ros/. Não prova GPU, Wayland nem o Plasma: isso é VM.
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"; cd "$RAIZ" || exit 2
[ "${GROS_DESCARTAVEL:-}" = 1 ] || { echo "instala pacotes neste sistema: só com GROS_DESCARTAVEL=1, numa máquina que se joga fora" >&2; exit 2; }
[ "$(id -u)" != 0 ] || { echo "rode como usuário comum, com sudo" >&2; exit 2; }
[ $# -gt 0 ] || { sed -n '2,16p' "$0"; exit 2; }
FOTOS="$RAIZ/build/complementos-ros"; T="$(mktemp -d)"; mkdir -p "$FOTOS"
falhas=0
log()   { printf '>> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
conta() { if [ "$1" = 0 ]; then echo "  ok    $2"; else echo "  FALHA $2"; falhas=$((falhas + 1)); [ -s "${3:-}" ] && tail -n "${4:-25}" "$3" | cut -c1-220 | sed 's/^/        /'; fi; }
# com prazo: um servidor de pacotes travado já consumiu 25 minutos de máquina sem dizer nada
REDE=(-o Acquire::Retries=3 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20)
apt_()  { sudo env DEBIAN_FRONTEND=noninteractive timeout -k 10 "${GROS_PRAZO_APT:-600}" apt-get install -y -q --no-install-recommends "${REDE[@]}" "$@" >"$T/apt.log" 2>&1 || { tail -30 "$T/apt.log"; echo "FALHA: apt (ou passou do prazo)"; exit 2; }; }
# o que explica uma instrução de CPU nova num pacote que não a pediu: a variante do apt e o padrão do compilador
cpu_()  { echo "        compilador: $(gcc -Q --help=target | awk '$1=="-march="{print $2}'); variante do apt: $(apt-config dump | grep -i variant | tr '\n' ' ')"; }
# espera SEGUNDOS COMANDO...: 0 assim que o comando der certo
espera() { local fim=$((SECONDS + $1)); shift; until "$@" >/dev/null 2>&1; do [ $SECONDS -lt $fim ] || return 1; sleep 1; done; }
ros()   { bash -c 'eval "$(gros ros on)"; exec "$@"' ros "$@"; }

preparar() {
    log "pacotes do GROS e o ROS"
    make deb >"$T/deb.log" 2>&1 || { tail -20 "$T/deb.log"; exit 2; }
    sudo dpkg -i dist/gros-repos_*_all.deb >"$T/apt.log" 2>&1 && sudo timeout -k 10 180 apt-get update -qq "${REDE[@]}" >>"$T/apt.log" 2>&1 || { tail "$T/apt.log"; exit 2; }
    # sem o plugin do PlotJuggler no repositório: o gros-ros tem de instalar assim mesmo (Recommends)
    apt_ ./dist/gros-core_*_all.deb ./dist/gros-ros_*_all.deb ./dist/gros-ros-lite_*_all.deb libgl1-mesa-dri libegl1
    sudo sysctl -q -p /etc/sysctl.d/60-gros-ros.conf >/dev/null 2>&1
    # destes, só os arquivos: por inteiro eles puxam o Plasma
    for p in gros-theme gros-desktop gros-mime; do dpkg-deb -x dist/${p}_*_all.deb "$T/x"; done
    sudo cp -r "$T/x/usr/share/konsole" "$T/x/usr/share/color-schemes" /usr/share/ 2>/dev/null
    sudo mkdir -p /usr/share/gros /usr/lib/gros
    sudo cp -r "$T/x/usr/share/gros/." /usr/share/gros/; sudo cp -r "$T/x/usr/lib/gros/." /usr/lib/gros/
    dpkg-query -W -f='${Package} ${Version}\n' gros-core ros-lyrical-nav2-bringup ros-lyrical-mvsim ros-lyrical-plotjuggler
}

parte_tb4() {
    python3 ros/perfis/gerar.py --conferir; conta $? "perfis em dia com o ROS instalado"
    local n r
    for n in ${GROS_NIVEIS:-0 1 2}; do
        log "gros sim tb4, nível $n, sem rede"
        touch "$T/marca"
        # rede própria e vazia, só com o lo: um download no meio da simulação falharia
        # shellcheck disable=SC2016
        sudo unshare --net -- sh -c 'ip link set lo up; ip link set lo multicast on; exec setpriv --reuid "$1" --regid "$2" --init-groups env HOME="$3" USER="$4" LC_ALL=C.UTF-8 \
            timeout -k 20 420 gros sim tb4 --perfil lite --level "$5" --meta 0.5 1.8 --tempo 240 --render software' sh "$(id -u)" "$(id -g)" "$HOME" "$(id -un)" "$n" >"$T/sim$n.log" 2>&1
        r=$?
        grep -aE 'nível|chegou|meta|AVISO' "$T/sim$n.log" | tail -8 | cut -c1-200
        conta "$r" "tb4 nível $n chega à meta (saída $r)" "$T/sim$n.log"
        if [ "$r" != 0 ]; then
            find ~/.local/state/gros -name '*.log' -newer "$T/marca" -size +0 | while read -r f; do
                echo "     --- $f"; grep -aiE 'error|fatal|warn|fail|drop|extrapol|abort|died' "$f" | cut -c1-230 | tail -30; done
        fi
        sleep 3
    done
}

# dentro de um X com gerenciador de janelas (sem ele o teclado não chega nos diálogos); "$@" roda lá
no_x() { dbus-run-session -- xvfb-run -a -s "-screen 0 1280x800x24" bash -c 'openbox >/dev/null 2>&1 & sleep 1; "$@"' x "$@"; }

parte_plotjuggler() {
    log "compilando o plugin"
    apt_ openbox xdotool x11-utils imagemagick xvfb xauth dbus-daemon debhelper dh-python fakeroot
    tools/ros-deb/construir.py plotjuggler_ros --instalar-deps --isolar-rede --instalar >"$T/pj.log" 2>&1
    conta $? "plugin compilado sem rede e instalado" "$T/pj.log" 60; cpu_
    grep -aE 'flags conferidas|instruç|\.deb' "$T/pj.log" | tail -5 | cut -c1-200
    dpkg-query -W -f='${Package} ${Version}\n' ros-lyrical-plotjuggler-ros || return
    python3 mime/corpus.py gerar "$T/corpus" --grupo ros >/dev/null
    export T FOTOS; export -f espera ros
    log "PlotJuggler ao vivo"
    # shellcheck disable=SC2016
    no_x bash -c '
        ros ros2 topic pub -r 20 /gros/prova std_msgs/msg/Float64 "{data: 1.5}" >/dev/null 2>&1 &
        ros ros2 run plotjuggler plotjuggler -n --start_streamer DataStreamROS2 >"$T/pj-vivo.log" 2>&1 &
        espera 40 xdotool search --name "Select ROS"; sleep 4
        xdotool search --onlyvisible --name "" getwindowname %@ 2>/dev/null | sort -u | sed "/^$/d;s/^/        janela: /"
        import -window root "$FOTOS/plotjuggler-topicos.png"
        xdotool key ctrl+a; sleep 1; xdotool key Return; sleep 4
        import -window root "$FOTOS/plotjuggler-vivo.png"
        ros timeout 30 ros2 topic info -v /gros/prova >"$T/topico.log" 2>&1
        kill %1 %2; wait 2>/dev/null'
    grep -A40 'Subscription count: 1' "$T/topico.log" | grep -q 'Node name: plotjuggler'; conta $? "o PlotJuggler achou /gros/prova na lista e assinou" "$T/topico.log"
    ! grep -aqi 'missing package' "$T/pj-vivo.log"; conta $? "sem o aviso de pacote faltando"
    log "PlotJuggler com o .db3 avulso, pela ação de dois cliques"
    ls "$T"/corpus/ros/metadata.yaml 2>/dev/null
    # shellcheck disable=SC2016
    no_x bash -c '
        /usr/lib/gros/mime/acao plotjuggler "$T/corpus/ros/gravacao.db3" >"$T/pj-db3.log" 2>&1 &
        espera 40 xdotool search --name "Select ROS"; sleep 3
        import -window root "$FOTOS/plotjuggler-db3-topicos.png"
        xdotool key ctrl+a; sleep 1; xdotool key Return; sleep 4
        import -window root "$FOTOS/plotjuggler-db3.png"; pkill -f lib/plotjuggler/plotjuggler; wait 2>/dev/null'
    grep -aq 'rosbag loaded the data' "$T/pj-db3.log"; conta $? "gravacao.db3 do corpus carregada" "$T/pj-db3.log"
}

parte_layout() {
    log "gros mode ros --abrir"
    apt_ openbox xdotool x11-utils imagemagick xvfb xauth dbus-daemon konsole
    mkdir -p ~/.config/gros; printf '[modo ros]\nacoes =\n' > ~/.config/gros/ros.conf
    export T FOTOS
    # shellcheck disable=SC2016
    LIBGL_ALWAYS_SOFTWARE=1 no_x bash -c '
        gros mode ros --abrir >"$T/modo.log" 2>&1; sleep 15
        ps -eo pid,args >"$T/processos.log"
        k="$(pgrep -x konsole | head -1)"
        busctl --user call "org.kde.konsole-$k" /Windows/1 org.kde.konsole.Window viewHierarchy >"$T/paineis.log" 2>&1
        import -window root "$FOTOS/layout.png"
        w="$(xdotool search --class konsole | tail -1)"; xdotool windowactivate --sync "$w" windowsize "$w" 1200 500; sleep 2
        import -window root "$FOTOS/layout-konsole.png"
        gros mode normal >/dev/null 2>&1; pkill konsole; pkill rviz2'
    cat "$T/modo.log" "$T/paineis.log"
    grep -q 'konsole (2 painéis), rviz2' "$T/modo.log"; conta $? "o gros diz que abriu os dois" "$T/modo.log"
    [ "$(grep -c 'bash --rcfile /usr/share/gros/ros/bashrc-ros' "$T/processos.log")" = 2 ]; conta $? "dois terminais, os dois com o ambiente do ROS" "$T/processos.log" 60
    grep -oE '\[[0-9]+[|,][^]]*\]' "$T/paineis.log" >/dev/null; conta $? "o Konsole mostra dois painéis lado a lado" "$T/paineis.log"
    grep -q 'rviz2.* -d /usr/share/gros/ros/perfis/lite/rviz/nav2_leve.rviz' "$T/processos.log"; conta $? "RViz com a tela leve"
}

parte_placa() {
    log "micro-ROS: agente, biblioteca e placa simulada"
    apt_ qemu-system-arm gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-newlib debhelper dh-python fakeroot
    tools/ros-deb/construir.py microxrcedds_agent micro_ros_agent --instalar-deps --isolar-rede --instalar >"$T/agente.log" 2>&1
    conta $? "agente compilado e instalado" "$T/agente.log" 40; cpu_
    { python3 tools/externos.py baixar micro-ros-arduino && python3 tools/externos.py montar micro-ros-arduino; } >"$T/lib.log" 2>&1 \
        && sudo dpkg -i dist/extras/micro-ros-arduino_*.deb >>"$T/lib.log" 2>&1
    conta $? "pacote da biblioteca montado e instalado" "$T/lib.log"; ls -la dist/extras/*.deb
    python3 tools/externos.py lint micro-ros-arduino; conta $? "lintian da biblioteca"
    tools/ros-deb/testar-placa.sh; conta $? "a placa simulada conversa com o agente"
}

parte_antigo() {
    log "Humble e Jazzy em contêiner (podman sem root)"
    apt_ openbox xdotool x11-utils imagemagick xvfb xauth dbus-daemon podman uidmap slirp4netns passt fuse-overlayfs
    export T FOTOS; export -f espera ros
    local d a=/usr/lib/gros/ros/antigo
    gros ros domain 23 >/dev/null 2>&1
    for d in humble jazzy; do
        # como no terminal do ROS do sistema: o ambiente do Lyrical está carregado
        # shellcheck disable=SC2016
        ros "$a" "$d" bash -c 'echo "distro=$ROS_DISTRO dominio=$ROS_DOMAIN_ID"; env | grep -c lyrical; command -v rviz2' >"$T/$d.log" 2>"$T/$d.err"
        grep -q "distro=$d dominio=23" "$T/$d.log" && grep -qx 0 "$T/$d.log" && grep -qx "/opt/ros/$d/bin/rviz2" "$T/$d.log"
        conta $? "$d: ambiente próprio, sem nada do Lyrical, no domínio 23" "$T/$d.err" 40; cat "$T/$d.log"
        ros "$a" "$d" timeout 60 ros2 topic pub -r 5 /do_antigo std_msgs/msg/String "{data: ola do $d}" >/dev/null 2>&1 &
        ros timeout 50 ros2 topic echo --once /do_antigo std_msgs/msg/String >"$T/$d-ida.log" 2>&1
        grep -q "ola do $d" "$T/$d-ida.log"; conta $? "$d → Lyrical: a mensagem chega" "$T/$d-ida.log"
        wait
        ros timeout 60 ros2 topic pub -r 5 /do_lyrical std_msgs/msg/String "{data: ola do lyrical}" >/dev/null 2>&1 &
        ros "$a" "$d" timeout 50 ros2 topic echo --once /do_lyrical std_msgs/msg/String >"$T/$d-volta.log" 2>&1
        grep -q "ola do lyrical" "$T/$d-volta.log"; conta $? "Lyrical → $d: a mensagem chega" "$T/$d-volta.log"
        wait
        export d a
        # shellcheck disable=SC2016
        LIBGL_ALWAYS_SOFTWARE=1 no_x bash -c '
            ros "$a" "$d" rviz2 >"$T/$d-rviz.log" 2>&1 &
            espera 60 xdotool search --name RViz; sleep 5; xdotool search --name RViz >"$T/$d-janela.log"
            import -window root "$FOTOS/rviz-$d.png"; pkill -f lib/rviz2/rviz2; pkill rviz2; wait 2>/dev/null'
        [ -s "$T/$d-janela.log" ]; conta $? "$d: a janela do RViz abre na tela do sistema" "$T/$d-rviz.log"
    done
}

preparar
for parte; do
    case "$parte" in tb4|plotjuggler|layout|placa|antigo) "parte_$parte" ;; *) echo "parte desconhecida: $parte" >&2; exit 2 ;; esac
done
echo; if [ $falhas = 0 ]; then echo "COMPLEMENTOS DO ROS: tudo certo ($*)"; else echo "COMPLEMENTOS DO ROS: $falhas falha(s)"; exit 1; fi
