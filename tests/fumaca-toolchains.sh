#!/bin/bash
# Fumaça das toolchains (portão da Fase 5, ADR 0027): para cada grupo, instala num Ubuntu 26.04 limpo (chroot
# descartável) os mesmos metapacotes que a ISO Full instala e roda o tests/toolchains-roteiro.sh como um usuário novo.
# Só o grupo "nativo" roda com rede; os outros, numa rede vazia. No "embarcado", as placas entram pelo gancho da ISO.
#
# Uso (root, com rede; 88 MB a 3 GB de download por grupo):  tests/fumaca-toolchains.sh [grupo...]
#   grupos: nativo web banco embarcado eletrica controle ciencia estatistica texto ros
#   GROS_CACHE   downloads guardados entre uma vez e outra (padrão /srv/gros-lab/cache)
#   GROS_EXTRAS  onde procurar os .deb de externos/ e ROS que não estiverem em dist/ (padrão /srv/gros-lab/artefatos)
#   GROS_FUMACA_TRAB  onde fica o chroot (padrão /srv/gros-lab)
# Relatório: docs/evidencias/fumaca-toolchains.md, refeito com o último resultado de cada grupo (build/toolchains/).
# Em VM com a Full: copie só o tests/toolchains-roteiro.sh e rode sem argumento.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
CACHE="${GROS_CACHE:-/srv/gros-lab/cache}"
EXTRAS="${GROS_EXTRAS:-/srv/gros-lab/artefatos}"
SAIDA="$RAIZ/build/toolchains"
declare -A METAS=([nativo]=gros-dev-native [web]=gros-dev-web [banco]=gros-dev-db [embarcado]=gros-embedded
    [eletrica]=gros-eng-eletrica [controle]=gros-eng-controle [ciencia]=gros-ciencia [estatistica]=gros-estatistica
    [texto]=gros-office [ros]=gros-ros)
[ $# -gt 0 ] || set -- nativo web banco embarcado eletrica controle ciencia estatistica texto ros
for g in "$@"; do [ -n "${METAS[$g]:-}" ] || { echo "grupo desconhecido: $g (conheço: ${!METAS[*]})" >&2; exit 2; }; done
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$RAIZ"/dist/gros-core_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "sem chroot base em $BASE (rode 'sudo make fumaca' uma vez)" >&2; exit 1; }

R=""
limpar() {
    [ -n "$R" ] || return 0
    for p in /proc/[0-9]*; do if [ "$(readlink "$p/root" 2>/dev/null)" = "$R" ]; then kill -9 "${p#/proc/}" 2>/dev/null || true; fi; done
    for m in var/cache/gros/arduino var/cache/apt/archives dev/pts dev/shm dev sys proc; do
        if mountpoint -q "$R/$m"; then umount "$R/$m" || umount -l "$R/$m"; fi
    done
    rm -rf --one-file-system "$R"; R=""
}
trap limpar EXIT
log() { printf '>> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
dentro() { chroot "$R" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }

rodar_grupo() {
    local g="$1" metas=("${METAS[$1]}") rede=(--net) r=0
    if [ "$g" = embarcado ]; then
        # programa de fornecedor é só recomendado pelo metapacote (ADR 0024), e aqui o apt vai sem Recommends
        metas+=(arduino-ide)
        [ -n "$(find "$EXTRAS" "$RAIZ/dist" -name 'arduino-ide_*.deb' 2>/dev/null)" ] || python3 "$RAIZ/tools/externos.py" montar arduino-ide
    fi
    R="$(mktemp -d "$TRAB/toolchains-$g.XXXXXX")"
    chmod 755 "$R"
    log "$g: ${metas[*]} num Ubuntu 26.04 limpo"
    cp -a --reflink=auto "$BASE/." "$R/"
    mount -t proc proc "$R/proc"; mount -t sysfs sys "$R/sys"; mount --bind /dev "$R/dev"; mount --make-rprivate "$R/dev"
    mount -t devpts -o newinstance,ptmxmode=0666 devpts "$R/dev/pts"; mount -t tmpfs -o mode=1777 tmpfs "$R/dev/shm"
    mkdir -p "$CACHE/apt/partial" "$R/var/local/gros-repo"
    mount --bind "$CACHE/apt" "$R/var/cache/apt/archives"
    printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod +x "$R/usr/sbin/policy-rc.d"
    cat > "$R/etc/apt/sources.list" <<'FONTES'
deb http://archive.ubuntu.com/ubuntu resolute main universe restricted multiverse
deb http://archive.ubuntu.com/ubuntu resolute-updates main universe restricted multiverse
deb http://security.ubuntu.com/ubuntu resolute-security main universe restricted multiverse
FONTES
    # os nossos .deb, como na etapa "gros" da ISO. O de dist/ vence o de GROS_EXTRAS com o mesmo nome
    find "$EXTRAS" -name '*.deb' -exec cp -t "$R/var/local/gros-repo/" {} + 2>/dev/null || true
    find "$RAIZ/dist" -name '*.deb' -exec cp -t "$R/var/local/gros-repo/" {} +
    dentro apt-get update -qq
    dentro apt-get install -y -qq --no-install-recommends dpkg-dev >/dev/null 2>&1
    ( REPO="$RAIZ"; SEM_FORNECEDOR=0; . "$RAIZ/iso/ganchos/repos-10-fornecedores.sh" ) > "$SAIDA/$g.apt.log" 2>&1 \
        || { tail -20 "$SAIDA/$g.apt.log"; return 1; }
    dentro sh -c 'cd /var/local/gros-repo && dpkg-scanpackages -m . > Packages 2>/dev/null'
    echo "deb [trusted=yes] file:/var/local/gros-repo ./" > "$R/etc/apt/sources.list.d/gros-local.list"
    dentro apt-get update -qq
    # sem Recommends: se um item só funcionar com um recomendado, ele tem de virar dependência no metapacotes.ini
    if ! dentro apt-get install -y -q --no-install-recommends "${metas[@]}" >> "$SAIDA/$g.apt.log" 2>&1; then
        tail -30 "$SAIDA/$g.apt.log"; echo "  FALHA ${metas[*]} não instala"
        printf '%s\t%s\tFALHA\t\t0\n' "$g" "instalar ${metas[*]}" > "$SAIDA/$g.tsv"; return 1
    fi
    grep -m1 -E '^(Need to get|After this)' "$SAIDA/$g.apt.log" || true
    if [ "$g" = embarcado ]; then
        ( EDICAO=full; SEM_FORNECEDOR=0; GROS_CACHE="$CACHE"; . "$RAIZ/iso/ganchos/apps-30-arduino.sh" ) || return 1
    fi
    # a conta nasce depois de tudo instalado, como a que o instalador cria
    dentro useradd -m -s /bin/bash novato
    install -m 0755 "$RAIZ/tests/toolchains-roteiro.sh" "$R/usr/local/bin/toolchains-roteiro"
    if [ "$g" = nativo ]; then rede=(); fi
    rm -f "$R/tmp/relatorio.tsv"
    # processos próprios: o "nenhum serviço ligado" olha o ps, e a máquina de fora pode ter o Docker dela de pé
    # shellcheck disable=SC2016
    unshare "${rede[@]}" --pid --fork --kill-child --mount-proc="$R/proc" sh -c 'ip link set lo up 2>/dev/null; exec "$@"' sh chroot "$R" /usr/bin/env -i -C /home/novato HOME=/home/novato USER=novato \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin GROS_RELATORIO=/tmp/relatorio.tsv \
        setpriv --reuid=novato --regid=novato --init-groups toolchains-roteiro "$g" servicos || r=1
    { cat "$R/tmp/relatorio.tsv"
      printf '%s\tinstalado no chroot\tinfo\t%s\t0\n' "$g" "$(du -sh --one-file-system "$R" | cut -f1)"
      if [ -d "$R/opt/gros/arduino" ]; then printf '%s\t/opt/gros/arduino\tinfo\t%s\t0\n' "$g" "$(du -sh "$R/opt/gros/arduino" | cut -f1)"; fi
    } > "$SAIDA/$g.tsv"
    return $r
}

mkdir -p "$SAIDA"
ruins=""
for g in "$@"; do
    # fora do "if"/"||": ali o bash ignoraria o set -e de dentro da função
    set +e; ( set -e; trap limpar EXIT; rodar_grupo "$g" ); [ $? = 0 ] || ruins="$ruins $g"; set -e
done
python3 "$RAIZ/tests/toolchains-relatorio.py" "$SAIDA" "$RAIZ/docs/evidencias/fumaca-toolchains.md" \
    "$(git -C "$RAIZ" -c safe.directory='*' rev-parse --short HEAD 2>/dev/null || echo '?')"
if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" "$SAIDA" "$RAIZ/docs/evidencias/fumaca-toolchains.md"; fi
if [ -z "$ruins" ]; then echo "FUMAÇA-TOOLCHAINS: tudo certo ($*)"; else echo "FUMAÇA-TOOLCHAINS: falhou em$ruins"; exit 1; fi
