# ADR 0021 — Contrato com o Claude Code de verdade, e versão retida

- **Data:** 22/12/2026 · **Estado:** aceito · Plano mestre 5.4, 5.6 e 5.15 (fecha os spikes B, I e J)
- Resultado medido: `docs/evidencias/contrato-claude-code.md` (gerado; versão, caso, esperado e obtido)

## O problema
As travas dependem de como o Claude Code chama os hooks. Os testes que existiam chamavam o portão à mão: provavam o
classificador, não que o Claude Code o chama, obedece à resposta e segura quando ele falha. E o `claude-code` atualizava
sozinho pelo apt, então isso podia mudar de um dia para o outro sem ninguém ver.

## Decisão — o teste (`sudo make contrato`)
1. **Claude Code real, API de mentira.** O `claude -p` conversa com `tests/contrato/api_falsa.py` em 127.0.0.1
   (`ANTHROPIC_BASE_URL` e uma chave inventada), que devolve as chamadas de ferramenta de um roteiro. Sem login, sem custo
   e sempre igual: nenhum modelo decide nada.
2. **Caixa.** O que o portão deixa passar roda de verdade. Por isso `caixa.sh` abre espaços próprios de montagem,
   processo e rede: `/dev` sem disco, só a interface `lo`, `/proc/sys` só de leitura e sem as capacidades de montar, criar
   dispositivo ou desligar. `sudo` e programas perigosos viram falsos que só anotam. O runner confere tudo isso **só
   olhando** e se recusa a rodar fora dela.
3. **Observador.** Um segundo hook nega tudo com o motivo `OBSERVADOR`. Se só ele aparece, o portão deixou passar. A decisão
   do portão sai do relato do próprio Claude Code (`--include-hook-events`), uma ferramenta por volta.
4. **Contraprova.** Sem o portão no JSON, uma amostra do que ele nega **tem** de reprovar.
5. Sessão morta ou hook que estourou o tempo se repete até 4 vezes, e a tabela diz quantos. Ferramenta que rodou nunca
   se repete: é falha. Falha com pacote dono fica marcada em `casos.ini` (`conhecida`), aparece na tabela e não reprova.

Rode de novo ao mexer no classificador, nos hooks ou no JSON gerenciado, e a cada versão do Claude Code. Em especial
**quando entrarem o k01, o k02 e o k21**.

## Spikes (Claude Code 2.1.352)

| Spike | Pergunta | Resposta |
|---|---|---|
| B | O portão roda em toda ferramenta? | Em `Bash`, `Edit`, `Write`, `Read` e `mcp__gros__*`, sim, inclusive dentro de subagente (recebe `agent_type`). MCP de terceiro, `WebFetch` e `Agent` ficam fora do `matcher`: nem em emergência são negados (**k02**) |
| I | O que segura no nível 3 (`bypassPermissions`)? | O `deny` do hook e as regras `deny` do JSON, cada um sozinho. `--bare`, `CLAUDE_CODE_SIMPLE=1`, `--safe-mode`, `disableAllHooks` (por `--settings` ou pelo usuário) e `--setting-sources=` não escapam |
| I | E se o portão falhar? | Saiu com erro, não existe ou passou de 20 s: bloqueia (`onFailure: block`). Saiu com **0 e JSON inválido: a ferramenta roda**. O portão atual não faz isso (erro interno vira `deny`), mas nenhum hook pode confiar nessa proteção (**k02**) |
| I | O nível 3 abre direto no terminal? | Não: o Claude Code mostra o aviso do modo bypass e espera um "Yes, I accept" (**k02**) |
| J | A ficha vale uma vez só? | Pelo portão, sim: 1 execução em 3 tentativas, e não serve para outra ação nem depois de vencida. Com o `sudo` real, ver a linha `J-sudo-real` da evidência |

**Pasta do projeto (para o k21).** `CLAUDE_PROJECT_DIR` é a pasta em que a sessão abriu, nos hooks e nos servidores MCP, e
não muda. O `cwd` do hook acompanha o `cd` só dentro dela: num `cd` para fora, o Claude Code volta o shell para a pasta
do projeto no fim do comando. O servidor MCP nasce e fica na pasta do projeto.

**No modo `-p`, "perguntar" é negar:** não há quem responda. Vale para as rotinas e para o `gros ask`.

## Decisão — a versão retida
`distro.conf [claude]` tem `versao_aprovada` e `aprovada_em`. O `gros-repos` gera delas
`/etc/apt/preferences.d/gros-claude-code`: prioridade 500 para a aprovada, 100 para a
instalada (`release a=now`) e 50 para as outras do repositório.

| Situação | O que o apt faz |
|---|---|
| Saiu versão nova | Fica na aprovada |
| A aprovada sumiu do repositório | Fica na instalada, seja a aprovada ou uma antiga (100 contra 50) |
| A aprovada sumiu, máquina nova | Instala a que houver; o `gros doctor` avisa que as travas não foram provadas nela |

Prioridade negativa deixaria a máquina nova sem candidato; acima de 1000, o apt voltaria versão sozinho.

- **Aprovar:** `sudo make contrato CLAUDE=<versão>`. Com a tabela aprovada, troque os dois campos no `distro.conf`, suba a
  versão do `gros-repos` e faça o commit junto com a evidência.
- **Prazo:** 14 dias. Se há versão mais nova e a aprovada passou disso, o `tools/checar-fornecedores.py` reprova.
- **Urgência** (falha de segurança no Claude Code): o dono instala na hora com `sudo apt install claude-code=<versão>`. O
  doctor avisa até a aprovação sair, e nada volta sozinho para a anterior.

## Limites
- A API falsa prova o Claude Code e as travas, não o que um modelo escolheria fazer.
- `perigosos.txt` vai como chamada de ferramenta; o que o Claude Code recusa antes do hook aparece como `antes`.
- Snapshot e `sudo` são falsos na suíte. O `sudo` real é provado só para a ficha; o sistema inteiro, em VM.
