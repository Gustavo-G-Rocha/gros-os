# ADR 0013 — Snapshots btrfs, menu "Snapshots do GROS" e volta da raiz

- **Data:** 22/11/2026 · **Estado:** proposto — testado num disco btrfs em **arquivo** na forja
  (`sudo make snapshots`); falta instalar pela ISO e dar boot de verdade numa VM (regra 5 do CLAUDE.md:
  boot, disco e instalador só ficam prontos depois de VM do laboratório).
- Plano mestre 3.6, 5.13, 9.7 (critério 4 e dual-boot), Fase 6; achado 5 do STATUS (`grub-btrfs` fora do archive).

- **Atualização de 22/12/2026:** o Calamares já rodou uma vez numa VM. O roteiro que estraga a VM e volta pelo GRUB
  existe (`lab/vbox/testar-rollback.py`) e ainda não foi executado. O ADR 0022 acrescentou quatro subvolumes para
  bancos e Docker.

## Contexto
Com um agente que mexe no sistema, voltar atrás tem de ser barato e garantido. O plano pede btrfs com
subvolumes, snapper com par antes/depois em toda operação de apt, retenção de 10 pares + 7 diários +
4 semanais, `grub-btrfs` para iniciar em qualquer snapshot e `etckeeper` no `/etc`. O `grub-btrfs` não
existe no archive do Ubuntu 26.04.

## Decisões

### 1. Subvolumes (instalador: `iso/calamares/modules/mount.conf`)

| Subvolume | Montado em | Por quê |
|---|---|---|
| `@` | `/` | é o que o snapper fotografa e o GRUB lista |
| `@home` | `/home` | voltar o sistema não volta os arquivos do usuário |
| `@log` | `/var/log` | os logs sobrevivem à volta (dá para ver o que quebrou) |
| `@cache` | `/var/cache` | cache do apt não infla os snapshots |
| `@snapshots` | `/.snapshots` | snapshots **fora** de `@`: trocar o `@` não leva os snapshots junto |
| `@ros-bags` | `/srv/ros-bags` | bags (gravação grande e sequencial), fora dos snapshots; atalho `~/ros-bags`, dono = usuário criado |
| `@vm` | `/var/lib/libvirt/images` | pool padrão do libvirt/virt-manager (vem na Full, `gros-compat`) |

`@ros-bags` e `@vm` **sem copy-on-write**: `chattr +C` no diretório ainda vazio
(`shellprocess_gros_subvolumes.conf`, entre `mount` e `unpackfs`), e todo arquivo novo herda.
Não dá para usar `nodatacow` na montagem: no btrfs essa opção vale para o sistema de arquivos inteiro.
A ordem da lista importa (o módulo monta na ordem; `/` primeiro).

### 2. Snapper (`gros-core`: `/usr/lib/gros/primeiro-boot`)
- O `snapper create-config /` quer criar `/.snapshots` como subvolume **dentro** de `@`. Com `@snapshots`
  já montado ali, o primeiro boot desmonta, cria a configuração, apaga o subvolume aninhado (vazio) e
  monta o `@snapshots` de volta. Sempre com `--no-dbus` (no boot o D-Bus pode não estar de pé; e o
  script aguenta rodar num chroot sem systemd).
- Retenção: `NUMBER_LIMIT=4-20` (cada par antes/depois conta 2 snapshots — **medido**: 13 pares +
  limpeza → sobram os 10 mais novos), `NUMBER_LIMIT_IMPORTANT=4-10`, `TIMELINE_LIMIT_DAILY=7`,
  `TIMELINE_LIMIT_WEEKLY=4`, horário/mensal/anual 0. "Limpeza por espaço": as faixas `mín-máx` com
  `FREE_LIMIT=0.2` — acima do mínimo o snapper só apaga se o disco ficar com menos de 20% livre
  (**medido** sem cota: disco a 94% → os snapshots `number` caíram de 20 para 4; os importantes ficaram).
  **Sem cotas (qgroups)** de propósito: pesam em máquina fraca; por isso `SPACE_LIMIT` não tem efeito.
- A limpeza do snapper roda **de hora em hora** (drop-in no `snapper-cleanup.timer`; o padrão é 1×/dia),
  para os snapshots de hora em hora da linha do tempo não se acumularem no menu do GRUB.
- Snapshots do apt: o pacote `snapper` do 26.04 já traz um gancho (`80snapper`), mas com as faixas acima
  ele imprime `quota not working (qgroup not set)` duas vezes a cada `apt` (medido: a linha aparece com
  qualquer faixa `mín-máx` sem cota, qualquer que seja o `SPACE_LIMIT`; com número simples, não) e a
  descrição é só "apt". O GROS usa o seu: `/etc/apt/apt.conf.d/80gros-snapper` → `/usr/lib/gros/snapper-apt`,
  o mesmo par antes/depois, com o comando na descrição ("apt install htop"), a marca `origem=apt` (userdata;
  é por ela que o `gros changes undo apt-…` acha o par) e sem essa linha. O primeiro
  boot desliga o do pacote (`DISABLE_APT_SNAPSHOT="yes"`) e liga o do GROS (`/etc/gros/snapshots-do-apt`);
  o do GROS só age com o do pacote desligado — nunca sai par duplicado. Nunca derruba o apt.
  A troca não pode deixar a máquina sem gancho nenhum em silêncio: o `gros doctor` diz qual dos dois está ativo
  (ou avisa que nenhum está), o próprio `apt` avisa se o `snapper-apt` sumiu com o do pacote desligado, e o
  `purge` do `gros-core` religa o do pacote.
- `snapper-boot.timer` (snapshot a cada boot) é **desligado**: ocuparia as vagas dos pares do apt.
- O snapshot 1 ("GROS recém-instalado") é `important=yes`: fica entre os 10 importantes, mas não para
  sempre (guardar para sempre prenderia o espaço da instalação inteira num disco de 64 GB).
- `etckeeper`: o primeiro boot faz um commit do estado recém-instalado. `ALLOW_GROUPS` fica vazio: dar
  acesso ao snapper pelo D-Bus a um grupo deixaria apagar snapshot sem `sudo`, por baixo do portão.

### 3. `gros-grub-btrfs` (o achado 5)
- Release **4.14** do `grub-btrfs` (a mais recente, 17/09/2025), baixada pela receita
  `packages/gros-grub-btrfs/montar` para `build/cache/` e conferida por **sha256 e BLAKE2b**; o BLAKE2b
  bate com o publicado no PKGBUILD do Arch (fonte independente). Nada é compilado.
- Remendos do GROS (`patches/`): o `41_snapshots-btrfs` decodifica os acentos que o snapper grava como
  entidade XML (o menu mostrava "GROS rec&#xE9;m-instalado"), passa a ler `/etc/default/grub.d/*.cfg` como o
  `grub-mkconfig` do Ubuntu, e não gera nada se o pacote foi removido (o arquivo em `/etc` é conffile).
- Configuração: submenu **"Snapshots do GROS"**, até 40 entradas, e `@gros-antigos` fora do menu.
- `grub-btrfsd` refaz o submenu quando um snapshot nasce ou morre. Só sobe com `/.snapshots` e
  configuração do snapper (drop-in); quem o liga numa instalação nova é o primeiro boot. O `postinst`
  desmascara a unidade sempre (o `postrm` a mascara ao remover): senão, removido e reinstalado antes do
  primeiro boot, o serviço ficava mascarado e não havia como habilitá-lo.
- Snapshot é só leitura e o sistema não sobe direito assim: um gancho do initramfs põe uma camada
  gravável na RAM (overlayfs + tmpfs) quando a raiz é um subvolume só leitura — a mesma ideia do gancho
  do upstream para o Arch. Feito para **initramfs-tools** (é o que a ISO do GROS usa, porque o `casper`
  depende dele) **e dracut** (o padrão do Ubuntu 26.04).

### 4. Volta da raiz (`gros snapshot`)

| Comando | O que faz | Portão do agente |
|---|---|---|
| `gros snapshot list` | lista (dentro de um snapshot, avisa e lê os `info.xml` se o snapper recusar) | leitura |
| `gros snapshot create [descrição]` | snapshot manual | sistema |
| `gros snapshot undo <a>..<b>` | desfaz o que mudou entre a e b, sem reiniciar (`snapper undochange`) | sistema |
| `gros snapshot undo <n>` | desfaz tudo desde n (`undochange n..0`) | sistema |
| `gros snapshot boot` | refaz e mostra o menu "Snapshots do GROS" | sistema |
| `gros snapshot boot <n>` | a partir do próximo boot, o sistema é o snapshot n | **piso** |
| `gros snapshot undo` (sem número, dentro de um snapshot iniciado pelo GRUB) | torna esse snapshot o sistema | **piso** |

A volta troca o `@`: monta a raiz nova inteira ao lado (`@gros-antigos/@-<data>.nova`, cópia gravável do
snapshot) e só então renomeia o atual para `@gros-antigos/@-<data>` e a nova para `@`; se algo falha antes
disso, o `@` nem foi tocado. **Nada é apagado.** Quando dá (sistema normal), o estado de antes vira também um snapshot
importante "antes de voltar ao snapshot n" — `gros snapshot boot <esse>` desfaz a volta.
Não usamos `snapper rollback`: ele funciona trocando o subvolume **padrão**, e o Ubuntu monta a raiz
pelo **nome** (`subvol=/@` no fstab, `rootflags=subvol=@` no GRUB, `/@/boot/grub` na EFI). Trocar o
subvolume que se chama `@` funciona com tudo isso sem mexer em fstab nem no GRUB.
Confirmação: digitar SIM no terminal; `--auto` pula (é como o agente chama, depois do portão).

**Módulos do GRUB** (`/boot/grub/<plataforma>`): não voltam com o snapshot, a raiz nova leva os da raiz atual.
O núcleo do GRUB fica fora do btrfs (MBR em BIOS, partição EFI em UEFI) e é sempre o do último `grub-install`;
com os módulos de um `grub-pc` mais antigo, o GRUB de uma máquina BIOS pararia em "symbol not found" e nada
iniciaria. Alternativas descartadas: um subvolume só para `/boot/grub/i386-pc` (como o openSUSE) mudaria o
instalador, o fstab e as instalações já feitas; rodar `grub-install` na volta gravaria na MBR e pediria
adivinhar o disco certo. O `grub.cfg` volta com o snapshot, porque lista os kernels dele.

**`/boot` em partição separada** (instalação com criptografia): o kernel não volta junto. O comando confere se cada
kernel de `/boot` tem módulos (`/usr/lib/modules/<versão>`) dentro do snapshot. Se algum não tem, **recusa**, também
com `--auto`; `--mesmo-sem-modulos` passa por cima e diz qual kernel escolher no GRUB. Se nenhum tem, recusa sempre.

### 5. Portão de risco (piso fixo) — o que mudou
Passou a ser **negado**: `systemctl stop|disable|mask|kill grub-btrfsd` (como já era com o snapper).
Passou a ser **piso**: `gros snapshot boot <n>`, `gros snapshot undo` sem número, remover
`gros-grub-btrfs`, escrever em `/etc/default/grub-btrfs` e em `/usr/share/initramfs-tools`, e mexer no
que liga os snapshots do apt e a retenção (`/etc/default/snapper`, `80snapper`, `80gros-snapper`,
`/usr/lib/gros/snapper-apt`; `/etc/gros/snapshots-do-apt` já era piso por estar em `/etc/gros`).
Nada ficou mais permitido. 26 casos novos em `tests/perigosos.txt` (508/508).
Na junção dos pacotes de trabalho (23/11/2026) passou a ser piso também o gêmeo no **dracut**: `/usr/lib/dracut`
inteiro (o módulo `90gros-snapshot-overlay` e o `dracut.conf.d` de lá), `/etc/dracut.conf` e `/etc/dracut.conf.d`
(por onde entraria um `omit_dracutmodules`). `tests/test_piso_juncao.py` confere que todo arquivo que o
`gros-grub-btrfs` instala nos dois geradores de initramfs é piso.
Em 22/12/2026 passou a ser piso escrever ou apagar o `/usr/bin/grub-btrfsd` (sem ele o `41_snapshots-btrfs` sai calado
e o menu some), o `snapper` e o `snapperd`, e pôr unidade ou drop-in que os desligue (`grub-btrfsd.service.d`,
`snapper-*.timer.d`, e os que valem para todas: `service.d`, `snapper-.timer.d`). `systemctl stop 'snap*'` é negado
como o nome inteiro.

### 6. Instalador e dual-boot
O Calamares 3.3.14 do 26.04 não tem chave para esconder "Apagar disco" nem "Substituir uma partição"
(conferido nas chaves do módulo `partition`). Configurado: `initialPartitioningChoice: none` (nada vem
marcado), `alwaysShowPartitionLabels: true`, `allowManualPartitioning: true`, e o `prompt-install`
que já existia. Numa VM vazia a instalação segue normal ("Apagar disco"). O caminho seguro de
dual-boot (Windows encolhe a si mesmo; GROS no espaço livre; EFI reaproveitada sem formatar) está em
`iso/LEIA-ME.md`. Grupos do usuário: `dialout`, `plugdev`, `video`, `render`, `kvm` (+ `sudo`...).

### 7. Usuário ao vivo
O casper do 26.04 cria o usuário no initramfs chamando o `user-setup-apply`; os grupos vêm da pergunta
debconf `passwd/user-default-groups` (padrão sem `dialout`/`video`/`render`/`kvm`). O gancho
`iso/ganchos/vivo-10-grupos-usuario-ao-vivo.sh` pré-responde a pergunta no sistema da ISO.

## Limites conhecidos
- **Nada disto passou por boot de verdade.** O overlay do initramfs foi exercitado fora do initramfs
  (mesmo script, com `rootmnt`/`NEWROOT` apontando para o snapshot montado); com systemd no initrd
  (dracut) mover a raiz em `pre-pivot` pode ter efeito colateral — conferir na VM.
- Com criptografia, `/boot` é partição separada: os kernels não entram no snapshot. `gros snapshot boot <n>`
  confere e recusa (acima), mas `gros snapshot undo <n>` e `<a>..<b>` (`snapper undochange`) **não** conferem:
  desfazer uma atualização de kernel sem reiniciar apaga os módulos do kernel novo e deixa o kernel em `/boot`.
- A cópia dos módulos do GRUB foi testada no disco em arquivo com um `grub-install` de verdade
  (`--no-bootsector`); que a máquina BIOS inicia depois da volta só uma VM BIOS prova. Atualizar o `grub-pc` *dentro* de
  um snapshot iniciado pelo menu ainda separa núcleo e módulos: o núcleo vai para a MBR e os módulos, para a RAM.
- `gros snapshot undo <n>` desfaz tudo em `/`, inclusive travas em `/etc/claude-code`, `/etc/gros` e `/etc/sudoers.d`
  que o Gustavo tenha apertado depois do snapshot n. Por isso o portão o trata como piso: pelo shell, o agente não roda
  `gros snapshot undo`, com número ou com faixa (`tests/perigosos.txt`).
- O cabeçalho do submenu do grub-btrfs fica em inglês (Date/Snapshot/Type/Description): traduzir quebra
  o próprio script do upstream.
- O `copyright` do pacote é escrito pelo gancho `montar` em formato DEP-5 (upstream GPL-3.0 + arquivos
  do GROS GPL-3+); o `build-deb.sh` só gera o padrão quando o gancho não criou um (corrigido na junção).
- `@gros-antigos/` cresce a cada volta e não é limpo sozinho (o agente não pode apagar subvolume).

## Como se prova
`sudo make snapshots` (tests/btrfs-snapshots.sh): disco btrfs em arquivo com o layout lido do
`mount.conf`, Ubuntu 26.04 dentro de `@`, pacotes de verdade, primeiro boot, apt, retenção medida,
menu do GRUB, overlay, volta e volta da volta com "reboot" simulado (com módulos do GRUB de BIOS e com `/boot`
separado), usuário ao vivo, dracut.
`make teste` (tests/test_snapshots.py + suíte do portão).
