# Placa como nó do ROS 2 (micro-ROS)

`gros_placa/` é um programa só, que serve nas duas ferramentas. Copie a pasta para a sua antes de mexer:

```
cp -r /usr/share/gros/ros/micro-ros/gros_placa ~/
```

**Arduino** (não compila o micro-ROS: a biblioteca já vem pronta, no `gros-embedded`)

```
arduino-cli compile --fqbn esp32:esp32:esp32 --library /opt/gros-extras/micro-ros-arduino ~/gros_placa
arduino-cli upload --fqbn esp32:esp32:esp32 --port /dev/ttyUSB0 ~/gros_placa
```

Na Arduino IDE, uma vez só: `ln -s /opt/gros-extras/micro-ros-arduino ~/Arduino/libraries/micro_ros_arduino`. A biblioteca
pronta serve ao ESP32 clássico, não ao S2, S3 e C3: para esses, use o PlatformIO.

**PlatformIO**: `cd ~/gros_placa && pio run --target upload` (outra placa: mude o `platformio.ini`).

No computador, com a placa no USB:

```
ros2 run micro_ros_agent micro_ros_agent serial --dev /dev/ttyUSB0 -b 115200
ros2 topic echo /gros/placa
```

O agente vem no `gros-robot-drivers`. Se o `gros ros domain` não for 0, ponha o mesmo número em `DOMINIO`, no programa.
