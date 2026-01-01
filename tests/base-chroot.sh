#!/bin/bash
# Cria, uma vez, o Ubuntu 26.04 limpo (chroot) de onde as fumaças partem. Se já existe, não faz nada.
#
# Uso (root): tests/base-chroot.sh [pasta]        padrão: /srv/gros-lab/chroots/resolute
#   GROS_ESPELHO=URL     espelho do Ubuntu
#   GROS_BASE_CACHE=ARQ  (CI) se ARQ existe, a base sai dele. Senão ela é criada, recebe os .deb que a fumaça e a
#                        fumaca-agente vão instalar (precisa de dist/) e é gravada em ARQ, para a próxima rodada
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
ESPELHO="${GROS_ESPELHO:-http://archive.ubuntu.com/ubuntu}"
CACHE="${GROS_BASE_CACHE:-}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ ! -x "$BASE/usr/bin/apt-get" ] || exit 0

if [ -n "$CACHE" ] && [ -s "$CACHE" ]; then
    echo ">> base Ubuntu 26.04 do cache ($(du -h "$CACHE" | cut -f1)) em $BASE"
    mkdir -p "$BASE"
    tar --zstd --numeric-owner -xpf "$CACHE" -C "$BASE"
    exit 0
fi

echo ">> criando base Ubuntu 26.04 em $BASE"
mkdir -p "$(dirname "$BASE")"
script=/usr/share/debootstrap/scripts/resolute
[ -e "$script" ] || script=/usr/share/debootstrap/scripts/gutsy
debootstrap --variant=minbase --include=ca-certificates,python3,systemd,udev resolute "$BASE" "$ESPELHO" "$script"
# como no sistema instalado: sem as atualizações, a base prova o Plasma e o driver do dia do lançamento, e não o que o dono usa
for bolso in resolute resolute-updates resolute-security; do
    echo "deb $ESPELHO $bolso main restricted universe multiverse"
done > "$BASE/etc/apt/sources.list"
chroot "$BASE" apt-get update -qq
# o systemd só se configura com /proc; ele e os terminais existem só para este comando, e nada sobra montado se ele cair
unshare --mount --pid --fork --kill-child --propagation private sh -ec '
    mount -t proc proc "$1/proc"
    mount -t devpts devpts "$1/dev/pts" -o newinstance,ptmxmode=0666,mode=0620,gid=5
    exec chroot "$1" env DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -qq' sh "$BASE" > /dev/null

if [ -n "$CACHE" ]; then
    # os .deb ficam em /var/cache/apt/archives da base: a cópia que cada fumaça faz já os traz
    mkdir -p "$BASE/tmp/deb"
    for p in gros-core gros-theme gros-agent; do cp "$RAIZ"/dist/${p}_*.deb "$BASE/tmp/deb/"; done
    chroot "$BASE" sh -c 'apt-get install -y -qq --download-only --no-install-recommends /tmp/deb/*.deb \
        sudo-rs desktop-file-utils libxml2-utils' > /dev/null
    rm -rf "$BASE/tmp/deb"
    mkdir -p "$(dirname "$CACHE")"
    tar --zstd --numeric-owner -cpf "$CACHE.novo" -C "$BASE" .
    mv "$CACHE.novo" "$CACHE"
    chmod 0644 "$CACHE"               # quem guarda o cache na CI é o usuário do runner
fi
