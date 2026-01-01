# Resultados do `gros bench` (plano mestre 7.6)

Cada arquivo é a saída JSON de um `gros bench`, versionada para ver tendência e regressão.
Nome: `<máquina>-<data>-<perfil>.json`. Para comparar dois:

```
gros bench --comparar docs/bench/A.json --atual docs/bench/B.json    # sai 5 se houver regressão > 10% ou se o B falhou
gros bench --comparar docs/bench/A.json                              # roda agora e compara com A
gros bench --rmw zenoh                                               # troca o RMW só nesta rodada (fastrtps, cyclonedds, zenoh)
gros bench --ocioso                                                  # não simula: mede o computador parado
```

## Computador parado (`--ocioso`)

Espera a área de trabalho ter 60 s de vida (`--espera`) e mede. Recusa, com saída 6, se houver simulação, compilação ou apt
rodando. É o `tools/gros/cli/_ocioso.py`, que roda sozinho num Linux sem GROS: `python3 _ocioso.py --saida kubuntu.json`.

| Campo | O que é |
|---|---|
| `resultados.ram_ociosa_mb` | MemTotal − MemAvailable, a do meio de 5 leituras |
| `resultados.folga_do_kernel` | soma das marcas `low` e `high` da memória: o kernel as mantém livres, e elas entram na RAM "em uso" acima. O GROS as aumenta (`vm.watermark_scale_factor`) |
| `resultados.maiores` | os processos que mais ocupam, em PSS, com a unidade do systemd. `"pss": false` = processo de outro usuário, e o número é o RSS (como root, todos saem em PSS) |
| `resultados.swap_disco_mb`, `zram_mb` | separados: zram é RAM comprimida; só o do disco quer dizer que faltou memória |
| `resultados.agente_processos` | processos do agente (`claude`, `gros-mcp`, unidades `gros-agent*`). A meta é zero |
| `resultados.boot` | segundos de firmware, carregador, kernel, `graphical.target` (`ate_o_alvo_s`) e área de trabalho (`ate_o_plasma_s`). Este último só vale com login automático: senão conta quem digitou a senha |

## Metas e valores aceitos

`metas.json` tem as metas do plano 7.7; `aceitos.json` diz qual JSON desta pasta é a referência de cada VM
(`{"a-fraco": {"ocioso": "X.json", "kubuntu": "Y.json"}}`; tipos: `ocioso`, `ocioso-ros`, `bench-lite`, `bench-padrao` e
`kubuntu`, a linha de base). Quem mede e confere é o `lab/vbox/medir.py`:

```
python lab/vbox/medir.py --vm inst --saida PASTA --perfil a-fraco     # mede, mostra a tabela e falha se algo piorou > 10%
python lab/vbox/medir.py --avaliar PASTA                              # só a tabela; sai 5 se piorou
python lab/vbox/linha-de-base.py --saida PASTA --perfil a-fraco       # monta um Kubuntu de fábrica e mede igual
```

Medida nova vira referência quando alguém copia o JSON para cá e muda o `aceitos.json`, no mesmo commit que explica por quê.

## O que cada número quer dizer

| Campo | O que é |
|---|---|
| `resultados.ram_ociosa_mb` | RAM em uso (MemTotal − MemAvailable) antes de ligar a simulação. No PC com Plasma é a "RAM ociosa após login"; na forja (sem área de trabalho) é só o sistema. |
| `resultados.ram_sistema_media_mb` / `_pico_mb` | RAM em uso na máquina inteira durante a navegação |
| `resultados.total` | soma dos processos da simulação: CPU média e pico (100% = 1 núcleo), RSS de pico, PSS médio (memória sem contar biblioteca compartilhada duas vezes) |
| `resultados.processos` | o mesmo, por processo (`component_container [nav2_container]` é o Nav2 inteiro, composto) |
| `resultados.total.cpu_por_segundo_simulado_pct` | CPU média ÷ fator de tempo real. Quando a máquina está saturada, o Gazebo desacelera e a CPU "de relógio" fica parecida entre perfis; esta é a que mostra o custo de verdade. O `--comparar` calcula também para JSON antigos |
| `resultados.fator_tempo_real` | tempo simulado ÷ tempo de relógio, medido pelo `/clock` durante as metas. Só no nível 2 (Gazebo) |
| `resultados.ciclos_perdidos` | linhas "Control loop missed its desired rate" do controlador do Nav2, por minuto navegando |
| `resultados.tempo_ate_nav2_ativo_s` / `tempo_ate_primeira_meta_aceita_s` | do comando até o Nav2 ativo / até a primeira meta aceita |
| `resultados.metas` | metas tentadas, alcançadas, taxa de sucesso e tempo médio por meta |
| `resultados.carga_antes` / `carga_media_durante` | *load average* de 1 min: se estiver alto, a máquina estava ocupada com outra coisa e o número não vale como referência |
| `resultados.swap_pico_mb`, `zram_pico_mb` | swap em disco e em zram no pior momento. Nos JSON de antes de 22/12/2026, o primeiro somava os dois |
| `cenario.rmw`, `modo`, `perfil_boot`, `sessao`, `edicao` | em que estado a máquina estava; os três primeiros entram na comparação de cenário; quando só o `perfil_boot` muda ("baixa latência" contra o normal), o `--comparar` informa os boots em vez de avisar |
| `resultados.zram`, `disco`, `boot` | zram (tamanho, dados, comprimido), disco da raiz, `systemd-analyze time` |

`null` quer dizer "não mediu" (o Nav2 não subiu, nenhuma meta chegou), nunca zero. No `--comparar`, um JSON atual com
`erro`, processo morto ou nenhuma meta alcançada conta como regressão (sai 5), e também a métrica que a base tinha e o
atual não (`← SUMIU`). Se quem falhou foi a base, sai 1: ela não serve de referência.

## Cenário fixo
TurtleBot 3 Waffle no `tb3_sandbox`, pose inicial (−2,0; −0,5), metas (0,5; 1,8) → (1,8; 0,5) → (0,6; −1,7) →
(−2,0; −0,5), repetidas até acabar a duração. Nível 2 = Gazebo só servidor com `--headless-rendering`.
Sem `--perfil`, é sempre `lite`: ao contrário do `gros sim`, o bench não segue o perfil da máquina das Boas-vindas
(o cenário é fixo). Sem `--render`, vale a escolha do `gros hw gpu`; `cenario.render_origem` diz de onde ela veio, e o
`--comparar` avisa quando os dois JSON não são do mesmo cenário (perfil, nível, controlador, render, mapa,
intra-processo, duração, RMW, modo do `gros mode`, perfil de boot) ou da mesma máquina (CPU e threads). Campo que só um dos dois gravou sai como "não registrado".
A simulação do bench só é vista nesta máquina (`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`), mesmo com `gros ros net lan`.

## O que já está aqui

| Arquivo | Onde | Observação |
|---|---|---|
| `a-fraco-2026-12-22-ocioso.json`, `…-ocioso-ros.json` | VM QEMU no GitHub (Xeon 6975P-C, 2 vCPU, 4 GB, sem GPU), GROS Lite instalado da ISO | **aceitos**. O do meio de 3 boots: 1266, 1271 e 1268 MB; em Modo ROS, 1245, 1252 e 1254 MB |
| `kubuntu-a-fraco-2026-12-22.json` | a mesma máquina, logo em seguida: Kubuntu 26.04 montado pelo `linha-de-base.py` (sem o ROS) | **linha de base**. O do meio de 1164, 1158 e 1174 MB |
| `a-fraco-2026-12-22-lite.json`, `…-padrao.json` | a mesma VM do GROS, com o `gros` do repositório | nível 2, **uma rodada de 60 s de cada**: ainda não é referência (faltam 3 de 120 s) |
| `forja-2026-11-23-lite.json`, `forja-2026-11-23-padrao.json` | forja (VirtualBox no PC A, 6 vCPU, 8 GB, **sem GPU, CPU sem AVX**) | **piso, não referência**: a VM estava dividida com outros agentes. "padrão" lá é com DWB no lugar do MPPI (o MPPI do Lyrical cai sem AVX/FMA — ADR 0009). **O mapa não ficou registrado neles** (o campo `mapa` entrou no JSON depois): pela ordem dos commits o lite já usava o de 0,10 m, mas o arquivo não prova. São de antes do prazo de 1000 ms do servidor de ação (achado 6 do ADR) |
| `forja-2026-11-23-serie/` | forja | a série usada no ADR 0009: 3 rodadas de cada perfil (as 3 com o mapa de 0,05 m), costmap local de 2 m e lite sem intra-processo. Na `padrao-2`, a 4ª meta aparece como `PRAZO`, mas foi cortada pelo fim dos 90 s (erro de rótulo corrigido depois) |
