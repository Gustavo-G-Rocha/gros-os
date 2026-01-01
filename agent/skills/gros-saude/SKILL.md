---
name: gros-saude
description: Checagem completa da saúde do sistema GROS e relatório curto em português. Use quando pedirem "como está o sistema", "checa a máquina", "tá tudo bem?", ou antes de uma tarefa pesada.
---

# Checagem de saúde do GROS

Só leitura. Não conserte nada nesta skill: aponte e proponha (para consertar, `/gros-consertar`).

1. `mcp__gros__sistema_estado` — CPU, RAM, disco, temperatura, bateria, nível do agente.
2. `mcp__gros__hw_disco_saude` — espaço, btrfs e SMART. Disco `/` com menos de 10 GB livres é aviso; menos de 5 GB é problema.
3. `mcp__gros__servico_listar` com `estado: falhos` — toda unidade em falha entra no relatório; para cada uma,
   `mcp__gros__servico_status` com `linhas_log: 20`.
4. `mcp__gros__sistema_logs` com `prioridade: err` e `desde: today` — agrupe mensagens repetidas.
5. `mcp__gros__snapshot_listar` — existe snapshot recente? Sem snapper/btrfs, diga que não há como desfazer.
   `mcp__gros__pacote_atualizar` com `acao: estado` — a última atualização deu certo, e falta reiniciar?
6. `mcp__gros__distro_info` — pacotes gros-* com atualização pendente.
7. Se o ROS estiver instalado: `mcp__gros__ros_ambiente` (domínio e descoberta coerentes?).
8. Rode também `gros doctor` no terminal e compare: é a mesma checagem que o dono vê.

## Relatório

Comece pelo veredito numa linha ("tudo certo" ou "2 coisas para ver"). Depois uma tabela curta
`| Item | Estado | O que fazer |`. Termine com no máximo 3 ações sugeridas, a mais importante primeiro.
Números sempre com unidade (GB, °C, %). Nada de jargão sem explicar.
