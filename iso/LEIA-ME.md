# ISO do GROS

```bash
make deb
sudo iso/construir.sh lite        # ou: full
```

Sai em `/srv/gros-lab/iso/<edição>/gros-<edição>-<versão>-amd64.iso`, com o `.sha256` e o `.manifest` ao lado. **Não toca
em disco real**: tudo fica em `/srv/gros-lab/iso`.

| Antes de montar | Lite | Full |
|---|---|---|
| Ferramentas (o `forja/preparar-forja.sh` instala) | root, `debootstrap`, `squashfs-tools`, `xorriso`, `mtools`, `dpkg-dev`, `librsvg2-bin`, `fonts-inter` | as mesmas |
| Nossos pacotes | `make deb` | `make deb` |
| Programas de terceiros em `dist/extras` | não precisa | `make externos` e `sudo make compilar-externos` |
| Drivers de ROS que compilamos em `dist/ros` | não precisa | `make ros-deb` (precisa do ROS instalado) ou a cópia de `/srv/gros-lab/artefatos/ros` |
| Espaço livre | 30 GB | @ESPACO@ |

Há dois atalhos. Na forja, `bash lab/vbox/forja.sh iso lite|full` já junta os artefatos e traz a ISO, o `.sha256` e o
`.manifest` para `D:/gros-lab/iso`; o `dist/extras` ele refaz com o que está em `/srv/gros-lab/artefatos/extras` (o
`compilar-externos` já deixa os dele lá; depois do `make externos`, rode `python3 tools/externos.py guardar`). Numa máquina do GitHub, `forja/iso-github.sh` (o cabeçalho traz o comando) abre espaço e
põe a árvore num btrfs comprimido.

## Etapas

O script continua de onde parou. `--ate ETAPA` para no meio; `--refazer ETAPA` refaz dali em diante. No fim de cada uma ele
diz o tamanho do sistema e o espaço livre. O que cada gancho faz e exige está em [`ganchos/LEIA-ME.md`](ganchos/LEIA-ME.md).

| Etapa | O que faz | Lite | Full |
|---|---|---|---|
| `base` | Ubuntu 26.04 mínimo (debootstrap) | 1 min | @T_base@ |
| `sistema` | kernel, casper, Calamares, GRUB/shim (`iso/pacotes-live.txt`) | 2 min | @T_sistema@ |
| `repos` | repositórios de fornecedor (ADR 0007) e o ensaio da etapa seguinte, com `apt-get -s` | segundos | segundos |
| `gros` | instala `gros-lite` ou `gros-full` a partir de `dist/**/*.deb` | 8 min | @T_gros@ |
| `apps` | Flatpaks pedidos pelos metapacotes | nada | @T_apps@ |
| `vivo` | pt-BR, ABNT2, fuso, usuário ao vivo, instalador com a marca, limpeza, busca de segredo e manifesto | 1 min | @T_vivo@ |
| `squashfs` | compacta o sistema | 17 min | não medido |
| `imagem` | boot BIOS + UEFI (shim e GRUB assinados da Canonical) e o `.iso` | 2 min | não medido |

Tempos de 22/12/2026 numa máquina do GitHub, com 2 CPUs.

## Variáveis

| Variável | Para quê |
|---|---|
| `GROS_DATA=20261222` | a parte do Ubuntu sai como estava nesse dia (`AAAAMMDD` ou `AAAAMMDDTHHMMSSZ`, em UTC), pelo snapshot.ubuntu.com. Só vale desde a etapa `base`. O sistema instalado fica com as fontes normais |
| `GROS_SEM_FORNECEDOR=1` | monta sem ROS, Claude, Firefox, VS Code e Flatpaks (rede restrita). Use a mesma variável no `make deb`. |
| `GROS_BASE=/caminho` | reaproveita um chroot Ubuntu 26.04 pronto em vez de rodar o debootstrap |
| `GROS_ISO_TRAB=/caminho` | onde trabalhar (padrão `/srv/gros-lab/iso`) |
| `GROS_ESPELHO=http://...` | espelho do Ubuntu usado durante a montagem |
| `GROS_CACHE=/caminho` | onde ficam, de uma montagem para outra, os downloads dos ganchos da etapa `apps` (padrão `/srv/gros-lab/cache`) |
| `GROS_SQUASH="-comp xz"` | compressão do squashfs (padrão zstd nível 15: maior, mas abre mais rápido) |

`GROS_DATA` não fixa os fornecedores: ROS, Mozilla, Anthropic, Microsoft e Flathub não guardam histórico. A versão que entrou
fica no manifesto.

## O que tem dentro: o manifesto

Uma linha por programa, com canal, nome, versão e origem (no Flatpak, o commit). O cabeçalho diz o commit do `gros-os` e as
datas. É o mesmo arquivo ao lado do `.iso`, em `casper/gros.manifest` e, no sistema, em `/usr/share/gros/iso.manifest`.

```bash
tools/manifesto-iso.py comparar antiga.manifest nova.manifest     # o que entrou, saiu e mudou de versão
tools/manifesto-iso.py comparar a.manifest b.manifest --canal ubuntu
```

Os das últimas ISOs medidas ficam em `docs/evidencias/iso-lite.manifest` e `docs/evidencias/iso-full.manifest`.

## Segredo e chave repetida

A etapa `vivo` apaga o que os pacotes geraram ao serem instalados (chaves do SSH, certificado local, chaves do MySQL, nome do
iSCSI, histórico do `/etc`) e para se ainda achar chave privada, token, login ou conexão salva. A
`gros-chaves-da-maquina.service` refaz as chaves no primeiro boot de cada máquina instalada (ADR 0023). Pacote novo que gere
chave própria na instalação faz a montagem parar: ensine `/usr/lib/gros/chaves-da-maquina` a apagar e a refazer.

## Testar

```bash
sudo make fumaca-iso                       # as partes da receita num Ubuntu limpo, sem montar a ISO
```

Nas máquinas do GitHub, o `lab/qemu/nuvem.py` roda as mesmas provas (`forja/LEIA-ME.md`). No Windows, com a ISO em
`D:/gros-lab/iso` (VirtualBox; relatório e fotos em `D:/gros-lab/relatorios`):

```bash
python lab/vbox/testar-iso.py ISO --firmware uefi --ram 4096 --cpus 2                  # também --secureboot e --firmware bios
python lab/vbox/instalar-iso.py ISO --nome inst --manter --ram 4096 --cpus 2           # instala pelo Calamares e confere
```

## Medido

| Item | Lite, 22/12/2026 | Full, 22/12/2026 |
|---|---|---|
| ISO | 5,0 GB | não montada até o fim |
| squashfs (zstd 15) | 4,6 GiB | não medido |
| sistema descompactado | 13,8 GB | @FULL_GB@ |
| pacotes | 3.295 | @FULL_PACOTES@ |

## Como a ISO é feita por dentro

- **Sessão ao vivo:** `casper` lê `/casper/filesystem.squashfs` (um arquivo só; não usa as camadas do
  instalador novo da Canonical).
- **UEFI/Secure Boot:** partição EFI anexada com `bootx64.efi` (shim assinado), `mmx64.efi` e
  `grubx64.efi` (o `gcdx64.efi.signed` da Canonical), que acha a mídia pelo arquivo `/.disk/info`.
  A partição é FAT16: FAT32 em 16 MB é inválido e o firmware cai no shell da UEFI (aconteceu na 1ª tentativa).
- **BIOS:** imagem El Torito do GRUB gerada com o `grub-mkimage` do próprio sistema-alvo.
- **Instalador:** Calamares com `iso/calamares/` (btrfs por padrão, compressão `zstd:1`, subvolumes
  `@`, `@home`, `@log`, `@cache`, `@snapshots` → `/.snapshots`, `@ros-bags` → `/srv/ros-bags`,
  `@vm` → `/var/lib/libvirt/images`, `@postgresql`, `@mysql`, `@docker` e `@containerd` em `/var/lib`, os seis
  últimos sem copy-on-write; usuário em
  `dialout`/`plugdev`/`video`/`render`/`kvm`). No primeiro boot, o `gros-primeiro-boot` liga o snapper,
  o menu "Snapshots do GROS" do GRUB e o etckeeper (ADR 0013). O que já foi instalado em VM está no `STATUS.md`.
- **Usuário ao vivo `gros`:** criado pelo casper no initramfs via `user-setup-apply`; os grupos vêm do
  debconf (`passwd/user-default-groups`), pré-respondido pelo gancho `vivo-10`.
- **Flatpak no chroot:** o programa entra, mas os gatilhos (tipos de arquivo, ícones) usam o bwrap, que o kernel recusa dentro
  de chroot, e o `flatpak` sai com 0 mesmo assim. Por isso a etapa `apps` usa `dentro_raiz` e confere o resultado.

## Dual-boot com o Windows (plano 9.7)

Caminho seguro, que nunca encosta na partição do Windows:

1. **No Windows**: backup; anote a chave do BitLocker se ele estiver ligado (`manage-bde -status`);
   desligue a Inicialização Rápida; em *Gerenciamento de Disco*, **"Diminuir volume"** do C: para
   abrir o espaço do GROS (~120 GB). Quem encolhe o NTFS é o próprio Windows.
2. **No instalador**: escolha **"Substituir uma partição"** e clique no bloco de **espaço livre**
   (não numa partição com nome). A opção só aparece se o espaço livre passar do disco mínimo
   (100 GB). Ou "Particionamento manual" no espaço livre, usando a partição EFI
   que já existe em `/boot/efi` **sem formatar**.
3. **No resumo**: nenhuma partição do Windows pode aparecer como apagada ou formatada. Se aparecer, volte.

O que protege de um clique errado (ADR 0022):

- nenhuma opção vem marcada, e nada é gravado antes do resumo e do "Instalar agora";
- o primeiro passo da instalação, o `gros_freio`, para tudo se uma partição NTFS ou BitLocker, ou a EFI do
  mesmo disco, fosse ser apagada ou formatada. Vale para "Formatar o disco", "Substituir" e manual;
- "Instalar ao lado" (o Calamares encolhendo o Windows) pede confirmação e não é o recomendado.

Para apagar o Windows de propósito, apague a partição dele antes no Gerenciador de partições do KDE.
Numa VM vazia aparecem só "Formatar o disco" e "Particionamento manual": ali, o primeiro é o certo.

**Provado** com o Calamares de verdade diante de um disco de ensaio (`tests/instalador-freio.sh`): os casos acima,
com as partições do Windows idênticas byte a byte no fim. **Falta** a instalação inteira ao lado do Windows numa VM
(`lab/vbox/testar-dual-boot.py`, pronto e provado só contra uma VM de mentira) e o PC de verdade.

## Limites conhecidos

- Na sessão ao vivo o repositório do GROS está em disco, mas desligado: a chave dele só nasce no primeiro boot do sistema
  instalado (ADR 0018). `gros install` ali não funciona.
- `os-release` continua `ID=ubuntu` de propósito: `rosdep` e os repositórios de fornecedor dependem disso.
- O Flatpak só baixa a biblioteca da placa NVIDIA quando vê o driver carregado, o que não acontece na montagem: num PC com
  NVIDIA, o primeiro `flatpak update` a traz.
