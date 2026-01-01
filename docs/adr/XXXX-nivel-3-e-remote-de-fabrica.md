# ADR XXXX — Nível 3 e Remote Control ligados de fábrica

- **Data:** 23/12/2026 · **Estado:** aceito (falta a VM instalada pela ISO e o login de verdade com o celular)
- Decisões 2B, 3A e 8B do Gustavo, de 22/12/2026 (`docs/DECISOES.md`). As duas letras B **afrouxam** o padrão, e foi ele quem
  respondeu. O que o portão nega em cada nível não muda aqui.
- Substitui o nível inicial do ADR 0015, o "desligado por padrão" do ADR 0029 e o nível do ADR 0039 §9.

## Nível 3

`/usr/lib/gros/agent/nivel-de-fabrica` decide. Quem chama é o `postinst` e o último passo do instalador da ISO.

| Situação | Nível |
|---|---|
| instalação nova | 3, se as travas conferirem antes **e** o portão, já no 3, negar `rm -rf /` e deixar `ls /` |
| falta uma trava, ou o `definir-nivel` falhou | 1, com aviso no `gros agent status`, no widget e nas Boas-vindas |
| atualização | o que a máquina tinha. Nunca sobe; o 2 e o 3 caem para o 1 se faltar trava |
| atualização sem o arquivo do nível | 1: não se sabe o que o dono tinha escolhido |
| imagem da ISO e sessão ao vivo | 1 |

- **Travas conferidas:** hooks obrigatórios registrados sem filtro no `managed-settings.d`, programas deles, botão de
  emergência no polkit e soquete da auditoria; tudo do root e sem escrita para mais ninguém, até a raiz.
- **O `definir-nivel` faz a mesma conferência** para o 2 e o 3, venha o pedido de onde vier.
- **Sessão ao vivo no 1, e não no 0:** usuário e senha dela são públicos, então nada pode andar sozinho; mas com o 1 dá para
  experimentar o Claude, e cada ação espera um clique. A imagem leva a marca `/var/lib/gros/agent/nivel-pela-imagem`, que só o
  root escreve; é ela que deixa o instalador subir o disco para o 3, uma vez só. O gancho `vivo-60` para a montagem se a imagem
  sair em outro nível.

## Remote Control

- O preset passa a `enable` para `gros-remote.service` e `gros-remote.path`, e o `postinst` só o aplica na instalação nova: quem
  atualiza fica como estava.
- **Login que aparece depois:** o `.path` olha `~/.claude/.credentials.json` (só se mudou; ninguém lê) e chama o serviço.
- **`off` é marca, `stop` e `mask`** no usuário. O link de fábrica é global, e um `disable` do usuário não o desfaz.
- **Quem decide se o serviço sobe são duas marcas**, lidas pelo `ExecCondition` (`remoto.py pode-subir`), e não os links do
  systemd: `cd ~/.config/systemd/user && rm *` e `systemctl --user preset-all` passam calados no portão no nível 3.
  - `~/.local/state/gros/agent/remoto` (`ligado` ou `desligado`): a escolha do dono, gravada só pelo `on` e pelo `off`. Essa pasta é a
    da reserva da auditoria, que o portão já nega ao agente em qualquer nível, também com `rm` e `mv` nas pastas de cima. Ganha da outra marca.
  - `/var/lib/gros/agent/remoto-de-fabrica` (do root, escrita pelo `postinst`): `*` na instalação nova. Na atualização vinda de
    versão sem a marca, só o UID de quem já tinha rodado o `on`. Sem ela, unidade habilitada não sobe.
  - Marca que existe e não dá para ler vale como desligado.
  - O que sobra: apagar a escolha do dono numa máquina que nasceu com o Remote Control devolve o de fábrica. `rm` e `mv` são
    negados ali, mas `find ~/.local/state -delete` hoje é só "sensível" (pedido ao dono do classificador), e um programa próprio do
    agente roda na conta do dono, o limite de sempre do ADR 0003. Na máquina que atualizou, sem a marca do root, nada disso o liga.
- **Primeira pergunta do servidor** (`Enable Remote Control?`): a unidade responde `y`, porque a resposta do dono é a decisão 8B.
  A confiança na pasta continua sendo dele, no terminal (`gros claude`, passo 3 das Boas-vindas). Não provado com login de
  verdade; se o `y` não servir, `gros agent remote on` faz as perguntas num terminal, como antes.
- **Nível 0 e emergência derrubam o serviço e a espera** (`gros-remote.path`): viva, ela o subiria de novo quando o Claude
  renovasse o login. Depois deles ele volta no próximo login da sessão ou com `gros agent remote on`, nunca na
  hora: quem acabou de parar tudo não quer o celular comandando de novo por causa de um `start`.
- **Pedidos no celular:** `GROS_APROVACAO_NA_TELA=0`, como no ADR 0029.

## Quem está ao lado

O dono é a conta com UID de 1000 a 59999 que está no grupo `sudo`. Quem confere é o código do root, com o UID do processo.

| Conta | Nível | Remote Control |
|---|---|---|
| dono | o da máquina | ligado |
| outra conta de pessoa | no máximo 1: o portão pergunta antes de cada ação | o `ExecCondition` recusa |
| conta de sistema | idem | `ConditionUser=!@system`: nem a espera sobe |
| sessão ao vivo | 1 | `ConditionKernelCommandLine=!boot=casper` |

O modo `bypassPermissions` do nível 3 vale para a máquina inteira (é um arquivo do Claude Code). Para outra conta, quem segura é o
portão, que responde "perguntar". E o sudo sem senha nunca alcança quem não está no grupo `gros-agent`.

## Boas-vindas

O passo 4 diz que o 3 já está ligado, o que ele faz sem perguntar, o que é sempre barrado, e tem o botão **Baixar para o nível 1
agora**, sem senha. O "Li e aceito" só aparece para quem baixou e quer subir de novo. Quem fecha sem concluir recebe uma
notificação, uma vez só, com o nível e onde mudar.

## Prova

- `tests/test_nivel_de_fabrica.py`: instalação nova, atualização com 0, 1, 2 e 3 guardados, cada trava quebrada, imagem ao vivo.
- `tests/fabrica-systemd.sh`: o pacote instalado numa máquina com systemd, com um `claude` falso (login que aparece, nível 0 e
  emergência em menos de 2 s e que não voltam com o login renovado; `off` que sobrevive à atualização e à máscara apagada;
  `preset-all` na máquina que atualizou; outra conta e conta de sistema).
- `tests/instalador-chroot.sh`: imagem no 1, disco no 3.
- Em VM: `python lab/vbox/caso-fabrica.py --vm inst --saida PASTA`, logo depois do `instalar-iso.py`.
