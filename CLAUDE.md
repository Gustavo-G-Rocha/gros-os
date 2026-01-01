# gros-os — instruções do projeto

GROS (GR OS) é uma distro Linux para robótica: Ubuntu 26.04 "Resolute" + KDE Plasma 6.6 + ROS 2 Lyrical, com o
Claude como operador do sistema. Os alvos, depois do Portão de Instalação Real, são o PC A (i5 de 10ª, 16 GB,
GTX 1650, edição Full) e, como meta, o note B (i7 de 3ª geração, 8 GB, sem AVX2, edição Lite).

| Para saber | Leia |
|---|---|
| onde o trabalho parou, o que foi testado, os próximos passos, o que está bloqueado | `STATUS.md` |
| o que construir e por quê ("plano 5.4" = seção 5.4) | `docs/PLANO_MESTRE_GROS.md` (cópia; o vigente é o do Project "GROS" no claude.ai) |
| o que o Gustavo já decidiu (não rediscuta) e o que espera resposta dele | `docs/DECISOES.md` |
| decisões técnicas e como foram provadas | `docs/adr/` |

O dono é o Gustavo. Ele não lê código: decide, aprova telas e testa por checklist. Fale com ele em português do
Brasil, informal e direto: o que mudou na prática, o que ele precisa fazer. Decisão vai como "opção A ou B,
recomendo A porque…". O que fica no repositório (código, docs, commits) também é em português.

## Como uma sessão anda

- Comece lendo `STATUS.md` (confira com `git log` e `git branch --no-merged`: ele pode estar atrás do git) e termine
  atualizando-o. Separe o que foi testado do que só foi escrito.
- Decisão relevante vira ADR curto em `docs/adr/`, com o próximo número livre.
- Build, ISO e teste em VM levam de minutos a horas: rode em segundo plano e espere o aviso.
- "Pronto" quer dizer `make teste` verde no Linux (GitHub ou forja), no commit final, mais a prova do que mudou. O que não deu para
  testar, diga que não foi testado.

| Mudou | Prova, além do `make teste` |
|---|---|
| pacote ou `metapacotes.ini` | `make lint`, `sudo make fumaca`, `sudo make checar` e a `fumaca-<parte>` dele, se existir |
| cor, logo, tela | `make galeria` e o ok do Gustavo nas imagens |
| ISO, boot, instalador, snapshot | ISO remontada desde a primeira etapa mexida; em VM, `testar-iso.py` (uefi, uefi com `--secureboot` e bios), `instalar-iso.py` e, se mexeu em GRUB ou snapshot, `testar-rollback.py` |
| classificador, hooks, nível do agente | `sudo make fumaca-agente` e VM |

## Regras fixas

O código e os ADRs citam estes números, que não são os do plano 9.2 (lá a ordem é outra): não renumere.

1. Nada entra na `main` sem a CI verde. O trabalho fica em ramos até o PR.
2. Tema nunca é editado à mão: muda-se o token em `distro.conf` e roda `make tema`.
3. Nenhuma otimização fica sem número do `gros bench` antes/depois.
4. Segredos: o Gustavo cria e cola; ficam nos Secrets do GitHub ou no cofre dele, nunca no repositório. A IA não
   manipula credenciais (senha, token, chave privada, login). A chave SSH da forja e chaves de teste geradas dentro do
   laboratório não são credenciais dele.
5. Mudança em boot, disco, instalador ou travas do agente só está pronta depois de teste em VM do laboratório
   (`gros-lab-*`; a forja não conta).
6. Ferramenta nova do `gros-mcp` nasce com esquema, teste, classificação de risco e entrada em `docs/gros-mcp.md`
   (gerado por `make mcp-doc`).
7. Commits pequenos, mensagens em português; o PR diz o que muda no teste do Gustavo.
8. Nada do GROS vai para hardware real, nem em sessão ao vivo, antes do Portão de Instalação Real (plano 9.7). Ele está
   fechado até o `STATUS.md` registrar os 10 critérios cumpridos e o ok do Gustavo.
9. A IA nunca escreve em disco, partição ou pendrive reais. Gravar pendrive é ação do Gustavo.
10. Nenhum pacote `gros-*` compilado com `-march=native` nem `x86-64-v3`: o note B não tem AVX2.

## O que dá para fazer sem pedir (plano 9.4 e 9.5)

- **Sem pedir, dentro do laboratório e da cota dele:** criar, clonar, pausar e destruir VMs de teste (`gros-lab-*`) e
  chroots da forja; ligar e desligar a forja; baixar imagens base e pacotes; compilar; montar a ISO e instalá-la em VM;
  rodar testes, `gros bench` e capturas. No git: commitar e juntar ramos de trabalho entre si. Recriar a `gros-forja`
  pede aviso antes: ela guarda dias de build.
- **É do Gustavo:** o ok para cada merge na `main` (ciclo do plano 9.3: ramo, PR, CI, ok dele, merge; criar o repositório e mandar
  código para ele o Gustavo autorizou em 22/12/2026); chaves e logins; palavra final em logo, papel de parede e telas; ler e
  aceitar a tela de riscos; afrouxar uma trava do agente; preparar o Windows; liberar um USB para a VM; tudo que toca
  hardware real. Se ele pedir algo desta lista, diga o que falta e entregue os comandos prontos para ele rodar.
- **Barrado sempre:** escrever em disco, partição ou pendrive reais do PC (`/dev/…`, `\\.\PhysicalDrive…`, `diskpart`, VMDK
  ligado a disco físico); mexer no bootloader ou no firmware dele; contêiner com `--privileged`; montar `/`, o `C:\` ou a pasta
  pessoal dentro de VM ou contêiner (pasta compartilhada do VirtualBox inclusive); ler arquivos pessoais, chaves SSH ou
  credenciais dele; publicar fora do `gros-os`.
- O `gros-os` é **público** (22/12/2026): nada pessoal do Gustavo em código, commit, nome de arquivo ou saída de comando, e nada
  que não se possa redistribuir (ISO, `.deb` de fornecedor). O código vai sem a história antiga (`docs/COMO-CONTINUAR.md`).

## Onde cada coisa roda

O PC A é Windows, sem WSL. Aqui só se edita, usa git e dirige as máquinas: não há `make` nem `dpkg`. Discos, ISOs, relatórios e
worktrees ficam em `D:/gros-lab`. Tudo que é Linux roda num destes lugares:

| Lugar | Serve para | Cuidado |
|---|---|---|
| máquina do **GitHub**, pela ponte (`forja/LEIA-ME.md`) | suíte, lint, fumaças, chroot, tela virtual, compilação, VM em QEMU (ADR 0051) | a saída é pública; o gcc de lá gera x86-64-v3: compile dentro do chroot (`make ros-deb-limpo`) |
| **forja**, uma VM VirtualBox (ADR 0006) | ISO que fica no PC e o que usa artefato compilado em `/srv/gros-lab` | 3 GB de RAM: fica guardada enquanto o Gustavo usa o PC |
| VM de teste `gros-lab-*` | boot, instalação, rollback e agente no VirtualBox | uma por vez |

```
python -u forja/ponte.py rodar HEAD 'make teste' --id NOME --limite 40    # o commit desta pasta, numa Ubuntu 26.04 limpa
python lab/classificar-no-windows.py --suite      # a suíte do piso em 2 s, sem Linux; ou a classe de cada 'comando'
python lab/vbox/forja.py ligar                    # espera o SSH; também desligar, estado, pausar "motivo" e retomar
bash lab/vbox/forja.sh rodar DIR 'make teste'     # leva o commit desta pasta para ~/DIR na forja e roda lá (~2 min)
bash lab/vbox/forja.sh enviar DIR                 # só leva o commit
bash lab/vbox/forja.sh ssh 'comando'
bash lab/vbox/forja.sh iso lite --refazer gros    # monta a ISO e traz conferida para D:/gros-lab/iso (horas)
python lab/vbox/testar-iso.py ISO --firmware uefi --ram 4096 --cpus 2             # boot, checagens e capturas
python lab/vbox/instalar-iso.py ISO --nome inst --manter --ram 4096 --cpus 2      # instala pelo Calamares e confere
python lab/vbox/testar-rollback.py inst           # quebra a VM instalada de propósito e volta pelo GRUB
python lab/vbox/vm.py listar                      # criar, ligar, shell pela serial, tela, clicar, teclas
```

- A ponte e o `forja.sh` mandam o commit da pasta em que você está: rode de dentro da sua worktree. O que não foi commitado
  fica fora do teste. Na forja, confira a linha `forja: ~/DIR em <commit>`; a sessão principal usa DIR = `gros-os`.
- Parta o que é lento em pedidos independentes, cada um com o seu `--id`, e dispare todos ao mesmo tempo em segundo plano.
- Arquivo criado no Windows entra no git sem bit de execução: `git update-index --chmod=+x <arquivo>`.
- Enquanto desenvolve, rode só os testes do que mudou (`python3 -m pytest -q tests/test_x.py`, com `make tema &&` antes
  se mexeu no tema); a suíte inteira fica para o commit final.
- Na forja, `rodar` tem poucas vagas, divididas entre os agentes. Tarefa pesada vai por `enviar` e depois `ssh`, em segundo plano,
  com `sudo flock /srv/gros-lab/pesado.lock` na frente (ISO, chroot, compilação; duas por vez) ou `sim.lock` (simulação).
- O Gustavo usa o PC ao mesmo tempo. A cota do laboratório inteiro é de 8 GB de RAM, metade das threads e 150 GB de disco
  (`lab/lab.conf`), e o `vm.py` recusa, com a conta na mensagem, a VM que passe dela: a forja com 3 GB e uma VM de teste por
  vez (4 GB para instalar, 3 GB para só dar boot). A cota não sabe o que o Gustavo tem aberto: antes de ligar uma VM, veja
  `(Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory).AvailableMBytes`: tem de cobrir a RAM dela e sobrar 1 GB. Se não
  der, a sessão principal congela a forja com `pausar` (o `forja.sh` dos agentes espera e continua no `retomar`) ou pede para
  ele fechar programas; não feche por conta própria.

## Vários agentes ao mesmo tempo

Cada agente tem um ramo e uma worktree, criados no repositório do disco D: o `.git` desta pasta está no OneDrive, que
sincroniza cada gravação. Pasta temporária, só `D:/gros-lab/tmp-<id>`: o rascunho da sessão é o mesmo para todos.

```
git -C D:/gros-lab/git/gros-os.git fetch casa RAMO:RAMO                   # traz a base desta pasta
git -C D:/gros-lab/git/gros-os.git worktree add D:/gros-lab/wt/<id> -b <id> RAMO
git fetch D:/gros-lab/git/gros-os.git <id>:<id>                           # aqui, para juntar o que ficou pronto
```

Até uns 20 agentes de cada vez: com 34, o processador do PC foi a 100%. No GitHub já rodaram 36 máquinas juntas, sem fila. Só a
sessão principal mexe nesta pasta, junta ramos, escreve o `STATUS.md` e dá número de ADR (o do agente nasce `XXXX-assunto.md`). Para dois agentes não
disputarem o mesmo arquivo, use os pontos de extensão:

| Para acrescentar | Crie |
|---|---|
| programa que existe no Ubuntu, no Flathub ou num fornecedor já ligado | uma linha em `packages/metapacotes.ini` (o cabeçalho explica os campos; veja antes se já não está lá) |
| programa de terceiro fora deles | `externos/<nome>/receita.ini` e o nome no campo `externo` do `metapacotes.ini` |
| pacote nosso | `packages/<nome>/` (`control`, `raiz/`, scripts e, se gera arquivo, `montar`) e o nome nas `metas` da edição |
| subcomando do `gros` | `tools/gros/cli/<nome>.py` com `registrar(sub, gros)`; opção que recebe caminho entra em `GROS_ARQUIVOS` do classificador |
| ferramenta do agente | função em `agent/mcp/gros_mcp/ferramentas/<área>.py`, classe em `MCP_GROS` do classificador, caso em `perigosos.txt`, `make mcp-doc` |
| passo da ISO | `iso/ganchos/<etapa>-NN-nome.sh` (ver `iso/ganchos/LEIA-ME.md`) |

O classificador e o `perigosos.txt` ficam com um agente por vez.

## Mapa

| Pasta | O que tem |
|---|---|
| `distro.conf` | fonte única: nome, versão, cores, fontes |
| `packages/` | um diretório por `.deb`, montado por `tools/build-deb.sh`; `metapacotes.ini` vira os metapacotes |
| `tools/gros/` | CLI do sistema: `gros` e os módulos de `cli/` (Python, só biblioteca padrão) |
| `agent/` | operador: `classificar.py` (portão), `hooks/`, `mcp/`, `rotinas/`, `skills/`, `agents/`, `managed/` |
| `theme/` | `distro.conf` → cores, Plymouth, GRUB, SDDM, temas globais, papel de parede |
| `ros/perfis/`, `tools/ros-deb/` | perfis leves do Nav2 e do Gazebo; drivers ROS que compilamos |
| `mime/`, `externos/` | tipos de arquivo e corpus de teste; receitas de programas de terceiros |
| `iso/` | receita da ISO (`construir.sh`), ganchos, Calamares, menu de boot |
| `lab/`, `forja/` | `lab/vbox/` dirige as VMs, `lab.conf` tem cota e perfis; `forja/` tem os scripts que rodam na forja |
| `tests/` | pytest, `perigosos.txt` e as fumaças em chroot |

Os alvos do `Makefile` estão comentados nele. `make fumaca` instala só `gros-core`, `gros-theme` e `gros-agent`; cada
outra parte tem a sua `fumaca-<parte>`.

## Travas do agente (piso fixo)

`agent/classificar.py` e `tests/perigosos.txt` são o piso de segurança do sistema instalado (plano 5.4 e 5.6): valem em
qualquer nível de autonomia. Mudança neles, em `agent/hooks/`, no nível de autonomia ou no `managed-settings.d` pede caso
novo em `perigosos.txt`, suíte verde no Linux, VM (regra 5) e, na mensagem do commit, o que passou a ser permitido ou
negado. Na dúvida, o classificador nega.

Apertar, faça sem pedir. Afrouxar ou tirar caso é decisão do Gustavo: leve o risco em uma frase e a saída que não mexe
na trava (ele mesmo roda no terminal, onde nada é barrado, ou libera uma vez com `gros agent liberar`).
