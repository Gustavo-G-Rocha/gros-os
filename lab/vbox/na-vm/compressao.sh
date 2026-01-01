#!/bin/bash
# zstd:1 (o do GROS) contra btrfs sem compressão, em três cargas (plano 3.6 e regra fixa 3). Roda como root, na VM ou em
# qualquer Linux com btrfs-progs; quem chama é o lab/vbox/medir.py --so compressao.
#
#   compressao.sh PASTA [ORIGEM]     cria as imagens em PASTA (5 GB livres, fora de compressão) e apaga tudo no fim
#
# Cargas: "copiar" programas (ORIGEM, padrão /usr/lib/x86_64-linux-gnu), "ler" os mesmos programas com o cache vazio e "gravar" 512 MB que não
# comprimem, como uma bag de câmera. Duas voltas, na ordem A B B A, para o aquecimento não favorecer ninguém.
# Imprime uma linha JSON por medida: {"compressao", "carga", "segundos", "cpu_s", "disco_mb"}.
set -euo pipefail
PASTA=${1:?diga a pasta de trabalho}/gros-compressao; ORIGEM=${2:-/usr/lib/x86_64-linux-gnu}
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 2; }
[ ! -e "$PASTA" ] || { echo "$PASTA já existe" >&2; exit 2; }
limpar() { local m; for m in zstd nada; do ! mountpoint -q "$PASTA/$m" || umount "$PASTA/$m"; done; rm -rf --one-file-system "$PASTA"; }
trap limpar EXIT
mkdir -p "$PASTA"; chattr +C "$PASTA" 2>/dev/null || true           # a imagem em si não pode ser comprimida pelo btrfs de fora
for m in zstd nada; do
    truncate -s 6G "$PASTA/$m.img"; mkfs.btrfs -q "$PASTA/$m.img"; mkdir "$PASTA/$m"
done
mount -o loop,noatime,compress=zstd:1 "$PASTA/zstd.img" "$PASTA/zstd"
mount -o loop,noatime "$PASTA/nada.img" "$PASTA/nada"
head -c 512M /dev/urandom > /dev/shm/gros-bag; trap 'rm -f /dev/shm/gros-bag; limpar' EXIT
du -xsm "$ORIGEM" | awk '{print "{\"origem_mb\": " $1 "}"}'

# a CPU conta a máquina toda: quem comprime é uma thread do kernel, fora do processo que copia
cpu() { awk '/^cpu /{print ($2+$3+$4+$7+$8)/100}' /proc/stat; }
medir() {   # COMPRESSAO CARGA COMANDO...
    local m=$1 carga=$2 t0 c0; shift 2
    c0=$(cpu); t0=$(date +%s.%N)
    "$@"; sync -f "$PASTA/$m"
    awk -v m="$m" -v k="$carga" -v t0="$t0" -v t1="$(date +%s.%N)" -v c0="$c0" -v c1="$(cpu)" \
        -v d="$(df -B1M --output=used "$PASTA/$m" | tail -1)" \
        'BEGIN{printf "{\"compressao\": \"%s\", \"carga\": \"%s\", \"segundos\": %.2f, \"cpu_s\": %.2f, \"disco_mb\": %d}\n", m, k, t1-t0, c1-c0, d}'
}
copiar() { cp -a --reflink=never "$ORIGEM" "$PASTA/$1/programas"; }
ler() { find "$PASTA/$1/programas" -xdev -type f -print0 | xargs -0 cat > /dev/null; }
gravar() { cp --reflink=never /dev/shm/gros-bag "$PASTA/$1/bag"; }
for m in zstd nada nada zstd; do
    rm -rf "${PASTA:?}/$m/programas" "$PASTA/$m/bag"; sync -f "$PASTA/$m"; btrfs filesystem sync "$PASTA/$m"
    find "$ORIGEM" -xdev -type f -print0 | xargs -0 cat > /dev/null      # a cópia mede a gravação, não a leitura da origem
    medir "$m" copiar copiar "$m"
    echo 3 > /proc/sys/vm/drop_caches
    medir "$m" ler ler "$m"
    medir "$m" gravar gravar "$m"
done
