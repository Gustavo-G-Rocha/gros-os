# k26-mcp-sistema: gros-mcp de sistema: atualizar, desfazer, configurar /etc, ver mudanças e modo, com as skills em dia (portão 4c)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: k13-mcp-base
- Arquivos principais: agent/mcp/gros_mcp/ferramentas/atualizar.py, desfazer.py, config_etc.py e modo.py (novos); tools/gros/cli/changes.py (só cmd_show); agent/skills/ (atualizar, recuperar, explicar, consertar, saude); agent/agents/sysadmin.md; tests/test_mcp_sistema.py e tests/test_skills.py (novos); docs/adr/0033-mcp-de-sistema.md (novo)
- Lacunas que fecha: mcp/5.5-pacote-atualizar, mcp/5.5-snapshot-desfazer, mcp/5.5-config-ler-escrever, mcp/5.5-mudancas-mostrar, mcp/5.5-sistema-energia, mcp/5.5-sistema-modo, mcp/5.5-snapshot-diff, mcp/5.5-agente-pendencia, mcp/5.7-skills-desatualizadas, hooks-skills-ui/5.7-skills-desatualizadas, hooks-skills-ui/5.7-gros-atualizar, instalador-e-riscos/10-4c-ferramentas-mcp, instalador-e-riscos/10-4c-skills-com-texto-velho, documentacao/5.7-skills-texto-velho

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k26 -b wp/k26-mcp-sistema noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0011, 0012 e 0013 e o plano (docs/PLANO_MESTRE_GROS.md) 5.5, 5.7, 5.11 e o Apêndice H. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k26 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): use a classe de MCP_GROS e entregue um parágrafo para o STATUS. Regra 6: esquema, teste e classe. ADR: 0033.
DEPENDE do k13: ctx.tarefa, ctx.confirmar, histórico único e snapshot por classe.

FERRAMENTAS, por ordem de valor, em módulos novos de agent/mcp/gros_mcp/ferramentas/:
1. pacote_atualizar (simular, iniciar, estado): reaproveita agent/rotinas/atualizacao-semanal com --agora, sem duplicar; roda como unidade do systemd para sobreviver à sessão; recusa em Modo ROS, na bateria ou com menos de 5 GB; devolve pacotes (kernel, ROS, Plasma e Claude Code à parte), testes, se houve volta e se precisa reiniciar; nunca reinicia.
2. snapshot_desfazer: mostra o que volta e RECUSA faixa que toca em /etc/gros, /etc/claude-code, sudoers, polkit, snapper, etckeeper ou /usr/lib/gros; aceita lista de arquivos e simular; nunca reverte o registro. É o único caminho do agente: o k01 pôs `gros snapshot undo` pelo shell no piso. snapshot_diff: resumo por pasta e pacote dono, no máximo 200 linhas, sem conteúdo de segredo. As duas falam com o snapper direto; tools/gros/cli/snapshot.py é do k18.
3. config_ler e config_escrever: só /etc; resolve link antes de conferir segredo; prefere drop-in; valida por tipo antes de trocar (sshd -t, visudo -c, systemd-analyze verify, sintaxe de ini, json e yaml); mantém dono e modo; devolve o diff; commit no etckeeper com o motivo.
4. mudancas_mostrar, com `gros changes show <id> --json` (em tools/gros/cli/changes.py mexa só em cmd_show): o quê, quando, motivo, arquivos, como desfazer e se dá.
5. agente_pendencia: registra uma decisão que precisa do dono, com opções e sugestão, sem duplicar e recusando pedido de senha ou token.
6. sistema_modo (chama `gros mode` e devolve o que mudou e o que foi pulado) e sistema_energia (perfil; suspender, reiniciar e desligar pedem clique em todos os níveis).

SKILLS E SUBAGENTE. Atualize gros-atualizar (usa a ferramenta; no plano B, `apt-get upgrade --with-new-pkgs`), gros-recuperar (o menu do GRUB existe: gros-grub-btrfs), gros-explicar, gros-consertar e gros-saude, e ponha as ferramentas novas em agent/agents/sysadmin.md. tests/test_skills.py: pacote, subcomando gros e ferramenta citados em skill sem 'quando existir' têm de existir. Ele nasce com exceção escrita para gros-hardware (k32: cita ros-lyrical-rplidar-ros, que não é o nome do catálogo, e diz que LD06 e micro-ROS não têm pacote) e gros-ros-afinar (k19).
No fim, `make mcp-doc`; docs/gros-mcp.md é gerado: em conflito, regenere. NÃO mexa no servidor (k13) nem nas rotinas (k12): se faltar algo em atualizacao-semanal, peça a ele.

## Prova

pytest: arquivo inválido não substitui o original; desfazer que mexe no nível é recusado; atualizar responde na hora e o estado acompanha; reiniciar sem clique não acontece. `sudo make fumaca-mcp` verde. Na VM: instalar, ver em mudancas_mostrar, desfazer e atualizar pelo tests/mcp_cliente.py.
