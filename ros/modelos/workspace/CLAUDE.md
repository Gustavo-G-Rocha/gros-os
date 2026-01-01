# @NOME@ — workspace ROS 2

<!-- Preencha: que robô é, tração, sensores, o que ele tem de fazer. O Claude lê este arquivo ao abrir a pasta. -->
Robô: (descreva em duas linhas)

## Compilar
- `gros ros build` compila tudo; `gros ros build @NOME@ <pacote>` só o pacote e o que ele precisa. Mostra o erro e o log.
- No terminal ROS (`gros ros on ~/ros_ws/@NOME@`), `colcon build` faz o mesmo: divide as tarefas pela RAM livre e já liga
  Ninja, ccache, mold e `--symlink-install`. Não some `--parallel-workers` nem `-j` por conta própria.
- `--mixin release` para rodar de verdade; `--mixin sem-testes` compila menos. Dependências: `rosdep install --from-paths src --ignore-src -y`.
- Depois de compilar, abra outro terminal ROS ou rode `source install/setup.bash`.

## Simular
- `gros sim tb3` confere o Nav2 da máquina, sem este workspace. O launch deste robô vai no pacote `*_bringup`.
- PC fraco (8 GB, vídeo integrado): use o perfil lite, `gros sim tb3 --perfil lite`, e parta dos parâmetros em
  `/usr/share/gros/ros/perfis/lite`. Sem janela é bem mais leve.

## Regras
- O Python do sistema é do ROS: nada de `pip install` global. Dependência entra no `package.xml` e vem pelo `rosdep`.
- `build/`, `install/` e `log/` são gerados: fora do git, e podem ser apagados quando a compilação ficar estranha.
