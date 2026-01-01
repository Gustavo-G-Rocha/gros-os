# ADR 0049 — Complementos do ROS: PlotJuggler, micro-ROS para placas, layout, TurtleBot 4, Humble e Jazzy, limites

- **Data:** 22/12/2026 · **Estado:** proposto. Provados: `gros sim tb4` nos níveis 0 e 1. O resto está escrito e testado
  em peças (pytest), mas o roteiro de ponta a ponta ainda não rodou: ver "O que falta provar"
- Plano mestre: 7.3, 7.4, 7.5 e 8.1. Completa os ADRs 0007, 0009, 0010, 0016, 0017 e 0019.

## Decisões

1. **PlotJuggler com ROS.** O `plotjuggler-ros` oficial não existe para o Lyrical: entra em `tools/ros-deb`, com commit
   fixado e um remendo que abre `.db3` avulso (sem o `metadata.yaml`). O `gros-ros` o pede pelo campo novo
   `nosso_recomenda` do `metapacotes.ini`, que vira **Recommends**: sem o nosso `.deb` no repositório o `gros-ros` instala
   assim mesmo. Consequências: a ISO **Lite também passa a exigir `dist/ros`** (`make ros-deb` antes), e dois cliques num
   `.db3` abrem o PlotJuggler; sem o plugin, a ação mostra as informações do bag.
2. **micro-ROS para placas.** A biblioteca Arduino pronta (`v2.0.8-kilted`) vira o pacote `micro-ros-arduino`, no
   `gros-embedded`. Não há versão "lyrical"; a kilted e a rolling trazem o mesmo cliente XRCE-DDS, e a rolling muda sem
   aviso. O modelo em `/usr/share/gros/ros/micro-ros` serve na Arduino IDE e no PlatformIO. O PlatformIO compila o
   micro-ROS de ramos que andam: só a ferramenta (`micro_ros_platformio`) e a plataforma `espressif32` ficam fixadas. A
   biblioteca pronta serve ao ESP32 clássico; S2, S3 e C3 só pelo PlatformIO.
3. **Layout.** O `gros mode ros --abrir` divide o Konsole por D-Bus: a opção `--layout` não aceita perfil, e os dois
   painéis precisam do perfil do ROS. Se o D-Bus não responder em 8 s, fica um painel. O RViz abre com o
   `nav2_leve.rviz`.
4. **TurtleBot 4.** No perfil lite ele anda no `tb3_sandbox`: o mundo do upstream (depot) baixa o modelo do Gazebo Fuel;
   no perfil padrão o gros avisa. Nos níveis 2 e 3 vai o nosso `nivel2/tb4_gz_launch.py`, porque o launch do Nav2 só põe
   o TB4 no mundo quando é ele quem abre o Gazebo. O cabeçalho do URDF gerado fica numa propriedade do xacro: aquele
   launch lê o robô como YAML, e um `: ` em comentário derruba a subida.
5. **Limites do perfil ROS: não entram.** Tempo real (`rtprio`), memória travada (`memlock`) e mais arquivos abertos não
   têm número antes e depois (regra fixa 3). O Nav2 vem com `use_realtime_priority` desligado, e um processo da sessão com
   `rtprio` pode travar a máquina. Volta quando um robô com `ros2_control` mostrar atraso medido.
6. **Humble e Jazzy.** `/usr/lib/gros/ros/antigo humble|jazzy [programa]` cria e abre o contêiner do distrobox, com a
   imagem oficial fixada por digest. **Só podman sem root**: o distrobox cria com `--privileged`, que no Docker valeria
   como root na máquina. O ambiente é montado do zero, por lista: nada do Lyrical entra, só a tela, a sessão e o
   `ROS_DOMAIN_ID`. O Humble não conhece `ROS_AUTOMATIC_DISCOVERY_RANGE`; recebe `ROS_LOCALHOST_ONLY=1` quando a rede
   do ROS está fechada.

## O que rodou (máquinas do GitHub, 22/12/2026)

| Execução | Resultado |
|---|---|
| 51165285445 | TB4 chega à meta sem rede: nível 0 em 9,6 s, nível 1 em 9,1 s. **Nível 2 falhou** (YAML, decisão 4) |
| 51165285477 | pytest das partes mexidas (295 passaram, 4 pulados) e `make lint`, no commit `29feb49` |
| 51166392380 | pacote `micro-ros-arduino` montou e instalou; o lintian reprovou 8 bibliotecas `.a` (exceção anotada depois). **O agente não compilou**: a conferência achou instrução AVX no `libmicroxrcedds_agent.so`, sem flag de CPU no log. A causa apareceu em 23/12: o Ubuntu das máquinas do GitHub é a variante `amd64v3`, e o gcc dele gera x86-64-v3 por padrão. Compile com `sudo make ros-deb-limpo` |
| 51167353210 | PlatformIO com a plataforma solta: **falhou** no script do micro-ROS. Fixada em 6.13.0, ainda não compilada |
| 51165285799, 51165761701, 51167353761 | pararam nos 25 min, ainda instalando pacotes: nada testado. O roteiro ganhou prazo no apt |
| 51375398823 (23/12) | `sudo make fumaca-ros-deb` numa máquina do GitHub: os quatro pacotes de `tools/ros-deb`, o plugin do PlotJuggler inclusive, compilados no Ubuntu limpo em uns 6 min, sem AVX, instalados e conferidos: tudo certo |

## O que falta provar

`GROS_DESCARTAVEL=1 tests/complementos-ros.sh tb4 plotjuggler layout placa antigo`, numa máquina descartável com o ROS no
apt. O plugin do PlotJuggler compila e instala, mas ninguém o viu listar tópicos nem abrir um `.db3`. **Rode
`sudo make ros-deb-limpo` (ou `make ros-deb`, na forja) antes de montar a próxima ISO**. A
conferência de AVX fica como está (regra fixa 10); quando ela reprova, o roteiro mostra o padrão do compilador e a variante
do apt.
