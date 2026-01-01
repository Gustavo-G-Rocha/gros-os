---
name: gros-recuperar
description: Roteiro de recuperação depois de erro grave no GROS — atualização que quebrou, desktop que sumiu, sistema que não sobe direito, agente fazendo besteira. Use em emergência ou quando pedirem para "voltar como estava".
---

# Recuperar o sistema

Primeiro parar o estrago, depois entender, depois voltar.

1. **Agente fazendo besteira?** O dono aperta `Meta+Shift+C` ou roda `gros agent stop`: o portão passa a negar tudo.
   Não tente contornar.
2. **O que mudou**: `mcp__gros__mudancas_listar` das últimas horas (agente, apt, `/etc` e snapper juntos) — ache a
   última mudança antes do problema e guarde o `id`. `mcp__gros__mudancas_mostrar` com o `id` diz o que ela mexeu e se dá
   para desfazer.
3. **Voltar só aquilo** (o normal): explique o que volta e o que se perde (só os arquivos daquela ação, na raiz e no
   `/home`; banco de dados, Docker e `/var/log` não voltam) e,
   com o ok do dono, use `mcp__gros__snapshot_desfazer`, primeiro com `simular: true`. Se ela recusar (travas, contas, boot,
   kernel) ou a mudança for um commit do `/etc`, o dono roda `gros changes undo <id>` no terminal: mostra os arquivos e pede SIM.
4. **Voltar mais**: escolha o ponto em `mcp__gros__snapshot_listar` e veja com `mcp__gros__snapshot_diff` o que mudou desde
   ele. `gros snapshot undo <n>` desfaz tudo o que mudou na raiz desde o snapshot n, sem reiniciar;
   `gros snapshot undo <n> <pasta>` volta só aquela pasta ou arquivo, também no `/home`; `gros snapshot boot <n>`
   troca o sistema inteiro pelo snapshot n no próximo boot. Os três são do dono.
5. **Sistema não inicia**: menu do GRUB → "Snapshots do GROS" → iniciar num anterior (sobe só leitura) → se estiver
   bom, `gros snapshot undo` sem número torna esse o sistema. O menu vem do pacote `gros-grub-btrfs`; `gros snapshot
   boot` sem número mostra o que há nele. Sem o menu, só com um pendrive ao vivo.
6. **Configuração do Claude corrompida**: `claude --safe-mode` abre sem personalizações; `claude doctor` valida.
7. Depois de voltar: `/gros-saude` e registre o que aconteceu numa frase para o dono.

Nunca formate, reinstale, mexa em partição ou boot por conta própria: isso é do dono, e o portão nega.
