# ADR 0034 — Ferramentas de ROS do gros-mcp: diagnosticar, mudar, simular e medir

- **Data:** 22/12/2026 · **Estado:** proposto
- Plano mestre: 5.5, 7.2, 7.5 e 7.6. Usa os perfis do ADR 0009, as tarefas do `ctx.tarefa` e o colcon do ADR 0031.

## 1. O diagnóstico mede num lugar e julga em outro

`ros_ajudantes/coletar.py` (Python do ROS) escuta o grafo por alguns segundos e devolve números. `ros_diagnostico.py`
julga em funções puras, testadas sem ROS. Cada item traz o conserto, e a ordem é gravidade e depois causa antes de
consequência (relógio, rede, QoS, TF, Nav2, dados, costmap).

- Domínio, RMW e alcance dos outros nós não se veem pelo grafo (quem difere some). Saem do ambiente dos processos do
  próprio usuário que carregaram o `librcl`, e só essas variáveis são lidas.
- O nó que publica `/clock` não é cobrado por `use_sim_time`: ele é a fonte do tempo.

## 2. O perfil no robô do usuário é a diferença entre dois arquivos, não uma segunda tabela

`ros_nav2_perfil` roda o `gerar.py` (que o `gros-ros-lite` passa a entregar) sobre o `nav2_params.yaml` do Nav2 instalado e
compara o antes e o depois. Só essa diferença vai para o arquivo do usuário, então mudança no perfil do GROS chega aqui
sem mexer nesta ferramenta.

- **Medida do robô nunca muda**: footprint, `robot_radius`, quadros e tópicos. Se o perfil mexeria, vira aviso.
- **O que o usuário já tem mais leve fica.** Uma frequência só desce, uma resolução só engrossa.
- **O controlador que troca o MPPI herda os limites dele** (velocidades e aceleração de giro). Robô Ackermann recebe RPP
  sem giro no lugar. Omnidirecional fica com o controlador que anda de lado: MPPI, ou DWB se a CPU não tem FMA.
- **Voxel vira obstacle só se todo sensor é LaserScan.** Com sensor 3D, fica e vira aviso.

O texto é editado nas posições que o PyYAML informa, para não perder comentário. Depois é relido: se os dados não são
exatamente os pedidos (âncora do YAML, por exemplo), nada é gravado. A cópia do original vai para
`~/.local/state/gros/agent/copias/`.

## 3. O que escreve no ROS só alcança esta máquina

`ros_param_escrever` em nó vivo e `ros_bag` reproduzindo rodam com descoberta `LOCALHOST` e sem vizinhos fixos, mesmo com
`gros ros net lan`: um robô no mesmo domínio obedeceria. O bag deixa de fora o que move o robô (`cmd_vel`, trajetórias),
a não ser com `comandos=true` e o ok do dono na tela. Um robô ligado nesta mesma máquina ainda é alcançado por
`ros_param_escrever`.

YAML só dentro da pasta pessoal e fora de pasta escondida; `install/` e `build/` são recusados, porque o colcon refaz.

## 4. Tarefas longas

- Uma simulação por vez, contando a que o dono abriu no terminal. Teto de memória: metade da RAM nos níveis 0 e 1, 70% com
  Gazebo.
- `ros_bench` compara com a última medida do mesmo cenário e usa a régua do `gros bench --comparar`; medida que falhou não
  serve de base.
- `ros2 bag record` divide arquivo por tamanho, mas não para. `gravar_bag.py` para no tamanho, no tempo ou quando sobram
  menos de 2 GB no disco, com SIGINT, que fecha o mcap.
- O colcon do GROS compila num escopo próprio do systemd, fora da tarefa. `ros_build acao=parar` para também os escopos
  que têm a marca do gros-mcp no ambiente; compilação do dono num terminal continua.

## Prova

`tests/test_mcp_ros.py` (na suíte) e `tests/prova-mcp-ros.py` (ROS, Nav2 e systemd de verdade, fora da suíte).
