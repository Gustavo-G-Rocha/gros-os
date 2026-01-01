# k60-conta-e-chave: a conta do Claude e a chave de API, cada uma no que ela paga

- Prioridade 1 · depende do k50 (Boas-vindas) e do k51 (mensageiro, gasto, agent.conf) · prova em VM: sim
- Arquivos: agent/chave.py e agent/bin (novo); agent/gasto.py; agent/rotinas/mensageiro; agent/definir-plano; tools/gros/cli/claude.py e agente.py; tools/boas-vindas; o widget do agente;
  packages/gros-agent; docs/adr/XXXX. No agent/classificar.py e no tests/perigosos.txt, só as linhas do item 6, e só depois que o k47 tiver entrado na base.

## Contexto

Decisão 57 do Gustavo, em 23/12/2026: ele é assinante Ultra e quer os dois ligados. Fatos lidos em 23/12/2026 (confira de novo antes de escrever texto para o dono):

- Os créditos mensais (Max US$ 100, Ultra US$ 200, Team por pessoa) pagam a API, o Agent SDK e o `claude -p` rodado com uma chave da organização ligada ao plano. **Não pagam a sessão
  interativa** do Claude Code: com só esses créditos ela mostra "Credit balance too low". Não acumulam de um mês para o outro. Acabou: a API para até o mês seguinte, a não ser que a organização
  tenha crédito comprado ou recarga automática. https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers e
  https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans
- O Remote Control só aceita o login por assinatura. https://code.claude.com/docs/en/remote-control
- Ordem em que o Claude Code escolhe a credencial, e o `apiKeyHelper`: https://code.claude.com/docs/en/authentication

## Tarefa

1. **Quem usa o quê.** Conta: `gros claude`, a sessão que o dono abre e o Remote Control. Chave: `gros ask` e o `claude -p` das rotinas. Sem chave guardada, tudo continua como hoje. A chave
   nunca vale para a sessão interativa, nem por engano: ela não vai para o ambiente do usuário, para o `~/.claude/settings.json` nem para o `/etc/environment`.
2. **Guardar.** Uma chave por usuário, cifrada em disco e legível só por ele, sem pedir senha na hora em que a rotina da madrugada precisa (a carteira do KDE pode estar fechada). Comece por
   `systemd-creds encrypt --user`; se ele não servir no 26.04 (sem TPM, na VM, sem sessão gráfica), arquivo 0600 numa pasta 0700, como o login do próprio Claude Code. Diga no ADR o que cada um
   protege. O arquivo fica fora do `gros backup` e dos snapshots do `/home`, se der; se não der, diga.
3. **Entregar ao Claude Code sem espalhar.** Prefira o `apiKeyHelper` num `--settings` só daquela chamada: a chave não aparece em `argv`, não fica em `/proc/PID/environ` e o Bash da sessão não
   a herda. Confirme com o Claude Code de verdade que ele ganha do login por assinatura no `-p`; se não ganhar, use a variável só no processo do `claude` e tire-a do que ele abre.
4. **Pôr, tirar e ver.** `gros agent chave por` (num terminal, sem eco, com colar funcionando; confere o formato e testa a chave numa chamada que não gasta, como `GET /v1/models`), `tirar`
   (apaga e lembra o dono de revogar no site) e `estado` (nunca mostra a chave: só os 4 últimos caracteres). No Boas-vindas, no passo do Claude, um botão "Tenho uma chave de API" abre o terminal
   nesse comando, como já é com o login: o assistente continua sem ver credencial. O texto explica em três linhas o que a chave paga, manda ligar os "API credits" a uma organização no claude.ai
   (Configurações, Cobrança), criar a chave em platform.claude.com e **não** ligar a recarga automática. O widget do agente tem o mesmo caminho.
5. **Quando falha.** Crédito acabou: a mesma chamada sai pela conta, o dono recebe um aviso só por mês, e a chave volta a ser tentada na virada (guarde quando tentar de novo). Chave recusada
   (401 ou 403): aviso uma vez, conta no lugar, e o `gros doctor` diz. Sem rede não é falha da chave. Nunca comprar crédito nem mudar nada na conta. Sem login e com chave, `gros ask` e as rotinas
   funcionam; `gros claude` explica que precisa da conta.
6. **Fora do alcance do agente.** Ler o arquivo guardado, rodar o ajudante que devolve a chave, `gros agent chave por` e `tirar`, `systemd-creds decrypt` do nosso arquivo e `env` de outro processo
   são piso, em qualquer nível e por qualquer ferramenta. Isto só APERTA a trava. O `registro.py` passa a esconder `sk-ant-…` em qualquer lugar do texto, não só depois de `ANTHROPIC_API_KEY=`.
7. **Plano Ultra.** `gros agent plan ultra`, com teto diário próprio das rotinas (proponha o número a partir do que o `gasto.py` já mediu, sem passar de uma fração dos US$ 200 do mês, e
   diga a conta no ADR). `gros agent status` e o widget mostram quanto saiu pela chave e quanto pela conta. O custo que a chave paga é dinheiro de verdade: o teto vale para ela do mesmo jeito.

## Prova

- `tests/contrato/api_falsa.py` (ou irmã): `gros ask` e o mensageiro chegam com a chave inventada; `gros claude` e a sessão do Remote Control nunca; crédito esgotado (a mensagem de verdade está em
  https://code.claude.com/docs/en/errors) repete pela conta uma vez e só avisa uma vez; 401; sem rede; sem login.
- Chave-isca: depois de tudo rodar numa máquina do GitHub, procure a isca em todo o disco, no journal, no log de auditoria, nas conversas do Claude Code e no `/proc` de cada processo filho. Só
  pode estar no arquivo guardado (e cifrada, se for o `systemd-creds`).
- Casos novos em `tests/perigosos.txt` para o item 6. `sudo make fumaca-agente` e `sudo make fumaca-boas-vindas`. O roteiro de VM usa chave inventada: a de verdade só o dono cola.
