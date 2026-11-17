#!/bin/bash
# Monta a ISO do GROS (ao vivo + instalador). ADR 0005.
#
#   sudo iso/construir.sh lite|full [--ate ETAPA] [--refazer ETAPA]
#
# Etapas (cada uma deixa um carimbo; rodar de novo continua de onde parou):
#   base      Ubuntu 26.04 mínimo (debootstrap, ou cópia de $GROS_BASE)
#   sistema   kernel, casper, instalador e bootloader (iso/pacotes-live.txt)
#   repos     repositórios de fornecedor (ROS...)            [pulada com GROS_SEM_FORNECEDOR=1]
#   gros      instala gros-lite ou gros-full a partir de dist/*.deb
#   apps      Flatpaks listados pelos metapacotes            [pulada com GROS_SEM_FORNECEDOR=1]
#   vivo      idioma, teclado, usuário ao vivo, limpeza
#   squashfs  compacta o sistema (a parte demorada)
#   imagem    boot BIOS/UEFI + .iso
#
# Variáveis: GROS_ISO_TRAB (padrão /srv/gros-lab/iso), GROS_BASE (chroot base pronto),
#            GROS_ESPELHO, GROS_SEM_FORNECEDOR=1, GROS_SQUASH="-comp zstd -Xcompression-level 15"
#
# NUNCA escreve em disco real: tudo acontece dentro de $GROS_ISO_TRAB.
set -euo pipefail

EDICAO="${1:-}"; shift || true
case "$EDICAO" in lite|full) ;; *) echo "uso: $0 lite|full [--ate ETAPA] [--refazer ETAPA]" >&2; exit 2 ;; esac
ATE=""; REFAZER=""
while [ $# -gt 0 ]; do
    case "$1" in
        --ate) ATE="$2"; shift 2 ;;
        --refazer) REFAZER="$2"; shift 2 ;;
        *) echo "opção desconhecida: $1" >&2; exit 2 ;;
    esac
done
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c[sys.argv[2]][sys.argv[3]])' "$REPO/distro.conf" "$1" "$2"; }
VERSAO="$(ler distro versao)"; NOME="$(ler distro nome)"; CODINOME="$(ler distro codinome_base)"; ROS="$(ler distro ros)"
ESPELHO="${GROS_ESPELHO:-http://archive.ubuntu.com/ubuntu}"
SEM_FORNECEDOR="${GROS_SEM_FORNECEDOR:-0}"
TRAB="${GROS_ISO_TRAB:-/srv/gros-lab/iso}/$EDICAO"
R="$TRAB/root"; I="$TRAB/iso"; CARIMBOS="$TRAB/etapas"
SUFIXO=""; [ "$SEM_FORNECEDOR" = 1 ] && SUFIXO="-sem-fornecedor"
ISO="$TRAB/gros-$EDICAO-$VERSAO$SUFIXO-amd64.iso"
SQUASH="${GROS_SQUASH:--comp zstd -Xcompression-level 15}"
mkdir -p "$TRAB" "$CARIMBOS"
ETAPAS="base sistema repos gros apps vivo squashfs imagem"

if [ -n "$REFAZER" ]; then          # apaga o carimbo da etapa pedida e das seguintes
    apagar=0
    for e in $ETAPAS; do [ "$e" = "$REFAZER" ] && apagar=1; [ $apagar = 1 ] && rm -f "$CARIMBOS/$e"; done
fi

log() { printf '\n>> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
montar() {
    mountpoint -q "$R/proc" || mount -t proc proc "$R/proc"
    mountpoint -q "$R/sys"  || mount -t sysfs sys "$R/sys"
    mountpoint -q "$R/dev"  || mount --bind /dev "$R/dev"
    mountpoint -q "$R/dev/pts" || mount -t devpts devpts "$R/dev/pts" 2>/dev/null || true
    # serviços não sobem dentro do chroot
    printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod +x "$R/usr/sbin/policy-rc.d"
}
desmontar() {
    for m in dev/pts dev sys proc; do mountpoint -q "$R/$m" 2>/dev/null && umount -l "$R/$m" || true; done
}
trap desmontar EXIT
dentro() { chroot "$R" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
apt_instalar() { dentro apt-get install -y -q -o Dpkg::Options::=--force-confold -o APT::Install-Suggests=false "$@"; }
feita() { [ -e "$CARIMBOS/$1" ]; }
carimbar() { date -Is > "$CARIMBOS/$1"; [ "$ATE" = "$1" ] && { log "parando depois da etapa '$1' (--ate)"; exit 0; }; return 0; }

# ---------------------------------------------------------------- base
if ! feita base; then
    log "base: Ubuntu $CODINOME"
    rm -rf --one-file-system "$R"; mkdir -p "$R"
    if [ -n "${GROS_BASE:-}" ] && [ -x "$GROS_BASE/usr/bin/apt-get" ]; then
        cp -a --reflink=auto "$GROS_BASE/." "$R/"
    else
        script=/usr/share/debootstrap/scripts/$CODINOME; [ -e "$script" ] || script=/usr/share/debootstrap/scripts/gutsy
        debootstrap --variant=minbase --include=ca-certificates,python3,systemd,systemd-sysv,udev,dbus "$CODINOME" "$R" "$ESPELHO" "$script"
    fi
    cat > "$R/etc/apt/sources.list" <<EOF
deb $ESPELHO $CODINOME main universe restricted multiverse
deb $ESPELHO $CODINOME-updates main universe restricted multiverse
deb http://security.ubuntu.com/ubuntu $CODINOME-security main universe restricted multiverse
EOF
    montar
    dentro apt-get update -q
    dentro apt-get -y -q dist-upgrade
    carimbar base
fi
montar

# ---------------------------------------------------------------- sistema
if ! feita sistema; then
    log "sistema: kernel, casper, instalador, bootloader"
    apt_instalar systemd-sysv dbus
    # shellcheck disable=SC2046
    apt_instalar $(grep -v '^\s*#' "$REPO/iso/pacotes-live.txt" | grep -v '^\s*$')
    carimbar sistema
fi

# ---------------------------------------------------------------- repos (fornecedores)
if ! feita repos; then
    if [ "$SEM_FORNECEDOR" = 1 ]; then
        log "repos: PULADA (GROS_SEM_FORNECEDOR=1) — esta ISO sai sem ROS, Claude e Firefox"
    else
        log "repos: ROS 2 $ROS"
        # Chave do ROS: baixa do rosdistro oficial e confere a impressão digital antes de confiar.
        apt_instalar gnupg
        curl -fsSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key -o "$R/tmp/ros.key"
        fp="$(dentro gpg --show-keys --with-colons /tmp/ros.key | awk -F: '/^fpr/ {print $10; exit}')"
        [ "$fp" = "C1CF6E31E6BADE8868B172B4F42ED6FBAB17C654" ] || { echo "chave do ROS com impressão digital inesperada: $fp" >&2; exit 1; }
        dentro gpg --dearmor -o /usr/share/keyrings/ros-archive-keyring.gpg /tmp/ros.key
        echo "deb [arch=amd64 signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $CODINOME main" > "$R/etc/apt/sources.list.d/ros2.list"
        dentro apt-get update -q
        # PENDENTE (Fase 4a/5): repositórios apt da Anthropic (claude-code, claude-desktop) e da Mozilla (firefox),
        # com as chaves conferidas. Enquanto não entram, gros-agent só "sugere" o claude-code.
    fi
    carimbar repos
fi

# ---------------------------------------------------------------- gros
if ! feita gros; then
    log "gros: instalando gros-$EDICAO"
    ls "$REPO"/dist/gros-core_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
    apt_instalar dpkg-dev
    rm -rf "$R/var/local/gros-repo"; mkdir -p "$R/var/local/gros-repo"
    cp "$REPO"/dist/*.deb "$R/var/local/gros-repo/"
    dentro sh -c 'cd /var/local/gros-repo && dpkg-scanpackages -m . > Packages 2>/dev/null'
    echo "deb [trusted=yes] file:/var/local/gros-repo ./" > "$R/etc/apt/sources.list.d/gros-local.list"
    dentro apt-get update -q
    apt_instalar "gros-$EDICAO"
    rm -f "$R/etc/apt/sources.list.d/gros-local.list"      # o repositório APT público do GROS ainda não existe
    rm -rf "$R/var/local/gros-repo"
    dentro apt-get update -q
    carimbar gros
fi

# ---------------------------------------------------------------- apps (Flatpak)
if ! feita apps; then
    if [ "$SEM_FORNECEDOR" = 1 ]; then
        log "apps: PULADA (GROS_SEM_FORNECEDOR=1) — Flatpaks ficam para 'gros apps sync' no sistema instalado"
    else
        log "apps: Flatpaks dos metapacotes"
        dentro flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
        ids="$(cat "$R"/usr/share/gros/flatpak/*.list 2>/dev/null | sort -u | tr '\n' ' ')"
        # shellcheck disable=SC2086
        [ -z "$ids" ] || dentro flatpak install --system --noninteractive -y flathub $ids
    fi
    carimbar apps
fi

# ---------------------------------------------------------------- vivo
if ! feita vivo; then
    log "vivo: idioma, teclado, usuário ao vivo, limpeza"
    dentro locale-gen pt_BR.UTF-8 en_US.UTF-8 >/dev/null
    printf 'LANG=pt_BR.UTF-8\nLANGUAGE=pt_BR:pt:en\n' > "$R/etc/default/locale"
    cat > "$R/etc/default/keyboard" <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="br"
XKBVARIANT="abnt2"
XKBOPTIONS=""
BACKSPACE="guess"
EOF
    ln -sf /usr/share/zoneinfo/America/Sao_Paulo "$R/etc/localtime"; echo America/Sao_Paulo > "$R/etc/timezone"
    echo gros > "$R/etc/hostname"
    printf '127.0.0.1 localhost\n127.0.1.1 gros\n::1 localhost ip6-localhost ip6-loopback\n' > "$R/etc/hosts"
    cat > "$R/etc/casper.conf" <<'EOF'
# GROS — sessão ao vivo
export USERNAME="gros"
export USERFULLNAME="GROS ao vivo"
export HOST="gros"
export BUILD_SYSTEM="Ubuntu"
export FLAVOUR="GROS"
EOF
    # instalador com a marca GROS
    if [ -d "$REPO/iso/calamares" ]; then
        mkdir -p "$R/etc/calamares"; cp -a "$REPO/iso/calamares/." "$R/etc/calamares/"
    fi
    install -D -m 0644 "$REPO/iso/extras/gros-instalar.desktop" "$R/usr/share/applications/gros-instalar.desktop"
    # atalho do instalador na área de trabalho do usuário ao vivo
    install -D -m 0755 "$REPO/iso/extras/gros-instalar.desktop" "$R/etc/skel/Desktop/gros-instalar.desktop"
    # sessão ao vivo: sem bloqueio de tela (o usuário "gros" não tem senha). Removido pelo instalador.
    printf '[Daemon]\nAutolock=false\nLockOnResume=false\n' > "$R/etc/xdg/kscreenlockerrc"
    # NetworkManager cuida de todas as interfaces
    mkdir -p "$R/etc/netplan"
    printf 'network:\n  version: 2\n  renderer: NetworkManager\n' > "$R/etc/netplan/01-network-manager-all.yaml"; chmod 600 "$R/etc/netplan/01-network-manager-all.yaml"
    dentro systemctl enable sddm.service NetworkManager.service >/dev/null 2>&1 || true
    dentro systemctl set-default graphical.target >/dev/null 2>&1 || true
    # initrd com os ganchos do casper e a configuração acima
    dentro update-initramfs -u -k all >/dev/null
    # limpeza
    dentro apt-get -y -q autoremove --purge >/dev/null
    dentro apt-get clean
    rm -rf "$R"/var/lib/apt/lists/* "$R"/tmp/* "$R"/var/tmp/* "$R"/root/.bash_history "$R"/var/log/*.log "$R"/var/cache/apt/*.bin
    : > "$R/etc/machine-id"; rm -f "$R/var/lib/dbus/machine-id"
    carimbar vivo
fi

# ---------------------------------------------------------------- squashfs
if ! feita squashfs; then
    log "squashfs: compactando o sistema"
    # manifesto de versões (plano: toda ISO leva o seu)
    dentro dpkg-query -W --showformat='${Package} ${Version}\n' > "$TRAB/filesystem.manifest"
    desmontar; rm -f "$R/usr/sbin/policy-rc.d"
    du -sx --block-size=1 "$R" | cut -f1 > "$TRAB/filesystem.size"
    rm -f "$TRAB/filesystem.squashfs"
    # shellcheck disable=SC2086
    mksquashfs "$R" "$TRAB/filesystem.squashfs" -noappend -no-progress $SQUASH -e boot/efi >/dev/null
    carimbar squashfs
fi

# ---------------------------------------------------------------- imagem
if ! feita imagem; then
    log "imagem: boot BIOS/UEFI + iso"
    montar
    for f in /usr/lib/grub/i386-pc/boot_hybrid.img /usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed /usr/lib/shim/mmx64.efi; do
        [ -e "$R$f" ] || { echo "falta $f no sistema montado" >&2; exit 1; }
    done
    shim=""
    for c in shimx64.efi.signed.latest shimx64.efi.dualsigned shimx64.efi.signed; do   # o último é link para /etc/alternatives
        [ -f "$R/usr/lib/shim/$c" ] && { shim="$R/usr/lib/shim/$c"; break; }
    done
    [ -n "$shim" ] || { echo "falta o shim assinado" >&2; exit 1; }
    kernel="$(ls -v "$R"/boot/vmlinuz-* | tail -1)"; initrd="$(ls -v "$R"/boot/initrd.img-* | tail -1)"
    rm -rf "$I"; mkdir -p "$I/casper" "$I/boot/grub/i386-pc" "$I/boot/grub/fonts" "$I/.disk" "$I/EFI/boot"
    cp "$kernel" "$I/casper/vmlinuz"; cp "$initrd" "$I/casper/initrd"

    # BIOS: imagem El Torito do GRUB (montada com as ferramentas do próprio sistema-alvo)
    dentro grub-mkimage -O i386-pc-eltorito -d /usr/lib/grub/i386-pc -p /boot/grub -o /tmp/eltorito.img biosdisk iso9660
    mv "$R/tmp/eltorito.img" "$I/boot/grub/i386-pc/eltorito.img"
    cp "$R"/usr/lib/grub/i386-pc/*.mod "$R"/usr/lib/grub/i386-pc/*.lst "$I/boot/grub/i386-pc/"
    cp "$R/usr/lib/grub/i386-pc/boot_hybrid.img" "$TRAB/boot_hybrid.img"
    cp "$R/usr/share/grub/unicode.pf2" "$I/boot/grub/fonts/" 2>/dev/null || true

    # UEFI + Secure Boot: shim assinado -> GRUB assinado da Canonical (procura /.disk/info e lê /boot/grub/grub.cfg)
    cp "$shim" "$I/EFI/boot/bootx64.efi"
    cp "$R/usr/lib/shim/mmx64.efi" "$I/EFI/boot/mmx64.efi"
    cp "$R/usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed" "$I/EFI/boot/grubx64.efi"
    echo "$NOME $VERSAO \"$EDICAO$SUFIXO\" - amd64 ($(date +%Y%m%d))" > "$I/.disk/info"
    sed -e "s/@NOME@/$NOME/g" -e "s/@VERSAO@/$VERSAO/g" -e "s/@EDICAO@/$EDICAO/g" "$REPO/iso/grub.cfg" > "$I/boot/grub/grub.cfg"
    rm -f "$TRAB/efi.img"; truncate -s 16M "$TRAB/efi.img"
    mformat -i "$TRAB/efi.img" -v GROS_EFI ::      # sem -F: FAT32 em 16 MB é inválido e o firmware não monta
    mmd -i "$TRAB/efi.img" ::/EFI ::/EFI/boot ::/boot ::/boot/grub
    mcopy -i "$TRAB/efi.img" "$I"/EFI/boot/*.efi ::/EFI/boot/
    printf 'search --no-floppy --set=root --file /.disk/info\nset prefix=($root)/boot/grub\nconfigfile $prefix/grub.cfg\n' > "$TRAB/grub-esp.cfg"
    mcopy -i "$TRAB/efi.img" "$TRAB/grub-esp.cfg" ::/boot/grub/grub.cfg
    mcopy -i "$TRAB/efi.img" "$TRAB/grub-esp.cfg" ::/EFI/boot/grub.cfg

    desmontar; rm -f "$R/usr/sbin/policy-rc.d"
    cp "$TRAB/filesystem.manifest" "$TRAB/filesystem.size" "$I/casper/"
    ln "$TRAB/filesystem.squashfs" "$I/casper/filesystem.squashfs" 2>/dev/null || cp "$TRAB/filesystem.squashfs" "$I/casper/filesystem.squashfs"
    ( cd "$I" && find . -type f ! -name md5sum.txt ! -path './boot/grub/i386-pc/eltorito.img' -print0 | sort -z | xargs -0 md5sum > md5sum.txt )

    rm -f "$ISO"
    xorriso -as mkisofs -r -V "GROS_${EDICAO^^}" -J -joliet-long -l -iso-level 3 \
        --grub2-mbr "$TRAB/boot_hybrid.img" -partition_offset 16 --mbr-force-bootable \
        -append_partition 2 28732ac11ff8d211ba4b00a0c93ec93b "$TRAB/efi.img" -appended_part_as_gpt \
        -iso_mbr_part_type a2a0d0ebe5b9334487c068b6b72699c7 \
        -c '/boot.catalog' -b '/boot/grub/i386-pc/eltorito.img' -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
        -eltorito-alt-boot -e '--interval:appended_partition_2:::' -no-emul-boot \
        -o "$ISO" "$I" 2>"$TRAB/xorriso.log" || { tail -20 "$TRAB/xorriso.log"; exit 1; }
    ( cd "$TRAB" && sha256sum "$(basename "$ISO")" > "$(basename "$ISO").sha256" )
    carimbar imagem
fi

log "pronto: $ISO"
ls -la "$ISO"
echo "sistema descompactado: $(numfmt --to=iec "$(cat "$I/casper/filesystem.size")") · squashfs: $(du -h "$I/casper/filesystem.squashfs" | cut -f1) · pacotes: $(wc -l < "$I/casper/filesystem.manifest")"
