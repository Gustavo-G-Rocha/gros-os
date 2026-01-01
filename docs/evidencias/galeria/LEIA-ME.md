# Galeria da identidade visual — para aprovar

Gerada por `make galeria` na forja (Ubuntu 26.04), a partir do `distro.conf`. Versão 0.1.0.

Tipos: **captura** = tela desenhada pelo programa de verdade (Plymouth, SDDM, GRUB) num chroot do Ubuntu 26.04 · **render** = o arquivo do pacote desenhado pelo Qt · **arquivo** = o próprio asset gerado, ou um esquema.

Responda por item: **aprovado** ou **muda X**. Para o logo e o papel de parede, diga a opção (1, 2 ou 3).

| Imagem | O quê | Tipo | O que olhar |
|---|---|---|---|
| [`logos.png`](logos.png) | Logo — as 3 opções | arquivo | Cada opção no fundo escuro e no claro, em 128/48/16 px, e com o nome. A **opção 1** está em uso (provisória). |
| [`logo-16px.png`](logo-16px.png) | Logo em 16 e 32 px, ampliado | arquivo | Os pixels de verdade do ícone pequeno (bandeja, aba do navegador), ampliados 8× sem suavizar. |
| [`wallpaper-escuro.png`](wallpaper-escuro.png) | Papel de parede — escuro (opção 1, Varredura) | arquivo | O que vai no pacote. O campo de visão de um LiDAR; âmbar = feixe, laranja = algo detectado. |
| [`wallpaper-claro.png`](wallpaper-claro.png) | Papel de parede — claro (opção 1) | arquivo | Mesmo desenho; o Plasma troca sozinho entre os dois junto com o tema. |
| [`wallpaper-opcoes.png`](wallpaper-opcoes.png) | Papel de parede — opções 2 (Mapa) e 3 (Elo) | arquivo | Alternativas, escuro em cima e claro embaixo. Não vão no pacote até você escolher. |
| [`layout-escuro.png`](layout-escuro.png) | Layout do painel — ESQUEMA | arquivo | Desenho do layout do plano 6.6 (painel inferior flutuante de 40 px). **Não é captura do Plasma**: a captura real sai da VM do laboratório. |
| [`plymouth-boot.png`](plymouth-boot.png) | Tela de boot (Plymouth) | captura | O plymouthd de verdade com o tema do GROS: fundo #0F0F10, marca em âmbar, barra de progresso. O tema não desenha nada do Ubuntu (o modo texto, sem placa de vídeo, ainda é o do Ubuntu — pendência do ADR 0008). |
| [`plymouth-senha.png`](plymouth-senha.png) | Tela de boot pedindo a senha do disco | captura | Aparece só se o disco for criptografado. Captura no Xvfb, com o sistema inteiro à mão; no boot de verdade o texto sai da fonte que vai no initramfs (Inter, pelo gancho do gros-theme) — confirmar na VM. |
| [`grub-menu.png`](grub-menu.png) | Menu do GRUB | captura | O GRUB EFI do Ubuntu desenhando o tema, num QEMU sem disco. As entradas são de exemplo, com os nomes que o grub-mkconfig gera no sistema instalado ("GROS GNU/Linux", "Opções avançadas para GROS GNU/Linux"). Pela medida do teste, em 800x600 a entrada de recuperação do submenu fica cortada; a partir de 1024x768 cabe. |
| [`grub-snapshots.png`](grub-snapshots.png) | Menu do GRUB — submenu de snapshots | captura | Submenu com o mesmo visual (as entradas são de exemplo; no sistema instalado quem monta o submenu é o gros-grub-btrfs, ADR 0013). |
| [`grub-iso.png`](grub-iso.png) | Menu do GRUB do pendrive (ISO) | captura | O iso/grub.cfg com o tema, em 800x600 (o que o OVMF escolhe com gfxmode=auto). Todos os títulos e todas as entradas têm de aparecer inteiros, sem rolar (o teste mede cada título com as fontes do tema). |
| [`sddm-escuro.png`](sddm-escuro.png) | Tela de login (SDDM) — escuro | captura | O sddm-greeter-qt6 de verdade, em modo de teste. Usuário e sessão de exemplo. |
| [`sddm-claro.png`](sddm-claro.png) | Tela de login (SDDM) — claro | captura | Mesma tela na variante clara (theme.conf: variante=claro ou auto). |
| [`splash-escuro.png`](splash-escuro.png) | Splash do Plasma — escuro | render | Splash simples do tema global (marca + barra). Hoje o splash está DESLIGADO por padrão (gros-desktop): decisão pendente. |
| [`splash-claro.png`](splash-claro.png) | Splash do Plasma — claro | render | A mesma no tema claro. |
| [`instalador.png`](instalador.png) | Instalador (Calamares) — primeiro slide | render | Slide do instalador com a marca, do tamanho que aparece na janela; o fundo escuro vai até a borda. A barra lateral usa as cores do tema escuro. |

## O que NÃO está aqui (e por quê)

- **Área de trabalho, programas, tela de bloqueio e diálogos de verdade**, nos dois temas: precisam da sessão gráfica rodando. Saem da VM do laboratório, em outra galeria: `lab/vbox/galeria.py` (ADR 0042). Aqui vai só o esquema do layout.
