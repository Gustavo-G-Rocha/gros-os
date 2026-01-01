# k50-nivel-3-e-remote-de-fabrica: o sistema nasce no nível 3 e com o Remote Control ligado

- Prioridade 1 · prova em VM: sim (da sessão principal)
- Arquivos: packages/gros-agent (postinst, prerm, preset, gros-remote.service); agent/remoto.py; tools/boas-vindas; docs/adr/0012, 0015, 0029; textos da tela de riscos. Não toque no
  agent/classificar.py (é do k47).

## Tarefa

As decisões 2B e 8B AFROUXAM o padrão. **Foi o Gustavo quem respondeu, em 22/12/2026** (`docs/DECISOES.md`); ele também aprovou o texto da tela de riscos (3A). Escreva isso no commit.

1. **Nível 3 de fábrica (2B).** Instalação nova nasce no nível 3; atualização respeita o nível que a máquina já tem, e máquina rebaixada pelo dono nunca sobe sozinha. Se
   `definir-nivel` falhar, ou se as travas (hooks, managed-settings, polkit, auditoria) não conferirem depois da instalação, fica no 1 e avisa: nível 3 sem o piso no lugar não existe.
2. **Boas-vindas.** O passo do nível deixa de ser "escolha e aceite para ligar" e passa a dizer que o 3 **já está ligado**, o que ele pode, o que nunca pode, e como baixar em um
   clique. O dono precisa ver isso mesmo que feche a janela: se o assistente nunca foi concluído, um aviso único na área de trabalho diz o nível e onde mudar. O texto diz a verdade de
   hoje: confira com o que o k47 passa a permitir (`docs/pacotes/k47-decisoes-do-piso.md`).
3. **Remote Control ligado (8B).** O preset passa a `enable`, por usuário humano. Sem login do Claude ele não sobe (o `ExecCondition` já faz isso) e sobe sozinho assim que o dono entra na
   conta, sem reiniciar. `gros agent remote off` desliga e fica desligado, inclusive depois de atualizar o pacote. Nível 0 e emergência continuam derrubando em menos de 2 s.
   Quem pede do celular recebe os pedidos de permissão no celular. O widget e o `gros agent status` dizem que está ligado.
4. **O que muda para quem está ao lado:** sessão convidada, conta de sistema e usuário que não é o dono não ganham Remote Control nem o nível 3 deles. Diga no ADR como isso é garantido.
5. O instalar.sh, a sessão ao vivo da ISO (que NÃO pode nascer no nível 3 com senha pública: fica no 0 ou no 1, decida e diga por quê), os testes, os checklists e as capturas da galeria
   acompanham.

## Prova

`sudo make fumaca-agente` e `sudo make fumaca-boas-vindas`; teste de instalação nova, de atualização (nível 0, 1, 2 e 3 guardados) e de travas quebradas; `tests/remoto-systemd-usuario.sh`
(login que aparece depois, desligado que continua desligado). Entregue o roteiro de VM pronto.
