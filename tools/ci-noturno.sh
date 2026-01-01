#!/bin/bash
# A rodada da noite (ADR 0048): num Ubuntu 26.04 limpo (chroot), com as atualizações e o repositório do ROS de hoje,
# instala gros-core, gros-ros e gros-ros-lite, navega até uma meta nos níveis 0, 1 e 2 e roda o gros bench.
#
# Uso (root, com rede; ~3 GB de download, ~12 GB de disco; rode 'make deb' antes):  tools/ci-noturno.sh
#   GROS_NOTURNO=DIR           onde fica o chroot (padrão /srv/gros-lab/noturno); é apagado no fim
#   GROS_CHROOT_BASE=DIR       base limpa (padrão /srv/gros-lab/chroots/resolute; criada se faltar)
#   GROS_BENCH_DURACAO=S       segundos de navegação do bench (padrão 90)
# Saída em build/noturno/: nivel-N.log, bench-lite.json, comparacao.txt e resumo.md (também no resumo do GitHub).
# Todos os níveis rodam, mesmo que um falhe. Sai 1 se algum falhou ou se o bench piorou mais de 10% contra o aceito.
#
# Referência do bench: docs/bench/aceitos.json, chave "github" -> "lite" -> nome do JSON em docs/bench/. Sem ela, o
# número só é guardado.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
# montagens próprias: nada do que é montado aqui aparece no sistema, e tudo some quando o script termina
[ "${GROS_NOTURNO_NS:-}" = 1 ] || exec env GROS_NOTURNO_NS=1 unshare --mount --propagation private "$0" "$@"

BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
T="${GROS_NOTURNO:-/srv/gros-lab/noturno}"
SAIDA="$RAIZ/build/noturno"
DURACAO="${GROS_BENCH_DURACAO:-90}"
PACOTES=(gros-repos gros-core gros-ros gros-ros-lite)
for p in "${PACOTES[@]}"; do
    ls "$RAIZ"/dist/"${p}"_*.deb >/dev/null 2>&1 || { echo "falta dist/${p}_*.deb: rode 'make deb' antes" >&2; exit 1; }
done
[ ! -e "$T" ] || { echo "$T já existe: outra rodada em curso, ou sobra de uma que caiu (confira e apague)" >&2; exit 1; }

limpar() {
    local m
    for m in tmp/debs dev sys proc; do
        if mountpoint -q "$T/$m"; then umount -l -R "$T/$m"; fi
    done
    rm -rf --one-file-system "$T"
    if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" "$RAIZ/build"; fi
}
"$RAIZ/tests/base-chroot.sh" "$BASE"
rm -rf "$SAIDA"; mkdir -p "$SAIDA" "$T"
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --rbind /dev "$T/dev"; mount --make-rprivate "$T/dev"
cp -L /etc/resolv.conf "$T/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
# as mesmas fontes que o sistema instalado tem
cat > "$T/etc/apt/sources.list" <<'FIM'
deb http://archive.ubuntu.com/ubuntu resolute main universe restricted multiverse
deb http://archive.ubuntu.com/ubuntu resolute-updates main universe restricted multiverse
deb http://security.ubuntu.com/ubuntu resolute-security main universe restricted multiverse
FIM
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
como_robo() {
    chroot "$T" /usr/sbin/runuser -u robo -- /usr/bin/env -i PATH=/usr/bin:/bin HOME=/home/robo USER=robo LC_ALL=C.UTF-8 \
        TERM=dumb ROS_DOMAIN_ID=77 XDG_RUNTIME_DIR=/tmp/robo-run "$@"
}
instalar() {      # os .deb baixados saem na hora: são ~3 GB que o runner não tem de sobra
    dentro apt-get install -y -q -o APT::Keep-Downloaded-Packages=false -o Dpkg::Use-Pty=0 "$@" >> "$SAIDA/instalar.log" 2>&1 \
        || { tail -n 40 "$SAIDA/instalar.log"; echo "FALHA: instalar $*" >&2; exit 1; }
    dentro apt-get clean
}
mkdir -p "$T/tmp/deb"
for p in "${PACOTES[@]}"; do cp "$RAIZ"/dist/"${p}"_*.deb "$T/tmp/deb/"; done

echo ">> instalando no $(dentro sh -c '. /etc/os-release; echo "$PRETTY_NAME"')"
dentro apt-get update -qq
instalar ca-certificates iproute2 procps
instalar --no-install-recommends /tmp/deb/gros-repos_*.deb /tmp/deb/gros-core_*.deb
dentro apt-get update -qq
instalar /tmp/deb/gros-ros_*.deb /tmp/deb/gros-ros-lite_*.deb
ROS="$(dentro sh -c 'dpkg-query -W -f "\${Version}" ros-lyrical-navigation2')"
echo "   Nav2 $ROS · disco do sistema: $(du -sxh "$T" | cut -f1)"

dentro useradd -m -s /bin/bash robo
dentro install -d -m 0700 -o robo -g robo /tmp/robo-run
falhas=0
RESUMO=("# Rodada noturna: $(date -u +%Y-%m-%dT%H:%MZ)" "" "Commit $(git -C "$RAIZ" log -1 --format=%h 2>/dev/null || echo '?') · Nav2 $ROS" ""
        "| O quê | Resultado | Tempo |" "|---|---|---|")
for n in 0 1 2; do
    t0=$SECONDS
    if como_robo gros sim tb3 --level "$n" --meta 0.5 1.8 --verboso > "$SAIDA/nivel-$n.log" 2>&1; then r=ok; else
        r="**FALHOU** ($?)"; falhas=$((falhas + 1)); tail -n 30 "$SAIDA/nivel-$n.log"
    fi
    echo "  gros sim nível $n: $r em $((SECONDS - t0)) s"
    RESUMO+=("| gros sim tb3, nível $n, até a meta | $r | $((SECONDS - t0)) s |")
done

t0=$SECONDS
if como_robo gros bench --perfil lite --duracao "$DURACAO" --nota "noturno da CI" --saida /tmp/robo-run/bench.json > "$SAIDA/bench.log" 2>&1
then r=ok; else r="**FALHOU** ($?)"; falhas=$((falhas + 1)); tail -n 30 "$SAIDA/bench.log"; fi
if [ -f "$T/tmp/robo-run/bench.json" ]; then cp "$T/tmp/robo-run/bench.json" "$SAIDA/bench-lite.json"; fi
echo "  gros bench lite: $r em $((SECONDS - t0)) s"
RESUMO+=("| gros bench, perfil lite, $DURACAO s | $r | $((SECONDS - t0)) s |")

if [ -f "$SAIDA/bench-lite.json" ]; then
    referencia="$(python3 "$RAIZ/tools/ci-aceito.py" github lite)"
    if [ -z "$referencia" ]; then
        r="sem referência aceita: número só guardado"
    elif python3 "$RAIZ/tools/gros/gros" bench --comparar "$referencia" --atual "$SAIDA/bench-lite.json" > "$SAIDA/comparacao.txt" 2>&1
    then r="sem regressão"; else r="**REGRESSÃO** contra $(basename "$referencia")"; falhas=$((falhas + 1)); cat "$SAIDA/comparacao.txt"; fi
    echo "  comparação: $r"
    RESUMO+=("| comparação com o aceito | $r | |")
fi

printf '%s\n' "${RESUMO[@]}" > "$SAIDA/resumo.md"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then cat "$SAIDA/resumo.md" >> "$GITHUB_STEP_SUMMARY"; fi
if [ "$falhas" = 0 ]; then echo "NOTURNO: tudo certo"; else echo "NOTURNO: $falhas falha(s)"; exit 1; fi
