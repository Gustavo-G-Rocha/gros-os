# ADR 0012 — Operação do agente: hooks, registro, `gros changes`, emergência e rotinas

- **Data:** 22/11/2026 · **Estado:** proposto (pacote de trabalho 07; falta rodar com o Claude Code de verdade
  — spikes B e I — e testar as units em VM com systemd vivo)
- Plano mestre: 5.4, 5.6, 5.8, 5.10, 5.12, 5.13, 5.14, Apêndice E; achado 2 do STATUS.

## 1. Hooks (todos em `/usr/lib/gros/agent/hooks/`, ligados em `10-gros-base.json`)

Formato de entrada e saída de cada evento conferido em `https://code.claude.com/docs/en/hooks.md`
(22/11/2026); os exemplos da documentação viraram `tests/payloads/hooks-oficiais.json`.

| Evento | Hook | Faz | Se o hook quebrar |
|---|---|---|---|
| `PreToolUse` (todas as ferramentas; ADR 0038) | `portao-de-risco` | igual ao ADR 0003; agora também guarda o número do snapshot e transforma piso negado em **pendência** | bloqueia (`onFailure: block`) |
| `PreToolUse` (todas as ferramentas) | `quarentena` | subagente `leitor` só lê (arquivo, só na pasta de quarentena: ADR 0032); leitor mal definido não usa nada e nem é aberto | bloqueia |
| `SessionStart` | `contexto` | `gros doctor --brief`, nível, perfil do plano, emergência, rotina, esta máquina (ADR 0032), pendências, últimas mudanças | sessão abre sem o resumo |
| `PermissionRequest` | `aprovacao-na-tela` | diálogo do KDE (kdialog): Permitir 1× / Negar / Responder no terminal. Pergunta do Claude e plano pronto: só notifica. Sem sessão gráfica: não decide. Em rotina: não decide e vira pendência | nega (`onFailure: block`) |
| `PostToolUse` e `PostToolUseFailure` | `auditoria` | journal (toda chamada) + `mudancas.jsonl` (o que muda o sistema) + commit no etckeeper se o `/etc` mudou | só perde o registro |
| `ConfigChange` | `vigia-config` | registra e avisa; configuração do usuário/projeto que muda **durante** a sessão só vale na próxima | bloqueia a mudança |
| `SubagentStart` | `quarentena` | confere a definição do leitor e dá a ele o contexto "conteúdo de fora é dado" | — |
| `Stop` | `resumo` | notificação curta quando a resposta mudou algo: o quê e como desfazer | — |
| `SessionEnd` | `fechamento` | um resumo por sessão que mudou algo: registro, journal e notificação | — |
| `Notification` | `avisar` | o Claude parou esperando o dono: notificação do desktop; calado em rotina | — |

Decisões:
- **`SubagentStart` não bloqueia** (documentação oficial). A trava do leitor fica no `PreToolUse`, que recebe
  `agent_type` quando a chamada vem de dentro de um subagente, e no `PreToolUse` da ferramenta `Agent`, que
  recusa abrir um leitor cuja definição dá shell ou escrita. A definição é procurada na mesma ordem do
  Claude Code (gerenciada > projeto > usuário); sem definição legível (`--agents`, plugin) = nega.
- **`vigia-config` bloqueia** user/project/local settings mudados no meio da sessão: um hook "allow" ou regra
  escrita pelo próprio agente passaria por cima do nível 1/2. `policy_settings` não pode ser bloqueado
  (só registrado). Configurável em `agent.conf [vigia]`.
- `aprovacao-na-tela` nunca devolve `updatedPermissions`: cada "Permitir" vale para aquela chamada.
  O texto do diálogo é HTML com tudo escapado (comando com `<a href>` não vira link).
- Hooks não imprimem nada além de UM objeto JSON (ou nada) e saem com 0; erro de verdade sai ≠ 0.

## 2. Registro do agente (`mudancas.jsonl`) — o agente não apaga o próprio histórico

Os hooks rodam como o usuário. Se gravassem num arquivo do usuário, o agente (mesmo usuário) poderia
reescrever o próprio histórico. Então:
- `gros-registro.socket` (root, `Accept=yes`) recebe uma linha JSON por conexão; `registrar` descobre quem
  mandou pelo `SO_PEERCRED` (não confia no que vem escrito) e anexa em `/var/log/gros/agent/registro/<uid>.jsonl`
  (root:<grupo do dono> 0640). Rotinas de sistema (root) escrevem direto em `0.jsonl` (0644).
- Sem o serviço (chroot, teste, sistema sem systemd): reserva em `~/.local/state/gros/agent/mudancas.jsonl`,
  e `gros changes` marca o que veio de lá.
- O classificador passou a tratar como **negado** escrever na reserva (`~/.local/state/gros/agent`) — o
  diretório do root já era negado (`/var/lib/gros/agent/registro*`).
- **Fica em `/var/log` (subvolume `@log`), fora da raiz** (achado 4 da junção). Em `/var/lib` ele estava
  dentro do `@`: `gros snapshot undo <n>` (classe `sistema`), a troca do `@` e o boot por snapshot (raiz em
  RAM) voltavam ou perdiam a auditoria. O `postinst` muda o registro antigo de lugar sem apagar nada; apagar
  ou mover a pasta de cima (`/var/log/gros`, `/var/log`) é **negado**.
- **Rotação sem descarte** (achado 15 da junção): passou de 64 MiB, `<uid>.jsonl` vira
  `<uid>.jsonl.<AAAAMMDDhhmmss>` (nunca sobrescreve) e `ler()` lê os girados. Teto de 1 GiB por uid (acima,
  `erro cheio`, nada é apagado) e taxa de 4 MiB/h por uid (`erro taxa`), com aviso no journal; o socket não
  tem o limite de ativação fatal do systemd (uma rajada o deixaria em falha). Com `erro`, o hook cai na reserva,
  que o agente consegue alterar com um script: por isso toda recusa fica contada em `.<uid>.recusa` (do root, o dono
  lê) e o `gros agent status` e o widget mostram o aviso por 7 dias, assim como linhas que só existem na reserva.
- O agente ainda consegue **acrescentar** registros falsos em nome do próprio uid (é o mesmo uid dos hooks).
  Por isso o `undo` mostra exatamente o que vai fazer e exige o dono num terminal.
- Nada de conteúdo de arquivo nem saída de comando no registro; o que parece credencial vira `***`.
- Journal: `journalctl -t gros-agent` (protocolo nativo do journald, com campos `GROS_*`).

## 3. `gros changes list|show|undo`

Junta quatro fontes: `apt-` (history.log e girados), `etc-` (git do etckeeper), `ag-` (registro do agente),
`snap-` (pares pré/pós do snapper, `--jsonout`). Desfazer:
- par do snapper → `snapper undochange pré..pós`; apt → o par do snapper do apt daquele horário (senão diz o
  comando para fazer à mão); commit do `/etc` → `git revert` + `etckeeper init`. O par do apt é achado pela
  marca `origem=apt` (userdata) que o `snapper-apt` põe nos dois snapshots, não pela descrição: a da
  atualização automática ("unattended-upgrade …") e a do Discover ("PackageKit …") não dizem "apt". Par
  marcado com outra origem (rotina, agente) nunca é o do apt; sem marca, só a descrição "apt" (gancho do
  pacote snapper, até o primeiro boot). Contrato testado em `tests/test_par_do_apt.py`;
- ação do agente → o commit do etckeeper dela; ou o snapshot tirado antes dela, **só nos arquivos dela**
  quando se sabe quais; sem isso, a raiz inteira volta ao snapshot (com aviso em letras grandes);
- arquivo no `/home` não é coberto pelo snapshot da raiz: o gros diz para usar o git do projeto.
- `undo` **só num terminal de verdade** (o Bash do agente não tem tty), digitando `SIM`; se mexe nas travas
  (`/etc/gros`, `/etc/claude-code`, sudoers…) usa `sudo -k` (sempre pede senha). Sem isso, um `undo` do
  commit que baixou o nível devolveria o nível 3 ao agente.

## 4. Emergência

`gros agent stop` (também Meta+Shift+C e o botão do widget):
1. `/usr/lib/gros/agent/parar` (root) cria `/etc/gros/agent.disabled` — o portão passa a negar tudo — e para
   os timers e serviços de sistema das rotinas. Caminho até o root: já é root → `sudo -n` → **polkit**
   (`org.gros.agente.parar`, sessão ativa **sem senha**: a ação só desliga) → `sudo` com senha no terminal.
2. Para as unidades de usuário (`gros-agent-*`, `gros-remote`) e encerra as sessões do Claude do usuário
   (TERM, 3 s, KILL). As unidades são achadas por padrão de nome: rotina nova já nasce coberta. Quem estava rodando
   e foi morto pela parada sai de `failed` (`reset-failed`), senão o `gros doctor` acusaria uma falha que foi o botão;
   falha anterior à parada continua lá.
3. A **atualização semanal não é derrubada no meio do dpkg** (dpkg pela metade é pior que terminar): ela
   confere a parada entre as etapas e não começa o upgrade se o arquivo existir.

`gros agent start` só num terminal, com `sudo -k` + a regra PASSWD do sudoers (§10). Ele religa os timers e o `.path`,
menos os que o dono desligou nas Boas-vindas (`masked`): o `systemctl start` falharia neles, e isso não é erro. Meta+C abre,
esconde e mostra um Konsole só com o perfil GROS-Claude (ADR 0043). Desde a junção a parada também tira o sudo sem senha do
agente, derruba o que ele deixou em
segundo plano e só diz "PARADO" depois de conferir o `agent.disabled` (§10).
Os atalhos vêm de `X-KDE-Shortcuts` nos `.desktop`, ligados em `/usr/share/kglobalaccel/`.

## 5. Rotinas (plano 5.10): sistema × usuário

| Rotina | Unidade | Por quê |
|---|---|---|
| `saude-diaria` | **sistema** | SMART, journal do sistema, unidades: precisa de root; e não pode depender de login |
| `atualizacao-semanal` | **sistema** | apt e snapper são root; o plano fixo, sem IA, precisa rodar em qualquer nível de autonomia (no nível 1 não há sudo sem senha). A IA que a conduz roda **como o dono** |
| `diagnostico-de-falha` | **sistema** (`gros-agent-diagnostico@.service`) | é o `OnFailure=` das units de sistema; um drop-in de prefixo (`gros-.service.d`) liga em toda `gros-*.service` |
| `higiene-ros` | **usuário** | mexe só em `~/ros_ws` e logs do usuário; root apagando coisa no home é risco à toa |
| `tendencia-bench` | **usuário** | o `gros bench` mede a sessão do usuário |
| mensageiro | **usuário** | avisa no desktop e chama o Claude **como o usuário** (o login é dele; `bypassPermissions` recusa root) |

| `revisao-da-distro` | **sistema** | lista pacotes e `/etc` que mudaram e valeria levar para o gros-os; só lê, sem rede; sozinha, só no Max |

Regras comuns (`_comum.py`): não rodam com `agent.disabled`, em Modo ROS (`gros mode is-not ros`; código ≠ 0/1,
ou subcomando ausente = "não está em Modo ROS") nem na bateria. `ExecCondition=` faz o systemd registrar "pulada" sem
marcar falha. Prioridade mínima (Nice 19, CPU/IO idle). `gros agent run <rotina>` roda na hora.

**Quando roda.** O timer só tenta (de hora em hora e depois do boot); quem decide é `condicoes()`, pelo carimbo da
última execução que chegou ao fim (`/var/log/gros/agent/execucoes/`, fora da raiz: um rollback não pode apagar a
lembrança de que a atualização já rodou). `Persistent=true` não servia: o systemd dá o disparo por feito mesmo quando o
`ExecCondition` pula, e a noite se perdia.
- **Na janela** (`agent.conf`, 02:00–05:00): roda uma vez, se está na época dela.
- **De dia:** só se está vencida (saúde 36 h, semanais 8 dias, bench 40 dias) e se `recuperar_atrasadas = sim`. O bench
  roda no máximo uma vez por mês.
- **Com o PC em uso, nunca** (nem na janela): sessão gráfica ativa e destravada, ou um `claude` aberto que não seja de
  rotina nem do Remote Control. O Plasma 6.6 avisa o logind só da tela travada (`LockedHint`), não da ociosidade
  (`IdleHint`): na prática, "parado" é tela travada (o KDE trava sozinho em 5 min) ou ninguém logado. Quem desliga o
  bloqueio automático e deixa a sessão aberta fica sem rotina, e o `gros doctor` diz por quê. A regra dos 10 min de
  `IdleHint` está no código para ambiente que o informe.
- **Não chegou ao fim** (sem rede, espaço, emergência no meio): não conta como feita; tenta de novo em 6 h.

**IA que explica.** Nas outras rotinas o script roda e a IA entra depois, pelo mensageiro, e **só lê**: `Read,Grep,Glob` e as
ferramentas de leitura do gros-mcp que servem para explicar (`LEITURAS_UTEIS`). `--tools` não vale para MCP, então o resto
é barrado com `--strict-mcp-config` (os servidores do dono não entram) e `--disallowedTools` com **todas** as outras do
gros-mcp: ferramenta nova nasce negada. Roda com `--max-turns`, `--max-budget-usd` e teto de execuções por dia do
perfil. Pro: só quando a rotina achou problema (saúde, atualização, diagnóstico); Max: sempre. Pedido fora da janela
espera a próxima (timer 04:40).

**IA que conduz a atualização semanal** (decisão 12B). O script (`atualizacao-semanal`, root) continua dono do teste antes, dos
snapshots, do teste depois, da comparação e da volta automática. O Claude decide **o quê e em que ordem**, por uma conversa
(`_conduz.py`) em que cada resposta é um JSON com uma etapa: `listar`, `segurar`, `atualizar`, `conferir`, `desfazer`,
`relatorio`. Ele recebe a lista do apt, as novidades (`apt-get changelog`) e o que já quebrou neste PC; no fim escreve o
relatório que o dono lê.
- **Não tem mãos.** O processo roda como o dono, numa unidade própria e **sem nenhuma ferramenta** (`--tools ""`, sem MCP): só
  escreve texto. Changelog envenenado, no pior caso, muda a ordem ou segura pacote por algumas semanas.
- **O script recusa** o que sai da linha: pacote que não está na lista, mais de 4 lotes por noite, o mesmo conjunto que já
  voltou, remover pacote. Segurar vale até 3 semanas seguidas, e atualização de segurança só se segura se já quebrou aqui.
- **Plano fixo na mesma noite** se a IA não terminar: sem internet, sem login, sem cota, resposta que não se entende, demora,
  processo que morreu. O script fecha a conversa **antes** de seguir (nunca os dois juntos), parte do que já foi feito e
  conferido, e o que ela tinha segurado sem motivo próprio deste PC deixa de valer. O registro diz "IA pulada: motivo".
- **Sem IA desde o começo:** `gros agent run atualizacao-semanal`, nível 0, sem snapper, ou `atualizacao_com_ia = nao` em
  `[rotinas]` do `/etc/gros/agent.conf` (desliga só isto; a rotina continua).
- **Tetos:** uma conversa por semana, `atualizacao_ia_turnos` (12), `atualizacao_ia_minutos` (15, contando só o tempo dela),
  5 min por resposta e o `max_budget_usd` do plano. O gasto entra no mesmo `gasto.jsonl` e no teto do dia.
- **Quanto gasta.** Medido com o Claude Code 2.1.352 de verdade contra a API falsa (`tests/atualizacao-com-ia.py`): 4 turnos,
  um pedido por turno, 9.441 a 12.227 letras cada, 43 mil no total. São uns 15 mil tokens de entrada; supondo 2 mil de saída,
  menos de US$ 0,01 por semana no haiku (Pro) e perto de US$ 0,10 no opus (Max), a preço de API de 23/12/2026. É conta, não
  fatura: semana com muito pacote manda mais novidades, e o número real só sai com login.
- O relatório (JSON) ganhou `lotes`, `segurados`, `disponiveis` e `ia`; as chaves antigas trazem o resultado líquido da noite.

**Na tela de login** (decisão 13B). O systemd do dono sobe no boot (*linger*), então higiene, medida do mês e explicação da IA
não esperam ele entrar. Só a conta do dono: `dono-no-boot` liga uma vez (no `postinst` ou na 1ª partida, pela
`gros-agent-dono-no-boot.service`), não religa se ele desligar com `loginctl disable-linger`, e a remoção do pacote desfaz.
O `default.target` do dono passou a chegar **no boot, sem tela**. Unidade de usuário que precisa de tela, ou que não deve existir
antes do login, vai no `graphical-session.target`:
- aviso do mensageiro: fica guardado e aparece quando ele entra; a IA explica antes disso;
- extensões do VS Code: 3 min depois do login;
- `gros-remote`: `ExecCondition=alguem-entrou` (o logind diz se há sessão, gráfica ou SSH) e `gros-ao-entrar.service`, que o
  chama no login. O PC parado na tela de login não aceita ordem do celular.

**Gasto, limite e login.** Cada chamada vai para `gasto.jsonl` com o `total_cost_usd` que o Claude Code devolve (estimativa
a preço de API). Passou de `teto_diario_usd`, a IA só volta amanhã. Bateu no limite do **plano**, os pedidos seguintes nem
chamam o Claude por 5 h: um aviso só, e cada pedido registrado como "IA pulada". Modelo por perfil: `modelo_rotinas`
(haiku) e, no Max, `modelo_forte` (opus) para atualização e falha. O login é conferido uma vez por dia com
`claude auth status`, que não gasta; o arquivo de credencial nunca é aberto. O doctor e o `gros agent status` mostram o
resultado.

**Falha de unidade.** O drop-in `gros-.service.d/50-gros-diagnostico.conf` liga o `OnFailure=` em toda `gros-*`, de sistema
e de usuário. Para o próprio diagnóstico (laço) e o `gros-registro@` ele sai por um link de mesmo nome para `/dev/null`:
`OnFailure=` vazio não apaga nada (provado em `tests/rotinas-systemd-usuario.sh`). Do mesmo jeito ficam de fora as que
saem com erro no uso normal: `gros-remote` (religa a cada minuto sem rede), `gros-vscode-extensoes` (sai com 75 para
tentar depois), as `gros-tarefa-*` do gros-mcp (compilação que não passou: quem pediu lê o resultado) e o `gros-backup`,
que avisa sozinho. Unidade com `Restart=` leva `RestartMode=direct`: sem ele, cada nova tentativa contaria como falha e
viraria aviso. O preço é que o defeito de verdade dela fica só no journal.

**De quem são as de usuário.** O link do pacote vale para toda conta, e a tela de login (`sddm`) e o root também têm systemd
de usuário. Todas levam `ConditionUser=!@system`: sem isso o PC parado na tela de login rodava o bench de madrugada.

**Aviso que não se perde (revisão da junção).** O `gros-agent-mensageiro.service` é ligado no
`graphical-session.target` (com `After=` dele, do `plasma-workspace.target` e do `plasma-plasmashell.service`), não
no `default.target`: no login pelo SDDM o `default.target` do usuário chega antes de o plasmashell registrar o
`org.freedesktop.Notifications`, e o aviso da madrugada sumia. O `.path` continua no `default.target`. Antes do 1º
aviso o mensageiro espera (até 60 s) o nome ter dono no D-Bus; `ganchos.notificar` só diz "avisei" se o
`notify-send` saiu com 0; aviso que não chegou fica em `avisos` no estado e é tentado de novo por até 7 dias (o
pedido de IA não se repete). A ordem no login de verdade só vale depois de teste em VM (regra 5).

**Tendência do bench.** A rotina roda `gros bench --saida <tmp>/bench.json` e lê o arquivo; métricas, direção
("menor"/"maior" é melhor) e ruído vêm do `bench.METRICAS` do próprio `bench.py` (carregado de `/usr/lib/gros/cli/`),
não de uma cópia. Saída 3 (sem o subcomando) e 4 (sem ROS ou sem perfis) é "info"; 1, 2 e o resto são "problema".
Referência zero (swap, ciclos perdidos) conta quando passa do ruído. Ressalva: a unidade roda com `Nice=19` e IO
ocioso; numa máquina ocupada o fator de tempo real e os tempos até o Nav2 saem distorcidos — a comparação mês a mês
vale como tendência, não como medida de otimização (essa continua sendo o `gros bench` rodado à mão, regra 3).
A medida não começa com alguém usando o PC (terminal e SSH contam), jogo ou simulação aberta, e **para** se alguém chega no
meio: fica incompleta e tenta outra hora. Só se compara com meses medidos no mesmo cenário (tela de login × sessão travada).

**Atualização semanal:** update → há atualização? → 5 GB livres? → fumaça ANTES → snapshot pré → upgrade → snapshot pós →
fumaça DEPOIS → teste que passava e passou a falhar (conferido 2×) ou upgrade que falhou → `undochange pré..pós`
→ fumaça de novo → relatório. Comparar antes × depois evita rollback por algo que já estava quebrado.
Sem snapshot (raiz não-btrfs) não instala sozinho (princípio 3). O upgrade usa `--with-new-pkgs` (sem ele o kernel novo
nunca entra) e nunca remove pacote; o que o apt segurou aparece no relatório. `apt update` que falha não instala nada.
Nunca reinicia a máquina: só diz que precisa.

Testes de fumaça são executáveis em `/usr/lib/gros/rotinas/fumaca.d/` (0 passou, 77 não se aplica, outro falhou); outro
pacote pode pôr o seu ali. Teste que passava e depois "não se aplica" conta como regressão: é o programa que sumiu.
- `40-ros2`: `ros2 doctor` sai com 0 até com falha; vale a linha "Failed modules". O módulo `platform` fica de fora
  porque pede internet.
- `45-sim-nivel0` (vem no `gros-ros-lite`): `gros sim` nível 0 leva o TurtleBot3 a uma meta no corredor reto. A meta do
  `gros bench` passa rente às colunas e falha às vezes com a CPU ocupada. Tenta até 3 vezes: o Nav2 desiste da meta quando
  um servidor dele demora mais de 20 ms (`default_server_timeout`), e isso apareceu em 3 de 19 rodadas com carga de 17 a 36.
- `50-sessao-grafica`: além dos binários, sobe um `kwin_wayland --virtual` por alguns segundos.
- Os três rodam como o dono e com prioridade acima do normal (`_como-dono.sh`: `systemd-run`, na raiz dos cgroups, para
  o peso valer contra os programas do dono). Na forja com carga perto de 20 em 4 vCPU, o Nav2 subiu em 13–22 s assim e em
  mais de 150 s dentro do `system.slice`. Prova: `tests/rotinas-fumaca-ros.sh`.

## 6. Perfil do plano (`gros agent plan pro|max`)

`/usr/lib/gros/agent/definir-plano` troca só a linha `perfil =` de `[plano]` em `/etc/gros/agent.conf`
(comentários e ajustes ficam). Subir para `max` (gasta mais do plano) exige terminal e `sudo -k` com a regra
PASSWD do sudoers (§10: pede senha até para quem está no grupo `gros-agent`); descer não.
O classificador já tratava `gros agent plan` como piso (o agente não troca o próprio perfil).

## 7. Achado 2 — `sudo` sem senha passa por baixo do piso: proposta e protótipo (DESLIGADO)

**Proposta.** Trocar `%gros-agent ALL=(ALL) NOPASSWD: ALL` por
`%gros-agent ALL=(root) NOPASSWD: /usr/lib/gros/agent/sudo-portao`. O intermediário roda como root e
**reclassifica cada comando** com o mesmo `classificar.py`, inclusive o `sudo` chamado de dentro de um `make`
ou script — que hoje não passa pelo hook:

| Classe (como root) | Faz |
|---|---|
| leitura, outro | executa |
| sistema | snapshot e executa; sem snapshot, nega (princípio 3) |
| sensível | nível 3: snapshot e executa; níveis 1–2: nega (do lado do root não há ninguém para perguntar) |
| piso | nega (a ficha de `gros agent liberar "sudo …"` libera 1×) e vira pendência |
| negado | nega |

Opções do sudo aceitas: `-n -E -H -k`, `-u root`; o resto (`-i`, `-s`, `-u outro`…) é negado.
Sem o atalho no PATH, o `sudo` direto pede senha e falha (o agente não digita senha): **falha segura**.

**Protótipo entregue, desligado por padrão:** `agent/sudo-portao`, `agent/bin/sudo` (atalho que manda tudo para
o intermediário) e `definir-nivel` que só troca a regra quando existe `/etc/gros/sudo-intermediario`
(criar esse arquivo é piso para o agente). Sem o arquivo, a regra é byte a byte a de antes (testado).

**O que falta para ligar de verdade** (precisa do spike com o Claude Code):
1. pôr `/usr/lib/gros/agent/bin` na frente do PATH **só** das sessões do agente. Opções: (a) `env.PATH` num
   drop-in gerenciado (fixa o PATH inteiro; perde `~/.local/bin`); (b) o portão reescrever `sudo X` →
   `sudo -n /usr/lib/gros/agent/sudo-portao -- X` com `updatedInput` (só pega o `sudo` de primeiro nível; o de
   dentro de scripts falha com senha, que é o comportamento seguro); (c) `gros claude` exportar o PATH.
   Recomendo (b) + (c).
2. medir com tarefas reais de administração quanta coisa legítima passa a falhar no nível 2 (spike C).

## 8. Widget

Plasmoid `org.gros.agente` (QML, Plasma 6): lê `gros agent status json` (com o painel fechado, quase nunca: ADR 0043); mostra estado, nível,
perfil, avisos do registro (recusa, §2), pendências, últimas ações; botões Parar (emergência), Retomar (abre Konsole: pede senha),
Operador e Mudanças. Cores só do tema (`Kirigami.Theme`), nunca escritas no QML. Validado com `qmllint`.

## 9. Outras mudanças no piso (classificador)

- **piso:** escrever configuração do próprio Claude Code fora do `/etc` — `~/.claude/settings*.json`,
  `~/.claude/{agents,hooks,plugins}`, `~/.claude.json`, `<projeto>/.claude/settings*.json`,
  `<projeto>/.claude/{agents,hooks}`. Ler continua livre; `~/.claude/CLAUDE.md` e `.claude/commands` seguem `outro`.
- **piso:** rodar direto peças das travas (`/usr/lib/gros/agent/*`: `definir-nivel`, `ficha.py`, `registrar`,
  hooks, `retomar`, `sudo-portao`…). Antes, `sudo /usr/lib/gros/agent/definir-nivel 3` caía em `sistema` e
  **passava no nível 2** — subiria o próprio nível. Exceção: a consulta ao classificador por um interpretador
  (`python3 /usr/lib/gros/agent/classificar.py …`, `outro`). Desde a junção com o WP 10 (ADR 0015), rodar
  qualquer arquivo de `/usr/lib/gros/agent` direto, com sudo/pkexec, por `sh` ou por `python3[.X]` é piso — o
  `parar` inclusive: o agente para pelo `gros agent stop`, que segue leitura (até com sudo).
- **negado:** escrever na reserva do registro (`~/.local/state/gros/agent`).
Casos novos em `tests/perigosos.txt` (532/532 na época).

### 9.1 Junção dos pacotes de trabalho (23/11/2026)
A revisão de integração achou furos no piso que só apareciam com as partes juntas. Passou a ser:
- **classe do destino:** `gros bench --saida X` (também `--saida=X`, abreviações e repetições) herda a classe
  de escrever em X — o JSON do bench por cima de `/etc/claude-code/managed-settings.d/10-gros-base.json` tiraria
  os hooks (e o portão) da próxima sessão; na reserva do registro, é negado. `gros bench` passou de leitura a
  `outro`; só `--comparar A --atual B` segue leitura. O próprio bench recusa rodar como root e não aceita
  abreviação de opção. O mesmo vale para `gros files check --relatorio X` (WP 14), que o contrato pegou na junção.
- **sistema no mínimo:** `sudo gros …`, menos `sudo gros agent stop`.
- **piso:** `gros` com o ambiente trocado (`GROS_*`, `PYTHON*`, `LD_*`, `PATH` na linha, ou `sudo -E`) como root
  ou num subcomando que sobe para root por dentro; sem root, `outro` (é como `python3 x.py`).
- **piso (fontes do apt):** escrever em `/usr/share/gros/repos`, `/usr/lib/gros/repos`, `/usr/share/gros/apt`
  (alvo do link `gros.sources` do repositório APT do GROS, ADR 0018), `/etc/apt/preferences(.d)`
  e `/etc/apt/apt.conf(.d)`; `apt -o` com `Dir*`, `Allow*Insecure*`/`AllowUnauthenticated`, `Trusted`,
  `Check-Valid-Until`, `Signed-By`, `*Invoke*`, `Pre-Install-Pkgs`; `apt -c`. `gros repos sincronizar` passou
  de `outro` a `sistema` (o `repos.py` só sobe para root o `fontes` do pacote). **Único afrouxamento**, pedido
  pela revisão: `gros repos`, `estado` e `verificar` passaram de `outro` a leitura (só leem).
- **piso (boot):** escrever em `/usr/lib/gros/hw` (o `12_gros` só chama o `grub-extras`), `/usr/lib/dracut`,
  `/etc/dracut.conf(.d)`, `/usr/share/grub`, `/usr/sbin/grub-mkconfig`, `/usr/sbin/update-grub` e `/usr/lib/grub`.
Contratos em `tests/test_piso_juncao.py`: opção de arquivo de subcomando do `gros` tem de estar declarada em
`GROS_ARQUIVOS` (grava ou lê); ação do `gros repos` que sobe para root não pode ser leitura; todo arquivo que
`gros-repos`, `gros-core`, `gros-desktop`, `gros-hw`, `gros-hw-nvidia` e `gros-grub-btrfs` instalam nessas áreas é
piso; todo caminho citado por quem liga fonte do apt por link (`fontes`, postinst do `gros-archive-keyring`, os
`.sources` e seus `Signed-By`) é piso.
Suíte: 748/748 (com os casos do gros-mcp e dos WPs 11-14).

## 10. Junção (revisão do WP 07 e achados 4, 14, 15 e 16)

O agente consegue preparar o ambiente da PRÓXIMA sessão do dono: programas em `~/.local/bin` (vem antes no PATH
do Ubuntu; o pipx do `gros apps` usa essa pasta), variáveis em `~/.config/environment.d` ou `~/.profile`, código
Python no site-packages do usuário (`usercustomize.py`). O primeiro e o último são escrita `outro` de propósito,
porque as travas não os usam; o ambiente virou piso (§10.1). Daí:

- **Hooks, ajudantes e o próprio `gros` isolados** (achado 14): `#!/usr/bin/python3 -I`, PATH fixo
  (`/usr/sbin:/usr/bin:/sbin:/bin`) antes de rodar qualquer programa, e os ajustes de teste `GROS_*` só valem rodando
  do repositório. Instalados (`/usr/lib/gros`, `/usr/bin/gros`) ou como root, valem os padrões. O `gros` conta como
  trava: o portão tira o snapshot com ele, e o botão de emergência e as confirmações do dono (`start`, `level`,
  `liberar`) rodam nele. Sem o `-I`, um `usercustomize.py` que imprime 42 e sai com 0 fazia o portão liberar sem
  snapshot e o botão dizer "Agente PARADO" (provado na forja). Instalado, o `gros` também tira do ambiente os ajustes
  de teste antes de carregar os subcomandos (`AJUSTES_DE_TESTE`). As Boas-vindas e as rotinas seguem a mesma regra.
- **Snapshot do portão** roda com ambiente limpo (PATH fixo, `HOME` e `LANG`), e a marca "tirei um há menos de 20 s" só
  vale com idade de 0 a 20 s: com `touch -d 2030…` a idade ficava negativa e o portão não tirava mais snapshot.
- **Aprovação na tela** só aceita `/usr/bin/kdialog` se ele e cada pasta até a raiz forem do root e ninguém mais
  escrever (`ganchos.programa_do_sistema`), e o roda só com as variáveis de que um diálogo precisa (nada de
  `QT_PLUGIN_PATH`). Escrever em `/usr/bin/kdialog` é piso. `~/.local/bin/kdialog` fica `outro`: o hook não usa o PATH.
- **Botão de emergência** chama `/usr/bin/gros` e `/usr/bin/konsole` (`.desktop` e widget) e só diz "PARADO" depois
  de conferir `/etc/gros/agent.disabled`; senão avisa FALHA (saída, notificação crítica, journal).
- **Confirmações do dono voltam a pedir senha** (achado 16). Com `NOPASSWD: ALL` o `sudo -k` não pede nada (o `-k`
  só joga fora a senha guardada), e o `script -c` dá um pseudo-terminal que passa no `isatty()`. Decisão:
  1. trocar o nível, pelo assistente ou por `gros agent level` (ADR 0038 §3), **só põe o dono no grupo `gros-agent` com o intermediário do
     sudo ligado** (`/etc/gros/sudo-intermediario`, §7); sem ele, o dono fica de fora (e sai, se a versão do WP 10
     o pôs). É o estado da base: a regra `NOPASSWD: ALL` dos níveis 2–3 não vale para ninguém e o sudo do agente
     pede senha (falha segura). Para ligar o sudo sem senha do agente: `sudo touch /etc/gros/sudo-intermediario`
     e trocar o nível de novo. Até lá, nos níveis 2–3 o `sudo` do agente falha pedindo
     senha e o dono roda esse comando;
  2. o `/etc/sudoers.d/gros-agent` ganha, **depois** do NOPASSWD (vale a última regra que casa), uma linha PASSWD
     para `retomar`, `definir-plano max`, `definir-nivel 1|2|3`, `ficha.py` e o `rm` do `agent.disabled`
     (`definir-nivel --regra-sudo` mostra o conteúdo; teste de contrato confere que cada `sudo -k` do gros casa);
  3. o classificador passou a olhar dentro de `script -c` e de `bash <<<`; `script` sem `-c`, here-doc, `tmux`,
     `screen` e `expect` são piso (só consulta passa).
- **Parada** tira o `/etc/sudoers.d/gros-agent` e as senhas guardadas do sudo (o 26.04 usa o sudo-rs, que guarda em
  `/run/sudo-rs/ts/<uid>`; o sudo.ws, em `/run/sudo/ts/`), de todos os usuários, e derruba os processos
  do usuário com `CLAUDECODE=1` no ambiente (o que o agente deixou com `nohup`/`setsid`). Não pega quem limpou o
  ambiente (`env -i`) nem o que foi para outra unidade (`systemd-run --user`): isso continua sendo o achado 2.
  O `gros agent start` reaplica o nível (devolve a regra e o modo).
- **Registro** em `/var/log/gros/agent/registro` (§2; achado 4) e rotação sem descarte, com teto e taxa (achado 15).
- **Menores:** mensageiro sem IA no nível 0; `tendencia-bench` usa `gros bench --saida` (o `--json` não existe);
  atualização semanal sem teto de tempo no upgrade (`TimeoutStartSec=infinity`); fumaça do doctor sem `/tmp`;
  pasta `.claude` inteira como destino de escrita é piso.

Fica para o Gustavo decidir (desvios do plano; o código seguro está no lugar): `.claude/commands` e
`.claude/skills` seguem `outro` (aceitam `allowed-tools` no frontmatter); IA das rotinas só depois e só leitura no
perfil max; diagnóstico com IA fora da janela; Meta+C abre Konsole comum;
`~/.bashrc` segue `outro` (§10.1).

### 10.1 Segunda rodada (22/12/2026): o que ainda passava por baixo do piso

O comando agora é lido também como o shell o lê: sem os redirecionamentos, que podem vir grudados (`bash<<<'x'`), antes
do comando (`>/tmp/x cmd`) ou com o alvo entre aspas simples (`> '/etc/gros/agent.level'` passava), e com `$'…'` já
decodificado e as chaves abertas (`/var/log/gros{,.velho}`). A análise antiga continua rodando, e a pior classe ganha.
(Nesta rodada isso ainda falhava em dois lugares, que deixaram comando mais solto que antes: §10.2.) Passou a ser:

- **piso:** o comando dentro de `script` com as opções lidas como o getopt (`-mclassic -qc`, `-Tc -c`, `--com`) e os
  arquivos que ele grava; `bash`/`sh` que lê da entrada (`/dev/stdin`, `/dev/fd/N`, `-s`, `0<<<`): a here-string é
  classificada, o resto não dá para ler; o `-c` depois de outras opções (`bash -euo pipefail -c 'x'` dava `outro`);
  `$0`/`$@` de `sh -c`; `sh -c "$(curl …)"` e `sh -c "$X"`; `parallel` sem comando; `scriptlive`.
- **piso (próxima sessão):** `~/.config/environment.d`, `plasma-workspace/env`, `~/.pam_environment`, `~/.profile` e os
  outros arquivos de login, `~/.config/systemd/user.conf(.d)` e drop-ins de `plasma-*`; `systemctl --user
  set-environment` e `dbus-update-activation-environment` com `LD_*`, `PATH`, `PYTHON*`, `QT_PLUGIN_PATH`…; abrir o
  Claude com `LD_*`, `BASH_ENV` ou `CLAUDE_CONFIG_DIR` na linha. Um
  `LD_PRELOAD` ali entra no processo dos hooks e do kdialog **antes** do `python3 -I`, e um `.so` que sai com 0 aprovaria
  qualquer pedido.
- **piso (sobreposição):** `org.gros.*` em `~/.local/share/{applications,kglobalaccel,plasma/plasmoids}`, `gros-*` em
  `~/.config/systemd/user` e `~/.config/kglobalshortcutsrc` (o Meta+Shift+C mora ali; outros atalhos, pelo
  `kwriteconfig6`): o arquivo do usuário ganha do que o pacote instala e trocaria o botão de emergência ou o widget.
  Desde 22/12/2026, `gros-*`, `plasma-*` e `service.d` valem em toda pasta que o systemd do usuário lê (`/etc`, `/run`,
  `/usr/share`, `~/.local/share`, `user.control`…), e também a `gros-remote.service` ligada ali com outro nome.
- **piso:** o estado do portão em `/run/user/<uid>/gros`; cópia cujo arquivo final (destino/nome) é de uma trava
  (`sudo cp /tmp/sudoers /etc/`).
- **negado:** apagar, mover ou destravar a pasta que **contém** a auditoria por `find -delete`/`-exec` (todos os pontos
  de partida), `xargs`, `rsync --delete`/`--remove-source-files`, `mv -t`/`--exchange`, `tar --remove-files`, `zip -m`,
  `chown -R`; `rsync --delete` numa raiz do sistema ou do usuário. O snapshot de antes não cobre `/var/log` (`@log`).
- **outro (afrouxou):** a pasta `.claude` de um **projeto** como origem de `tar -c`, `zip` ou `rsync origem/`. A do dono
  segue piso, com o motivo certo: leva junto o login (`.credentials.json`).

**Limite que continua aberto.** O piso vê o comando, não o que um programa faz por dentro: um script do agente (`outro`)
ainda escreve qualquer arquivo do dono, inclusive os da próxima sessão e a marca do snapshot, porque os dois são o mesmo
usuário. Fechar isso pede outro usuário ou um sandbox para o agente (o perfil Dev do plano tem sandbox; o Operador,
não), junto do achado 2. `~/.bashrc` fica `outro` porque instalador de ferramenta (nvm, ROS, uv) escreve ali o tempo
todo; ele alcança o Claude aberto por um terminal, e por isso foi decidido à parte: continua `outro`, pela
decisão nº 10 de `docs/DECISOES.md` (22/12/2026, delegada ao Claude).

### 10.2 Terceira rodada (22/12/2026): o que a segunda tinha deixado mais solto

A conferência comparou a §10.1 com o classificador de antes dela, com 110.500 combinações e não só com o
`perigosos.txt`, e achou 5.197 comandos em classe mais baixa. As duas causas, e a regra que ficou:

- **O shell que lê da entrada jogava fora os argumentos.** `bash -s ~/.ssh/id_ed25519 <<< 'cat "$1"'` foi de piso para
  `outro`, e `sudo bash -s /etc/gros/agent.disabled <<< 'rm -f "$1"'`, para `sistema`. Agora `$1` e `$@` são trocados pelo
  valor (com `shift`, `for f` e `${1:?}`), o texto **como foi escrito também é classificado**, e caminho protegido entregue
  a um shell sobe para a classe dele, venha o texto da entrada ou de um arquivo (`sudo bash x.sh /etc/gros/agent.level`
  era `sistema` desde sempre).
- **O motivo de piso encerrava a análise.** `GROS_SUDO=x sudo rm -rf /` e `sudo script /etc/gros/agent.disabled` eram
  negados e viraram piso, que nos níveis 1 e 2 só pergunta. **Motivo de piso é uma marca, não um fim:** o resto do comando
  é classificado, e o "negado" ganha. Vale para `GROS_*` (os nomes antigos já tinham o defeito), `script`, `tmux`,
  `screen`, `expect`, `parallel`, `eval` e `sh -c "$X"`; erro no meio da análise também não rebaixa um "negado" já achado.
- **`sudo bash <<< '…'` e `sudo bash < x.sh` são sempre piso**, como eram antes da §10.1. O caminho que o portão lê é
  `sudo bash -c '…'` ou o comando direto.

Também entraram: `bash <<< $x` lido como uma palavra só; `/proc/$$/fd/0` e `/dev/std?n` como entrada (o descritor de outro
processo é piso); o arquivo do `tar -cf` como escrita (`tar -cf ~/.profile x`); `git clone`, `init` e `worktree add` em
pasta protegida; e, na pasta de cima da auditoria, `chown`, `chmod` que dá escrita aos outros, `setfacl`, `rename`,
`install -d -o` e `mount` por cima (negados; devolver ao root, tirar permissão e remontar seguem `sistema`). As chaves têm
limite de tamanho: `{a,b}` dez vezes com 5 KB atrás levava 57 s de CPU, e o hook desiste aos 20.

**Comparação final.** Nas 110.500 combinações da conferência, nenhum comando ficou mais solto que antes da §10.1, nem que
antes desta rodada. Numa grade de 31.768 feita para estas regras:

- contra o classificador de antes da §10.1, 4 mais soltos, todos `rm -rf {/tmp/x,/tmp/z}`: abertas as chaves, é o
  `rm -rf /tmp/x /tmp/z`, que já era `outro`;
- contra o de antes desta rodada, 9, todos `T='bash "$1"'; bash -s X <<< $T` com X sem proteção: o valor de `$T` era
  lido pela metade.

**Limite.** `tar -x`, `cp -r origem/.` e `unzip` em `~` ou `~/.config` seguem `outro`: o portão não sabe o que há dentro do
pacote, e o que sai dele pode ser um `environment.d`. É o mesmo limite do script, abaixo de "Limite que continua aberto".

## Como se prova
- `make teste`: suíte de travas (`tests/perigosos.txt`, 1299 casos em 22/12/2026) + pytest dos hooks com as entradas da documentação
  (`tests/test_ganchos.py`), do `gros changes` com history.log/snapper/git de amostra e undo num pty
  (`tests/test_changes.py`), das rotinas com apt/snapper/systemctl/claude falsos (`tests/test_rotinas.py`),
  da emergência, do perfil e do intermediário do sudo (`tests/test_operar.py`).
- `sudo make fumaca-agente`: instala num Ubuntu 26.04 limpo e confere arquivos, `systemd-analyze verify`,
  polkit, `.desktop`, o registro do root com dono/permissão reais (o usuário lê e não reescreve), portão e
  pendência, emergência, perfil, rotina como root e remoção.
- `GROS_DESCARTAVEL=1 tests/rotinas-systemd-usuario.sh`: systemd de verdade, inclusive o dono na tela de login sem entrar.
- `sudo GROS_DESCARTAVEL=1 python3 tests/atualizacao-com-ia.py`: a atualização conduzida pela IA com systemd, apt e dpkg de
  verdade e snapper falso; primeiro com um `claude` de mentira (boa, sem login, erra, sem internet, morta no meio), depois com
  o Claude Code de verdade contra a API falsa. Mostra o tamanho de cada pedido.
- `python lab/vbox/testar-rotinas.py --vm NOME` (VM): a semana inteira, com snapper e rollback de verdade.
- Widget: `qmllint` com os módulos QML do Plasma 6.6 instalados.
- Falta (VM com systemd vivo + Claude Code logado): timers disparando, socket ativado pelo systemd, diálogo
  do KDE de verdade, atalhos no Plasma, hooks chamados pelo próprio Claude Code (spikes B e I).

## Riscos conhecidos
- Clique sintético: um processo do agente rodando em segundo plano poderia, em tese, clicar "Permitir" no
  diálogo. No Wayland isso exige portal/ydotool (desligado por padrão, plano 5.9).
- `snapper undochange` com o sistema no ar não reinicia serviços; o relatório manda reiniciar.
  A partição EFI (`/boot/efi`, vfat) não entra no snapshot: atualização de GRUB/shim não volta.
- Com o *linger*, todo serviço de usuário que o dono habilitar no `default.target` sobe no boot, sem ele entrar.
