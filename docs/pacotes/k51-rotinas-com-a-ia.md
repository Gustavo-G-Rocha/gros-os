# k51-rotinas-com-a-ia: a IA conduz a atualização semanal, e as rotinas rodam na tela de login

- Prioridade 1 · prova em VM: sim (da sessão principal: `lab/vbox/testar-rotinas.py`)
- Arquivos: agent/rotinas; packages/gros-agent (unidades e postinst); tools/gros/cli/agente.py; docs/adr/0012. Não toque no agent/classificar.py (é do k47).

## Tarefa

1. **Atualização semanal conduzida pela IA (12B; plano 5.10 e 5.14).** A IA lê o que vai mudar (lista do apt, novidades, o que quebrou antes), decide a ordem e o que segurar, manda atualizar,
   confere, volta atrás se precisar e escreve o relatório em português. O que não muda: teste antes, snapshot, teste depois, comparação e volta automática continuam **no script**, que
   roda como root e é quem executa. A IA pede etapas a ele por uma interface curta (listar, segurar pacote X, atualizar, conferir, desfazer) e nunca tem um shell de root. Texto que vem de
   changelog ou de saída de pacote é dado, não ordem (portão 4c, injeção).
2. **Reserva.** Sem internet, sem login, sem cota do plano, com a IA respondendo errado ou passando do tempo, o script fixo de hoje faz tudo sozinho, na mesma noite. Nunca os dois ao mesmo
   tempo; nunca fica no meio. Teste cada um desses casos com um `claude` falso.
3. **Gasto.** Uma chamada curta por semana, com teto de tempo e de voltas; diga no ADR quanto mediu com o falso e como o dono desliga só a parte da IA (volta ao script fixo) por
   `/etc/gros/agent.conf`.
4. **Rodar na tela de login (13B).** A limpeza do ROS, a medição mensal e a explicação da IA rodam sem o dono ter entrado: o `systemd` do usuário dono sobe no boot (linger), só para ele, ligado
   pelo pacote ou pelo primeiro login, e desligado na remoção. Confira que nada que precisa de tela sobe nessa hora e estraga o login (mensageiro, notificações, extensões do VS Code,
   `gros-remote`): o que precisa de sessão gráfica espera por ela. O aviso aparece quando ele entrar.
5. **11A** já está pronta (de dia, com o PC parado e na tomada): só confira que vale também com a IA conduzindo.
6. A medição mensal não pode rodar com alguém usando o PC, nem com jogo ou simulação abertos.

## Prova

`tests/test_rotinas.py`, `tests/rotinas-systemd-usuario.sh` (com linger, sem sessão), `sudo make fumaca-agente`, e o `lab/vbox/testar-rotinas.py` com os casos novos prontos para a sessão
principal: semana boa, pacote que quebra, IA que erra, sem rede, sem login.
