# k20-colcon-e-workspace: Compilar ROS sem derrubar a máquina: wrapper do colcon, workspace pronto e gros ros on que vale no terminal (critério 8)

- Prioridade 1 · uso da forja: pesado · prova em VM: não
- Depende de: k00-terreno
- Arquivos principais: packages/gros-desktop/raiz/usr/lib/gros/ros/bin/colcon (novo); packages/gros-desktop/raiz/usr/share/gros/ros/bashrc-ros; ros/colcon/ e ros/modelos/workspace/ (novos); packages/gros-ros-lite/montar.d/60-colcon.sh (novo); tools/gros/cli/ros.py; tools/gros/cli/doctor_ros.py (novo); agent/skills/gros-ros-novo-robo/SKILL.md; tests/test_colcon.py (novo); docs/adr/0031-colcon-e-workspace.md (novo)
- Lacunas que fecha: cli/4.3-ros-on-no-terminal, cli/4.3-doctor-dds, ros-desempenho/7.3-colcon, ros-desempenho/7.7-colcon-nao-mata-sessao, ros-desempenho/7.3-logs-rotacao, programas/8.1-colcon-mixins, programas/8.7-workspace-claude-md, programas/8.7-prompt-bash

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k20 -b wp/k20-colcon-e-workspace noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0009, 0010 e 0017 e o plano (docs/PLANO_MESTRE_GROS.md) 4.3, 7.1 (DDS), 7.3, 7.7, 8.1 e 8.7. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja, que tem o ROS (`lab/vbox/forja.sh rodar k20 make teste`; compilação na fila de vagas). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. Regra 3: otimização só fica com número antes e depois. ADR: 0031.
PRÉ-REQUISITO: fx-modo-ros junto.

CONTEXTO. ccache, mold e ninja vêm instalados, mas nada os liga. O `gros ros on` exporta MAKEFLAGS=-jN pela RAM livre, que vale por pacote: o colcon compila vários pacotes ao mesmo tempo, o total multiplica, e o Ninja nem lê esse valor. A meta 7.7 é que `colcon build` nunca mate a sessão por memória.
1. WRAPPER `colcon` em packages/gros-desktop/raiz/usr/lib/gros/ros/bin, no esquema dos de rviz2, gz e rqt (PATH do `gros ros on` e função no bashrc-ros). Em `colcon build`: calcula na hora o total de tarefas pela RAM livre (cerca de 2 GB por tarefa de C++) e divide entre os pacotes em paralelo e o paralelismo de cada um; aplica --symlink-install, Ninja, ccache e mold; roda num escopo próprio do systemd do usuário com teto de memória, para a falta de RAM atingir só a compilação (o k23 escolhe o protetor de memória contando com esse escopo). O que o usuário passar na linha vence; há um jeito de desligar; `colcon test` avisa quando os testes ficaram fora. Outros subcomandos passam intactos.
2. MIXINS em /usr/share/gros/ros/colcon (release, ccache, mold, ninja e sem-testes com BUILD_TESTING=OFF), registrados sem rede no primeiro uso, sem apagar os do usuário.
3. `gros ros novo <nome>`: ~/ros_ws/<nome> com src, CLAUDE.md modelo (o que é, como compilar, como simular; sem pip global; perfil lite em máquina fraca), .envrc que chama o gros ros on, .gitignore, padrões do colcon e git init. Nunca sobrescreve pasta; funciona sem o Claude. `gros ros build [workspace] [pacotes]`: o wrapper com resumo curto (pacotes ok e falhos, primeiras linhas do erro e o log) e saída `--json`; avisa em Modo ROS. O k19 usa os dois.
4. `gros ros on` DIGITADO num terminal só imprime os exports. Faça valer como o plano escreve: quando a saída é um terminal, abra um bash já com o ambiente e o workspace, ou entregue função de shell; escolha e registre. O uso com eval, os wrappers e os menus do Dolphin não mudam, e terminal comum não carrega o setup.bash.
5. ROSDEP: o python3-rosdep do 26.04 não traz a lista de fontes e nada roda o rosdep init, então `rosdep install` falha num sistema novo. Entregue a lista (o conteúdo já está em tools/ros-deb/construir.py) por packages/gros-ros-lite/montar.d/60-colcon.sh e atualize no primeiro uso.
6. PROMPT enxuto com ramo do git, workspace e ROS_DOMAIN_ID, sem atropelar um PS1 do usuário, com a cor 3 do terminal no lugar do âmbar fixo do bashrc-ros, que some no tema claro.
7. DOCTOR em tools/gros/cli/doctor_ros.py (CHECAGENS_EXTRAS, como o hw.py): os três parâmetros do DDS contra /etc/sysctl.d/60-gros-ros.conf, a biblioteca do RMW escolhido, domínio acima de 101, ROS_LOCALHOST_ONLY definida e, no alcance de rede, interface com multicast. No --brief só com problema.
8. LOGS: regra do systemd-tmpfiles de usuário com 14 dias para ~/.local/state/ros/log e ~/.ros/log, mais um teto de tamanho.
MEDIDA: compile quatro pacotes do navigation2 (nav2_costmap_2d, nav2_controller, nav2_planner, nav2_mppi_controller) na tag da versão instalada e anote tempo e pico de RAM com e sem o wrapper, com 4, 8 e 16 GB simulados. O comando ros está em tools/gros/cli/ros.py (k00); não crie opção que receba caminho. NÃO mexa em _simlib.py, bench.py (k08) nem mode.py (k41).

## Prova

pytest com colcon falso: argumentos certos para 4, 8 e 16 GB livres e respeito ao que o usuário passou; `gros ros on` num pseudoterminal deixa ROS_DISTRO valendo e o eval continua igual. Na forja: `gros ros novo teste` e `gros ros build` usando ccache e mold; tabela de tempo e pico de RAM; `rosdep install` num chroot novo. Na a-fraco (caso-memoria do k38): compila 3 vezes sem a sessão cair.
