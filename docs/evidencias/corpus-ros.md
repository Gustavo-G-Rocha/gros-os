# Corpus — arquivos e ações do ROS 2 (lyrical) de verdade

Gerado por `tests/corpus-ros.sh` em `forja`, ROS_DOMAIN_ID=175 (só localhost).

| Conferência | Resultado | Detalhe |
|---|---|---|
| ros2 bag info: rosbag2 sqlite3 (.db3) | ok | Messages:          2  |
| ros2 bag info: MCAP (.mcap) | ok | Messages:          2  |
| ros2 bag info: tópico e tipo no .mcap | ok | Topic information: Topic: /gros/corpus / Type: std_msgs/msg/String / Count: 2 / Serialization Format: cdr  |
| ros2 bag play (gravacao.mcap) publica /gros/corpus | ok | data: GROS  |
| ros2 bag play (gravacao.db3) publica /gros/corpus | ok | data: GROS  |
| Informações do bag (.bag do ROS 1): aviso em vez do erro do rosbag2 | ok | rc=2; gros: "gravacao.bag" é uma gravação do ROS 1 (formato 2.0). O ROS 2 não lê esse formato e o PlotJuggler do GROS também não (falta o plugin do ROS). Co |
| check_urdf: robo.urdf | ok | ---------- Successfully Parsed XML ---------------  |
| xacro: robo.urdf.xacro expande | ok |  |
| check_urdf: saída do xacro | ok | ---------- Successfully Parsed XML ---------------  |
| Visualizar robô (robo.urdf): /robot_description publicado | ok | GROS: robô de robo.urdf (link raiz: base_link) <robot name="gros_corpus"  |
| Visualizar robô (robo.urdf.xacro): /robot_description publicado | ok | GROS: robô de robo.urdf.xacro (link raiz: base_link) <robot name="gros_xacro"  |
| Abrir como mapa: map_server publica /map 20x20 a 0,05 m | ok | resolution: 0.05000000074505806 width: 20 height: 20  |
| ros2 launch teste.launch.py | ok | [INFO] [launch.user]: GROS corpus: launch.py ok  |
| ros2 launch teste.launch.xml | ok | [INFO] [launch.user]: GROS corpus: launch.xml ok  |
| ros2 launch teste.launch.yaml | ok | [INFO] [launch.user]: GROS corpus: launch.yaml ok  |
| gz sdf -k mundo.sdf | ok | Valid.  |
| gz sdf -k arena.world | ok | Valid.  |
| Gazebo normal carrega a física (referência) | ok | Loaded system [gz::sim::systems::Physics] for entity [1] |
| Abrir mundo (sem física): servidor sobe sem o sistema de física | ok | rc=0; Loaded system [gz::sim::systems::SceneBroadcaster] Loaded system [gz::sim::systems::UserCommands]  |
| ros2 run plotjuggler plotjuggler --help passa as opções (--datafile) | ok |   -d, --datafile <file_path>          Load a file containing data  |
| PlotJuggler pela ação (gravacao.mcap) abre e fica de pé (morto pelo timeout) | ok | rc=124;  |
| rviz2 -d visao.rviz abre e fica de pé (morto pelo timeout) | ok | rc=124; [ERROR] [1797950218.902302722] [rviz2]: Could not open file: /home/gros/.rviz2/persistent_settings The X11 connection broke: I/O error (code 1)  |

**Tudo certo.**

