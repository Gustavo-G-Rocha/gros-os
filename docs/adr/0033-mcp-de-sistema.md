# ADR 0033 — Atualizar, desfazer e configurar pelo gros-mcp

- **Data:** 22/12/2026 · **Estado:** aceito (k26); falta a prova em VM (`lab/vbox/testar-mcp-sistema.py`)
- Plano 5.4, 5.5, 5.10 e 5.12 · ADRs 0011, 0012, 0013 e 0020

## Decisão

1. **`pacote_atualizar` não atualiza: chama a rotina `atualizacao-semanal --agora`** numa unidade transitória do systemd, como
   root. Uma tarefa do usuário (`ctx.tarefa`) morreria com a sessão, no meio do dpkg. A unidade se chama
   `gros-atualizacao-agora`, fora do padrão `gros-agent-*` que a parada de emergência derruba; a rotina confere a parada entre
   as etapas. As condições (Modo ROS, bateria, 5 GB, snapshot) saem do código dela, sem cópia.
2. **`snapshot_desfazer` sempre passa ao snapper a lista dos arquivos**, cada um conferido por `classificar.classe_escrita`: o
   que o agente não pode escrever, também não volta. Um só preso recusa a faixa inteira; a resposta traz os que dá para voltar
   e o comando do dono. Módulos do kernel também são presos, porque o `/boot` pode ser outra partição.
3. **O que fica de fora da faixa sem recusar:** `/etc/.git`, `/etc/.etckeeper` e `/var/lib/gros/{agent,rotinas}`, que são o
   histórico, e `/etc/ld.so.cache`, que é trava, muda em quase toda instalação e é refeito com `ldconfig`. Sem isso, desfazer
   qualquer `apt install` seria recusado.
4. **`config_ler` nunca lê como root.** Arquivo fechado é do dono mostrar. Credencial sai `***`, e o `config_escrever` recusa
   texto com `***` novo: gravá-lo apagaria a senha verdadeira.
5. **`config_escrever` passa o caminho real e o texto pelo classificador como se fosse um `Write`.** Só o caminho não bastava:
   uma unidade ou um arquivo do cron em `/etc` roda o que quiser como root. A troca é gravar ao lado, reler e `mv`.
6. **Complemento em vez do arquivo do pacote.** Se há pasta `.d`, a ferramenta recusa e diz o caminho; `arquivo_inteiro=true`
   passa por cima.
7. **O motivo vai na mensagem do commit do etckeeper**, para toda ferramenta que mexe em `/etc` (`auditoria.anotar`).
8. **`agente_pendencia` é leitura** e por isso funciona no perfil Dev e nos níveis baixos. Recusa pedido de credencial, não
   repete a pergunta e para em 15 abertas.
9. **`sistema_energia` abre a janela de confirmação em todos os níveis**, 3 inclusive, para suspender, reiniciar e desligar.
   Nos níveis 1 e 2 o hook pergunta antes, então são duas perguntas. Trocar o perfil de energia não abre janela.
10. **`sistema_modo` se desfaz pelo `gros changes undo`**, que chama a ferramenta de novo com o modo de antes; funciona com o agente
    parado. O perfil de energia trocado por `sistema_energia` não tem volta por ali: o histórico só mostra qual era.

## O que a ordem de serviço pedia e ficou diferente

- `sshd -t` e `visudo -c`: não há como chegar neles. `/etc/ssh` e `/etc/sudoers*` são piso e o portão recusa antes.
- Nomes dos arquivos: o começo é a área da documentação, então `pacotes_atualizar.py` e não `atualizar.py`.
- O menu do GRUB na skill de recuperação já estava descrito.

## Como se prova

`tests/test_mcp_sistema.py` (a rotina e o `gros` são os de verdade; apt, snapper e systemd, falsos), `tests/test_skills.py`,
`tests/perigosos.txt`, `sudo make fumaca-mcp` (apt, sudo-rs, `/etc` e o undo do modo de verdade, sem systemd nem snapper) e, com tudo de
verdade, `python lab/vbox/testar-mcp-sistema.py inst`.
