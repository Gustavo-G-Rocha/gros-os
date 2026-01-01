# ADR 0031 — Compilar ROS sem derrubar a máquina: colcon, workspaces e terminal ROS

- **Data:** 22/12/2026 · **Estado:** aceito para a forja; falta a prova na VM `a-fraco` (plano 4.3, 7.1, 7.3, 7.7, 8.1, 8.7)

## O problema
`ccache`, `mold` e `ninja` vinham instalados e desligados. O `gros ros on` exportava `MAKEFLAGS=-jN` pela RAM livre, mas
esse N vale **por pacote**: o colcon abre um pacote por CPU, e o total vira CPUs × N. Com Ninja era pior, porque ele nem
lê o `MAKEFLAGS` e abre uma tarefa por CPU.

## 1. Wrapper do `colcon build`
`/usr/lib/gros/ros/bin/colcon`, na frente do PATH no terminal ROS, como os de RViz, Gazebo e rqt (ADR 0010).

- **Conta:** tarefas = RAM livre ÷ 2 GB, no máximo uma por CPU. Pacotes juntos = raiz inteira das tarefas; cada pacote
  fica com tarefas ÷ pacotes. `--packages-select a` dá todas as tarefas ao único pacote.
- **Pelo ambiente, não por `--cmake-args`:** `CMAKE_GENERATOR`, `CMAKE_*_COMPILER_LAUNCHER`, `LDFLAGS`,
  `CMAKE_BUILD_PARALLEL_LEVEL` e `MAKEFLAGS`. Um `--cmake-args` nosso apagaria o do `colcon_defaults.yaml`, e um `-G`
  brigaria com uma `build/` já configurada; o CMake só olha essas variáveis na primeira configuração (conferido com
  uma `build/` de Makefiles, que continuou com Makefiles).
- **Teto:** o build roda em `gros-colcon-<pid>.scope`, no systemd do usuário, com `MemoryMax` = livre − reserva (a
  reserva é 1/12 da RAM, no mínimo 512 MB) e `MemorySwapMax` = reserva, porque o swap do GROS é zram e mora na RAM.
  `OOMPolicy=continue`: morre o compilador, o colcon termina e o wrapper explica. O padrão (`stop`) derrubaria o colcon
  sem ninguém dizer o que houve. O `oom_score_adj` sobe para 500: se a máquina inteira ficar sem RAM, o kernel começa
  por ali. Sem systemd de usuário (root, contêiner) compila sem teto e avisa.
- **Erro na tela:** o Ninja escreve o erro do compilador na saída comum, que o colcon só guarda no log. A tela dizia
  "Failed" e mais nada; o wrapper mostra as primeiras linhas do erro e o caminho do log.
- **O usuário vence:** linha de comando, `colcon_defaults.yaml`, `~/.colcon/defaults.yaml` e variáveis já definidas. O
  `-j` que veio do `gros ros on` é reconhecido por `GROS_MAKEFLAGS` e refeito na hora.
- **Desligar:** `GROS_COLCON=0 colcon build` ou `[colcon] ligado = nao` em `~/.config/gros/ros.conf`.
- Pacote que não compila com Ninja: apague a `build/<pacote>` dele e rode com `CMAKE_GENERATOR="Unix Makefiles"`.

Os testes dos pacotes continuam ligados por padrão. Desligar é escolha (`--mixin sem-testes`), e o `colcon test` avisa
quais pacotes foram compilados sem eles.

Descartado: um *jobserver* único para todos os pacotes (o Ninja 1.13 já entende). Aproveitaria melhor a CPU no fim da
compilação, mas um Ninja mais velho ignoraria o limite calado.

## 2. Mixins
`release`, `ccache`, `mold`, `ninja` e `sem-testes`, em `/usr/share/gros/ros/colcon`. O wrapper os oferece por
`COLCON_MIXIN_PATH`, em vez de registrá-los em `~/.colcon`: não grava nada no usuário e a atualização do pacote vale na
hora. Se o usuário já tem um mixin com o mesmo nome, o nosso sai da lista (o colcon deixaria vencer o último lido).

## 3. `gros ros novo` e `gros ros build`
- `novo <nome> [--json]` cria `~/ros_ws/<nome>` a partir de `ros/modelos/workspace`. Pasta que existe: erro, sem mexer.
- `build [workspace] [pacotes] [--json]` chama o wrapper com `--packages-up-to` e resume. O primeiro argumento é o
  workspace se for caminho ou nome de um de `~/ros_ws`; senão é pacote, e vale o workspace da pasta atual.
- JSON do `build`: `ok`, `codigo`, `workspace`, `segundos`, `pacotes_ok`, `falhos` (`pacote`, `erro`, `log`),
  `nao_compilados`, `log`, `avisos`, `limites` (`pacotes_juntos`, `tarefas_por_pacote`, `teto_bytes`, `pico_bytes`,
  `mortos_por_memoria`). A saída do colcon vai para o stderr; o código de saída é o do colcon.
- No classificador os dois já caem em "outro", a classe do `colcon build`.

## 4. `gros ros on` digitado
Com entrada e saída num terminal, abre um bash com o `bashrc-ros` (o do perfil GROS ROS do Konsole) e o workspace; `exit`
volta. Uma função de shell exigiria mexer no `.bashrc` de todo terminal, que o plano 7.3 quer limpo. Com a saída
capturada (`eval`, wrappers, menus do Dolphin, `.envrc`) imprime os exports, como antes.

O prompt ganha `[workspace ramo dom:N]` na frente do PS1 do usuário, na cor 3 do terminal, que segue o tema.

## 5. rosdep
O `gros-ros-lite` traz `/etc/ros/rosdep/sources.list.d/20-default.list`, o arquivo que o `rosdep init` criaria. O índice é
por usuário e precisa de rede: o wrapper `rosdep` roda `rosdep update` no primeiro uso.

## 6. Logs do ROS
14 dias pelo systemd-tmpfiles do usuário e, em seguida, um teto de 500 MB por pasta (`podar-logs`, porque o tmpfiles não
tem limite de tamanho). O timer de usuário existe no 26.04, mas vem desligado: o pacote o liga.

## 7. `gros doctor`
`doctor_ros.py`: parâmetros do DDS no kernel, biblioteca do RMW, domínio acima de 101, `ROS_LOCALHOST_ONLY` definida e
interface com multicast quando o alcance é a rede.

## Medida
**Tempo e pico de RAM não foram medidos** (regra 3 em aberto): a compilação dos quatro pacotes do navigation2 esperou a
fila pesada da forja por umas cinco horas e não teve a vez. O que existe é a conta, com o ambiente inteiro para compilar:

| RAM livre, CPUs | Antes: pacotes × tarefas | Agora | RAM a 2 GB por tarefa, antes → agora |
|---|---|---|---|
| 4 GB, 4 | 4 × 2 = 8 | 1 × 2 = 2 | 16 → 4 GB |
| 8 GB, 4 | 4 × 4 = 16 | 2 × 2 = 4 | 32 → 8 GB |
| 16 GB, 12 | 12 × 8 = 96 | 2 × 4 = 8 | 192 → 16 GB |

É o pior caso: um pacote com menos arquivos do que tarefas não chega lá, e os 2 GB são estimativa. Medir:
`sudo flock /srv/gros-lab/pesado.lock sudo -u gros env XDG_RUNTIME_DIR=/run/user/1000 HOME=/home/gros
tests/medir-colcon.py compilar DIR`, depois `tests/medir-colcon.py simular DIR`, que troca esta tabela por uma com a RAM
e o tempo de cada arquivo. Se a mediana ficar longe de 2 GB, o número a mudar é `RAM_POR_TAREFA`, no wrapper.

## Falta provar
Na VM `a-fraco`, compilar três vezes sem a sessão cair (`caso-memoria.py`, k38), e o terminal, o prompt nos dois temas e o
timer dos logs numa sessão Plasma.
