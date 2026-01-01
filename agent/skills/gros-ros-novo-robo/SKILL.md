---
name: gros-ros-novo-robo
description: Cria o esqueleto de um robô novo em ROS 2 Lyrical — workspace, descrição (URDF/xacro), bringup, Nav2 e simulação no Gazebo. Use quando pedirem para começar um robô, workspace ou projeto ROS do zero.
argument-hint: "[nome-do-robo]"
---

# Robô novo no ROS 2

1. Pergunte só o essencial, se não estiver no pedido: nome, tração (diferencial, omni, Ackermann), sensores
   (LiDAR? câmera? IMU?), se vai simular.
2. Confira o ambiente: `mcp__gros__ros_ambiente` (ROS instalado? workspaces que já existem).
3. Workspace: `gros ros novo <nome>` cria `~/ros_ws/<nome>` com `src/`, `CLAUDE.md`, `.gitignore`, `.envrc`, padrões do
   colcon e git; nunca sobrescreve uma pasta. Preencha no `CLAUDE.md` o que é o robô.
4. Pacotes: `<nome>_description` (xacro com base, rodas, sensores, `ros2_control` se fizer sentido),
   `<nome>_bringup` (launch do robô real e da simulação), `<nome>_navigation` (parâmetros do Nav2 a partir do
   perfil `lite` quando a máquina for fraca).
5. Dependências: `rosdep install --from-paths src --ignore-src -y`. Compile com `gros ros build <nome>` (ou `--json`):
   ele escolhe as tarefas pela RAM livre e mostra o erro de cada pacote; não some `--parallel-workers` nem `-j`.
   Depois rode o `ros2 launch` da simulação.
6. Confira com `mcp__gros__ros_grafo` que os tópicos esperados existem e com `mcp__gros__ros_topico_amostra` que
   `/scan` e `/odom` têm dados.
7. Entregue: árvore criada, comando para simular, comando para o robô real e o que falta (calibração, nomes fixos
   de USB → `/gros-hardware`).
