#!/bin/bash
# dev_banco com PostgreSQL e MySQL de verdade, e rede_configurar com o NetworkManager de verdade (ADR 0050), num chroot do 26.04.
# O NetworkManager vive num espaço de rede próprio (unshare -n), ligado por um cabo virtual a um "roteador" de mentira: a rede desta
# máquina não é tocada. O servidor roda da árvore, como usuário comum com sudo sem senha. De mentira: o `gros svc` (não há systemd no
# chroot: um atalho chama o pg_ctlcluster e o mysqld) e a janela do dono (responde sim).
#
# Uso (root): tests/admin-chroot.sh [dir-do-chroot-base] [dir-de-trabalho]
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${2:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "sem chroot base em $BASE (rode make fumaca uma vez)" >&2; exit 1; }

# ---------------------------------------------------------------- parte de dentro: já nos espaços próprios de rede, montagem e PID
if [ "${3:-}" = DENTRO ]; then
    T="${4:?}"
    [ "$(readlink /proc/self/ns/net)" != "${GROS_REDE_DE_FORA:?}" ] || { echo "ainda na rede da máquina: parei" >&2; exit 1; }
    mount -t proc proc "$T/proc"; mount -t sysfs -o ro sys "$T/sys"; mount --rbind /dev "$T/dev"; mount --make-rprivate "$T/dev"
    mount -t tmpfs run "$T/run"
    falhas=0
    ok()    { echo "  ok    $*"; }
    falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
    confere() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; fi; }
    dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C.UTF-8 "$@"; }
    mcp() {
        dentro runuser -u dono -- env -C /home/dono HOME=/home/dono GROS_ETC=/opt/teste/etc GROS_ESTADO=/home/dono/e GROS_ESTADO_AGENTE=/home/dono/a \
            GROS_REGISTRO_DIR=/home/dono/r GROS_REGISTRO_SOCK=/nada GROS_JOURNAL=/home/dono/j GROS_PASTA_OPERADOR=/home/dono GROS_KDIALOG=/opt/teste/sim \
            WAYLAND_DISPLAY=w GROS_REDE_ALVOS=/opt/teste/alvos.json GROS_REDE_ESPERA_S=8 python3 /opt/teste/tests/mcp_cliente.py "$@" 2>&1 || true
    }
    como_dono() { dentro runuser -u dono -- "$@"; }
    deu()   { grep -q "^## $1 ok" "$T/tmp/s.txt" || { cat "$T/tmp/s.txt"; false; }; }
    negou() { { grep -q "^## $1 ERRO" "$T/tmp/s.txt" && grep -q -- "$2" "$T/tmp/s.txt"; } || { cat "$T/tmp/s.txt"; false; }; }

    echo ">> bancos"
    install -d -m 2775 -o "$(dentro id -u postgres)" -g "$(dentro id -g postgres)" "$T/run/postgresql"
    install -d -m 755 -o "$(dentro id -u mysql)" -g "$(dentro id -g mysql)" "$T/run/mysqld"
    for m in postgres mysql; do
        mcp dev_banco "{\"acao\":\"criar\",\"motor\":\"$m\",\"nome\":\"loja_nova\"}" > "$T/tmp/s.txt"
        confere "$m: ligou e criou o banco" deu dev_banco
        URL="$(sed -n 's/^ *"url": "\(.*\)",\{0,1\}$/\1/p' "$T/tmp/s.txt" | head -1)"; echo "        $URL"
        if [ "$m" = postgres ]; then
            confere "$m: a URL entra sem senha e cria tabela" test "$(como_dono psql -XAtq "$URL" -c 'create table t(x int); insert into t values (42); select x from t')" = 42
            confere "$m: a conta não é superusuário nem cria banco" test "$(como_dono psql -XAtq "$URL" -c 'select rolsuper or rolcreatedb from pg_roles where rolname = current_user')" = f
        else
            confere "$m: o soquete entra sem senha e cria tabela" test "$(como_dono mysql --no-defaults -NB loja_nova -e 'create table t(x int); insert into t values (42); select x from t')" = 42
            dentro mysql --no-defaults -e 'create database lojaXnova'
            confere "$m: não alcança o banco vizinho" test -z "$(como_dono mysql --no-defaults -NB -e "show databases like 'lojaXnova'")"
        fi
        mcp dev_banco "{\"acao\":\"criar\",\"motor\":\"$m\",\"nome\":\"loja_nova\"}" > "$T/tmp/s.txt"
        confere "$m: criar de novo é recusado" negou dev_banco 'já existe'
        mcp dev_banco "{\"acao\":\"apagar\",\"motor\":\"$m\",\"nome\":\"loja_nova\"}" dev_banco "{\"acao\":\"listar\",\"motor\":\"$m\"}" > "$T/tmp/s.txt"
        confere "$m: apagou, com o sim na janela" deu dev_banco
        confere "$m: não sobra na lista" grep -q '"bancos": \[\]' "$T/tmp/s.txt"
        mcp dev_banco "{\"acao\":\"desligar\",\"motor\":\"$m\"}" > "$T/tmp/s.txt"
        confere "$m: desligou" deu dev_banco
    done

    echo ">> NetworkManager"
    ip link set lo up
    unshare -n sleep 100000 & VIZ=$!; sleep 1
    ip link add lan0 type veth peer name viz0 netns "$VIZ"
    no_viz() { nsenter -t "$VIZ" -n "$@"; }
    no_viz ip link set lo up; no_viz ip addr add 192.168.77.1/24 dev viz0; no_viz ip link set viz0 up
    no_viz python3 -c '
import http.server
class R(http.server.BaseHTTPRequestHandler):
    def do_GET(s): s.send_response(204); s.end_headers()
    def log_message(*a): pass
http.server.HTTPServer(("192.168.77.1", 8000), R).serve_forever()' & sleep 1
    echo '{"alvos": [["roteador", "192.168.77.1", 8000, false]], "portal": ["192.168.77.1", 8000]}' > "$T/opt/teste/alvos.json"
    mkdir -p "$T/run/dbus"; dentro dbus-daemon --system --fork
    printf '[main]\nplugins=keyfile\n[keyfile]\nunmanaged-devices=none\n[device-lan]\nmatch-device=interface-name:lan0\nmanaged=1\n[connectivity]\nenabled=false\n' \
        > "$T/etc/NetworkManager/conf.d/99-teste.conf"
    dentro NetworkManager --no-daemon > "$T/tmp/nm.log" 2>&1 &
    for _ in $(seq 20); do dentro nmcli general status >/dev/null 2>&1 && break; sleep 1; done
    dentro nmcli connection add type ethernet ifname lan0 con-name casa ipv4.method manual ipv4.addresses 192.168.77.10/24 ipv4.gateway 192.168.77.1 ipv6.method disabled >/dev/null
    dentro nmcli -w 20 connection up casa || tail -20 "$T/tmp/nm.log"
    ip4() { ip -4 -o addr show lan0 | awk '{print $4}'; }
    confere "ponto de partida: 192.168.77.10" test "$(ip4)" = 192.168.77.10/24
    mcp rede_configurar '{"acao":"ip_fixo","conexao":"casa","endereco":"192.168.77.20/24","roteador":"192.168.77.1"}' > "$T/tmp/s.txt"
    confere "IP fixo bom: aceito" deu rede_configurar
    confere "endereço novo na placa" test "$(ip4)" = 192.168.77.20/24
    confere "nenhum ponto de volta aberto" test "$(dentro busctl get-property org.freedesktop.NetworkManager /org/freedesktop/NetworkManager org.freedesktop.NetworkManager Checkpoints)" = "ao 0"
    mcp rede_configurar '{"acao":"ip_fixo","conexao":"casa","endereco":"192.168.88.5/24","roteador":"192.168.88.1"}' > "$T/tmp/s.txt"
    confere "IP fixo que derruba a rede: desfeito e dito" negou rede_configurar 'voltei a rede como estava'
    sleep 2
    confere "endereço de antes na placa" test "$(ip4)" = 192.168.77.20/24
    confere "e na configuração guardada" test "$(dentro nmcli -g ipv4.addresses connection show casa)" = 192.168.77.20/24
    mcp rede_configurar '{"acao":"desativar","conexao":"casa"}' > "$T/tmp/s.txt"
    confere "desativar a que traz a internet: volta" negou rede_configurar 'voltei a rede como estava'
    sleep 2
    confere "conexão de pé" test "$(ip4)" = 192.168.77.20/24
    mcp rede_configurar '{"acao":"dhcp","conexao":"casa"}' > "$T/tmp/s.txt"
    confere "dhcp sem quem responda: volta" negou rede_configurar 'Desfeito'
    sleep 2
    confere "conexão de pé outra vez" test "$(ip4)" = 192.168.77.20/24

    echo ">> o servidor morre no meio da mudança (espera o prazo do NetworkManager, 100 s)"
    mcp rede_configurar '{"acao":"ip_fixo","conexao":"casa","endereco":"192.168.88.5/24","roteador":"192.168.88.1"}' > "$T/tmp/s.txt" &
    for _ in $(seq 200); do [ "$(ip4)" = 192.168.88.5/24 ] && break; sleep 0.1; done
    confere "a mudança ruim entrou" test "$(ip4)" = 192.168.88.5/24
    pkill -9 -f /agent/mcp/gros-mcp || true             # o espaço de PID é próprio: só alcança o deste teste
    sleep 15
    confere "15 s depois, ninguém desfez" test "$(ip4)" = 192.168.88.5/24
    for _ in $(seq 110); do [ "$(ip4)" = 192.168.77.20/24 ] && break; sleep 1; done
    confere "no fim do prazo, o NetworkManager desfez sozinho" test "$(ip4)" = 192.168.77.20/24
    echo
    [ "$falhas" -eq 0 ] && echo "ADMIN NO CHROOT: tudo certo" || { echo "ADMIN NO CHROOT: $falhas falha(s)"; tail -30 "$T/tmp/nm.log"; }
    exit "$((falhas > 0))"
fi

# ---------------------------------------------------------------- parte de fora
mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/admin-chroot.XXXXXX")"
trap 'rm -rf --one-file-system "${T:?}"' EXIT           # o que foi montado morreu com o espaço de montagem
chmod 755 "$T"
cp -a --reflink=auto "$BASE/." "$T/"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
cp -L --remove-destination /etc/resolv.conf "$T/etc/resolv.conf"
echo ">> instalando no chroot (NetworkManager, PostgreSQL, MySQL)"
unshare -m --propagation private sh -ec 'mount -t proc proc "$1/proc"; mount --rbind /dev "$1/dev"; mount --make-rprivate "$1/dev"
    chroot "$1" env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 sh -ec "
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends python3 sudo iproute2 iputils-ping procps dbus systemd network-manager postgresql mysql-server"' \
    _ "$T" > "$T/tmp/apt.log" 2>&1 || { tail -30 "$T/tmp/apt.log"; echo "FALHA: instalação"; exit 1; }
chroot "$T" useradd -m -s /bin/bash dono
printf 'dono ALL=(ALL) NOPASSWD: ALL\n' > "$T/etc/sudoers.d/dono"; chmod 440 "$T/etc/sudoers.d/dono"
mkdir -p "$T/opt/teste/etc"
cp -r "$RAIZ/agent" "$RAIZ/tests" "$RAIZ/tools" "$RAIZ/packages" "$T/opt/teste/"
cp "$RAIZ/distro.conf" "$T/opt/teste/etc/"; cp "$RAIZ/distro.conf" "$T/opt/teste/"; echo 3 > "$T/opt/teste/etc/agent.level"
printf '#!/bin/sh\nexit 0\n' > "$T/opt/teste/sim"
cat > "$T/usr/local/bin/gros" <<'FIM'
#!/bin/sh
# no lugar do `gros svc`: sem systemd aqui
v=$(ls /usr/lib/postgresql | head -1)
case "$*" in
  "svc start postgres") pg_ctlcluster "$v" main start ;;
  "svc stop postgres")  pg_ctlcluster "$v" main stop ;;
  "svc start mysql")    setsid mysqld --user=mysql > /tmp/mysqld.log 2>&1 < /dev/null & ;;
  "svc stop mysql")     mysqladmin --no-defaults -u root shutdown ;;
  *) echo "gros de teste: $*" >&2; exit 1 ;;
esac
FIM
chmod 755 "$T/opt/teste/sim" "$T/usr/local/bin/gros"
GROS_REDE_DE_FORA="$(readlink /proc/self/ns/net)" unshare -n -m -p -f --mount-proc --propagation private --kill-child \
    bash "$RAIZ/tests/admin-chroot.sh" "$BASE" "$TRAB" DENTRO "$T"
