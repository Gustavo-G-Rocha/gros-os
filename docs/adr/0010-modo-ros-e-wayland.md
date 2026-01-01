# ADR 0010 — Modo ROS, wrappers XWayland e sessão "GROS Sim"

- **Data:** 22/11/2026 · **Estado:** proposto (plano 3.3, 4.3, 6.6, 7.2–7.4). Testado com comandos falsos
  (pytest), contra um KWin 6.6 de verdade sem tela (`kwin_wayland --virtual` num chroot do 26.04:
  `tests/kde-chroot.sh` + `tests/kde-kwin-teste.sh`) e o RViz real pelo wrapper num X virtual
  (`tests/ros-gui-xvfb.sh`). **Falta a VM com Plasma** para atalho, polkit e sessão escolhida no SDDM.
  Revisto em 22/12/2026 (trava, rotinas, sobras, ambiente, sessão GROS Sim).
- **Ganho não medido.** O Modo ROS é uma otimização e ainda não tem número (regra fixa 3; meta do plano 7.7:
  RAM ociosa ≥ 45% abaixo do Kubuntu padrão). Até existir a medição da seção 6, ninguém deve citar ganho.

- **Atualização de 22/12/2026:** ficam como estão aqui as decisões nº 23 (XWayland em todo terminal do
  ROS) e nº 24 (`gros mode dev`) de `docs/DECISOES.md`, delegadas ao Claude.

## 1. `gros mode ros|dev|normal` — "desfaz exatamente o que fez"
`tools/gros/cli/mode.py`. Cada ação feita é anotada **na hora** em `~/.local/state/gros/modo.json`, com o
valor de antes; o `normal` lê essa nota e desfaz na ordem inversa. Se uma parte não volta (polkit negou
religar um banco), ela continua anotada e o próximo `gros mode normal` tenta de novo.

| Ação | O que faz | Desfaz | Precisa de |
|---|---|---|---|
| `rotinas` | marca o modo; interrompe as rotinas de usuário em andamento; das de sistema só avisa | rotina interrompida **não** é religada (volta no timer) | systemd de usuário (o aviso, não) |
| `indexador` | para `kde-baloo.service` (e tracker/localsearch); `balooctl6 suspend` se o Baloo roda fora de unidade | religa/`resume` | systemd de usuário |
| `kdeconnect` | para a unidade de autostart; `pkill kdeconnectd` se rodar por ativação do D-Bus | religa (unidade ou ativação do D-Bus) | sessão gráfica |
| `sincronizacao` | para Syncthing, OneDrive, Nextcloud, Dropbox, Insync, MEGA (curingas no `ros.conf`) | religa | systemd de usuário |
| `servicos` | para PostgreSQL, MySQL/MariaDB, Docker, containerd, Mosquitto, Node-RED **só se ociosos** (sem conexão TCP/unix aberta; Docker sem contêiner) e o `.socket` junto; o Node-RED é serviço do usuário (`servicos_usuario`) | religa os mesmos | polkit (senha) ou root; o do usuário, não |
| `efeitos` | descarrega pelo D-Bus os efeitos pesados que estiverem carregados (`blur`, `slide`, `fade`…) | carrega os mesmos | sessão gráfica (KWin) |
| `animacoes` | `kdeglobals [KDE] AnimationDurationFactor=0` (kwriteconfig6 `--notify`) + `org.kde.KWin.reconfigure` | volta o valor do **arquivo do usuário**; se não havia, tira só a linha (ver nota) | sessão gráfica |
| `energia` | `powerprofilesctl set performance` (sem a CLI: o mesmo serviço pelo D-Bus, p.ex. tuned-ppd) | volta o perfil de antes | sessão ativa (polkit) |
| `ambiente` | `systemctl --user set-environment` com as variáveis do perfil ROS + `GROS_MODO=ros` (alcance: ver abaixo) | tira/repõe | systemd de usuário |

Nota (achado no teste com o KWin): `kwriteconfig6 --delete` grava `AnimationDurationFactor[$d]`, que
**esconde** o padrão do sistema — o `/etc/xdg/kdeglobals` do `gros-theme` traz `0.5` (de `animacao_ms`).
Por isso o desfazer tira a linha do arquivo do usuário e manda o mesmo sinal D-Bus do `--notify`
(`org.kde.kconfig.notify.ConfigChanged`), e o valor efetivo volta a ser o 0.5 do tema.

Regras:
- **Mudança do usuário no meio é respeitada**: se ele trocou o perfil de energia ou a velocidade das
  animações enquanto o modo estava ligado, o `normal` deixa o que ele escolheu.
- **O Modo ROS vale até a sessão acabar.** Efeitos, serviços e variáveis somem sozinhos num reinício;
  animação e perfil de energia ficam gravados. Por isso a nota guarda o `boot_id`: depois de um reinício
  só se desfaz o que persiste. Um autostart do Plasma (`gros mode normal --quieto`) limpa no login.
- **Degrada sem tela**: sem sessão gráfica, `kdeconnect`, `efeitos` e `animacoes` são pulados com aviso;
  sem systemd de usuário (SSH, chroot) e como root, todas as de usuário. Nada aborta o resto.
- **Nada pede senha por conta própria**: parar serviço do sistema sem ser root passa pelo polkit
  (janela no Plasma, pergunta no terminal). Sem senha, vira aviso e não é anotado.
- **Uma troca por vez**: `ros`, `dev`, `normal` e `alternar` seguram um `flock` em
  `~/.local/state/gros/modo.lock` enquanto leem e gravam a nota e as marcas. Sem isso, um 2º `Meta+R` com a
  janela de senha do polkit aberta desfazia tudo por baixo do 1º: serviços parados e as marcas dizendo
  `normal`, ou seja, rotinas rodando em Modo ROS. Quem chega depois: `ros|dev|normal` esperam (até 300 s; o
  `systemctl` preso na senha desiste em 180 s) e o `alternar` é ignorado com aviso, porque esperar e aí
  alternar desfaria o que a pessoa acabou de pedir.
- **Desfazer pela metade não conta como ligado**: o modo já está normal e só falta religar algo. O `Meta+R`
  seguinte liga; a sobra fica anotada embaixo do modo novo e o próximo `normal` desfaz as duas, de cima para
  baixo (antes ele repetia o `normal` e avisava "desligado"). Se a troca não acontecer, a notificação diz.
- `dev` = só `indexador sincronizacao energia` (o que disputa disco/CPU com compilação). O plano cita `dev`
  sem definir: é a decisão nº 24 de `docs/DECISOES.md`.
- `--abrir` abre o layout do item 5 da seção 7.4 (Konsole no perfil ROS com dois painéis + RViz com a tela leve do Nav2; ADR 0049). Opcional.
- Ações e listas são configuráveis em `/etc/gros/ros.conf` (`[modo ros]`, `[modo dev]`, `[modo]`), com
  `~/.config/gros/ros.conf` por cima. Os padrões embutidos no código e o arquivo são conferidos em teste.

### Rotinas em andamento
As rotinas do agente (ADR 0012) são `Type=oneshot`: enquanto trabalham, o systemd as mostra como `activating`,
não `active`. A primeira versão procurava só `active` e nunca interrompia nada; o comando falso do teste
escondia isso. Agora procura os dois estados (provado no systemd de verdade, `tests/modo-systemd-usuario.sh`).
- As de **usuário** (`[modo] rotinas`: higiene-ros, tendencia-bench) são interrompidas, seguidas de
  `reset-failed`: oneshot parada fica como falha no systemd, e não foi falha.
- As de **sistema** (`[modo] rotinas_sistema`: atualizacao-semanal, saude-diaria) vão até o fim, com aviso:
  parar um `apt` no meio seria pior que esperar.
- O **mensageiro** não é rotina e fica: só entrega avisos, já confere o Modo ROS antes de chamar a IA, e
  interrompido no meio repetiria o aviso ou a chamada de IA. Custo aceito: se a IA já estava rodando, ela termina.
- As listas são explícitas. Um teste as compara com as units do `gros-agent` que passam por
  `rotinas/condicoes`: rotina nova que não entrar no `ros.conf` quebra a suíte.

### Até onde vão as variáveis do ROS (`ambiente`)
Chegam ao que o systemd de usuário inicia: serviços e ativação por D-Bus. **Não chegam ao app aberto pelo
menu**: o `startplasma` 6.6.7 define `KDE_APPLICATIONS_AS_SCOPE=1`, então o app nasce do plasmashell (que só o
põe num *scope*) e herda o ambiente dele, gravado no login. A mensagem do `gros mode ros` passou a dizer
isso. O que precisa do ambiente ROS já o carrega sozinho: o perfil GROS ROS do Konsole e os wrappers.

### Marca para as rotinas
`gros mode is-not ros` (código 0 = pode rodar) é o contrato das rotinas (`ExecCondition=` → `rotinas/condicoes`).
Por baixo há duas marcas: `$XDG_RUNTIME_DIR/gros/modo` (sempre gravada; é a que as rotinas de usuário
enxergam) e `/run/gros/modo`, criada no boot pelo `systemd-tmpfiles` (`gros-core`) com dono
`root:sudo 0664`. O **diretório** `/run/gros` continua só do root (lá ficam as fichas do agente).
Como root, `is-not` também lê `/run/user/*/gros/modo`. O `normal` de um usuário não apaga a marca de
Modo ROS gravada por outro.

## 2. Wayland × RViz/Gazebo/rqt (plano 3.3)
`/usr/lib/gros/ros/bin/{rviz2,gz,rqt}` → `/usr/lib/gros/ros/abrir-gui`: acha o programa de verdade no
`PATH` (pulando qualquer wrapper do GROS), e numa sessão Wayland exporta `QT_QPA_PLATFORM=xcb`
(XWayland). Sem XWayland (`DISPLAY` vazio) avisa e abre nativo. Aberto pelo menu (sem ambiente ROS),
carrega `gros ros on` antes. Configurável: `GROS_QT_QPA_PLATFORM` > `~/.config/gros/ros.conf` >
`/etc/gros/ros.conf` (`[qt] plataforma = xcb|wayland|vazio`).

Evidência (22/11/2026, forja): sem o ambiente ROS carregado e fingindo sessão Wayland num Xvfb, o wrapper
achou `/opt/ros/lyrical/bin/rviz2`, carregou o ambiente (`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`),
exportou `QT_QPA_PLATFORM=xcb` e o RViz desenhou a grade com OpenGL 4.5 (llvmpipe) —
`docs/evidencias/rviz-pelo-wrapper-xvfb.png`. O `rqt` pelo wrapper listou os plugins. Numa sessão KWin
de verdade (`--virtual`, chroot) o wrapper escolheu `xcb` com `DISPLAY=:0` do XWayland.

`.desktop` próprios (`gros-rviz2`, `gros-gazebo`, `gros-rqt`) com `TryExec` em `/opt/ros/lyrical/…`: a
entrada só aparece no menu com o ROS instalado. O caminho segue o `ros` do `distro.conf` (conferido em teste).

**Desvio do plano (decisão nº 23 de `docs/DECISOES.md`):** o plano 7.3 diz "`QT_QPA_PLATFORM` só nos wrappers".
Só que `ros2 launch` (o jeito normal de subir o Nav2 com RViz) executa
`/opt/ros/<distro>/lib/rviz2/rviz2` direto, sem passar por wrapper nenhum. Por isso o padrão é
`[qt] alcance = terminal`: o terminal ROS (`gros ros on`) também exporta `QT_QPA_PLATFORM=xcb`, só
numa sessão Wayland e só se o usuário não tiver definido outro. `alcance = wrappers` volta ao texto do plano.

Conferido na fonte (plasma-workspace 6.6.7): o `startplasma-wayland` **não** exporta `QT_QPA_PLATFORM`. Só o
`ksmserver`, o `xembedsniproxy` e o `gmenudbusmenuproxy` mexem nela, cada um para si. Então a variável chega
vazia ao Konsole e o desvio vale, a menos que alguém a defina em `/etc/environment` ou num
`plasma-workspace/env/`; aí vence a escolha da pessoa. Falta só ver o RViz do `ros2 launch` abrir na VM.

O `gros sim` (com `--gui` ou no nível 3) é lançador do GROS, como os wrappers: põe ele mesmo o
`QT_QPA_PLATFORM` no ambiente do `ros2 launch` e do `gz sim`, com a precedência do `abrir-gui`
(`GROS_QT_QPA_PLATFORM` > `ros.conf [qt] plataforma` > `xcb`; só com `WAYLAND_DISPLAY`; `xcb` sem
`DISPLAY` avisa e abre nativo), em qualquer terminal e com qualquer `alcance`. O `gros bench` e o nível 2
sem `--gui` não abrem janela e não mudam.

`gros ros on` também põe os wrappers à frente do `PATH` (uma vez só), e o `bashrc-ros` define funções
`rviz2`/`gz`/`rqt`, porque `source install/setup.bash` de um workspace põe `/opt/ros/<distro>/bin` de novo
na frente.

## 3. `gros ros`
- Padrões em `/etc/gros/ros.conf [ambiente]` (descoberta `local`, domínio `0`, RMW vazio = padrão do ROS);
  `gros ros net|domain` gravam só a escolha do usuário em `~/.config/gros/ros.env`, que vence.
- Achado: o `ros_environment` do Lyrical define `ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET` quando a
  variável está vazia. O GROS exporta `LOCALHOST` **depois** do `setup.bash`, então o padrão do plano vale.
- Valores do `ros.env` saem com aspas de shell (um `ros.env` editado à mão não vira comando no `eval`).
- `domain` aceita 0–232 e avisa acima de 101 (portas efêmeras do Linux, documentação do ROS 2).
- RMW configurado mas não instalado: avisa e fica o padrão. `CCACHE_DIR`, `ROS_LOG_DIR` e
  `MAKEFLAGS=-j<N>` (N = RAM livre / 2 GB, no máximo o nº de CPUs) só se o usuário não tiver definido.
- `avahi` não é ligado pelo `net lan`: DDS descobre por multicast próprio e não precisa dele.

## 4. Sessão "GROS Sim" (plano 7.2)
`/usr/share/wayland-sessions/gros-sim.desktop` → `/usr/lib/gros/sessao-sim/iniciar` →
`kwin_wayland --xwayland --exit-with-session=…/conteudo`. O `conteudo` sobe o agente de senha do polkit,
**espera ele se registrar** (até 15 s, ver abaixo), liga o Modo ROS, abre o RViz (wrapper) e o Konsole no perfil ROS; **fechar o Konsole encerra a sessão**
e desfaz o Modo ROS. Sem `plasmashell`, sem painel, sem KRunner, sem notificações.
Testado com `kwin_wayland --virtual` num chroot: KWin + Konsole de pé, marca `ros` no meio da sessão,
Konsole fechado → sessão acabou e a marca voltou a `normal`. Sem tela de verdade, sem SDDM.

**Espera do agente de senha.** O agente subia em segundo plano e o `gros mode ros` vinha logo atrás: com um banco
ativo, o `stop` podia chegar antes do registro no polkit, falhar com "Interactive authentication required" e
deixar o serviço rodando. O polkit não tem consulta de "há agente?". O sinal usado vem da fonte do
polkit-kde-agent-1 6.6.4: o `main()` pega o nome no D-Bus, cria o objeto `/org/kde/Polkit1AuthAgent`, registra o
agente e só então entra no laço de eventos. Por isso ter o nome não basta, mas uma resposta do objeto
(`Introspect`) quer dizer que o registro já passou. Agente que cai ou não responde não segura a sessão.
Provado em 22/12/2026 na forja, com o agente do KDE, o polkitd e o systemd de verdade (agente em `offscreen`, sem
KWin) e um `gros` que só tenta parar um serviço: o `conteudo` antigo recebeu "requires interactive
authentication" na hora; o novo chegou à autenticação e ficou esperando a senha. O agente levou 4,8 s para
responder com a máquina carregada. **Falta na VM:** a janela de senha aparecer dentro da GROS Sim.

**Sessão padrão do SDDM = Plasma (Wayland)** (achado da junção). O SDDM 0.21 do 26.04 lê as sessões em
ordem alfabética e, sem `[Last] Session` no `/var/lib/sddm/state.conf`, pré-escolhe a primeira: seria a
GROS Sim (`gros-sim.desktop` < `plasma.desktop`), e o primeiro login do sistema instalado cairia nela (sem
painel, sem o assistente de primeiro boot) e o SDDM gravaria essa escolha. O SDDM do 26.04 **não tem**
opção `DefaultSession` (conferido nas strings do binário 0.21.0+git20250502 e no `man sddm.conf`). Por isso
o `postinst` do `gros-desktop` semeia `[Last] Session=/usr/share/wayland-sessions/plasma.desktop` (caminho
absoluto: o SDDM compara o arquivo inteiro) **só quando ainda não há estado**; quem já escolheu outra
sessão não é desfeito. O arquivo não é do pacote (o SDDM o reescreve a cada login). Vai no squashfs e o
Calamares o copia para o sistema instalado. Sem `/dev/dri` (`nomodeset`) só aparecem sessões X11 e a
primeira é a Plasma (X11). O `gros-desktop` passa a depender de `plasma-session-wayland` (o
`plasma-workspace` só a recomenda). Testes: `tests/test_sessao_plasma.py` (roda o postinst numa raiz falsa
e reproduz a escolha do SDDM) e `tests/identidade-chroot.sh` (greeter de verdade com as duas sessões).

## 5. Atalho `Meta+R` (plano 6.6)
`gros-modo-ros.desktop` com `X-KDE-Shortcuts=Meta+R`, ligado em `/usr/share/kglobalaccel/` (mesmo jeito
do Spectacle e do Konsole no Plasma 6.6) e roda `gros mode alternar --notificar`.
**Conflito achado:** o Spectacle 6.6 usa `Meta+Shift+R,Meta+R` para "gravar região". Quem fica com o
`Meta+R` na primeira sessão é quem o kglobalacceld acha primeiro em `/usr/share/kglobalaccel/` (ordem do
`readdir`: no ext4 é a do hash), e o resultado fica gravado no `~/.config` do usuário.

**Correção da junção:** o kglobalacceld 6.6.5 abre o `kglobalshortcutsrc` com `KConfig::SimpleConfig`
(conferido na fonte): só o arquivo do usuário vale, e o `/etc/xdg/kglobalshortcutsrc` que o WP05 pôs era
ignorado. O arquivo foi para `/etc/skel/.config/kglobalshortcutsrc`: todo usuário novo (o do Calamares e
o da sessão ao vivo) já nasce com `[services][org.kde.spectacle.desktop] RecordRegion=Meta+Shift+R`. Como
o kglobalacceld carrega primeiro os componentes que têm grupo no arquivo do usuário e só depois varre a
pasta, o Spectacle sobe sem o `Meta+R` e a ordem do `readdir` deixa de importar. O lintian chama isso de
erro (`package-contains-file-in-etc-skel`): aceito de propósito em `tests/lintian-ignorar.txt`.
Limites conhecidos: usuário que já existia antes de instalar o `gros-desktop` não recebe o skel (não há
esse caso antes do Portão). Um ajuste no autostart chegaria tarde: o kglobalacceld roda dentro do
`kwin_wayland` e lê a configuração ao subir, antes do autostart. Um `kconf_update` só serviria se rodasse
antes do `kwin_wayland` (não conferido); fica como saída se um dia houver usuário antigo para migrar.
**Conferir na VM:** `kreadconfig6 --file kglobalshortcutsrc --group services --group
org.kde.spectacle.desktop --key RecordRegion` dá `Meta+Shift+R`; `Meta+R` liga o Modo ROS; de
preferência também numa instalação em ext4.

## 6. Medição pendente (regra 3)
O `gros bench` já existe (ADR 0009), mas o que o Modo ROS tira do caminho é o Plasma: medir na forja, sem
desktop, não prova nada. Precisa de uma VM (e depois do PC de referência) com a sessão Plasma aberta, parada há
uns 2 min, na mesma máquina e no mesmo perfil:

```
gros mode normal && gros bench --saida antes.json
gros mode ros    && gros bench --saida depois.json && gros mode normal
gros bench --comparar antes.json --atual depois.json    # resultados.ram_ociosa_mb é a meta do 7.7
```

A meta compara com o Kubuntu padrão, então falta também o `ram_ociosa_mb` de uma VM do Kubuntu 26.04. Os JSON vão
para `docs/bench/`.

## Testado contra o KWin de verdade (chroot, `--virtual`)
Interface `/Effects` (`loadEffect`/`unloadEffect`/`loadedEffects`) existe como usada; efeitos
descarregados e recarregados; `AnimationDurationFactor` gravado e devolvido (valor efetivo volta ao 0.5
do tema); o sinal do KConfig que o gros manda é idêntico ao do `kwriteconfig6 --notify`; marca
`/run/gros/modo` criada pelo tmpfiles (`root:sudo 0664`); como root, só a parte do sistema roda.
E contra o systemd de usuário de verdade (forja, `tests/modo-systemd-usuario.sh`): unidade de usuário
parada e religada; rotina oneshot interrompida sem ficar como falha; variáveis do ROS postas e tiradas, com o ambiente do systemd igual ao de antes.

## Não testado (precisa de VM com Plasma)
Atalho `Meta+R` e a retirada dele do Spectacle; notificação; janela de senha do polkit; o efeito
visual de blur/slide/fade (no `--virtual`, sem OpenGL, o KWin nem os carrega); RViz e Gazebo numa
sessão Plasma Wayland real (o problema de zoom do Gazebo Jetty citado no 3.3); a sessão GROS Sim
escolhida no SDDM e o primeiro login no sistema instalado caindo na Plasma sem mexer na caixa; as unidades reais de Baloo/KDE Connect numa sessão Plasma; `powerprofilesctl` de verdade
(a forja não tem power-profiles-daemon).
