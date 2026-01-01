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
#            GROS_DATA=AAAAMMDD[THHMMSSZ]  a parte do Ubuntu sai como estava nessa data (snapshot.ubuntu.com; ADR 0023)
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
ESPELHO_SEG=http://security.ubuntu.com/ubuntu
DATA="${GROS_DATA:-}"
if [ -n "$DATA" ]; then
    [[ $DATA == *T* ]] || DATA="${DATA}T000000Z"
    [[ $DATA =~ ^20[0-9]{6}T[0-9]{6}Z$ ]] || { echo "GROS_DATA=$GROS_DATA: use AAAAMMDD ou AAAAMMDDTHHMMSSZ" >&2; exit 2; }
    [ -z "${GROS_BASE:-}${GROS_ESPELHO:-}" ] || { echo "GROS_DATA não combina com GROS_BASE nem GROS_ESPELHO: a base viria de outra data" >&2; exit 2; }
fi
SEM_FORNECEDOR="${GROS_SEM_FORNECEDOR:-0}"
TRAB="${GROS_ISO_TRAB:-/srv/gros-lab/iso}/$EDICAO"
R="$TRAB/root"; I="$TRAB/iso"; CARIMBOS="$TRAB/etapas"
SUFIXO=""; [ "$SEM_FORNECEDOR" = 1 ] && SUFIXO="-sem-fornecedor"
ISO="$TRAB/gros-$EDICAO-$VERSAO$SUFIXO-amd64.iso"
MANIFESTO="${ISO%.iso}.manifest"
SQUASH="${GROS_SQUASH:--comp zstd -Xcompression-level 15}"
mkdir -p "$TRAB" "$CARIMBOS"
ETAPAS="base sistema repos gros apps vivo squashfs imagem"

if [ -n "$REFAZER" ]; then          # apaga o carimbo da etapa pedida e das seguintes
    apagar=0
    for e in $ETAPAS; do [ "$e" = "$REFAZER" ] && apagar=1; [ $apagar = 1 ] && rm -f "$CARIMBOS/$e"; done
fi

# shellcheck source=iso/funcoes.sh
. "$REPO/iso/funcoes.sh"
trap desmontar EXIT
feita() { [ -e "$CARIMBOS/$1" ]; }
# ganchos por etapa: iso/ganchos/<etapa>-NN-nome.sh, lidos com "." (veem R, REPO, EDICAO, dentro, apt_instalar...)
# rodam no fim da etapa, antes do carimbo. Gancho de fornecedor confere GROS_SEM_FORNECEDOR sozinho.
ganchos() {
    local g
    for g in "$REPO"/iso/ganchos/"$1"-*.sh; do
        [ -e "$g" ] || continue
        log "gancho $(basename "$g")"
        # shellcheck disable=SC1090
        . "$g"
    done
}
carimbar() {
    ganchos "$1"; date -Is > "$CARIMBOS/$1"
    log "etapa $1 pronta: sistema com $(du -shx "$R" | cut -f1), $(df -h --output=avail "$TRAB" | tail -1 | tr -d ' ') livres"
    [ "$ATE" = "$1" ] && { log "parando depois da etapa '$1' (--ate)"; exit 0; }
    return 0
}

# ---------------------------------------------------------------- base
if ! feita base; then
    log "base: Ubuntu $CODINOME"
    # raiz montada por um gros-mcp antigo tem arquivo com chattr +a: nem o root apaga sem tirar o atributo antes
    [ ! -d "$R/var/lib/gros/agent" ] || chattr -R -a "$R/var/lib/gros/agent" 2>/dev/null || true
    rm -rf --one-file-system "$R"; mkdir -p "$R"
    if [ -n "${GROS_BASE:-}" ] && [ -x "$GROS_BASE/usr/bin/apt-get" ]; then
        cp -a --reflink=auto "$GROS_BASE/." "$R/"
    else
        script=/usr/share/debootstrap/scripts/$CODINOME; [ -e "$script" ] || script=/usr/share/debootstrap/scripts/gutsy
        debootstrap --variant=minbase --include=ca-certificates,python3,systemd,systemd-sysv,udev,dbus "$CODINOME" "$R" "$ESPELHO" "$script"
    fi
    echo "$DATA" > "$TRAB/data-do-ubuntu"; rm -f "$TRAB/origens.tsv"
    apt_da_montagem
    montar
    dentro apt-get update -q
    dentro apt-get -y -q dist-upgrade
    carimbar base
fi
[ "$(cat "$TRAB/data-do-ubuntu" 2>/dev/null)" = "$DATA" ] \
    || { echo "a base desta árvore não é a do Ubuntu de ${DATA:-hoje} (GROS_DATA): refaça com --refazer base" >&2; exit 1; }
montar
if ! feita vivo; then
    apt_da_montagem
    # refazendo uma etapa numa árvore que já passou pela vivo: as listas do apt foram embora
    compgen -G "$R/var/lib/apt/lists/*_Packages" >/dev/null || dentro apt-get update -q
fi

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
        log "repos: fornecedores (ROS 2 $ROS, Claude, Firefox, VS Code)"
        # Quem liga os repositórios é o gancho repos-10-fornecedores.sh: instala o MESMO gros-repos do
        # sistema instalado, confere a impressão digital de cada chave e roda o apt update (ADR 0007).
        # Não há mais fonte provisória do ROS aqui: ela brigava com a do gros-repos ao refazer a etapa
        # ("Conflicting values set for option Signed-By"). Sobra de árvore antiga sai antes do gancho.
        rm -f "$R/etc/apt/sources.list.d/ros2.list" "$R/usr/share/keyrings/ros-archive-keyring.gpg"
        [ -e "$REPO/iso/ganchos/repos-10-fornecedores.sh" ] \
            || { echo "falta iso/ganchos/repos-10-fornecedores.sh (repositórios de fornecedor)" >&2; exit 1; }
    fi
    carimbar repos
fi

# ---------------------------------------------------------------- gros
if ! feita gros; then
    log "gros: instalando gros-$EDICAO"
    ls "$REPO"/dist/gros-core_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
    # .deb que o próprio GROS compila (tools/ros-deb): a mesma conferência da etapa repos, de novo aqui
    # para quem refaz só esta etapa (--refazer gros). ADR 0017.
    # shellcheck source=iso/ganchos/repos-50-pacotes-do-gros.sh
    . "$REPO/iso/ganchos/repos-50-pacotes-do-gros.sh"
    apt_instalar dpkg-dev
    rm -rf "$R/var/local/gros-repo"; mkdir -p "$R/var/local/gros-repo"
    # o repositório que uma montagem anterior deixou para o sistema instalado (gros-30): são os .deb velhos
    rm -rf "$R/etc/apt/sources.list.d/gros-local.sources" "$R/etc/apt/preferences.d/gros-local" "$R/usr/share/gros/apt-local"
    # tudo que estiver em dist/ (inclui subpastas: dist/ros/, dist/extras/...) entra no repositório local
    find "$REPO/dist" -name '*.deb' -exec cp -t "$R/var/local/gros-repo/" {} +
    dentro sh -c 'cd /var/local/gros-repo && dpkg-scanpackages -m . > Packages 2>/dev/null'
    echo "deb [trusted=yes] file:/var/local/gros-repo ./" > "$R/etc/apt/sources.list.d/gros-local.list"
    dentro apt-get update -q
    # Ao refazer a etapa, o que já está instalado e vem do repositório local (gros-*, dist/ros/, dist/extras/)
    # pode ter a MESMA versão do novo (gros-* 0.1.0) ou uma revisão nova (externo consertado, ADR 0016): sem
    # --reinstall o apt acharia que está em dia, ou não atualizaria uma dependência já satisfeita, e a ISO
    # sairia com os arquivos velhos. --reinstall instala o candidato do repositório local nos dois casos.
    # (só os que ainda existem em dist/: pacote que saiu do catálogo não pode ser reinstalado)
    ja="$(dentro dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 2>/dev/null \
        | awk 'NR == FNR { if ($1 == "Package:") repo[$2] = 1; next } $1 == "ii" && ($2 in repo) { printf " %s", $2 }' \
              "$R/var/local/gros-repo/Packages" - || true)"
    # shellcheck disable=SC2086
    [ -z "$ja" ] || apt_instalar --reinstall $ja
    apt_instalar "gros-$EDICAO"
    rm -f "$R/etc/apt/sources.list.d/gros-local.list"      # o do sistema instalado quem deixa é o gancho gros-30
    rm -rf "$R/var/local/gros-repo"
    dentro apt-get update -q
    dentro apt-get clean                    # na Full são gigabytes de .deb que os Flatpaks precisam de volta
    carimbar gros
fi

# ---------------------------------------------------------------- apps (Flatpak)
if ! feita apps; then
    if [ "$SEM_FORNECEDOR" = 1 ]; then
        log "apps: PULADA (GROS_SEM_FORNECEDOR=1) — Flatpaks ficam para 'gros apps sync' no sistema instalado"
    else
        log "apps: Flatpaks dos metapacotes"
        dentro flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
        # a Lite não tem lista nenhuma: sem o "|| true", o cat falha e o pipefail + set -e encerra
        # o script sem mensagem
        ids="$( { cat "$R"/usr/share/gros/flatpak/*.list 2>/dev/null || true; } | sort -u | tr '\n' ' ')"
        dentro flatpak config --system --set languages 'pt;en'      # sem isto vêm as traduções de todas as línguas
        # três tentativas: são gigabytes, e uma queda do Flathub não pode custar a montagem
        for vez in 1 2 3; do
            # shellcheck disable=SC2086
            if [ -z "$ids" ] || dentro_raiz flatpak install --system --noninteractive -y --or-update flathub $ids; then break; fi
            [ $vez != 3 ] || { echo "apps: os Flatpaks não instalaram (mensagem acima)" >&2; exit 1; }
        done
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
    # initramfs órfão: pós-instalação de pacote (ex.: nvidia-kernel-common) que chama update-initramfs com o
    # "uname -r" da máquina que MONTA a ISO cria /boot/initrd.img-<kernel da forja> e o estado dele
    for f in "$R"/boot/initrd.img-*; do
        [ -e "$f" ] || continue
        k="${f##*/initrd.img-}"
        if [ ! -e "$R/boot/vmlinuz-$k" ] || [ ! -d "$R/lib/modules/$k" ]; then
            log "removendo initramfs órfão do kernel $k (não é o kernel da ISO)"
            rm -f "$f" "$R/var/lib/initramfs-tools/$k"
        fi
    done
    # pacotes removidos por Conflicts (ModemManager, brltty...) deixam config para trás (estado "rc"): purga
    rc="$(dentro dpkg-query -W -f='${db:Status-Abbrev} ${Package}
' | awk '$1 == "rc" {print $2}')"
    # shellcheck disable=SC2086
    [ -z "$rc" ] || dentro dpkg --purge $rc >/dev/null
    dentro apt-get clean
    apt_do_sistema
    rm -rf "$R"/var/lib/apt/lists/* "$R"/tmp/* "$R"/var/tmp/* "$R"/root/.bash_history "$R"/var/log/*.log "$R"/var/cache/apt/*.bin
    : > "$R/etc/machine-id"; rm -f "$R/var/lib/dbus/machine-id"
    carimbar vivo
fi

# ---------------------------------------------------------------- squashfs
if ! feita squashfs; then
    log "squashfs: compactando o sistema"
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
    # tema do GRUB do gros-theme (ADR 0008): o grub.cfg da ISO usa quando existe; sem ele, menu simples
    if [ -e "$R/usr/share/grub/themes/gros/theme.txt" ]; then
        mkdir -p "$I/boot/grub/themes"
        cp -r "$R/usr/share/grub/themes/gros" "$I/boot/grub/themes/"
    fi
    rm -f "$TRAB/efi.img"; truncate -s 16M "$TRAB/efi.img"
    mformat -i "$TRAB/efi.img" -v GROS_EFI ::      # sem -F: FAT32 em 16 MB é inválido e o firmware não monta
    mmd -i "$TRAB/efi.img" ::/EFI ::/EFI/boot ::/boot ::/boot/grub
    mcopy -i "$TRAB/efi.img" "$I"/EFI/boot/*.efi ::/EFI/boot/
    printf 'search --no-floppy --set=root --file /.disk/info\nset prefix=($root)/boot/grub\nconfigfile $prefix/grub.cfg\n' > "$TRAB/grub-esp.cfg"
    mcopy -i "$TRAB/efi.img" "$TRAB/grub-esp.cfg" ::/boot/grub/grub.cfg
    mcopy -i "$TRAB/efi.img" "$TRAB/grub-esp.cfg" ::/EFI/boot/grub.cfg

    desmontar; rm -f "$R/usr/sbin/policy-rc.d"
    cp "$TRAB/filesystem.manifest" "$TRAB/filesystem.size" "$I/casper/"
    cp "$MANIFESTO" "$I/casper/gros.manifest"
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
ls -la "$ISO" "$MANIFESTO"
echo "medido em $(date +%d/%m/%Y): ISO $(numfmt --to=iec "$(stat -c %s "$ISO")") · sistema descompactado: $(numfmt --to=iec "$(cat "$I/casper/filesystem.size")") · squashfs: $(du -h "$I/casper/filesystem.squashfs" | cut -f1) · pacotes: $(wc -l < "$I/casper/filesystem.manifest")"
