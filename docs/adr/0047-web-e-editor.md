# ADR 0047 — Web e editor da Full: mise, pnpm, Angular CLI, Node-RED, Elixir e extensões do VS Code

- **Data:** 22/12/2026 · **Estado:** aceito (escolhas de rotina delegadas; decisão nº 31 do `docs/DECISOES.md`: mise)
- Plano mestre 4.3, 7.1, 8.2 e 8.7 · completa os ADRs 0004 e 0016

## Decisão

1. **Versão por projeto: mise**, binário oficial em `externos/mise`. Instalar não muda o terminal de ninguém: quem quer
   roda `gros dev web preparar`, que põe uma linha no `~/.bashrc` da própria conta. Trocar de gerenciador é trocar essa
   receita e essa linha. O `/etc/mise/config.toml` faz o mise ler `.nvmrc` e `.node-version`, e usar o Erlang já compilado
   para o 26.04 (sem isso ele compila do zero). A atualização é pelo pacote; o `mise self-update` se recusa.
2. **pnpm e `ng` no pacote `gros-npm`**, em `/opt/gros/npm`, pelo tipo novo de receita `npm`: as versões e as somas sha512 vêm
   do `package-lock.json` versionado e nenhum script de instalação roda (pacote que depende de um é recusado).
   - **Angular CLI 21 (LTS)**, e não 22: o 22 pede Node 22.22.3 e o do Ubuntu é o 22.22.1. Projeto em Angular 22: fixe um
     Node mais novo com o mise e use o `ng` do próprio projeto.
   - **pnpm 11**, e não 12: o 12 é um binário que um script de instalação busca; o 11 é JavaScript e segue mantido.
3. **Node-RED 5** no mesmo tipo de receita, em `/opt/gros/node-red`, com unidade de **usuário** `node-red.service`, desligada.
   O padrão do projeto é atender a rede toda sem senha, e quem abre o editor roda comandos no PC. Por isso o
   `/usr/bin/node-red` do GROS força `127.0.0.1`, mesmo que o `settings.js` diga outra coisa; abrir à rede é um
   `-D uiHost=0.0.0.0` escrito por quem quer (`systemctl --user edit node-red`, se for no serviço). O Modo ROS o para quando
   não há página dele aberta e o devolve na saída (`servicos_usuario` no `ros.conf`).
4. **Elixir:** Hex, rebar3 e phx_new vêm no pacote `elixir-hex-phoenix`, porque o mix só os aceita dentro da conta e os
   baixaria no primeiro uso. `gros dev elixir preparar` os instala sem rede e nunca rebaixa versão mais nova. Na ISO Full o
   gancho `apps-50-web.sh` roda o mesmo comando sobre o `/etc/skel`: conta nova já nasce pronta. O Hex e o rebar3 são os
   do Elixir 1.18 com OTP 27; o pacote se prende a essa série (`elixir << 1.19`). Isto vale para o Elixir do sistema:
   projeto que fixa outro pelo mise tem Hex e Phoenix próprios, baixados com rede (`mix local.hex`, `mix archive.install hex phx_new`).
5. **Extensões do VS Code: baixadas da loja no primeiro login**, e não `.vsix` na ISO. As de C/C++ e C# e o Pylance são
   proprietários da Microsoft e não podem ser redistribuídos. O `gros-vscode` instala a lista
   `/usr/share/gros/vscode/extensoes.tsv` (com a licença de cada uma) 3 minutos depois do login (`graphical-session.target`), uma vez por conta; a que
   a pessoa remove não volta. Sem rede tenta a cada 15 minutos; em internet contada, no Modo ROS e na sessão ao vivo, não baixa.
   Só vale para conta de pessoa (`ConditionUser=!@system`): a tela de login (`sddm`) e o root também têm systemd de usuário, e sem
   isso um PC parado na tela de login baixava a lista inteira em `/var/lib/sddm`. Cada extensão tem 2 horas para baixar; a que
   falha 3 vezes com a internet funcionando passa a uma tentativa por dia. Ligar o Modo ROS ou passar para internet contada
   interrompe a que está baixando, sem contar como falha. Ficar para depois não é defeito: o serviço está fora do diagnóstico
   de falha do agente.
   Sem versão fixada, de propósito: o VS Code deixa de atualizar a extensão instalada com versão escrita.
   - ROS: `Ranch-Hand-Robotics.rde-ros-2`, a continuação da `ms-iot.vscode-ros`, que a Microsoft encerrou.
   - Docker: `vscode-containers`; a `vscode-docker` hoje só aponta para ela.
   - C#: só a extensão básica; o C# Dev Kit tem licença paga para empresa.

## Medidas (máquina do GitHub, 2 vCPU, 22/12/2026)

| O quê | Número |
|---|---|
| Extensões, no primeiro login com rede | 50 s, 1,1 GB baixados, 1,3 GB em disco por conta, 39 s de CPU em prioridade mínima |
| Memória dessa tarefa | passou de 2 GB com o cache de disco; limitada a 1 GB (`MemoryHigh`) |
| Logins seguintes | 37 ms |
| Node-RED ligado, sem fluxo | 101 MB |
| `.deb`: mise, gros-npm, node-red | 64, 9 e 16 MB (instalados: 254, 75 e 106 MB) |

C# e C/C++ são 60% do disco das extensões. Para cortar peso, é tirar a linha da lista.

## O que fica de fora

- **Avisos do `npm audit`.** Com o que dava para corrigir sem trocar de versão maior, sobram 1 grave no `gros-npm` (tar) e 10
  no `node-red` (tar, parse5, cheerio e quem depende deles), presos pelas versões que o Angular 21 e o Node-RED exigem. Pesam para
  quem abre pacote ou página maliciosa; a saída é subir as receitas quando os projetos soltarem versão nova.
- Programa aberto pelo menu não passa pelo `~/.bashrc`: usa o Node do sistema. O terminal de dentro do VS Code passa.

## Provas

`tests/test_web.py`; `sudo make fumaca-web` (Ubuntu 26.04 limpo, usuário novo, sem rede); e, em máquina descartável, com o systemd
de usuário e a loja de verdade, `GROS_DESCARTAVEL=1 tests/web-systemd-usuario.sh`. Falta ver na VM com a Full o primeiro login.
