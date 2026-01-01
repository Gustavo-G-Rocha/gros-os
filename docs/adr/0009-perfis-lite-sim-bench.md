# ADR 0009 — `gros sim`, `gros bench` e os perfis lite do Nav2/Gazebo

- **Data:** 23/11/2026 · **Estado:** aceito para a forja; números do PC A/B pendentes (plano 7.5, 7.6, 7.7, 4.3; achado 8 do STATUS)

## Decisão

### `gros sim tb3|tb4 [--gui] [--level 0..3] [--perfil lite|padrao] [--meta X Y] [--tempo S] [--rede]`
Módulo `tools/gros/cli/sim.py` (substitui o "pendente"). Só biblioteca padrão; o que fala com o ROS roda num
subprocesso com o Python do ROS (`_nav_metas.py`: pose inicial, espera o Nav2, manda metas, mede `/clock`).

| Nível | O que sobe | Observação |
|---|---|---|
| 0 | `tb3/tb4_loopback_simulation_launch.py` do `nav2_bringup` | sem física; o relógio do loopback anda pelo relógio de parede (ver "Achados") |
| 1 | **MVSim** (`ros-lyrical-mvsim`) + Nav2 com AMCL — `ros/perfis/nivel1/` | o Lyrical **não tem Stage nem Flatland**; o MVSim tem. Mundo do tb3_sandbox, TB3 só com LiDAR 2D. Sem MVSim instalado, ou com TB4, cai para o 0 com aviso |
| 2 | servidor do Gazebo subido pelo gros (`gz sim -r -s --headless-rendering`) + `tbX_simulation_launch.py use_simulator:=False` | o launch upstream não passa `--headless-rendering`; por isso o gros sobe o servidor ele mesmo |
| 3 | `gz sim -r` (servidor + janela) + o mesmo launch | precisa de sessão gráfica |

- `--meta X Y`: sai **0 só se chegar** (ação `navigate_to_pose`); 1 se não chegar; 4 sem ROS/Nav2.
  Sem `--meta`, sai 1 se o Nav2 não ficou ativo ou se a simulação caiu sozinha.
- Composição do Nav2 sempre ligada (já é o padrão no Lyrical); comunicação intra-processo ligada no lite.
- Isolamento: cada execução tem `GZ_PARTITION` própria; `ROS_DOMAIN_ID` vem do `gros ros domain` (ou do ambiente).
- **Rede (22/12/2026):** a simulação só é vista nesta máquina, mesmo com `gros ros net lan`. O Nav2 simulado publica
  `/cmd_vel`, `/tf` e `/clock` com os nomes de um robô de verdade, e a rotina mensal roda o bench sozinha de
  madrugada. O `preparar_env` força `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST` e tira `ROS_STATIC_PEERS` e
  `ROS_DISCOVERY_SERVER`. Para um PC simular e outro mostrar (plano 7.5) existe `gros sim --rede`, com aviso; o
  bench não tem a opção.
- **Desligamento (22/12/2026):** Ctrl+C, `kill`/`timeout` (SIGTERM) e terminal fechado (SIGHUP) seguem o mesmo caminho:
  SIGINT → SIGTERM → SIGKILL nas sessões da simulação. Um segundo sinal durante o desligamento quer dizer pressa e
  pula para o SIGKILL, sem abandonar nada. Se o próprio gros levar SIGKILL, o kernel manda SIGTERM aos processos que
  ele abriu (`setpriv --pdeathsig`). Saída 143 (TERM) ou 129 (HUP).
- Render (`--render auto|ogre2|ogre|software`): `auto` segue a escolha do `gros hw gpu` em
  `~/.config/gros/gpu.env` (`GROS_GZ_MOTOR`, `GROS_GZ_SOFTWARE`; contrato do ADR 0014). Sem o arquivo, usa
  `ogre2` se houver nó `/dev/dri/renderD*` que o usuário consiga abrir; senão, render por software
  (`LIBGL_ALWAYS_SOFTWARE=1`). `ogre` (OGRE 1) precisa de X: no nível 2 (sem janela) só o `ogre2` funciona, e o
  mundo padrão fixa `ogre2` — nesses casos um `ogre` do gpu.env vira `ogre2` por software, com aviso. Um gpu.env
  que pede GPU sem nó de render acessível também cai para software, com aviso.
- Perfil do `gros sim`: `--perfil` vence; sem ele, o perfil da máquina das Boas-vindas
  (`~/.config/gros/preferencias.conf` `[maquina] perfil`, ADR 0015): `normal` → `padrao`, `fraca` ("Modesta") →
  `lite`; sem escolha, `lite`. O `gros bench` **não** segue o perfil da máquina: é cenário fixo (`lite`, ou o
  `--perfil` pedido), para dois `gros bench` sem argumentos medirem a mesma coisa (regra fixa 3). O render dele
  segue o gpu.env como o do sim; por isso o JSON grava `render_origem` e o `--comparar` avisa quando os dois JSON
  são de cenários diferentes (perfil, nível, controlador, render, mapa, intra-processo, duração) ou de máquinas diferentes.
- Janelas (`--gui`, nível 3) numa sessão Wayland: `QT_QPA_PLATFORM` do contorno do ADR 0010 (o mesmo dos
  wrappers: `GROS_QT_QPA_PLATFORM` > `ros.conf [qt] plataforma` > `xcb`), posto no ambiente do `ros2 launch` e
  do `gz sim` — o `ros2 launch` abre o rviz2 direto, sem wrapper.
- Logs de cada execução em `~/.local/state/gros/sim/<data>/` (guarda as 10 últimas).

### Perfis
- **padrão** = os arquivos do upstream, sem mudança.
- **lite** = gerado por `ros/perfis/gerar.py` a partir dos arquivos REAIS do Lyrical instalado, aplicando a
  tabela 7.5. O gerador para se o upstream mudar de um jeito que ele não reconhece; o pytest confere na forja
  que o git bate com uma geração nova. Instalado pelo `gros-ros-lite` em `/usr/share/gros/ros/perfis`.
- Fora da tabela, e justificado: `bond_timeout` 4 → 10 s no gerente de ciclo de vida (na forja ocupada o Nav2
  abortava a subida: "unable to be reached after 4.00s by bond"); IMU 200 → 50 Hz (o Nav2 do TB3 não usa);
  loopback com 180 feixes a 5 Hz (coerente com o LiDAR lite) e sem ruído; prazos ligados à frequência dos mapas de
  custo (achado 7); raio e inflação do mapa global, e 0,4 m de mira do RPP em vez de 0,6 (achado 8).

### `gros bench [--perfil lite|padrao] [--comparar ARQ] [--duracao S] [--saida ARQ]`
Cenário fixo: TB3 no tb3_sandbox, nível 2 (Gazebo sem janela), metas (0,5; 1,8) → (1,8; 0,5) → (0,6; −1,7) →
(−2; −0,5) repetidas até acabar a duração (contada depois do Nav2 ativo). Mede por `/proc` (sem psutil):
RAM ociosa, CPU/RSS/PSS por processo, fator de tempo real (`/clock`), linhas "missed its desired rate",
tempo até o Nav2 ativo e até a primeira meta aceita, disco, zram, `systemd-analyze` e o *load average*
(para saber se a máquina estava ocupada). `--comparar` marca **regressão** quando a métrica piora mais de
10% **e** mais que um ruído absoluto (ex.: 30 MB de RAM, 5 p.p. de CPU); sai 5 se houver regressão.
Bench que falhou (erro, processo morto, nenhuma meta) ou que perdeu uma métrica da base também sai 5: o que não foi
medido é gravado como `null`, nunca zero, para não parecer melhora.
Formato em `docs/bench/LEIA-ME.md`.

## Achados (medidos na forja, 22–23/11/2026)

1. **O MPPI do Nav2 Lyrical não roda sem AVX + FMA.** A `libmppi_controller.so`/`libmppi_critics.so` do
   packages.ros.org têm 1.279 instruções com registradores `ymm` (AVX) e 175 FMA (`vfmadd…`). Na forja
   (VirtualBox sobre Hyper-V, CPU sem AVX nenhum) o `controller_server` morre com **SIGILL** (dmesg:
   `trap invalid opcode … in libmppi_controller.so`). **O note B (Ivy Bridge) tem AVX mas não tem FMA**: o MPPI
   deve cair lá também. Todas as outras bibliotecas do Nav2 estão limpas (varri `objdump` em todas).
   → o lite usa Regulated Pure Pursuit (tabela 7.5) e não é afetado; o **padrão em CPU sem AVX/FMA troca o MPPI
   pelo DWB** sozinho, com aviso (`ros/perfis/padrao/nav2_params_sem_fma.yaml`), e o JSON registra isso.
2. **Gazebo sem GPU:** `--headless-rendering` com `ogre2` precisa de OpenGL 3.3; sem acesso ao nó DRI o EGL
   não acha contexto bom e o servidor cai na hora de criar o sensor do LiDAR. Com render por software
   (llvmpipe) funciona. O `ogre` (1.x) pede X e não serve para o nível 2.
3. **O nível 0 com a CPU disputada:** o relógio do loopback segue o relógio de parede, então com a máquina
   sobrecarregada o scan e o TF ficam mais de 1 s atrás do `/clock`, o `collision_monitor` descarta o scan e para o robô
   ("Failed to make progress"). **Corrigido em 22/12/2026, duas vezes:**
   - a carga não era a única causa. Com a máquina folgada (carga 0,5 a 2) o nível 0 também falhava em 3 de cada 10 vezes,
     por defeito do nosso perfil: achados 7 e 8;
   - o Gazebo (nível 2) também perde metas em máquina saturada. Ele desacelera o tempo simulado, mas isso não basta: com
     carga entre 13 e 17, `--level 2 --meta 0.5 1.8` falhou em 11,8 s com o erro 102 ("Failed to transform end pose to
     global frame": pediu o TF de 8,208 s e o último era de 8,200 s), e um bench de nível 2 perdeu 2 de 3 metas pelo prazo
     de 20 ms do achado 6. Se o erro 102 continuar numa máquina calma, o próximo passo é um `transform_tolerance` maior nos
     costmaps do lite.
4. **Achado 8 (largura do costmap local é inteira): fica 3 m.** Medido 2 × 3 (mesmo perfil lite, nível 2):
   CPU por segundo simulado 579 (2 m) contra 520–561 (3 m) — diferença dentro do ruído, sem ganho com 2 m. Com
   resolução 0,05 m são 1.600 contra 3.600 células atualizadas a 3 Hz: barato dos dois jeitos. 3 m mantém a
   janela de obstáculo (2,5 m) e o alcance do RPP (até 0,9 m à frente) dentro do costmap.
5. **"Resolução do costmap 0,10 m" (7.5) não vale só no parâmetro.** Com `resolution: 0.1` no costmap global, o
   `/global_costmap/costmap` saiu a 0,05 m (384×384): o `StaticLayer` redimensiona o costmap para a resolução do
   **mapa**. Por isso o lite traz o mapa do tb3_sandbox a 0,10 m (`ros/perfis/lite/mapas/`, gerado do original
   juntando 2×2 pixels e ficando com o mais escuro, para nenhum obstáculo sumir). Conferido: com ele o costmap
   global sai a 0,10 m (192×192) e o robô chega à meta nos níveis 0, 1 e 2. O costmap **local** continua a
   0,05 m (60×60 células em 3 m): é o que o RPP usa para checar colisão, e custa pouco (achado 4). As 3 rodadas
   da tabela abaixo são de antes do mapa novo. Os JSON oficiais são do commit que já o usava, mas o campo `mapa` ainda
   não existia: o arquivo não prova.
6. **`default_server_timeout` de 20 ms aborta meta em CPU ocupada (22/12/2026).** É o quanto o `bt_navigator` espera o
   "recebi" de cada servidor de ação; quando não vem, a meta morre com o erro 107 ou 207 ("Behavior Tree action client
   timed out waiting"). Foi a causa mais comum de meta perdida na revisão. No lite e no substituto sem FMA passou para
   **1000 ms**; o padrão com MPPI continua o upstream. Medido pelo revisor no bench de nível 2, 60 s, carga de 14 a 32:
   "Timed out waiting for action server to acknowledge" apareceu 2, 1 e 4 vezes em 3 rodadas com 20 ms, e nenhuma em
   2 rodadas com 1000 ms. Isso prova que o erro some, **não** que a taxa de sucesso sobe: falta o antes/depois do
   `gros bench` numa máquina calma (regra 3). Enquanto
   espera o servidor, o nó responde RUNNING e não trava a árvore.
7. **Prazo mais curto que o ciclo do mapa de custo (Nav2 1.5.4).** `ObstacleLayer::reset()` faz `setCurrent(false)`, e só o
   `updateCosts()` do ciclo seguinte desfaz. Até lá `ControllerServer::waitForCostmap()` espera `costmap_update_timeout` e,
   se passar, lança `ControllerTimedOut` (erro 107), que **não** está na lista do `WouldAControllerRecoveryHelp`: a meta
   morre na hora, sem outra tentativa. O lite baixou o mapa local para 3 Hz (ciclo de 0,33 s) e deixou o prazo em 0,30.
   - Medido limpando o mapa logo depois de uma atualização: espera de 0,26 a 0,32 s. No nível 0 a meta caiu em 2 de 2; no
     nível 1 sobreviveu, por 10 ms. Quando a limpeza vem da própria recuperação é pior: o controlador recomeça na hora e pega
     o ciclo inteiro.
   - Mapa global (0,5 Hz, ciclo de 2 s, prazo de 1 s): o planejador estoura (207), mas esse erro tem recuperação. Atrasa a
     meta em vez de derrubar.
   - `failure_tolerance` (0,3 s) tinha o mesmo defeito: o controlador desistia sem ter visto um mapa mais novo que o da
     primeira queixa.
   - **Decisão:** os três prazos são 1,5 ciclo do mapa deles, a folga que o upstream dá ao mapa local (0,30 s para 0,20). Dá 0,5 s
     no local e na paciência, e 3 s no global. Quem calcula é o `gerar.py`, a partir da frequência. Teto do local: menos que o
     `velocity_timeout` do suavizador (1 s), que repete a última velocidade enquanto o controlador espera.
   - Conferidos e mantidos: `bond_timeout` (10 s, não depende dos mapas), `source_timeout` do `collision_monitor` (1 s = 5 scans),
     `transform_tolerance` (0,3 s nos mapas, 0,2 s no `collision_monitor`, 1 s no AMCL: são de TF, que o lite não mexeu),
     `velocity_timeout` (1 s = 10 ciclos do controlador). As camadas não têm `expected_update_rate`.
8. **A 0,10 m o plano passava onde o robô não cabe.** Era a primeira falha do nível 0 ("Path validation failed", "detected
   collision ahead", "patience exceeded"). Não era scan fora do lugar: em 10 vezes gravadas, o scan bateu com o mapa com erro
   médio de 0,5 mm (pior ponto 4 cm). O robô estava mesmo perto demais: em todas as vezes, a 22–26 cm da quina da coluna de
   (-1,1; 1,1), para um raio de 23.
   - Causa: o mapa de custo mede de centro a centro de célula. Na diagonal, 2 × 2 células são 28 cm de centro a centro e 21 cm
     até a quina: o mapa global (0,10 m) aceita, o local (0,05 m) acusa colisão. **Todos** os planos passavam por ali; chegar
     dependia de por onde o RPP cortava a curva. Parado e "em colisão", nem girar nem recuar é aceito.
   - Agravantes: o custo da inflação quase não distinguia a célula encostada da do meio; o ruído de 1 cm do loopback jogava pontos
     da borda na célula vizinha e engordava o obstáculo em 10 cm; e a mira de 0,6 m do RPP corta a curva por dentro.
   - Por que os níveis 1 e 2 passavam: lá a coluna tem o tamanho real (raio 0,15 m). No loopback ela é a do mapa engrossado.
   - **Decisão:** no mapa global, raio 0,29 (0,22 + meia diagonal da célula de 0,10) e `cost_scaling_factor` 10; no RPP,
     `lookahead_dist` 0,4; no loopback, `scan_noise_std` 0. Os valores saíram de um modelo do NavFn e do RPP portado do código, que
     reproduziu o plano gravado célula a célula: folga do robô na quina de 0,22 para 0,29 m. Nenhum dos quatro resolve sozinho.
   - Preço: passagem reta continua exigindo 5 células livres (0,5 m), como antes; só as diagonais ficaram mais exigentes. Não
     arredonde o raio para 0,30: a distância de 3 células passa a ser recusada e a passagem reta mínima pula para 0,7 m.
9. **A pose inicial do TB4 estava fora do mapa (22/12/2026).** O (−8; 0) do launch do Nav2 é no quadro do mundo do Gazebo,
   e o gros o publicava no quadro `map`, cuja origem é o canto do depot: "Start Coordinates … was outside bounds",
   erro 203, em toda meta. Sobrepondo o corte do modelo `Depot` (Fuel, versão 6) na altura do LiDAR ao `depot.pgm`, o
   encaixe é nítido em (15,17; 7,88) de deslocamento, igual em três alturas de corte: a pose é **(7,17; 7,88)**. Um
   teste confere que a pose de cada robô cai em área livre do mapa dele.

## Medidas (forja, 22–23/11/2026)
Cenário fixo do bench, nível 2, 90 s de navegação, render por software. **A forja estava dividida com outros
agentes** (carga média 20–24 em 6 vCPU durante as medidas), então o Gazebo rodou a 0,3–0,5× o tempo real e a
CPU "de relógio" fica parecida entre perfis (a máquina está saturada de qualquer jeito). O que separa os perfis é
a **CPU por segundo simulado** (CPU média ÷ fator de tempo real). Série completa em
`docs/bench/forja-2026-11-23-serie/`; os dois JSON "oficiais" (`forja-2026-11-23-{lite,padrao}.json`) são uma
rodada nova com o código final.

| Métrica | lite (3 rodadas) | padrão = DWB (3 rodadas) |
|---|---|---|
| fator de tempo real | 0,40 / 0,51 / 0,47 | 0,31 / 0,41 / 0,26 |
| CPU por segundo simulado, total (% de 1 núcleo) | 561 / 520 / 570 | 670 / 714 / 816 |
| … Nav2 composto | 375 / 345 / 379 | 453 / 473 / 541 |
| … servidor do Gazebo | 132 / 123 / 135 | 152 / 168 / 195 |
| … ponte ros_gz | 40 / 38 / 41 | 50 / 56 / 60 |
| PSS da simulação (MB) | 675 / 694 / 679 | 685 / 703 / 676 |
| ciclos perdidos do controlador | 0 / 0 / 0 | 10 / 1 / 8 |
| metas alcançadas | 3/3 · 3/3 · 4/4 | 2/2 · 3/3 (+1 cortada pelo fim do tempo) · 2/2 |
| tempo médio por meta (s de relógio) | 24,9 / 19,3 / 21,9 | 32,6 / 26,6 / 42,2 |
| carga média da forja durante | 23 / 24 / 19 | 22 / 20 / 19 |

Leitura: o lite custa **~25% menos CPU por segundo simulado** (média 550 × 733; Nav2 −25%, Gazebo −24%,
ponte −28%), roda **~40% mais perto do tempo real** (0,46 × 0,33) e **não perdeu nenhum ciclo de controle**
(o padrão perdeu 19). A **RAM quase não muda** (~680 MB nos dois: o Gazebo, ~350 MB, e o Nav2, ~190 MB,
dominam; 1.500 partículas a menos no AMCL economizam pouco). Sem intra-processo (1 rodada): 613 de CPU por
segundo simulado — pior, mas uma rodada só não decide; fica ligado.
**JSON oficiais** (`docs/bench/forja-2026-11-23-{lite,padrao}.json`, código final, lite já com o mapa de 0,10 m,
carga média 17 e 20): lite **509** de CPU por segundo simulado, fator de tempo real **0,58**, 4/4 metas, 0 ciclo
perdido; padrão (DWB) **779**, **0,32**, 2/2 metas (a 3ª cortada pelo fim dos 90 s), 9 ciclos perdidos.
`gros bench --comparar …-lite.json --atual …-padrao.json` marca 4 regressões no padrão (tempo real, CPU por
segundo simulado, ciclos perdidos, tempo por meta). RAM: 678 × 696 MB de PSS.
Nada disso é número do PC A nem do note B: **é piso**, numa VM sem GPU, sem AVX e ocupada.

## O que foi rodado de verdade na forja (perfil lite, TB3, `--meta 0.5 1.8`)
| Nível | Resultado |
|---|---|
| 0 (loopback) | CHEGOU em 11,5 s (Nav2 ativo em 30 s) — com a forja muito ocupada falhou 4 vezes antes (achado 3) |
| 1 (MVSim) | CHEGOU em 13,6 s (Nav2 ativo em 22 s) |
| 2 (Gazebo sem janela, render por software) | CHEGOU em 19,9 s; com `--gui` (RViz leve, num X virtual) CHEGOU em 17,2 s |
| 3 (Gazebo com janela, num X virtual) | CHEGOU em 39,5 s |
| meta inalcançável (5, 5), fora das paredes | "NÃO chegou", saída 1 |

### Com as versões de 22/12/2026 (Nav2 1.5.4, MVSim 2.3.1, ros_gz 3.0.12)
`tests/sim-chroot.sh`, chroot limpo com o `gros-ros` instalado, usuário comum, máquinas do GitHub (2 vCPU, sem GPU, mais nada rodando).

| Nível | Perfil anterior | Com os achados 7 e 8 |
|---|---|---|
| 0 (loopback) | 7 de 10; até 26 paradas por obstáculo em cada vez | **20 de 20** (duas máquinas), 9,8 a 10,6 s, nenhuma parada |
| 0, limpando os mapas no caminho | mapa local: 0 de 2 · global: 1 de 2 | **2 de 2** limpando os dois (9 limpezas do local e 3 do global em cada) |
| 1 (MVSim) | 3 de 3 | **3 de 3**, 10,1 a 11,4 s |
| 1, limpando os mapas no caminho | local: 1 de 1 · global: 1 de 1 | **2 de 2** limpando os dois |
| 2 (Gazebo, `--render software`) | 3 de 3 | **3 de 3**, 10,7 a 11,3 s |

A queda do Gazebo que esta tabela registrava antes (OGRE2, rodando como root na forja) não se repetiu como usuário comum com
`--render software`.
O `gerar.py --conferir` passou a ignorar o número da versão no cabeçalho: acusa mudança de conteúdo do upstream.
Entre o 1.5.2 e o 1.5.4 nenhum arquivo usado mudou.

O TB4 não entra nesta tabela: ver as pendências.

## Pendências
- Os números do `gros bench` acima são do perfil antes dos achados 7 e 8: refazer (o caminho e a velocidade nas curvas mudaram).
- Repetir os níveis 0 e 2 (`--render software`) com as versões de 22/12/2026, com a forja ociosa ou em VM.
- **TB4: ainda sem um CHEGOU registrado nos níveis 2 e 3.** Nos níveis 0 e 1 ele chega (ADR 0049). Até haver um CHEGOU com
  física (`gros sim tb4 --level 2 --meta 0.5 1.8`, no mundo pequeno do perfil lite), o gros avisa a cada uso.
- Antes/depois do prazo de 1000 ms (achado 6) e os dois JSON oficiais regravados com o código atual, numa máquina calma.
- Rodar o mesmo `gros bench` no PC A (GTX 1650) e no note B — a forja é piso (VM sem GPU, CPU sem AVX,
  dividida com outros agentes), não referência.
- Nível 3 só foi testado na forja com servidor X virtual; falta numa sessão Plasma de verdade (Wayland: o
  `gros sim` põe `QT_QPA_PLATFORM=xcb` como os wrappers do ADR 0010 — conferir na VM se o Plasma 6.6 já exporta
  `QT_QPA_PLATFORM` num Konsole comum; o sim sobrescreve, como o `abrir-gui`).
- O "padrão" medido na forja é com DWB (achado 1): a linha de base com MPPI de verdade só no PC A.
