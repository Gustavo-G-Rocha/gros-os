# k54-ros-generico: XWayland só nos ícones, sem `gros mode dev`, e nada de robô específico

- Prioridade 2 · prova em VM: sim (da sessão principal)
- Arquivos: tools/gros/cli/mode.py, hw.py; packages/gros-core (ros.conf, udev, usb.tsv, atalhos); agent/skills; tests/tarefas; docs/adr/0010, 0017, 0027, 0035; checklists; docs/PLANO_MESTRE_GROS.md só na nota do item 4

## Tarefa

1. **23B:** RViz, Gazebo e parentes abrem por XWayland **só pelos ícones do menu**. No terminal vale o Wayland do sistema, sem variável escondida no ambiente. Quem abrir pelo terminal e cair no
   problema conhecido precisa achar a saída: `gros ros` ou `gros doctor` diz "abra pelo menu, ou rode com `QT_QPA_PLATFORM=xcb`". O `gros sim`, que abre as janelas sozinho, conta como ícone: decida e
   registre no ADR 0010. O gros-mcp que abre RViz também.
2. **24B:** o `gros mode dev` sai: comando, ajuda, completions, `ros.conf`, testes e docs. O que ele fazia e ainda serve ao `gros mode ros` fica lá. Quem estava no modo dev ao atualizar volta ao
   normal sozinho (nada fica desligado para sempre).
3. **O projeto RAS acabou.** Nada no sistema supõe o LiDAR LD06/LD19, a placa Heltec ou o robô RAS como "o do dono". Os drivers continuam (são úteis a qualquer um), mas os textos, exemplos,
   skills, regras udev, checklists e tarefas-roteiro falam de "um LiDAR", "uma placa". O nome fixo `/dev/ldlidar` só existe com o driver instalado (25A, já feito); veja se um nome genérico
   (`/dev/gros-lidar`) serve melhor e mantenha o antigo como apelido. `agent/skills/gros-hardware/SKILL.md` diz que LD06/LD19 e micro-ROS não têm pacote: têm.
4. O teste final (Fase 7) vira "um robô genérico em simulação, do zero: criar o pacote, simular, mapear, navegar, gravar e abrir a gravação". Escreva o roteiro em `docs/checklists/` e o que dele a
   máquina consegue provar sozinha (`gros sim`). No plano, só uma nota na Fase 7 e na 13.1 apontando para a decisão 29.

## Prova

`tests/test_modo_ros.py`, `tests/test_skills.py`, `tests/test_mcp_hardware.py`, `sudo make fumaca-sessao` e a prova dos atalhos (`Exec=` com XWayland, terminal sem). `git grep` do que sobrou, com o motivo.
