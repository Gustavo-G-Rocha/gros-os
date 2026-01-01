#!/bin/bash
# Mede quem exige AVX2 na edição Full inteira, sem montar a ISO: baixa cada pacote, olha os binários e joga fora.
# Uma linha por arquivo em build/avx/<parte>.jsonl; o tools/checar-avx.py junta tudo em docs/evidencias/avx.md.
#
# Uso (root, com rede, depois do make deb):
#   tools/avx-da-full.sh pacotes [I/N]    os .deb que o apt instalaria com a Full (a parte I de N, para dividir entre máquinas)
#   tools/avx-da-full.sh programas        os de fora do apt: Flatpaks, externos/, pipx, Python de dados e placas Arduino
#   tools/avx-da-full.sh provar GLOB PACOTE...    instala os pacotes num Ubuntu limpo e carrega os binários suspeitos de
#                                         GLOB ('/opt/ros/*', '*' para tudo) numa CPU sem AVX2, emulada se for preciso
# Depois:  tools/checar-avx.py --md docs/evidencias/avx.md build/avx/*.jsonl
#
# Precisa de binutils, dpkg-dev e curl, e do flatpak em "programas". Kernel e GROS (este, no make lint) ficam de fora.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
SAIDA="$REPO/build/avx"
MODO="${1:-}"; shift || true
case "$MODO" in pacotes|programas|provar) ;; *) sed -n '5,10p' "$0" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$REPO"/dist/gros-full_*.deb > /dev/null || { echo "rode 'make deb' antes" >&2; exit 1; }
mkdir -p "$SAIDA"
GROS_ESPELHO="${GROS_ESPELHO:-http://archive.ubuntu.com/ubuntu}" "$REPO/tests/base-chroot.sh" "$BASE"

T="$(mktemp -d "$TRAB/avx.XXXXXX")"
R="$T/raiz"; mkdir "$R"
# shellcheck source=iso/funcoes.sh
. "$REPO/iso/funcoes.sh"
limpar() {
    for m in var/cache/gros/pydata var/cache/gros/arduino; do mountpoint -q "$R/$m" && umount -l "$R/$m" || true; done
    desmontar; mountpoint -q "$T/flat/var/lib/flatpak" && umount -l "$T/flat/var/lib/flatpak" || true
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$R/"
montar

log "repositórios da Full"
cp "$REPO"/dist/gros-repos_*_all.deb "$R/tmp/repos.deb"
dentro dpkg -i /tmp/repos.deb > /dev/null
mkdir -p "$R/var/local/gros-repo"
find "$REPO/dist" -name '*.deb' -exec cp -t "$R/var/local/gros-repo/" {} +
# O que o GROS compila e não está em dist/ (tools/ros-deb) entra vazio, só para o apt fechar a conta: a compilação já
# recusa AVX sozinha.
for p in $(python3 - "$REPO" <<'PY'
import configparser, sys
cp = configparser.ConfigParser(interpolation=None); cp.read(sys.argv[1] + "/packages/metapacotes.ini", encoding="utf-8")
print(*sorted({p for s in cp.sections() for p in cp[s].get("nosso", "").split()}))
PY
); do
    ls "$R/var/local/gros-repo/${p}_"*.deb > /dev/null 2>&1 && continue
    mkdir -p "$T/vazio/DEBIAN"
    printf 'Package: %s\nVersion: 0\nArchitecture: amd64\nMaintainer: GROS <gros@invalid>\nDescription: vazio\n' "$p" > "$T/vazio/DEBIAN/control"
    dpkg-deb -b "$T/vazio" "$R/var/local/gros-repo/${p}_0_amd64.deb" > /dev/null
    echo "   $p: sem .deb em dist/, entra vazio"
done
( cd "$R/var/local/gros-repo" && dpkg-scanpackages -m . > Packages 2> /dev/null )
echo "deb [trusted=yes] file:/var/local/gros-repo ./" > "$R/etc/apt/sources.list.d/gros-local.list"
printf 'Acquire::Retries "5";\n' > "$R/etc/apt/apt.conf.d/99gros-avx"
dentro apt-get update -qq

um_deb() {       # um_deb <linha do --print-uris>: baixa, confere a soma, mede e apaga
    local uri arq _ soma d
    read -r uri arq _ soma <<< "$1"
    uri="${uri//\'/}"
    d="$(mktemp -d "$T/deb.XXXXXX")"
    if curl -fsS --retry 5 --retry-all-errors -o "$d/$arq" "$uri" && echo "${soma#SHA256:}  $d/$arq" | sha256sum --status -c -; then
        python3 "$REPO/tools/checar-avx.py" --cache "$d/cache" --json "$d/m.jsonl" "$d/$arq" > "$d/log" 2>&1 || true
        if [ -e "$d/m.jsonl" ]; then cat "$d/m.jsonl" > "$T/feito/$arq"; else echo "FALHOU $arq: $(tail -1 "$d/log")"; fi
    else
        echo "FALHOU $arq: não baixou inteiro"
    fi
    rm -rf "$d"
}
export -f um_deb; export T REPO

case "$MODO" in
pacotes)
    parte="${1:-1/1}"
    # shellcheck disable=SC2046
    dentro apt-get install --print-uris -qq -o Acquire::ForceHash=SHA256 -o APT::Install-Suggests=false gros-full gros-hw gros-hw-nvidia \
        $(grep -v '^\s*#' "$REPO/iso/pacotes-live.txt") > "$T/uris"
    grep -m1 "^'http" "$T/uris" | grep -q ' SHA256:' || { echo "o apt não deu a soma SHA256 dos pacotes" >&2; exit 1; }
    grep "^'http" "$T/uris" | sort -k3,3nr | awk -v i="${parte%/*}" -v n="${parte#*/}" 'NR % n == i % n' > "$T/lista"
    log "$(grep -c "^'http" "$T/uris") pacotes na Full; nesta parte ($parte), $(wc -l < "$T/lista"), $(awk '{s += $3} END {printf "%.1f GB", s / 1e9}' "$T/lista")"
    mkdir "$T/feito"
    tr '\n' '\0' < "$T/lista" | xargs -0 -P "$(nproc)" -I{} bash -c 'um_deb "$1"' um {} | tee "$T/falhas"
    find "$T/feito" -type f -exec cat {} + > "$SAIDA/pacotes-${parte%/*}.jsonl"
    # o Ubuntu mínimo de onde a ISO parte já tem os dele: entram na primeira parte
    [ "${parte%/*}" != 1 ] || python3 "$REPO/tools/checar-avx.py" --processos "$(nproc)" --json "$SAIDA/base.jsonl" "$BASE" || true
    [ ! -s "$T/falhas" ] || { echo "$(wc -l < "$T/falhas") pacotes sem medida" >&2; exit 1; }
    ;;
programas)
    medir() {    # medir <nome> <raiz> <glob>
        log "$1: medindo"
        python3 "$REPO/tools/checar-avx.py" --processos "$(nproc)" --so-arquivos "$3" --json "$SAIDA/$1.jsonl" "$2" || true
        [ -s "$SAIDA/$1.jsonl" ] || { echo "$1: nada medido" >&2; exit 1; }
    }
    log "externos: monta o que é do fornecedor (o que compilamos já é conferido na compilação)"
    python3 "$REPO/tools/externos.py" montar 2>&1 | grep -E '^>>|PENDENTE|rro' || true
    python3 "$REPO/tools/checar-avx.py" --processos "$(nproc)" --json "$SAIDA/externos.jsonl" "$REPO"/dist/extras/*.deb || true

    log "Python de dados, pipx e placas Arduino, pelos ganchos da ISO"
    dentro apt-get install -y -qq --no-install-recommends gros-core gros-pydata pipx arduino-cli git > "$T/apt.log" 2>&1 \
        || { tail -20 "$T/apt.log"; exit 1; }
    mkdir -p "$R/usr/share/gros/pipx"
    cp "$REPO"/dist/gros-dev-native_*.deb "$REPO"/dist/gros-embedded_*.deb "$T/"
    for d in "$T"/gros-dev-native_*.deb "$T"/gros-embedded_*.deb; do dpkg-deb --fsys-tarfile "$d" | tar -x -C "$R" --wildcards './usr/share/gros/pipx/*'; done
    for g in apps-20-pipx apps-30-arduino apps-40-pydata; do
        # shellcheck disable=SC1090,SC2034
        ( EDICAO=full SEM_FORNECEDOR=0 GROS_CACHE="$T/cache"; . "$REPO/iso/ganchos/$g.sh" ) > "$T/$g.log" 2>&1 \
            || { tail -30 "$T/$g.log"; exit 1; }
        rm -rf "$T/cache"
    done
    medir python-e-placas "$R" '/opt/*'

    log "Flatpaks"
    flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    flatpak config --system --set languages 'pt;en'
    # shellcheck disable=SC2046
    flatpak install --system --noninteractive -y flathub $(python3 - "$REPO" <<'PY'
import configparser, sys
cp = configparser.ConfigParser(interpolation=None); cp.read(sys.argv[1] + "/packages/metapacotes.ini", encoding="utf-8")
metas = ["gros-full", *cp["gros-full"]["metas"].split()]
print(*sorted({i for m in metas if cp.has_section(m) for i in cp[m].get("flatpak", "").split()}))
PY
    ) > "$T/flatpak.log" 2>&1 || { tail -20 "$T/flatpak.log"; exit 1; }
    mkdir -p "$T/flat/var/lib/flatpak"
    mount --bind /var/lib/flatpak "$T/flat/var/lib/flatpak"
    medir flatpaks "$T/flat" '*'
    ;;
provar)
    [ $# -ge 2 ] || { sed -n '5,10p' "$0" >&2; exit 2; }
    glob="$1"; shift
    log "instalando $* (com \"gros-full\", uns 40 GB)"
    dentro apt-get install -y -qq -o APT::Keep-Downloaded-Packages=false python3 qemu-user "$@" > "$T/apt.log" 2>&1 || { tail -20 "$T/apt.log"; exit 1; }
    python3 "$REPO/tools/checar-avx.py" --provar --processos "$(nproc)" --so-arquivos "$glob" --json "$SAIDA/provas.jsonl" "$R"
    ;;
esac
