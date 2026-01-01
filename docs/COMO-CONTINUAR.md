# Como continuar

O que já foi feito e testado está no [`STATUS.md`](../STATUS.md). Aqui está o que vem agora: a sua parte, a parte do
Claude, na ordem, e o que ainda falta construir.

| Para saber | Leia |
|---|---|
| o que espera uma resposta sua | [`DECISOES.md`](DECISOES.md) |
| quanto falta para cada fase e para instalar num PC de verdade | [`portoes.md`](portoes.md), e em linguagem simples o [checklist 03](checklists/03-portao-de-instalacao-real.md) |
| o que ainda é dúvida técnica, e o plano B de cada uma | [`spikes.md`](spikes.md) |
| as tarefas que faltam, uma por agente | [`pacotes/LEIA-ME.md`](pacotes/LEIA-ME.md) |

## 1. A sua parte

Nada aqui toca em disco de verdade, e nada disto para o trabalho: pode ser feito em qualquer ordem.

1. **Entrar com a sua conta Claude na VM do laboratório**, na janela que o Claude abrir. É você quem digita. Isso destrava os
   portões 4a, 4c e 4d e o teste de injeção.
2. **Responder as duas perguntas novas** do [`DECISOES.md`](DECISOES.md) (decisões 55 e 56).
3. **Criar a conta do Windows só para a construção**, com o passo a passo de
   [`propostas/claude-settings-construcao.md`](propostas/claude-settings-construcao.md).
4. **Aprovar a galeria**: as telas com a sua logo e os seus papéis de parede, quando ela chegar.

O que fica para depois do Portão de Instalação Real: gravar o pendrive e instalar no PC A.

## 2. A parte do Claude, na ordem

O que é Linux roda numa máquina do GitHub, pela ponte, ou na forja, uma VM no VirtualBox
([`forja/LEIA-ME.md`](../forja/LEIA-ME.md)). As regras estão no `CLAUDE.md`.

1. **Juntar os ramos abertos** (`git branch --no-merged`), um por vez, com os testes do que mudou.
2. **Conferir o conjunto**, cada parte numa máquina do GitHub, ao mesmo tempo:
   ```bash
   python forja/ponte.py rodar HEAD 'make teste' --id suite
   python forja/ponte.py rodar HEAD 'make lint' --id lint
   python forja/ponte.py rodar HEAD 'sudo make fumaca' --id fumaca
   python forja/ponte.py rodar HEAD 'sudo make checar' --id checar
   ```
3. **Montar a ISO Full do ramo integrado** (horas, em segundo plano, na forja):
   ```bash
   bash lab/vbox/forja.sh iso full --refazer gros
   ```
4. **Ligar a ISO em VM**, nos três firmwares:
   ```bash
   python lab/vbox/testar-iso.py ISO --firmware uefi --ram 4096 --cpus 2
   python lab/vbox/testar-iso.py ISO --firmware uefi --secureboot --ram 4096 --cpus 2
   python lab/vbox/testar-iso.py ISO --firmware bios --ram 4096 --cpus 2
   ```
5. **Instalar pelo Calamares, reiniciar no disco e conferir:**
   ```bash
   python lab/vbox/instalar-iso.py ISO --nome inst --manter --ram 4096 --cpus 2
   ```
6. **Estragar a VM instalada e voltar pelo menu de boot:**
   ```bash
   python lab/vbox/testar-rollback.py inst
   ```
7. **Rodar os pacotes de trabalho** e os testes em VM listados em [`pacotes/LEIA-ME.md`](pacotes/LEIA-ME.md).
8. **Fechar o quadro:** quem prova um item muda a linha dele em [`portoes.md`](portoes.md) no mesmo commit.

Antes de ligar uma VM, confira a memória livre do PC (o comando está no `CLAUDE.md`). Se não couber, congele a forja com
`python lab/vbox/forja.py pausar "motivo"` e devolva com `python lab/vbox/forja.py retomar`.

## 3. O que falta construir

A lista completa, com a ordem de serviço de cada item, está em [`pacotes/LEIA-ME.md`](pacotes/LEIA-ME.md). As letras abaixo
são as da versão antiga deste arquivo, porque outros documentos ainda as citam.

| Letra | O quê | Situação | Falta |
|---|---|---|---|
| a | Instalar pela ISO e reiniciar no disco | o instalador já rodou uma vez numa VM | reiniciar no sistema instalado e conferir (k04) |
| b | Voltar no tempo pelo menu de boot | construído (`docs/adr/0013-snapshots-btrfs-e-volta-da-raiz.md`) | provar numa VM instalada |
| c | Claude Code, Firefox e VS Code dos repositórios oficiais | construído (`docs/adr/0007-repositorios-de-fornecedor.md`) | nada |
| d | Travas provadas pelo Claude Code de verdade | travas testadas sem ele | k03, e o conferente do `sudo` (decisão 1, k36) |
| e | `gros sim`, `gros bench` e `gros mode ros` | construídos | números nas VMs (k08) |
| f | Drivers do LiDAR LD06/LD19 e do micro-ROS | construídos (`docs/adr/0017-drivers-ros-compilados.md`) | testar com o aparelho ligado |
| g | `gros-mcp` e as skills | a base existe (`docs/gros-mcp.md`) | mais ferramentas (k13 e os seguintes) e as 10 tarefas (k11) |
| h | Repositório de atualizações assinado | construído para a internet (`docs/adr/0018-repositorio-apt-e-hospedagem.md`) | passar a ser local, no próprio PC (decisão 47, k56) |
| i | Logo, boot, login e papel de parede | construídos | a logo e os papéis do Gustavo (decisões 14 e 15, k48 e k49) e a galeria em VM (k29) |
| j | Programas sem pacote pronto (Arduino IDE, RStudio...) | construídos (`docs/adr/0016-programas-externos.md`) | o QCAD, compilado numa máquina de 16 GB (decisão 33, k55) |
| k | Assistente do primeiro login | construído (`docs/adr/0015-assistente-de-primeiro-boot.md`) | passar por ele numa VM |

## 4. Portão de Instalação Real

Nada do GROS vai para um PC de verdade antes dos 10 itens do [checklist 03](checklists/03-portao-de-instalacao-real.md) e do
seu ok registrado no `STATUS.md`. Quem grava o pendrive é você, nunca o Claude.

## Referência rápida

Os comandos `make` e `sudo` rodam **dentro da forja** (`bash lab/vbox/forja.sh ssh`, depois `cd ~/gros-os`).

| Quero… | Comando |
|---|---|
| ligar a forja e ver o estado dela | `python lab/vbox/forja.py ligar` e `python lab/vbox/forja.py estado` |
| rodar todos os testes | `make teste` |
| montar os pacotes e conferir a qualidade deles | `make lint` |
| instalar os pacotes-base num Ubuntu limpo e conferir | `sudo make fumaca` |
| conferir se todo programa citado existe | `sudo make checar` |
| mudar uma cor do tema | editar `distro.conf` e rodar `make tema` |
| ver as telas do tema | `make galeria` |
| acrescentar um programa | uma linha em `packages/metapacotes.ini`, depois `sudo make checar` |
| refazer só o fim da ISO | `sudo iso/construir.sh full --refazer imagem` |
| ver o que a trava faria com um comando | `python3 agent/classificar.py Bash "COMANDO"` |
