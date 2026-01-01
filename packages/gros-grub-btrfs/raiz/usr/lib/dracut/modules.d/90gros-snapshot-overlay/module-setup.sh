#!/bin/bash
# GROS (gros-grub-btrfs): versão dracut do gancho que inicia um snapshot só leitura com uma camada
# gravável na RAM. Mesma lógica de /usr/share/initramfs-tools/scripts/local-bottom/gros-snapshot-overlay
# (o Ubuntu 26.04 usa dracut por padrão; a ISO do GROS usa initramfs-tools por causa do casper).

check() {
    require_binaries btrfs || return 1
    # em modo hostonly, só quando há btrfs nesta máquina
    if [[ $hostonly ]] && [[ " ${host_fs_types[*]} " != *" btrfs "* ]]; then
        return 255
    fi
    return 0
}

depends() {
    echo btrfs
    return 0
}

installkernel() {
    hostonly='' instmods overlay
}

install() {
    inst_multiple btrfs mkdir mount umount
    inst_hook pre-pivot 50 "$moddir/gros-snapshot-overlay.sh"
}
