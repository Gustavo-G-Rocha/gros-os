# ISO do GROS

```bash
make deb
sudo iso/construir.sh lite        # ou: full
```

Sai em `/srv/gros-lab/iso/<edição>/gros-<edição>-<versão>-amd64.iso`, com o `.sha256` ao lado.
Precisa de root (chroot e mounts), `debootstrap`, `squashfs-tools`, `xorriso`, `mtools`
(o `forja/preparar-forja.sh` instala tudo). **Não toca em disco real**: tudo fica em `/srv/gros-lab/iso`.

## Etapas

O script continua de onde parou. `--ate ETAPA` para no meio; `--refazer ETAPA` refaz dali em diante.

| Etapa | O que faz | Tempo (2 CPUs) |
|---|---|---|
| `base` | Ubuntu 26.04 mínimo (debootstrap) | ~3 min |
| `sistema` | kernel, casper, Calamares, GRUB/shim (`iso/pacotes-live.txt`) | ~5 min |
| `repos` | repositório do ROS, com a chave conferida pela impressão digital | segundos |
| `gros` | instala `gros-lite` ou `gros-full` a partir de `dist/*.deb` | Lite ~6 min · Full bem mais |
| `apps` | Flatpaks pedidos pelos metapacotes | depende da rede |
| `vivo` | pt-BR, ABNT2, fuso, usuário ao vivo, instalador com a marca, limpeza | ~1 min |
| `squashfs` | compacta o sistema | Lite ~7 min |
| `imagem` | boot BIOS + UEFI (shim e GRUB assinados da Canonical) e o `.iso` | segundos |

## Variáveis

| Variável | Para quê |
|---|---|
| `GROS_SEM_FORNECEDOR=1` | monta sem ROS, Claude, Firefox e Flatpaks (rede restrita). Use a mesma variável no `make deb`. |
| `GROS_BASE=/caminho` | reaproveita um chroot Ubuntu 26.04 pronto em vez de rodar o debootstrap |
| `GROS_ISO_TRAB=/caminho` | onde trabalhar (padrão `/srv/gros-lab/iso`) |
| `GROS_ESPELHO=http://...` | espelho do Ubuntu |
| `GROS_SQUASH="-comp xz"` | compressão do squashfs (padrão zstd nível 15: maior, mas abre mais rápido) |

## Testar

```bash
lab/testar-iso.sh <arquivo.iso> uefi
lab/testar-iso.sh <arquivo.iso> bios --cpu IvyBridge --ram 8192
```

Tira capturas de tela a cada 2 min numa pasta ao lado da ISO. Sem KVM funciona, mas é lento (~15 min até o desktop).

## Medido em 16/11/2026 (Lite sem fornecedor)

| Item | Valor |
|---|---|
| ISO | 2,6 GB |
| squashfs | 2,4 GB (zstd-15) |
| sistema descompactado | 5,6 GB |
| pacotes | 1.834 |
| boot UEFI (shim → GRUB assinado → kernel) | funcionou em QEMU/OVMF |

## Como a ISO é feita por dentro

- **Sessão ao vivo:** `casper` lê `/casper/filesystem.squashfs` (um arquivo só; não usa as camadas do
  instalador novo da Canonical).
- **UEFI/Secure Boot:** partição EFI anexada com `bootx64.efi` (shim assinado), `mmx64.efi` e
  `grubx64.efi` (o `gcdx64.efi.signed` da Canonical), que acha a mídia pelo arquivo `/.disk/info`.
  A partição é FAT16 — FAT32 em 16 MB é inválido e o firmware cai no shell da UEFI (aconteceu na 1ª tentativa).
- **BIOS:** imagem El Torito do GRUB gerada com o `grub-mkimage` do próprio sistema-alvo.
- **Instalador:** Calamares com `iso/calamares/` (btrfs por padrão, subvolumes `@`, `@home`, `@log`,
  `@cache`, compressão `zstd:1`, usuário já em `dialout`/`video`/`kvm`).
  **A instalação em si ainda não foi executada** — é o item (a) de `docs/COMO-CONTINUAR.md`.

## Limites conhecidos

- O boot ainda mostra a marca **Ubuntu** (tema padrão do Plymouth). Fase 2.
- Os `.deb` do GROS entram por um repositório local temporário, removido no fim: o sistema instalado
  ainda não recebe atualização dos `gros-*` por `apt upgrade`. Falta o repositório APT do GROS.
- `os-release` continua `ID=ubuntu` de propósito: `rosdep` e os repositórios de fornecedor dependem disso.
