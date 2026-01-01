# ADR 0026 — As metas de desempenho, medidas

- **Data:** 22/12/2026 · **Estado:** proposto (a troca da meta de RAM espera o Gustavo; falta escolher o RMW com números)
- Plano mestre: 7.3, 7.5 a 7.7, 9.5 a 9.7. Completa os ADRs 0006 (laboratório) e 0009 (perfis e bench).

## Como se mede

`lab/vbox/medir.py` numa VM com o GROS instalado e `lab/vbox/linha-de-base.py`, que monta um Kubuntu 26.04 de fábrica (imagem
de nuvem oficial + `kubuntu-desktop`, com snapd e Firefox em snap). Os dois usam o mesmo `_ocioso.py`, a mesma espera (60 s de
área de trabalho), login automático e 3 boots. "RAM parada" é MemTotal − MemAvailable. Referências e metas ficam em `docs/bench/`
(`aceitos.json`, `metas.json`); regressão de mais de 10% derruba o caso.

- GROS e Kubuntu são medidos na mesma máquina, um depois do outro. Entre pedidos ao GitHub o processador muda: aí só a RAM
  é comparada, o tempo de boot não.
- `swap_pico_mb` do bench agora é só o swap em disco; o zram saiu para `zram_pico_mb`. Antes o zram parecia regressão.

## O que deu (VM de 2 vCPU e 4 GB, sem GPU)

| Meta do plano 7.7 | Medido | |
|---|---|---|
| RAM parada ≥ 30% abaixo do Kubuntu | 1268 MB contra 1164: **8,9% acima** | não bateu |
| RAM em Modo ROS ≥ 45% abaixo | 1252 MB: **7,6% acima** | não bateu |
| Nível 2: tempo real ≥ 0,9, sem swap em disco | 1,00 (lite) e 0,999 (padrão), swap 0; 1 rodada de 60 s de cada | bateu, falta repetir |
| Nível 0 em 4 GB roda folgado | sobraram 2361 MB no pior momento | bateu |
| `colcon build` médio não mata a sessão | sem número: é dos pacotes k20 e k38 | pendente |
| Agente parado: zero processos | 0 em 6 medidas | bateu |

A RAM variou 0,4% entre os boots do GROS e 1,4% entre os do Kubuntu. Do kernel até a área de trabalho: 9 s contra 12 s (parte
da diferença é da nossa linha de base, abaixo). O nível 2 foi pedido para 8 GB e 4 threads; passou com metade disso, mas
num processador de servidor: não diz nada sobre o note B.

**O nível 0 chegou à meta em 2 de 3 vezes.** É o defeito do k45, visto agora também no sistema instalado
("RegulatedPurePursuitController detected collision ahead", paciência esgotada). O `medir.py` exige 3 de 3 e fica vermelho.

## Por que a RAM não bateu

- O Plasma é o mesmo nos dois. `plasmashell`, `kwin_wayland` e `kded6` somam 482 MB aqui e 453 MB lá.
- O GROS economiza o `snapd` (45 MB) e o `kdeconnectd` (45 MB), mas cinco programas do KDE saem 12 a 15 MB maiores cada um
  (causa não investigada). Os 25 maiores processos somam 954 MB contra 931 MB.
- O resto da diferença, uns 80 MB, não está nesses processos. O principal suspeito é nosso: `vm.watermark_scale_factor=125`
  manda o kernel manter mais memória livre, e o MemAvailable desconta essa folga. Pela fórmula do kernel dá perto de 100 MB em
  4 GB. **É conta, não medida**: o `_ocioso.py` passou a gravar `folga_do_kernel` para a próxima medição confirmar.
- 30% abaixo seriam 815 MB. Só os três do Plasma levam 482; com o kernel e os serviços básicos não cabe sem trocar de área de
  trabalho.

**Proposta:** a meta vira "não passar do Kubuntu, com alvo de 10% abaixo" (1048 MB nesta VM), e quem precisar de menos usa a
sessão GROS Sim, que ainda não foi medida. Um pacote próprio mede antes e depois, um de cada vez: o
`watermark_scale_factor`, o `DiscoverNotifier` (57 MB), `unattended-upgrade-shutdown` (20), `geoclue` (12), `obexd` (9) e
`lttng-sessiond` (6). Nada disso foi mudado aqui, e o `metas.json` continua com os números do plano.

## Compressão do disco: fica `zstd:1`

1376 MB de bibliotecas, no disco da máquina do GitHub, média de 2 voltas. Fora de uma VM do GROS: falta repetir lá.

| Carga | zstd:1 | sem compressão |
|---|---|---|
| copiar | 9,4 s (CPU 7,6 s) | 13,4 s (CPU 3,7 s) |
| ler do disco frio | 5,1 s (CPU 2,5 s) | 7,7 s (CPU 1,0 s) |
| gravar 512 MB que não comprimem | 6,0 s | 6,0 s |
| espaço ocupado | 719 MB | 1386 MB |

Mais rápido e metade do espaço, pelo dobro de CPU. Num processador fraco com SSD rápido a conta pode virar: repetir no note B.

## RMW: continua o Fast DDS, por falta de número

O `gros bench --rmw` troca o RMW só na rodada e liga e desliga o roteador do Zenoh. As 18 rodadas (3 de cada, níveis 0 e 2)
passam de uma hora de máquina e não couberam na cota do GitHub. Rode `medir.py --so rmw` e decida com a tabela dele. Até lá vale o
padrão do ROS 2 Lyrical.

`gros sim` e `gros bench` respeitam agora, nesta ordem: o que o usuário exportou, a escolha do `gros ros`, o `setup.bash`. RMW que
não está instalado é descartado com aviso.

## Limites da linha de base

- Sem o ROS (`--sem-ros`), que não deixa nada rodando, e sem os pacotes de tradução. Isso deixa o Kubuntu um pouco mais leve
  que o de uma pessoa de verdade: a comparação é dura com o GROS, não a favor dele.
- Nesta medição o boot do Kubuntu não terminava (o `systemd-analyze` não respondeu). O suspeito é a rede de servidor da
  imagem de nuvem, que o roteiro passou a desligar; **a correção ainda não rodou em VM**. A RAM é pouco afetada, o tempo de boot não
  serve de referência.
- A VM de 8 GB (`b-simulado`) não cabe nas máquinas do GitHub: fica para este PC, com a forja desligada.
