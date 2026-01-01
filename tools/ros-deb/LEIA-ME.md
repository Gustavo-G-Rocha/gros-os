# tools/ros-deb — pacotes ROS que o GROS compila

Alguns pacotes do plano (seção 8.1) **não têm release para o ROS 2 Lyrical** no rosdistro, então não
existe `ros-lyrical-…` no `packages.ros.org`. Esta receita compila cada um, de um commit fixado, num
`.deb` com o mesmo formato e nome dos oficiais. Decisão e motivos: [ADR 0017](../../docs/adr/0017-drivers-ros-compilados.md).

| Pacote gerado | Fonte (commit fixado em `fontes.ini`) | Para quê |
|---|---|---|
| `ros-lyrical-ldlidar-stl-ros2` | LDROBOT `ldlidar_stl_ros2` (master) + 5 remendos | LiDAR LD06/LD19 do RAS 2.0 |
| `ros-lyrical-micro-ros-agent` | micro-ROS `micro-ROS-Agent` (ramo `lyrical`) + 1 remendo | ponte ESP32/Pico/STM32 ↔ ROS 2 |
| `ros-lyrical-microxrcedds-agent` | eProsima `Micro-XRCE-DDS-Agent` v3.0.2 + 2 remendos (fmt 10, pseudoterminal) | biblioteca de que o de cima precisa |
| `ros-lyrical-plotjuggler-ros` | PlotJuggler `plotjuggler-ros-plugins` (main) + 1 remendo | o PlotJuggler ver tópicos e abrir rosbag2, `.db3` avulso inclusive ([ADR 0049](../../docs/adr/0049-ros-complementos.md)) |

O `ldlidar-stl-ros2` traz os launch files `ld06`/`ld19`/`stl27l.launch.py` (driver + TF estático) e os
`viewer_*.launch.py` (o mesmo + RViz). O **rviz2 é opcional**: fica em `Suggests`, não em `Depends`, para não
puxar a pilha gráfica num robô sem tela. Sem ele, os `viewer_*` param com "package 'rviz2' not found"; o
GROS Full já traz o rviz2 pelo `ros-lyrical-desktop`, e fora dele é `sudo apt install ros-lyrical-rviz2`.

## Como rodar (na forja, com o ROS instalado)

```bash
make ros-deb                                        # = construir.py --instalar-deps --isolar-rede (todos)
tools/ros-deb/construir.py ldlidar_stl_ros2 --isolar-rede          # só um
tools/ros-deb/construir.py --instalar-deps --isolar-rede --instalar   # e instala no sistema (aceitação 1)
tools/ros-deb/construir.py ldlidar_stl_ros2 --arvore               # sha256 da árvore, para o fontes.ini
```

Precisa de: `/opt/ros/lyrical` (ros-base basta), `ros-dev-tools` (traz bloom e rosdep), `fakeroot`,
`debhelper`, `dpkg-dev`, `git`, `patch`, `binutils`. Na forja, compilação é tarefa pesada: envolva com
`flock /srv/gros-lab/pesado.lock` (o mesmo lock da ISO e dos chroots; a forja tem 4 GB e nenhum swap).
O temporário do build fica em `build/ros-deb/tmp` (o `/tmp` da forja é tmpfs com cota).

O que sai: `dist/ros/*.deb` e `dist/ros/MANIFESTO.txt` (sha256 de cada `.deb` + repositório@commit).
Logs completos em `build/ros-deb/logs/<pacote>.log`. A ISO pega tudo que estiver em `dist/**/*.deb`
(repositório local da etapa `gros`); o gancho `iso/ganchos/repos-50-pacotes-do-gros.sh` para a ISO
cedo, com mensagem clara, se faltar algum (todas as receitas daqui, quando a edição pede alguma; a etapa
`gros` confere de novo, para o `--refazer gros`).

### Sem ROS no sistema, ou numa máquina do GitHub

```bash
sudo make ros-deb-limpo                                  # tudo, num Ubuntu 26.04 limpo (chroot descartável)
sudo tools/ros-deb/construir-limpo.sh ldlidar_stl_ros2   # só um
sudo make fumaca-ros-deb                                 # instala e confere; o que faltar em dist/ros ela compila assim
```

As máquinas do GitHub usam a variante `amd64v3` do Ubuntu: o gcc de lá gera x86-64-v3 sem flag nenhuma no log, e as
bibliotecas também são v3. O `construir.py` recusa logo no começo numa máquina assim; dentro do chroot é tudo x86-64 básico.
Os logs voltam para `build/ros-deb/logs/`. Na forja, os `.deb` também vão para `/srv/gros-lab/artefatos/ros`.

## O que precisa de rede (e o que não)

| Etapa | Rede | Para onde |
|---|---|---|
| baixar o código | sim | `github.com` (4 repositórios, `git fetch` do commit exato) |
| `rosdep update` (isolado em `build/ros-deb/rosdep/`) | sim | `raw.githubusercontent.com` (rosdistro, do `master`) |
| `bloom-generate` | sim | índice do rosdistro (`raw.githubusercontent.com`, do `master`) |
| `--instalar-deps` | sim | `archive.ubuntu.com` e `packages.ros.org` (via apt) |
| **compilar** (`fakeroot debian/rules binary`) | **não** | — `--isolar-rede` roda num namespace sem rede e prova isso |

O `micro_ros_agent` de fábrica baixa o Micro-XRCE-DDS-Agent (e este baixaria o spdlog 1.9.2) **durante o
build**, por tag git. Aqui isso foi trocado por um `.deb` próprio do agente XRCE, compilado de um SHA
conferido, e o superbuild do `micro_ros_agent` fica desligado (`-DMICROROSAGENT_SUPERBUILD=OFF`).

O rosdistro não é fixado: os nomes das dependências que o bloom põe no `debian/control` vêm do `master`
dele no dia. Por isso "reproduzível" aqui quer dizer **mesmo código e mesmo retrato do rosdistro** (na
prática, duas compilações no mesmo dia dão o mesmo sha256; ver ADR 0017).

## O que a receita confere sozinha (e para se der errado)

1. o commit baixado é exatamente o SHA do `fontes.ini` (a tag/ramo `ref` só gera aviso se tiver andado)
   **e** o sha256 do conteúdo exportado bate com o `arvore` do `fontes.ini` (é o "sha256 fixado" da regra
   de download de terceiro; `--arvore` calcula ao trocar de commit);
2. os remendos aplicam sem conflito;
3. todo pacote que os launch files usam (`package='…'`, `get_package_share_directory`, `import launch_ros`…)
   está declarado no `package.xml`, ou listado em `sugere` (vira Suggests) no `fontes.ini`;
4. as dependências de build existem (`dpkg-checkbuilddeps`);
5. **CPU**: nenhuma linha de compilação do log tem `-march=` diferente de `x86-64`, `-mtune=native`,
   `-mavx*`, `-mfma`, `-mbmi*`… (o note B não tem AVX2), e há pelo menos uma linha para conferir;
6. **CPU de novo, no binário**: o `objdump -d` de todo ELF do `.deb` não pode ter nada do x86-64-v3:
   operando `ymm`/`zmm`/`%k` (AVX, AVX-512), mnemônico VEX `v…` sobre `xmm` (AVX, AVX2, FMA, F16C),
   BMI1/BMI2 (`andn`, `bextr`, `blsr`, `bzhi`, `mulx`, `pdep`, `pext`, `rorx`, `sarx`, `shlx`, `shrx`…),
   `lzcnt` ou `movbe`. O `tzcnt` não reprova: o GCC genérico emite `rep bsf`, que o objdump mostra como
   `tzcnt` e que CPU sem BMI1 executa como `bsf`. A trava principal continua sendo a do item 5.

As flags efetivas são as padrão do `dpkg-buildflags` do Ubuntu 26.04 (`-O2 -flto=auto -fcf-protection
-fstack-protector-strong …`) e aparecem no fim de cada pacote ("flags conferidas em N compilações").

## Atualizar uma fonte

1. Troque `commit` (SHA completo) e `ref` no `fontes.ini`, rode `construir.py <pacote> --arvore` e copie
   o `arvore`; **suba `inc`** se a versão do `package.xml` não mudou (senão o apt não vê a atualização).
2. Remendo novo: arquivo em `remendos/<pacote>/NNNN-assunto.patch` com cabeçalho DEP-3
   (`Description:` … `---`), listado em `remendos =` na ordem.
3. `tools/ros-deb/construir.py --instalar-deps --isolar-rede --instalar` e a aceitação abaixo.
4. `make teste` (confere o `fontes.ini`, os remendos e o campo `nosso` do `metapacotes.ini`).

Se um dia sair release oficial para Lyrical, o pacote sai daqui e passa para `fornecedor` no
`packages/metapacotes.ini` (a versão oficial, com sufixo `.<data>`, já é maior que a nossa).

## Aceitação

Três camadas, da mais rápida à mais completa:

```bash
# 1. no sistema da forja (que tem o ROS), depois de construir.py --instalar
source /opt/ros/lyrical/setup.bash
ros2 pkg list | grep -E 'ldlidar_stl_ros2|micro_ros_agent'
ros2 run micro_ros_agent micro_ros_agent --help                       # imprime o uso (sai com 1: é o de fábrica)
ros2 run ldlidar_stl_ros2 ldlidar_stl_ros2_node --ros-args -p product_name:=LDLiDAR_LD06 \
    -p port_name:=/dev/ldlidar -p port_baudrate:=230400                # sem LiDAR: erro claro, código 1
ros2 launch ldlidar_stl_ros2 ld06.launch.py                            # idem, pela porta padrão /dev/ldlidar

# 2. Ubuntu 26.04 LIMPO + só o repositório do ROS: as dependências declaradas bastam? (root, rede)
#    (o sistema da forja tem o ROS desktop inteiro e esconderia uma dependência esquecida)
sudo flock /srv/gros-lab/pesado.lock make fumaca-ros-deb             # = tools/ros-deb/testar-instalacao.sh

# 3. micro-ROS de ponta a ponta, sem placa: cliente XRCE-DDS de verdade por UDP, serial e pseudo-terminal
make ponta-a-ponta-ros-deb                                           # = tools/ros-deb/testar-ponta-a-ponta.sh
```

O que foi rodado na forja (23/11 e 22/12/2026) e deu certo está no ADR 0017, "Como foi provado", com o que
ficou de fora. A camada 2 só passou depois do remendo 0005: antes dele, os dois `ros2 launch` morriam
sem o `tf2_ros`.

O que NÃO dá para provar aqui: LD06/LD19 publicando `/scan` de verdade e um ESP32 com micro-ROS
conversando pelo cabo — isso é hardware real, depois do Portão de Instalação Real (plano 9.7).

## Regra udev

`packages/gros-core/raiz/usr/lib/udev/rules.d/61-gros-lidar.rules` cria `/dev/ldlidar` para o adaptador
CP2102 (10c4:ea60) do LD06/LD19 — o mesmo nome do `scripts/ldlidar.rules` da LDROBOT e a porta padrão
dos launch files remendados. Limite: RPLIDAR A1/A2 e vários ESP32 DevKit usam o mesmo chip; com mais de
um ligado, o link vai para o último. Como fixar pela porta USB física está no próprio arquivo.

A regra está no `gros-core`, mas só cria o nome onde o driver está instalado (decisão 25 de `docs/DECISOES.md`): quem não tem
o `gros-robot-drivers` não vê um ESP32 virar LiDAR. Com o driver instalado, qualquer CP2102 ganha o nome.
