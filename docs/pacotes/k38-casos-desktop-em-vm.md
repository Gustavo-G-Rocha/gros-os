# k38-casos-desktop-em-vm: Roteiros de VM do desktop: Modo ROS, GROS Sim, RViz e Gazebo no Wayland, menus, discos e rede, falta de memória

- Prioridade 1 · uso da forja: nenhum · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: lab/vbox/caso-desktop.py (novo); lab/vbox/caso-janelas.py (novo); lab/vbox/caso-discos.py (novo); lab/vbox/caso-memoria.py (novo); tests/test_casos_desktop.py (novo)
- Lacunas que fecha: cli/7.4-prova-mode, ros-desempenho/7.4-modo-ros-no-plasma-real, ros-desempenho/7.2-sessao-gros-sim, ros-desempenho/7.5-janelas-no-plasma-wayland, ros-desempenho/7.7-colcon-nao-mata-sessao (roteiro), base-e-pacotes/3.3-wayland-x11, instalador-e-riscos/12-wayland, arquivos/8.3-menus-dolphin-vm, arquivos/8.3-discos-e-rede, arquivos/8.3-apfs, identidade/6.7-troca-dia-noite-em-vm, identidade/6.7-gtk-prova

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k38 -b wp/k38-casos-desktop noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, lab/vbox/vm.py, os ADRs 0006, 0008, 0010 e 0019 e o plano (docs/PLANO_MESTRE_GROS.md) 3.3, 6.6, 7.2, 7.4, 7.7 e 8.3. A auditoria leu o commit acf8915. Os roteiros rodam no Windows, em Python só com a biblioteca padrão, numa VM gros-lab-* já instalada que a sessão principal entrega; para entrar no sistema instalado, reaproveite o jeito dos roteiros do commit 690dfe4. Uma VM por vez. Discos só em ARQUIVO. Sem push; não edite STATUS.md, o plano nem vm.py (k09): entregue um parágrafo para o STATUS.
CONTRATO: `python lab/vbox/<caso>.py --vm NOME --saida PASTA` sai 0 se passou e grava PASTA/resultado.json com caso, passou, inicio, fim, vm, iso, numeros, evidencias e falha, mais as capturas. Não crie biblioteca comum com o k37: o contrato é só o JSON.

1. caso-desktop.py. Meta+R num usuário novo liga o Modo ROS (e não o Spectacle), a notificação aparece, efeitos e animação somem e voltam, energia volta; PostgreSQL ocioso pede senha e para, ocupado fica; reinício no meio volta limpo. Sessão GROS Sim escolhida no SDDM (VM de 4 GB): Konsole e RViz abrem, fechar o Konsole volta ao login com o modo desfeito. Troca dia e noite com o relógio às 12h e às 20h: cores, ícones, cursor, papel de parede e GTK mudam sem sair da sessão. Botão direito no Dolphin em .mcap, .urdf, .sdf, .pgm, .yaml, .launch.py, pasta e arquivo comum: os menus certos aparecem e cada ação roda uma vez.
2. caso-janelas.py. Matriz RViz, Gazebo e rqt contra XWayland pelo wrapper, Wayland nativo e sessão X11; pelo menu, pelo terminal, por `ros2 launch` e por `gros sim --gui`: abre, desenha, redimensiona, zoom pela roda. É o spike (a) da Fase 0: entregue a conclusão para fechar o ADR 0010.
3. caso-discos.py. Imagens em arquivo de NTFS, exFAT, FAT, HFS+, ext4, btrfs, XFS, F2FS e UDF montadas pelo udisks como o Dolphin faz, gravadas e relidas; APFS só leitura; um LUKS e um volume BitLocker de exemplo; servidores locais de SMB, NFS, SFTP, FTP e WebDAV lidos com kioclient.
4. caso-memoria.py, na a-fraco. Um programa que pede 8 GB num Konsole e, depois, a compilação de quatro pacotes do navigation2 (a mesma lista do k20), com e sem `gros sim` junto: os PIDs do plasmashell e do kwin não mudam.
Item que depende de pacote ainda não junto (k20, k23) sai 'não se aplica' com o nome do pacote, nunca verde. NÃO FAÇA: não conserte produto aqui; registre a falha com log e captura e diga de quem é.

## Prova

pytest com um vm.py falso cobrindo passou, falhou e não se aplica. No laboratório: os quatro casos rodando sozinhos numa VM instalada, com resultado.json e capturas; a matriz do Wayland preenchida.
