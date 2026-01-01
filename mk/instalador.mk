# instalador sem VM: pasta EFI (GRUB e shim reinstalados numa FAT em arquivo) e sobras do Calamares (ADR 0022).
# O freio do dual-boot (tests/instalador-freio.sh) só roda em máquina descartável: ver o começo dele.
.PHONY: fumaca-instalador
fumaca-instalador: deb
	tests/instalador-chroot.sh
