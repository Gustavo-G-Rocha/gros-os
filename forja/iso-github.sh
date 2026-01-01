#!/bin/bash
# Monta uma ISO numa máquina do GitHub, onde só há uns 13 GB livres (a Full descompactada passa muito disso).
# Roda lá dentro, na raiz do repositório; quem chama, do Windows, é a ponte:
#
#   python forja/ponte.py rodar HEAD 'bash forja/iso-github.sh lite' --id iso-lite --limite 90 --traz 'gros-*' iso.log.gz
#   ... 'bash forja/iso-github.sh full --ate vivo'      para numa etapa; as opções são as do iso/construir.sh
#
# A Full precisa dos .deb de ROS que o GROS compila em dist/ros: leve-os num commit descartável (git add -f dist/ros).
# Os de terceiros, este script monta. Apaga os SDKs que vêm na máquina e põe a árvore num btrfs com compressão, em arquivo.
# No fim ficam na pasta a ISO, o .sha256, o manifesto (gros-*) e o iso.log.gz; a ponte parte a ISO em pedaços de 1,9 GB.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "só numa máquina do GitHub: apaga programas do sistema" >&2; exit 2; }
ED="${1:?uso: forja/iso-github.sh lite|full [opções do iso/construir.sh]}"; shift
cd "$(dirname "$0")/.."
TRAB=/srv/gros-lab/iso
livre() { echo "== $(date +%T) $1: $(df -h --output=avail / | tail -1 | tr -d ' ') livres no disco"; }

livre começo
sobra="/usr/local/lib/android /usr/local/.ghcup"                 # apagar tudo leva uns 6 min: a Lite só precisa dos grandes
[ "$ED" = lite ] || sobra+=" /usr/share/dotnet /opt/ghc /usr/share/swift /opt/hostedtoolcache /usr/local/share/powershell
    /usr/local/share/boost /usr/lib/jvm /opt/microsoft /opt/google /opt/az"
# shellcheck disable=SC2086  # é uma lista
sudo rm -rf $sobra
sudo docker system prune -af >/dev/null 2>&1 || true
livre "sem os SDKs"
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends squashfs-tools xorriso mtools dosfstools btrfs-progs >/dev/null
make deb > /tmp/deb.log 2>&1 || { tail -30 /tmp/deb.log; exit 1; }
if [ "$ED" = full ]; then
    make externos > /tmp/externos.log 2>&1 || { tail -30 /tmp/externos.log; exit 1; }
    rm -rf build/cache                                          # os arquivos baixados já viraram .deb
fi
livre "pacotes prontos"

# arquivo esparso: só ocupa o que a árvore usar, e devolve o espaço do que for apagado (discard)
sudo truncate -s 200G /srv/gros-lab/iso.img
sudo mkfs.btrfs -q /srv/gros-lab/iso.img
sudo mkdir -p $TRAB
sudo mount -o loop,compress=zstd:1,discard=async,noatime /srv/gros-lab/iso.img $TRAB
rc=0
# as linhas ">> " saem na hora: se o tempo da máquina acabar no meio, dá para ver em que etapa foi
sudo env GROS_ISO_TRAB=$TRAB ${GROS_DATA:+GROS_DATA=$GROS_DATA} ${GROS_SQUASH:+"GROS_SQUASH=$GROS_SQUASH"} iso/construir.sh "$ED" "$@" 2>&1 \
    | tee /tmp/iso.log | { grep --line-buffered -E '^>> ' || true; } || rc=$?
livre "fim da montagem"
[ $rc = 0 ] || { echo "== a montagem parou:"; tail -60 /tmp/iso.log; exit $rc; }
tail -5 /tmp/iso.log
echo "== sistema com $(sudo du -shx $TRAB/$ED/root | cut -f1), $(sudo wc -l < $TRAB/$ED/pacotes) pacotes; no disco, comprimido: $(du -h /srv/gros-lab/iso.img | cut -f1)"

gzip -c /tmp/iso.log > iso.log.gz
for f in $TRAB/$ED/*.iso $TRAB/$ED/*.sha256 $TRAB/$ED/*.manifest; do
    if [ -e "$f" ]; then sudo mv "$f" . && sudo chown "$USER" "$(basename "$f")"; fi
done
# a árvore já não serve, e a ponte precisa do espaço para partir a ISO em pedaços
sudo umount -l $TRAB && sudo rm -f /srv/gros-lab/iso.img
livre "arquivos prontos"; ls -la gros-* iso.log.gz
