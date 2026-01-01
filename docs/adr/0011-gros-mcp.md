# ADR 0011 — gros-mcp: servidor MCP do GROS, skills, subagentes e memória do sistema

- **Data:** 22/11/2026 · **Estado:** aceito (plano 5.5, 5.6, 5.7, Apêndices B, F e H; regra 6 do CLAUDE.md) ·
  **Revisto em 22/12/2026:** itens 4 a 7 e a seção do registro (histórico único com o gros-agent, nível 1, serviços)
- **Testado na revisão de 22/12:** pytest com comandos falsos, e a `tests/fumaca-mcp.sh` nova num chroot do 26.04: apt e
  sudo-rs de verdade, usuário comum nos níveis 1 e 3, atualização por cima do arquivo com `chattr +a` e a limpeza do
  `construir.sh`. **Falta VM**: systemd vivo (o `gros-registro.socket` e o `servico_controlar`), snapper e Plasma. O que
  segue é da primeira versão, de 22/11.
- **Testado:** pytest (protocolo, 28 ferramentas com comandos falsos, validação, portão interno, escrita), servidor de
  verdade na forja (leituras, ROS com um `talker` de verdade, simulações de apt), fumaça em chroot do 26.04
  (`tests/fumaca-mcp.sh`, instalação e remoção reais pelo apt) e **Claude Code 2.1.323 de verdade** num chroot
  (`tests/integracao-claude-code.sh`, repositório oficial com a chave conferida): `registrar` → `claude mcp list`
  mostra `gros … ✔ Connected` nos dois motores (`MCP_SDK_GENERATION=v1` e `v2`), `claude mcp get gros` = escopo do
  usuário, `claude doctor` sem erro na configuração gerenciada. **Sem login**: as ferramentas ainda não foram chamadas
  pelo modelo nem pelo hook — ver "Em aberto".

## Decisão

1. **Servidor próprio, só biblioteca padrão**, por stdio (`agent/mcp/`, instalado em `/usr/lib/gros/mcp/`).
   Fala as **duas eras** do MCP: a moderna `2026-07-28` (sem handshake: versão e capacidades em `_meta` de cada
   pedido, `server/discover`, `resultType`) e a legada `2025-11-25` e anteriores (`initialize`). Motivo: o Claude
   Code tem os dois motores (SDK 1.x = legado; SDK 2.0 = 2026-07-28) e escolhe na partida.
2. **Uma ferramenta = esquema + classe de risco + função** (`registro.py`). A classe é a **mesma** da tabela
   `MCP_GROS` do `agent/classificar.py`; um teste compara as duas, e o servidor recusa sozinho se divergirem.
   Ferramenta desconhecida continua caindo no piso do portão. `docs/gros-mcp.md` é **gerado** do registro
   (`make mcp-doc`) e um teste falha se ficar desatualizado.
3. **Primeiro conjunto: 28 ferramentas** (23 de leitura, 5 de escrita: `pacote_instalar`, `pacote_remover`,
   `servico_controlar`, `snapshot_criar`, `tema_aplicar`). As outras 46 do plano 5.5 já têm classe no portão e
   ficam para os próximos pacotes. `notificar` é leitura no portão (não muda o sistema), embora o plano a liste como
   escrita.
4. **Entrada validada com rigor**: esquema com `additionalProperties: false`, formatos ancorados (nenhum começa com
   `-`), texto sem caractere de controle, listas com tamanho máximo. Erro de entrada = `isError` (o modelo corrige).
   **Nunca shell**: argumentos em lista, `stdin` fechado, tempo-limite, grupo de processos derrubado no estouro. O que
   roda como root tem o limite do lado do root (`sudo -n … timeout`), porque daqui não dá para sinalizar um processo de
   root. **apt e flatpak nunca são mortos**: passou do tempo, a ferramenta responde `em_andamento` com o caminho do log
   e o programa termina sozinho, mesmo se o servidor fechar.
5. **Escrita**: simula antes (`apt-get -s`), recusa remoção em cascata de pacote protegido (todo `gros-*` que não é
   metapacote de área, as travas, o kernel, a sessão gráfica), exige que outra remoção em cascata venha listada em
   `aceitar_remocoes`, e recusa remoção que instalaria outro pacote e nome que o apt leria de outro jeito (`sl-`, `nano+`,
   `htop.`). O apt roda com `--force-confdef --force-confold`: o conffile que o dono editou fica como está.
   **Snapshot antes** (`gros snapshot create --auto`, o mesmo comando do portão; reaproveita, com o número, o que tiver de
   0 a 20 s; sem snapper, diz "indisponível"; snapper que falha = não muda nada). O que só mexe na conta do usuário
   (tema, `systemctl --user`) dispensa o snapshot, que é da raiz e não cobre o `/home`.
   **Nível 1**: antes de tudo a ferramenta testa se o `sudo -n` passa. Se não passa, nada é feito (nem snapshot, que também
   usa sudo, nem registro) e a resposta traz o comando para o dono rodar. As recusas do `sudo-rs` do 26.04
   ("interactive authentication is required", "A terminal is required to authenticate") são reconhecidas. O comando é o
   trabalho **inteiro**: ferramenta de vários passos chama `ctx.exigir_root()` com todos eles antes do primeiro, e antes de
   pedir o clique (23/12/2026; até ali a rede entregava só o ponto de volta do NetworkManager, que não muda nada).
   **Programa da edição**: o `gros-full` depende de tudo, então tirar um programa dele leva o `gros-full` junto, e
   `pacote_remover` recusa. A recusa traz o comando do dono: `gros remove <área>`, ou `apt-mark manual` do que fica seguido do
   `apt remove`, senão o próximo `apt autoremove` levaria o resto da edição.
6. **Auditoria: um histórico só.** Toda chamada (leitura, escrita, recusa, entrada inválida) vai ao journal
   (`journalctl -t gros-agent`), com campos `GROS_*`. Toda escrita vai para o registro do gros-agent, pelo `registro.py`
   (ADR 0012): quem grava é o root, pelo `gros-registro.socket`, e o `gros changes` lê. `mudancas_listar` é o
   `gros changes list --json` (agente, apt, `/etc` e snapper); `agente_registro` lê o mesmo registro. O id (`ag-…`) volta
   na resposta e serve no `gros changes undo`. O hook `auditoria` confere esse id no registro e não repete a linha; se a
   sessão do Claude for outra, só acrescenta um aviso `completa: <id>` que liga a mudança à sessão. Resposta sem id
   confirmado e sem "nada mudou" ganha a linha do hook. Tudo passa por `registro.redigir`.
   *Antes* o servidor tinha um arquivo próprio (`/var/lib/gros/agent/mudancas.jsonl`, `chattr +a`): o `gros changes` não
   via o que ele fazia, o atributo impedia a ISO de refazer a base, e no sistema instalado protegia pouco, porque quem
   tem sudo tira o atributo. O `postinst` guarda o arquivo antigo ao lado e tira o atributo.
7. **Portão interno** (resposta ao spike B: se o hook não cobrir MCP, esta porta cobre): parada de emergência e
   nível 0 recusam tudo; o classificador olha os argumentos (ex.: remover `gros-agent` = piso; parar `journald` =
   negado). Piso **não** passa pelo servidor em nível nenhum — o dono faz pelo terminal.
   `servico_controlar` usa **a mesma função** do `systemctl` do Bash (`_systemctl`), e um teste compara as duas unidade
   por unidade. Por cima dela, a ferramenta tem uma lista mais apertada: não para nem reinicia o que derruba a sessão, a
   auditoria ou o GROS, só reinicia a rede, não mexe em `.slice`, `.scope`, `.mount` e `.swap`, e **não desliga a máquina**
   (`start poweroff.target` e parentes). Vale nos dois escopos e para todos os nomes da unidade (`Id` e `Names` do
   `systemctl show`), porque o systemd aceita apelido.
8. **Registro no Claude Code no escopo do usuário** (`claude mcp add --transport stdio --scope user gros -- …`),
   por `/usr/lib/gros/mcp/registrar`, que o login do Plasma roda **uma vez** (`/etc/xdg/autostart`). **Não** usamos
   `managed-mcp.json`: a documentação confirma que ele dá controle **exclusivo** — os outros servidores e conectores
   do usuário parariam de carregar. `managedMcpServers` não serve: só aceita servidor remoto (https), não stdio.
9. **Skills, subagentes e memória do sistema** vão no `gros-agent` (gancho `packages/gros-agent/montar`):
   `/etc/claude-code/CLAUDE.md`, `/etc/claude-code/.claude/skills/<nome>/SKILL.md` (12; `/gros-versao` com
   `disable-model-invocation: true`) e `/etc/claude-code/.claude/agents/<nome>.md` (5; o `leitor` só tem
   WebSearch, WebFetch, Read, Grep e Glob, e tem `disallowedTools` com Bash, edição e `mcp__*`).

## A base para as ferramentas seguintes (22/12/2026)

Como usar está em `agent/mcp/LEIA-ME.md`. O que foi decidido:

- **Módulo entra sozinho**: todo `ferramentas/<área>_<assunto>.py` é carregado, e um quebrado sai com aviso sem levar os
  outros. Os testes contam as ferramentas no código, não num número fixo.
- **Snapshot só para `sistema` e `sensivel`**, pela classe da chamada, e para tudo que roda como root. Ferramenta
  `so_usuario` não tira (a raiz não cobre o `/home`) e é obrigada a guardar o valor de antes (`anterior`, `escopo: usuario`).
  O `anterior` é um dado, nunca um comando: o agente consegue escrever no registro, e um `undo` que rodasse comando vindo
  de lá obedeceria a ele.
- **Tarefa longa no `systemd-run --user --collect`**, com teto de RAM sem swap. Alternativa: um processo do próprio servidor,
  que morreria com ele e não teria como limitar os netos.
- **Parada de emergência**: tudo o que o servidor abre leva `GROS_MCP_PROGRAMA=1` no ambiente; o `gros agent stop` derruba
  quem tem a marca (o `parar`, como root, alcança o que rodou com sudo) e as unidades `gros-tarefa-*`. Ficam de fora o apt, o
  flatpak e o commit do etckeeper, que terminam. O programa pode apagar a marca de si mesmo; ela serve para parar, não para prender.
- **Confirmação na tela** (`ctx.confirmar`): mesmo molde da `aprovacao-na-tela` e a mesma chave no `agent.conf`. Só o clique vale;
  sem resposta vira pendência (`tipo: pendencia`), que a mesma pergunta respondida depois resolve. Não libera piso.
- **Piso só prepara**: `distro_enviar` e `repositorio_adicionar` podem rodar a parte que lê e deixar uma pendência com o comando
  exato. Mudar algo de dentro delas é erro, e a resposta é sempre "recusado". No nível 3 o hook `portao-de-risco` nega antes.
- **Pendência com o comando exato ou nenhuma**: o que o `redigir()` alteraria é recusado, não gravado com `***`, porque o dono
  rodaria outro comando. Custa recusar mensagem de commit inocente ("corrige a senha antiga"); a saída é `git commit -F`.
- **Um corte só no histórico** (`registro.no_historico`): `gros changes list`, `mudancas_listar` e `agente_registro` escondem a edição de
  arquivo de projeto e a rotina que não achou nada, e mostram toda ferramenta `mcp__gros__*`, de classe `outro` inclusive. O
  resto sai com `--tudo` ou `tipo=tudo`.
- **`escopo: usuario`** só quando o `anterior` ficou no lugar do snapshot. Se um passo da mesma chamada mexe no sistema, o
  snapshot é tirado antes dele e o `undo` usa o snapshot.
- **Imagem** na resposta: só em `content`. O `structuredContent` sai de cena porque o cliente pode preferi-lo e jogar a foto
  fora (não confirmado no Claude Code).
- **Texto de várias linhas** (`conteudo()`): marcado no esquema com `contentMediaType: text/plain`; aceita só `\n` e `\t` além do
  texto comum. No histórico vai só o tamanho.
- **O que o Claude muda na conta do usuário pelo Bash** (`kwriteconfig6`, `plasma-apply-*`, `flatpak --user`, `systemctl --user`,
  `pipx`, `gros theme`) entra no histórico, sem prometer snapshot. A lista é do hook `auditoria`: não muda o que o portão deixa.
- **Motivo** de uma linha do Bash é a descrição que o Claude escreveu; o porquê da classe foi para `regra`.
- O histórico próprio que o servidor teve até a 0.1.0 é lido pelo `gros changes`, convertido na hora.

Nas ferramentas que já existiam:

- **Lista do apt vazia** (a ISO sai assim): `pacote_instalar` roda `apt-get update` antes, dentro do mesmo snapshot; `pacote_buscar` e
  `pacote_info`, que são leitura, avisam que "não achei" não quer dizer que não existe, e não recomendam Flatpak no lugar.
- **Fornecedor** é quem está em `/usr/share/gros/repos/*.sources` (ADR 0007). Repositório fora dali aparece como "outro" e não é
  recomendado.
- `sistema_logs` com período procura em todos os boots. "Na tomada" é a conta do `_comum.py` das rotinas. O `agente_estado` repassa o que
  o `operar.estado()` ganhar dos vizinhos (gasto, acesso remoto).

**Testado nesta revisão:** pytest numa Ubuntu 26.04, com a tarefa longa num `systemd --user` de verdade (parar com os netos, teto de RAM),
e a `tests/fumaca-mcp.sh` com a lista do apt apagada. **Falta VM com Plasma:** a janela do kdialog, a parada de emergência com uma tarefa
rodando e o `parar` como root, o `GROS_MCP_PROGRAMA` através do sudo-rs.

### O que o servidor grava no registro do agente

O formato geral é o do ADR 0012. As linhas do servidor têm `tipo: mudanca` (ou `aviso`, com `resultado: recusado`, quando
o portão interno barra), `origem: agente` (ou `rotina`), `ferramenta: mcp__gros__<nome>`, `alvo` (os argumentos em JSON, sem
o motivo), `motivo`, `classe`, `resultado` (`ok`/`falhou`/`andamento`/`recusado`), `resumo`, `erro`, `snapshot_antes` (o
número), `snapshot` (`{estado, detalhe}`: criado, reaproveitado, indisponivel, dispensado, falhou), `etckeeper` e
`etckeeper_situacao`, `comandos` (como o dono rodaria), `duracao_s` e `sessao`. Simulação, entrada inválida, excesso de
chamadas e falta de senha não mudam nada: ficam só no journal.

## O nome `mcp__gros__*` só vale se o servidor for o nosso (mudanças no piso)

O hook `PreToolUse` só vê o **nome** da ferramenta. Uma "leitura" `mcp__gros__sistema_estado` de um servidor falso
chamado `gros` passaria livre. Por isso, no `agent/classificar.py` (casos novos em `tests/perigosos.txt`):

| Passou a ser **piso** | Por quê |
|---|---|
| escrever em `/usr/lib/gros/mcp` e `/usr/lib/gros/cli` | o código decide o que `mcp__gros__*` e `gros` fazem |
| ler/escrever `~/.claude.json` | guarda os servidores MCP do usuário (inclusive o `gros`) e o `env` deles |
| escrever qualquer `.mcp.json` | servidores MCP do projeto |
| `claude --mcp-config` / `--strict-mcp-config` | sessão com servidores trocados |
| **definir** `GROS_ETC`, `GROS_FICHAS`, `GROS_SNAPSHOT_CMD`, `GROS_ESTADO`, `GROS_ETC_CLAUDE`, `GROS_SUDOERS_D`, `GROS_NIVEIS`, `GROS_LIB`, `GROS_CLI_DIR`, `GROS_MUDANCAS`, `GROS_LOGGER` (prefixo, `env`, `export`, `declare`, `sudo`) | **achado**: `GROS_FICHAS=/tmp/f claude -p "…"` abria outra sessão cujo hook aceitava ficha forjada; `GROS_ETC` enganava nível e parada de emergência |

Continua livre: ler o código e o histórico, `claude mcp list`, as variáveis de **construção**
(`GROS_SEM_FORNECEDOR`, `GROS_SILENCIOSO`…). O servidor **instalado** ignora as variáveis `GROS_*`, tira todas do
próprio ambiente (o `registro.py` e o `gros` que ele abre também as leriam; só fica `GROS_ROTINA`) e usa PATH só
com pastas do sistema (um `PATH=/tmp/mal:$PATH` numa sessão nova não troca o `apt-get` que roda com `sudo`); o
`registrar` registra sempre o servidor que está ao lado dele.

## Confirmado na documentação oficial (code.claude.com e modelcontextprotocol.io, 22/11/2026)

- MCP: versão atual `2026-07-28`; regras da era moderna e da compatibilidade com `initialize`; stdio = uma
  mensagem JSON-RPC por linha; `isError` para erro de execução e de validação; `-32022` para versão não suportada.
- Claude Code: motor v2 com MCP 2026-07-28 (`MCP_SDK_GENERATION`, `MCP_PROTOCOL_NEGOTIATION`); escopo `user` em
  `~/.claude.json`; sintaxe `claude mcp add [opções] <nome> -- <comando>`; `managed-mcp.json` = controle exclusivo.
- Memória gerenciada no Linux: `/etc/claude-code/CLAUDE.md`. Skills gerenciadas: `.claude/skills/` dentro do
  diretório de configuração gerenciada (a doc cita `/etc/claude-code/.claude/skills/<nome>/`). Subagentes
  gerenciados: `.claude/agents/` dentro desse diretório (prioridade mais alta). Frontmatter de skill
  (`name`, `description`, `disable-model-invocation`, `argument-hint`) e de subagente (`tools`, `disallowedTools`
  com `mcp__*`, `model`, `color`).

## Suposições (conferir quando o Claude Code estiver instalado)

- O caminho exato `/etc/claude-code/.claude/agents/` (a doc diz ".claude/agents dentro do diretório gerenciado",
  sem escrever o caminho do Linux).
- Que o hook `PreToolUse` com matcher `mcp__gros__.*` roda para o nosso servidor (spike B) — por isso o portão interno.
- A variável de sessão: o registro guarda `CLAUDE_CODE_SESSION_ID`/`CLAUDE_SESSION_ID` se existirem (não confirmado). Por
  isso o hook `auditoria`, que recebe a sessão na entrada, a completa.
- O formato do `tool_response` de ferramenta MCP no `PostToolUse`: o hook aceita texto, lista de blocos e objeto.
- `@import` dentro do CLAUDE.md gerenciado não foi usado: a doc não diz se pede aprovação; o resumo da máquina vem
  das ferramentas e do hook `SessionStart` (outro pacote).

## Em aberto / limites conhecidos

- **Teste com o Claude Code logado** (o modelo chamando `mcp__gros__*`, o hook `PreToolUse` nessas chamadas,
  `/gros-*` e os subagentes aparecendo em `/skills` e `/agents`): depende de login — passo do dono. A conexão do
  cliente MCP do Claude Code com o servidor já foi comprovada sem login.
- A marca "acabei de tirar snapshot" (`/run/user/<uid>/gros/ultimo-snapshot`, do portão e do servidor) pode ser criada
  pelo próprio usuário: enganaria só o reaproveitamento (pula um snapshot), não o piso. Pelo Bash do agente, mexer nela é
  piso, e marca do futuro não vale.
  Proposta: marca escrita pelo comando de snapshot que roda como root, em `/run/gros/`.
- Uma instalação que passou do tempo fica registrada como `andamento`; o fim dela só aparece no histórico do apt.
- `dev_versoes` mostra o que está em `~/.local/bin` e `~/.cargo/bin`, mas não executa: a pasta é gravável pelo agente, e
  a leitura roda sem pergunta e fora da sandbox do Bash. A versão, o Claude vê pelo terminal.
- Uma chamada por vez (sem cancelamento no meio de um `apt-get`).
