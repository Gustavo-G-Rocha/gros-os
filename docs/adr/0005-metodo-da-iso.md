# ADR 0005 — Método de build da ISO

- **Data:** 16/11/2026 · **Estado:** aceito (responde ao spike (b) da Fase 0)

- **Atualização de 22/12/2026:** em 23/11/2026 uma ISO Lite ligou em VM por UEFI, UEFI com Secure Boot e BIOS (ADR
  0006), e o Calamares rodou uma vez. Falta reiniciar no sistema instalado. O perfil de CPU Ivy Bridge do VirtualBox
  impede o boot e não é usado. A marca do GROS no boot está no ADR 0008.

## Decisão
Receita própria em `iso/construir.sh`: debootstrap → pacotes → squashfs único lido pelo `casper` →
ISO híbrida BIOS + UEFI montada com `xorriso`, usando o shim e o GRUB **assinados da Canonical**
(Secure Boot sem chave nossa). Instalador: Calamares com configuração própria em `iso/calamares/`.

Não usamos o `livecd-rootfs`/camadas do instalador novo da Canonical (mudou na 26.04 e é feito para
o Subiquity) nem remasterizamos a ISO do Kubuntu (traria snap e a marca deles).

## Evidência
ISO Lite (sem fornecedor) de 2,6 GB montada e inicializada em QEMU/OVMF em 16/11/2026: a cadeia
shim → GRUB assinado → kernel 7.0 → casper → systemd → login automático → sessão Plasma iniciada.
A área de trabalho em si não chegou a ser capturada (emulação lenta). Capturas em `docs/evidencias/`.

## Pendências
- Boot em BIOS e com `-cpu IvyBridge` (sem AVX2): ainda não executados.
- Instalação pelo Calamares (btrfs, subvolumes, bootloader no disco): ainda não executada.
- Secure Boot ligado de verdade (OVMF com chaves da Microsoft): ainda não executado.
- Plymouth/GRUB com a marca do GROS.
