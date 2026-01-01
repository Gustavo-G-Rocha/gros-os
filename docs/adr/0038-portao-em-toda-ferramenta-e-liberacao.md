# ADR 0038 — Portão em toda ferramenta, liberação por id e nível pelo terminal

- **Data:** 22/12/2026 · **Estado:** proposto (pacote k02; falta a prova em VM, regra 5)
- Completa os ADRs 0003 e 0012. Plano mestre 5.4, 5.6 e 5.12.

## 1. O portão roda em toda ferramenta
Sem matcher no `PreToolUse`. Emergência e nível 0 negam tudo, inclusive WebFetch, Agent, MCP de terceiro e ferramenta que
ainda não existe. Fora de Bash, edição, leitura e `mcp__gros__*`, ele nega, pergunta ou se cala, e **nunca devolve
`allow`**: um `allow` pularia a pergunta que o Claude Code faz nos níveis 1 e 2. Toda negação vai para o journal.

O modo de uma sessão só muda quando ela reabre. Aberta no nível 3 (`bypassPermissions`) e com o nível já em 1 ou 2, ela
aprovaria tudo em que o portão se cala; ali ele passa a perguntar.

`disableSkillShellExecution`: comando embutido em skill não dispara o `PreToolUse`. O evento `PreSkillShellCommand`
(2.1.332 em diante) permitiria classificá-lo; fica para quando uma skill nossa precisar.

## 2. Ficha: pasta do usuário, arquivo do root
O portão roda como o usuário e precisa **gastar** uma ficha que ele não consiga **fabricar**, sem sudo (no nível 1 não há
sudo sem senha). `/run/gros/fichas/<uid>/` é do usuário, que pode apagar o que está nela; o arquivo é do root. As tentativas
que sobram e o que barra cada uma estão no começo de `agent/ficha.py`.

- A pendência guarda ferramenta e alvo inteiros em `~/.local/state/gros/agent/pendencias/<id>.json` (0600, 7 dias). O
  agente consegue adulterar esse arquivo. Por isso a ficha sai do **texto mostrado** ao dono, nunca de um hash guardado.
- O portão cita só o id. Um comando escrito pelo agente, entre aspas, colado no terminal do dono, rodaria o `$(…)` dele.
- Caractere invisível ou que muda a ordem da tela aparece como `<U+202E>`.
- Não se libera: `negado`, piso do `gros-mcp` (que recusa também por dentro) e credencial (regra `deny` ganha de hook).
  `~/.claude.json` e `~/.config/kwalletrc` são segredo para o portão mas ficam fora do `deny`, para poder liberar.

## 3. Nível e grupo
`definir-nivel` cuida do grupo `gros-agent` para o terminal e para o assistente. A regra é a do ADR 0012 §10: **só entra no
grupo quem tem o intermediário do sudo ligado**; sem ele, sai. A ordem de serviço pedia pôr sempre, o que daria
`NOPASSWD: ALL` ao agente por baixo do piso. Descer usa o `baixar-nivel` do assistente (polkit, sem senha) e cai no sudo
fora da sessão gráfica. Repor o 2 ou o 3 pede senha, porque pode mexer no grupo.

## 4. Remoção
O dpkg deixa os conffiles até o purge. O `10-gros-base.json` sobrava apontando para hooks que sumiram, com
`onFailure: block`, e o Claude Code negava tudo. O `prerm remove` o guarda em `/var/lib/gros/agent`, e o `preinst` o devolve
**antes** de desempacotar (conffile ausente o dpkg entende como apagado pelo dono, e não reinstala). Sessão do Claude aberta
durante a remoção fica sem portão: o `prerm` manda fechar. O Remote Control não tem janela, então o próprio `prerm` o para
antes de tirar as travas, e avisa se não conseguiu. O link que o liga é do dono e fica: reinstalar o religa no login seguinte.

## 5. Encaixe do perfil (k21)
`agent/perfil.py` com `regra(dados, ferramenta, entrada, classe, nivel)`: devolve algo vazio ou `("deny" | "ask", motivo)`.
Só aperta. Qualquer outra resposta, erro ou `sys.exit` nega.

## Como se prova
`tests/test_pendencias.py`, `tests/test_portao.py`, `tests/test_ganchos.py`, `tests/test_operar.py` e, com root e usuário de
verdade, `tests/fumaca-agente.d/10-liberacao-e-nivel.sh`.
