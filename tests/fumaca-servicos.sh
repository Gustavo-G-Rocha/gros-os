#!/bin/bash
# "Instalado não é rodando" num Ubuntu 26.04 limpo (chroot), com os pacotes e o systemctl de verdade (ADR 0025).
#   1. gros-core primeiro, serviços da Full depois: o preset sozinho tem de bastar (é o `gros install` na Lite)
#   2. atualização automática: origens, unidades e uma rodada de verdade do unattended-upgrade com um par de snapshots
#   3. serviços primeiro, gros-core depois: tudo ligado, e o gancho da ISO conserta
# NÃO testa serviço rodando nem o timer disparando: isso é VM.
#
# Uso (root): tests/fumaca-servicos.sh [chroot-base]     (~1 GB de download; GROS_FUMACA_TRAB muda a pasta)
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$RAIZ"/dist/gros-core_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta a base $BASE (tests/fumaca-chroot.sh cria)" >&2; exit 1; }

# os pacotes que trazem as unidades da tabela na Full (o metapacote inteiro é a ISO que prova: gancho vivo-20)
SERVICOS="postgresql mysql-server docker.io podman libvirt-daemon-system open-iscsi cups cups-browsed sane-utils
    avahi-daemon apport whoopsie mosquitto pcscd iperf3 erlang-base lttng-tools fluidsynth jupyter-notebook
    gnustep-base-runtime bluez"

TRAB="$(mktemp -d "${GROS_FUMACA_TRAB:-/srv/gros-lab}/fumaca-servicos.XXXXXX")"
R=""
soltar() { for m in dev/pts dev sys proc; do if mountpoint -q "$R/$m"; then umount -l "$R/$m"; fi; done; }
trap '[ -z "$R" ] || soltar; rm -rf --one-file-system "$TRAB"' EXIT
dentro() { chroot "$R" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
falhas=0
confere() { local d="$1"; shift; if "$@" >"$TRAB/saida" 2>&1; then echo "  ok    $d"; else echo "  FALHA $d"; sed 's/^/        /' "$TRAB/saida" | tail -15; falhas=$((falhas + 1)); fi; }
instalar() { dentro apt-get install -y -q "$@" > "$TRAB/apt.log" 2>&1 || { tail -30 "$TRAB/apt.log"; echo "FALHA: apt install $1..."; exit 1; }; }

nova_raiz() {
    [ -z "$R" ] || { soltar; rm -rf --one-file-system "$R"; }
    R="$TRAB/raiz"
    cp -a --reflink=auto "$BASE/." "$R/"
    mount -t proc proc "$R/proc"; mount -t sysfs sys "$R/sys"; mount --bind /dev "$R/dev"
    mount --make-rprivate "$R/dev"
    mount -t devpts devpts "$R/dev/pts"
    printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod +x "$R/usr/sbin/policy-rc.d"
    mkdir -p "$TRAB/cache"; cp "$RAIZ"/dist/gros-core_*.deb "$R/gros-core.deb"
    # guarda o que baixou entre as duas raízes
    cp -a "$TRAB/cache/." "$R/var/cache/apt/archives/" 2>/dev/null || true
    echo "deb http://security.ubuntu.com/ubuntu resolute-security main restricted universe multiverse" > "$R/etc/apt/sources.list.d/seguranca.list"
    dentro apt-get update -qq
}

echo ">> 1. gros-core primeiro, serviços depois (só o preset)"
nova_raiz
instalar --no-install-recommends /gros-core.deb
# shellcheck disable=SC2086
instalar $SERVICOS
cp -a "$R"/var/cache/apt/archives/*.deb "$TRAB/cache/" 2>/dev/null || true
confere "gros svc conferir sai 0 sem ninguém aplicar nada" dentro gros svc conferir
sed 's/^/        /' "$TRAB/saida"
confere "cups.socket, pcscd.socket e libvirtd.socket ligados" dentro systemctl is-enabled cups.socket cups.path pcscd.socket libvirtd.socket virtlogd.socket
confere "epmd não escuta a rede no boot" dentro sh -c '! systemctl is-enabled epmd.socket epmd.service'
confere "Jupyter e FluidSynth não sobem no login" dentro sh -c '! systemctl --global is-enabled jupyter-notebook.service fluidsynth.service'
dentro systemctl enable postgresql.service >/dev/null 2>&1
confere "reinstalar não desfaz o que o dono ligou" dentro sh -c 'apt-get install -y -q --reinstall postgresql-common && systemctl is-enabled postgresql.service'
echo "  o que sobe sozinho com tudo isto instalado:"
dentro systemctl list-unit-files --no-legend --state=enabled | awk '{printf "%s ", $1}' | fold -s -w 110 | sed 's/^/        /'; echo

echo ">> 2. atualização automática"
confere "só origens de segurança e o arquivo do lançamento" dentro sh -c '
    apt-config dump | grep -E "^Unattended-Upgrade::(Allowed-Origins|Origins-Pattern)::" > /tmp/origens; cat /tmp/origens
    [ "$(wc -l < /tmp/origens)" = 4 ] && [ "$(grep -c -- "-security\"" /tmp/origens)" = 3 ] && grep -q "{distro_codename}\";" /tmp/origens'
confere "o unattended-upgrade entende igual" dentro sh -c '
    unattended-upgrade --dry-run --debug 2>&1 | grep -i "allowed origins" | tee /tmp/uu
    ! grep -qE -- "-(updates|proposed|backports)" /tmp/uu && grep -q -- "-security" /tmp/uu'
confere "as unidades com os drop-ins são válidas" dentro sh -c '
    systemd-analyze verify --man=no /usr/lib/systemd/system/apt-daily.service /usr/lib/systemd/system/apt-daily-upgrade.service \
        /usr/lib/systemd/system/apt-daily.timer /usr/lib/systemd/system/apt-daily-upgrade.timer 2>&1 | grep -E "10-gros|apt-daily" && exit 1; exit 0'

# rodada de verdade: volta alguns pacotes à versão do lançamento e deixa o unattended-upgrade corrigi-los.
# O snapper é falso (chroot sem btrfs); o gancho do apt, o snapper-apt e a árvore de processos são os reais.
cat > "$R/usr/bin/snapper" <<'FIM'
#!/bin/sh
case "$*" in *create*) n=$(($(cat /tmp/snap.n 2>/dev/null || echo 0) + 1)); echo $n > /tmp/snap.n; echo "$n $*" >> /tmp/snap.log
    case "$*" in *" -p "*) echo $n ;; esac ;; esac
FIM
chmod +x "$R/usr/bin/snapper"
mkdir -p "$R/etc/snapper/configs" "$R/run/gros"; : > "$R/etc/snapper/configs/root"; : > "$R/etc/gros/snapshots-do-apt"
echo 'DISABLE_APT_SNAPSHOT="yes"' > "$R/etc/default/snapper"
dentro python3 - > "$TRAB/voltar" <<'FIM'
import apt
c = apt.Cache()
for p in c:
    if p.is_installed and not p.essential:
        seg = [v for v in p.versions if any(o.archive == "resolute-security" for o in v.origins)]
        rel = [v for v in p.versions if any(o.archive == "resolute" for o in v.origins)]
        if seg and rel and max(seg) == max(p.versions) and max(rel) < max(seg):
            print(p.name, rel[0].version, sep="=")
FIM
voltou=0; tentei=0
while read -r p; do
    if [ $voltou = 3 ] || [ $tentei = 12 ]; then break; fi
    tentei=$((tentei + 1))
    if dentro apt-get install -y -q --allow-downgrades --no-remove "$p" >/dev/null 2>&1 </dev/null; then voltou=$((voltou + 1)); echo "        voltei $p"; fi
done < "$TRAB/voltar"
if [ $voltou = 0 ]; then
    echo "  --    rodada de verdade: nenhum pacote instalado tem correção de segurança hoje"
else
    rm -f "$R/tmp/snap.log"
    dentro sh -c '/usr/lib/gros/snapper-apt rodada-inicio; unattended-upgrade -d; /usr/lib/gros/snapper-apt rodada-fim' > "$TRAB/uu.log" 2>&1 || true
    confere "o unattended-upgrade instalou as correções" grep -qE 'Packages that will be upgraded: .+|All upgrades installed' "$TRAB/uu.log"
    cp "$R/tmp/snap.log" "$TRAB/snap.log" 2>/dev/null || : > "$TRAB/snap.log"
    confere "um par de snapshots só, marcado como do apt" sh -c "cat '$TRAB/snap.log'; [ \$(wc -l < '$TRAB/snap.log') = 2 ] && [ \$(grep -c origem=apt '$TRAB/snap.log') = 2 ] && grep -q 'unattended-upgrade' '$TRAB/snap.log'"
    sed 's/^/        /' "$TRAB/snap.log"
    confere "a segunda rodada do dia é recusada" dentro sh -c '/usr/lib/gros/atualizacao-ociosa instalar | grep "já rodou hoje"'
fi

echo ">> 3. serviços primeiro, gros-core depois (gancho da ISO)"
nova_raiz
# shellcheck disable=SC2086
instalar $SERVICOS
instalar --no-install-recommends /gros-core.deb
confere "sem o gancho sobra serviço ligado" dentro sh -c 'gros svc conferir; [ $? = 1 ]'
sed 's/^/        /' "$TRAB/saida"
log() { :; }
gancho() { (set -e; . "$RAIZ/iso/ganchos/vivo-20-servicos.sh"); }
confere "o gancho vivo-20 aplica, confere e passa" gancho
confere "gros svc conferir sai 0" dentro gros svc conferir

echo
if [ $falhas = 0 ]; then echo "FUMAÇA DOS SERVIÇOS: passou"; else echo "FUMAÇA DOS SERVIÇOS: $falhas falha(s)"; exit 1; fi
