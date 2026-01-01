# k47-decisoes-do-piso: as decisões 4, 5, 6, 7 e 10 no classificador

- Prioridade 1 · prova em VM: sim (da sessão principal)
- Arquivos: agent/classificar.py; tests/perigosos.txt; tests/test_piso_*.py; docs/adr/0003 e 0012; docs/DECISOES.md. O classificador fica só com este pacote.

## Tarefa

As decisões 4B, 5A, 6A e 7B AFROUXAM a trava. **Foi o Gustavo quem respondeu, em 22/12/2026** (`docs/DECISOES.md`). Escreva isso na mensagem do commit,
com o que passou a ser permitido. Nada além do que está aqui fica mais frouxo. Na dúvida, piso.

**1. Enviar para programa do próprio PC (5A).** Passa de piso a `outro`: `curl`, `wget`, `http` e `xh` com corpo ou método de escrita quando TODAS as URLs da
linha são http(s) e o host é exatamente `localhost`, `127.x.x.x` ou `[::1]`, por extenso. Continua piso:
- host com variável, `$(…)`, chaves ou curinga; `localhost.evil.com`; `localhost@evil.com`; duas URLs com uma de fora, inclusive por `--next`;
- `-x`, `--proxy`, `--preproxy`, `--socks*`, `--resolve`, `--connect-to`, `--unix-socket`, `--interface`, `-K`, `--config`; `*_proxy` ou `ALL_PROXY` na linha
  ou exportada antes;
- `-L`, `--location` e `--follow` junto de corpo (307 e 308 reenviam o corpo). O `wget` segue sozinho: exige `--max-redirect=0`;
- arquivo de segredo e variável de credencial no corpo; `-u`, `--netrc`, `--cert`, `-b`; `nc`, `sftp` e código embutido de python;
- porta de serviço que executa ou repassa: 631 (impressora), 1880 (Node-RED), 2375 e 2376 (Docker), 8384 (Syncthing), 8888 (Jupyter). Procure outras que o
  GROS instale (rosbridge, Foxglove bridge, VS Code, Ollama) e decida cada uma com o motivo.

Junto: escrever em `~/.curlrc`, `~/.wgetrc` e na configuração do httpie passa a piso, senão o envio "local" sai por um proxy.

**2. Copiar do robô para o PC (6A).** `scp` e `rsync` em que TODAS as origens são `host:caminho` e o destino é local valem a classe do destino, no mínimo
`outro`. O destino que se classifica é o arquivo final (pasta mais o nome da origem), como o `_checar_copia` já faz para o `cp`. Continua piso:
- de remoto para remoto; mistura de origem local e remota; segredo na origem ou no destino;
- `scp` com `-o`, `-F`, `-S`, `-J`, `-3`; `rsync` com `-e`, `--rsh`, `--rsync-path`, `-M`, `--remote-option`, `--files-from`, `--password-file`; `RSYNC_RSH`
  na linha; endereço `rsync://` ou com `::`; `--remove-source-files`, que apaga no robô;
- destino na raiz da pasta pessoal com `rsync -a`, `scp -r` ou curinga: trocaria `~/.profile`, `~/.ssh` ou `~/.claude` sem o portão ver;
- `sudo scp` e `sudo rsync` remotos; `sftp` inteiro.

`rsync --delete` recebendo fica `sensivel`, e `negado` em raiz do sistema ou do usuário, como hoje.

**3. Mandar do PC para máquina da rede local (7B).** `scp`, `rsync` e o envio http(s) do item 1 passam de piso a `outro` quando o destino é da rede local **escrito
por extenso**: IPv4 de 10/8, 172.16/12, 192.168/16 ou 169.254/16; IPv6 de fc00::/7 ou fe80::/10 entre colchetes; nome terminado em `.local`; ou nome listado em
`[rede] maquinas` do `/etc/gros/agent.conf` (arquivo do root, que o agente não escreve). Nome sem ponto que não está na lista, IP público, variável e curinga
continuam piso. Valem todas as proibições de opção dos itens 1 e 2. **Segredo continua piso** em qualquer destino, e também a pasta que o contém: `~`, `~/.*`,
`/etc`, `/`, chaves, cofres e perfis de navegador. `--delete` enviando apaga na outra máquina: `sensivel`. O risco aceito vai no ADR 0012: "rede local" é também
a rede do café ou da faculdade.

**4. Grupo de administrador (4B).** No nível 3, pôr uma conta que já existe em grupo que dá poder de administrador (`sudo`, `admin`, `wheel`, `disk`, `shadow`,
`docker`, `lxd`, `libvirt`) deixa de ser piso e passa a rodar; nos níveis 1 e 2 vale a classe que PEDE confirmação (`sensivel`), nunca passa sozinho. Continua piso
em todo nível: o grupo `gros-agent` e qualquer coisa que mude quem controla o agente; UID ou GID 0; `root` como grupo; `newusers`, `homectl --identity`, `--conf`;
grupo por número ou variável; faixa de subuid; escrever direto em `/etc/group`, `/etc/passwd`, `/etc/sudoers*`; senha de conta.

**5. `~/.bashrc` (10A).** Já pode. Só aperte: o texto dos comandos `a`, `i`, `c` e `s` do `sed -i` e o do `perl -pi -e` passam pela mesma análise do `echo >>` quando o
alvo é um arquivo de abertura do dono. Escreva no ADR 0012 o risco aceito: `cp`, `mv`, `cat` e `curl -o` para o `~/.bashrc` trazem conteúdo que o portão não vê.

**6. Buracos já medidos, para apertar.** `make -f -` com receita vinda da entrada (`<<<`, `<<`, pipe); `fish -C` e `--init-command`; `bash /dev/tty` e
`bash < /dev/tty`; `systemctl --user stop|disable|kill` de `gros-agent-mensageiro.*`, que cala os avisos ao dono. Confira antes se algum já foi fechado.

As mensagens que o dono lê (tela de riscos, `gros agent`, `docs/permissoes*`, skills) e o que o Boas-vindas diz que "nunca pode" têm de bater com isto.

## Prova

Um caso em `tests/perigosos.txt` para cada item das listas, permitido e barrado. Teste diferencial contra o classificador de antes, com alguns milhares de
variações dos casos: todo comando que ficou mais frouxo tem de cair num dos itens 1 a 4. Os roteiros de VM (envio para servidor local, cópia de outra VM, grupo) ficam
prontos para a sessão principal: a mesma coisa para fora tem de ser negada nos três níveis.
