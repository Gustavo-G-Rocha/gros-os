# k17-remote-control: Remote Control como serviço de usuário, desligado por padrão, com gros agent remote (portão 4d, spike A)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: k00-terreno
- Arquivos principais: packages/gros-agent/raiz/usr/lib/systemd/user/gros-remote.service (novo); agent/remoto.py (novo); packages/gros-agent/montar.d/remoto.sh (novo); tools/boas-vindas/boasvindas/logica.py e textos.py (passo 5); tests/test_remoto.py (novo); docs/adr/0029-remote-control.md (novo)
- Lacunas que fecha: cli/5.8-agent-remote, agente-niveis/5.2-remote-control, hooks-skills-ui/5.8-remote-control, rotinas-e-distro/5.15-A-remote-control-como-servico, instalador-e-riscos/10-4d-remote-control

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k17 -b wp/k17-remote-control noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0012 e 0015 e o plano (docs/PLANO_MESTRE_GROS.md) 5.4 (limites do nível 3), 5.8, 5.15 e o Apêndice E. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k17 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01, que já põe `gros agent remote on|off` e ligar a unidade no piso): entregue um parágrafo para o STATUS. Nada de credencial: usar de verdade depende do login do Gustavo. ADR: 0029.
PRÉ-REQUISITO: fx-agente e fx-boasvindas-tema juntos.

CONTEXTO. O portão 4d é 'você pede uma tarefa pelo celular e acompanha no PC'. `gros agent remote` hoje responde 'ainda não foi construído' e o passo 5 do assistente só guarda a escolha.
1. UNIDADE de usuário gros-remote.service no gros-agent: `claude remote-control --name` com o nome da máquina, na pasta do Operador (/var/lib/gros/agent/trabalho, do k21; a de hoje se ela não existir), com condições de login existente e de não haver /etc/gros/agent.disabled, aprovação pelo celular (GROS_APROVACAO_NA_TELA=0; confira como o fx-agente deixou essa variável) e reinício com espera de 60 s. NUNCA ligada pelo pacote. O servidor sai sozinho depois de uns 10 minutos sem rede: descubra com que código, porque Restart=on-failure não religa saída 0. Confira na documentação oficial as opções atuais e que token de `claude setup-token` não serve.
2. COMANDO em agent/remoto.py (o k00 já desvia `gros agent remote` para cli(acao, valor) e soma estado() e linhas() no status). `on`: só num terminal de verdade; recusa no nível 0, em emergência e sem login; mostra o risco (quem controla a sessão controla uma máquina com sudo) e a recomendação de dispositivos confiáveis; roda o servidor uma vez em primeiro plano para as perguntas que o serviço não consegue responder (confiar na pasta e ativar o Remote Control) e só diz que ligou se a unidade continuar de pé. `off` nunca pede nada. `status` mostra ligado, desligado ou caído, e por quê.
3. EMERGÊNCIA. agent/operar.py já cita gros-remote.service na lista de parada: prove que ela derruba o servidor e que `gros agent start` não o religa sozinho se o dono não o tinha ligado.
4. ASSISTENTE, passo 5 (tools/boas-vindas/boasvindas/logica.py e textos.py, só esse passo): abre num Konsole em vez de rodar sem terminal, e some o 'ainda não construído'. Não refaça as capturas versionadas: a sessão principal faz isso depois da junção.
5. PLANO B. Se não ficar estável sem terminal, tmux gerenciado pela unidade, com o motivo no ADR.
NÃO FAÇA: não mexa no portão (k02) nem nos widgets (k30, que lê seu estado()).

## Prova

pytest com systemctl e claude falsos: on sem terminal, sem login, no nível 0 e em emergência recusa; off desliga sempre; status explica. `systemd-analyze --user verify` limpo. Com login: tarefa pedida pelo celular aparece no PC, 12 minutos sem rede e o serviço volta, `gros agent stop` derruba.
