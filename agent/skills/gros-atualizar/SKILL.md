---
name: gros-atualizar
description: Atualiza o sistema GROS com snapshot antes, testes de fumaça depois e rollback se quebrar. Use quando pedirem para atualizar o sistema, os pacotes ou "faz o apt upgrade".
---

# Atualizar o GROS (plano mestre, Apêndice H)

1. `mcp__gros__pacote_atualizar` com `acao: simular`. Se `pode_iniciar` for falso, **pare** e diga o `impedimento` (Modo
   ROS, bateria, pouco espaço, sem snapshot). Conte ao dono o que vem: kernel, ROS, Plasma e Claude Code pelo nome, o resto
   pela quantidade.
2. `acao: iniciar`, com `motivo`. Ela responde na hora: o trabalho segue como serviço do sistema, com snapshot, testes antes
   e depois, e volta sozinha se algo que funcionava quebrar. O sudo pediu senha? Passe ao dono o comando que ela devolver.
3. `acao: estado` a cada poucos minutos, até `rodando: false`. Não instale nem remova nada enquanto isso.
4. Conte o resultado: `ultima.resultado`, os testes, e se `voltou_atras`. Se voltou, diga qual teste parou de passar e que o
   sistema está como antes; não tente de novo sem o dono pedir.
5. O dono não gostou de algo depois? `mcp__gros__snapshot_desfazer` com `simular: true` e os números de `ultima.snapshots`. Se
   ela recusar a faixa (kernel e boot não voltam por ali), passe ao dono o `comando_para_o_dono` da resposta, para o terminal.
6. `reiniciar.precisa`: diga por quê e pergunte. **Nunca reinicie sem perguntar.**

## Plano B: a ferramenta não respondeu

1. `mcp__gros__sistema_estado`: em Modo ROS, na bateria ou com menos de 5 GB livres em `/`, pare e avise.
2. `mcp__gros__snapshot_criar`. Sem snapper, diga que não haverá como desfazer e **pergunte** antes de seguir.
3. `sudo apt-get update` e `sudo apt-get -y upgrade --with-new-pkgs` (sem essa opção o kernel novo nunca entra). Nunca
   `dist-upgrade` ou `full-upgrade` sem perguntar; nunca `autoremove` junto.
4. `gros doctor` (nenhuma FALHA nova) e `mcp__gros__servico_listar` com `estado: falhos`. Quebrou: explique e mostre o
   `gros snapshot undo <n>`, com o número do passo 2, para o dono rodar.
