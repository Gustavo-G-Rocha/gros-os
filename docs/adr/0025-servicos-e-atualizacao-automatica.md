# ADR 0025 — Instalado não é rodando: tabela de serviços e atualização automática ociosa

- **Data:** 22/12/2026 · **Estado:** proposto. Testado com comandos falsos (pytest) e com os pacotes de verdade num chroot
  (`sudo make fumaca-servicos`). **Falta a VM**: serviço parado no boot, timer disparando, Modo ROS pulando a atualização.
- Plano mestre 1.3, 3.4, 7.1, 7.7; critério 8 do Portão de Instalação Real.
- **Ganho não medido** (regra 3): RAM ociosa e tempo de boot antes e depois saem da VM (k08). Até lá, ninguém cita ganho.

## Contexto
O postinst dos metapacotes desligava uma lista curta, às vezes antes de o pacote do serviço ser configurado (Recommends não
tem ordem), e ninguém conferia. Lendo os `.deb` do 26.04 apareceu o que subia sem ninguém pedir na Full: `epmd` (4369) e
`saned` (6566) escutando em todas as interfaces, `iperf3`, `lttng-sessiond` (vem com o ROS, também na Lite) e, a cada login,
um servidor do Jupyter, um Mosquitto e o FluidSynth com os instrumentos carregados.

## Decisões

### 1. Uma tabela, quatro usos
`/usr/share/gros/servicos.tsv` (gros-core) diz o estado de cada unidade: `desligada`, `soquete` ou `ligada`.

| Quem aplica | Quando |
|---|---|
| **preset do systemd**, gerado da tabela por `packages/gros-core/montar.d/20-servicos.sh` | na primeira instalação de qualquer pacote: o `deb-systemd-helper` do Ubuntu roda `systemctl preset`, e o serviço nem chega a ser ligado |
| postinst dos metapacotes (`desligar`, `por_soquete` no `metapacotes.ini`) | pacote que foi configurado antes de o gros-core estar no disco |
| gancho `iso/ganchos/vivo-20-servicos.sh` | fim da montagem da ISO: reaplica, confere e **para** se algo sobrar ligado |
| `gros svc aplicar` | quando o dono quiser voltar ao padrão |

Nenhum deles age em atualização de pacote: o que o dono ligou com `systemctl enable` continua ligado, e o `gros svc
conferir` só relata. O preset vale também para o que o dono instala por conta própria: `apt install postgresql` num GROS
deixa o banco parado até `gros svc start postgres`.

### 2. Por soquete
`systemctl disable cups.service` leva junto o que está no `Also=` (`cups.socket`, `cups.path`); com o `pcscd` era assim que
o leitor NFC nunca subia. Por isso o soquete é religado **depois** de todos os `disable`. Ficam assim CUPS, `pcscd` e
libvirt (o `libvirtd` sai sozinho depois de 2 min sem uso). O `cups-browsed` fica desligado: ele exige o `cups.service` e
puxa o `avahi`, e desfaria os dois.

### 3. Bluetooth fica ligado
A unidade tem `ConditionPathIsDirectory=/sys/class/bluetooth` e só é chamada pelo `bluetooth.target`, que o udev aciona
quando existe adaptador. Sem adaptador não há processo; com adaptador, teclado e mouse precisam dele antes do login.
"Ativar ao abrir o applet" (plano 7.1) só vale o trabalho se aparecer na medida, que pede uma máquina com adaptador.

### 4. O que a atualização automática instala
`52gros-seguranca` refaz a lista de origens com `#clear` (lista no apt.conf só soma). Além das origens `-security`, fica o
arquivo do lançamento (`resolute`, sem sufixo): ele está congelado e não traz atualização, mas é de onde vem a dependência
nova que uma correção pedir. Sem ele, o `unattended-upgrade` retém o pacote ("not in an allowed origin").
Fornecedores (ROS, Mozilla, Anthropic) continuam na atualização semanal e no `apt upgrade`.

### 5. Quando ela roda
O `ExecCondition` do `apt-daily.service` e do `apt-daily-upgrade.service` é `/usr/lib/gros/atualizacao-ociosa`, que recusa em
Modo ROS, na sessão ao vivo, nos 10 min depois do boot, com a rotina de domingo rodando ou com carga (média de 5 min) acima
de um quarto das threads. A tomada já é `ConditionACPower=` do pacote. Recusada, o systemd registra "pulada" sem falha
e o timer tenta de novo em meia hora; o carimbo do apt mantém uma vez por dia. Limite conhecido: máquina que nunca fica
ociosa fora do Modo ROS só recebe correção na rotina de domingo ou à mão. Ligar o Modo ROS no meio não interrompe o dpkg.

**Rotina de domingo (02:40).** Ela tira o "antes", atualiza e pode voltar tudo; uma correção instalada no meio sumiria no
rollback. Com ela rodando, a automática é recusada; com a automática rodando, ela espera (`Before=`).

**Snapshots.** `MinimalSteps "false"` põe a atualização numa chamada só do dpkg, mas tirar kernel velho e sobras são outras.
O `snapper-apt` ganhou a rodada (`rodada-inicio`, `rodada-fim`): as chamadas do `unattended-upgrade` dividem um par, e quem
usa o apt no meio tem o seu. Rodada que chamou o dpkg não se repete no mesmo dia, mesmo que tenha falhado.

O `unattended-upgrades.service` continua ligado: é um processo parado que segura o desligamento enquanto o dpkg trabalha.

## Como se prova
`python3 -m pytest -q tests/test_servicos.py tests/test_par_do_apt.py`, `sudo make fumaca-servicos` e, em VM,
`gros svc conferir`. Serviço novo num metapacote: uma linha na tabela e o nome no `desligar` ou no `por_soquete`; o teste
falha se faltar um dos dois. A montagem da ISO deixa em `unidades-ligadas.txt` tudo o que sobe sozinho naquela edição.
