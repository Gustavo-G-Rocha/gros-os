---
name: gros-ros-afinar
description: Mede e ajusta Nav2, Gazebo e DDS para esta máquina (PC fraco, vídeo integrado, 8 GB). Use quando pedirem para deixar a simulação ou a navegação mais leve, ou quando Gazebo/RViz/Nav2 estiverem lentos.
---

# Afinar ROS 2 para esta máquina

Regra 3 do projeto: **nenhuma otimização sem número antes e depois**. Uma mudança de cada vez.

1. **Está certo?** `mcp__gros__ros_diagnostico` com o robô ou a simulação rodando. Conserte as falhas antes de afinar:
   lentidão costuma ser relógio, TF ou CPU disputada.
2. **Meça o antes.**
   - A simulação do GROS: `mcp__gros__ros_bench` `acao=iniciar`, depois `acao=estado esperar=50`. Ele guarda a medida e
     compara com a última do mesmo cenário.
   - O robô do usuário: o bench não o conhece. Com ele navegando, anote CPU e RAM dos nós (`mcp__gros__sistema_processos`)
     e a frequência de `/scan`, `/odom` e `/cmd_vel` (`mcp__gros__ros_diagnostico`).
3. **Mude.** Do mais barato ao mais caro:
   - Nav2 do robô do usuário: `mcp__gros__ros_nav2_perfil` `acao=ver` no `nav2_params.yaml` de `src/`; mostre o antes e
     depois e os avisos, e então `acao=aplicar`. Ele guarda uma cópia e devolve o comando que desfaz.
   - Um parâmetro só: `mcp__gros__ros_param_escrever`, primeiro no nó que está rodando, para sentir o efeito. Gostou:
     o mesmo com `arquivo`, para ficar.
   - Simulação: `mcp__gros__ros_sim` com `perfil=lite`, ou um nível menor (0 é sem física).
   - Descoberta só local: `gros ros net local`.
4. **Reinicie o Nav2 e meça de novo**, do mesmo jeito e com a máquina igual. Mostre antes × depois numa tabela. Piorou ou não
   mudou: desfaça.
5. Arquivo de workspace vai no git do workspace. Não deixe simulação, bench ou bag rodando no fim sem avisar
   (`acao=parar`).

Se as ferramentas de escrita não aparecerem, a sessão não está no Operador: rode `gros bench` e `gros sim` no terminal, ou
abra a sessão com `gros claude`.
