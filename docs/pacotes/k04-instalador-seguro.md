# k04-instalador-seguro: Instalador: pasta EFI certa, só btrfs, bancos fora do rollback, disco mínimo por edição e freio do dual-boot

- Prioridade 1 · uso da forja: pesado · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: iso/calamares/modules/ (bootloader.conf novo, partition, mount, shellprocess_*, gros_freio novo); iso/calamares/settings.conf; iso/ganchos/vivo-40-instalador.sh (novo); packages/gros-desktop/raiz/etc/default/grub.d/50-gros.cfg; lab/vbox/disco-windows.py (novo); tests/test_instalador.py (novo); tests/test_snapshots.py e tests/btrfs-snapshots.sh; docs/adr/0022-instalador-efi-bancos-e-freio.md (novo)
- Lacunas que fecha: base-e-pacotes/3.4-secure-boot-instalado, base-e-pacotes/3.6-btrfs-obrigatorio, ros-desempenho/7.1-fstrim, laboratorio-e-testes/9.7-dual-boot-em-vm (disco de teste e script), instalador-e-riscos/10-6-reiniciar-no-instalado (sobras da sessão ao vivo), instalador-e-riscos/10-6-pasta-efi, instalador-e-riscos/10-6-criptografia, instalador-e-riscos/10-6-tamanhos-e-disco-minimo, instalador-e-riscos/12-bancos-sem-cow, documentacao/9.7-dual-boot-sem-prova

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k04 -b wp/k04-instalador-seguro noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, iso/LEIA-ME.md, os ADRs 0005, 0008 e 0013 e o plano (docs/PLANO_MESTRE_GROS.md) 3.4, 3.6, 3.7, 9.7 e 12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k04 make teste`; chroot e loop na fila de vagas). Só discos em ARQUIVO, nunca reais. Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0022.
PRÉ-REQUISITO: fx-identidade e fx-snapshots juntos.

1. PASTA EFI (o risco maior). O GRUB assinado da Canonical lê EFI/ubuntu, mas packages/gros-desktop/raiz/etc/default/grub.d/50-gros.cfg define GRUB_DISTRIBUTOR=GROS e não há bootloader.conf nosso: uma atualização do grub-efi-amd64-signed pode gravar em EFI/gros e deixar o GRUB velho em uso. Crie iso/calamares/modules/bootloader.conf (efiBootloaderId ubuntu e cópia de reserva em EFI/BOOT) e decida: ou o GRUB_DISTRIBUTOR volta a um nome que o grub-multi-install trata como ubuntu e GROS fica só nos títulos, ou há teste que garante EFI/ubuntu. Dá para provar sem VM: chroot com uma FAT em arquivo montada em /boot/efi, reinstalar grub-efi-amd64-signed e shim-signed, grub-install sem NVRAM, listar EFI/. Os títulos 'Snapshots do GROS' e as entradas do gros-hw não mudam.
2. SÓ BTRFS em 'Apagar disco' (availableFileSystemTypes). O manual aceita outro, com aviso de que não haverá volta atrás.
3. BANCOS E DOCKER. /var/lib/postgresql, /var/lib/mysql e /var/lib/docker ficam em @: voltar um snapshot volta os dados. Dê subvolumes próprios sem copy-on-write (mount.conf e shellprocess_gros_subvolumes.conf), com dono e permissão que os pacotes aceitem, também na Lite. Atualize os testes que contam 7 subvolumes e a lista ignorada do grub-btrfs. A frase do `gros snapshot` que diz o que não muda é do k18: passe o texto a ele.
4. DISCO MÍNIMO por edição: gancho iso/ganchos/vivo-40-instalador.sh ajusta requiredStorage na cópia que vai na ISO (Lite 40 GB; Full 100 GB até o k05 medir). O texto cita o recomendado: 64 e 128 GB.
5. SOBRAS. Nada apaga /etc/calamares do instalado. Compare a árvore instalada com a lista do que é só do vivo e limpe em shellprocess_gros_final.conf.
6. CRIPTOGRAFIA. Confira se o descarte de SSD atravessa a camada cifrada (crypttab) e se o fstrim.timer sai habilitado; escreva no resumo do instalador ou no ADR que o kernel não volta quando /boot é separado.
7. FREIO DO DUAL-BOOT. O Calamares do 26.04 não esconde 'Apagar disco'. Faça o módulo Python gros_freio como primeiro passo do exec: aborta com mensagem clara se uma partição NTFS ou BitLocker existente for sumir ou ser formatada. Se o Calamares não expuser o plano de partições, registre no ADR e ponha o aviso no lugar mais visível.
8. ENSAIO. lab/vbox/disco-windows.py cria em arquivo um GPT como o do PC A (EFI com EFI/Microsoft, reservada, NTFS com arquivos conhecidos, recuperação, 120 GB livres), converte para VDI, guarda o sha256 de cada partição e compara depois da instalação.
Corrija o comentário velho de iso/calamares/settings.conf (diz que a instalação nunca rodou) e a seção Dual-boot de iso/LEIA-ME.md; o resto desse arquivo é do k05. NÃO mexa em iso/construir.sh (k05) nem em testar-iso.py (sessão principal).

## Prova

Sem VM: pytest dos .conf; reinstalar GRUB e shim no chroot só escreve em EFI/ubuntu e EFI/BOOT; `sudo make snapshots` verde com uma linha do PostgreSQL preservada na volta. Na VM (regra 5): Secure Boot, instalar, reinstalar o GRUB e reiniciar de novo; dual-boot com sha256 das partições do Windows iguais; apagar disco com NTFS é barrado.
