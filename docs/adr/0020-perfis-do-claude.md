# ADR 0020 — Perfis do Claude: Operador e Dev

- **Data:** 22/12/2026 · **Estado:** proposto. Provado com o Claude Code 2.1.352 real num Ubuntu 26.04
  (`tests/perfis-claude-code.py`); falta o `lab/vbox/testar-perfis.py`, numa VM instalada pela ISO
- Plano mestre: 5.3, 5.4 e 5.6. Completa os ADRs 0003 e 0038 (portão), 0011 (gros-mcp) e 0032 (quarentena).

## 1. A marca é a pasta em que a sessão abriu

Aberta em `/var/lib/gros/agent/trabalho` (é o que `gros claude` e `gros ask` fazem), a sessão é **Operador**: mexe no
sistema, dentro do nível e do piso. Em qualquer outra pasta é **Dev**: só o projeto. O hook lê `CLAUDE_PROJECT_DIR`, que
não muda com `cd` nem com o `env` de um projeto; o `gros-mcp` usa a pasta em que nasceu. Sem saber, é Dev. Uma variável
do GROS não serviria: o agente a definiria. `GROS_ROTINA=ia-*` é variável porque só tira poder (só leitura, em
qualquer nível). `gros claude` e `gros ask` não dependem da tela de confiança do Claude Code: numa conta que nunca a
aceitou, o `gros ask` abre na pasta certa, roda Bash e alcança o `gros-mcp`.

A pasta é `root:sudo 3770`: um `CLAUDE.md` deixado ali por outra conta seria instrução para o Operador.

| | Operador | Dev |
|---|---|---|
| sudo, pkexec, `gros install`/`svc`… | nível e piso | negado, também dentro de `sh -c`, script, `xargs` |
| `gros-mcp` | nível e piso | só leitura; a escrita nem aparece na lista |
| abrir outra sessão do Claude | nível e piso | negado: seria a porta para o Operador |
| Bash | sem isolamento (`--settings operador.json`) | isolado |

## 2. O isolamento do Dev

É o do próprio Claude Code (bubblewrap), ligado no `~/.claude/settings.json`: usuário novo o recebe do `/etc/skel`; quem
já existia, uma vez, no login, sem trocar nada que tenha. No arquivo gerenciado ele venceria o `--settings` do Operador.

Grava no projeto, no `$TMPDIR`, na quarentena do leitor, no log do ROS (`~/.local/state/ros/log`, que o `gros ros on`
escolhe, e `~/.ros/log`, o de fábrica) e em `~/.cache/gros/dev`. A rede vai a uma lista de domínios, as credenciais comuns
somem, e sem bwrap o Claude não abre (`failIfUnavailable`), em vez de abrir sem cerca.

**Caches à parte.** Com o cache do dono só para leitura, o `ccache` não segue sem cache: a compilação falha. O hook
`contexto` aponta ccache, npm, pip e uv do Dev para `~/.cache/gros/dev` (pelo `CLAUDE_ENV_FILE`). Liberar o `~/.cache/ccache`
seria mais simples, mas o que um comando cercado pusesse ali entraria nas compilações feitas fora da cerca. Custa uma
primeira compilação sem cache e até 5 GB, o teto de fábrica do ccache.

- **O preço:** o Bash do Dev não vê serial, vídeo, nem os nós ROS de fora. Para olhar, as leituras do `gros-mcp`; para
  mexer no robô ligado, o Operador. `excludedCommands` com `ros2` ficou de fora: `ros2 run` roda qualquer coisa.
- **Publicar é do dono.** Sem as chaves e os tokens, `git push` e `gh` com login não devem funcionar no Dev (não testado):
  faça no seu terminal, ou peça ao Operador depois de conferir.
- **Mascarar credencial** em vez de esconder exigiria abrir o TLS de tudo: não.
- **Projeto que mexe na cerca** ganha do ajuste do usuário no Claude Code: com o bloco `sandbox`, com
  `additionalDirectories` ou com regra `Edit`, `Write` ou `WebFetch` em `allow`. O portão então pergunta a cada comando que
  não é leitura, e diz qual arquivo foi. Arquivo que existe e não dá para entender conta como mudança, porque o Claude Code
  lê coisas que um leitor de JSON comum recusa (UTF-8 com BOM, UTF-16). Numa worktree vale também o `settings.local.json` do
  checkout principal. O dono que respondeu "não pergunte mais" a um site passa a ver a pergunta: a saída é levar a regra
  para o `~/.claude/settings.json`.

## 3. O AppArmor do 26.04 precisou de uma exceção

De fábrica, o `bwrap` abre no 26.04, mas os filhos dele ficam sem `CAP_SYS_ADMIN` (`unpriv_bwrap`), e o Claude Code
2.1.352 cria outro namespace lá dentro: **todo** comando do Dev falhava. O `postinst` põe uma linha no ponto de extensão do
próprio perfil (`/etc/apparmor.d/local/bwrap-userns-restrict`) que deixa os filhos no perfil do `bwrap`. Remover o pacote a tira.

- **O preço:** qualquer programa do usuário consegue, pelo `bwrap`, namespaces com capacidades, que o Ubuntu restringe para
  esconder falhas do kernel. Aceito porque o código que o Claude roda passa a ficar cercado, e lá dentro não cria namespace.
- **Trocas recusadas:** `sysctl` desligando a restrição (vale para todo programa); o perfil da documentação da Anthropic
  (deixa o `bwrap` sem perfil nenhum e disputa com o do Ubuntu); `allowAllUnixSockets` (abre o Docker e o D-Bus ao comando
  cercado); liberar só a capacidade (o `audit deny` do Ubuntu ganha: testado).
- O `gros doctor` repete o namespace de dentro. Só rodar o `bwrap` dava "ok" com tudo quebrado.

## 4. O que a marca não garante

- Não é isolamento entre as duas: é o mesmo usuário. Quem quiser enganar de fora do Claude (um programa que o dono roda)
  edita o `~/.claude/settings.json` ou abre o Claude na pasta certa.
- O isolamento cobre o Bash. `Write`, `Edit` e MCP passam pelo portão, não pela cerca.
- **Hook, servidor MCP e outros programas que o projeto configura** (`.claude/settings.json`, `.mcp.json`) rodam fora da cerca
  e sem passar pelo portão, com tudo o que a sua conta alcança. O que os segura é a tela de confiança do Claude Code: em
  repositório que você não conhece, leia a pasta `.claude` antes de aceitar. `claude -p`, e pasta dentro de outra que você
  já aceitou, nem mostram a tela.
- `.env` dentro do projeto não some: no Linux o isolamento ignora regra com curinga (`Read(**/.env)`), diz o `claude doctor`.
  O portão barra o `cat .env`, não um programa do projeto que abra o arquivo.
- Um `.mcp.json` de projeto pode registrar o `gros-mcp` com outro nome e outra pasta. O hook o vê como MCP de terceiros,
  e o servidor confere também o `CLAUDE_PROJECT_DIR`, que esse arquivo pode falsear: por isso o Claude Code pergunta
  antes de ligar servidor de projeto. Responda que não.
- Claude Desktop e VS Code abrem sempre como Dev.
