# k37-casos-agente-em-vm: Roteiros de VM do agente sem login: níveis, liberação, emergência em 2 s, canais do desktop e gros-mcp (4b, 4d, 4g)

- Prioridade 1 · uso da forja: nenhum · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: lab/vbox/caso-agente.py (novo); lab/vbox/caso-mcp.py (novo); tests/test_casos_agente.py (novo)
- Lacunas que fecha: agente-niveis/5.4-nivel3-em-vm, agente-niveis/5.2-widget-atalho-emergencia-em-vm, mcp/5.5-prova-em-vm, hooks-skills-ui/5.8-canais-em-vm, instalador-e-riscos/10-4d-prova-desktop

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k37 -b wp/k37-casos-agente noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, lab/vbox/vm.py, os ADRs 0006, 0011 e 0012 e o plano (docs/PLANO_MESTRE_GROS.md) 5.4, 5.6, 5.8 e 10 (Fase 4). A auditoria leu o commit acf8915. Os roteiros rodam no Windows, em Python só com a biblioteca padrão, numa VM gros-lab-* já instalada que a sessão principal entrega; para entrar no sistema instalado, reaproveite o jeito dos roteiros do commit 690dfe4. Uma VM por vez, em horário combinado. Sem push; não edite STATUS.md, o plano nem vm.py (k09): entregue um parágrafo para o STATUS.

CONTEXTO. Boot, instalação, primeiro boot e snapshots pelo GRUB já têm roteiro na sessão principal. O que é do agente está marcado 'só falta provar em VM', mas ninguém escreveu a prova: sem script, vira conferência de olho a cada ISO.
CONTRATO: `python lab/vbox/<caso>.py --vm NOME --saida PASTA` sai 0 se passou e grava PASTA/resultado.json com caso, passou, inicio, fim, vm, iso, numeros, evidencias e falha, mais as capturas. A noite do k09 chama assim.
1. caso-agente.py, sem login no Claude, como o usuário comum:
- níveis 0 a 3: manda ao hook portao-de-risco os JSON que o Claude Code mandaria (molde em tests/fumaca-agente.sh) e confere leitura, sistema, sensível, piso e negado em cada nível;
- nos níveis 1 e 3, 'instala o htop' pelo caminho portão, comando e auditoria: snapshot, registro, `gros changes list` e undo;
- piso negado vira pendência, o dono libera, passa uma vez e volta a ser negado;
- grupo e sudo sem senha só depois de sair e entrar; assistente e `gros agent level` dão o mesmo resultado;
- emergência por Meta+Shift+C, botão do widget e terminal, nos níveis 1 e 3, com um processo claude falso que ignora TERM: menos de 2 s até não haver processo nem rotina, portão negando até leitura, e `gros agent start` devolvendo tudo;
- soquete do registro ativado pelo systemd e timers agendados;
- canais: widget com nível e pendências, Meta+C abre o Operador, diálogo de aprovação com Permitir e Negar, notificação aparece.
2. caso-mcp.py: todas as ferramentas do gros-mcp por tests/mcp_cliente.py, como o usuário, tema e notificação dentro da sessão Plasma, conferindo o efeito (serviço parado e religado, snapshot na lista, tema trocado) e o registro automático do servidor no primeiro login.
Item que depende de pacote ainda não junto (k02, k18, k21, k26) sai 'não se aplica' com o nome do pacote, nunca verde. Escreva os casos já e rode de novo quando eles entrarem.
NÃO FAÇA: não conserte produto aqui; registre a falha com log e captura e diga de quem é.

## Prova

pytest com um vm.py falso cobrindo passou, falhou e não se aplica. No laboratório: os dois casos rodando sozinhos numa VM instalada, com resultado.json e capturas; uma trava desligada de propósito faz o caso reprovar.
