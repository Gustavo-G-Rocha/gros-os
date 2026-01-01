# ADR XXXX — Pontos do agente: par antes/depois, /home e senha na janela

- **Data:** 23/12/2026 · **Estado:** proposto (pacote k18; falta a prova em VM, regra 5)
- Completa os ADRs 0012 e 0038. Plano mestre 3.6, 5.4 e 5.13.

## 1. Quem cria é um ajudante do root que só cria
`/usr/lib/gros/agent/snapshot-criar`, pelo polkit (`org.gros.agente.ponto`), sem senha e só na sessão ativa da máquina. Aceita
tipo, subvolume e descrição; apagar não existe nele. No máximo 120 pontos em 10 minutos. Fora da sessão ativa (ssh, serviço),
`gros snapshot create --auto` cai no sudo.
Ele deixa em `/run/gros/pontos-<uid>.json` a marca do último ponto. É do root de propósito: é por ela que o portão reaproveita
um "antes", e numa pasta do usuário o agente escreveria "acabei de tirar" sem ter tirado.

## 2. O par
O portão tira o "antes"; o "depois" sai no fim da ação, antes da ação seguinte ou no fim da resposta, o que vier primeiro.
Ações que começam a menos de 20 s do mesmo "antes" dividem um par. O "depois" de A tem de sair antes de B começar: tirado
depois, desfazer A levaria o que B fez no mesmo arquivo.
`gros changes undo` usa `antes..depois` e só os caminhos da ação, quando dá para saber quais são. Quando não dá (um script, por
exemplo), mostra tudo o que mudou entre os dois pontos e avisa.

## 3. Retenção separada da do apt
Os pontos do agente usam o algoritmo `gros-agent`, que o `snapper cleanup number` ignora: por isso não empurram os 10 pares do
apt. Quem os apaga é o `snapshot-limpeza`, junto do `snapper-cleanup.service`: ficam 10 pares e 3 de cada outro tipo, por até
14 dias; com menos de 20% de disco livre, 2 pares e 1 de cada. No `/home`, 2 a 12 pela regra do próprio snapper e, por cima, a
mesma limpeza.

## 4. /home
O primeiro boot cria a configuração `home` do snapper, sem linha do tempo. O portão escolhe pelo caminho que a ação mexe; na
dúvida, tira dos dois. Lugar que nenhum dos dois cobre (pendrive, ext4, `/var/log`) é "sem snapshot", e o portão **pergunta**:
antes ele tirava um ponto da raiz que não servia para nada e seguia.
O `gros changes undo` só devolve os caminhos da ação: voltar o `/home` inteiro apagaria o que o dono fez depois.

Custo, medido em btrfs num arquivo (`tests/btrfs-home.sh`): 16 ms por ponto, e 50 pontos sem mudança no meio não aparecem no uso
do disco. O que custa é apagar: 200 MiB apagados do `/home` só voltam a ficar livres quando o último ponto que os tem sai.

## 5. Senha na janela
O Bash do Claude não tem terminal, e o sudo-rs do 26.04 só usa o `SUDO_ASKPASS` com `-A`. O atalho `agent/bin/sudo`, no PATH das
sessões do Operador, põe o `-A`; o gros-mcp faz o mesmo. A janela (`pedir-senha`) mostra o comando lido do processo do **sudo**, não
o que o Claude disse, e o kdialog escreve direto no cano do sudo.
Não abre em rotina, no celular, sem tela, com o agente parado nem para comando do piso `negado`: aí o dono recebe o comando pronto.
Cancelar vale de primeira (o sudo tentaria três vezes). No gros-mcp uma janela vale para a ferramenta inteira, e `sudo -k` no fim
apaga a senha guardada; a janela mostra só o primeiro comando dela.

## 6. Sessão
Ao abrir, o hook `ponto-da-sessao` tira um ponto da raiz e do `/home` (perfil Dev: só `/home`), sem segurar a abertura, e o resumo
do fim diz como voltar a ele. Um ponto de menos de 10 minutos é reaproveitado.

## Limites
- Comando em segundo plano (`&`, `nohup`) continua depois do "depois": o que ele mudar mais tarde fica fora do par.
- O menu do GRUB mostra os 40 snapshots mais novos da raiz, e os do agente contam nesses 40.
- Com o intermediário do sudo ligado (hoje desligado), o `sudo-portao` ainda tira um ponto só dele, com a limpeza `number`:
  esse conta no limite do apt, até ele passar a chamar o `snapshot-criar`.

## Como se prova
`tests/test_snapshots_agente.py` (sem root), `sudo make pontos` (btrfs em arquivo, num chroot) e `tests/ponto-sem-senha.sh` (polkit,
sudo-rs e kdialog de verdade; só em máquina descartável).
