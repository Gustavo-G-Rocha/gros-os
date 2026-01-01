# Galeria da identidade visual — para aprovar

Gerada por `make galeria` na forja (Ubuntu 26.04), a partir do `distro.conf`. Versão 0.1.0.

Tipos: **captura** = tela desenhada pelo programa de verdade (Plymouth, SDDM, GRUB) num chroot do Ubuntu 26.04 · **render** = o arquivo do pacote desenhado pelo Qt · **arquivo** = o próprio asset gerado, ou um esquema.

Responda por item: **aprovado** ou **muda X**.

| Imagem | O quê | Tipo | O que olhar |
|---|---|---|---|
| [`logo.png`](logo.png) | Logo — a onça-pintada | arquivo | O nome, o logo com placa e a versão de uma cor, no fundo escuro e no claro, de 128 a 16 px. O símbolo sem placa só vai em fundo escuro. |
| [`logo-miudos.png`](logo-miudos.png) | Ícone de 16 a 32 px, em tamanho real e ampliado | arquivo | Os pixels de verdade do ícone pequeno sobre o painel escuro e o claro. 16, 22 e 24 px têm desenho próprio, com menos manchas. |
| [`wallpaper-escuro.png`](wallpaper-escuro.png) | Papel de parede — escuro | arquivo | De noite, a onça-preta: só o olho aceso. O lado esquerdo é liso para os ícones. |
| [`wallpaper-claro.png`](wallpaper-claro.png) | Papel de parede — claro | arquivo | De dia, a onça-pintada; o Plasma troca sozinho entre os dois junto com o tema. |
| [`wallpaper-proporcoes.png`](wallpaper-proporcoes.png) | Papel de parede nas outras telas | arquivo | 16:10, 21:9 e 4:3, cada uma com a sua imagem, para o corte não comer o focinho. No 4:3 o ombro chega mais perto dos ícones. |
| [`layout-escuro.png`](layout-escuro.png) | Layout do painel, escuro — ESQUEMA | arquivo | Desenho do layout do plano 6.6 (painel inferior flutuante de 40 px). **Não é captura do Plasma**: a captura real sai da VM do laboratório. |
| [`layout-claro.png`](layout-claro.png) | Layout do painel, claro — ESQUEMA | arquivo | O mesmo no tema claro. |
| [`plymouth-boot.png`](plymouth-boot.png) | Tela de boot (Plymouth) | captura | O plymouthd de verdade com o tema do GROS: fundo #0F0F10, a onça e o nome, barra de progresso. O tema não desenha nada do Ubuntu (o modo texto, sem placa de vídeo, ainda é o do Ubuntu — pendência do ADR 0008). |
| [`plymouth-senha.png`](plymouth-senha.png) | Tela de boot pedindo a senha do disco | captura | Aparece só se o disco for criptografado. Captura no Xvfb, com o sistema inteiro à mão; no boot de verdade o texto sai da fonte que vai no initramfs (Inter, pelo gancho do gros-theme) — confirmar na VM. |
| [`grub-menu.png`](grub-menu.png) | Menu do GRUB | captura | O GRUB EFI do Ubuntu desenhando o tema, num QEMU sem disco. As entradas são de exemplo, com os nomes que o grub-mkconfig gera no sistema instalado ("GROS GNU/Linux", "Opções avançadas para GROS GNU/Linux"). Pela medida do teste, em 800x600 a entrada de recuperação do submenu fica cortada; a partir de 1024x768 cabe. |
| [`grub-snapshots.png`](grub-snapshots.png) | Menu do GRUB — submenu de snapshots | captura | Submenu com o mesmo visual (as entradas são de exemplo; no sistema instalado quem monta o submenu é o gros-grub-btrfs, ADR 0013). |
| [`grub-iso.png`](grub-iso.png) | Menu do GRUB do pendrive (ISO) | captura | O iso/grub.cfg com o tema, em 800x600 (o que o OVMF escolhe com gfxmode=auto). Todos os títulos e todas as entradas têm de aparecer inteiros, sem rolar (o teste mede cada título com as fontes do tema). |
| [`sddm-escuro.png`](sddm-escuro.png) | Tela de login (SDDM) — escuro | captura | O sddm-greeter-qt6 de verdade, em modo de teste. Usuário e sessão de exemplo. O cartão não pode cobrir o olho. |
| [`sddm-claro.png`](sddm-claro.png) | Tela de login (SDDM) — claro | captura | Mesma tela na variante clara (theme.conf: variante=claro ou auto). |
| [`sddm-1366x768.png`](sddm-1366x768.png) | Tela de login em 1366x768 (note B) | captura | O cartão, o nome e o olho na tela pequena. |
| [`sddm-1280x800.png`](sddm-1280x800.png) | Tela de login em 1280x800 (16:10) | captura | Usa a imagem 16:10 do papel de parede. |
| [`splash-escuro.png`](splash-escuro.png) | Splash do Plasma — escuro | render | Splash simples do tema global (marca + barra). Hoje o splash está DESLIGADO por padrão (gros-desktop): decisão pendente. |
| [`splash-claro.png`](splash-claro.png) | Splash do Plasma — claro | render | A mesma no tema claro. |
| [`instalador.png`](instalador.png) | Instalador (Calamares) — primeiro slide | render | Slide do instalador com a marca, do tamanho que aparece na janela; o fundo escuro vai até a borda. A barra lateral usa as cores do tema escuro. |

**Não saíram nesta rodada** (ver o log do `make galeria`): `icone-painel.png`

## O que NÃO está aqui (e por quê)

- **Área de trabalho, programas, tela de bloqueio e diálogos de verdade**, nos dois temas: precisam da sessão gráfica rodando. Saem da VM do laboratório, em outra galeria: `lab/vbox/galeria.py` (ADR 0042). Aqui vai só o esquema do layout.
