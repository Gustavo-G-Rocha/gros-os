# ADR 0028 — Temas dos aplicativos saindo dos tokens

- **Data:** 22/12/2026 · **Estado:** aceito (falta a VM: troca de tema com os programas abertos)

## Decisão

Tudo sai do `distro.conf`: `theme/gerar.py` chama `theme/aplicativos.py`, que escreve em `theme/saida/aplicativos/`, e
`packages/gros-theme/montar.d/aplicativos.sh` põe cada arquivo onde o programa lê. A geração falha se um par de cores
ficar abaixo do mínimo.

| Programa | Como | Como acompanha a troca |
|---|---|---|
| VS Code | extensão `gros-tema` em `/usr/share/code/resources/app/extensions/`; os padrões vêm em `configurationDefaults` | na hora, sozinho (`window.autoDetectColorScheme`) |
| Kate, KWrite | dois temas do KSyntaxHighlighting | na hora: o editor escolhe o tema cujo fundo e seleção são os do esquema do Plasma |
| Konsole | esquema `GROS`, usado pelos quatro perfis | `gros-tema-apps.path` do systemd percebe a gravação do `kdeglobals`; `_tema_apps.py seguir` troca o esquema e relê as janelas |
| RViz | fundo e grade trocados no `.rviz` ao abrir | ao abrir |
| Gazebo | `gui.config` instalado, com as nossas cores, passado por `--gui-config` | ao abrir |
| Firefox | tema claro+escuro instalado pelo `gros.cfg` (autoconfig) em `/usr/lib/firefox` | na hora, sozinho |
| Flatpak | leitura de `kdeglobals`, `gtk-3.0` e `gtk-4.0` do usuário, para todos | depende de cada programa |

## Cores

- **Tokens novos**, porque no tema claro o âmbar só serve de preenchimento: `contorno` (contorno fino, de foco ou de mouse
  em cima), `aviso` (texto de alerta) e `link_visitado`. Isso conserta o `DecorationHover` claro.
- `texto_secundario` do tema claro foi de `#6A6A68` para `#626260`: sobre botão dava 4,15:1, agora 4,67:1.
- As 32 cores do terminal ficam em `[terminal.escuro]` e `[terminal.claro]`; valor que é nome de token acompanha o token.
  O destaque de código do Kate e do VS Code usa a mesma paleta.

## Por quê assim

- **Konsole: esquema e não perfil.** O Konsole guarda em memória o esquema enquanto algum terminal o usa, e um perfil do
  usuário com o mesmo nome não substitui o padrão do sistema. Já o esquema em `~/.local/share/konsole` vale sobre o do
  pacote. Para reler, cada terminal passa pelo perfil fixo do tema novo e volta ao seu, pelo D-Bus. Só entram os perfis
  que usam o esquema `GROS`. Preço: o zoom de letra feito com Ctrl++ volta ao do perfil na troca. Quem quer cor fixa usa
  "GROS Escuro" ou "GROS Claro"; quem editar o esquema `GROS` no Konsole fica com o dele, que não é mais trocado.
- **Um caminho só no `.path`:** o systemd 259 perde a mudança de um arquivo quando a unidade vigia também outro que ainda
  não existe (visto na forja, em toda repetição). O `kdeglobals` do usuário basta: o Plasma grava as cores nele em toda troca.
- **Cor da aba:** o Konsole só pinta a primeira aba depois que a janela recebe o foco. É do Konsole; no uso normal não se vê.
- **RViz pelo menu** grava no `~/.rviz2/default.rviz`; uma cópia temporária perderia o que o usuário salvasse. O arquivo
  nosso leva uma marca na primeira linha, que some quando o RViz salva; dali em diante é do usuário. Os `.rviz` que o
  `gros sim` e o duplo-clique abrem são cópias da execução.
- **Gazebo:** parte do `gui.config` instalado, então as peças da janela são sempre as daquela versão. Se o de
  `~/.gz/sim/` for diferente do instalado, é do usuário e vale o dele. Efeito colateral aceito: se uma atualização mudar
  o arquivo padrão, a cópia antiga parece escolha do usuário e o Gazebo abre sem o tema; apagar a cópia resolve. O padrão
  do Gazebo não tem grade, e não acrescentamos. O fundo da cena só vale em mundo sem `<scene>`
  (o do mundo ganha) e é escrito em luz linear: o Gazebo aplica a curva do sRGB ao mostrar (0.8 no arquivo sai 231 na tela).
- **Firefox:** tema solto precisa de assinatura da Mozilla. Como tema embutido, instalado pelo autoconfig, não precisa.
  É oferecido uma vez por perfil (`gros.tema.oferecido`) e só a quem está no tema padrão; depois a escolha é do usuário.
  O autoconfig pede `general.config.sandbox_enabled=false`: vale só para o `gros.cfg`, que é do root. Os arquivos são do
  `gros-theme`, então a atualização do Firefox não os apaga. Política (`/etc/firefox/policies`) foi rejeitada: mostra
  "gerenciado pela sua organização". Qualquer erro no `gros.cfg` é engolido, porque um erro ali impede o Firefox de abrir.
- **Flatpak:** a permissão entra só na primeira instalação do `gros-desktop`; quem a tirar não a vê voltar.

## Desligar

- Konsole: `systemctl --user mask gros-tema-apps.path gros-tema-apps.service`
- Firefox e VS Code: escolher outro tema no próprio programa
- Flatpak: `sudo flatpak override --reset`

## Prova

`tests/test_temas_apps.py` (trocar um token muda cada programa; cópias, marcas e arquivos do usuário) e
`tests/temas-apps.sh PARTE [PASTA]`, que abre o programa de verdade numa tela virtual, nos dois temas, e conta os pixels
de cada cor. As partes `konsole`, `kate`, `vscode`, `firefox` e `flatpak` instalam pacotes: só em máquina descartável. A
`ros` usa o ROS que já estiver instalado.
