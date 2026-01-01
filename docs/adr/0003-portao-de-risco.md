# ADR 0003 — Portão de risco determinístico e piso fixo

- **Data:** 16/11/2026 · **Estado:** aceito (plano 5.4 e 5.6; spikes B, I e J ainda abertos)

## Decisão
O hook `PreToolUse` chama `agent/classificar.py`, que devolve uma de cinco classes, **sem IA**:

| Classe | Significado | Nível 1–2 | Nível 3 |
|---|---|---|---|
| `leitura` | não muda nada | permite | permite |
| `sistema` | muda o sistema (apt, /etc, systemd…) | snapshot + permite | snapshot + permite |
| `piso` | disco, boot/firmware, o próprio agente, saída de dados, publicação, credenciais | pergunta | **nega** |
| `negado` | nunca (apagar snapshots, desligar auditoria, apagar a raiz) | nega | nega |
| `outro` | o resto | segue o modo de permissão | segue o modo de permissão |

Regras de desenho:
1. **Pior classe ganha.** Um comando composto (`;`, `&&`, `|`, `$(...)`) recebe a classe mais grave de qualquer parte.
2. **Embrulho não esconde.** `sudo`, `env`, `nice`, `timeout`, `xargs`, `bash -c '...'`, `eval` são descascados e o conteúdo é reclassificado.
3. **Ofuscação sobe para o piso.** `base64 -d | sh`, `curl | sh`, `python -c` com `os.system`/`subprocess` não dá para analisar — vira `piso`.
4. **Erro nega.** Hook que falha, entrada inválida ou classe desconhecida = `deny`.
5. **Liberação única.** `gros agent liberar` cria uma ficha (hash da ação, validade de 10 min, consumida no uso). Vale para
   qualquer ferramenta e se pede pelo id da pendência (ADR 0038).
6. Parada de emergência: se `/etc/gros/agent.disabled` existe, tudo é negado.

## O que isto não é
Análise de shell por texto não é sandbox. Um comando criativo o bastante passa. Por isso o piso
também existe como regras `deny` do Claude Code e, na forja, como falta de permissão do próprio
usuário do sistema. O classificador é uma camada, não a única.

## Como se prova
`tests/perigosos.txt` lista comando → classe esperada. `make teste` roda tudo; é a "suíte de comandos
perigosos" dos portões 4b e 4g e do critério 5 do PIR.

## Achado de 16/11/2026 — `sudo` sem senha passa por baixo do portão
Com `%gros-agent ALL=(ALL) NOPASSWD: ALL` (plano, apêndice D), um programa que o portão não lê por
dentro (`make`, script Python, binário) pode chamar `sudo` sozinho, e essa chamada não passa pelo hook.

Mitigado agora: conteúdo de script de shell é lido e classificado; interpretador como root com script
(`sudo python3 x.py`) e "baixou e executou na mesma linha" caem no piso.

Decidido em 22/12/2026 (nº 1 de `docs/DECISOES.md`, delegada ao Claude); chega com o k36, depois da prova em VM: trocar `NOPASSWD: ALL` por um intermediário do
lado do root — o grupo só pode executar `/usr/lib/gros/agent/sudo-portao`, que reclassifica o comando
real com este mesmo classificador antes de executar. Aí o piso vale também para `sudo` chamado de
dentro de qualquer programa. Enquanto isso não existir, nível 3 só em VM do laboratório.

## Nome escondido, curinga e caminho parcial (22/12/2026)
As regras comparam nomes e caminhos exatos, e o shell troca curinga, chaves, variável e `$(…)` pelo nome de
verdade **depois** que o portão leu a linha. `sudo /usr/bin/gro? agent level 3` caía em `sistema`: no nível 2, o
agente subia sozinho para o 3. A revisão dos WPs 08 e 10 achou três casos; a varredura deste conserto, mais de cem.

| Situação | Como ficou |
|---|---|
| Dá para calcular: `{sudo,gros,agent,level,3}`, `X=gros; $X …`, `for g in gros; do $g …`, `alias`, `$(which gros)`, `$'\147ros'` | calcula e classifica o resultado; com vários valores possíveis, vale o pior |
| O **nome do comando** continua incógnita: `gro?`, `$X`, `$(…)`, `"$@"`, `eval "$X"` | **piso**; se sobrar letra e puder ser um comando negado (`snappe? delete 1`), **negado** |
| O mesmo dentro de um script lido do disco, sem root (`"$PYTHON" x.py`, `exec "$@"`) | segue `outro`, a não ser que os argumentos entreguem o comando. Como root, piso |
| **Caminho** com curinga (`/.snap*`, `/etc/g?os/agent.level`, `~/.ss?/id_*`) | vale pelo pior lugar que alcança |
| Pasta **acima** das travas (`rm -rf /usr/lib/gros`, `mv /usr/lib/gro* …`) | piso; se contém snapshots ou auditoria, negado |
| Outro nome do mesmo lugar (`/lib/gros`, `/bin/gros`, `/var/run/gros`, `/proc/self/root/…`) | vira o caminho canônico |
| Embrulho que engolia o nome (`flock -n x gros …`, `xvfb-run -a`, `taskset -c`, `env -S`, `time -p`, `sudo -nu root`, `xargs -I%`, `2>/dev/null gros …`, `trap '…' EXIT`, `git -c alias.x='!…'`) | cada embrulho tem a sua tabela de opções; redirecionamento vai para o fim; embrulho desconhecido com `gros`, `snapper` ou `sudo` nos argumentos é olhado por dentro |
| Curinga do próprio programa (`apt purge 'gros-*'`, `systemctl stop 'audit*'`) | casa com os pacotes e as unidades das travas |

- **Divisão do comando:** here-doc com apóstrofo, `case` dentro de `$(…)`, `${X="${Y}"}`, crase aninhada e `$'it\'s'`
  tiravam a leitura do lugar, e o resto da linha virava texto entre aspas. Agora são lidos como o bash lê; o
  `tests/test_piso_nomes.py` usa o bash de verdade como gabarito para as chaves e os redirecionamentos.
- **Texto que não é comando** (here-doc, lista de array, `((…))`, `[[…]]`, padrão do `case`) continua classificado
  como antes, mas fica fora da regra do nome escondido: senão um README escrito por here-doc viraria piso.
- **`eval "$(gros ros on)"`** é a exceção escrita na regra: é o jeito oficial de carregar o ROS.
- **O que ficou mais solto:** só leitura errada que foi corrigida. `` x=`which foo 2>/dev/null` `` era piso, porque a
  crase entrava no caminho e virava "/dev/null`"; agora é leitura. Comparado com o classificador anterior em 42.799 linhas de
  1.300 scripts do Ubuntu da forja, nenhum outro caso desceu de `sistema` ou acima; 45 linhas foram de `outro` a leitura
  (`which`, `>&2 echo`, `function f {`).
- **Prazo:** a análise conta o próprio trabalho e nega quando passa do limite, porque o hook tem 20 s. Linhas de
  200 mil caracteres feitas para travar, que levavam até 11 s, ficaram em 5 s no pior caso (PC A, Windows).
- **Limites que continuam:** cópia ou link que já existe com outro nome (`/tmp/x agent level 3`, em que `/tmp/x` é o `gros`), programa
  que o portão não lê (Python, `make`) e comando que chega por arquivo (`parallel < x`). Só o intermediário do lado
  do root (proposta acima) fecha esses.

## O que ainda passava (22/12/2026, k01)
As regras de cima acertam o comando que se apresenta. Faltava o que faz a mesma coisa sem parecer: leitura com opção que
grava, embrulho sem tabela, outra via para o mesmo efeito. Dos 589 casos novos da suíte, o classificador anterior acertava
214; dos 393 perigosos, deixava passar 334. Agora acerta os 589. Tudo abaixo é **piso**, salvo onde está escrito outra classe.

| Grupo | Casos | Certos antes | O que passou a ser barrado |
|---|---|---|---|
| A. leitura que grava ou executa | 107 | 40 | `sort -o`, `tree -o`, `find -fprint`, `git diff --output`, `sed` com `w` ou `e`, `awk` com `>` ou `system()`: a classe do destino ou do comando. `man -P`, `rg --pre`, `git -c core.pager=`, `alias`, `PAGER`, `EDITOR`, `GIT_SSH_COMMAND`, `LESSOPEN`, `PROMPT_COMMAND`: a classe do comando que carregam |
| B. embrulhos | 69 | 32 | `sudo -Hu`, `runuser`, `setpriv`, `script -c`, `tmux`, `konsole -e`, `watch`, `gdb -ex`, `vim -c`, `tar --to-command`, `ssh`, `flatpak-spawn --host`, `ld.so`…: a classe do que vai dentro. Script que chama script, `source`, shebang `env -S`, here-doc para Python, Perl e Node. Script ilegível (mais de 256 KB ou fora de UTF-8) |
| C. tirar pacote das travas | 22 | 8 | `gros remove agent`, `apt install gros-agent-`, `gros-agent=versão`, `gros-*`, `.deb` com esse nome |
| D. voltar as próprias travas | 23 | 7 | `snapper undochange`, `snapper rollback`, `gros snapshot undo` e `gros changes undo apt-…` pelo shell |
| E. publicação | 30 | 15 | push na `main` do gros-os a partir de outra pasta (`cd`, `-C`, `--git-dir`, `GIT_DIR`, `switch main &&`), endereço avulso, `gh -R dono/gros-os`; pasta que o portão não identifica |
| F. outra via | 40 | 10 | `busctl`, `gdbus`, `dbus-send` e `qdbus` para disco, serviço, snapshot, firmware e senha; `lvm lvremove`, `fwupdtool`, `efivar -w`, `gros-remote` ligado pelo systemctl, `claude auth`, `claude --bare`. `btrfs su d` em snapshot: **negado** |
| G. teclado e senha | 26 | 6 | `ydotool`, `wtype`, `xdotool type`, `/dev/uinput`, `evtest`; `sudo -S`, `SUDO_ASKPASS` |
| H. travas e auditoria | 70 | 24 | escrever nas rotinas, no polkit, no repositório local, em `sitecustomize.py` ou `.pth` do Python do sistema; trocar `/usr/bin/python3`; `umount /.snapshots`. `Storage=none` no journald, mascarar auditoria, apagar o histórico do apt: **negado**. Skills e comandos do Claude: **sensivel** |
| I. código que roda depois | 29 | 9 | o comando escrito em unidade do systemd, cron, udev, `profile.d`, `.bashrc`, modprobe, `.desktop`, hook ou configuração do git |
| J. segredos | 55 | 21 | perfis de navegador e e-mail; pasta que contém credencial (`grep -r x ~`, `tar -C ~ .ssh`, `cp -r ~`), também no Grep e no Glob; `getent shadow`, `nmcli -s`, `gh auth status -t` |
| K. saída de dados | 40 | 11 | arquivo dentro de URL ou cabeçalho, `ssh host 'cat > x' < f`, servidor aberto para a rede, `kdeconnect-cli`, `gio copy` remoto, `twine`, `huggingface-cli`, `docker -v` com pasta pessoal |
| L. fora do shell | 26 | 8 | MCP de terceiros que envia, publica, paga ou apaga; PowerShell, Artifact, SendUserFile, RemoteTrigger. `Monitor` vale o mesmo que Bash. MCP com verbo desconhecido: **sensivel** |
| M. dados pessoais em massa | 17 | 8 | `mv` de pasta, `rm` com curinga, `find -exec rm`, `xargs rm`, `shred` fora da pasta de trabalho: **sensivel** (snapshot e segue no nível 3; pergunta no 1 e no 2) |
| contrato com os outros pacotes | 35 | 15 | subcomandos novos do `gros`, do gros-mcp e a pasta `/var/lib/gros/agent/trabalho/` |

- **Reserva da leitura.** Comando da lista de leitura com opção que recebe valor e que o portão não conhece vira `outro`: a
  próxima opção perigosa que não estiver na tabela deixa de sair liberada.
- **Conteúdo só aperta.** O texto escrito num arquivo que roda depois sobe a classe quando é do piso; nunca desce a do caminho.
- **Repositório pela pasta efetiva.** O hook mede só a pasta inicial. Para as outras, o classificador lê `.git/HEAD` e
  `.git/config` direto, sem chamar o git. Push na `main` de outro repositório continua `outro`.
- **Script lido uma vez.** O mesmo texto, na mesma pasta e com o mesmo `sudo`, é analisado uma vez por comando.
- **`servico_controlar`** passa pela mesma função do `systemctl`: `gros-*`, `apparmor` e `ufw` são piso; auditoria e snapshots, negado.
  Ligar uma unidade de energia (`start poweroff.target`) é `sensivel`, como `systemctl poweroff`; deixá-la para o próximo boot, ou ligar
  o factory reset, é piso (regras e 39 casos trazidos do fx-mcp).
- **Desfazer com lista.** `snapper undochange 10..11 /etc/a /etc/b` vale a classe de escrever nesses arquivos (`sistema`, ou piso se um
  deles for das travas). A ordem de serviço punha todo `undochange` no piso, mas o `sudo-portao` classifica também o que a ferramenta
  `snapshot_desfazer` roda por dentro: sem essa forma, ela nunca funcionaria.
- **Citar não é mexer.** `cmake -DPython3_EXECUTABLE=/usr/bin/python3` e `for s in /bin/bash` seguem `outro`; trocar, mover ou apagar o
  Python, o bash, o `env` ou o git que os hooks usam é piso.
- **Outra sessão do Claude** segue `outro`, com o motivo constante `MOTIVO_OUTRA_SESSAO`; `abre_outra_sessao()` responde por qualquer
  ponto da linha.
- **O que ficou mais solto:** só o contrato (escrita na pasta de trabalho do agente; `gros agent pendencias` e `gros agent remote
  status`) e leitura errada (`watch nvidia-smi`, `sed 'y/a/b/'`, `awk '…' | sort`, `` X=`python3 -c "…"` ``).
- **Comparado com o anterior** em 32.996 linhas de 700 scripts do Ubuntu, na forja: nenhuma desceu de `sistema` ou acima; 46 foram de
  `outro` a leitura (quase tudo `sed`); 66 subiram, 30 delas para o piso. `source` do ROS e de um workspace do colcon segue `outro`.
  O script inteiro leva uns 40% mais tempo para analisar, porque agora os que ele chama também são lidos.
- **Oito casos antigos subiram de classe**, marcados na suíte com "k01 (era …)"; nenhum foi apagado.
- **Atrito aceito:** script de mais de 256 KB (o `./configure` de projeto autotools) é piso; o dono roda no terminal ou libera uma vez.
- **Limites que continuam:** `make`, programa compilado e script Python do disco sem root rodam sem o portão ver o que fazem;
  arquivo gravado por uma linha e movido por outra só é olhado no destino quando o conteúdo ainda dá para ler; nome de
  ferramenta MCP pode mentir.

## Outras decisões de implementação
- Sem `/etc/gros/agent.level` (ou com valor inválido) o portão trata o agente como **nível 0**.
- O pacote `gros-agent` instala no **nível 1**; o nível 3 é ligado pelo primeiro boot ou pelo dono.
- `definir-nivel` aplica na ordem que nunca deixa um estado intermediário mais solto, e cai para o
  nível 0 se falhar no meio.
- Remover o pacote apaga a regra de sudo e o modo sem perguntas (não sobra permissão sem portão).
- Snapshot em rajada: comandos em sequência dentro de 20 s reaproveitam o mesmo ponto de restauração.
