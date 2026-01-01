# k19-mcp-ros: gros-mcp de ROS: diagnóstico, TF, perfil lite no robô do usuário, simulação, build, parâmetros e gravação

- Prioridade 2 · uso da forja: pesado · prova em VM: não
- Depende de: k13-mcp-base
- Arquivos principais: agent/mcp/gros_mcp/ferramentas/ros.py (só o ambiente); agent/mcp/gros_mcp/ferramentas/ros_diagnostico.py, ros_nav2.py e ros_execucao.py (novos); agent/mcp/gros_mcp/ros_ajudantes/ (novo); ros/perfis/gerar.py; packages/gros-ros-lite/montar.d/50-ajudantes-mcp.sh (novo); agent/skills/gros-ros-afinar/SKILL.md; agent/agents/ros.md; tests/test_mcp_ros.py (novo)
- Lacunas que fecha: mcp/5.5-ros-sim, mcp/5.5-ros-nav2-perfil, mcp/5.5-ros-diagnostico, mcp/5.5-ros-ambiente-conf, mcp/5.5-ros-tf-checar, mcp/5.5-ros-param, mcp/5.5-ros-workspace-criar, mcp/5.5-ros-build, mcp/5.5-ros-bench, mcp/5.5-ros-bag, ros-desempenho/7.6-ros-bench-mcp

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k19 -b wp/k19-mcp-ros noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0009, 0010 e 0011 e o plano (docs/PLANO_MESTRE_GROS.md) 5.5 (tabela ROS), 7.3, 7.5 e 7.6. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja, que tem o ROS instalado (`lab/vbox/forja.sh rodar k19 make teste`; simulação na fila de vagas). Sem push; não edite STATUS.md, o plano nem o classificador (k01): use a classe de MCP_GROS e entregue um parágrafo para o STATUS. Regra 6: esquema, teste e classe para cada ferramenta. ADR: 0034.
DEPENDE do k13: descoberta automática de módulos, ctx.tarefa e snapshot só para quem muda o sistema.

CONTEXTO. O portão 4c cita 'deixa o Nav2 mais leve', e hoje o servidor só tem ros_ambiente, ros_grafo e ros_topico_amostra. Crie arquivos novos em agent/mcp/gros_mcp/ferramentas/ (um por assunto) e ajudantes rclpy em agent/mcp/gros_mcp/ros_ajudantes/, rodados com o Python do ROS e tempo-limite.
1. CONSERTO ANTES: ros_ambiente lê só o ros.env, ignora /etc/gros/ros.conf e o do usuário, descarta RMW_IMPLEMENTATION e guarda o ambiente enquanto o servidor viver. Use a precedência do `gros ros status` e diga de onde veio cada valor.
2. ros_diagnostico: itens ok, aviso ou falha com o conserto: domínio, alcance e RMW coerentes entre nós; sysctl do DDS; QoS incompatível; /clock e use_sim_time; TF; frequências de /scan, /odom, /tf e /cmd_vel; costmaps; nós do Nav2 ativos; RAM e CPU. Cabe em 30 s, o mais grave primeiro. ros_tf_checar: árvore, quadro com dois pais, ilhas, laços e atraso, dizendo se map, odom, base_link e laser fecham.
3. ros_nav2_perfil: aplica a tabela 7.5 sobre o nav2_params.yaml do robô do USUÁRIO, preservando footprint, quadros e tópicos, com antes e depois por parâmetro e cópia de segurança; troca o MPPI em CPU sem FMA. Para isso, exponha as transformações de ros/perfis/gerar.py (nav2_lite, rpp, dwb) como funções e instale-as por packages/gros-ros-lite/montar.d/50-ajudantes-mcp.sh.
4. ros_sim (iniciar, estado, parar; com meta devolve CHEGOU ou não), uma por vez. ros_param_ler e ros_param_escrever, em execução e em arquivo YAML do workspace, preservando comentários e devolvendo o valor anterior. ros_bench acha o último JSON do mesmo cenário e devolve só o que mudou além do ruído, sem aceitar caminho de saída. ros_bag grava mcap em ~/ros-bags com limite de tamanho, tempo e espaço, reproduz e lista. ros_workspace_criar e ros_build chamam `gros ros novo` e `gros ros build --json` do k20; se ele ainda não estiver junto, deixe essas duas para o fim.
5. TEXTO: a skill gros-ros-afinar trata bench e perfis como dúvida, e o subagente ros precisa das ferramentas novas. Se o k26 já estiver junto, tire a exceção dela em tests/test_skills.py.
No fim, `make mcp-doc`; docs/gros-mcp.md é gerado: em conflito, regenere. NÃO mexa no servidor (k13), em _simlib.py nem em bench.py (k08).

## Prova

Na forja, com `gros sim` nível 0: ros_diagnostico tudo ok; quebrando de propósito use_sim_time, QoS, /scan e um quadro com dois pais, cada defeito aparece com o conserto certo; ros_sim com meta devolve CHEGOU e parar não deixa processo; do arquivo do upstream, ros_nav2_perfil reproduz o perfil lite versionado e, noutro robô, footprint e quadros ficam intactos.
