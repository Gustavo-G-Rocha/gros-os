# ADR 0007 — Repositórios de fornecedor: um pacote (`gros-repos`), deb822 e chaves conferidas

- **Data:** 22/11/2026 · **Reconferido:** 22/12/2026 · **Estado:** aceito (WP 02-fornecedores; plano mestre 3.5, 5.2, 8.7 e 14)

- **Atualização de 22/12/2026:** fica o Thunderbird mensal: decisão nº 30 de `docs/DECISOES.md`.

## O que a documentação oficial diz (lida em 22/11/2026)

| Fornecedor | Repositório (endereço · suite · componente) | Chave | Impressão digital | Fonte |
|---|---|---|---|---|
| Anthropic — Claude Code | `https://downloads.claude.ai/claude-code/apt/stable` · `stable` · `main` (canal `latest`: `.../apt/latest` · `latest`) | `https://downloads.claude.ai/keys/claude-code.asc` | `31DD DE24 DDFA B679 F42D 7BD2 BAA9 29FF 1A7E CACE` | code.claude.com/docs/en/setup.md |
| Anthropic — Claude Desktop | `https://downloads.claude.ai/claude-desktop/apt/stable` · `stable` · `main` (amd64, arm64) | `https://downloads.claude.ai/claude-desktop/key.asc` (o mesmo arquivo, byte a byte) | a mesma | code.claude.com/docs/en/desktop-linux.md |
| Mozilla — Firefox | `https://packages.mozilla.org/apt` · `mozilla` · `main` | `https://packages.mozilla.org/apt/repo-signing-key.gpg` | `35BA A0B3 3E9E B396 F59C A838 C0BA 5CE6 DC63 15A3` | blog.nightly.mozilla.org (30/10/2023)¹ |
| Microsoft — VS Code | `https://packages.microsoft.com/repos/code` · `stable` · `main` | `https://packages.microsoft.com/keys/microsoft.asc` | `BC52 8686 B50D 79E3 39D3 721C EB3E 94AD BE12 29CF` | code.visualstudio.com/docs/setup/linux e learn.microsoft.com/linux/packages |
| Google — Chrome (acrescentado em 23/12/2026, ADR XXXX) | `https://dl.google.com/linux/chrome-stable/deb` · `stable` · `main` | `https://dl.google.com/linux/linux_signing_key.pub` | `EB4C 1BFD 4F04 2F6D DDCC EC91 7721 F63B D38B 4796` | google.com/linuxrepositories |
| Open Robotics — ROS 2 | `http://packages.ros.org/ros2/ubuntu` · `resolute` · `main` | `ros.key` do rosdistro | `C1CF 6E31 E6BA DE88 68B1 72B4 F42E D6FB AB17 C654` (vence 01/06/2030) | docs.ros.org (instalação por `ros2-apt-source`) |

¹ A página de ajuda da Mozilla (support.mozilla.org) bloqueia leitura automática (desafio de JavaScript);
a impressão digital foi tirada do anúncio oficial no blog da Mozilla e conferida contra a chave baixada.

Cada chave foi baixada na forja e conferida com `gpg --show-keys`: todas batem. **A Anthropic publica
repositório apt assinado**, então não foi preciso o plano B (instalador nativo com manifesto e sha256).
Instalado por apt, o Claude Code não se autoatualiza: atualiza com o sistema (plano 5.2).

## Decisão

1. **Pacote novo `gros-repos`** (todas as arquiteturas; depende só de `python3` e `ca-certificates`):
   - chaves em `/usr/share/keyrings/gros-anthropic.asc`, `gros-mozilla.asc`, `gros-microsoft.asc` e
     `gros-ros.gpg`, com os bytes exatamente como cada fornecedor publica;
   - uma fonte **deb822** por repositório em `/usr/share/gros/repos/*.sources`, com `Signed-By` apontando
     para a chave e campos `X-Gros-*` (fornecedor, impressão digital, URL da chave, documentação, pacotes)
     que o apt ignora;
   - `/usr/lib/gros/repos/fontes` liga cada fonte com um link `/etc/apt/sources.list.d/gros-<nome>.sources`
     **só se** (a) o chaveiro tiver só a chave com a impressão digital documentada (o apt confia em todas as
     chaves do arquivo, então uma a mais já reprova) e (b) o mesmo repositório (endereço + suite) não estiver
     configurado em outro arquivo. Roda no `postinst` e por **gatilho do
     dpkg** em `/etc/apt/sources.list.d` (quando outro pacote põe ou tira fonte ali);
   - `/etc/apt/preferences.d/gros-fornecedores` (ver abaixo).
   - `gros repos [estado|verificar|sincronizar]` mostra e refaz isso.
2. **Quem puxa:** todo metapacote com campo `fornecedor` passa a depender do `gros-repos`
   (`tools/gerar-metapacotes.py`); com `GROS_SEM_FORNECEDOR=1` vira `Suggests`, como os pacotes de fornecedor.
3. **ISO:** o gancho `iso/ganchos/repos-10-fornecedores.sh` instala na etapa `repos` o **mesmo** `.deb`
   que o sistema instalado recebe, confere todas as chaves, exige todos os repositórios ligados e só então
   roda `apt update`. Chave errada para a montagem. O gancho é a única fonte dos repositórios de fornecedor
   na ISO: o `construir.sh` não escreve mais a fonte provisória do ROS, só apaga a que sobrou de árvore antiga.
4. **Catálogo** (plano 5.2 e 8.7): `gros-claude` (Lite e Full: `claude-code`), `gros-navegador` (Lite e
   Full: `firefox`, `firefox-l10n-pt-br`), `gros-claude-desktop` (Full) e `gros-editor` (Full: `code`).
5. **Conferência:** `make checar-fornecedores` (chave do pacote × chave que o fornecedor publica hoje,
   15 IDs do Flathub, candidato e origem de cada pacote de fornecedor num chroot); pytest (impressões
   digitais × constantes documentadas, fontes lidas pelo próprio apt, preferências, lógica do `fontes`);
   `make fumaca-fornecedores` (aceitação num Ubuntu 26.04 limpo).

## Preferências do apt
- **Cada fornecedor só entrega os próprios programas:** tudo de `downloads.claude.ai`,
  `packages.mozilla.org` e do repositório do VS Code tem prioridade −1, menos os pacotes do catálogo
  (500; Firefox 1000). Um repositório de terceiro não consegue trocar pacote do Ubuntu nem instalar o que
  não pedimos (o `mozillavpn`, por exemplo, fica sem candidato). O ROS fica sem lista fechada: é um
  ecossistema de milhares de pacotes.
- **Microsoft pelo Release, não pelo endereço:** `packages.microsoft.com` serve vários produtos. Com
  `Pin: origin packages.microsoft.com`, quem instalasse o Edge pelo `.deb` ficava sem atualização de segurança e
  sem aviso (`Candidate: (none)`). A regra usa `release o=code stable`, que só o repositório do VS Code tem. Se a
  Microsoft mudar esse nome, a trava deixa de valer; a fumaça pega, porque confere que o `code-insiders` não tem
  candidato.
- **Firefox:** o da Mozilla com 1000 vence o `1:1snap1` do Ubuntu (que só instala o snap e ganha por ter
  época); o do Ubuntu fica com −1, para não voltar nem com a Mozilla fora do ar.
- `Architectures-Remove: i386 armhf` em vez de `Architectures: amd64`: com i386 ligado (Wine) não há aviso
  de fornecedor sem i386, e a imagem ARM64 do roadmap funciona sem mudar o arquivo.

## Reconferência de 22/12/2026 (antes de remontar a ISO)

Saídas em `docs/evidencias/conferencia-de-fornecedores.txt` e `conferencia-de-pacotes.txt`.

| Item | Resultado |
|---|---|
| Chaves e Flathub | 5/5 chaves iguais às que os fornecedores publicam; 15/15 IDs existem e nenhum em fim de vida |
| Candidatos | **47/47** do repositório certo; os 47 juntos se resolvem (2.314 pacotes sobre a base mínima) |
| Versões | `claude-code` 2.1.352-1 · `claude-desktop` 19.39161.7 · `firefox` 162.0.2 · `code` 1.151.1 · `ros-dev-tools` 1.0.3 |
| Archive do Ubuntu | nenhum pacote sumiu nem mudou de nome; a conferência passou a incluir `iso/pacotes-live.txt` |
| Aceitação | `make fumaca-fornecedores`: 46 verificações, 0 falha (`docs/evidencias/aceitacao-fornecedores.txt`) |
| Drivers novos | instalados num chroot, sem LiDAR; sem AVX nos binários. **Nenhum dos dois funciona sem dizer a porta:** o `hlds_laser_publisher` rodado sozinho aborta sem `port` e `frame_id` (o `hlds_laser.launch.py` traz `/dev/ttyUSB0` e `laser`); o `rplidar_driver` não sai, fica tentando para sempre abrir o `/dev/rplidar`, que o GROS não cria, a 1.000.000 bps, que só serve ao S2 e ao S3 |
| NVIDIA | o `ubuntu-drivers` passou a recomendar o ramo 620 (ADR 0014) |

| Pacote ROS | Situação em 22/12/2026 | O que mudou |
|---|---|---|
| `ros-lyrical-hls-lfcd-lds-driver` | chegou ao repositório principal (2.1.2) | entra no `fornecedor` do `gros-robot-drivers` |
| `ros-lyrical-rplidar-ros` | sem `.deb`; no rosdistro, sem versão liberada para o Lyrical | sai do `compilar`; entra o `ros-lyrical-rplidar-driver` (1.4.2), outro driver, liberado no ROS, que atende A1 a A3, C1 e S1 a S3 |
| `ros-lyrical-usb-cam` | versão liberada no rosdistro, sem `.deb` nem no ros2-testing | continua em `compilar`; a câmera USB usa o `v4l2_camera` |
| `ros-lyrical-plotjuggler-ros` | sem `.deb`; no rosdistro, sem versão liberada | compilado pelo GROS (ADR 0049) |
| `nav2_bringup` 1.5.2 → 1.5.4 | `nav2_params.yaml`, RViz, mapas e o TB3 iguais | perfis regerados, só muda o cabeçalho (ADR 0009) |

O `checar-pacotes` contava como "liberado" o repositório que o rosdistro lista **sem versão** (caso do `rplidar_ros`
e do `plotjuggler_ros`): agora exige a versão.

## O que a conferência de 22/11/2026 mostrou (forja, `make checar-fornecedores`)

| Item | Resultado |
|---|---|
| Chaves | 5/5 batem com a documentação e com o que o fornecedor publica hoje; só a do ROS tem validade (01/06/2030) |
| Candidatos | **44/44** pacotes de fornecedor com candidato do repositório certo (Firefox da Mozilla com prioridade 1000); os 44 juntos se resolvem: 2.266 pacotes sobre a base mínima |
| Versões | `claude-code` 2.1.323-1 · `claude-desktop` 6.28899.6 · `firefox` 160.0.1~build1 · `code` 1.147.0 · `ros-dev-tools` 1.0.3 |
| Tamanho (download → instalado) | `claude-code` 169 MB → 354 MB · `firefox` 94 → 338 MB · `claude-desktop` 192 → 670 MB · `code` 295 MB → 1,1 GB |
| Flathub | 15/15 IDs existem e nenhum em fim de vida — **depois** de trocar `org.mozilla.Thunderbird` (encerrado; o Flathub indica `org.mozilla.thunderbird_esr` como sucessor) |

**Corrigido no catálogo** (o `make checar` antigo só olhava o rosdistro, que diz "liberado"; o que vale é
ter `.deb` no packages.ros.org):

| Pacote | Situação em 22/11/2026 | O que mudou |
|---|---|---|
| `ros-lyrical-plotjuggler-ros` | sem `.deb` para resolute, nem no ros2-testing | sai; entra `ros-lyrical-plotjuggler` (o programa, sem o plugin ROS) |
| `ros-lyrical-rplidar-ros`, `ros-lyrical-usb-cam` | sem `.deb`, nem no ros2-testing | saem do `fornecedor`; vão para `compilar` |
| `ros-lyrical-hls-lfcd-lds-driver` | só no ros2-testing | sai até chegar ao repositório principal |
| `org.mozilla.Thunderbird` (Flatpak) | fim de vida no Flathub | `org.mozilla.thunderbird` (na junção com o WP 14, que monta as associações de arquivo nele; o `org.mozilla.thunderbird_esr` é a alternativa que ficou de fora: decisão nº 30) |

Sem essas correções o `gros-ros` (portanto a Lite) e o `gros-robot-drivers` não instalavam.

**Aceitação** (`make fumaca-fornecedores`, 23/11/2026, saída em `docs/evidencias/aceitacao-fornecedores.txt`,
51 verificações, 0 falha): num Ubuntu 26.04 limpo, o gancho da ISO trocou a fonte provisória do ROS pelo
`gros-repos` e o `apt update` saiu sem nenhum aviso; `firefox` (Mozilla Firefox 160.0.1) e `claude-code`
(2.1.323) instalaram de verdade, sem snapd; o `code` e o `claude-desktop` instalados não gravaram fonte
própria e a remoção deles não levou nada do GROS; o `ros2-apt-source` assumiu o ROS pelo gatilho e o
devolveu ao sair; uma fonte manual da Mozilla tirou a do GROS; remover e reinstalar o `gros-repos` deixou
o apt limpo nas duas vezes.

**Conferência de 22/12/2026** (`tools/checar-fornecedores.py` inteiro, na forja): as 5 chaves são as que os
fornecedores publicam hoje, nenhuma vencida (só a do ROS tem validade, 01/06/2030); 45/45 pacotes de fornecedor com
candidato do repositório certo e os 45 juntos se resolvem; 15/15 IDs do Flathub. `claude-code` 2.1.352 ·
`claude-desktop` 19.39161.7 · `firefox` 162.0.2 · `code` 1.151.1. O índice assinado do `claude-desktop` tem prazo
(o de hoje vale até 20/01/2027 e é renovado a cada publicação). O atalho do `code` agora se chama
`com.microsoft.VSCode.desktop`; o `code.desktop` não existe mais.

## Por que assim (alternativas descartadas)
- **Arquivos fixos em `/etc/apt/sources.list.d`:** se o mesmo repositório já existe com a chave em outro
  caminho, o apt recusa **todas** as fontes ("Conflicting values set for option Signed-By"). Acontece de
  verdade: Kubuntu com a Mozilla configurada à mão, `ros2.list` antigo, o `ros2-apt-source` do ROS, a
  fonte provisória do próprio `construir.sh`. Por isso o "sai da frente".
- **Deixar o pacote do fornecedor registrar o próprio repositório** (o `claude-desktop`, o `code` e o
  `google-chrome-stable` fazem isso no `postinst`): não dá a partida (sem o repositório não há o pacote)
  e espalha a confiança por scripts de terceiros. Lendo os scripts (`claude-desktop` 6.28899.6, `code`
  1.147.0): os dois procuram uma fonte existente antes de gravar a deles — com o `gros-repos`, não gravam.
- **Mesmos caminhos de chave dos fornecedores** (`claude-desktop-archive-keyring.asc`, `microsoft.gpg`):
  os scripts desses pacotes apagam esses arquivos ao sair, e o nosso `Signed-By` apontaria para o nada.
  Por isso `gros-*`. Chave em `/etc/apt/keyrings` (como as instruções manuais sugerem) é lugar do
  administrador, não de pacote.
- **ROS pelo `ros2-apt-source` oficial** (fonte deb822 com a chave embutida, que se renova sozinha):
  não vira dependência — não dá a partida e quebra máquinas com o `ros2.list` antigo —, mas, se estiver
  instalado, o `gros-repos` sai da frente (gatilho) e volta quando ele sai. Para o oficial assumir sempre,
  basta pô-lo no `fornecedor` do `gros-ros`.
- **Instalador nativo do Claude Code** (`curl | bash` com manifesto assinado): desnecessário com o apt.

## Consequências
- **Renovar chave é trabalho nosso.** O pytest falha 180 dias antes de uma chave vencer (a do ROS vence
  em 01/06/2030) e `make checar-fornecedores` avisa quando o fornecedor passa a publicar outra.
- **ISO pública (plano 14):** Claude Code, Claude Desktop e VS Code são proprietários. A ISO de uso
  próprio os traz; numa ISO pública, `gros-claude`, `gros-claude-desktop` e `gros-editor` saem da ISO e o
  assistente de primeiro boot os instala. Firefox e ROS podem ir.
- **Fonte igual acrescentada à mão depois do `gros-repos`** (o que as instruções da Mozilla e do ROS mandam
  fazer): o gatilho é do dpkg e só dispara quando um pacote mexe na pasta, então nada tira a do GROS e o apt para
  com "Conflicting values set for option Signed-By". O conserto é `sudo gros repos sincronizar`; quem avisa é o
  `gros doctor` (falha se a chave é outra, aviso se é só repetição) e o `gros repos`.
- **Só código-fonte (`deb-src`) em outro arquivo:** o apt compara o `Signed-By` por endereço + suite, sem olhar
  `deb` ou `deb-src`, e trata http e https como o mesmo endereço (medido com `apt-get --print-uris`, apt 3.2). Com
  a mesma chave, ou sem `Signed-By`, o do GROS convive e fica ligado. Com outra chave ele fica de fora, com aviso:
  o apt continua funcionando, mas os programas daquele repositório não chegam até a linha ser corrigida.
- **Google Chrome** (o navegador do Claude, ADR XXXX): o `postinst` dele grava `google-chrome.sources` em toda
  instalação nova, sem procurar fonte existente. Por isso o `gros-repos` cria antes o `/etc/default/google-chrome`,
  vazio: é como o Google manda dizer que não, e só vazio ele sobrevive ao purge do Chrome. O que já existe não é tocado. Se
  ainda assim o Chrome gravar a dele, um gatilho em `/opt/google/chrome` tira a do GROS da frente.
- **Fora por enquanto:** RStudio/Quarto (Posit) e OpenFOAM não têm repositório apt de fornecedor nos moldes destes (Fase 5).
- `unattended-upgrades` não atualiza os fornecedores sozinho; eles chegam no `apt upgrade` normal.
- Desligar um fornecedor de vez: `sudo ln -sf /dev/null /etc/apt/sources.list.d/gros-<nome>.sources`. O
  `gros-repos` não mexe no que não é dele, não avisa a cada gatilho, e o `gros repos` mostra "desligado pelo
  administrador", com saída 0. Um arquivo comum também vale, mas **não** só com `Enabled: no`, como este ADR
  ensinava: sem o campo `Types` o apt recusa todas as fontes ("Malformed stanza"), e o `gros doctor` acusa. Para
  religar, apague o arquivo e rode `sudo gros repos sincronizar`.
- `claude-desktop` recomenda `gnome-keyring | plasma-workspace`: com o Plasma presente (todo GROS), o apt
  não puxa o `gnome-keyring` (simulado); num sistema sem Plasma puxaria — o plano 5.2 quer sem ele.
