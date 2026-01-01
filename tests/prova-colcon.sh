#!/bin/bash
# O ADR 0031 com o ROS de verdade: instala o ROS e usa o colcon, o rosdep, o systemd e o tmpfiles do sistema. Não entra no `make teste`.
# Só em máquina descartável do GitHub, porque mexe no apt, em /usr/lib/gros e na memória da conta:
#   python forja/ponte.py rodar HEAD 'tests/prova-colcon.sh uso' --id k20-uso --limite 60
# Partes: uso                    terminal, workspace, build com ccache e mold, erro, mixins, rosdep, logs, doctor (~10 min)
#         medir GB RODADA...     tempo e RAM de quatro pacotes do navigation2 (ver medir-colcon.py)
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$RAIZ" || exit 1
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "só numa máquina do GitHub (pela ponte)" >&2; exit 2; }
parte="${1:-uso}"; shift || true
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" LC_ALL=C.UTF-8
falhas=0
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then echo "  ok    $desc"; else echo "  FALHA $desc"; falhas=$((falhas + 1)); fi; }

echo ">> ROS"
sudo cp packages/gros-repos/raiz/usr/share/keyrings/gros-ros.gpg /usr/share/keyrings/gros-ros.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/gros-ros.gpg] http://packages.ros.org/ros2/ubuntu resolute main" \
    | sudo tee /etc/apt/sources.list.d/ros2.list >/dev/null
sudo apt-get update -qq
pacotes="ros-lyrical-ros-base ros-dev-tools ccache mold ninja-build git"
[ "$parte" = uso ] || pacotes="$pacotes ros-lyrical-navigation2"
# shellcheck disable=SC2086
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends $pacotes > /tmp/apt.log 2>&1 \
    || { tail -30 /tmp/apt.log; echo "não instalei o ROS"; exit 1; }

echo ">> os arquivos do GROS, dos .deb"
make deb > /tmp/deb.log 2>&1 || { tail -20 /tmp/deb.log; exit 1; }
for p in gros-core gros-desktop gros-ros-lite; do
    sudo rm -rf "/tmp/x-$p"; dpkg-deb -x dist/${p}_*.deb "/tmp/x-$p" || exit 1
done
sudo mkdir -p /usr/lib/gros /usr/share/gros /etc/gros /usr/share/user-tmpfiles.d
sudo cp -a --no-preserve=ownership /tmp/x-gros-core/usr/lib/gros/. /usr/lib/gros/
sudo cp -a --no-preserve=ownership /tmp/x-gros-core/etc/gros/. /etc/gros/
sudo cp -a --no-preserve=ownership /tmp/x-gros-core/usr/bin/gros /usr/bin/
sudo cp -a --no-preserve=ownership /tmp/x-gros-desktop/usr/lib/gros/ros /tmp/x-gros-ros-lite/usr/lib/gros/ros /usr/lib/gros/
sudo cp -a --no-preserve=ownership /tmp/x-gros-desktop/usr/share/gros/ros /tmp/x-gros-ros-lite/usr/share/gros/ros /usr/share/gros/
sudo cp -a --no-preserve=ownership /tmp/x-gros-ros-lite/etc/ros /etc/
sudo cp -a --no-preserve=ownership /tmp/x-gros-ros-lite/usr/share/user-tmpfiles.d/. /usr/share/user-tmpfiles.d/
sudo cp -a --no-preserve=ownership /tmp/x-gros-ros-lite/usr/lib/systemd/user/. /usr/lib/systemd/user/
WRAPPERS=/usr/lib/gros/ros/bin

if [ "$parte" = medir ]; then
    D="$HOME/medida"; mkdir -p "$D/src"
    versao="$(dpkg-query -W -f='${Version}' ros-lyrical-navigation2 | cut -d- -f1)"
    echo ">> navigation2 $versao, $(gcc --version | head -1), ninja $(ninja --version), $(cmake --version | head -1)"
    git clone -q --depth 1 -b "$versao" https://github.com/ros-navigation/navigation2 "$D/src/navigation2" || exit 1
    ( set +u; . /opt/ros/lyrical/setup.bash
      cd "$D/src/navigation2" && "$WRAPPERS/rosdep" install --from-paths nav2_costmap_2d nav2_controller nav2_planner nav2_mppi_controller \
          --ignore-src -y ) > /tmp/rosdep.log 2>&1 || { tail -20 /tmp/rosdep.log; exit 1; }
    gb="$1"; shift
    python3 tests/medir-colcon.py medir "$D" "$gb" "$@" || exit 1
    [ ! -s "$D/arquivos.jsonl" ] || python3 tests/medir-colcon.py simular "$D"
    exit 0
fi

echo ">> pytest com o ROS (o teste que a suíte pula)"
python3 -m pytest -q tests/test_colcon.py; confere "test_colcon.py inteiro" test $? = 0

echo ">> gros ros novo e build"
gros ros novo prova
WS=~/ros_ws/prova
confere "o .envrc e o CLAUDE.md estão lá"               test -e $WS/.envrc -a -e $WS/CLAUDE.md
( set +u; . /opt/ros/lyrical/setup.bash; cd $WS/src
  ros2 pkg create --build-type ament_cmake --license Apache-2.0 --node-name no_c --dependencies rclcpp --description x --maintainer-email a@exemplo.com --maintainer-name a pacote_c
  ros2 pkg create --build-type ament_python --license Apache-2.0 --node-name no_py --description x --maintainer-email a@exemplo.com --maintainer-name a pacote_py ) >/dev/null 2>&1
export CCACHE_DIR=/tmp/cc
gros ros build prova --json > /tmp/1.json 2>/tmp/1.err; echo "saiu $?"; cat /tmp/1.json; grep '^gros:' /tmp/1.err
confere "compilou os dois"                              jq -e '.ok and (.pacotes_ok | length == 2)' /tmp/1.json
confere "com teto de memória e pico medido"             jq -e '.limites.teto_bytes > 0 and .limites.pico_bytes > 0' /tmp/1.json
confere "Ninja"                                         grep -q 'CMAKE_GENERATOR:INTERNAL=Ninja' $WS/build/pacote_c/CMakeCache.txt
confere "ligado com o mold"                             grep -qa 'mold' <(readelf -p .comment $WS/build/pacote_c/no_c)
confere "symlink-install"                               test -L $WS/install/pacote_c/lib/pacote_c/no_c
confere "passou pelo ccache"                            bash -c "ccache --print-stats | grep -E '^cache_miss\s+[1-9]'"
rm -rf $WS/build $WS/install; gros ros build prova >/dev/null 2>&1
confere "de novo do zero: veio do ccache"               bash -c "ccache --print-stats | grep -E '^direct_cache_hit\s+[1-9]'"
echo ">> a fila de tarefas (10 arquivos de 1 s em cada pacote), com o Ninja e com o make"
F=~/ros_ws/fila; mkdir -p $F/src
for p in a b c; do
    mkdir $F/src/$p; echo "int main(){}" > $F/src/$p/m.cpp
    { echo "cmake_minimum_required(VERSION 3.20)"; echo "project($p CXX)"
      for i in 0 1 2 3 4 5 6 7 8 9; do echo "add_custom_command(OUTPUT o$i COMMAND /tmp/conta $p DEPENDS m.cpp)"; done
      echo "add_custom_target(t ALL DEPENDS o0 o1 o2 o3 o4 o5 o6 o7 o8 o9)"; echo "install(FILES m.cpp DESTINATION share)"; } > $F/src/$p/CMakeLists.txt
done
printf '#!/bin/sh\necho "+ $1" >> /tmp/conta.log; sleep 1; echo "- $1" >> /tmp/conta.log\n' > /tmp/conta; chmod +x /tmp/conta
maior() { awk '{n += $1 == "+" ? 1 : -1; if (n > m) m = n} END {print m}' /tmp/conta.log; }
for g in Ninja "Unix Makefiles"; do
    rm -rf $F/build $F/install /tmp/conta.log; CMAKE_GENERATOR="$g" gros ros build fila > /tmp/3.txt 2>&1; grep '^gros:\|ompilou' /tmp/3.txt
    echo "$g: no máximo $(maior) ao mesmo tempo com três pacotes, em $(nproc) CPUs"
    confere "$g: chega ao total e não passa"            test "$(maior)" = "$(nproc)"
    rm -rf $F/build $F/install /tmp/conta.log; CMAKE_GENERATOR="$g" gros ros build fila a > /tmp/3.txt 2>&1
    confere "$g: um pacote sozinho usa quase tudo ($(maior))" test "$(maior)" -ge $(($(nproc) - 1))
done
confere "nada sobrou em XDG_RUNTIME_DIR"                bash -c "! ls -d $XDG_RUNTIME_DIR/gros-colcon-*"
echo 'int main(){ return xis; }' > $WS/src/pacote_c/src/no_c.cpp
gros ros build prova pacote_c > /tmp/2.txt 2>&1; rc=$?; grep -v '^\[' /tmp/2.txt | tail -12
confere "pacote com erro: código de saída, e o erro do compilador na tela" bash -c "[ $rc != 0 ] && grep -q \"error: .xis. was not declared\" /tmp/2.txt && grep -q 'NÃO compilou' /tmp/2.txt"

echo ">> gros ros on digitado, prompt e mixins, num pseudoterminal"
printf '%s\n' 'echo "distro=[$ROS_DISTRO]"' 'type colcon | head -1' 'colcon mixin show build 2>/dev/null | grep "^- "' "cd $WS" \
    'colcon build --packages-select pacote_py --mixin sem-testes release >/dev/null 2>&1; echo "mixin=[$?]"' 'ros2 pkg prefix pacote_py' 'exit' \
    | script -qec "gros ros on $WS" /tmp/tela.txt >/dev/null 2>&1
sed 's/\x1b\[[0-9;?]*[a-zA-Z]//g' /tmp/tela.txt | grep -v '^Script' | head -40
confere "ROS_DISTRO vale no terminal"                   grep -q 'distro=\[lyrical\]' /tmp/tela.txt
confere "o colcon é o do GROS"                          grep -q 'colcon is a function' /tmp/tela.txt
confere "os cinco mixins aparecem no colcon"            bash -c "for m in ccache mold ninja release sem-testes; do grep -q -- \"- \$m\" /tmp/tela.txt || exit 1; done"
confere "--mixin compila"                               grep -q 'mixin=\[0\]' /tmp/tela.txt
confere "o workspace está no ambiente"                  grep -q "$WS/install/pacote_py" /tmp/tela.txt
confere "prompt com workspace, ramo e domínio"          grep -q '\[prova main dom:0\]' /tmp/tela.txt
confere "terminal comum segue sem o ROS"                bash -ic '[ -z "$ROS_DISTRO" ]'

echo ">> logs: o serviço de limpeza do systemd do usuário"
L=~/.local/state/ros/log; mkdir -p $L/velho $L/novo; echo x > $L/novo/a
for i in 1 2; do mkdir -p $L/grande$i; head -c 300M /dev/zero > $L/grande$i/x; touch -d "$((i + 1)) hours ago" $L/grande$i; done
systemctl --user daemon-reload
confere "o timer do usuário está ligado"                bash -c "systemctl --user list-dependencies timers.target | grep -q systemd-tmpfiles-clean.timer"
systemctl --user start systemd-tmpfiles-clean.service; systemctl --user status systemd-tmpfiles-clean.service --no-pager | head -12; ls $L
confere "a limpeza rodou bem"                           test "$(systemctl --user show -P Result systemd-tmpfiles-clean.service)" = success
confere "o teto tirou o mais antigo e só ele"           test ! -e $L/grande2 -a -e $L/grande1 -a -e $L/novo/a
rm -rf $L/grande1

echo ">> gros doctor"
gros doctor | grep DDS
confere "doctor sem os ajustes do kernel avisa"         bash -c "gros doctor | grep DDS | grep -q AVISO"
confere "e diz isso no --brief"                         bash -c "gros doctor --brief | grep -q 'DDS (kernel)'"
sudo install -m 0644 "$(find /tmp/x-gros-* -name 60-gros-ros.conf | head -1)" /etc/sysctl.d/ && sudo sysctl -q -p /etc/sysctl.d/60-gros-ros.conf
confere "com eles, o --brief não fala de DDS"           bash -c "! gros doctor --brief | grep -q DDS"

[ "$falhas" = 0 ] && echo "prova-colcon: tudo certo" || { echo "$falhas falha(s)"; exit 1; }
