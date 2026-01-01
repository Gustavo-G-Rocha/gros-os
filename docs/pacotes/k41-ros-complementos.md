# k41-ros-complementos: ROS que falta e não trava o Portão: plugin do PlotJuggler, micro-ROS para placas, TurtleBot 4 lite, layout e contêineres

- Prioridade 3 · uso da forja: pesado · prova em VM: não
- Depende de: nada nesta lista
- Arquivos principais: tools/ros-deb/fontes.ini e remendos/; packages/metapacotes.ini (gros-ros); tools/gros/cli/mode.py (abrir_layout); ros/perfis/ (TB4); tools/gros/cli/_simlib.py (só tb4); packages/gros-ros-lite/montar.d/70-complementos.sh (novo); docs/adr/0049-ros-complementos.md (novo)
- Lacunas que fecha: cli/7.5-sim-tb4, cli/7.4-mode-layout, ros-desempenho/7.5-tb4-lite, ros-desempenho/7.3-humble-jazzy, ros-desempenho/7.4-limites, ros-desempenho/7.4-layout-de-trabalho, programas/8.1-plotjuggler-ros, programas/8.1-micro-ros-bibliotecas

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k41 -b wp/k41-ros-complementos noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, tools/ros-deb/LEIA-ME.md, ros/perfis/LEIA-ME.md, os ADRs 0007, 0009, 0010 e 0017 e o plano (docs/PLANO_MESTRE_GROS.md) 7.3 a 7.5 e 8.1. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja, que tem o ROS (`lab/vbox/forja.sh rodar k41 make teste`; compilação e simulação na fila de vagas). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0049.
PRÉ-REQUISITO: wp/12, wp/14, fx-catalogo e fx-simbench juntos (mesmos arquivos).

Faça na ordem e pare onde a sessão apertar, entregando o que ficou inteiro:
1. PLOTJUGGLER COM ROS. Sem o plotjuggler-ros-plugins o PlotJuggler não assina tópico nem lê .db3. Primeiro confira com `make checar-fornecedores` se o .deb oficial já saiu; se não, receita em tools/ros-deb/fontes.ini (commit fixado, build sem rede, sem AVX). O gros-ros vai na Lite: entrando no campo `nosso`, o gancho repos-50-pacotes-do-gros.sh passa a exigir dist/ros também nela; registre.
2. MICRO-ROS PARA PLACAS. Descubra qual versão da biblioteca conversa com o agente do Lyrical (comece por v2.0.8-rolling e v2.0.8-kilted) usando o cliente de tools/ros-deb/testar-ponta-a-ponta.sh; entregue a biblioteca Arduino pelo `gros dev arduino` do k15, se estiver junto, e um modelo PlatformIO.
3. LAYOUT DO MODO ROS. `gros mode ros --abrir` abre um Konsole simples e um RViz sem configuração (abrir_layout em tools/gros/cli/mode.py). O plano 7.4 pede Konsole dividido nos perfis ROS e RViz leve: use a opção --layout do Konsole ou D-Bus e `-d` com o nav2_leve.rviz de /usr/share/gros/ros/perfis.
4. TURTLEBOT 4. Nível 1: mundo e launch do MVSim em ros/perfis/nivel1. Níveis 2 e 3: sensores e mundo lite gerados por ros/perfis/gerar.py, como os do TB3; nada baixado na hora de rodar (confira a licença dos modelos do depot, ou use o TB4 no tb3_sandbox lite).
5. LIMITES do perfil ROS: decida em ADR se o grupo do usuário ganha prioridade de tempo real e memória travada (use_realtime_priority do Nav2, ros2_control) e mais arquivos abertos; só entra com número antes e depois.
6. HUMBLE E JAZZY: receita do distrobox em /usr/share/gros com imagem oficial fixada por digest, sem herdar o ambiente do Lyrical, com RViz na tela e o mesmo ROS_DOMAIN_ID.
NÃO FAÇA: não mexa em bench.py nem em preparar_env do _simlib.py (k08); no _simlib.py, só a entrada tb4 de ROBOS.

## Prova

PlotJuggler lista tópicos e abre o .db3 do corpus; o cliente micro-ROS publica através do agente; `gros sim tb4` níveis 0 a 2 com meta, sem rede; `gros mode ros --abrir` com dois painéis e o RViz leve numa sessão virtual.
