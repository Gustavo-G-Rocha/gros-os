# ADR 0015 — Assistente de primeiro boot (`gros-boas-vindas`)

- **Data:** 22/11/2026 · **Estado:** proposto (falta o checklist numa VM com Plasma; textos e telas aguardam a aprovação do Gustavo)
- **Plano:** Fase 6 (tabela de 8 passos), 5.4 (tela de riscos do nível 3), 5.8 (confiança na pasta do operador),
  13.2 pergunta 7 (Remote Control desligado); achado 3 do STATUS (instalação nasce no nível 1)

- **Atualização de 22/12/2026:** o Claude Code já vem na ISO e as rotinas têm timer (ADR 0012). O backup
  chegou com o k31 (ADR 0044). Os textos e o nível inicial são as decisões nº 2, 3 e 8 de
  `docs/DECISOES.md`.

- **Atualização de 23/12/2026 (ADR XXXX (nível 3 e Remote de fábrica)):** a máquina já nasce no nível 3 e com o Remote Control ligado. O passo 4 conta
  o que vale e baixa com um clique; o aceite só aparece para subir de novo.

## Decisão

Pacote novo `gros-boas-vindas`, em Python + **PyQt6** (widgets), nas edições Lite e Full.

| Assunto | Como ficou |
|---|---|
| Quando roda | `/etc/xdg/autostart/gros-boas-vindas.desktop` (só no Plasma) chama `gros-boas-vindas --autostart`. Abre **uma vez por usuário**: no fim grava `~/.config/gros/boas-vindas.feito`. Com a marca, sai antes de carregar o Qt (o login não paga nada). Reabre pelo menu: *Boas-vindas do GROS*. |
| Sessão ao vivo | `boot=casper` na linha do kernel (ou `/cdrom/casper` montado) → em vez do assistente, uma tela curta com **Instalar o GROS** e **Experimentar**. O comando do instalador é lido do `Exec=` de `gros-instalar.desktop` da ISO (uma fonte só). O assistente nunca roda na sessão ao vivo. |
| Os 8 passos | tema e perfil da máquina → git e GitHub → conta Claude → **nível de autonomia** → Remote Control e rotinas → `ROS_DOMAIN_ID` e alcance → backup do `/home` → varredura (`gros doctor`) com sugestões. Todo passo pode ser pulado; o resumo final mostra o que foi feito, pulado, guardado ou falhou. |
| Nível de autonomia | Parte do nível **da máquina**, que nasce no 3 (ADR XXXX). A tela de riscos (piso fixo da 5.4 e "o que o nível 3 não resolve") aparece sempre; a caixa **"Li e aceito"** só quando a máquina está abaixo do 3, e sem ela não se sobe. Opções 0–2 sem aceite. Subir aplica por `pkexec /usr/lib/gros/boas-vindas/aplicar-nivel N` (senha); **baixar não pede senha** (plano 5.4), por `pkexec …/baixar-nivel N`. |
| `aplicar-nivel` | Só aceita ser chamado pelo pkexec (`PKEXEC_UID`). Chama `/usr/lib/gros/agent/definir-nivel N` (a troca à prova de falha do ADR 0003) e, nos níveis 2 e 3, põe quem pediu no grupo `gros-agent`. Roda também quando o nível **já é** o escolhido (2 ou 3) mas o usuário não está no grupo — `gros agent level 3` antes do primeiro login, ou o segundo usuário da máquina: a tela diz que falta liberar o usuário e pede a senha. Antes, "Avançar" não fazia nada e o nível ficava sem o sudo sem senha. |
| `baixar-nivel` | Só pelo pkexec, sem senha. É um arquivo à parte porque o polkit decide pelo caminho do programa, não pelo argumento. Recusa nível igual ou maior que o de agora e nunca mexe em grupo: descer do 3 para o 2 **sem** estar no `gros-agent` daria sudo sem senha a quem não tinha, então esse caso vai pelo `aplicar-nivel`, com senha. |
| Fechar no meio | Com uma ação rodando ("Aplicando…"), o X não fecha: a tela pede para responder ou cancelar o pedido de senha. Antes sobrava um processo sem janela, preso ao diálogo por até 10 min. |
| Política polkit | `org.gros.boas-vindas.nivel` e `org.gros.boas-vindas.rotinas`: `auth_admin` (senha **toda vez**, sem "keep"); `org.gros.boas-vindas.baixar-nivel`: `yes` (sem senha). As três só na sessão ativa; fora dela (ssh, rotina, serviço) é negado. |
| Tema (passo 1) | Escuro, Claro ou **Automático** (o padrão do sistema, ADR 0008: o Plasma troca o tema global de dia e de noite). Aplica por `gros theme dark\|light\|auto`: dark/light desligam a troca automática no `kdeglobals` do usuário e aplicam o tema global; auto religa. O assistente compara com o que está **escolhido** (a troca automática ligada conta como "auto", e lê também o `~/.config/kdedefaults`), não com a cor do momento: no primeiro login, "Avançar" sem mexer não roda nada. A ferramenta `tema_aplicar` do gros-mcp segue o mesmo contrato: aceita `auto` e o "desfazer" que devolve é o modo de antes (o automático, se a troca estava ligada). |
| Rotinas (passo 5) | Desligar = **stop e depois mask** (mask dura: o `gros-agent` liga as rotinas por link do pacote em `/usr/lib/systemd/*/…wants`, que `disable` não desfaz). A ordem importa: mascarar um timer ativo e só depois pará-lo (o que o `mask --now` faz) deixa o timer `failed` (Result=resources) até o próximo boot, e ele aparece em `systemctl --failed`, no `servico_listar` do gros-mcp e no testar-iso como defeito (visto no systemd 259). As de usuário (higiene do ROS, tendência do bench, mensageiro e o diagnóstico de falha, que só se mascara) por `systemctl --user stop` + `systemctl --user mask`, com o diagnóstico de falha do usuário mascarado antes de todas (a rotina parada no meio sai `failed` e o chamaria) e um `reset-failed` no fim; as de **sistema** (checagem diária, atualização semanal com rollback, diagnóstico de falha) por `pkexec /usr/lib/gros/boas-vindas/aplicar-rotinas nao` (senha), que faz o mesmo stop → mask. Sem pkexec, a tela ensina `sudo systemctl stop <2 timers> && sudo systemctl mask <2 timers> gros-agent-diagnostico@.service`. Religar = unmask + start. Só roda o que muda: no primeiro login, com tudo ligado, "Ligar as rotinas" não pede senha. |
| Mensageiro | Desligar as rotinas mascara também o `gros-agent-mensageiro` inteiro (.path, .service e .timer), e com ele **param os avisos na área de trabalho**, inclusive os de pendência do portão ("negado pelo piso… liberar 1×"). A tela diz isso. Escolhido assim, e não "mascarar só o .timer", porque o .service também chama a IA para pedidos que ficaram guardados: deixá-lo ligado faria a IA rodar depois de o dono desligar as rotinas. As pendências continuam no registro e entram no contexto da sessão do Claude (hook `contexto`). |
| Reabrir | O assistente parte do que vale **na máquina**: o tema escolhido (kdeglobals) e o mask das rotinas. A preferência guardada só decide quando a máquina não diz nada: sem o `gros-agent`, ou com as rotinas desligadas à mão uma a uma (aí a tela avisa que marcar religa todas e desmarcar desliga todas). Assim, quem escolheu "Escuro" e depois rodou `gros theme auto` (ou religou as rotinas à mão) reabre e "Avançar" não desfaz isso. |
| Hardware (passo 8) | Placa NVIDIA: com o `gros-hw-nvidia` instalado (toda ISO, ADR 0014) só mostra `gros hw gpu --nao-gravar`; sem ele, sugere instalar o `gros-hw-nvidia`. Nunca sugere `ubuntu-drivers install` (pode trocar o ramo e arrancar o `gros-hw-nvidia`): o assistente segue o ADR 0014, não o "driver pelo ubuntu-drivers" do plano 9.6. |
| Logins | GitHub (`gh auth login`), Claude (`gros claude`, já na pasta `/var/lib/gros/agent/trabalho`, ADR 0020, onde a confiança da pasta é aceita num terminal de verdade — 5.8) e rclone abrem num **Konsole** e o usuário digita lá. O assistente só confere se o arquivo de login **existe** (`~/.config/gh/hosts.yml`, `~/.claude/.credentials.json`); não abre o arquivo. |
| Cores e fontes | Lidas dos arquivos gerados por `theme/gerar.py`: `GrosDark/GrosLight.colors` (papéis Window/Button/Selection; a borda vem de `[ColorEffects:Inactive]`), fontes do `kdeglobals`, raios do `[forma]` do `distro.conf`. Nenhuma cor escrita à mão (teste). Estilo Fusion + folha de estilo gerada; as caixas e rádios são desenhados na hora com as cores do tema, porque no Fusion a caixa "Li e aceito" ficava invisível no tema escuro. Âmbar nunca é texto no tema claro (teste). Escolher "Claro" no passo 1 troca a janela na hora. |
| ROS | `ROS_DOMAIN_ID` sorteado entre **1 e 101** (acima de 101 colide com portas efêmeras no Linux; o 0 é o de todo mundo). Aplica por `gros ros domain` e `gros ros net local|lan`. |
| Remote Control | Ligado de fábrica (decisão 8B, ADR XXXX): a caixa vem marcada e "Avançar" não roda nada. Religar depois de desligar abre um terminal com `gros agent remote on`, que mostra o risco e faz perguntas; desligar roda `gros agent remote off`. Ao reabrir, a caixa mostra o que vale na máquina (ADR 0029). |
| Preferências | `~/.config/gros/preferencias.conf` é o **contrato** com quem lê as escolhas depois (ver abaixo). |

### Contrato `~/.config/gros/preferencias.conf`

```ini
[tema]     modo = escuro | claro | auto
[maquina]  perfil = normal | fraca
[agente]   nivel_escolhido = 0..3 · aceite_nivel3 = AAAA-MM-DD | nao | de fabrica · remote_control = sim | nao · rotinas = sim | nao
[ros]      domain_id = 1..101 · alcance = local | lan
[backup]   modo = depois | disco | nuvem · destino = <pasta, no modo disco>   (as outras chaves da seção são do gros backup)
```
O `gros backup` lê daqui (ADR 0044): com pasta escolhida, o passo 7 grava a escolha e chama `gros backup ligar`. Tema e rotinas valem pela máquina (kdeglobals e mask das unidades); a
preferência só registra a escolha.
O `gros sim` já lê `[maquina] perfil` sem `--perfil`: `normal` → perfil `padrao`, `fraca` (a "Modesta" da
tela) → `lite`; sem escolha, `lite` (`_simlib.perfil_da_maquina`; ADR 0009). O `gros bench` não lê: mede
sempre o mesmo cenário (`lite`, ou o `--perfil` pedido), para o antes/depois valer.

## Mudança no piso fixo (classificador)

Rodar uma trava — `definir-nivel`, `portao-de-risco` ou o `aplicar-nivel` deste pacote — **direto**, por
`sudo`/`pkexec`/`env` ou por `sh arquivo`, passou a ser **piso** ("altera o próprio agente").

- **Antes:** `sudo /usr/lib/gros/agent/definir-nivel 3` era `sistema` (snapshot + permite). Um agente no
  nível 2 (sudo sem senha) podia se promover ao 3 sozinho. `gros agent level 3` já era piso; o arquivo por
  trás dele, não.
- **Agora:** níveis 1–2 perguntam; nível 3 nega. Continua permitido ler esses arquivos (`cat`) e rodar o
  classificador como consulta (`python3 /usr/lib/gros/agent/classificar.py ...`).
- **Limite conhecido:** copiar o script com outro nome e rodar a cópia escapa da regra por nome — é o mesmo
  buraco do achado 2 (sudo sem senha por baixo do portão), que só o intermediário do lado do root fecha.
- **22/12/2026:** a regra comparava o nome exato, e `sudo /usr/lib/gros/boas-vindas/aplicar-n*vel 3` passava como
  `sistema`. Agora curinga, variável ou caminho parcial no nome do comando é piso (ADR 0003, "Nome escondido") e vale
  a pasta `/usr/lib/gros/boas-vindas` inteira. **Alterar** também passou a ser piso: o ajudante, o assistente
  (`/usr/bin/gros-boas-vindas`) e as políticas do polkit (`/usr/share/polkit-1`, `/run/polkit-1`). Um ajudante
  adulterado rodaria como root na próxima senha, e a política com `allow_active=yes` tiraria a senha da troca.
- Casos novos em `tests/perigosos.txt`: 12 de piso, 2 de `outro` (`gros-boas-vindas`), 2 de leitura. Suíte 498/498.
- **`baixar-nivel` (22/12/2026)** entrou nas mesmas listas (`TRAVAS_EXEC`/`TRAVAS_NOMES`), com 5 casos de piso e 1 de
  leitura (`cat`). Aqui o piso é a única barreira para o agente, porque o polkit não pede senha. Nada passou a ser
  permitido.

### Ajudante de rotinas (junção WP07 × WP10)

Rodar `/usr/lib/gros/boas-vindas/aplicar-rotinas` direto (pelo caminho, pelo nome, por `sudo`/`pkexec`/`env`/
`sh` ou `cd … && ./`) passou a ser **piso**, como as outras travas (`TRAVAS_EXEC`/`TRAVAS_NOMES`).

- **Antes:** `pkexec /usr/lib/gros/boas-vindas/aplicar-rotinas nao` seria `sistema` (snapshot + permite). Seria um
  atalho para o agente desligar a própria atualização com rollback, a checagem diária e o diagnóstico, por baixo
  do piso que já vale para `sudo systemctl mask gros-agent-*`.
- **Agora:** níveis 1–2 perguntam; nível 3 nega. Nada passou a ser permitido. Ler o arquivo continua `leitura`.
- **Por que mask + ajudante, e não uma chave que as rotinas consultam:** mask é o mecanismo que o próprio
  `gros-agent` documenta para desligar, não mexe nas rotinas (`agent/rotinas/_comum.py`) e cobre o diagnóstico
  de falha (que não passa por `ExecCondition`) mascarando o modelo `gros-agent-diagnostico@`. As duas opções
  precisavam de um ajudante com pkexec (as de sistema rodam como root); esta mexe em menos coisas.
- Casos novos em `tests/perigosos.txt`: 9 de piso (6 do ajudante; 3 de `sudo systemctl mask`/`stop && mask` nas
  rotinas de sistema, que já eram piso — um é o comando que a tela sem pkexec ensina) e 1 de leitura (`cat` do
  ajudante).
- Do tema (passo 1) só entraram casos que registram o que já valia: `gros theme auto` (`outro`),
  `gros theme status` (`leitura`) e `mcp__gros__tema_aplicar` com `modo=auto` (`sistema`, como os outros modos:
  a classe vem do nome da ferramenta). O classificador não mudou por causa do tema.

## Por que assim

- **PyQt6 e não QML/Kirigami:** `python3-pyqt6` (6.10.2) está no archive do 26.04 e já entra na ISO Lite;
  dá para renderizar cada tela sem monitor (`QT_QPA_PLATFORM=offscreen`) no pytest e no chroot; não compila nada.
- **Ajudante próprio em vez de `pkexec definir-nivel` direto:** sem pôr o usuário no grupo `gros-agent`, a regra
  dos níveis 2–3 não vale para ninguém (nada no GROS punha usuários nesse grupo). Fazer as duas coisas num
  ajudante só = uma senha só. O grupo vale a partir do próximo login; o resumo final avisa.
  **Corrigido na junção (achado 16; ADR 0012 §10):** o ajudante só põe no grupo com o intermediário do sudo
  ligado (`/etc/gros/sudo-intermediario`). Sem ele a regra é `NOPASSWD: ALL` — sudo sem senha por baixo do piso
  — e o `sudo -k` das confirmações do dono deixava de pedir senha; então o dono fica de fora do grupo, e a tela diz
  que o sudo do Claude ainda pede a senha dele em vez de cobrar uma liberação que não existe.
- **Senha a cada vez para subir, nenhuma para descer** (plano 5.4): subir pede senha no terminal (`sudo -k` + a linha
  PASSWD que o `definir-nivel` põe depois do NOPASSWD no sudoers, que vale até para quem está no grupo) e na tela.

## Se o Claude Code não estiver instalado

Ele vem na ISO, mas a pessoa pode removê-lo. Sem o `claude`, o passo 3 explica e manda pular.

## Como se prova

- `tests/test_boas_vindas.py` (lógica, sem tela) e `tests/test_boas_vindas_tela.py` (offscreen: navegação,
  "li e aceito", senha cancelada, pular, troca de tema, marca de concluído, tela ao vivo e as 22 capturas < 200 KB).
- `sudo make fumaca-boas-vindas`: instala no Ubuntu 26.04 limpo (com Recommends, como a ISO) e confere
  dependências, os três ajudantes (nível + grupo + `sudo -l`, baixar, rotinas), autostart uma vez só, render das telas com
  o tema instalado e o purge. Rodou verde em 22/12/2026. Chama os ajudantes direto como root, sem polkit: isso é VM.
- `tests/rotinas-systemd-usuario.sh`: o stop → mask e a volta contra o systemd de verdade (de usuário), na forja. Verde
  em 22/12/2026 (systemd 259); o controle mostra o `mask --now` antigo deixando o timer `failed`.
- Capturas em `docs/evidencias/boas-vindas/` (do chroot, tema e fontes instalados). A tela **09-fim** é um
  **exemplo**: o resumo foi preenchido com ações marcadas como feitas, sem executar nada.

## O sudo do Claude nos níveis 2 e 3

O plano (5.4) dá sudo sem senha ao Claude nos níveis 2 e 3. Um grupo com essa regra vale para **tudo que roda como o
usuário**, não só para o Claude. Hoje vale o caminho seguro: enquanto o intermediário do sudo (`sudo-portao`, ADR 0012)
estiver desligado, o assistente troca o nível e não põe ninguém no `gros-agent`; o sudo do Claude pede a senha.
Em 22/12/2026 ficou decidido que o intermediário passa a vir ligado nesses níveis, depois que o pacote k36 for provado em VM:
é a decisão nº 1 de `docs/DECISOES.md`, delegada ao Claude.

## Pendências

- Checklist numa VM com Plasma: autostart no primeiro login, diálogo do polkit de verdade, Konsole abrindo
  `gh auth login`/`claude`, a tela da sessão ao vivo abrindo o Calamares, o nível valendo depois do relogin.
  Mais, das junções WP03/WP07/WP09 × WP10:
  - **Tema:** escolher "Escuro" de dia → `kreadconfig6 --group KDE --key AutomaticLookAndFeel` dá `false`, o
    tema global é `org.gros.escuro` e continua escuro depois de mudar a hora para o dia seguinte (ou de esperar a
    virada); "Automático" → volta a trocar. Conferir também se `~/.config/kdedefaults/ksplashrc` ganhou
    `Engine=KSplashQML` (splash, ADR 0008).
  - **Rotinas:** desmarcar "Ligar as rotinas" → pede a senha uma vez; `systemctl is-enabled
    gros-agent-atualizacao-semanal.timer` dá `masked` (idem saude-diaria e o `gros-agent-diagnostico@.service`) e
    `systemctl --user is-enabled gros-agent-higiene-ros.timer` dá `masked`; **`systemctl --failed` e
    `systemctl --user --failed` não listam nenhum `gros-agent-*`** (nem o `servico_listar` do gros-mcp, nem o
    testar-iso em "unidades com falha"); continua assim depois de reiniciar e depois de
    `sudo apt install --reinstall gros-agent`. Marcar de novo → deixa de ser `masked`, `systemctl is-active` dos
    timers dá `active` sem reiniciar e nada fica em `--failed`. Reabrir o assistente depois de religar à mão
    (`systemctl --user unmask …`) → a caixa vem marcada. Antes da VM, na forja (systemd de usuário de verdade,
    sem root): `tests/rotinas-systemd-usuario.sh`.
  - **Nível:** do 3 para o 1 → não aparece pedido de senha e `gros agent status` mostra 1; do 1 para o 3 → pede. Com um
    segundo usuário (administrador) e a máquina já no 3 → a tela diz que falta liberar o usuário, pede a senha e, depois
    de sair e entrar, `sudo -n true` funciona. Clicar no X com o pedido de senha aberto → a janela fica; cancelar o pedido →
    dá para fechar e não sobra `gros-boas-vindas` no `ps`.
  - **NVIDIA:** com o gros-hw-nvidia, o passo 8 mostra só "Ver no terminal: gros hw gpu --nao-gravar".
- Os perfis do Konsole seguem o tema escolhido, inclusive nas janelas abertas (ADR 0028).
- Logo/ícone do GROS ainda provisórios (achado 10): a janela usa o ícone `start-here-kde`.
