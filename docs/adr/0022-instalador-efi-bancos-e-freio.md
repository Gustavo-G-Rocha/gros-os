# ADR 0022 — Instalador: pasta EFI, bancos fora da volta atrás, disco mínimo e freio do dual-boot

- **Data:** 22/12/2026, revisto em 23/12 · **Estado:** proposto; provado em chroot, em disco de arquivo e com o
  Calamares de verdade diante de um disco de ensaio. Falta a VM (regra 5): o roteiro está pronto, no fim deste texto.
- Plano mestre 3.4, 3.6, 9.7, 10.6 e 12. Completa os ADRs 0008 (nome no GRUB) e 0013 (subvolumes).

## Decisões

### 1. A pasta EFI é sempre `EFI/ubuntu`
O `grubx64.efi` assinado procura a configuração em `/EFI/ubuntu`, gravado dentro dele. O `grub-install` tira o nome da
pasta do `GRUB_DISTRIBUTOR`: com `GROS`, reinstalar o `grub-efi-amd64-signed` **criou `EFI/gros`** (reproduzido), e o
GRUB velho continuaria em uso. O `50-gros.cfg` agora diz `Ubuntu` para todos e `GROS` só para o `grub-mkconfig`, que
escreve os títulos. Os títulos do menu não mudam.

O `bootloader.conf` é nosso, com `installEFIFallback: false`. O `grub-install` do Ubuntu já deixa o shim em
`EFI/BOOT/BOOTX64.EFI`; o "fallback" do Calamares, ligado por padrão, põe o GRUB no lugar, e o GRUB sem o shim não
passa no Secure Boot. Num PC com Windows, a cópia de reserva da Microsoft é trocada pela nossa; o Windows continua
iniciando por `EFI/Microsoft`.

**O Windows no menu.** Depois do primeiro menu, o Ubuntu só procura outros sistemas se o menu anterior já tinha algum: uma busca
que falhasse uma vez, ou um Windows instalado depois, ficaria de fora para sempre. O `50-gros.cfg` liga a procura quando
há `EFI/Microsoft` na partição EFI, e só aí, porque ela monta as outras partições do PC a cada vez que o menu é refeito.

**Com Secure Boot**, o GRUB assinado recusa fonte que não esteja na própria imagem, e a imagem só traz a `unicode`
(lido no código do GRUB 2.14 e na imagem do pacote). No sistema instalado, o menu aparece com o fundo, as cores e as
molduras do GROS, mas todo o texto sai na letra de pontos do GRUB. Sem Secure Boot, sai com a fonte do tema.

### 2. Só btrfs em "Formatar o disco", "Substituir" e "Instalar ao lado"
O particionamento manual aceita outro. Nesse caso o instalador pergunta antes de gravar, dizendo que não haverá volta
atrás.

### 3. Bancos e Docker fora da raiz
`@postgresql`, `@mysql`, `@docker` e `@containerd` (onde o Docker 29 guarda as imagens), sem copy-on-write,
vazios até alguém instalar o programa. Os pacotes aceitam o diretório vazio e acertam o dono sozinhos; testados
PostgreSQL 18, MySQL 8.4 e docker.io. O preço:
- os arquivos ali ficam sem compressão e sem a conferência de integridade do btrfs;
- voltar o sistema para antes de uma atualização de versão do banco deixa dados mais novos que o programa. Antes de
  atualizar o banco de versão, faça um dump.

### 4. Disco mínimo
100 GB, recomendado 128, até alguém medir a Full instalada. O número é o `requiredStorage` do `welcome.conf`, e o gancho
`iso/ganchos/vivo-40-instalador.sh` o repete no atalho "Instalar o GROS". O Calamares conta em GiB e usa o mesmo número
para o dual-boot: com menos de 100 GiB livres, "Substituir uma partição" e "Instalar ao lado" nem aparecem.

### 5. Criptografia
O módulo `fstab` escreve o `crypttab` sem `discard`, então nem o btrfs nem o `fstrim.timer` (já habilitado) chegariam
ao SSD. O passo `gros_cripto` acrescenta a opção. O preço: quem tiver o SSD na mão vê quais blocos estão livres, não o
conteúdo.

Com criptografia o `/boot` é uma partição separada, fora dos snapshots: **o kernel não volta junto**. O `gros snapshot`
confere se o snapshot tem os módulos do kernel que está no `/boot` e recusa se não tiver (ADR 0013).

### 6. Freio do dual-boot (`gros_freio`)
O Calamares 3.3.14 não esconde "Formatar o disco" e não entrega o plano de partições aos módulos Python. Mas escreve no
registro o mapa das partições, ao montar o resumo, e a lista de tarefas, logo antes da primeira. O `gros_freio` é a
primeira tarefa e lê os dois. Ele para a instalação, sem nada gravado, se uma partição NTFS, ReFS ou BitLocker, ou a
partição EFI do mesmo disco, fosse sumir ou ser formatada. Se o plano encolhe o Windows ("Instalar ao lado"), pergunta.

- Há Windows e o registro não foi entendido (outra versão do Calamares): para também.
- Quem quer mesmo apagar o Windows apaga a partição antes, no Gerenciador de partições do KDE, que vai na ISO.
- Descartado: esconder a opção exigiria remendar e manter o pacote do Calamares.

Trocar a versão do Calamares pede rodar de novo o `tests/instalador-freio.sh` e refazer `tests/dados/calamares/`.

## Como provar

| O quê | Comando |
|---|---|
| Pasta EFI e sobras do instalador | `sudo make fumaca-instalador` |
| Subvolumes e linha do PostgreSQL que atravessa a volta | `sudo make snapshots` |
| Freio com o Calamares de verdade | `sudo GROS_MAQUINA_DESCARTAVEL=1 tests/instalador-freio.sh` (só em máquina do GitHub) |
| Dual-boot em VM, com Secure Boot: freio, instalação ao lado, GRUB reinstalado | `lab/vbox/testar-dual-boot.py ISO --ram 4096 --cpus 2` |

O roteiro de VM e o `instalador-freio.sh` não clicam em posição fixa: a altura das opções do Calamares muda com o tema, com a
fonte e com quantas ele oferece (quatro quando há um Windows). O `lab/vbox/tela_calamares.py` acha as bolinhas e a barra do
disco na foto da tela. Se a tela mudar tanto que ele não ache as quatro, o roteiro para antes de escolher.
