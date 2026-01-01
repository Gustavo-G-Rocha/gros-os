# Pacotes de trabalho: o que falta entre o plano e o repositório

Em 22/12/2026, 13 auditores compararam cada seção do plano mestre com o commit `acf8915`, outros 13 conferiram cada
lacuna e sobraram 536 reais. Elas viraram os 43 pacotes desta pasta: cada arquivo é a ordem de serviço completa de um
agente (contexto, o que fazer, o que não tocar, prova). O estado de cada um está no `STATUS.md`; quando um pacote entra
no ramo integrado, o arquivo dele sai daqui.

| Pacote | O que é | Prioridade | Depende de | Forja |
|---|---|---|---|---|
| k01 | [Piso fixo: fechar os furos medidos no classificador de risco (portões 4b e 4g, critério 5)](k01-piso-restante.md) | 1 | — | leve |
| k02 | [Portão em toda ferramenta, liberação por id, nível pelo terminal e hooks que faltam (portões 4b e 4g)](k02-portao-e-liberacao.md) | 1 | — | leve |
| k03 | [Travas provadas pelo Claude Code de verdade, sem login (API falsa), e versão retida até passar (spikes B, I e J)](k03-contrato-claude-code.md) | 1 | — | pesado |
| k04 | [Instalador: pasta EFI certa, só btrfs, bancos fora do rollback, disco mínimo por edição e freio do dual-boot](k04-instalador-seguro.md) | 1 | — | pesado |
| k05 | [ISO Full montada até o fim, com manifesto por canal e sem segredo dentro (critério 2)](k05-iso-full.md) | 1 | — | pesado |
| k06 | [gros install que funciona na Lite sem o APT público, com Flatpaks, pipx e externos num comando](k06-instalar-sem-apt.md) | 1 | — | pesado |
| k07 | [Instalado não é rodando: tabela única de serviços, gros svc e atualização de segurança só ociosa (critério 8)](k07-servicos-e-atualizacao.md) | 1 | — | leve |
| k08 | [Números do laboratório: RAM ociosa, boot, navegação, bench, RMW e a linha de base do Kubuntu (critérios 7 e 8)](k08-medir-em-vm.md) | 1 | — | leve |
| k11 | [As 10 tarefas-roteiro com conferidor e a prova de injeção de prompt (portão 4c, critério 9)](k11-tarefas-e-injecao.md) | 1 | — | leve |
| k12 | [Rotinas que não perdem a noite, não atrapalham, não gastam e só leem quando chamam a IA (portão 4e)](k12-rotinas-sozinhas.md) | 1 | — | leve |
| k13 | [gros-mcp: a base que as ferramentas novas usam (tarefa longa, confirmação, imagem) e histórico único (portão 4c)](k13-mcp-base.md) | 1 | — | leve |
| k14 | [Prova que vale para 'abre com o programa certo': janela com o nome do arquivo, por grupo e por edição (critério 6)](k14-corpus-conferidor.md) | 1 | — | leve |
| k15 | [Fumaça de cada linguagem, banco e sketch, e núcleos AVR, ESP32 e Heltec prontos (portão da Fase 5)](k15-toolchains-e-placas.md) | 1 | — | pesado |
| k16 | [Tema GROS nos aplicativos (VS Code, RViz, Gazebo, Firefox, Kate, Konsole) e consertos que mudariam a galeria (Fase 2)](k16-temas-dos-aplicativos.md) | 1 | — | leve |
| k17 | [Remote Control como serviço de usuário, desligado por padrão, com gros agent remote (portão 4d, spike A)](k17-remote-control.md) | 1 | — | leve |
| k18 | [Volta atrás que cobre o que o agente faz: nível 1 com senha e snapshot, par antes/depois e @home (portões 4a e 4g)](k18-snapshots-do-agente-e-home.md) | 1 | k02, k04, k13 | pesado |
| k19 | [gros-mcp de ROS: diagnóstico, TF, perfil lite no robô do usuário, simulação, build, parâmetros e gravação](k19-mcp-ros.md) | 2 | k13 | pesado |
| k20 | [Compilar ROS sem derrubar a máquina: wrapper do colcon, workspace pronto e gros ros on que vale no terminal (critério 8)](k20-colcon-e-workspace.md) | 1 | — | pesado |
| k21 | [Perfis Dev, Operador e Rotina: sandbox no projeto, gros claude e gros ask com pedido (portões 4a e 4g)](k21-perfis-do-claude.md) | 1 | k02 | leve |
| k22 | [instalar.sh: um comando converte um Kubuntu 26.04 limpo em GROS (portão da Fase 1)](k22-instalar-sh.md) | 1 | — | pesado |
| k23 | [Faltou RAM e a sessão sobrevive; Discover, KRunner, splash, Meta+T e chave SSH com confirmação](k23-memoria-e-sessao.md) | 1 | — | leve |
| k24 | [Quadro dos portões, dos spikes e do PIR, lista única de decisões do Gustavo e guias em dia (critério 1)](k24-quadro-e-decisoes.md) | 1 | — | leve |
| k26 | [gros-mcp de sistema: atualizar, desfazer, configurar /etc, ver mudanças e modo, com as skills em dia (portão 4c)](k26-mcp-sistema.md) | 1 | k13 | leve |
| k27 | [Os tipos de arquivo da tabela 8.3 que ainda não abrem, com tabela-verdade e exceções escritas (critério 6)](k27-tipos-que-faltam.md) | 1 | — | pesado |
| k28 | [Ambiente Python de dados em /opt/gros/pydata com kernel do Jupyter, e qcc e metRology para o R](k28-pydata-e-r.md) | 2 | — | pesado |
| k29 | [Galeria automática das cerca de 20 telas em VM, nos dois temas, com comparador (portão da Fase 2)](k29-galeria-em-vm.md) | 1 | — | leve |
| k30 | [Widget GROS na bandeja, widget do agente sem custo parado, KRunner 'claude:' e Meta+C suspenso](k30-widgets-krunner-meta-c.md) | 2 | — | leve |
| k31 | [gros backup: cópia do /home para disco externo ou nuvem, que o passo 7 do assistente já promete](k31-gros-backup.md) | 1 | — | leve |
| k32 | [gros-mcp de hardware: ler serial, nome fixo por udev, gravar firmware, motor do Gazebo sozinho e tabela única de USB](k32-mcp-hardware.md) | 2 | k13 | leve |
| k33 | [gros-mcp de desktop: ver a tela, janelas, chaves do KDE, programa padrão e monitores (spike F)](k33-mcp-desktop.md) | 2 | k13 | leve |
| k34 | [A própria distro no GROS: de um ajuste local a uma branch testada e um PR esperando o seu OK (portão 4f)](k34-distro-dentro-do-gros.md) | 1 | k13 | pesado |
| k35 | [Lista do que não roda sem AVX2 na Lite e na Full, medida e com decisão (spike K, portão da Fase 0)](k35-quem-exige-avx2.md) | 1 | — | leve |
| k36 | [Intermediário do sudo pronto, e ligado nos níveis 2 e 3 depois da prova em VM: o piso vale também para o sudo de dentro de um programa (critério 5, spike D)](k36-sudo-intermediario.md) | 1 | k02, k13, k21 | leve |
| k37 | [Roteiros de VM do agente sem login: níveis, liberação, emergência em 2 s, canais do desktop e gros-mcp (4b, 4d, 4g)](k37-casos-agente-em-vm.md) | 1 | — | nenhum |
| k38 | [Roteiros de VM do desktop: Modo ROS, GROS Sim, RViz e Gazebo no Wayland, menus, discos e rede, falta de memória](k38-casos-desktop-em-vm.md) | 1 | — | nenhum |
| k39 | [Web e editor da Full: versões de Node e Elixir por projeto, pnpm, Angular CLI, Node-RED e extensões do VS Code](k39-web-e-editor.md) | 2 | — | pesado |
| k40 | [CI ensaiada na forja antes do primeiro push, com jobs separados, filtros por pasta e rodada noturna](k40-ci-ensaiada.md) | 2 | — | pesado |
| k41 | [ROS que falta e não trava o Portão: plugin do PlotJuggler, micro-ROS para placas, TurtleBot 4 lite, layout e contêineres](k41-ros-complementos.md) | 3 | — | pesado |
| k42 | [gros-mcp de rede, serviço de usuário, rotinas, repositórios, bancos e contêiner de desenvolvimento](k42-mcp-rede-servicos-dev.md) | 2 | k13 | leve |
| k43 | [Os roteiros de VM rodam também nas máquinas do GitHub (QEMU com KVM), vários ao mesmo tempo](k43-vm-no-github.md) | 1 | — | nenhum |
| k47 | As decisões 5, 6 e 10 no classificador: envio para o próprio PC e cópia do robô (`k47-decisoes-do-piso.md`) | 1 | fx-piso2, fx-j-piso, fx-j-decisoes | leve |

Dependência que não aparece na coluna: os ramos `fx-*` e `wp/*` citados em PRÉ-REQUISITO dentro de cada arquivo.

## Só a sessão principal faz (precisa de VM, uma por vez)

1. ISO Lite do ramo integrado: remontar com `lab/vbox/forja.sh iso` e dar boot em UEFI, UEFI com Secure Boot e BIOS por lab/vbox/testar-iso.py. A de 23/11 nunca deu boot. Tornar obrigatórias as checagens de tema, claude, firefox, ROS, nenhuma unidade em falha e, quando o k07 entrar, `gros svc conferir`. [base-e-pacotes/3.7-iso-lite-atual, laboratorio-e-testes/11-boot-em-vm, instalador-e-riscos/10-6-iso-lite-boot]
2. Instalar pelo Calamares (roteiros do commit 690dfe4) nos três firmwares e reiniciar no disco: primeiro boot concluído, 'GROS recém-instalado', subvolumes, noatime e zstd, fstrim, grupos, ABNT2, zram e nada da sessão ao vivo sobrando. [laboratorio-e-testes/9.7-2-instalacao-automatizada e 9.7-2-conferencias-no-instalado, instalador-e-riscos/10-6-reiniciar-no-instalado, ros-desempenho/7.1-fstrim]
3. Primeiro login com usuário novo: assistente abre uma vez, os 8 passos aplicam o que dizem, senha do polkit, cancelar não quebra; painel, favoritos, papel de parede, pastas em âmbar e cursor certos. [instalador-e-riscos/10-6-assistente-na-vm, identidade/6.6-sessao-plasma-em-vm]
4. Rollback pelo GRUB, em UEFI e BIOS, com os três estragos (pacote ruim, /etc corrompido, kernel ou initrd apagado), `gros snapshot boot <n>` e a volta da volta: é o critério 4. [base-e-pacotes/3.6-rollback-em-vm, cli/5.13-prova-snapshot-grub, rotinas-e-distro/5.13-recuperacao-em-vm, laboratorio-e-testes/9.7-4-rollback-pelo-grub, instalador-e-riscos/10-6-rollback-pelo-grub]
5. Secure Boot no instalado, repetido depois do k04: `mokutil --sb-state`, pastas em EFI/, reinstalar GRUB e shim e reiniciar; `modprobe nvidia` responde 'No such device', não 'Key was rejected'; boot em 'baixa latência' e 'simula PC B' (esta numa VM com mais de 4 vCPU). [base-e-pacotes/3.4-secure-boot-instalado, ros-desempenho/7.1-grub-baixa-latencia, rotinas-e-distro/5.15-L-nvidia-wayland-rviz-gazebo (parte do laboratório)]
6. Agente sem login: rodar caso-agente.py e caso-mcp.py (k37), com a emergência medida em menos de 2 s. [hooks-skills-ui/5.8-emergencia-2s, cli/4b-emergencia-2s, instalador-e-riscos/10-4b-emergencia-2s e os do k37]
7. Desktop: rodar caso-desktop.py, caso-janelas.py e caso-discos.py (k38) e fechar o ADR 0010 com a matriz do Wayland.
8. Navegação e números: medir.py e linha-de-base.py (k08), com `gros sim` nos níveis 0 a 3 na a-normal e 0 e 1 na a-fraco e na b-simulado (esta com a forja desligada). Só depois do conserto do preparar_env.
9. Falta de memória na a-fraco: caso-memoria.py (k38), depois de k20 e k23.
10. Portão da Fase 1: caso-fase1.py (k22) num Kubuntu 26.04 limpo.
11. Rotinas: testar-rotinas.py (k12), com a semana acelerada, uma atualização boa e duas quebradas, sem rede e sem login.
12. Criptografia em UEFI e BIOS (senha no Plymouth com ABNT2 e o que o rollback não traz) e dual-boot com o disco de Windows falso do k04, comparando o sha256 das partições.
13. ISO Full (k05): boot e instalação nas três combinações, `gros svc conferir`, corpus com `--abrir` e programas por grupo (k14 e k27), fumaça das linguagens (k15), LibreOffice nos dois temas e Claude Desktop aberto em Wayland até a tela de login. [identidade/6.7-libreoffice-prova]
14. Galeria (k29) depois de k16 e k30, mais GRUB, Plymouth e SDDM nos três firmwares e com disco cifrado. [identidade/6.7-boot-grub-login-em-vm]
15. Travas, pela regra 5 do CLAUDE.md: amostra do piso (k01), liberação por id (k02), perfis e sandbox (k21), senha e snapshots nos níveis 1 e 3 (k18) e o intermediário do sudo ligado (k36).
16. Por último, três noites seguidas verdes para a mesma ISO com `lab/gros-lab noite`, e o relatório do PIR (`lab/gros-lab relatorio`).

## Depende do Gustavo

As perguntas que ficavam aqui foram decididas em 22/12/2026, por delegação (`docs/DECISOES.md`). Com ele continuam a 3, a 50 e a 51.

- GitHub: criar o repositório gros-os, enviar o código, criar um token só desse repositório e exigir CI verde na main. Sem isso não há CI, APT nem PR. O k40 ensaia a CI antes, para o primeiro push não vir vermelho. [laboratorio-e-testes/9.7-1-github-e-ci-verde, instalador-e-riscos/12-ci]
- Repositório APT (ADR 0018, 7 passos): dizer quando o repositório pode virar público, gerar a chave fora da forja, entregar só a chave pública, criar os Secrets, ligar o Pages e rodar o workflow. É o que fecha o portão 4f. Atenção: a conta do ADR usa 0,5 MB, mas os programas externos passam de 600 MB, perto do limite de 1 GB do Pages. [base-e-pacotes/4-apt-publicar, rotinas-e-distro/5.11-apt-upgrade-chega-nas-maquinas, instalador-e-riscos/10-4f-portao-pr-e-apt]
- Login do Claude Code numa VM do laboratório, digitado por você. Destrava o portão 4a (instala o htop e desfaz), a amostra das travas com o modelo real, as 10 tarefas, a injeção, o Remote Control pelo celular, o modo automático com sudo (spike C) e o consumo do plano (spike G). [cli/4a-portao-gros-claude, instalador-e-riscos/10-4a-portao-htop, rotinas-e-distro/5.15-G-consumo-da-rotina-diaria]
- Ler e aprovar a tela de riscos do nível 3 (decisão 3). [instalador-e-riscos/10-4g-aceite-dos-riscos]
- O Claude da construção roda no seu Windows, fora da forja: aprovar a trava proposta e escolher a conta (decisões 50 e 51). [laboratorio-e-testes/9.5.1-claude-fora-da-forja]
- Visual: aprovar a galeria quando o k29 entregar. [identidade/6.8-aprovacao-da-galeria]
- Programas: modelo exato da Elegoo Neptune 4, bico e filamento, e quais bibliotecas LoRa os seus sketches da Heltec usam (L2 e L3 do `docs/DECISOES.md`). [programas/8.2-orcaslicer-perfil]
- Copiar as ISOs para o HD externo (decisão 49).
- Rodar os comandos de coleta de hardware no PC A (BitLocker e versão do Windows) e no note B (CPU, vídeo, disco, RAM ociosa e boot do Ubuntu, que vira a linha de base) e colar em `docs/checklists/00-coleta-de-hardware.md`. [documentacao/9.6-coleta-de-hardware]
- Plugar e liberar aparelhos: um ESP32 para gravar de dentro da VM (portão da Fase 5) e, quando der, Android, iPhone, câmera, scanner e a conta Google no Dolphin. [arquivos/8.3-aparelhos-reais]
- Login no Claude Desktop numa VM com a Full, para ver se ele fica guardado no KWallet. O Cowork só no PC real, porque o laboratório não tem KVM. [agente-niveis/5.2-claude-desktop-em-sessao, hooks-skills-ui/5.8-claude-desktop, rotinas-e-distro/5.15-E-claude-desktop]
- Instalar a Lite e a Full na VM seguindo só o checklist 01, sem perguntar nada (portão da Fase 6), e depois ler e aprovar o relatório do PIR. [instalador-e-riscos/10-6-portao-gustavo]
- Só depois do Portão de Instalação Real: PC A em três degraus e, depois, o note B. [ros-desempenho/7.7-hardware-real, rotinas-e-distro/5.15-L-nvidia-wayland-rviz-gazebo e 5.15-M-hd4000-8gb]

## Ficou fora, e por quê

- O QUE A CRÍTICA MUDOU. Cobertura: as 536 lacunas foram cruzadas por script; toda alta ou média agora está num pacote, em so_vm, em do_gustavo ou em andamento, menos o guia do usuário. Entraram o que estava adiado e o critério 1 do PIR exige (ferramentas distro_* do portão 4f; spikes D, F e K da Fase 0) e o que era só citado sem tarefa: senha gráfica do sudo no nível 1 (k18), abertura de programas por grupo (k14), agente removível sem levar a edição (k06), roteiros de VM (k37 e k38), proposta de travas da construção (k24), embrulhos como script -c, tmux e watch (k01).
- Disputa de arquivo: seis pacotes editavam tools/gros/gros; o k00, já no ramo integrado, separou os comandos em módulos e criou montar.d, fumaca-agente.d e mk/. Donos únicos: classificar.py e perigosos.txt (k01), registro.py e servidor.py (k13), contexto e quarentena (k25). Seguem divididos por função ou seção, com aviso na tarefa: gerar-metapacotes.py (k06 e k07), _simlib.py (k08, k16 e k41), changes.py (k18 e k26), acao (k25 e k27), metapacotes.ini, agent.conf, distro.conf e textos.py. As capturas das Boas-vindas e o docs/gros-mcp.md se regeneram na junção.
- Correções de rumo: a marca do perfil Operador passou de variável de ambiente para a pasta da sessão (ADR 0011 e o fx-agente ignoram GROS_*); colcon (k20), snapshots do agente (k18) e backup (k31) subiram para prioridade 1, porque metas, portões 4a e 4g e o passo 7 do assistente dependem deles; pacotes grandes demais foram divididos (k02, k06, k07, k10, k11, k13 a k19).
- AVISO SOBRE A BASE: o estado das lacunas é o do commit acf8915, e a crítica leu só essa cópia. Por isso cada tarefa manda conferir o que ainda está aberto e diz quais ramos precisam estar juntos antes.
- EM ANDAMENTO no fx-agente: emergência, hooks isolados do ambiente, senha nas confirmações, nível 0 sem IA. [agente-niveis/5.4-liberar-sem-senha, 5.4-travas-confiam-no-ambiente e 5.4-nivel0-ainda-chama-ia, hooks-skills-ui/5.6-ambiente-nos-hooks, rotinas-e-distro/5.14-nivel-0-nao-chama-ia]
- EM ANDAMENTO no fx-boasvindas-tema: gros theme dark, light e auto e os passos 1, 4, 5 e 8 do assistente. [cli/4.3-theme-auto, mcp/5.5-tema-aplicar-completo, identidade/4.3-gros-theme-global-e-auto, rotinas-e-distro/5.10-desligar-rotinas-no-assistente, instalador-e-riscos/10-6-passo1-tema, 10-6-passo4-baixar-nivel e 10-6-passo5-rotinas]
- EM ANDAMENTO no fx-identidade: menu do GRUB, legendas e resumo do Calamares, textos da galeria. [identidade/6.7-grub-item-escolhido-e-corte e 6.7-calamares-nomes-das-particoes, instalador-e-riscos/10-6-calamares-acabamento, documentacao/6.8-galeria-texto-velho]
- EM ANDAMENTO no WP 11: ProjectLibre, .mpp e QCAD. [programas/8.4-qcad, arquivos/8.3-mpp-projectlibre e 8.3-dxf-qcad, instalador-e-riscos/10-5-qcad e 10-5-projectlibre]
- EM ANDAMENTO no WP 13: o que vai no APT público, a mesma versão com outro conteúdo e o workflow. [base-e-pacotes/4-versao-por-publicacao e 4-apt-workflow]
- EM ANDAMENTO no WP 14: mime/fixos, PlotJuggler, .db3 e .bag, menus e evidência do corpus. [arquivos/11-fixos-ausentes, 11-evidencia-chroot, 8.3-plotjuggler-nao-abre, 8.3-db3-bag-sem-leitor e 8.3-menu-yaml-exclusao, laboratorio-e-testes/9.7-6-corpus-arquivos-fixos, documentacao/8.3-corpus-fixos-ausentes]
- EM ANDAMENTO no fx-catalogo (RPLIDAR e usb_cam) e no fx-modo-ros (rotinas de sistema interrompidas). [base-e-pacotes/4.1-rplidar, programas/8.1-rplidar, instalador-e-riscos/10-5-rplidar-usbcam, ros-desempenho/7.4-rotinas-de-sistema]
- DA SESSÃO PRINCIPAL: atualizar o STATUS.md, que está atrás do git e reaproveita números de achados. [documentacao/9.2-status-velho]
- EXPERIMENTAL, desligado por padrão e sem portão que peça: teclado e mouse sintéticos pelo agente. [mcp/5.5-entrada-enviar, hooks-skills-ui/5.9-entrada-enviar]
- SOB DEMANDA no plano (D), todas de valor baixo e sem efeito na ISO nem no PIR; um pacote de catálogo resolve quase tudo depois. [base-e-pacotes/4.1-gros-extra-faltantes, cli/4.1-extras-que-faltam, ros-desempenho/7.1-modem-4g, programas/8.2-esp-idf, 8.1-ia-visao, 8.1-webots-groot2, 8.4-extra-cfd, 8.4-mecanica-demanda, 8.4-cad-bonsai, 8.4-eletrica-demanda, 8.4-openmodelica, 8.4-civil-demanda, 8.4-quimica-demanda, 8.4-ciencia-demanda, 8.5-estatistica-demanda, 8.6-perifericos-faltando, 8.6-jogos-transmissao, 8.6-comunicacao-demanda, 8.6-midia-demanda, 8.6-waydroid-android, 8.7-chrome e 8.7-kdeconnect, arquivos/8.3-sob-demanda, instalador-e-riscos/10-5-extras-sob-demanda, ros-desempenho/7.5-transmissao]
- VISUAL e SEGURANÇA de valor baixo: estilo próprio do Plasma e logo no assistente (o Breeze com as cores do GROS já cumpre boa parte) e token de um ano cifrado (só para máquina sem tela). [identidade/6.7-estilo-plasma-derivado e 6.7-marca-no-assistente, rotinas-e-distro/5.10-token-de-um-ano-cifrado]
- DEPOIS DO PORTÃO (Fase 8 no plano): guia em português e notas de versão. As telas ainda mudam com k16, k29 e k30; a página 'quando dá errado' é a primeira a adiantar. [documentacao/10-f8-guia-pt-br e 10-f8-notas-de-versao]
