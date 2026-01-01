# ADR 0029 — Remote Control como serviço do usuário, desligado por padrão (`gros agent remote`)

- **Data:** 22/12/2026 · **Estado:** aceito para a construção; falta provar com o login do Gustavo e o celular (portão 4d)
- Plano mestre 5.4 (limites do nível 3), 5.8, 5.15 (pergunta A), 13.2 pergunta 7 · `docs/DECISOES.md` nº 8
- Documentação lida em 22/12/2026: `https://code.claude.com/docs/en/remote-control` e a parte de Remote Control de
  `https://code.claude.com/docs/en/errors`

- **Atualização de 23/12/2026 (ADR XXXX (nível 3 e Remote de fábrica)):** vem **ligado**, e sobe sozinho quando o login aparece. Os itens 2, 3 e 4 e a
  parte de emergência abaixo já estão no estado novo.

## Decisão

1. **O servidor é a unidade de usuário `gros-remote.service`**, que roda `claude remote-control --name <máquina>
   --spawn=same-dir` na pasta do Operador (`/var/lib/gros/agent/trabalho` se existir, senão `/var/lib/gros/agent`).
   `--spawn` evita uma das perguntas que o serviço não responde.
2. **Vem ligado, e só sobe para o dono.** O preset é `enable`, aplicado para todos os usuários só na instalação nova; a unidade
   recusa conta de sistema, conta que não administra a máquina e a sessão ao vivo.
3. **`gros agent remote on` só roda num terminal** e recusa em emergência, no nível 0, sem o Claude Code e sem login.
   Mostra o risco e pede `SIM`. Depois roda o servidor uma vez em primeiro plano, porque a primeira vez faz perguntas
   (`Trust <pasta>?` e `Enable Remote Control?`) e a documentação manda respondê-las num terminal. O código de saída
   desse passo não decide nada (o do Ctrl+C não é documentado): só vale como ligado se o serviço ficar 20 s de pé com
   o mesmo processo. Senão, mostra a última linha
   do servidor e fica como estava antes do comando.
4. **`off` grava a escolha, para e mascara no usuário, sem perguntar nada**, em qualquer estado, e só diz que desligou depois de conferir. Fica
   desligado depois de atualizar o pacote.
5. **Quem aprova é o celular:** a unidade passa `GROS_APROVACAO_NA_TELA=0`, que o hook `aprovacao-na-tela` lê também
   instalado. Sem isso, o diálogo abriria na tela do PC vazio. A variável só tira o diálogo; o portão não a consulta.
6. **`Restart=always`, 60 s.** O servidor sai sozinho depois de uns 10 minutos sem rede, e a documentação não diz com que
   código. Com `on-failure`, um 0 o deixaria fora do ar. Sem login, no nível 0 ou em emergência o `ExecCondition` barra
   a subida, e aí o systemd não insiste.
7. **Login:** só o login por assinatura serve. Chave de API e token do `claude setup-token` são recusados pelo servidor,
   e passam na frente do login se estiverem no ambiente: a unidade os tira. O GROS só confere se
   `~/.claude/.credentials.json` existe; nunca o lê.

## Emergência

`gros agent stop` para a `gros-remote.service` e a `gros-remote.path`, a espera do login. A unidade dá 1 s ao servidor e mata o grupo
inteiro (portão 4b: menos de 2 s). `gros agent start` não religa o Remote Control, nem se estava ligado: o status diz
"ligado, mas CAÍDO", e ele volta com `gros agent remote on` ou no próximo login.

## Estado, para quem lê

`gros agent status json` traz `"remote": {"estado": "ligado|esperando|desligado|caido|desconhecido", "motivo": "…"}`.
"esperando" = ligado, mas falta o login ou o Claude Code; ele sobe sozinho quando isso se resolve.

## O que isto não garante

- Quem controla a conta Claude controla a máquina. O que limita é o de sempre: piso, nível e dispositivos confiáveis
  (`Require trusted devices`, nas configurações da conta). O GROS não consegue ver se essa opção está ligada.
- Baixar para o nível 0 derruba o servidor (o `definir-nivel` para o serviço de todos os usuários).
- Só funciona com a sessão do usuário aberta: não ligamos o `linger`.
- Pasta nova pede confiança de novo. Se o k21 criar `trabalho` com o serviço ligado, ele cai com "Workspace not trusted"
  no status, e `gros agent remote on` resolve.

## Plano B (não adotado)

Rodar dentro de um `tmux` gerenciado pela unidade. A documentação prevê o servidor "in a script or a service", desde que as
perguntas já tenham sido respondidas num terminal. Só vale trocar se a prova com login mostrar queda sem terminal: o
`ExecStart` vira `tmux -L gros-remote new-session -d …`, com `Type=forking`.

## Prova

- `tests/test_remoto.py`: recusas, ordem do `on`, `off`, status, emergência, unidade e pacote (programas falsos).
- `tests/remoto-systemd-usuario.sh`: a unidade no systemd de verdade, com um `claude` falso: sem login não sobe nem
  insiste; volta depois de sair com 0 e com 1; a emergência derruba um servidor que ignora o TERM; `on` e `off`.
- Claude Code 2.1.352 de verdade, num Ubuntu 26.04, sem login (22/12/2026): o apt o põe em `/usr/bin/claude`, as opções da
  unidade existem, e sem login ou com token do `claude setup-token` ele recusa e sai com 1, com e sem terminal.
- Falta, com login: `docs/checklists/02-agente.md`, seção 4d.
