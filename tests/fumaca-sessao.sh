#!/bin/bash
# Fumaça dos padrões da sessão (ADR 0040) num Ubuntu 26.04 limpo (chroot), sem tela: o KWin 6.6 de verdade (--virtual) diz
# de quem é o Meta+T, o KRunner carrega só o que o krunnerrc deixa, o apt não acorda o PackageKit e cada uso de uma chave
# SSH pede um clique (tests/ssh-confirmacao.sh). NÃO testa falta de RAM nem o tempo de login: isso é VM.
#   sudo tests/fumaca-sessao.sh [chroot-base]        GROS_CHROOT_TMP=pasta da cópia descartável (padrão: /srv/gros-lab)
#   GROS_CHROOT_FICA=1                               guarda a cópia e a reaproveita na próxima vez
# shellcheck disable=SC2016  # aspas simples de propósito: o $ é expandido dentro do chroot
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base em $BASE (tests/base-chroot.sh)" >&2; exit 1; }
for p in core theme mime desktop; do ls "$RAIZ"/dist/gros-${p}_*.deb >/dev/null; done
TMP="${GROS_CHROOT_TMP:-/srv/gros-lab}"; mkdir -p "$TMP"
if [ "${GROS_CHROOT_FICA:-}" ]; then T="$TMP/fumaca-sessao"; mkdir -p "$T"; else T="$(mktemp -d "$TMP/fumaca-sessao.XXXXXX")"; fi
desmontar() { for m in dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done; }
limpar() { desmontar; [ "${GROS_CHROOT_FICA:-}" ] || rm -rf --one-file-system "$T"; }
trap limpar EXIT
[ -x "$T/usr/bin/apt-get" ] || cp -a --reflink=auto "$BASE/." "$T/"
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
mount -t devpts devpts "$T/dev/pts" -o newinstance,ptmxmode=0666
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
rm -rf "$T/tmp/k23"; mkdir -p "$T/tmp/k23"
cp "$RAIZ"/dist/gros-{core,theme,mime,desktop}_*.deb "$RAIZ/tests/ssh-confirmacao.sh" "$T/tmp/k23/"
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
falhas=0
confere() { local n="$1"; shift; if "$@" >"$T/tmp/k23/ultimo.log" 2>&1; then echo "  ok     $n"; else echo "  FALHOU $n"; tail -8 "$T/tmp/k23/ultimo.log" | sed 's/^/         /'; falhas=$((falhas + 1)); fi; }

echo ">> o que o apt traria com o gros-desktop (com Recommends, como na ISO)"
dentro apt-get update -qq
dentro sh -c 'apt-get install -s -y /tmp/k23/*.deb' > "$T/tmp/k23/simula.txt" 2>&1 || { tail -20 "$T/tmp/k23/simula.txt"; exit 1; }
traz() { grep -q "^Inst $1 " "$T/tmp/k23/simula.txt"; }
nao_traz() { ! traz "$1"; }
if ! dentro dpkg -s gros-desktop >/dev/null 2>&1; then
    for p in systemd-oomd plasma-discover plasma-discover-backend-flatpak ksshaskpass; do confere "traz $p" traz $p; done
    for p in plasma-discover-notifier plasma-discover-backend-snap snapd; do confere "não traz $p" nao_traz $p; done
fi

echo ">> instalando o que as provas usam"
dentro apt-get install -y -qq --no-install-recommends plasma-workspace plasma-desktop systemsettings plasma-integration milou konsole kwin-wayland xwayland \
    kdialog ksshaskpass powerdevil plasma-widgets-addons plasma-runners-addons packagekit update-notifier-common etckeeper dbus-daemon breeze \
    openssh-server xvfb xdotool procps libglib2.0-bin > "$T/tmp/k23/apt.log" 2>&1 || { tail -20 "$T/tmp/k23/apt.log"; exit 1; }

echo ">> gancho do PackageKit no apt"
G=/etc/apt/apt.conf.d/20packagekit
ganchos() { dentro apt-config dump | grep -E '^(DPkg|APT::Update)::Post-Invoke'; }
if ! dentro dpkg -s gros-desktop >/dev/null 2>&1; then
    ganchos > "$T/tmp/k23/antes"
    confere "o Ubuntu acorda o PackageKit a cada apt" grep -q StateHasChanged "$T/tmp/k23/antes"
fi
dentro sh -c 'dpkg -i --force-depends --force-confnew /tmp/k23/gros-*.deb' > "$T/tmp/k23/dpkg.log" 2>&1 || { tail -20 "$T/tmp/k23/dpkg.log"; exit 1; }
ganchos > "$T/tmp/k23/depois"
confere "o gancho do PackageKit saiu do caminho" sh -c "[ ! -e '$T$G' ] && [ -e '$T$G.disabled' ]"
confere "toda chamada ao PackageKit confere antes se ele está de pé" sh -c "[ \$(grep -c StateHasChanged '$T/tmp/k23/depois') = 2 ] && ! grep StateHasChanged '$T/tmp/k23/depois' | grep -v 'if pgrep -x packagekitd'"
if [ -s "$T/tmp/k23/antes" ]; then
    # o único que entra é o dos snapshots, do gros-core (80gros-snapper; ADR 0013)
    confere "os outros ganchos do apt ficaram (etckeeper, update-stamp)" \
        sh -c "for f in antes depois; do grep -v -e StateHasChanged -e '\"\";' '$T/tmp/k23/'\$f | LC_ALL=C sort > '$T/tmp/k23/'\$f.o; done; cd '$T/tmp/k23'; grep -q etckeeper antes.o && LC_ALL=C diff antes.o depois.o > novos; [ \$(grep -c '^[<>]' novos) = 1 ] && grep -q '^> .*/usr/lib/gros/snapper-apt post' novos || { cat novos; false; }"
fi
confere "o apt não reclama do arquivo desviado" sh -c "! chroot '$T' apt-config dump 2>&1 >/dev/null | grep ."
dentro apt-get install -y -qq --reinstall -o DPkg::Options::=--force-confold packagekit > "$T/tmp/k23/apt.log" 2>&1 || true
confere "reinstalar o PackageKit não traz o gancho de volta" sh -c "[ ! -e '$T$G' ] && [ -e '$T$G.disabled' ]"

echo ">> KWin e KRunner"
cat > "$T/tmp/k23/sessao.sh" <<'S'
#!/bin/bash
exec > /tmp/k23/sessao.log 2>&1
de_quem() { busctl --user call org.kde.kglobalaccel /kglobalaccel org.kde.KGlobalAccel action i $((0x10000000 | $1)); }
for _ in $(seq 1 60); do busctl --user status org.kde.kglobalaccel >/dev/null 2>&1 && break; sleep 0.5; done; sleep 3
echo "Meta+T: $(de_quem 0x54)"; echo "Meta+R: $(de_quem 0x52)"
krunner_com() {   # rótulo, pastas de configuração do sistema
    XDG_CONFIG_DIRS="$2" krunner --daemon >/dev/null 2>&1 & local p=$!
    for _ in $(seq 1 60); do busctl --user status org.kde.krunner >/dev/null 2>&1 && break; sleep 0.5; done
    busctl --user call org.kde.krunner /App org.kde.krunner.App query s konsole >/dev/null; sleep 8
    echo "KRunner $1: PSS $(awk '/^Pss:/{print int($2/1024)}' /proc/$p/smaps_rollup) MB; $(grep -o 'krunner/[^ ]*\.so' /proc/$p/maps | sed 's,krunner/,,;s,\.so,,' | sort -u | tr '\n' ' ')"
    kill $p; wait $p 2>/dev/null; sleep 1
}
mkdir -p /tmp/k23/xdg; cp -a /etc/xdg/. /tmp/k23/xdg/; rm -f /tmp/k23/xdg/krunnerrc
krunner_com "do GROS" /etc/xdg; krunner_com "sem o krunnerrc" /tmp/k23/xdg
S
chmod 755 "$T/tmp/k23/sessao.sh"; chmod 777 "$T/tmp/k23"
cat > "$T/tmp/k23/entra.sh" <<'S'
#!/bin/bash
# uid próprio: num chroot os processos são os da máquina toda
U=grosses N=4392; pgrep -u $N >/dev/null && { echo "já há processo do uid $N"; exit 1; }
userdel -r $U 2>/dev/null; useradd -m -u $N -s /bin/bash $U; rm -rf /tmp/k23/run /tmp/k23/xdg; install -d -m 700 -o $U -g $U /tmp/k23/run; install -d -m 1777 /tmp/.X11-unix
runuser -u $U -- env -i HOME=/home/$U USER=$U LOGNAME=$U PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/tmp/k23/run XDG_CURRENT_DESKTOP=KDE XDG_DATA_DIRS=/usr/share \
    KDE_FULL_SESSION=true KDE_SESSION_VERSION=6 LANG=C.UTF-8 QT_QUICK_BACKEND=software dbus-run-session -- timeout 240 kwin_wayland --virtual \
    --width 1280 --height 800 --xwayland --no-lockscreen --exit-with-session=/tmp/k23/sessao.sh > /tmp/k23/kwin.log 2>&1
pkill -u $N; true
S
dentro bash /tmp/k23/entra.sh || true
L="$T/tmp/k23/sessao.log"; sed 's/^/     /' "$L" || { tail -20 "$T/tmp/k23/kwin.log"; exit 1; }
confere "Meta+T é do Konsole" grep -q '^Meta+T: .*org.kde.konsole.desktop' "$L"
confere "Meta+R é do Modo ROS" grep -q '^Meta+R: .*gros-modo-ros.desktop' "$L"
QP="$T/usr/lib/x86_64-linux-gnu/qt6/plugins/kf6/krunner"
for p in $(sed -n 's/Enabled=false$//p' "$T/etc/xdg/krunnerrc"); do
    if [ -e "$QP/$p.so" ]; then
        confere "KRunner: $p não carrega" sh -c "! grep '^KRunner do GROS' '$L' | grep -qw -- '$p'"
    else
        case $p in browserhistory|browsertabs) ;;                          # plasma-browser-integration, que o GROS não traz por padrão
            *) confere "KRunner: $p existe" grep -qsx "X-KDE-PluginInfo-Name=$p" "$T"/usr/share/krunner/dbusplugins/*.desktop ;; esac
    fi
done
for p in calculator unitconverter krunner_services krunner_systemsettings krunner_placesrunner locations krunner_recentdocuments krunner_shell krunner_sessions; do
    confere "KRunner: $p carrega" sh -c "grep '^KRunner do GROS' '$L' | grep -qw -- '$p'"
done

echo ">> SSH: cada uso da chave pede um clique"
dentro bash /tmp/k23/ssh-confirmacao.sh || falhas=$((falhas + 1))

echo ">> tirando o gros-desktop"
dentro dpkg -r --force-depends gros-desktop > "$T/tmp/k23/dpkg.log" 2>&1 || true
confere "o gancho do PackageKit volta ao lugar" sh -c "[ -e '$T$G' ] && [ ! -e '$T$G.disabled' ] && ! chroot '$T' dpkg-divert --list | grep -q packagekit"
echo "falhas: $falhas"; exit $((falhas > 0))
