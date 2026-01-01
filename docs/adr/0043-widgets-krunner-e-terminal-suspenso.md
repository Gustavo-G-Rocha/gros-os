# ADR 0043: widget GROS, widget do agente sem custo parado, KRunner `claude:` e Meta+C suspenso

- **Data:** 22/12/2026, revisto em 23/12/2026 · **Estado:** proposto. Plano 5.8, 6.3, 6.5, 6.6, 7.4 e 7.7. Falta a VM (seção 6).

## 1. Widget GROS (`org.gros.sistema`, no gros-desktop)
Modo ROS, tema e serviços. Funciona sem o gros-agent. O `layout.js` do tema põe este e o do agente ao lado da bandeja, cada
um só se estiver instalado.
- **O indicador lê as duas marcas do Modo ROS dentro do plasmashell**, a cada 1,5 s, sem abrir processo. O `XMLHttpRequest`
  de arquivo local vem desligado no Qt 6, e ligá-lo valeria para todo QML da sessão. Quem lê é o documento de um
  `TextEdit` (`textDocument.source`, Qt 6.7+). O Qt chama essa API de prévia: se ela sumir numa versão nova, o
  `test_widgets.py` cai.
- O âmbar preenche e o texto da seleção vai por cima: como letra ele não passa no contraste do tema claro.
- Ligar e parar serviço do sistema passa pelo `pkexec` (janela de senha), porque o widget não tem terminal para o `sudo`
  perguntar. O `pkexec` vem com o gros-desktop.
- A lista vem do `gros svc status --json` (ADR 0025).

## 2. Widget do agente: zero processo parado
Antes, um Python a cada 20 s, inclusive em Modo ROS. Agora:

| Painel | O que o widget faz |
|---|---|
| aberto | `gros agent status json` ao abrir e a cada 10 s |
| fechado | olha, dentro do plasmashell, o tamanho e a data do registro do agente a cada 60 s; se cresceu, uma consulta |
| fechado, em Modo ROS | nenhuma consulta; põe em dia quando o modo sai |

A parada de emergência (`/etc/gros/agent.disabled`) aparece na hora: o `FolderListModel` é avisado quando o arquivo nasce ou
some. Custo aceito: pendência nova pode levar 60 s para pintar o ícone, e em Modo ROS só aparece ao abrir o painel.
O laranja (`neutralTextColor`) pinta ícone e faixa, nunca letra: no tema claro ele dá 4,35:1 sobre o fundo.
Liberar e dispensar só aparecem em pendência com id de letras e números, porque o comando passa por um shell. O Remote
Control aparece pela chave `remote` do estado (ADR 0029).

## 3. KRunner
Runner por D-Bus em Python (`agent/krunner-claude`). O `X-Plasma-Runner-Match-Regex` faz o KRunner só chamá-lo quando o
texto começa com `claude:`; ele sai sozinho depois de 20 s. O pedido vai no id da opção, porque o processo pode ter saído
entre mostrar e escolher, e segue sempre como um argumento. O Konsole troca `$VARIÁVEL` dentro dos argumentos do comando
que abre: por isso o pedido viaja codificado até o `terminal.py --sessao`.
A escolha (`Run`) só é aceita do KRunner, do plasmashell e do KWin, conferidos pelo executável de quem chamou. É barreira,
não trava: todos os programas da sessão são o mesmo usuário.
A resposta sai do HTML antes da notificação, que interpreta marcação.

## 4. Meta+C
RAM (PSS, `tests/widgets-chroot.sh`, Plasma 6.6 sem tela, três rodadas em 22 e 23/12):

| | PSS |
|---|---|
| Konsole + KWin | 127 a 131 MB, mais 11 a 13 MB do `terminal.py` que espera o Claude |
| Yakuake com um bash | 127 a 130 MB |

Empate no terminal em si. O Yakuake fica residente com a conversa fechada; o Konsole sai junto com ela.

Escolhido o **Konsole**, com o próprio KWin escondendo e mostrando a janela por um script de uma vez só
(`agent/terminal.py`). O Yakuake seria um pacote a mais, com configuração própria, e tomaria o lugar de quem já o usa.
- Na barra a janela aparece como Konsole, junto dos outros terminais. O `--desktopfile`, que daria a ela o nome "Claude
  Operador", não tem efeito no Konsole 25.12: ele o lê depois de o Qt já ter guardado o nome do programa.
- O script do KWin é posto para rodar pelo `start` do `/Scripting`, não pelo `run` do `/Scripting/Script<N>`. O KWin 6.6 dá N
  pela quantidade de scripts carregados: com outro script na sessão, o N do nosso podia ser o dele, e o segundo Meta+C não
  escondia nada. O `start` só roda o que ainda não rodou.
- Ela não fica "sempre por cima": taparia a janela em que você aprova um pedido do Claude.
- Konsole e `gros ask` rodam em escopo próprio do systemd: se o plasmashell reiniciar, ou se faltar RAM, a conversa e a
  sessão não caem juntas.
- "Abrir no Operador" (KRunner) abre uma janela à parte: não dá para digitar numa conversa em andamento sem ligar o D-Bus
  sensível do Konsole.
- Conversa terminada: o próximo Meta+C abre outra e oferece continuar (`gros claude --continuar`).

## 5. Painel e sombra
`painel.opacity = "opaque"` no `layout.js`. A sombra é da decoração Breeze, não do painel: `ShadowSize=ShadowSmall` em
`/etc/xdg/breezerc` (gros-desktop). No `layout.js` ela seria gravada na pasta do usuário, depois de o KWin já ter lido.

## 6. Prova
- `tests/test_widgets.py`: o QML de verdade contra um Plasma de mentira. `tests/test_krunner.py`: programas falsos e D-Bus real.
- `tests/widgets-chroot.sh` (root): Plasma 6.6 sem tela, com KWin, KRunner, Konsole e plasmashell reais e um Claude falso.
  Cobre o pedido intacto até o Claude, o Meta+C escondendo e mostrando a mesma conversa com outro script carregado no KWin,
  a luz do Modo ROS em até 2 s e nenhum processo do agente com o painel fechado.
- **Falta na VM:** a tecla Meta+C e o painel fechado numa sessão de verdade (`lab/vbox/caso-agente.py --secoes canais,painel`),
  a janela de senha do `pkexec` e a resposta do `gros ask` na notificação.
