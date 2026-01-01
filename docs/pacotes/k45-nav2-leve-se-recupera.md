# k45-nav2-leve-se-recupera: `gros sim` nível 0 chega sempre, e o Nav2 leve se recupera depois de limpar o mapa

- Prioridade 1 · uso da forja: nenhum (máquinas do GitHub) · prova em VM: não
- Depende de: fx-catalogo e fx-simbench (já estão na base desta leva)
- Arquivos principais: ros/perfis/gerar.py; ros/perfis/lite/ (gerado); ros/perfis/LEIA-ME.md; tests/sim-chroot.sh; tests/test_sim_bench.py; docs/adr/0009-perfis-lite-sim-bench.md

## Contexto

Medido em 22/12/2026 com `gros sim tb3 --perfil lite --level N --meta 0.5 1.8`, três vezes por nível, cada nível numa
máquina do GitHub (2 vCPU, sem mais nada rodando), com Nav2 1.5.4: níveis 1 e 2 chegaram 3 de 3; o nível 0 chegou 2 de 3.
A que falhou, em ordem (registro em D:/gros-lab/ponte/sim-n0.log):

    108.57 bt_navigator: Path validation failed. Invalid pose indices: [21]
    110.95 controller_server: Controller patience exceeded                       (erro 104)
    111.27 controller_server: Costmap timed out waiting for update               (erro 107)
    111.29 bt_navigator: Goal failed

Não é só carga: a máquina estava com carga 0,64. O achado 3 do ADR 0009 culpa a CPU disputada e pode estar incompleto.

## Tarefa

1. HIPÓTESE A (confirme ou derrube): o perfil leve quebra a recuperação em TODOS os níveis. O costmap local do lite
   atualiza a 3 Hz (um ciclo a cada 0,33 s), mas `controller_server.costmap_update_timeout` ficou em 0,3 s; o global atualiza a
   0,5 Hz (2 s) e `planner_server.costmap_update_timeout` ficou em 1,0 s. Quando a árvore de comportamento limpa um costmap,
   ele só volta a ser "current" no ciclo seguinte, então a tentativa que viria depois da limpeza estoura o tempo. No upstream
   (5 Hz e 1 Hz) cabe. Leia o código do Nav2 1.5.4 (isCurrent, ClearCostmap, computeControl, waitForCostmap) e prove com um
   teste determinístico: no meio da navegação, nos níveis 0 e 1, chame os serviços de limpar o costmap local e o global e
   veja se chega, antes e depois do conserto.
2. CONSERTO no ros/perfis/gerar.py, com a conta escrita (limite maior que o ciclo, com folga) e um teste que falhe se alguém
   mudar uma frequência sem mudar o limite. Confira os outros tempos que dependem das frequências que o lite baixou
   (failure_tolerance, bond, transform_tolerance, collision_monitor, scan do loopback a 5 Hz, AMCL). O perfil padrão continua
   sendo o do upstream.
3. HIPÓTESE B: por que a primeira falha acontece no loopback ("Path validation failed" e "patience exceeded")? Rode pelo menos
   dez vezes guardando o registro completo e olhe se o scan do loopback cai no lugar errado enquanto o robô gira (hora do TF
   contra a hora do scan, 180 feixes a 5 Hz), se o RPP vê colisão que não existe ou se é outra coisa. Conserte se for do nosso
   perfil ou do nosso modo de subir; se for defeito do nav2_loopback_sim, contorne e escreva no ADR com o trecho do código.
4. tests/sim-chroot.sh já está na base (é o roteiro que mediu os números acima): confira, melhore e use. Ele tem de servir
   para a rodada noturna da CI e para a forja.
5. ADR 0009: troque a tabela das versões de 22/12/2026 pelos resultados de verdade dos níveis 0, 1 e 2, corrija o achado 3 e
   tire a pendência dos níveis 0 e 2.

NÃO FAÇA: não mexa em `preparar_env` do _simlib.py nem no bench.py (k08), na entrada do tb4 (k41) nem nos arquivos do RViz e do
Gazebo de tema (k16). Aumentar tempo de espera às cegas até passar não é conserto: cada número tem a sua conta.

## Prova

Nível 0 chega em 20 de 20, em duas ou mais máquinas do GitHub ao mesmo tempo; níveis 1 e 2 (`--render software`) chegam 3 de 3
depois da mudança; a limpeza de costmap no meio do caminho não derruba a meta nos níveis 0 e 1; `gerar.py --conferir` passa com o
Lyrical instalado no chroot; `make teste` e `make lint` verdes.
