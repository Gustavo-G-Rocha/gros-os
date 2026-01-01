# ADR 0017 — Drivers ROS sem release para Lyrical: compilados pelo GROS em `.deb`

- **Data:** 23/11/2026, revisto em 22/12/2026 · **Estado:** aceito (WP 12; refina o "pacote com compilação" do ADR 0002)

## Contexto
O plano (8.1) põe no GROS o driver do LiDAR **LD06/LD19** (sensor do RAS 2.0) e o **micro-ROS agent**
(ponte ESP32/Arduino ↔ ROS). Conferido de novo no rosdistro em 23/11/2026: **nenhum dos dois tem release
para Lyrical** — nem para Jazzy, Kilted ou Rolling (achado 6 do STATUS continua valendo). O `micro_ros_msgs`
tem. O micro-ROS mantém um ramo `lyrical` no GitHub; a LDROBOT não mexe no `ldlidar_stl_ros2` desde 05/2023.

## Decisão
1. **Receita própria em `tools/ros-deb/`**: `fontes.ini` diz repositório + **SHA completo** de cada fonte;
   `construir.py` baixa exatamente aquele commit, aplica remendos, gera o `debian/` com
   `bloom-generate rosdebian --ros-distro lyrical` (o mesmo gerador da fazenda de build do ROS) e compila
   com `fakeroot debian/rules binary`. Saída em `dist/ros/`, nomes `ros-lyrical-*` como os oficiais.
   - **Fixação do código (regra "download de terceiro só com sha256 fixado")**: o SHA do commit (SHA-1 de
     40 hex) já amarra o conteúdo, e o git de hoje usa SHA-1 com detecção de colisão. Mas SHA-1 não é
     sha256, então cada fonte tem também `arvore` = **sha256 do conteúdo exportado** daquele commit (caminho,
     tipo e sha256 de cada arquivo, em ordem; `construir.py --arvore` calcula). O build recusa se o commit
     **ou** a árvore não baterem. Não é o sha256 do `git archive`: o tar do git pode mudar de uma versão
     do git para outra sem o código mudar.
   - **Limite**: `rosdep update` e `bloom-generate` leem o rosdistro do `master` (sem fixar). Os nomes
     das dependências no `debian/control` vêm de lá e podem mudar com o tempo (chave renomeada, pacote
     novo). Ou seja, o build só é reproduzível para o mesmo retrato do rosdistro.
2. **Três pacotes**: `ros-lyrical-ldlidar-stl-ros2`, `ros-lyrical-micro-ros-agent` e
   `ros-lyrical-microxrcedds-agent`. O terceiro existe porque o `micro_ros_agent` de fábrica **baixa o
   Micro-XRCE-DDS-Agent pela rede durante o build** (tag git, que pode andar) e este, por sua vez, baixaria
   o spdlog 1.9.2 e o instalaria em `/opt/ros/lyrical` — onde ele sequestraria o `find_package(spdlog)` de
   quem compila ROS no GROS. Como `.deb` próprio (commit v3.0.2 conferido, spdlog 1.15 do Ubuntu, Fast DDS
   do ROS), o build do `micro_ros_agent` não baixa nada (`-DMICROROSAGENT_SUPERBUILD=OFF`).
   O `package.xml` nosso do agente XRCE usa `<depend>spdlog</depend>`, e isso põe o `libspdlog-dev`
   (com o `libfmt-dev`) no `Depends` do pacote de runtime. É de propósito: o `uxr/agent/logger/Logger.hpp`
   instalado inclui `<spdlog/spdlog.h>`, e o `microxrcedds_agentConfig.cmake` procura o `spdlog` e liga em
   `spdlog::spdlog` (conferido no `.deb` em 23/11/2026); sem o `-dev`, até o `find_package` de quem compila
   contra a biblioteca falha. É a convenção de todo `.deb` do ROS (headers no mesmo pacote; o bloom põe
   `build_export_depend` no `Depends`), e separar em `build_depend` + `build_export_depend` daria o mesmo
   `Depends`. A biblioteca de runtime (`libspdlog1.15-fmt10`) já vem pelo `shlibs`.
3. **Compilação sem rede**: só baixar o código, o `rosdep update` e o `bloom` usam rede. O build roda,
   com `--isolar-rede`, num namespace de rede vazio: se algo tentasse baixar, falharia. O `make ros-deb`
   já chama assim (`--instalar-deps --isolar-rede`).
4. **CPU básica**: flags do `dpkg-buildflags` do Ubuntu (sem `-march`). A receita reprova `-march=`
   diferente de `x86-64`, `-mavx*`/`-mfma`/`-mbmi*` no log, **e** confere o `objdump -d` de cada binário
   contra o x86-64-v3 inteiro (regra fixa 10: o note B não tem AVX2): operando `ymm`/`zmm`/`%k`,
   mnemônico VEX `v…` sobre `xmm` (AVX, AVX2 em xmm, FMA, F16C), BMI1/BMI2 (`andn`, `shlx`, `rorx`,
   `pdep`, `pext`…), `lzcnt` e `movbe`. O `tzcnt` fica de fora: o GCC genérico emite `rep bsf`, que o
   objdump mostra como `tzcnt` e que uma CPU sem BMI1 executa como `bsf`. A trava principal continua sendo
   a das flags; a do binário pega o que viesse por outro caminho (assembly à mão, `target` no código).
5. **Remendos mínimos** (cabeçalho DEP-3, em `tools/ros-deb/remendos/`):
   - LDROBOT `0001`: troca o `ament_target_dependencies()` (removido no Lyrical; sem isso nem configura)
     por `target_link_libraries`; `0002`: a porta serial do `ld06/ld19.launch.py` vira argumento, com
     padrão `/dev/ldlidar`; `0003`: o TF estático `base_link → base_laser` dos launch files usava a forma
     posicional que o `tf2_ros` do Lyrical recusa (o nó do TF morria e o `/scan` ficava sem transformada);
     `0004`: sem LiDAR na porta o nó chamava `exit()` com o ROS de pé e, sob `ros2 launch`, caía com falha
     de segmentação (3 de 3 vezes); agora para o driver, desliga o `rclcpp` e sai com 1 (5 de 5 vezes);
     `0005`: o `package.xml` passa a declarar o que os launch files usam (`tf2_ros`, `launch`,
     `launch_ros`, `ament_index_python`). Sem isso, num Ubuntu limpo só com o repositório do ROS, o
     `ros2 launch … ld06.launch.py` morria com "package 'tf2_ros' not found" (o GROS Full escondia,
     porque o `gros-ros` traz o `ros-lyrical-desktop`). O `rviz2` dos `viewer_*.launch.py` fica como
     **Suggests** (campo `sugere` do `fontes.ini`): puxaria a pilha gráfica inteira para um robô sem tela.
     A receita agora reprova launch file que usa pacote não declarado nem sugerido;
   - micro_ros_agent `0001` (22/12/2026): o mesmo defeito, achado por essa conferência: o
     `micro_ros_agent_launch.py` importa `launch` e `launch_ros`, e o `package.xml` não declarava nenhum;
   - Micro-XRCE-DDS-Agent `0001`: com o spdlog 1.15 + fmt 10 do Ubuntu a biblioteca não compila (o fmt 10
     parou de formatar tipos pelo `operator<<`); 7 tipos ganham `formatter` explícito. É o preço de não
     usar o spdlog 1.9.2 baixado pelo superbuild. `0002`: o transporte `pseudoterminal` não recebia nada
     (o `poll()` ficava sem `POLLIN`) — achado pelo teste ponta a ponta; o `serial` de verdade não muda.
6. **udev**: arquivo novo `gros-core/…/61-gros-lidar.rules` cria `/dev/ldlidar` para o adaptador CP2102
   (10c4:ea60) do LD06/LD19. O nome é o mesmo da regra da LDROBOT (a documentação deles continua valendo);
   a permissão fica no `60-gros-serial.rules` (dialout + uaccess), sem o `MODE 0777` da regra de fábrica.
7. **Catálogo**: campo novo `nosso` no `packages/metapacotes.ini` = "`.deb` compilado pelo GROS". Vira
   `Depends` (com `GROS_SEM_FORNECEDOR=1`, `Suggests`, porque depende do ROS). O `[gros-robot-drivers]`
   saiu de `compilar` e passou a depender dos dois pacotes. Os `.deb` chegam à ISO pelo repositório local
   da etapa `gros` (`dist/**/*.deb`). O gancho `iso/ganchos/repos-50-pacotes-do-gros.sh` para a ISO cedo
   se faltar algum: exige o `nosso` da edição e de todas as metas e, se houver algum, **todas** as receitas
   do `fontes.ini` (o `microxrcedds-agent` não está em `nosso`, mas o `micro-ros-agent` depende dele). A
   etapa `gros` relê o mesmo arquivo antes do apt, para o `--refazer gros` não pular a conferência.
   Quando existir o APT assinado do GROS (COMO-CONTINUAR 2.6(h)), é para lá que `dist/ros/` vai.
8. **Mantenedor**: `Maintainer` = o do `distro.conf` (quem compilou e remendou responde pelo `.deb`);
   o original do `package.xml` fica em `Original-Maintainer`. O changelog do pacote registra repositório,
   SHA, remendos (com sha256) e argumentos de CMake; a data é a do commit (para o build ser reproduzível).

## Por que não…
- **sbuild/chroot limpo** (o ADR 0002 previa): fica como evolução. Hoje compila no sistema da forja, que já
  tem o ROS; `dpkg-checkbuilddeps` confere as dependências declaradas, mas uma dependência **não declarada**
  pelo upstream (ex.: o `micro_ros_agent` usa `rosidl_cmake` sem declarar) passaria despercebida.
- **colcon + empacotar a árvore `install/`**: não gera dependências nem `shlibs` direito; o bloom gera.
- **`ldlidar_ros2`** (o driver mais novo da LDROBOT): o plano e o RAS 2.0 citam o `stl`; troca possível depois.
- **Esperar o release oficial**: nenhum dos dois tem sinal de release; o RAS 2.0 precisa já.

## Como foi provado (forja, 23/11 e 22/12/2026)
- `make ros-deb` em 22/12 (os três pacotes, build sem rede): flags conferidas no log e nenhuma instrução
  AVX/FMA/BMI/LZCNT/MOVBE nos binários;
- duas compilações seguidas no mesmo dia dão os três `.deb` com o **mesmo sha256**. O LDROBOT e o
  microxrcedds-agent deram também o mesmo sha256 dos de 23/11 (o rosdistro não mudou nada que os afete;
  isso não é garantia, ver item 1);
- no sistema da forja (23/11): `ros2 pkg list`, `micro_ros_agent --help`, nó do LD06/LD19 sem LiDAR sai
  com 1 e mensagem clara, launch com a porta padrão `/dev/ldlidar` e TF publicando;
- `tools/ros-deb/testar-ponta-a-ponta.sh` (22/12): cliente XRCE-DDS de verdade (a pilha do ESP32) publica e
  assina **através** do agente por UDP, e faz ping pelo transporte serial (par de pty no lugar do cabo) e
  pelo pseudoterminal;
- `tools/ros-deb/testar-instalacao.sh` (22/12): instalação num Ubuntu 26.04 limpo só com o repositório do
  ROS, com os launch files do LD06, do LD19 e do micro-ROS subindo. Este teste **falhava** na primeira
  versão deste ADR (faltava o `tf2_ros`), que o citava como prova; só passou depois do remendo 0005.

## Consequências
- Atualizar uma fonte = trocar o SHA e o `arvore` (`--arvore`), subir `inc`, rodar a receita e a aceitação
  (`tools/ros-deb/LEIA-ME.md`).
- `dist/ros/*.deb` não passa pelo `make lint` (o lintian roda só em `dist/*.deb`, os pacotes `gros-*`):
  pacote gerado pelo bloom tem os avisos de sempre dos `.deb` do ROS (`/opt`, sem manpage…).
- O link `/dev/ldlidar` é ambíguo se houver RPLIDAR ou ESP32 DevKit com CP2102 ligados junto
  (contorno documentado no arquivo da regra). A regra está no `gros-core`, mas só dá o nome onde o driver está
  instalado (`TEST` na pasta dele): decisão nº 25 de `docs/DECISOES.md`, de 22/12/2026. Num PC com o
  `gros-robot-drivers`, um ESP32 com CP2102 continua ganhando o nome; o remendo 0004 impede a queda do driver nesse caso.
- Os drivers entram também na Lite: decisão nº 26 de `docs/DECISOES.md`. A montagem da ISO já leva `dist/ros/` nas duas edições.
  No catálogo eles entram como opcionais (Recommends), porque `dist/ros/` não vai para o APT público (ADR 0018) e o
  `apt install gros-lite` tem de funcionar sem eles.
- O rosdistro não é fixado (item 1): ao atualizar o GROS meses depois, o mesmo `fontes.ini` pode gerar um
  `debian/control` com nomes de dependência diferentes. Fixar o rosdistro num commit (`ROSDISTRO_INDEX_URL`
  e as listas do rosdep) é a evolução, se isso um dia morder.
- Nada disto foi testado com um LD06/LD19 de verdade nem com placa micro-ROS: só "sobe, responde e reclama
  direito de porta ausente" (PIR, plano 9.7: hardware real só no fim).
