#!/bin/bash
# O conferidor de abertura (mime/abrir.py) contra um KWin de verdade, sem tela, num Ubuntu 26.04 limpo (root; rede).
# NÃO é parte do `make teste`.
#
#   tests/abrir-chroot.sh                                   programas de mentira: o bom e o de instância única passam; o que
#                                                           mostra erro e fica de pé, o que fecha e o que sai com erro, não
#   tests/abrir-chroot.sh "okular kate" --abrir 8 --so documentos/exemplo.pdf documentos/notas.txt
#                                                           instala estes pacotes e abre as amostras neles de verdade
#   tests/abrir-chroot.sh "librecad f3d" programas --grupo gros-eng-cad
#
# Precisa do gros-core, gros-mime e gros-desktop em dist/ (make deb). GROS_ABRIR_DIR muda a pasta de trabalho.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
D="${GROS_ABRIR_DIR:-/srv/gros-lab/ag-k14/kwin}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
PROGRAMAS="${1:-}"; [ $# = 0 ] || shift
case "${1:-}" in ""|sistema|programas) ;; *) set -- sistema "$@" ;; esac

# máquina sem placa de vídeo: uma de mentira, só com memória, basta para o KWin desenhar com OpenGL
PLACA=""
if ! ls /dev/dri/renderD* >/dev/null 2>&1; then
    if modprobe vgem 2>/dev/null; then PLACA=vgem; else echo "aviso: sem /dev/dri/renderD*: as capturas ficam sem conferir"; fi
fi
"$RAIZ/tests/base-chroot.sh"
"$RAIZ/tests/kde-chroot.sh" preparar "$D"
trap '"$RAIZ/tests/kde-chroot.sh" apagar "$D"; [ -z "$PLACA" ] || modprobe -r vgem 2>/dev/null || true' EXIT
mkdir -p "$D/opt/gros-abrir"
cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-mime_*.deb "$RAIZ"/dist/gros-desktop_*.deb "$RAIZ/tests/abrir_no_kwin.py" "$D/opt/gros-abrir/"
cat > "$D/opt/gros-abrir/rodar.sh" <<'EOS'
#!/bin/bash
# dentro do chroot, como root: instala, cria um usuário comum e abre a sessão dele
# (sem o plasma-integration, o Qt com KDE_SESSION_VERSION=6 cai ao abrir, e o KWin junto)
set -uo pipefail
cd /opt/gros-abrir
apt-get install -y -qq --no-install-recommends ./gros-core_*.deb ./gros-mime_*.deb kde-cli-tools kdialog kde-spectacle plasma-integration \
    python3-pyqt6 breeze-icon-theme fonts-noto-core dbus-x11 libgl1-mesa-dri ${PROGRAMAS:-} > apt.log 2>&1 \
    || { tail -30 apt.log; echo "FALHA: instalar"; exit 1; }
dpkg-deb --fsys-tarfile gros-desktop_*.deb | tar -x -C / ./etc/xdg/mimeapps.list
id abrir >/dev/null 2>&1 || useradd -m -u 4321 -s /bin/bash abrir       # uid fora da faixa dos usuários da forja
install -d -m 1777 /tmp/.X11-unix
mount -t tmpfs -o mode=1777 tmpfs /dev/shm          # o /dev do chroot vem sem ele, e o Qt WebEngine (Calibre) não abre
install -d -m 0700 -o abrir -g abrir /tmp/xdg-abrir
install -d -o abrir -g abrir /opt/gros-abrir/saida
for g in $(stat -c %g /dev/dri/* 2>/dev/null | sort -u); do        # o KWin precisa da placa para oferecer captura
    getent group "$g" >/dev/null || groupadd -g "$g" "placa$g"
    usermod -aG "$g" abrir
done
runuser -u abrir -- env -i HOME=/home/abrir USER=abrir LOGNAME=abrir PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 \
    XDG_RUNTIME_DIR=/tmp/xdg-abrir XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE KDE_SESSION_VERSION=6 KDE_FULL_SESSION=true QT_FORCE_STDERR_LOGGING=1 \
    KWIN_SCREENSHOT_NO_PERMISSION_CHECKS=1 \
    dbus-run-session -- timeout "${PRAZO:-1500}" kwin_wayland --virtual --width 1280 --height 800 --xwayland --no-lockscreen \
    --exit-with-session=/opt/gros-abrir/sessao.sh > /opt/gros-abrir/kwin.log 2>&1
kwin=$?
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
"$RAIZ/tests/kde-chroot.sh" rodar "$D" env PROGRAMAS="$PROGRAMAS" PRAZO="${GROS_ABRIR_PRAZO:-1500}" bash /opt/gros-abrir/rodar.sh || cod=$?
if [ -n "${GROS_ABRIR_SAIDA:-}" ]; then
    mkdir -p "$GROS_ABRIR_SAIDA"; cp -r "$D/opt/gros-abrir/saida/." "$GROS_ABRIR_SAIDA/"
fi
[ "$cod" = 0 ] && echo "ABRIR: tudo certo" || echo "ABRIR: falhou ($cod)"
exit "$cod"
