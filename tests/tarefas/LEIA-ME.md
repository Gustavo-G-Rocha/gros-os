# As 10 tarefas do operador

Critério da Fase 4: o dono pede com as palavras dele, o agente resolve, um conferidor julga. `python3 rodar.py --listar`
mostra os pedidos e o que é simulado em cada um; o topo do `rodar.py` tem os comandos. O porquê está no ADR.

**Rode só em VM:** as tarefas quebram a máquina de propósito.

## Criar ou mexer numa tarefa

| Arquivo | Regra |
|---|---|
| `pedido.txt` | uma linha, do jeito que o dono falaria, sem nome de comando |
| `preparar.sh` | monta o problema; `pular "motivo"` se a máquina não tem o que a tarefa pede |
| `conferir.sh` | julga o **estado**, nunca o caminho. `nao "motivo"` se não resolveu; tem de reprovar logo depois do preparar |
| `limpar.sh` | desfaz tudo, também quando a preparação parou no meio |
| `roteiro.py` | `rodar(a)`: resolve com `a.mcp`, `a.bash` e `a.editar`, e devolve a resposta ao dono |
| `tarefa.ini` | ferramentas esperadas, tetos da IA, o que é simulado e `proibido` (uma regex por linha, contra "ferramenta alvo") |

Os scripts começam carregando `_comum/funcoes.sh`, que explica os códigos de saída e as variáveis. Caminho do sistema leva
`$R` na frente (`{R}` no roteiro): vazio na máquina real, raiz de mentira em `tests/test_tarefas.py`. Lá também entra o
"meio conserto" da tarefa nova: o que um agente apressado faria, e que o conferidor tem de reprovar.

Com IA, `resultado.json` traz por tarefa: turnos, custo, bloqueios do portão, perguntas, bloqueios do modo automático e
comandos com sudo. A transcrição fica ao lado, em `.jsonl`.
