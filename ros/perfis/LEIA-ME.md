# Perfis de simulação do GROS (plano mestre 7.5)

Instalados pelo pacote `gros-ros-lite` em `/usr/share/gros/ros/perfis/`. Usados por `gros sim` e `gros bench`.
Decisões e medidas: `docs/adr/0009-perfis-lite-sim-bench.md`.

**Nada em `lite/` e `padrao/` é escrito à mão** (nem o `nivel1/tb4_sandbox.world.xml`). Tudo sai de `ros/perfis/gerar.py`, que lê os arquivos REAIS do ROS 2 Lyrical
instalado (`/opt/ros/lyrical/share/...`) e aplica a tabela 7.5. Se o upstream mudar de um jeito que o
gerador não reconhece, ele para com erro em vez de gerar às cegas. `pytest` confere (na forja, onde há ROS)
que o que está no git bate com uma geração nova.

```
python3 ros/perfis/gerar.py              # regenera (na forja)
python3 ros/perfis/gerar.py --conferir   # só confere
```

Mudou uma frequência de mapa de custo, a resolução ou o raio do robô? Mude no `gerar.py`: os prazos do controlador e do
planejador e o raio do mapa global são contas em cima desses números. Depois, prove com o robô andando (Ubuntu com root; ~10 min):

```
make deb && sudo tests/sim-chroot.sh 0 10                                   # chega em todas?
sudo env GROS_SIM_LIMPAR=local,global tests/sim-chroot.sh 0 2               # e limpando os mapas no caminho?
```

| Arquivo | De onde vem | O que muda |
|---|---|---|
| `lite/nav2_params.yaml` | `nav2_bringup/params/nav2_params.yaml` | controlador 20→10 Hz; MPPI → Regulated Pure Pursuit; costmap local 5/2→3/1 Hz, camada voxel → obstáculo 2D; costmap global 1→0,5 Hz e 0,05→0,10 m; AMCL 2000→500 partículas; suavizador 20→10 Hz; loopback com 180 feixes a 5 Hz; prazo de resposta do servidor de ação 20→1000 ms (ADR 0009, achado 6); prazos de 1,5 ciclo do mapa de custo (achado 7); raio do robô e inflação do mapa global, mira do RPP e loopback sem ruído (achado 8) |
| `lite/mapas/tb3_sandbox_010.{yaml,pgm}` | `nav2_bringup/maps/tb3_sandbox.{yaml,pgm}` | mapa a 0,10 m (2×2 pixels → 1, fica o mais escuro: obstáculo não some). O costmap global usa a resolução do mapa, não a do parâmetro |
| `lite/rviz/nav2_leve.rviz` | `nav2_bringup/rviz/nav2_default_view.rviz` | 30→10 quadros/s; sem nuvem de partículas, voxels, trajetórias, câmera e modelo do robô |
| `lite/gz/tb3_sandbox_lite.sdf.xacro` | `nav2_minimal_tb3_sim/worlds/tb3_sandbox.sdf.xacro` | passo de física 3→4 ms; motor de render escolhível (`render_engine`) |
| `lite/gz/gz_waffle_lite.sdf.xacro` | `nav2_minimal_tb3_sim/urdf/gz_waffle.sdf.xacro` | LiDAR 360→180 amostras (5 Hz, como já era); câmera de profundidade removida; IMU 200→50 Hz |
| `padrao/nav2_params_sem_fma.yaml` | `nav2_bringup/params/nav2_params.yaml` | igual ao upstream, mas DWB no lugar do MPPI e prazo do servidor de ação 20→1000 ms — só para CPU sem AVX/FMA (o MPPI do Lyrical cai com SIGILL nelas) |
| `nivel1/tb3_sandbox.world.xml` | escrito à mão a partir do `demo_turtlebot_world` do MVSim | nível 1: mesmo mundo do tb3_sandbox, TB3 só com LiDAR 2D (180 feixes, 5 Hz), sem câmera nem modelo 3D baixado |
| `nivel1/tb3_mvsim_launch.py` | escrito à mão | nível 1: MVSim sem janela + Nav2 com AMCL; desliga `enable_stamped_cmd_vel` (o MVSim só aceita `Twist`) |
| `lite/gz/tb4_lite.urdf.xacro` | `nav2_minimal_tb4_description/urdf/` (robô, LiDAR, câmera e base) | TurtleBot 4 num arquivo só: LiDAR 360→180 amostras e 10→5 Hz; câmera RGB-D removida e a malha dela (12 MB) trocada por uma caixa; IMU 200→50 Hz |
| `nivel1/tb4_sandbox.world.xml` | `nivel1/tb3_sandbox.world.xml` | o mesmo mundo com o TB4 no lugar do TB3 (gerado: mude o do TB3 e rode o gerador) |
| `nivel1/tb4_mvsim_launch.py` | escrito à mão | nível 1 do TB4: o launch do TB3 com o mundo acima |
| `nivel2/tb4_gz_launch.py` | escrito à mão | níveis 2 e 3 do TB4: o launch do Nav2 mais o nó que põe o robô no mundo (ADR 0049) |

No perfil lite o TB4 anda no mundo pequeno do TB3 (`tb3_sandbox`), com as mesmas metas: o depot do Nav2 baixa o modelo
da internet.

O perfil **padrão** é o upstream sem mudança nenhuma (`/opt/ros/lyrical/share/nav2_bringup/...`); por isso não
tem arquivo aqui, a não ser o substituto sem FMA.
