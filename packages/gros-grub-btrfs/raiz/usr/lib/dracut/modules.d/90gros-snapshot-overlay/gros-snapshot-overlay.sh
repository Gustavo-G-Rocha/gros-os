#!/bin/sh
# GROS (gros-grub-btrfs) — gancho pre-pivot do dracut (é lido com ".", então nada de "exit").
# Se a raiz em $NEWROOT for um snapshot btrfs só leitura (menu "Snapshots do GROS"), põe por cima
# uma camada gravável na RAM (overlayfs + tmpfs). Nada é gravado no snapshot; tudo some ao desligar.
# Para tornar o snapshot o sistema de verdade: gros snapshot undo (plano mestre 5.13; ADR 0013).

gros_snapshot_overlay() {
    command -v btrfs >/dev/null 2>&1 || return 0
    [ -n "${NEWROOT:-}" ] || return 0
    [ "$(btrfs property get -ts "$NEWROOT" ro 2>/dev/null)" = "ro=true" ] || return 0
    gso_base="${GROS_OVERLAY_BASE:-/run/gros-snapshot}"
    mkdir -p "$gso_base/baixo" "$gso_base/ram" || return 0
    mount -t tmpfs -o mode=0755,size=50% gros-snapshot "$gso_base/ram" || return 0
    mkdir -p "$gso_base/ram/upper" "$gso_base/ram/work"
    if ! mount --move "$NEWROOT" "$gso_base/baixo"; then
        umount "$gso_base/ram"
        return 0
    fi
    if ! mount -t overlay -o "lowerdir=$gso_base/baixo,upperdir=$gso_base/ram/upper,workdir=$gso_base/ram/work" \
            gros-snapshot "$NEWROOT"; then
        mount --move "$gso_base/baixo" "$NEWROOT"
        umount "$gso_base/ram"
        echo "gros-snapshot-overlay: overlayfs falhou; o snapshot sobe só leitura" >&2
        return 0
    fi
    echo "gros-snapshot-overlay: snapshot só leitura com camada temporária na RAM (nada do que mudar fica salvo)" >&2
}

gros_snapshot_overlay
unset -f gros_snapshot_overlay
unset gso_base
