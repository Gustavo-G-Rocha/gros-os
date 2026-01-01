#!/bin/bash
# Arquivos ROS do corpus e as ações do Dolphin contra o ROS 2 de verdade (plano mestre 8.3, "ROS e robótica").
# Precisa de /opt/ros/<distro> com rosbag2 (sqlite3 + mcap), xacro, urdf, nav2_map_server, robot_state_publisher,
# plotjuggler e Gazebo (gz). Simulação roda com flock no /srv/gros-lab/sim.lock (um por vez na forja).
#
# Uso: tests/corpus-ros.sh [--sem-gazebo] [--sem-rviz]       Relatório: build/corpus/ros.md
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
GAZEBO=1; RVIZ=1
for a in "$@"; do case "$a" in --sem-gazebo) GAZEBO=0;; --sem-rviz) RVIZ=0;; esac; done
DISTRO="$(sed -n 's/^ros *= *//p' "$RAIZ/distro.conf")"
[ -f "/opt/ros/$DISTRO/setup.bash" ] || { echo "ROS 2 $DISTRO não está instalado" >&2; exit 2; }
set +u; . "/opt/ros/$DISTRO/setup.bash"; set -u
# isolado de qualquer outro ROS na máquina
export ROS_DOMAIN_ID=$(( 100 + RANDOM % 100 )) ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST RCUTILS_COLORIZED_OUTPUT=0
export ROS_LOG_DIR="$(mktemp -d)" ROS_HOME="$(mktemp -d)"
T="$(mktemp -d)"
trap 'kill $(jobs -p) 2>/dev/null; ros2 daemon stop >/dev/null 2>&1; rm -rf "$T" "$ROS_LOG_DIR" "$ROS_HOME"' EXIT
python3 "$RAIZ/mime/corpus.py" gerar "$T/c" --grupo ros >/dev/null || { echo "não consegui gerar o corpus" >&2; exit 2; }
C="$T/c/ros"
SHARE="$RAIZ/packages/gros-mime/raiz/usr/share/gros/mime"
ACAO="$RAIZ/packages/gros-mime/raiz/usr/lib/gros/mime/acao"
LOCK=/srv/gros-lab/sim.lock
[ -w "$(dirname "$LOCK")" ] || LOCK="$T/sim.lock"
SAIDA="$RAIZ/build/corpus"; mkdir -p "$SAIDA"
RELATORIO=("# Corpus — arquivos e ações do ROS 2 ($DISTRO) de verdade" ""
           "Gerado por \`tests/corpus-ros.sh\` em \`$(hostname)\`, ROS_DOMAIN_ID=$ROS_DOMAIN_ID (só localhost)." ""
           "| Conferência | Resultado | Detalhe |" "|---|---|---|")
falhas=0
registra() {   # registra <descrição> <0|1> <detalhe>
    local d="${3//|//}"; d="${d//$'\n'/ }"
    if [ "$2" = 0 ]; then echo "  ok    $1"; RELATORIO+=("| $1 | ok | ${d:0:160} |")
    else echo "  FALHA $1 — ${d:0:200}"; RELATORIO+=("| $1 | **FALHOU** | ${d:0:160} |"); falhas=$((falhas + 1)); fi
}
roda() {       # roda <descrição> <grep-esperado|-> comando...
    local desc="$1" espera="$2"; shift 2
    local out; out="$("$@" 2>&1)"; local rc=$?
    if [ "$espera" != - ]; then
        grep -qE -- "$espera" <<<"$out" && rc=0 || rc=1
        registra "$desc" "$rc" "$(grep -E -m2 -- "$espera" <<<"$out" | tr '\n' ' ')$([ $rc = 0 ] || tail -2 <<<"$out" | tr '\n' ' ')"
    else
        registra "$desc" "$rc" "$(head -2 <<<"$out" | tr '\n' ' ')"
    fi
}
# espera_topico <tópico> <regex> <segundos>: lê uma mensagem do tópico
# espera_topico <tópico> <tipo> <regex> <segundos> [durabilidade]: uma mensagem inteira (sem cortar texto longo)
espera_topico() {
    timeout "$4" ros2 topic echo --once --full-length --qos-reliability reliable --qos-durability "${5:-volatile}" \
        "$1" "$2" 2>&1 | grep -E -m1 -o -- "$3" | cut -c1-200
}

echo ">> bags"
roda "ros2 bag info: rosbag2 sqlite3 (.db3)" "Messages: +2" ros2 bag info "$C/gravacao.db3"
roda "ros2 bag info: MCAP (.mcap)" "Messages: +2" ros2 bag info "$C/gravacao.mcap"
roda "ros2 bag info: tópico e tipo no .mcap" "/gros/corpus.*std_msgs/msg/String" ros2 bag info "$C/gravacao.mcap"
for bag in gravacao.mcap gravacao.db3; do
    # o assinante sobe antes; o play começa depois (as mensagens do bag são voláteis). O --delay dá tempo
    # para o DDS casar o publicador novo do play com o assinante antes da 1ª mensagem (forja carregada perdia)
    ( sleep 6; timeout 30 ros2 bag play --delay 3 "$C/$bag" >"$T/play.log" 2>&1 ) &
    out="$(espera_topico /gros/corpus std_msgs/msg/String '^data: (GROS|corpus)$' 45)"
    wait
    registra "ros2 bag play ($bag) publica /gros/corpus" $([ -n "$out" ]; echo $?) "$out $([ -n "$out" ] || tail -2 "$T/play.log")"
done

out="$(DISPLAY= WAYLAND_DISPLAY= "$ACAO" bag-info "$C/gravacao.bag" 2>&1)"; rc=$?
[ "$rc" = 2 ] && grep -q "ROS 1" <<<"$out"
registra "Informações do bag (.bag do ROS 1): aviso em vez do erro do rosbag2" $? "rc=$rc; ${out:0:150}"

echo ">> URDF e Xacro"
roda "check_urdf: robo.urdf" "Successfully Parsed" check_urdf "$C/robo.urdf"
xacro "$C/robo.urdf.xacro" > "$T/xacro.urdf" 2>"$T/xacro.err"; registra "xacro: robo.urdf.xacro expande" $? "$(head -c 160 "$T/xacro.err")"
roda "check_urdf: saída do xacro" "Successfully Parsed" check_urdf "$T/xacro.urdf"
for modelo in robo.urdf robo.urdf.xacro; do
    GROS_ARQUIVO="$C/$modelo" timeout 60 ros2 launch "$SHARE/robo.launch.py" rviz:=false gui:=false >"$T/robo.log" 2>&1 &
    pid=$!
    out="$(espera_topico /robot_description std_msgs/msg/String '<robot name="[a-z_]+"' 50 transient_local)"
    registra "Visualizar robô ($modelo): /robot_description publicado" $([ -n "$out" ]; echo $?) \
        "$(grep -m1 -o 'GROS: robô.*' "$T/robo.log") $out $([ -n "$out" ] || tail -3 "$T/robo.log" | tr '\n' ' ')"
    kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
done

echo ">> mapa PGM + YAML"
GROS_ARQUIVO="$C/mapa.yaml" timeout 80 ros2 launch "$SHARE/mapa.launch.py" rviz:=false >"$T/mapa.log" 2>&1 &
pid=$!
out="$(timeout 60 ros2 topic echo --once --qos-reliability reliable --qos-durability transient_local /map \
       nav_msgs/msg/OccupancyGrid --field info 2>&1 | tr '\n' ' ')"
grep -q "width: 20" <<<"$out" && grep -q "height: 20" <<<"$out" && grep -q "resolution: 0.05" <<<"$out"
registra "Abrir como mapa: map_server publica /map 20x20 a 0,05 m" $? "$(grep -o 'resolution: [0-9.]*' <<<"$out") $(grep -o 'width: [0-9]*' <<<"$out") $(grep -o 'height: [0-9]*' <<<"$out") $(grep -q width <<<"$out" || tail -3 "$T/mapa.log" | tr '\n' ' ')"
kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null

echo ">> launch"
roda "ros2 launch teste.launch.py" "launch.py ok" timeout 60 ros2 launch "$C/teste.launch.py"
roda "ros2 launch teste.launch.xml" "launch.xml ok" timeout 60 ros2 launch "$C/teste.launch.xml"
roda "ros2 launch teste.launch.yaml" "launch.yaml ok" timeout 60 ros2 launch "$C/teste.launch.yaml"

if [ "$GAZEBO" = 1 ] && command -v gz >/dev/null; then
    echo ">> SDF e Gazebo (com $LOCK)"
    roda "gz sdf -k mundo.sdf" "Valid" gz sdf -k "$C/mundo.sdf"
    roda "gz sdf -k arena.world" "Valid" gz sdf -k "$C/arena.world"
    flock "$LOCK" timeout 120 gz sim -s -r -v 4 --iterations 20 "$C/mundo.sdf" >"$T/gz-com.log" 2>&1
    grep -q "systems::Physics" "$T/gz-com.log"; registra "Gazebo normal carrega a física (referência)" $? "$(grep -m1 -o 'Loaded system \[gz::sim::systems::Physics\][^|]*' "$T/gz-com.log")"
    GZ_SIM_SERVER_CONFIG_PATH="$SHARE/sem-fisica.config" flock "$LOCK" timeout 120 gz sim -s -r -v 4 --iterations 20 "$C/mundo.sdf" >"$T/gz-sem.log" 2>&1
    rc=$?
    ! grep -q "systems::Physics" "$T/gz-sem.log" && grep -q "SceneBroadcaster" "$T/gz-sem.log"
    registra "Abrir mundo (sem física): servidor sobe sem o sistema de física" $? "rc=$rc; $(grep -o 'Loaded system \[[^]]*\]' "$T/gz-sem.log" | sort -u | tr '\n' ' ')"
else
    echo ">> Gazebo pulado"
fi

if [ "$RVIZ" = 1 ] && command -v xvfb-run >/dev/null; then
    echo ">> PlotJuggler pela ação do gros-mime (dois cliques no .mcap; X virtual, com $LOCK)"
    # o binário fica em /opt/ros/<distro>/lib/plotjuggler/ (fora do PATH): a ação usa o ros2 run.
    # Um gros de mentira só para o "gros ros on" (o ambiente do ROS já está carregado aqui).
    mkdir -p "$T/bin"
    printf '#!/bin/sh\n[ "$1 $2" = "ros on" ] && echo "source /opt/ros/%s/setup.bash"\n' "$DISTRO" > "$T/bin/gros"
    chmod +x "$T/bin/gros"
    if [ -x "/opt/ros/$DISTRO/lib/plotjuggler/plotjuggler" ]; then
        roda "ros2 run plotjuggler plotjuggler --help passa as opções (--datafile)" "datafile" \
            timeout 40 xvfb-run -a -s "-screen 0 1280x800x24" ros2 run plotjuggler plotjuggler --help
        PATH="$T/bin:$PATH" flock "$LOCK" timeout -k 5 40 xvfb-run -a -s "-screen 0 1280x800x24" \
            "$ACAO" plotjuggler "$C/gravacao.mcap" >"$T/pj.log" 2>&1
        rc=$?
        [ "$rc" = 124 ] && ! grep -qiE "not found|não está instalado|no executable" "$T/pj.log"
        registra "PlotJuggler pela ação (gravacao.mcap) abre e fica de pé (morto pelo timeout)" $? \
            "rc=$rc; $(grep -iE -m2 'error|not found|não' "$T/pj.log" | tr '\n' ' ')"
    else
        registra "PlotJuggler pela ação (gravacao.mcap)" 1 "ros-$DISTRO-plotjuggler não está instalado (vem no gros-ros)"
    fi

    echo ">> RViz com a configuração do corpus (X virtual, com $LOCK)"
    flock "$LOCK" timeout 45 xvfb-run -a -s "-screen 0 1280x800x24" rviz2 -d "$C/visao.rviz" >"$T/rviz.log" 2>&1
    rc=$?
    [ "$rc" = 124 ] && ! grep -qiE "error.*(config|yaml)|failed to load" "$T/rviz.log"
    registra "rviz2 -d visao.rviz abre e fica de pé (morto pelo timeout)" $? "rc=$rc; $(grep -iE -m2 'error|warn' "$T/rviz.log" | tr '\n' ' ')"
fi

RELATORIO+=("" "**$([ $falhas = 0 ] && echo "Tudo certo" || echo "$falhas falha(s)").**" "")
printf '%s\n' "${RELATORIO[@]}" > "$SAIDA/ros.md"
echo; echo "relatório: $SAIDA/ros.md"
[ $falhas = 0 ] && echo "ROS: tudo certo" || { echo "ROS: $falhas falha(s)"; exit 1; }
