#!/bin/bash
# Aceitação dos .deb de dist/ros/ num Ubuntu 26.04 LIMPO + repositório do ROS (ADR 0017).
# Prova que as dependências declaradas bastam (o sistema da forja já tem o ROS desktop inteiro e esconderia
# uma dependência esquecida) e que os programas sobem: pacote listado, --help, nó do LiDAR sem porta.
#
# Uso (root): tools/ros-deb/testar-instalacao.sh [chroot-base] [dir-de-trabalho]     (ou: make fumaca-ros-deb)
#   padrão: base /srv/gros-lab/chroots/resolute, trabalho em /srv/gros-lab/ros-deb/
# Precisa de rede (archive.ubuntu.com e packages.ros.org). Desmonta e apaga a cópia no fim.
# Na forja, dentro do lock das tarefas pesadas:  sudo flock /srv/gros-lab/pesado.lock make fumaca-ros-deb
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
BASE="${1:-${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}}"
LUGAR="${2:-/srv/gros-lab/ros-deb}"
# chave do ROS: a MESMA que o gros-repos entrega (e que tests/test_fornecedores.py confere), sem download
REPOS="$RAIZ/packages/gros-repos/raiz/usr/share"
CHAVE="$REPOS/keyrings/gros-ros.gpg"
ROS_FP="$(sed -n 's/^X-Gros-Impressao: *//p' "$REPOS/gros/repos/ros.sources")"
ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c["distro"][sys.argv[2]])' "$RAIZ/distro.conf" "$1"; }
ROS="$(ler ros)"; CODINOME="$(ler codinome_base)"

# o chaveiro tem de ter EXATAMENTE uma chave primária, a esperada (uma segunda chave anexada reprova);
# vem antes de exigir root para o pytest poder provar (tests/test_ros_deb.py)
[ -s "$CHAVE" ] && [ -n "$ROS_FP" ] || { echo "falta $CHAVE ou a impressão digital no ros.sources" >&2; exit 1; }
GNUPGHOME="$(mktemp -d)"; export GNUPGHOME
primarias="$(gpg --batch --show-keys --with-colons "$CHAVE" 2>/dev/null \
             | awk -F: '/^pub:/ {pub = 1; next} pub && /^fpr:/ {print $10; pub = 0}' || true)"
rm -rf "$GNUPGHOME"; unset GNUPGHOME
[ "$primarias" = "$ROS_FP" ] || { echo "chaveiro do ROS inesperado (esperava só $ROS_FP): $(echo "$primarias" | tr '\n' ' ')" >&2; exit 1; }

[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado em $BASE" >&2; exit 1; }
# o dist/ros não vai no git: o que faltar é compilado agora, num chroot limpo (uns minutos numa máquina de 4 CPUs)
faltam=()
for receita in $(sed -n 's/^\[\(.*\)\]$/\1/p' "$RAIZ/tools/ros-deb/fontes.ini"); do
    compgen -G "$RAIZ/dist/ros/ros-$ROS-${receita//_/-}_*.deb" >/dev/null || faltam+=("$receita")
done
if [ ${#faltam[@]} -gt 0 ]; then
    echo ">> faltam em dist/ros: ${faltam[*]}; compilando"
    GROS_CHROOT_BASE="$BASE" "$RAIZ/tools/ros-deb/construir-limpo.sh" "${faltam[@]}"
fi

mkdir -p "$LUGAR"
T="$(mktemp -d "$LUGAR/instalacao.XXXXXX")"
limpar() {
    # processo que tenha sobrado lá dentro (nó ROS, agente) não pode segurar a desmontagem
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in dev/shm dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
echo ">> copiando a base para $T"
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"
# /dev PRIVADO: o pts e o shm montados por cima não podem se propagar para o /dev da forja
mount --bind /dev "$T/dev"; mount --make-private "$T/dev"
mount -t devpts devpts "$T/dev/pts" -o newinstance,ptmxmode=0666
mount -t tmpfs shm "$T/dev/shm"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true

dentro() { chroot "$T" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
# domínio próprio e só localhost: não conversa com simulações de outros na mesma máquina
ros() { dentro bash -c "source /opt/ros/$ROS/setup.bash && export ROS_DOMAIN_ID=77 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOG_DIR=/tmp/roslog && $1"; }
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }

echo ">> repositório do ROS (chave do gros-repos, conferida: $ROS_FP)"
# nada além do repositório entra antes do teste (curl/gnupg na base poderiam esconder dependência faltando)
install -m 0644 "$CHAVE" "$T/usr/share/keyrings/gros-ros.gpg"
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/gros-ros.gpg] http://packages.ros.org/ros2/ubuntu $CODINOME main" \
    > "$T/etc/apt/sources.list.d/ros2.list"
dentro apt-get update -qq

echo ">> instalando dist/ros/*.deb (+ ros2run/ros2pkg só para o teste)"
mkdir -p "$T/tmp/deb" && cp "$RAIZ"/dist/ros/*.deb "$T/tmp/deb/"
# ${Package} é do dpkg-query, não do shell
# shellcheck disable=SC2016
antes="$(dentro dpkg-query -W -f='${Package}\n' | wc -l)"
if ! dentro sh -c "apt-get install -y -q --no-install-recommends /tmp/deb/*.deb ros-$ROS-ros2run ros-$ROS-ros2pkg" > "$T/tmp/apt.log" 2>&1; then
    tail -n 30 "$T/tmp/apt.log"; echo "FALHA: instalação"; exit 1
fi
# shellcheck disable=SC2016
depois="$(dentro dpkg-query -W -f='${Package}\n' | wc -l)"
echo "   $((depois - antes)) pacotes instalados sobre a base"

echo ">> conferindo"
for d in "$T"/tmp/deb/*.deb; do
    p="$(dpkg-deb -f "$d" Package)"
    if dentro sh -c "dpkg-query -W -f='\${Status}' $p | grep -q 'install ok installed'"; then ok "$p instalado"; else falha "$p instalado"; fi
done
lista="$(ros 'ros2 pkg list' 2>&1 || true)"
for p in ldlidar_stl_ros2 micro_ros_agent plotjuggler_ros; do
    if grep -qx "$p" <<<"$lista"; then ok "ros2 pkg list mostra $p"; else falha "ros2 pkg list mostra $p"; fi
done
# o rviz2 dos viewer_*.launch.py é opcional (Suggests), e NÃO pode ter vindo junto
ld="$(ls "$T"/tmp/deb/ros-"$ROS"-ldlidar-stl-ros2_*.deb)"
if dpkg-deb -f "$ld" Suggests | grep -q "ros-$ROS-rviz2" && ! dentro test -d "/opt/ros/$ROS/share/rviz2"; then
    ok "ldlidar: rviz2 só como Suggests (não instalado)"
else
    falha "ldlidar: rviz2 como Suggests e fora da instalação"
fi

set +e
saida="$(ros 'timeout 60 ros2 run micro_ros_agent micro_ros_agent --help' 2>&1)"; rc=$?
set -e
# o agente de fábrica sai com 1 depois de imprimir a ajuda (create() devolve falso); o que importa é responder
if { [ $rc -eq 0 ] || [ $rc -eq 1 ]; } && grep -q "Available arguments" <<<"$saida" && grep -q "pseudoterminal" <<<"$saida"; then
    ok "micro_ros_agent --help responde (uso completo, rc=$rc)"
else
    falha "micro_ros_agent --help (rc=$rc)"; echo "$saida" | tail -n 15
fi

# agente de verdade, sem placa: abre um pseudo-terminal (caminho do transporte serial) e é parado com SIGINT
set +e
saida="$(ros 'timeout -k 5 -s INT 25 ros2 run micro_ros_agent micro_ros_agent pseudoterminal -v6' 2>&1)"; rc=$?
set -e
if grep -q "Pseudoterminal opened at" <<<"$saida" && [ $rc -ne 139 ] && [ $rc -ne 134 ]; then
    ok "micro_ros_agent pseudoterminal abre o pty e para com SIGINT (rc=$rc)"
else
    falha "micro_ros_agent pseudoterminal (rc=$rc)"; echo "$saida" | tail -n 15
fi
set +e
saida="$(ros 'timeout -k 5 -s INT 25 ros2 run micro_ros_agent micro_ros_agent udp4 -p 8888 -v6' 2>&1)"; rc=$?
set -e
if grep -q "running" <<<"$saida" && grep -q "8888" <<<"$saida" && [ $rc -ne 139 ] && [ $rc -ne 134 ]; then
    ok "micro_ros_agent udp4 -p 8888 sobe e para com SIGINT (rc=$rc)"
else
    falha "micro_ros_agent udp4 (rc=$rc)"; echo "$saida" | tail -n 15
fi
# o launch file que vem no pacote (importa launch e launch_ros: remendo 0001 do micro_ros_agent); ele não
# pede output='screen', e sem o OVERRIDE a saída do agente iria só para o log do launch
set +e
saida="$(ros 'OVERRIDE_LAUNCH_PROCESS_OUTPUT=screen timeout -k 5 -s INT 30 ros2 launch micro_ros_agent micro_ros_agent_launch.py' 2>&1)"; rc=$?
set -e
if grep -q "running" <<<"$saida" && grep -q "8888" <<<"$saida" && ! grep -q "exit code -\(6\|11\)" <<<"$saida"; then
    ok "launch micro_ros_agent_launch.py sobe o agente em UDP 8888"
else
    falha "launch micro_ros_agent_launch.py (rc=$rc)"; echo "$saida" | tail -n 15
fi

# LiDAR sem LiDAR: tem de reclamar da porta e sair com 1 — sem segfault/abort (139/134)
set +e
saida="$(ros 'timeout 60 ros2 run ldlidar_stl_ros2 ldlidar_stl_ros2_node --ros-args -p product_name:=LDLiDAR_LD06 -p port_name:=/dev/ldlidar -p port_baudrate:=230400 -p topic_name:=scan' 2>&1)"; rc=$?
set -e
if [ $rc -eq 1 ] && grep -q "serial is not open:/dev/ldlidar" <<<"$saida"; then
    ok "nó do LD06 sem porta: erro claro e saída 1 (sem crash)"
else
    falha "nó do LD06 sem porta (rc=$rc)"; echo "$saida" | tail -n 15
fi
set +e
saida="$(ros 'timeout -k 5 -s INT 30 ros2 launch ldlidar_stl_ros2 ld19.launch.py' 2>&1)"; rc=$?
set -e
# (o "exit code -2" do TF no fim é o SIGINT do timeout chegando duas vezes; o que reprova é o TF não publicar)
if grep -q "<port_name>: /dev/ldlidar" <<<"$saida" && grep -q "LDLiDAR_LD19" <<<"$saida" \
   && grep -q "ldlidar_stl_ros2_node-1\]: process has died.*exit code 1," <<<"$saida" \
   && grep -q "publishing transform" <<<"$saida" && ! grep -q "Frame id must not be empty" <<<"$saida"; then
    ok "launch ld19: porta padrão /dev/ldlidar, nó sai com 1 (sem crash) sem LiDAR, TF estático publica"
else
    falha "launch ld19 (rc=$rc)"; echo "$saida" | tail -n 15
fi
set +e
saida="$(ros 'timeout -k 5 -s INT 30 ros2 launch ldlidar_stl_ros2 ld06.launch.py port_name:=/dev/ttyUSB7' 2>&1)"; rc=$?
set -e
if grep -q "<port_name>: /dev/ttyUSB7" <<<"$saida"; then
    ok "launch ld06 port_name:=/dev/ttyUSB7 é respeitado"
else
    falha "launch ld06 port_name (rc=$rc)"; echo "$saida" | tail -n 15
fi

echo ">> remoção"
if dentro sh -c "apt-get purge -y -qq $(for d in "$T"/tmp/deb/*.deb; do dpkg-deb -f "$d" Package; done | tr '\n' ' ') >/dev/null 2>&1"; then
    ok "purge dos pacotes do GROS"
else
    falha "purge"
fi

echo
if [ "$falhas" -eq 0 ]; then echo "INSTALAÇÃO ROS-DEB: tudo certo"; else echo "INSTALAÇÃO ROS-DEB: $falhas falha(s)"; exit 1; fi
