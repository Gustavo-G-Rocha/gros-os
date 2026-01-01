# ADR 0008 — Identidade visual gerada dos tokens

- **Data:** 22/11/2026 (revisado em 23/11/2026: GRUB em PNG, tema no `/boot`, fontes no initramfs; em 22/12/2026: instalador e faixa do menu do GRUB) · **Estado:** aceito (peças provisórias até o Gustavo aprovar a galeria — plano 6.8 e 13.2, item 1)

- **Atualização de 22/12/2026:** logo e papel de parede estão escolhidos (ADR 0053). As outras peças que esperam o Gustavo são as
  decisões nº 16 a 22 de `docs/DECISOES.md`.

## Decisão
Toda a identidade visual sai do `distro.conf` por `theme/identidade.py` (chamado pelo `theme/gerar.py`,
ou seja, por `make tema`). Nenhum asset tem cor escrita à mão: os modelos em `theme/modelos/` só têm
marcadores `@papel@`, e o teste confere que todo hexadecimal gerado é um token. Cada combinação de cor
que algum asset usa está em `COMBINACOES`, com o mínimo WCAG; o build falha se alguma cair abaixo.

| Peça | Como | Onde |
|---|---|---|
| Marca | a onça-pintada (ADR 0053), em SVG | `/usr/share/gros/marca/`, ícones `gros` e `gros-symbolic` no hicolor |
| Papel de parede | a onça (ADR 0053), no pacote do Plasma 6 `GROS`: `images/` (claro) e `images_dark/` (escuro) — o Plasma troca sozinho com o tema e escolhe a imagem da proporção da tela | `/usr/share/wallpapers/GROS/` |
| Boot (Plymouth) | tema `gros` no módulo `two-step` (o mesmo do Ubuntu, do `plymouth-theme-spinner`); fundo, marca e barra de progresso dos tokens; `update-alternatives` com prioridade 150 (o `bgrt` do Ubuntu é 110); initramfs pelo gatilho do initramfs-tools, com um gancho próprio (`hooks/gros-theme`) que leva as fontes do `distro.conf` | `/usr/share/plymouth/themes/gros/` |
| GRUB | `theme.txt` + fundo liso com o nome no alto + peças de 9 partes em PNG (canto transparente) + fontes `.pf2` (Inter e JetBrains Mono via `grub-mkfont`); ligado por `/etc/default/grub.d/60-gros-tema.cfg`. O tema é global (`export theme`), então submenus — inclusive o de snapshots — têm o mesmo visual | `/usr/share/grub/themes/gros/`, copiado pelo postinst para `/boot/grub/themes/gros/` |
| Login (SDDM) | QML próprio, Qt 6, só QtQuick + Controls.Basic (sem Plasma); variante `escuro` (padrão), `claro` ou `auto`; ligado por `/etc/sddm.conf.d/20-gros-tema.conf` (lido depois do `10-gros.conf` do gros-desktop) | `/usr/share/sddm/themes/gros/` |
| Temas globais | `org.gros.escuro` e `org.gros.claro`: esquema de cor, ícones, cursor (claro no escuro e vice-versa), papel de parede, splash e o layout do plano 6.6. Troca automática dia/noite ligada no `/etc/xdg/kdeglobals` (`AutomaticLookAndFeel`, Plasma 6.5+): é o padrão. `gros theme dark\|light` desliga a troca no `kdeglobals` do usuário (`kwriteconfig6 --notify`) e aplica o tema global com `plasma-apply-lookandfeel -a` (sem refazer o painel); `gros theme auto` religa. Horário da troca e o tema na entrada da sessão: ADR 0052. O assistente de boas-vindas usa esses comandos (ADR 0015) | `/usr/share/plasma/look-and-feel/` |
| Favoritos do lançador | `/etc/xdg/kicker-extra-favoritesrc` (mecanismo do próprio Plasma para distribuições) | — |
| Instalador | `branding.desc`, `show.qml`, `stylesheet.qss` e imagens gerados; o gancho `iso/ganchos/vivo-50-identidade.sh` copia na hora da ISO | `/etc/calamares/branding/gros/` |

## Por quê assim
- **GRUB em PNG.** Com Secure Boot o GRUB assinado da Canonical não carrega módulo do disco, então o
  leitor de imagem do tema tem de estar embutido nele. O `grubx64.efi.signed` e o `gcdx64.efi.signed`
  do `grub-efi-amd64-signed` 1.215+2.14-2ubuntu1 (o do 26.04) trazem `png`, `jpeg`, `gfxmenu`,
  `gfxterm` e `font` embutidos: o nome do módulo aparece como string isolada e o código do leitor
  (`video/readers/png.c`) está lá. Conferido em 23/11/2026 com `strings -n 3 <binário> | grep -cx png`
  (2 em cada um) e, a partir de agora, sempre: `tests/test_identidade.py` (no binário instalado na forja)
  e `tests/identidade-chroot.sh` (no pacote baixado do archive).
  **Correção:** a primeira versão deste ADR dizia que o `png` não estava embutido e fazia o tema em
  JPEG. Estava errado: o `strings` padrão só mostra sequências de 4 caracteres ou mais, e `png` tem 3
  (`jpeg` tem 4, por isso aparecia). O JPEG funcionava, mas os cantos arredondados saíam pintados sobre
  uma cor fixa (que não era a de trás do menu) e as cores passavam por compressão
  com perda. Em PNG os cantos são transparentes e as cores são as dos tokens.
- **Tema do GRUB no `/boot`.** O `00_header` do `grub-mkconfig` só usa um tema que o GRUB consegue
  ler; com a raiz criptografada e o `/boot` separado, um tema em `/usr/share` seria pulado sem aviso.
  O postinst copia o tema para `/boot/grub/themes/gros` (o mesmo lugar que a ISO usa) e o
  `60-gros-tema.cfg` aponta para lá; sem a cópia, cai no `/usr/share`.
- **Menu do GRUB em telas pequenas.** Com `gfxmode=auto` o OVMF (e muito firmware antigo) fica em
  800x600. O menu tem largura `40% + 400 px` (720 px em 800x600, 1168 px em 1920x1080) e os títulos
  do menu da ISO foram encurtados; o teste mede cada título com as fontes `.pf2` do tema e confere que
  todas as entradas aparecem sem rolar. A faixa do item escolhido cabe no passo do menu (o GRUB soma a ela
  as bordas das peças; antes cobria o topo do texto de baixo). No sistema instalado, pela mesma medida, a
  entrada de recuperação ("GROS GNU/Linux, com o Linux … (modo de recuperação)") só cabe inteira a partir
  de 1024x768.
- **Fontes da tela de boot no initramfs.** O Plymouth do boot roda de dentro do initramfs, e o gancho
  do Ubuntu só leva a fonte Ubuntu. O gancho `gros-theme` (gerado, só age com o tema `gros` ativo,
  nunca falha) leva a Inter e a JetBrains Mono e as põe na frente no fontconfig.
- **`two-step` e não `script` no Plymouth:** é o módulo que o Ubuntu usa e testa (senha de disco,
  escala em HiDPI, mensagens de atualização), e não exige programar o pedido de senha.
- **SDDM sem componentes do Plasma:** a tela de login sobe antes da sessão; só QtQuick deixa ela leve
  e testável com `qmllint` e com o `sddm-greeter-qt6 --test-mode`.
- **Instalador (Calamares 3.3.14), conferido no código do pacote depois da instalação em VM de 23/11/2026:**
  - *Legenda das partições.* O `PartitionLabelsView` escreve o nome da partição em `Qt::black` e o tamanho em
    `Qt::gray`, fixos no código, sobre a cor de janela da paleta: no tema escuro o nome dava 1,1:1. O
    `stylesheet.qss` da marca dá à legenda (`#partitionLabel`) o fundo do tema claro (nome a 18,8:1) e troca o
    cinza fixo dos rótulos EFI/GPT por `texto_secundario`. O tamanho, em cinza, fica em 2,3:1, o mesmo do
    Calamares com tema claro padrão; nenhuma cor de fundo deixa preto e esse cinza legíveis juntos (o melhor
    empate é 2,8:1 nos dois). Por isso a legenda vai em seminegrito, e o Resumo repete os tamanhos por extenso.
    Resolver de vez pede recompilar o Calamares com um remendo de duas linhas: rejeitado por ora.
  - *Slides.* O `Slide` do Calamares só cobre 90% x 70% da área e o resto é o branco do `QQuickWidget`. O
    `show.qml` pinta o fundo na área toda e cada slide ocupa a tela inteira.
  - *Resumo em pt_BR.* A tradução do pacote perdeu o `%` em duas frases ("Configure timezone para 1" e "modelo
    teclado foi configurado para 1"). O programa procura `/usr/share/calamares/lang/calamares_pt_BR.qm` antes da
    tradução embutida, e esse arquivo a substitui inteira. O gancho `vivo-55-traducao-calamares.sh` tira a
    tradução do próprio binário instalado na ISO, troca as duas frases por outras do mesmo tamanho e grava ali.
    Se o pacote mudar, o gancho avisa no log e a ISO sai com a tradução dele. O arquivo sai do sistema instalado
    no `shellprocess_gros_final`. O defeito deve ser relatado ao Calamares (é do Gustavo: publicação externa).
- **PNG gerado não vai para o git:** sai de `make tema` (rsvg-convert, grub-mkfont). O gancho
  `packages/gros-theme/montar` recusa montar o pacote se faltar algum (lista em
  `theme/saida/identidade-esperados.txt`) e copia só o que a geração atual lista em
  `theme/saida/identidade-pacote.txt`. A geração apaga de `theme/saida/` o que sobrou de uma geração
  antiga (asset renomeado) e refaz os PNGs quando muda a versão do rsvg-convert/grub-mkfont ou o arquivo
  da fonte (carimbo `theme/saida/.identidade-ferramentas`), não só quando o SVG muda.

## Rejeitado
Kvantum (plano 6.7); módulo `script` do Plymouth; JPEG no GRUB (sem transparência, com perda — ver a
correção acima); tema de SDDM baseado no Breeze/Plasma; remasterizar o tema do Kubuntu; commitar PNG gerado.

## Evidência
`make teste` (assets, só cores dos tokens, contraste, `qmllint`, layout do painel rodando no motor JS
do Qt, PNG com canto transparente, módulos embutidos no GRUB assinado, títulos do menu da ISO medidos
em 800x600, gancho do initramfs e postinst rodados num diretório de teste), `make lint`,
`tests/fumaca-chroot.sh` e `tests/identidade-chroot.sh` (instala no Ubuntu 26.04 limpo, confere a
alternativa do Plymouth, monta o initramfs com o `mkinitramfs` de verdade e lista tudo do Ubuntu que
ainda vai nele, confere o GRUB assinado baixado do archive, abre o Calamares de verdade com os ganchos da ISO — só
Localização, Teclado, Resumo e o slide —, e captura Plymouth, SDDM e GRUB desenhados pelos programas de
verdade). Galeria em `docs/evidencias/galeria/`, refeita em 22/12/2026.

## Pendências
- **Teste em VM** (regra 5: mexe em boot): o menu do GRUB com o tema em PNG lido do `/boot`, inclusive
  com Secure Boot ligado; o texto da tela de boot em Inter no boot de verdade (gancho do initramfs);
  o menu da ISO em 800x600; no instalador, a legenda das partições (telas Partições e Resumo) e a borda dos slides.
- **Área de trabalho de verdade** (painel, menu, troca dia/noite) só se vê na VM do laboratório.
- **Splash (resolvido no ADR 0040):** vale só o do tema global, simples, como pede o plano 7.2. O `Engine=none` que o
  `gros-desktop` punha em `/etc/xdg/ksplashrc` nunca valeu e saiu: no primeiro login o Plasma grava
  `Engine=KSplashQML` e `Theme=org.gros.escuro` em `~/.config/kdedefaults/ksplashrc`, que vence o `/etc/xdg`
  (visto num Plasma 6.6.7 em 22/12/2026).
- **Modo texto do boot** (sem placa de vídeo/`nomodeset`) e o `/etc/os-release` ainda dizem Ubuntu. O
  initramfs também leva o logo `ubuntu-logo-text-dark.png` (o gancho do Plymouth copia para todo tema
  gráfico; o tema `gros` não desenha) e a fonte Ubuntu (reserva).
- **`GRUB_DISTRIBUTOR=GROS`** (do gros-desktop): **resolvido no ADR 0022**. Dava dois efeitos. (1) No menu instalado as entradas saem
  como "GROS GNU/Linux" (o `10_linux` só deixa sem o sufixo `Ubuntu` e `…GNU/Linux`). (2) Pasta EFI:
  o `grub-install` 2.14-2ubuntu2.1 não troca sabor por `ubuntu` (não há o mapeamento kubuntu→ubuntu),
  o `grubx64.efi.signed` tem o prefixo `/EFI/ubuntu` embutido e o Calamares instala em `EFI/ubuntu`
  (`efiBootloaderId: "ubuntu"` do `calamares-settings-ubuntu-common-data`). A primeira instalação fica
  certa, mas um `grub-install` depois (numa atualização do GRUB) criaria `EFI/gros`. Conferido em
  23/11/2026 (`strings -n 3` no `grub-install` e no `grubx64.efi.signed`; `bootloader.conf` do
  `calamares-settings-ubuntu-common-data` 26.04.12); falta testar na VM com Secure Boot e decidir (é do
  gros-desktop).
- Favoritos do GROS (resolvido na junção): `gros-rviz2.desktop` e `gros-gazebo.desktop` (gros-desktop) e
  `org.gros.operador.desktop`, o "Claude Operador" do Meta+C (gros-agent). O Plasma ignora favorito que
  não existe: o `tests/test_identidade.py` confere que cada favorito do GROS é um `.desktop` de algum pacote.
  O painel também leva o widget do agente (`org.gros.agente`) ao lado da bandeja, só se o plasmoide estiver
  instalado (`knownWidgetTypes`). Ver na VM: favoritos e widget aparecendo na primeira sessão.
