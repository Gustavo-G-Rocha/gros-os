#!/bin/bash
# Identidade visual na prática (plano 6): instala o gros-theme num Ubuntu 26.04 limpo (chroot), junto
# com Plymouth, SDDM e GRUB do archive, confere a ativação e CAPTURA as telas desenhadas de verdade:
#   Plymouth  plymouthd com o renderizador x11, num Xvfb (tela de boot e pedido de senha do disco)
#   SDDM      sddm-greeter-qt6 --test-mode, num Xvfb (escuro e claro)
#   Plasma    o componente do papel de parede e o ícone do painel (tests/identidade-plasma.py), sem sessão
#   GRUB      GRUB EFI de verdade, com o tema, dentro de um QEMU+OVMF SEM DISCO (só firmware -> GRUB)
#   Calamares o instalador de verdade, num Xvfb, com a marca e a tradução que os ganchos da ISO põem: o Resumo em
#             pt_BR e o slide. Sem o módulo de partições e sem passo nenhum que escreva (só um "sleep").
# Não é teste de boot (isso é a VM do laboratório): aqui é a peça certa, desenhada pelo programa certo.
# Confere também o que entra no initramfs (ganchos do Plymouth e do gros-theme), a cópia do tema do GRUB
# no /boot e se o GRUB assinado da Canonical tem embutidos os leitores de imagem que o tema usa.
#
# Uso (root, na forja):  tests/identidade-chroot.sh <dir-das-capturas> [chroot-base]
#   GROS_IDENTIDADE_SO="plymouth sddm calamares plasma grub"   escolhe as capturas (padrão: todas)
#   GROS_IDENTIDADE_CACHE=<dir>               guarda o chroot com os pacotes do Ubuntu já instalados
#                                             (sem gros-theme) para a próxima rodada; apague quando acabar
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
CAPT="${1:?uso: $0 <dir-das-capturas> [chroot-base]}"
BASE="${2:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_IDENTIDADE_TRAB:-/srv/gros-lab/identidade}"
SO="${GROS_IDENTIDADE_SO:-plymouth sddm calamares plasma grub}"
CACHE="${GROS_IDENTIDADE_CACHE:-}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
DEBS="$(ls "$RAIZ"/dist/gros-{theme,wallpapers}_*.deb 2>/dev/null || true)"
[ "$(wc -l <<< "$DEBS")" = 2 ] || { echo "rode 'make deb' antes" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base $BASE não existe" >&2; exit 1; }
for c in Xvfb import convert identify python3; do command -v "$c" >/dev/null || { echo "falta $c no host (xvfb, imagemagick)" >&2; exit 1; }; done
mkdir -p "$TRAB" "$CAPT"

PACOTES="plymouth plymouth-theme-spinner plymouth-label plymouth-x11 initramfs-tools
    sddm qt6-qpa-plugins qml6-module-qtquick qml6-module-qtquick-controls qml6-module-qtquick-layouts
    qml6-module-qtquick-templates qml6-module-qtqml-workerscript qml6-module-qtquick-window qt6-svg-plugins
    fonts-inter fonts-jetbrains-mono grub-common grub-efi-amd64-bin ovmf qemu-system-x86
    calamares xdotool"
[[ " $SO " != *" plasma "* ]] || PACOTES="$PACOTES plasma-workspace plasma-integration breeze-icon-theme qml6-module-org-kde-kirigami
    qml6-module-org-kde-desktop python3-pyqt6 python3-pyqt6.qtqml python3-pyqt6.qtquick libkscreenlocker6 plasma-desktop-data dbus"

T="$(mktemp -d "$TRAB/chroot.XXXXXX")"
TELA=""
for n in $(seq 90 99); do [ -e "/tmp/.X11-unix/X$n" ] || { TELA=":$n"; break; }; done
[ -n "$TELA" ] || { echo "nenhum display livre entre :90 e :99" >&2; exit 1; }
PIDS=()
desmontar() { for m in tmp/.X11-unix dev/pts dev sys proc; do mountpoint -q "$1/$m" && umount -l "$1/$m" || true; done; }
limpar() {
    for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
    pkill -f "qemu-system-x86_64.*$T" 2>/dev/null || true
    sleep 1
    desmontar "$T"
    rm -rf --one-file-system "$T"
}
trap limpar EXIT

montar() {
    mount -t proc proc "$1/proc"; mount -t sysfs sys "$1/sys"
    # privado: sem isto o devpts daqui se propaga para o /dev/pts da forja e para a raiz dos outros agentes
    mount --bind /dev "$1/dev"; mount --make-rprivate "$1/dev"
    mount -t devpts devpts "$1/dev/pts" -o newinstance,ptmxmode=0666 2>/dev/null || true
    mkdir -p "$1/tmp/.X11-unix"; mount --bind /tmp/.X11-unix "$1/tmp/.X11-unix"
    cp -L /etc/resolv.conf "$1/etc/resolv.conf"
    printf '#!/bin/sh\nexit 101\n' > "$1/usr/sbin/policy-rc.d"; chmod +x "$1/usr/sbin/policy-rc.d"
}
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }

echo ">> chroot de trabalho: $T (display $TELA)"
if [ -n "$CACHE" ] && [ -e "$CACHE/.pronto" ]; then
    echo "   pacotes do Ubuntu: do cache $CACHE"
    cp -a --reflink=auto "$CACHE/." "$T/"
    montar "$T"
else
    cp -a --reflink=auto "$BASE/." "$T/"
    montar "$T"
    echo ">> pacotes do Ubuntu que o gros-theme tematiza (+ ferramentas da captura)"
    dentro apt-get update -qq
    # shellcheck disable=SC2086
    dentro apt-get install -y -qq --no-install-recommends $PACOTES > "$T/tmp/apt-base.log" 2>&1 \
        || { tail -30 "$T/tmp/apt-base.log"; echo "FALHA: pacotes base"; exit 1; }
    if [ -n "$CACHE" ]; then
        desmontar "$T"; rm -rf "$CACHE"; mkdir -p "$CACHE"
        cp -a --reflink=auto "$T/." "$CACHE/"; touch "$CACHE/.pronto"
        montar "$T"
    fi
fi
echo "   tema de boot ANTES do gros-theme: $(dentro update-alternatives --query default.plymouth | sed -n 's/^Value: //p')"

echo ">> instalando o gros-theme e o gros-wallpapers"
# shellcheck disable=SC2086
cp $DEBS "$T/tmp/"
dentro sh -c 'apt-get install -y -qq /tmp/gros-theme_*.deb /tmp/gros-wallpapers_*.deb' > "$T/tmp/apt-tema.log" 2>&1 \
    || { cat "$T/tmp/apt-tema.log"; echo "FALHA: instalação do gros-theme e do gros-wallpapers"; exit 1; }

echo ">> ativação"
confere "Plymouth: tema padrão = gros" dentro sh -c 'update-alternatives --query default.plymouth | grep -qx "Value: /usr/share/plymouth/themes/gros/gros.plymouth"'
confere "Plymouth: módulo two-step existe" dentro test -f /usr/lib/x86_64-linux-gnu/plymouth/two-step.so
# O que vai para dentro do initramfs: o mkinitramfs DE VERDADE do chroot (todos os ganchos, na ordem e com
# o DESTDIR dele), para um "kernel" sem módulos — o chroot não tem kernel, e para a tela de boot os módulos
# não importam. Gancho que falha faz o mkinitramfs falhar. Depois o initramfs é aberto (unmkinitramfs) e
# conferido arquivo por arquivo. (A simulação antiga rodava só o gancho do Plymouth num diretório sem etc/:
# ele parava no meio e o '|| true' escondia.)
if dentro sh -c 'mkdir -p /lib/modules/0.0.0-gros-teste && rm -rf /tmp/initrd.img /tmp/ird &&
        mkinitramfs -o /tmp/initrd.img 0.0.0-gros-teste && unmkinitramfs /tmp/initrd.img /tmp/ird' > "$T/tmp/mkinitramfs.log" 2>&1; then
    ok "initramfs: mkinitramfs (com o gancho do gros-theme) terminou sem erro"
    grep -E '^(W|E):' "$T/tmp/mkinitramfs.log" | grep -v 'CONFIG_RD_ZSTD' | sed 's/^/        /' || true
else
    sed 's/^/        /' "$T/tmp/mkinitramfs.log"; falha "initramfs: mkinitramfs"
fi
IRD="$T/tmp/ird"
[ -d "$IRD/main" ] && IRD="$IRD/main"           # com microcódigo, o unmkinitramfs separa early/ e main/
confere "initramfs: leva o tema gros"           test -f "$IRD/usr/share/plymouth/themes/gros/watermark.png"
confere "initramfs: default.plymouth -> gros"   sh -c "readlink '$IRD/usr/share/plymouth/themes/default.plymouth' | grep -q gros/gros.plymouth"
confere "initramfs: o tema gros não usa nada do Ubuntu" sh -c "! grep -ril ubuntu '$IRD/usr/share/plymouth/themes/gros'"
confere "initramfs: fonte Inter (texto da tela de boot)"          sh -c "find '$IRD/usr/share/fonts' -iname 'Inter*' | grep -q ."
confere "initramfs: fonte JetBrains Mono"                         sh -c "find '$IRD/usr/share/fonts' -iname 'JetBrainsMono*' | grep -q ."
confere "initramfs: Inter na frente no fontconfig (59-gros-tema)" grep -q '<family>Inter</family>' "$IRD/etc/fonts/conf.d/59-gros-tema.conf"
confere "initramfs: cache do fontconfig refeito"                  sh -c "ls '$IRD/var/cache/fontconfig' | grep -q cache"
# Tudo do Ubuntu que ainda vai no initramfs, no initramfs INTEIRO (não só na pasta do tema): só o que está na
# lista, cada um com o motivo. Coisa nova do Ubuntu aparecendo aqui = falha (e vai para o ADR 0008).
#   ubuntu-text        tema do modo texto (sem placa de vídeo / nomodeset) — pendência do ADR 0008
#   pixmaps/ubuntu-*   o gancho do Plymouth copia para todo tema gráfico; o tema gros não desenha
#   fonts/.../ubuntu   fonte de reserva do 60-latin.conf do gancho do Plymouth (o 59-gros-tema vem antes)
echo "   o que o initramfs ainda leva do Ubuntu:"
( cd "$IRD" && find . -iname '*ubuntu*' | sed 's|^\./||' | sort ) | tee "$T/tmp/ird-ubuntu.txt" | sed 's/^/        /'
confere "initramfs: do Ubuntu, só o que está na lista" sh -c "! grep -Ev '^(usr/share/plymouth/themes/ubuntu-text(/.*)?|usr/share/pixmaps/ubuntu-logo-text-dark\.png|usr/share/fonts/truetype/ubuntu(/.*)?)$' '$T/tmp/ird-ubuntu.txt'"
confere "SDDM: tema gros escolhido"            dentro grep -qx 'Current=gros' /etc/sddm.conf.d/20-gros-tema.conf
confere "SDDM: Main.qml e metadata"            dentro test -f /usr/share/sddm/themes/gros/Main.qml -a -f /usr/share/sddm/themes/gros/metadata.desktop
confere "GRUB: cópia do tema no /boot (postinst)" dentro diff -r /usr/share/grub/themes/gros /boot/grub/themes/gros
confere "GRUB: GRUB_THEME aponta para o /boot"  dentro sh -c '. /etc/default/grub.d/60-gros-tema.cfg && test "$GRUB_THEME" = /boot/grub/themes/gros/theme.txt -a -f "$GRUB_THEME"'
confere "GRUB: fontes .pf2 no tema"             dentro sh -c 'ls /usr/share/grub/themes/gros/*.pf2 | wc -l | grep -qx 4'
confere "GRUB: imagens do tema em PNG, sem JPEG" dentro sh -c 'ls /usr/share/grub/themes/gros/*.png | wc -l | grep -qx 37 && ! ls /usr/share/grub/themes/gros/*.jp*g 2>/dev/null | grep -q .'
# O GRUB assinado da Canonical (com Secure Boot não carrega módulo do disco) tem de ter embutido cada leitor
# de imagem que o tema usa. Só baixa e abre o .deb: instalar rodaria o grub-install.
SIG="$T/tmp/sig/x/usr/lib/grub/x86_64-efi-signed"
if dentro sh -c 'rm -rf /tmp/sig && mkdir -p /tmp/sig && cd /tmp/sig &&
        apt-get download -qq -o APT::Sandbox::User=root grub-efi-amd64-signed && dpkg-deb -x grub-efi-amd64-signed_*.deb x' &&
    python3 - "$RAIZ/theme" "$T/usr/share/grub/themes/gros" "$SIG/grubx64.efi.signed" "$SIG/gcdx64.efi.signed" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import identidade
precisa = identidade.leitores_do_tema(Path(sys.argv[2])) | {"gfxmenu", "gfxterm", "font"}
assert "png" in precisa, precisa
for b in sys.argv[3:]:            # grubx64 = sistema instalado; gcdx64 = a ISO (iso/construir.sh)
    dados = Path(b).read_bytes()
    faltam = sorted(m for m in precisa if not identidade.modulo_embutido(dados, m))
    print(f"        {Path(b).name}: precisa {sorted(precisa)}; faltam {faltam}")
    assert not faltam
PY
then
    ok "GRUB assinado (grubx64 e gcdx64) tem os leitores de imagem do tema"
else
    falha "GRUB assinado (grubx64 e gcdx64) tem os leitores de imagem do tema"
fi
confere "Plasma: temas globais"                dentro test -f /usr/share/plasma/look-and-feel/org.gros.escuro/metadata.json -a -f /usr/share/plasma/look-and-feel/org.gros.claro/metadata.json
confere "Plasma: papel de parede claro/escuro" dentro test -f /usr/share/wallpapers/GROS/contents/images/3840x2160.jpg -a -f /usr/share/wallpapers/GROS/contents/images_dark/3840x2160.jpg
confere "ícone do lançador (hicolor)"          dentro test -f /usr/share/icons/hicolor/scalable/apps/gros.svg -a -f /usr/share/icons/hicolor/16x16/apps/gros.png
confere "ícone de uma cor (gros-symbolic)"     dentro test -f /usr/share/icons/hicolor/symbolic/apps/gros-symbolic.svg -a -f /usr/share/icons/hicolor/16x16/apps/gros-symbolic.svg
confere "nada das opções antigas no pacote"    dentro sh -c '! dpkg -L gros-theme | grep -q opcao-'
confere "fonte Inter acessível pelo fontconfig" dentro sh -c 'fc-match Inter | grep -qi inter'

echo ">> capturas ($SO)"
Xvfb "$TELA" -screen 0 1920x1080x24 -nolisten tcp >/dev/null 2>&1 &
PIDS+=($!)
for _ in $(seq 1 20); do [ -e "/tmp/.X11-unix/X${TELA#:}" ] && break; sleep 0.5; done
# foto <arquivo> [display]: captura quando a tela já tem desenho (não é uma cor só); desiste em ~40 s
foto() {
    local f="$CAPT/$1" tela="${2:-$TELA}" n=0
    for n in $(seq 1 20); do
        import -display "$tela" -window root "$f"
        [ "$(identify -format %k "$f")" -gt 8 ] && { echo "   capturado: $1"; return 0; }
        sleep 2
    done
    falha "captura $1 (tela continuou vazia)"
}

if [[ " $SO " == *" plymouth "* ]]; then
    # o plymouthd de verdade, desenhando numa janela X (plymouth-x11). A forja tem console serial:
    # sem "ignore-serial-consoles" o Plymouth cai no modo texto.
    dentro env DISPLAY="$TELA" plymouthd --no-daemon --debug --debug-file=/tmp/plymouth.log \
        --kernel-command-line="quiet splash plymouth.ignore-udev plymouth.ignore-serial-consoles" --mode=boot &
    PIDS+=($!)
    sleep 3
    dentro plymouth --show-splash || true
    sleep 5
    foto plymouth-boot.png
    ( dentro plymouth ask-for-password --prompt="Senha para destravar o disco" >/dev/null 2>&1 || true ) &
    PIDS+=($!)
    sleep 3
    foto plymouth-senha.png
    dentro plymouth quit || true
    sleep 2
    cp "$T/tmp/plymouth.log" "$CAPT/plymouth.log" 2>/dev/null || true
fi

# o olho do papel de parede padrão aparece inteiro na captura: ali há tanto âmbar quanto na própria imagem
olho_a_vista() {  # <captura> <escuro|claro>
    python3 - "$RAIZ" "$1" "$2" <<'PY'
import subprocess, sys
raiz, foto, modo = sys.argv[1:]
sys.path.insert(0, raiz + "/theme")
import parede


def ambar(arq):
    """Pontos âmbar em volta do olho, em centésimos do quadrado que ele ocupa."""
    w, h = map(int, subprocess.check_output(["identify", "-format", "%w %h", str(arq)], text=True).split())
    dx, y = parede.OLHO[modo]
    m = round(parede.OLHO_MEIO * h)
    caixa = f"{2 * m}x{2 * m}+{round(w - dx * h) - m}+{round(y * h) - m}"
    b = subprocess.check_output(["convert", str(arq), "-crop", caixa, "+repage", "-depth", "8", "rgb:-"])
    return 100 * sum(r - a > 90 for r, a in zip(b[::3], b[2::3])) / (4 * m * m)


quer, veio = ambar(parede.arquivo(parede.PADRAO, modo, (1920, 1080))), ambar(foto)
print(f"        âmbar no olho: {veio:.1f}% (na imagem: {quer:.1f}%)")
assert quer > 5 and abs(veio - quer) <= .1 * quer
PY
}

if [[ " $SO " == *" sddm "* ]]; then
    # o greeter de verdade em modo de teste (não loga ninguém); usuário e sessão de exemplo
    dentro sh -c 'id gustavo >/dev/null 2>&1 || useradd -m -u 1000 -c "Gustavo Rocha" -s /bin/bash gustavo'
    mkdir -p "$T/usr/share/wayland-sessions"
    printf '[Desktop Entry]\nName=Plasma (Wayland)\nExec=startplasma-wayland\nType=Application\n' > "$T/usr/share/wayland-sessions/plasma.desktop"
    # a "GROS Sim" vem antes da Plasma na ordem do SDDM; o postinst do gros-desktop semeia a Plasma como
    # sessão pré-escolhida (ADR 0010 §4): a caixa "Sessão" da captura tem de mostrar Plasma (Wayland)
    cp "$RAIZ/packages/gros-desktop/raiz/usr/share/wayland-sessions/gros-sim.desktop" "$T/usr/share/wayland-sessions/"
    [ -e "$T/usr/bin/kwin_wayland" ] || install -m 0755 /dev/null "$T/usr/bin/kwin_wayland"   # TryExec da GROS Sim
    rm -f "$T/var/lib/sddm/state.conf"
    install -m 0755 "$RAIZ/packages/gros-desktop/postinst" "$T/tmp/gros-desktop.postinst"
    dentro sh /tmp/gros-desktop.postinst configure 0.0.0 || falha "postinst do gros-desktop"
    confere "SDDM: sessão Plasma semeada no state.conf" \
        grep -qx "Session=/usr/share/wayland-sessions/plasma.desktop" "$T/var/lib/sddm/state.conf"
    for variante in escuro claro; do
        printf '[General]\nvariante=%s\n' "$variante" > "$T/usr/share/sddm/themes/gros/theme.conf.user"
        dentro env DISPLAY="$TELA" HOME=/tmp QT_QPA_PLATFORM=xcb LANG=pt_BR.UTF-8 \
            sddm-greeter-qt6 --test-mode --theme /usr/share/sddm/themes/gros > "$CAPT/sddm-$variante.log" 2>&1 &
        p=$!; PIDS+=("$p")
        sleep 4
        foto "sddm-$variante.png"
        if olho_a_vista "$CAPT/sddm-$variante.png" "$variante"; then ok "SDDM $variante: o olho aparece"; else falha "SDDM $variante: o olho aparece"; fi
        kill "$p" 2>/dev/null || true; pkill -f sddm-greeter-qt6 2>/dev/null || true
        sleep 2
    done
    # telas menores: a do note B e uma 16:10, cada uma com a sua imagem do papel de parede
    printf '[General]\nvariante=escuro\n' > "$T/usr/share/sddm/themes/gros/theme.conf.user"
    for tam in 1366x768 1280x800; do
        outra=""
        for n in $(seq 100 119); do [ -e "/tmp/.X11-unix/X$n" ] || { outra=":$n"; break; }; done
        Xvfb "$outra" -screen 0 "${tam}x24" -nolisten tcp >/dev/null 2>&1 & x=$!; PIDS+=("$x")
        sleep 2
        dentro env DISPLAY="$outra" HOME=/tmp QT_QPA_PLATFORM=xcb LANG=pt_BR.UTF-8 \
            sddm-greeter-qt6 --test-mode --theme /usr/share/sddm/themes/gros > "$CAPT/sddm-$tam.log" 2>&1 &
        p=$!; PIDS+=("$p")
        sleep 4
        foto "sddm-$tam.png" "$outra"
        if olho_a_vista "$CAPT/sddm-$tam.png" escuro; then ok "SDDM em $tam: o olho aparece"; else falha "SDDM em $tam: o olho aparece"; fi
        kill "$p" 2>/dev/null || true; pkill -f sddm-greeter-qt6 2>/dev/null || true
        sleep 1; kill "$x" 2>/dev/null || true
    done
    rm -f "$T/usr/share/sddm/themes/gros/theme.conf.user"
fi

if [[ " $SO " == *" calamares "* ]]; then
    # os ganchos da ISO, como o iso/construir.sh os lê (R, REPO, TRAB, log), nesta raiz
    rm -rf "$T/etc/calamares"; mkdir -p "$T/etc/calamares/modules" "$T/tmp/cal-trab"
    # shellcheck disable=SC2034  # R, REPO e TRAB são lidos pelos ganchos
    if ( set -e; log() { echo "   $*"; }; R="$T"; REPO="$RAIZ"; TRAB="$T/tmp/cal-trab"
         # shellcheck source=/dev/null
         . "$RAIZ/iso/ganchos/vivo-50-identidade.sh"
         # shellcheck source=/dev/null
         . "$RAIZ/iso/ganchos/vivo-55-traducao-calamares.sh" ); then ok "Calamares: ganchos da ISO"; else falha "Calamares: ganchos da ISO"; fi
    confere "Calamares: tradução pt_BR consertada" test -s "$T/usr/share/calamares/lang/calamares_pt_BR.qm"
    cp "$RAIZ/iso/calamares/modules/locale.conf" "$T/etc/calamares/modules/"
    # só telas; o único passo da "instalação" é esperar. NUNCA pôr partition/mount/unpackfs aqui.
    cat > "$T/etc/calamares/settings.conf" <<'EOF'
---
modules-search: [ local ]
instances:
- id: espera
  module: shellprocess
  config: shellprocess_espera.conf
sequence:
- show: [ locale, keyboard, summary ]
- exec: [ shellprocess@espera ]
branding: gros
prompt-install: false
dont-chroot: true
oem-setup: false
disable-cancel: false
disable-cancel-during-exec: false
EOF
    printf -- '---\ndontChroot: true\ntimeout: 300\nscript: [ "sleep 240" ]\n' > "$T/etc/calamares/modules/shellprocess_espera.conf"
    mkdir -p "$T/tmp/run-cal"; chmod 700 "$T/tmp/run-cal"
    dentro env DISPLAY="$TELA" QT_QPA_PLATFORM=xcb QT_QUICK_BACKEND=software XDG_RUNTIME_DIR=/tmp/run-cal \
        LANG=pt_BR.UTF-8 LC_ALL=pt_BR.UTF-8 calamares -D6 > "$CAPT/calamares.log" 2>&1 &
    p=$!; PIDS+=("$p")
    janela=""
    for _ in $(seq 1 30); do
        janela="$(dentro env DISPLAY="$TELA" xdotool search --onlyvisible --name 'GROS' 2>/dev/null | head -1 || true)"
        [ -n "$janela" ] && break; sleep 2
    done
    if [ -z "$janela" ]; then
        tail -30 "$CAPT/calamares.log"; falha "Calamares: a janela não abriu"
    else
        sleep 5
        # sem gerenciador de janelas: a janela vai para 0,0 e o botão Próximo/Instalar é clicado pela posição
        clicar() { dentro env DISPLAY="$TELA" xdotool mousemove "$1" "$2" click 1; sleep 4; }
        dentro env DISPLAY="$TELA" xdotool windowmove "$janela" 0 0 windowsize "$janela" 1024 720; sleep 2
        clicar 865 698; clicar 865 698
        foto calamares-resumo.png; convert "$CAPT/calamares-resumo.png" -crop 1024x720+0+0 +repage "$CAPT/calamares-resumo.png"
        clicar 865 698; sleep 6
        foto calamares-slide.png; convert "$CAPT/calamares-slide.png" -crop 1024x720+0+0 +repage "$CAPT/calamares-slide.png"
        confere "Calamares: carregou a tradução consertada" grep -q "Loaded appdata translation.*calamares_" "$CAPT/calamares.log"
        confere "Calamares: Resumo sem %1 perdido (QString::arg)" sh -c "! grep -q 'Argument missing' '$CAPT/calamares.log'"
        confere "Calamares: aplicou o stylesheet.qss da marca" sh -c "! grep -q 'does not ship stylesheet' '$CAPT/calamares.log'"
        fundo="$(sed -n '/^\[cores.escuro\]/,/^\[/s/^fundo *= *#//p' "$RAIZ/distro.conf")"
        bordas="$(for xy in 220,30 1000,30 220,570 1000,570 600,60; do
            convert "$CAPT/calamares-slide.png" -format "%[hex:p{$xy}]\n" info:; done | cut -c1-6 | sort -u | tr '\n' ' ')"
        confere "Calamares: slide com o fundo do tema até a borda (cores: $bordas)" test "$bordas" = "$fundo "
    fi
    kill "$p" 2>/dev/null || true; dentro pkill -x calamares 2>/dev/null || true
    sleep 2
fi

if [[ " $SO " == *" plasma "* ]]; then
    cp "$RAIZ/tests/identidade-plasma.py" "$RAIZ/distro.conf" "$T/tmp/"
    for modo in escuro claro; do
        if dentro timeout 180 python3 /tmp/identidade-plasma.py "$modo" /tmp/distro.conf "/tmp/icone-$modo.png" 2> "$CAPT/plasma-$modo.log"; then
            ok "Plasma $modo: papel de parede por tela e ícone do painel"
        else
            tail -20 "$CAPT/plasma-$modo.log"; falha "Plasma $modo: papel de parede por tela e ícone do painel"
        fi
    done
    if [ -s "$T/tmp/icone-escuro.png" ] && [ -s "$T/tmp/icone-claro.png" ]; then
        convert "$T/tmp/icone-escuro.png" "$T/tmp/icone-claro.png" -append "$CAPT/icone-painel.png"; echo "   capturado: icone-painel.png"
    fi
    # a tela de bloqueio de verdade, em modo de teste (não bloqueia nada), para um usuário que nunca escolheu papel
    mkdir -p "$T/tmp/bloqueio/run"; chmod 700 "$T/tmp/bloqueio/run"
    GREET="$(cd "$T" && find usr/lib usr/libexec -name kscreenlocker_greet 2>/dev/null | head -1)"
    dentro env DISPLAY="$TELA" HOME=/tmp/bloqueio XDG_RUNTIME_DIR=/tmp/bloqueio/run QT_QPA_PLATFORM=xcb QT_QUICK_BACKEND=software \
        XDG_CURRENT_DESKTOP=KDE LANG=pt_BR.UTF-8 timeout 60 dbus-run-session "/$GREET" --testing > "$CAPT/bloqueio.log" 2>&1 &
    p=$!; PIDS+=("$p")
    sleep 8
    foto bloqueio-escuro.png
    if olho_a_vista "$CAPT/bloqueio-escuro.png" escuro; then ok "Bloqueio: o papel padrão, com o olho à vista"
    else tail -20 "$CAPT/bloqueio.log"; falha "Bloqueio: o papel padrão, com o olho à vista"; fi
    pkill -f "kscreenlocker_greet --testing" 2>/dev/null || true; wait "$p" 2>/dev/null || true
fi

# --- GRUB: imagem EFI do próprio GRUB do Ubuntu com o tema em memória; QEMU sem disco nenhum
G="$T/tmp/grub"
grub_tela() {  # <grub.cfg> <arquivo.png> <teclas-antes> [<arquivo.png> <teclas-antes>]...
    local cfg="$1"; shift
    rm -rf "$G"; mkdir -p "$G/esp/EFI/BOOT"
    cp "$cfg" "$G/grub.cfg"
    dentro grub-mkstandalone -O x86_64-efi -o /tmp/grub/esp/EFI/BOOT/BOOTX64.EFI \
        --modules="part_gpt fat png gfxmenu gfxterm gfxterm_background all_video font efi_gop video_bochs" \
        --locales="" --fonts="unicode" \
        "boot/grub/grub.cfg=/tmp/grub/grub.cfg" "boot/grub/themes/gros=/boot/grub/themes/gros" \
        > "$CAPT/grub-mkstandalone.log" 2>&1 || { cat "$CAPT/grub-mkstandalone.log"; falha "grub-mkstandalone"; return 0; }
    # firmware UEFI: o OVMF.fd (código + variáveis num arquivo só) entra por -bios
    [ -e "$T/usr/share/ovmf/OVMF.fd" ] || { falha "OVMF.fd não encontrado"; return 0; }
    local log
    log="$CAPT/qemu-$(basename "$cfg" .cfg).log"
    # QEMU emulado é pesado: um por vez na forja (sim.lock), esperando até 30 min por quem estiver usando
    flock -w 1800 /srv/gros-lab/sim.lock chroot "$T" /usr/bin/env -i PATH=/usr/bin:/bin \
        qemu-system-x86_64 -machine q35 -m 512 -nodefaults -vga std -display none -no-reboot \
        -bios /usr/share/ovmf/OVMF.fd -drive "if=virtio,format=raw,readonly=on,file=fat:/tmp/grub/esp" \
        -monitor unix:/tmp/grub/monitor.sock,server,nowait > "$log" 2>&1 &
    local q=$!; PIDS+=("$q")
    if ! python3 - "$G/monitor.sock" "$@" <<'PY'
import socket, sys, time, os
sock, pares = sys.argv[1], sys.argv[2:]
for _ in range(3700):                # até ~31 min: o sim.lock pode estar com outro agente
    if os.path.exists(sock): break
    time.sleep(0.5)
else:
    sys.exit("o QEMU não abriu o monitor")
s = socket.socket(socket.AF_UNIX); s.connect(sock); s.settimeout(2)
def cmd(c):
    s.sendall((c + "\n").encode()); time.sleep(0.4)
    try: s.recv(65536)
    except OSError: pass
time.sleep(75)                       # OVMF emulado (sem KVM) até o GRUB desenhar o menu
for arq, teclas in zip(pares[0::2], pares[1::2]):
    for t in teclas.split():
        cmd(f"sendkey {t}"); time.sleep(1.5)
    time.sleep(2)
    cmd(f"screendump /tmp/grub/{arq}.ppm"); time.sleep(2)
cmd("quit")
PY
    then
        cat "$log"; falha "QEMU ($(basename "$cfg"))"; kill "$q" 2>/dev/null || true; return 0
    fi
    wait "$q" 2>/dev/null || true
    local arq
    while [ $# -gt 0 ]; do
        arq="$1"; shift 2
        if [ -s "$G/$arq.ppm" ]; then convert "$G/$arq.ppm" "$CAPT/$arq"; echo "   capturado: $arq"; else cat "$log"; falha "captura $arq"; fi
    done
}

if [[ " $SO " == *" grub "* ]]; then
    # Menu de EXEMPLO do sistema instalado. Os títulos seguem o 10_linux do grub2-common com o GRUB_DISTRIBUTOR
    # do gros-desktop ("GROS" -> "GROS GNU/Linux"; o teste compara a regra com o 10_linux de verdade).
    SO_GRUB="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import identidade
print(identidade.nome_no_menu_do_grub(identidade.distribuidor_do_grub()))' "$RAIZ/theme")"
    cat > "$T/tmp/grub-instalado.cfg" <<'EOF'
# Igual ao que o grub-mkconfig gera com o 60-gros-tema.cfg (00_header): fontes do tema, png, theme.
insmod all_video
insmod gfxterm
insmod gfxmenu
insmod png
loadfont /boot/grub/fonts/unicode.pf2
set gfxmode=1920x1080,auto
terminal_output gfxterm
for f in item item_escolhido rodape terminal; do loadfont /boot/grub/themes/gros/$f.pf2; done
set theme=/boot/grub/themes/gros/theme.txt
export theme
set timeout_style=menu
set timeout=600
menuentry "@SO@" { true }
submenu "Opções avançadas para @SO@" {
    menuentry "@SO@, com o Linux 7.0.0-12-generic" { true }
    menuentry "@SO@, com o Linux 7.0.0-12-generic (modo de recuperação)" { true }
}
submenu "Snapshots do GROS" {
    menuentry "22/11/2026 21:40 — antes de 'gros install freecad'" { true }
    menuentry "20/11/2026 09:12 — atualização semanal" { true }
    menuentry "16/11/2026 18:03 — primeiro boot" { true }
}
menuentry "Configuração do firmware (UEFI)" { fwsetup }
EOF
    sed -i "s|@SO@|$SO_GRUB|g" "$T/tmp/grub-instalado.cfg"
    grub_tela "$T/tmp/grub-instalado.cfg" grub-menu.png "" grub-snapshots.png "down down ret"
    # menu da ISO (iso/grub.cfg) com o tema em /boot/grub/themes/gros, como a receita faria (EDICAO = lite|full)
    sed -e 's/@NOME@/GROS/g' -e 's/@VERSAO@/0.1.0/g' -e 's/@EDICAO@/lite/g' -e 's/^set timeout=.*/set timeout=600/' \
        "$RAIZ/iso/grub.cfg" > "$T/tmp/grub-iso.cfg"
    grub_tela "$T/tmp/grub-iso.cfg" grub-iso.png ""
fi

echo ">> remoção"
confere "remove o gros-theme"                     dentro apt-get remove -y -qq gros-theme
confere "Plymouth volta para o tema do Ubuntu"    dentro sh -c '! update-alternatives --query default.plymouth | grep -q gros'
confere "a cópia do tema do GRUB sai do /boot"    dentro test ! -e /boot/grub/themes/gros

echo
ls -la "$CAPT"
if [ "$falhas" -eq 0 ]; then echo "IDENTIDADE: tudo certo"; else echo "IDENTIDADE: $falhas falha(s)"; exit 1; fi
