# ADR 0014 — Placa NVIDIA (GTX 1650), Wayland e entradas extras do GRUB

- **Data:** 22/11/2026, revisto em 22/12/2026 (ramo 620, kernel único na ISO, remoção completa, saída
  pelo nouveau) · **Estado:** proposto — testado em chroot na forja; falta VM do laboratório
  (regra 5: mexe em boot) e o hardware real (Fase 8a)
- **Plano mestre:** 3.4 (sem kernel próprio, Secure Boot), 7.1 ("baixa latência"), 7.5 (motor do
  Gazebo), 7.7 (PC A/PC B), 9.6 ("simula PC B", driver pelo `ubuntu-drivers`), spike L

- **Atualização de 22/12/2026:** o checklist da Fase 8a sai do `docs/COMO-CONTINUAR.md` e vira arquivo próprio em
  `docs/checklists/`, no pacote k10.

## Contexto
PC A: i5-10400 (UHD 630 no chip) + GTX 1650 (Turing TU117, `10de:1f82`), Secure Boot. Módulo
compilado na máquina (DKMS) só carrega com Secure Boot se o dono cadastrar uma chave MOK — o plano
(3.4) quer evitar isso.

## O que o archive do 26.04 tem (conferido na forja em 22/11/2026 e de novo em 22/12/2026)

| Ramo | `Support` | Componente | Módulos pré-compilados `linux-modules-nvidia-*-generic` |
|---|---|---|---|
| 580 | LTSB (longo prazo) | restricted | aberto e proprietário |
| 595 | PB (produção) | restricted | aberto e proprietário |
| 615 | NFB (novidades) | multiverse | em novembro, só aberto; em dezembro virou transição para o 620 |
| **620** (novo em dezembro) | **LTSB (longo prazo)** | restricted | só aberto (`nvidia-driver-620` é transição para o `-open`) |

- **`ubuntu-drivers` recomenda `nvidia-driver-620-open` + `linux-modules-nvidia-620-open-generic`**
  (620.73.04; em novembro era o 595) para a GTX 1650 (rodado num chroot com `UBUNTU_DRIVERS_SYS_DIR`
  apontando para um `/sys` falso com `pci:v000010DEd00001F82…`). Os ramos trazem `Prefer-Variant: Open`.
- Módulo aberto para Turing: a NVIDIA diz "We recommend the use of open kernel modules on all GPUs
  that support it" e "The open flavor of kernel modules supports Turing and later GPUs" (README do
  driver, capítulo *kernel_open*).
- `linux-modules-nvidia-620-open-generic` tem `Provides: nvidia-dkms-620-open` → satisfaz o driver
  **sem DKMS**. O `nvidia.ko` vem assinado por *Canonical Ltd. Kernel Module Signing* (serial
  `E9DF130F9292A9B7`). Conferido: esse certificado está embutido no kernel 7.0 da Ubuntu
  (extraído do `vmlinuz` da forja, que o lista em `.builtin_trusted_keys`) e a assinatura do
  módulo bate (`openssl cms -verify` → *Verification successful*; cópia adulterada → falha).
  Logo carrega com Secure Boot **sem MOK**. Ressalva: o certificado tem validade até 29/05/2026;
  o kernel não confere datas ao verificar módulo, e a Canonical segue assinando com ele (módulos de
  novembro/2026) — confirmar na VM com Secure Boot (abaixo).
- **Armadilha** (vista com o 595): `apt install nvidia-driver-595-open` sozinho deixa o apt escolher *qualquer*
  pacote que forneça o módulo — na simulação ele puxou `linux-modules-nvidia-595-open-aws` e o
  kernel da AWS. Por isso o `gros-hw-nvidia` pede o `-generic` explicitamente, antes do driver.
- **Tamanho:** 35 pacotes, **325 MB de download, ~1,0 GB instalado** (simulação num 26.04 mínimo
  já com kernel; na ISO, com Plasma, um pouco menos, porque dbus/xserver já estão lá).

## Decisão

1. **Driver em toda ISO (Lite e Full; sessão ao vivo e sistema instalado, que é cópia do squashfs).**
   Pacote `gros-hw-nvidia` = `linux-modules-nvidia-620-open-generic` + `nvidia-driver-620-open`
   (Recommends: `nvidia-settings`, `nvidia-prime`). Entra pelo gancho
   `iso/ganchos/gros-50-nvidia.sh`, que **derruba a ISO** se entrar DKMS ou se algum kernel ficar sem
   o `nvidia.ko` assinado pela Canonical. Sem placa NVIDIA os módulos não carregam; sobra o disco.
   **Por que o 620 e não o 595:** é o ramo de suporte longo e o que o `ubuntu-drivers` recomenda, então quem
   seguir o conselho da Ubuntu não troca o driver por baixo do GROS. O 595 seguia recebendo atualização; a
   troca não conserta defeito nenhum dele.
   Trocar de ramo = trocar os dois nomes no `control`. O `tests/hw-chroot.sh` **avisa** (sem reprovar) quando o
   `ubuntu-drivers` passa a recomendar outro: a recomendação muda sozinha no archive.
   **Um kernel só:** antes do driver, o gancho atualiza o `linux-generic` e remove os kernels mais velhos. O
   módulo assinado só acompanha o kernel mais novo do archive; retomar uma ISO com a etapa "sistema" de semanas
   antes deixava um kernel sem módulo, e a conferência (certa) derrubava a ISO.
2. **Nouveau bloqueado só quando se aplica.** O `nvidia-kernel-common-620` proíbe o nouveau sempre
   (`/usr/lib/modprobe.d/nvidia-graphics-drivers.conf`: `blacklist` + `alias nouveau off`). O
   `gros-gpu-escolher.service` roda antes do udev, compara as placas NVIDIA do `/sys` com a lista
   `Modaliases` do driver instalado (a mesma que o `ubuntu-drivers` usa, lida do dpkg) e, se a placa
   **não** é aceita (Maxwell/Pascal/Volta), grava em `/run/modprobe.d/` um arquivo com o **mesmo nome**,
   que substitui o do pacote só naquele boot (modprobe.d(5): "Once a file of a given filename is
   loaded, any file of the same name in subsequent directories is ignored") → nouveau liberado,
   nvidia barrado. Na linha do kernel: `gros.video=livre|nenhum|nvidia`. Conferido com o `modprobe`
   de verdade no chroot. O `nvidia.ko` não vai para o initramfs (o gancho `framebuffer-nvidia` do
   pacote só copia módulos DKMS) e a proibição do nouveau vai: no initramfs nenhum dos dois carrega;
   a escolha vale no carregamento do sistema de verdade.
3. **Wayland + NVIDIA no Plasma 6.6: nada a acrescentar, só conferir.** O que a KDE pede
   (community.kde.org/Plasma/Wayland/Nvidia: driver ≥ 495.44, ≥ 555 para XWayland sem tremer,
   explicit sync desde o Plasma 6.1, `nvidia_drm.modeset` = Y, biblioteca EGL da NVIDIA) e o que a
   NVIDIA pede para suspender (README, *powermanagement*: `NVreg_PreserveVideoMemoryAllocations=1`,
   `nvidia-suspend/-hibernate/-resume.service` habilitados, `NVreg_TemporaryFilePath` num sistema de
   arquivos com arquivo temporário anônimo e espaço para a VRAM) **já vem dos pacotes da Ubuntu**:
   `/etc/modprobe.d/nvidia-graphics-drivers-kms.conf` liga `modeset=1`, a preservação de memória e
   `TemporaryFilePath=/var` (btrfs, fora do tmpfs); o postinst habilita os serviços; o próprio módulo
   595 diz `modeset` e `fbdev` "1 = enable (default)" (`modinfo -p nvidia_drm`). O GROS só confere:
   `gros hw gpu` e `gros doctor` avisam se o modeset estiver desligado ou se houver DKMS com Secure Boot.
4. **Menu da ISO:** entrada nova "NVIDIA com o driver livre (nouveau)" (`gros.video=livre` +
   `module_blacklist=nvidia…`); o "modo gráfico seguro" agora também barra o nvidia
   (`nomodeset` sozinho não impede o `nvidia.ko` de carregar).
5. **GRUB do sistema instalado:** `/etc/grub.d/12_gros` → `/usr/lib/gros/hw/grub-extras`, que roda o
   próprio `10_linux` com parâmetros a mais e fica só com a primeira entrada (a padrão: mesmo kernel,
   `root=UUID`, `rootflags=subvol=@`, initrd), trocando título e id:
   - **"simula PC B"** (`gros-simula-pc-b`): `mem=8G maxcpus=4 gros.perfil=pc-b gros.video=nenhum`
     `modprobe.blacklist=` e `module_blacklist=nouveau,nova,nova_core,nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm,nvidia_peermem`;
   - **"baixa latência"** (`gros-baixa-latencia`): `preempt=full gros.perfil=baixa-latencia`. O kernel
     7.0 da Ubuntu é `PREEMPT_DYNAMIC` com só dois modos, `full (lazy)`, e sobe em *lazy* (lido em
     `/sys/kernel/debug/sched/preempt` na forja).
   - **"NVIDIA com o driver livre (nouveau)"** (`gros-driver-livre`): `gros.video=livre` +
     `module_blacklist=nvidia…`, só com o `gros-hw-nvidia` instalado (o postinst/postrm dele refaz o menu). É a
     mesma saída da ISO: o modo de recuperação usa `nomodeset`, que não impede o `nvidia.ko`.
   Os ids servem para `sudo grub-reboot gros-simula-pc-b` (um boot só). Sem o pacote, o 12_gros não gera nada.
6. **`gros hw gpu`** (`tools/gros/cli/hw.py`): placa (lspci, `/sys` de reserva), driver, estado do
   NVIDIA, Secure Boot, renderizador (`glxinfo -B` com sessão X/XWayland, senão `eglinfo -B`) e o motor
   do Gazebo: **ogre2** (OpenGL ≥ 3.3 com aceleração) → **ogre** (OpenGL < 3.3, se o plugin existe) →
   **software** (llvmpipe). Os dois plugins vêm no `gz_rendering_vendor` do ROS Lyrical (conferido na
   forja). Grava `~/.config/gros/gpu.env` — contrato com o `gros sim`/`gros bench` (com `--render auto`,
   o padrão; `--render` explícito vence): `GROS_GZ_MOTOR` escolhe o motor (entra pelo xacro do mundo lite,
   `render_engine:=`) e `GROS_GZ_SOFTWARE=1` liga `LIBGL_ALWAYS_SOFTWARE=1`. `ogre` onde só o ogre2 roda
   (nível 2 sem janela, mundo padrão que fixa ogre2) vira ogre2 por software, com aviso. `GROS_GZ_ARGS`
   é só para quem roda `gz sim` à mão. Sem o arquivo, o sim olha se algum `/dev/dri/renderD*` abre.
   O arquivo guarda em que modo de vídeo a escolha foi feita (`GROS_GPU_BOOT`: `gros.video=` e `nomodeset` da
   linha do kernel). Noutro modo o sim, o bench e o doctor a ignoram com aviso e vão no automático: rodar
   `gros hw gpu` em "simula PC B" não deixa mais o boot normal preso no software. Escolha feita com `--motor`
   (`GROS_GPU_FORCADO=1`) vale em qualquer boot.
7. **`gros doctor`:** `checagens()` percorre `CHECAGENS_EXTRAS`, onde cada módulo de `cli/` registra as
   suas no `registrar()` (o `hw.py` põe as de vídeo). Checagem quebrada vira aviso.

8. **`gros bench`** grava em `maquina.boot` o perfil, o vídeo e o `preempt=` do boot, e o `--comparar` diz quando os
   dois JSON vêm de boots diferentes (informação: comparar "baixa latência" com o normal é o uso esperado).
9. **`gros remove hw-nvidia`** faz `apt-get purge` do `gros-hw-nvidia`, do driver (pacote-fonte
   `nvidia-graphics-drivers-*`), dos módulos `linux-modules-nvidia-*`, do `nvidia-settings` e do `nvidia-prime`. O
   `apt remove gros-hw-nvidia` puro deixa o driver, e o `autoremove` deixa o `nvidia-kernel-common`: sem o
   `gros-gpu-escolher`, o nouveau ficaria proibido para sempre.
10. **Boas-vindas:** só sugere o driver se o `gros-hw-nvidia` não estiver instalado, e por `gros install hw-nvidia`.
    O `ubuntu-drivers install` pode trocar o ramo e tirar o pacote do GROS junto.

## Limites do "simula PC B" (para ler os números do `gros bench`)
- `mem=8G` limita endereço, não quantidade: sobram ~7,3–7,6 GB por causa do buraco de PCI abaixo de
  4 GB (o note B, com 8 GB, mostra ~7,7 GB).
- `maxcpus=4`: a Intel enumera primeiro uma thread de cada núcleo, então ficam 4 núcleos sem HT.
  Em máquina física nada religa as outras (a regra `40-vm-hotadd` do udev só age em Hyper-V/Xen).
- O **AVX2 continua visível** para os programas (o `clearcpuid=` só esconde do kernel): para isso
  existe a VM `b-simulado` com `-cpu IvyBridge`.
- Vídeo: no PC A o monitor precisa estar na saída **da placa-mãe**, com o vídeo integrado ligado no
  BIOS ("iGPU Multi-Monitor"/"IGFX"). Senão sobra o framebuffer do firmware desenhado por software
  (llvmpipe) — mais fraco que o HD 4000.

## Consequências
- Máquina sem NVIDIA carrega ~1 GB de driver parado no disco (`gros remove hw-nvidia` tira tudo, decisão 9).
- Se o GROS passar ao kernel HWE (`linux-generic-hwe-26.04`), o módulo vira
  `linux-modules-nvidia-620-open-generic-hwe-26.04`.
- `/etc/modprobe.d/nvidia-graphics-drivers.conf` criado à mão ganha do `/run` e desliga o escolhedor.

## Pendências
- **VM do laboratório (agente principal):** ISO com Secure Boot ligado (OVMF com as chaves da
  Microsoft): `sudo modprobe nvidia` deve dar *No such device* (assinatura aceita, não há placa), e não
  *Key was rejected by service*; menu do GRUB da VM instalada com as três entradas (a "driver livre" sobe); boot "simula PC B"
  com 4 CPUs / ~7 GB e o `gros doctor` mostrando o perfil; boot "baixa latência" com `(full) lazy`.
- **Fase 8a (PC A real):** roteiro em `docs/checklists/05-pc-a-real.md`.
