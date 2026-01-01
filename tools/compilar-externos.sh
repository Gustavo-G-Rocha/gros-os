#!/bin/bash
# Compila as receitas "tipo = compilar" de externos/ (pacotes do R; QCAD, só pelo nome) num Ubuntu 26.04 limpo (chroot
# descartável) e deixa o .deb em dist/extras/ e, na forja, em /srv/gros-lab/artefatos/extras, de onde a ISO Full o pega.
# ADR 0016. A compilação roda dentro do chroot, nunca no sistema; usa só x86-64 básico (o note B não tem AVX2).
#
# Uso (root): tools/compilar-externos.sh [pacote...]      (sem argumento: as que estão no catálogo, ou seja, sem "pendente")
#   GROS_BASE_CHROOT   chroot base (padrão /srv/gros-lab/chroots/resolute)
#   GROS_COMPILA_TRAB  onde criar a cópia descartável (padrão /srv/gros-lab)
#   GROS_MEMORIA       teto de memória da compilação (padrão: metade da RAM; acima disso o kernel mata só ela)
#   GROS_JOBS          tarefas paralelas do ninja (padrão: uma a cada 2 GB do teto; o QCAD pede ~1,7 GB por arquivo)
# Pega sozinho a trava /srv/gros-lab/pesado.lock (a mesma da ISO; tools/trava-pesado.sh) logo no começo:
# uma tarefa pesada por vez na forja. Se quem chamou já a segura, não pega de novo.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_BASE_CHROOT:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_COMPILA_TRAB:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado em $BASE (rode 'sudo make fumaca' uma vez)" >&2; exit 1; }
# teto de memória e tarefas: com o padrão antigo (4G) a "caixa" era a RAM inteira da forja (4 GB)
mem_kb="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
MEMORIA="${GROS_MEMORIA:-$(( mem_kb / 2 ))K}"
jobs_padrao=$(( mem_kb / 2 / (2 * 1024 * 1024) )); [ "$jobs_padrao" -ge 1 ] || jobs_padrao=1
JOBS="${GROS_JOBS:-$jobs_padrao}"

pacotes=""
for d in "$RAIZ"/externos/*/receita.ini; do
    p="$(basename "$(dirname "$d")")"
    grep -q '^tipo *= *compilar' "$d" || continue
    if [ $# -eq 0 ] && grep -q '^pendente *=' "$d"; then continue; fi
    if [ $# -eq 0 ] || [[ " $* " == *" $p "* ]]; then pacotes="$pacotes $p"; fi
done
[ -n "$pacotes" ] || { echo "nenhuma receita de compilar entre: ${*:-todas}"; exit 0; }
# shellcheck disable=SC2086
precisa="$(python3 "$RAIZ/tools/externos.py" precisa-compilar $pacotes)"
# shellcheck source=tools/trava-pesado.sh
. "$RAIZ/tools/trava-pesado.sh"
pegar_trava_pesado

# baixa e confere as fontes como o usuário dono do repositório (o cache fica dele, não do root)
dono="${SUDO_USER:-root}"
externos() { if [ "$dono" = root ]; then python3 "$RAIZ/tools/externos.py" "$@"; else sudo -u "$dono" python3 "$RAIZ/tools/externos.py" "$@"; fi; }
# shellcheck disable=SC2086
externos baixar $pacotes

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/compilar-externos.XXXXXX")"
limpar() {
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in tmp/gros/cache dev/pts proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
echo ">> chroot de compilação em $T"
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive \
    LC_ALL=C.UTF-8 HOME=/root "$@"; }

mkdir -p "$T/tmp/gros/tools" "$T/tmp/gros/cache"
cp "$RAIZ/tools/externos.py" "$T/tmp/gros/tools/"
cp -r "$RAIZ/externos" "$RAIZ/distro.conf" "$T/tmp/gros/"
# o cache entra só para leitura (os arquivos já foram conferidos; lá dentro o sha256 é conferido de novo)
mount --bind "$RAIZ/build/cache/externos" "$T/tmp/gros/cache"
mount -o remount,bind,ro "$T/tmp/gros/cache"
epoca="$(git -C "$RAIZ" log -1 --format=%ct -- externos 2>/dev/null || date +%s)"

echo ">> dependências de compilação: $precisa"
dentro apt-get update -qq
# shellcheck disable=SC2086
dentro apt-get install -y -q --no-install-recommends $precisa > "$T/tmp/apt.log" 2>&1 \
    || { tail -30 "$T/tmp/apt.log"; echo "COMPILAR: FALHA nas dependências"; exit 1; }

echo ">> compilando:$pacotes (pode levar horas; teto de memória $MEMORIA, $JOBS tarefa(s))"
inicio=$(date +%s)
# A compilação fica numa "caixa" de memória (cgroup): se passar de MEMORIA, o kernel mata só o
# compilador daqui, nunca o trabalho dos outros na forja (o QCAD pede até ~1,7 GB por arquivo).
caixa=()
if command -v systemd-run >/dev/null; then
    caixa=(systemd-run --scope --quiet -p "MemoryMax=$MEMORIA" -p MemorySwapMax=0)
fi
# shellcheck disable=SC2086
"${caixa[@]}" chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
    LC_ALL=C.UTF-8 HOME=/root GROS_COMPILAR=1 GROS_EXTERNOS_CACHE=/tmp/gros/cache SOURCE_DATE_EPOCH="$epoca" \
    GROS_JOBS="$JOBS" python3 /tmp/gros/tools/externos.py montar $pacotes
echo ">> compilado em $(( ($(date +%s) - inicio) / 60 )) min"

mkdir -p "$RAIZ/dist/extras"
for p in $pacotes; do rm -f "$RAIZ"/dist/extras/"${p}"_*.deb; done
cp "$T"/tmp/gros/dist/extras/*.deb "$RAIZ/dist/extras/"
[ "$dono" = root ] || chown "$dono": "$RAIZ/dist" "$RAIZ/dist/extras" "$RAIZ"/dist/extras/*.deb
ls -la "$RAIZ"/dist/extras/
# a montagem pelo forja.sh troca o dist/extras pelo que está nos artefatos
# shellcheck disable=SC2086
externos guardar $pacotes
echo "COMPILAR: tudo certo"
