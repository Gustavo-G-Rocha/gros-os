#!/bin/bash
# Fumaça da parte web da Full (ADR 0047): instala o gros-core e os externos do gros-dev-web num Ubuntu 26.04 limpo e, como
# usuário novo e SEM REDE, usa cada um. A rede só existe para instalar e para o mise baixar o outro Node, antes.
#
# Uso (root): tests/fumaca-web.sh [dir-do-chroot-base]      precisa de dist/gros-core_*.deb e dist/extras/ (make fumaca-web)
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
OUTRO_NODE=24.15.0           # a versão que o projeto de teste fixa; o Node do Ubuntu é o 22
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado em $BASE (sudo tests/base-chroot.sh)" >&2; exit 1; }
# shellcheck source=tools/trava-pesado.sh
. "$RAIZ/tools/trava-pesado.sh"
pegar_trava_pesado

T="$(mktemp -d "$TRAB/fumaca-web.XXXXXX")"
limpar() {
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in dev/pts proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
chmod 0755 "$T"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
mount -t devpts -o newinstance,ptmxmode=0666 devpts "$T/dev/pts" 2>/dev/null || true
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 HOME=/root "$@"; }
falhas=0
ok() { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
# confere "descrição" 'comando' [texto que tem de sair]: roda como o usuário novo num login de verdade, sem rede
novo() { unshare --net -- sh -c 'ip link set lo up; exec chroot "$0" /usr/sbin/runuser -l novo -c "$1"' "$T" "$1"; }
confere() {
    local s r=0
    s="$(novo "$2" 2>&1)" || r=$?
    if [ $r = 0 ] && { [ $# -lt 3 ] || grep -qF -- "$3" <<< "$s"; }; then ok "$1${3:+: $3}"; else
        falha "$1 (código $r)"; tail -15 <<< "$s" | sed 's/^/        /'; fi
}

echo ">> instalando"
mkdir "$T/tmp/debs"
cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/extras/{mise,gros-npm,node-red,elixir-hex-phoenix}_*.deb "$T/tmp/debs/"
dentro apt-get update -qq
# shellcheck disable=SC2016
if ! dentro sh -c 'apt-get install -y -q --no-install-recommends /tmp/debs/*.deb npm elixir erlang erlang-dev inotify-tools iproute2 curl' > "$T/tmp/apt.log" 2>&1; then
    tail -30 "$T/tmp/apt.log"; echo "FUMAÇA-WEB: FALHA na instalação"; exit 1
fi
[ "$(ls "$T/etc/systemd/user"/*.wants/node-red.service "$T/usr/lib/systemd/user"/*.wants/node-red.service 2>/dev/null)" = "" ] \
    && ok "Node-RED instalado e desligado" || falha "o Node-RED sobe sozinho"
echo ">> o gancho da ISO, de verdade: contas novas (/etc/skel) e conferência"
# no lugar do gros-dev-web, que pede muito mais, um pacote com o mesmo nome e só os externos daqui
mkdir -p "$T/tmp/meta/DEBIAN"
printf '%s\n' 'Package: gros-dev-web' 'Version: 0' 'Architecture: all' 'Maintainer: teste <teste@localhost>' 'Description: teste' \
    'Depends: mise, gros-npm, node-red, elixir-hex-phoenix' > "$T/tmp/meta/DEBIAN/control"
dentro dpkg-deb -b /tmp/meta /tmp/meta.deb > /dev/null && dentro dpkg -i /tmp/meta.deb > /dev/null
do_root() { (cd "$T/root" && find . -printf '%p %y %s %T@\n' | LC_ALL=C sort); }
antes="$(do_root)"
# shellcheck source=iso/ganchos/apps-50-web.sh
if (R="$T" EDICAO=full SEM_FORNECEDOR=0; log() { echo "$*"; }; . "$RAIZ/iso/ganchos/apps-50-web.sh") > "$T/tmp/gancho.log" 2>&1; then
    ok "o gancho passou"; else falha "o gancho"; fi
sed 's/^/        /' "$T/tmp/gancho.log"
if d="$(diff <(echo "$antes") <(do_root))"; then ok "nada mudou na pasta do root"; else falha "a pasta do root mudou: $d"; fi
ls -d "$T"/tmp/gros-web.* > /dev/null 2>&1 && falha "sobrou a pasta temporária do gancho" || ok "sem sobra em /tmp"
[ "$(ls -A "$T/etc/skel" | tr '\n' ' ')" = "$(ls -A "$BASE/etc/skel" | cat - <(echo .mix) | LC_ALL=C sort -u | tr '\n' ' ')" ] \
    && ok "só o .mix entrou no /etc/skel" || falha "/etc/skel: $(ls -A "$T/etc/skel" | tr '\n' ' ')"
[ -z "$(find "$T/etc/skel/.mix" ! -user 0 -o ! -perm -o+r)" ] && ok "todos leem o .mix do /etc/skel" || falha "permissões no .mix"
dentro useradd -m -s /bin/bash novo
dentro useradd -m -s /bin/bash antigo && dentro rm -rf /home/antigo/.mix

echo ">> versão por projeto (com rede só para baixar o Node $OUTRO_NODE)"
sistema="$(novo 'node --version')"
novo 'mkdir -p projeto && cd projeto && echo '"$OUTRO_NODE"' > .nvmrc'
dentro /usr/sbin/runuser -l novo -c 'cd projeto && mise install' 2>&1 | tail -3 | sed 's/^/        /'
# shellcheck disable=SC2016
confere "antes de ligar, o projeto não muda o Node" 'cd projeto && test "$(bash -ic "node --version" 2>/dev/null)" = '"$sistema"
confere "gros dev web preparar" 'gros dev web preparar' 'pronto'
confere "de novo não repete" 'gros dev web preparar && test "$(grep -c "mise activate" .bashrc)" = 1' 'já estava'
# o mise age quando o prompt aparece: um terminal de verdade, e não um bash -c
# shellcheck disable=SC2016
confere "no projeto" 'printf "%s\n" "cd projeto" "echo versao=\$(node --version)" exit | script -qec "bash -i" /dev/null' "versao=v$OUTRO_NODE"
# shellcheck disable=SC2016
confere "fora dele" 'printf "%s\n" "echo versao=\$(node --version)" exit | script -qec "bash -i" /dev/null' "versao=$sistema"
confere "script e serviço seguem no do sistema" 'cd projeto && node --version' "$sistema"
confere "gros dev web status no projeto" 'cd projeto && gros dev web status' "$OUTRO_NODE, por causa de"
confere "mise.toml também" 'mkdir -p outro && cd outro && mise use node@'"$OUTRO_NODE"' && mise exec -- node --version' "v$OUTRO_NODE"
confere "o mise não se troca sozinho" 'mise self-update -y 2>&1; true' 'atualizado junto com o sistema'
inicio=$SECONDS
dentro /usr/sbin/runuser -l novo -c 'mkdir -p eli && cd eli && mise use erlang@28 elixir@1.19.5-otp-28 && mise exec -- mix local.hex --force' 2>&1 | tail -3 | sed 's/^/        /'
echo "        Erlang e Elixir em $((SECONDS - inicio)) s (já compilados; do zero o Erlang leva muitos minutos)"
confere "Elixir e Erlang por projeto" 'cd eli && mise exec -- elixir --version' 'Erlang/OTP 28'
confere "com o Hex dele" 'cd eli && mise exec -- mix hex.info' 'Hex:'
confere "dentro do projeto, gros dev elixir olha a conta" 'cd eli && mise exec -- gros dev elixir status' 'phx_new  1.8'
confere "fora do projeto, o Elixir do sistema" 'elixir --version' 'Erlang/OTP 27'

echo ">> pnpm e Angular CLI"
confere "pnpm" 'pnpm --version' "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["dependencies"]["pnpm"])' "$RAIZ/externos/gros-npm/package.json")"
confere "ng" 'ng version' "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["dependencies"]["@angular/cli"])' "$RAIZ/externos/gros-npm/package.json")"
confere "ng new" 'ng new ola --defaults --skip-install --skip-git && ls ola/src/main.ts' 'ola/src/main.ts'

echo ">> Elixir"
confere "conta nova já tem Hex, rebar3 e Phoenix" 'gros dev elixir status' 'phx_new  1.8'
confere "de novo não repete" 'gros dev elixir preparar' 'phx_new 1.8.19: já estava'
confere "mix phx.new" 'mix phx.new loja --no-install && ls loja/lib/loja_web/router.ex' 'loja/lib/loja_web/router.ex'
confere "Hex responde" 'mix hex.info' 'Hex:'
antigo() { unshare --net -- chroot "$T" /usr/sbin/runuser -l antigo -c "$1"; }
if antigo 'gros dev elixir status' > /dev/null 2>&1; then falha "conta antiga devia estar sem as ferramentas"; else ok "conta antiga: status acusa a falta"; fi
antigo 'gros dev elixir preparar && gros dev elixir status && mix phx.new loja --no-install' > "$T/tmp/antigo.log" 2>&1 \
    && ok "conta antiga: preparar, status e mix phx.new" || { falha "conta antiga"; tail -15 "$T/tmp/antigo.log"; }

echo ">> Node-RED"
unidade="$(sed -n 's/^ExecStart=//p' "$T/usr/lib/systemd/user/node-red.service")"
# settings.js que pede a rede toda: o que o GROS manda tem de ganhar
# shellcheck disable=SC2016
confere "sobe pela linha da unidade, só em 127.0.0.1, e para" '
    mkdir -p .node-red && echo "module.exports = {uiHost: \"0.0.0.0\", flowFile: \"flows.json\"}" > .node-red/settings.js
    '"$unidade"' > red.log 2>&1 & p=$!
    for i in $(seq 60); do curl -fs -o /dev/null http://127.0.0.1:1880/ && break; sleep 1; done
    curl -fsS http://127.0.0.1:1880/settings | head -c 300; echo
    ss -Hltn | tee escuta.txt
    test "$(awk "{print \$4}" escuta.txt)" = 127.0.0.1:1880 || { cat red.log; exit 1; }
    kill -INT $p; wait $p; sleep 1
    test -z "$(ss -Hltn)" && echo parou' 'parou'

echo
if [ "$falhas" = 0 ]; then echo "FUMAÇA-WEB: tudo certo"; else echo "FUMAÇA-WEB: $falhas falha(s)"; exit 1; fi
