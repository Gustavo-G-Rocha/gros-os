---
name: gros-hardware
description: Traz um dispositivo novo para o GROS — Arduino, ESP32, LiDAR, câmera, controle, adaptador serial — identifica, dá nome fixo, instala driver, grava programa e testa. Use quando plugarem algo novo ou "meu LiDAR/Arduino não aparece".
---

# Dispositivo novo

1. Identifique: `mcp__gros__hw_serial_listar` (portas seriais com fabricante, modelo provável, permissão e quem usa)
   e `mcp__gros__hw_inventario` com `secoes: [usb, cameras]`. Se precisar descobrir qual é, peça para o dono
   desplugar e plugar de novo e compare. O `gros doctor` diz que metapacote ajuda com o que está ligado.
   Não aparece nem no `usb`? É cabo (muitos só carregam), porta ou energia, não driver.
2. Permissão: se `posso_usar` for falso, o usuário precisa do grupo `dialout` (vale depois de sair e entrar de
   novo). Se `brltty` ou `ModemManager` estiverem pegando a porta, diga.
3. Ouça: `mcp__gros__hw_serial_monitor` lê a porta por alguns segundos, descobre a velocidade e reconhece o LD06/LD19.
   Só escuta, mas abrir a porta reinicia o Arduino Uno: nunca com o robô andando.
4. Nome fixo: `mcp__gros__hw_udev_regra` com `acao: criar`, `nome` (`lidar`, `base`) e `porta`. Com chip genérico (o CP2102
   do LD06 e o do RPLIDAR são iguais) o nome fica preso à entrada USB: avise o dono para não trocar de entrada.
5. Driver (tudo no `gros-robot-drivers`; na edição Lite, instale só o que precisa com `mcp__gros__pacote_instalar`):

   | Sensor | Pacote | Como subir |
   |---|---|---|
   | LDROBOT LD06, LD19 | `ros-lyrical-ldlidar-stl-ros2` | `ros2 launch ldlidar_stl_ros2 ld06.launch.py` (ou `ld19`), porta padrão `/dev/ldlidar` |
   | RPLIDAR A1 a A3, C1, S1 a S3 | `ros-lyrical-rplidar-driver` | `ros2 launch rplidar_driver rplidar_with_args.launch.py serial_port:=/dev/lidar serial_baudrate:=115200` |
   | LDS-01 (TurtleBot3) | `ros-lyrical-hls-lfcd-lds-driver` | `ros2 launch hls_lfcd_lds_driver hlds_laser.launch.py port:=/dev/lidar` |
   | RealSense | `ros-lyrical-realsense2-camera` | `ros2 launch realsense2_camera rs_launch.py` |
   | ESP32, Pico, STM32 com micro-ROS | `ros-lyrical-micro-ros-agent` | `ros2 run micro_ros_agent micro_ros_agent serial --dev /dev/base -b 115200` |

   RPLIDAR: sempre diga porta e velocidade; sem elas ele tenta para sempre uma porta que não existe. A1 e A2M8: 115200;
   A2M7, A2M12, A3 e S1: 256000; C1: 460800; S2 e S3: 1000000.
6. Teste de verdade: sensor ROS → suba o nó e use `mcp__gros__ros_topico_amostra` (com `vetores: false` para
   LiDAR); placa → `mcp__gros__hw_serial_monitor`.
7. Registre o que foi feito em uma frase e como desfazer.

Gravar programa em placa: `mcp__gros__hw_firmware_gravar`, primeiro `acao: compilar`, depois `acao: gravar`, e `acao: estado`
para acompanhar. Na primeira vez de cada placa o dono confirma na tela. O programa que estava nela se perde.
