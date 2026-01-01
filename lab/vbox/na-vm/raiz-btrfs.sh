#!/bin/bash
# Dentro da VM do portão da Fase 1 (caso-fase1.py --criar), como root: a imagem de nuvem do Ubuntu tem a raiz em ext4 e o
# portão desfaz uma instalação, o que pede btrfs. Cria uma partição no espaço livre do disco virtual, copia o sistema para ela
# nos subvolumes que o instalador do Kubuntu cria (@ e @home) e passa o boot, BIOS e UEFI, para lá. Falta só reiniciar.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
systemd-detect-virt --quiet --vm || { echo "só dentro de uma máquina virtual" >&2; exit 1; }
[ "$(findmnt -no FSTYPE /)" != btrfs ] || { echo "a raiz já é btrfs"; exit 0; }
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
NUM=20
disco="/dev/$(lsblk -no PKNAME "$(findmnt -no SOURCE /)" | head -1)"
case "$disco" in *[0-9]) parte="${disco}p$NUM" ;; *) parte="$disco$NUM" ;; esac

apt-get update -q
apt-get install -y -q btrfs-progs gdisk rsync
sgdisk -e -n "$NUM:0:0" -c "$NUM:kubuntu" "$disco"
partx -a -n "$NUM" "$disco" || true
udevadm settle || true
[ -b "$parte" ] || { echo "a partição $parte não apareceu" >&2; exit 1; }
mkfs.btrfs -q -f -L kubuntu "$parte"

N=/mnt/novo
mkdir -p "$N"
mount "$parte" "$N"
btrfs subvolume create "$N/@"; btrfs subvolume create "$N/@home"
umount "$N"
mount -o subvol=@ "$parte" "$N"
mkdir "$N/home"
mount -o subvol=@home "$parte" "$N/home"
rsync -aHAXx / "$N/"                    # -x: só esta partição; o /boot é outra na imagem de nuvem, e aqui passa a ser pasta
! mountpoint -q /boot || rsync -aHAXx /boot/ "$N/boot/"

uuid="$(blkid -s UUID -o value "$parte")"
{
    printf 'UUID=%s / btrfs subvol=/@,defaults 0 0\nUUID=%s /home btrfs subvol=/@home,defaults 0 0\n' "$uuid" "$uuid"
    grep -E '[[:space:]]/boot/efi[[:space:]]' /etc/fstab || true
} > "$N/etc/fstab"
rm -f "$N"/etc/default/grub.d/*         # as da nuvem fixam a partição antiga (GRUB_FORCE_PARTUUID)
printf 'GRUB_CMDLINE_LINUX="console=tty0 console=ttyS0,115200"\n' > "$N/etc/default/grub.d/95-laboratorio.cfg"

for d in dev proc sys; do mount --rbind "/$d" "$N/$d"; mount --make-rslave "$N/$d"; done
if mountpoint -q /boot/efi; then mkdir -p "$N/boot/efi"; mount --bind /boot/efi "$N/boot/efi"; fi
chroot "$N" update-initramfs -u -k all
chroot "$N" update-grub
# --no-nvram: o firmware continua entrando pelo EFI/BOOT da imagem, que lê o EFI/ubuntu/grub.cfg gravado aqui
if mountpoint -q /boot/efi; then chroot "$N" grub-install --target=x86_64-efi --efi-directory=/boot/efi --no-nvram; fi
chroot "$N" grub-install --target=i386-pc "$disco"
grep -q "rootflags=subvol=@" "$N/boot/grub/grub.cfg" || { echo "o GRUB não aponta para o subvolume @" >&2; exit 1; }
sync
echo "raiz em btrfs pronta em $parte ($uuid): reinicie"
