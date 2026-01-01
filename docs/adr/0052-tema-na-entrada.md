# ADR 0052 — O tema da hora é escolhido antes de a sessão subir

- **Data:** 22/12/2026 · **Estado:** aceito (escolha de rotina delegada)
- Completa o ADR 0008 (temas globais e troca automática) e o 0015 (Boas-vindas)

## O defeito

Com a troca automática ligada, quem escolhe o tema da hora é o módulo `lookandfeelautoswitcher` do kded, **durante** a subida.
Ele grava as cores e avisa pelo D-Bus; o plasmashell e todo programa Qt leem as cores ao abrir e só assinam o aviso na primeira
volta do laço. Aviso que sai nesse intervalo se perde, e a sessão fica metade clara, metade escura até a próxima virada. O módulo
não corrige: se o `LookAndFeelPackage` já é o certo, ele não reaplica. É o defeito 511740 do KDE.

## Decisão

1. **`/etc/xdg/plasma-workspace/env/10-gros-tema.sh`** (gros-theme). O `startplasma` lê esse arquivo antes do kwin e, logo depois,
   aplica o `LookAndFeelPackage`. Com o automático ligado, o script grava ali o tema da hora e apaga o `ColorSchemeHash` (sem isso,
   quem saiu à noite e volta de dia teria cores escuras com ícones claros). O kded sobe, vê que já está certo e não mexe.
   Custa uns 40 ms. Quem corta em 2 s uma gravação presa é o próprio shell: o `timeout` do Ubuntu 26.04 (uutils 0.8) leva 0,1 s
   por chamada, mesmo com o programa já pronto.
   Quem fixou um tema não é tocado; quem escolheu outros dois temas fica com eles.
2. **Horário fixo**, em `/etc/xdg/knighttimerc`: claro das 06:29 às 18:29. O serviço do Plasma (`knighttimed`) e o script leem as
   horas desse mesmo arquivo, então a pessoa pode mudá-las e os dois acompanham. Perde-se o nascer do sol real; em troca, nada
   de localização nem da varredura de Wi-Fi a cada uns 5 minutos (KDE 529504), que atrapalha o ROS 2 sem fio. A luz noturna do KWin,
   se ligada, segue o mesmo horário.
   **Voltar ao sol:** Configurações do Sistema > Ciclo dia-noite. Aí o script deixa a escolha com o `startplasma`, que usa a
   última agenda salva.
3. **Boas-vindas** assina o aviso de paleta do KDE e relê o esquema uma vez depois de assinar. A propriedade
   `KDE_COLOR_SCHEME_PATH` faz a barra de título usar o mesmo esquema e impede o Plasma de trocar só a paleta por baixo dela.

Fazer o plasmashell esperar o kded também resolveria, mas atrasa a entrada em 1,3 s: descartado.

## As outras janelas nossas

| Janela | Situação |
|---|---|
| widgets do agente e do sistema no painel | usam `Kirigami.Theme`: acompanham |
| avisos do agente, dos menus do Dolphin e do SSH (`kdialog`, `ksshaskpass`) | abrem, perguntam e fecham, já com o tema do momento |
| Konsole com os perfis do GROS | cor fixa no perfil, escura de dia também; é do pacote k16 |
| sessão GROS Sim | não passa pelo `startplasma`: abre com as cores da última sessão Plasma, sem escolher pela hora |

## O que não cobre

- Relógio errado acertado pela rede durante a subida (PC com a bateria da placa fraca): o kded troca no caminho, como antes.
- Entrar nos segundos da virada, 06:29:00 ou 18:29:00.
- Depois de voltar ao sol, a primeira entrada antes de haver agenda salva.

## Plasma 6.7

A correção do KDE (6.7.4) põe o `startplasma` para gravar o `LookAndFeelPackage`, mas só com agenda salva: a primeira entrada
continua precisando do script. E a regra muda: a virada passa a ser no **meio** da transição, com 5 s de folga (06:15 e 18:15),
e não mais no fim menos 1 min. Quando o 6.7 chegar, troque `- ${dura:-1800} + 60` por `- ${dura:-1800} / 2 + 5` no script e a
função `plasma_66` do teste. Quem avisa é o `make fumaca-tema`: a entrada das 18:20 fica vermelha.

## Provas

`tests/test_tema_na_entrada.py` (a regra, contra o algoritmo do KNightTime), `make fumaca-tema` (Plasma de verdade com tela virtual;
a primeira entrada é sem o script e tem de mostrar o defeito; sem placa de vídeo, usa o módulo `vgem` do kernel para fotografar) e
`lab/vbox/caso-tema-na-entrada.py` (VM, pela tela de login).
