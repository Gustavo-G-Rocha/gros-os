#!/bin/bash
# O conferidor de abertura (mime/abrir.py) contra um KWin de verdade, sem tela, num Ubuntu 26.04 limpo (root; rede).
# NÃO é parte do `make teste`.
#
#   tests/abrir-chroot.sh                                   programas de mentira: o bom e o de instância única passam; o que
#                                                           mostra erro e fica de pé, o que fecha e o que sai com erro, não
#   tests/abrir-chroot.sh "okular kate" --abrir 8 --so documentos/exemplo.pdf documentos/notas.txt
#                                                           instala estes pacotes e abre as amostras neles de verdade
#   tests/abrir-chroot.sh "librecad f3d" programas --grupo gros-eng-cad
#   tests/abrir-chroot.sh grupo:img --abrir 6               todas as amostras do grupo, com tudo que as abre no GROS
#
# Na lista vale nome de pacote (Ubuntu ou fornecedor do gros-repos), flatpak:ID (do Flathub) e externo:NOME (de dist/extras: rode antes
# tools/externos.py montar NOME). O Flatpak precisa de espaço de usuário liberado: sysctl kernel.apparmor_restrict_unprivileged_userns=0.
#
# GROS_ABRIR_SAIDA=PASTA traz de volta o relatório e as capturas, com uma prancha (JPEG) delas.
# Precisa do gros-core, gros-mime e gros-desktop em dist/ (make deb). GROS_ABRIR_DIR muda a pasta de trabalho.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
D="${GROS_ABRIR_DIR:-/srv/gros-lab/ag-k14/kwin}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
PROGRAMAS="${1:-}"; [ $# = 0 ] || shift
case "${1:-}" in ""|sistema|programas) ;; *) set -- sistema "$@" ;; esac

GRUPO=""
if [ "${PROGRAMAS#grupo:}" != "$PROGRAMAS" ]; then
    GRUPO="${PROGRAMAS#grupo:}"
    PROGRAMAS="$(python3 "$RAIZ/tests/abrir_no_kwin.py" pacotes "$GRUPO")"
    set -- "$@" --grupo "$GRUPO"
fi

# O KWin só captura a tela desenhando com OpenGL. A placa de mentira do kernel (vgem) basta, vista como a única do chroot: com CI=1 o
# KWin sem tela abre a /dev/dri/card0 direto, porque a libdrm ainda não enxerga a vgem dos kernels novos.
VGEM="" PLACA=""
if [ -d /sys/module/vgem ] || { modprobe vgem 2>/dev/null && VGEM=1; }; then
    for c in /sys/class/drm/card*; do
        case "$(readlink -f "$c")" in */vgem/*) PLACA="$(cat "$c/dev")" ;; esac
    done
fi
[ -n "$PLACA" ] || ls /dev/dri/renderD* >/dev/null 2>&1 \
    || { echo "FALHA: sem placa de vídeo e sem o módulo vgem, o KWin não captura a tela" >&2; exit 1; }
"$RAIZ/tests/base-chroot.sh"
"$RAIZ/tests/kde-chroot.sh" preparar "$D"
trap '"$RAIZ/tests/kde-chroot.sh" apagar "$D"; [ -z "$VGEM" ] || modprobe -r vgem 2>/dev/null || true' EXIT
mkdir -p "$D/opt/gros-abrir"
cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-mime_*.deb "$RAIZ"/dist/gros-desktop_*.deb "$RAIZ/tests/abrir_no_kwin.py" "$D/opt/gros-abrir/"
DEBS="" FLATPAKS=""
for p in $PROGRAMAS; do
    case "$p" in
        flatpak:*) FLATPAKS+=" ${p#flatpak:}" ;;
        externo:*) cp "$RAIZ/dist/extras/${p#externo:}"_*.deb "$D/opt/gros-abrir/" || { echo "falta dist/extras/${p#externo:}: python3 tools/externos.py montar ${p#externo:}" >&2; exit 1; }
                   DEBS+=" ./${p#externo:}_*.deb" ;;
        *) DEBS+=" $p" ;;
    esac
done
case " $DEBS" in *" ros-"*|*" firefox"*) cp "$RAIZ"/dist/gros-repos_*.deb "$D/opt/gros-abrir/" ;; esac
cat > "$D/opt/gros-abrir/rodar.sh" <<'EOS'
#!/bin/bash
# dentro do chroot, como root: instala, cria um usuário comum e abre a sessão dele
# (sem o plasma-integration, o Qt com KDE_SESSION_VERSION=6 cai ao abrir, e o KWin junto)
set -uo pipefail
cd /opt/gros-abrir
if [ -e gros-repos_*.deb ]; then
    { dpkg -i gros-repos_*.deb && apt-get update -q; } > repos.log 2>&1 || { tail -20 repos.log; echo "FALHA: fornecedores"; exit 1; }
fi
apt-get install -y -qq --no-install-recommends ./gros-core_*.deb ./gros-mime_*.deb kde-cli-tools kdialog kde-spectacle plasma-integration \
    python3-pyqt6 breeze-icon-theme fonts-noto-core dbus-x11 libgl1-mesa-dri libegl1 language-pack-pt ${FLATPAKS:+flatpak} > apt.log 2>&1 \
    || { tail -30 apt.log; echo "FALHA: instalar"; exit 1; }
# estes com os recomendados, como na ISO: sem o scdaemon o Kleopatra abre um autoteste reprovado no lugar do certificado
# shellcheck disable=SC2086
[ -z "${DEBS:-}" ] || apt-get install -y -qq ${DEBS} >> apt.log 2>&1 || { tail -30 apt.log; echo "FALHA: instalar os programas"; exit 1; }
if [ -n "${FLATPAKS:-}" ]; then
    flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    # shellcheck disable=SC2086
    flatpak install --system --noninteractive -y flathub $FLATPAKS > flatpak.log 2>&1 || { tail -30 flatpak.log; echo "FALHA: flatpak"; exit 1; }
fi
dpkg-deb --fsys-tarfile gros-desktop_*.deb | tar -x -C / ./etc/xdg/mimeapps.list ./usr/share/gros/ros ./usr/lib/gros/ros
id abrir >/dev/null 2>&1 || useradd -m -u 4321 -s /bin/bash abrir       # uid fora da faixa dos usuários da forja
install -d -m 1777 /tmp/.X11-unix
mount -t tmpfs -o mode=1777 tmpfs /dev/shm          # o /dev do chroot vem sem ele, e o Qt WebEngine (Calibre) não abre
install -d -m 0700 -o abrir -g abrir /tmp/xdg-abrir
install -d -o abrir -g abrir /opt/gros-abrir/saida
AMB=()
if [ -n "${PLACA:-}" ]; then            # o /dev daqui é só deste chroot (kde-chroot.sh): a máquina continua vendo a pasta dela
    mount -t tmpfs -o mode=0755 tmpfs /dev/dri
    mknod -m 0666 /dev/dri/card0 c "${PLACA%:*}" "${PLACA#*:}"; AMB=(CI=1)
fi
for g in $(stat -c %g /dev/dri/* 2>/dev/null | sort -u); do        # o KWin precisa da placa para oferecer captura
    getent group "$g" >/dev/null || groupadd -g "$g" "placa$g"
    usermod -aG "$g" abrir
done
runuser -u abrir -- env -i HOME=/home/abrir USER=abrir LOGNAME=abrir PATH=/usr/local/bin:/usr/bin:/bin LANG=pt_BR.UTF-8 \
    XDG_DATA_DIRS=/var/lib/flatpak/exports/share:/usr/local/share:/usr/share XDG_RUNTIME_DIR=/tmp/xdg-abrir XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE KDE_SESSION_VERSION=6 KDE_FULL_SESSION=true QT_FORCE_STDERR_LOGGING=1 \
    KWIN_COMPOSE=O2 KWIN_SCREENSHOT_NO_PERMISSION_CHECKS=1 "${AMB[@]}" \
    dbus-run-session -- timeout "${PRAZO:-1500}" kwin_wayland --virtual --width 1280 --height 800 --xwayland --no-lockscreen \
    --exit-with-session=/opt/gros-abrir/sessao.sh > /opt/gros-abrir/kwin.log 2>&1
kwin=$?
cp kwin.log saida/
cat saida/log.txt || true
[ -s saida/codigo ] || { echo "a sessão não terminou: kwin saiu com $kwin"; tail -30 kwin.log; exit 1; }
exit "$(cat saida/codigo)"
EOS
{
    echo '#!/bin/bash'
    echo 'cd ~; exec > /opt/gros-abrir/saida/log.txt 2>&1'
    if [ -n "$PROGRAMAS" ]; then
        printf '/usr/lib/gros/mime/checar-mime'; printf ' %q' "$@" --relatorio /opt/gros-abrir/saida/r.md --mostrar; echo
    else
        echo 'python3 /opt/gros-abrir/abrir_no_kwin.py'
    fi
    echo 'echo $? > /opt/gros-abrir/saida/codigo'
} > "$D/opt/gros-abrir/sessao.sh"
chmod 0755 "$D/opt/gros-abrir/"*.sh
cod=0
"$RAIZ/tests/kde-chroot.sh" raiz "$D" env DEBS="$DEBS" FLATPAKS="$FLATPAKS" PLACA="$PLACA" PRAZO="${GROS_ABRIR_PRAZO:-${GRUPO:+5400}}" bash /opt/gros-abrir/rodar.sh || cod=$?
if [ -n "${GROS_ABRIR_SAIDA:-}" ]; then
    mkdir -p "$GROS_ABRIR_SAIDA"; cp -r "$D/opt/gros-abrir/saida/." "$GROS_ABRIR_SAIDA/"
    for p in "$GROS_ABRIR_SAIDA"/*capturas; do
        [ ! -d "$p" ] || python3 "$RAIZ/lab/vbox/corpus_prancha.py" "$p" "$p.jpg" || echo "aviso: sem a prancha de $p"
    done
fi
[ "$cod" = 0 ] && echo "ABRIR: tudo certo" || echo "ABRIR: falhou ($cod)"
exit "$cod"
