# Forja

A forja é o Linux onde o GROS é compilado e testado. No PC A ela é uma **VM do VirtualBox** chamada `gros-forja`, com
Ubuntu 26.04 (ADR [0006](../docs/adr/0006-forja-e-laboratorio-no-virtualbox.md)). Ela só enxerga a internet e o próprio
disco virtual: nada do Windows é montado lá dentro, e o código entra por `git push`.

O Claude que constrói o GROS roda **no Windows**, fora da forja. Ele edita os arquivos, usa o git e dirige o VirtualBox.
**`make teste` só vale rodado num Linux**, ou seja, na forja: no Windows não há `make`, e a trava do agente erra os
caminhos. Quem segura esse Claude hoje é só o `CLAUDE.md`, que é instrução e não trava. A proposta de trava está em
[`docs/propostas/claude-settings-construcao.md`](../docs/propostas/claude-settings-construcao.md) (decisões 50 e 51).

## Criar a forja (uma vez)

Precisa de VirtualBox 7, Python 3, Git Bash e `pip install pycdlib`. Se a `gros-forja` já existe, **não recrie sem avisar
o Gustavo**: ela guarda dias de compilação.

```
python lab/vbox/forja.py criar       # baixa o Ubuntu, confere e cria a VM
python lab/vbox/forja.py ligar       # liga sem janela e espera responder
python lab/vbox/forja.py preparar    # instala as ferramentas (forja/preparar-vm.sh)
```

## Usar

```
python lab/vbox/forja.py ligar | desligar | estado
bash lab/vbox/forja.sh rodar DIR 'make teste'    # leva o commit desta pasta para ~/DIR e roda lá
bash lab/vbox/forja.sh enviar DIR                # só leva o commit
bash lab/vbox/forja.sh ssh 'comando'
bash lab/vbox/forja.sh baixar ORIGEM DESTINO     # traz um arquivo para o Windows
bash lab/vbox/forja.sh iso lite --refazer gros   # monta a ISO e traz conferida (horas)
```

- Só vai o que está **commitado**. Confira a linha `forja: ~/DIR em <commit>`.
- Cada agente usa o seu `DIR`, para um não pisar no trabalho do outro.

### A fila

- `rodar` passa por uma fila com poucas vagas (`forja/vaga.sh`); os outros esperam a vez.
- Tarefa pesada (ISO, chroot, compilação) vai por `enviar` e depois `ssh`, com `sudo flock /srv/gros-lab/pesado.lock` na
  frente. São duas por vez (`/srv/gros-lab/pesado.vagas`), por ordem de chegada: na forja, o `flock` é o nosso
  (`forja/flock`). Simulação usa `/srv/gros-lab/sim.lock`, uma por vez.
- A mensagem "forja congelada" quer dizer que a memória foi emprestada para testar uma VM (`forja.py pausar`). O comando
  espera sozinho e continua quando a forja volta (`forja.py retomar`).

### A ponte com o GitHub

A suíte leva uns 9 minutos na forja com a fila cheia e pouco mais de 1 numa máquina do GitHub, que é o mesmo Ubuntu 26.04.
Com a ponte ligada, rodam lá e a resposta volta para o mesmo terminal:

- `make teste` e `make lint`;
- fumaça simples pedida pela fila pesada, como `sudo flock /srv/gros-lab/pesado.lock make fumaca-agente` (nem entra na
  fila). Script próprio, caminho da forja ou `>` no meio da linha continuam rodando na forja, e também as fumaças que usam
  `.deb` compilado aqui (`fumaca-pydata`, `fumaca-externos`, `fumaca-ros-deb`): `dist/` não vai no commit.

```
python forja/ponte.py servir                       # no Windows; fica atendendo a forja enquanto estiver aberto
python forja/ponte.py rodar HEAD 'make fumaca'     # um comando qualquer, num commit, sem passar pela forja
python forja/ponte.py minutos                      # quanto da cota do mês já foi
python forja/ponte.py guardar-preparo              # refaz os .deb e o Ubuntu limpo que as máquinas de lá usam
```

- Só vai o que está commitado. O commit sobe para um ramo de passagem (`alvo/…`), apagado no fim; a `main` não é tocada.
- O repositório privado tem 2.000 minutos grátis por mês. A ponte para sozinha em 1.200 (`GROS_PONTE_TETO`), e aí tudo
  volta a rodar na forja.
- Com `GROS_AQUI=1` na frente, roda na forja mesmo com a ponte ligada, a não ser que a sessão principal tenha deixado um
  recado em `/srv/gros-lab/ponte/liberada` (forja lotada): aí vai ao GitHub e mostra o recado. `GROS_AQUI=vm` roda sempre
  na forja. Sem ponte, é sempre na forja.
- O que passa fica guardado pela árvore de arquivos: pedir de novo o mesmo commit só mostra a resposta.
- Nenhuma senha passa por ela: usa o login do `git` e do `gh` que já estão neste PC.
- Um pedido só consulta o GitHub por todos, a cada 12 s (`D:/gros-lab/ponte/corridas-*.json`), e arquivo que já passou no filtro
  não é lido de novo (`limpos-*.txt`, um por versão do `pessoal.txt`). Sem isso, quarenta pedidos juntos ocupavam o PC inteiro.
- O que depende da nossa máquina (`/srv/gros-lab`, artefatos compilados) não existe lá.
- `--traz ARQUIVO` guarda o que o comando fez num release privado, `ponte-<id>`. Com `--baixar PASTA` ele vem para o PC e o
  release é apagado.

### Testes de VM no GitHub

Os roteiros de `lab/vbox` rodam também lá, em QEMU com KVM, vários ao mesmo tempo e sem gastar memória do PC (ADR
[0051](../docs/adr/0051-vm-de-teste-no-github.md)):

```
python -u lab/qemu/nuvem.py --montar uefi sb bios instalar agente --id a      # umas 3 horas: rode em segundo plano
python -u lab/qemu/nuvem.py --montar tela sistema --id b                      # outra máquina, ao mesmo tempo
python -u lab/qemu/nuvem.py --montar 'mcp=instalar-iso.py ISO --nome inst --manter; caso-mcp.py --vm inst --saida SAIDA/mcp'
```

- `--montar` monta a ISO Full do commit na máquina e roda os casos nela, em ordem. A ISO nunca sai de lá, porque leva programa
  fechado: só voltam relatórios, capturas e logs.
- Um roteiro que falha não para os outros. Cada um parte da VM como a instalação a deixou.
- `uefi`, `sb` e `bios` dão boot; `instalar` instala, reinicia no disco, quebra e desfaz; `agente`, `tela` e `sistema` usam a VM
  instalada; `fraca` (4 GB, com Secure Boot) e `antiga` (BIOS, sem AVX2) instalam cada uma a sua. Os roteiros de cada caso estão
  no começo do `lab/qemu/nuvem.py`.
- Chega tudo em `D:/gros-lab/relatorios/<data>-nuvem/montada/`: comece pelo `resumo.md` e pelo `montagem.md` (tempos, tamanho e o
  que foi cortado). A saída só aparece quando a máquina termina.
- `--rapida` comprime pouco a ISO. Serve para achar defeito mais cedo, não para medir tamanho nem tempo de boot.
- Cada pedido ocupa uma das 20 máquinas por horas, com limite de 6: mais de dois ao mesmo tempo tira a vez dos outros.
- `--iso RELEASE` usa uma ISO já pronta de um release, uma máquina por caso. Só em repositório privado.
- Num Linux com KVM os mesmos roteiros rodam direto (`python3 lab/vbox/testar-iso.py ISO`): eles escolhem o
  `lab/qemu/vm.py` sozinhos, e `GROS_LAB_VM=vbox|qemu` manda.

**Espelho público.** Num repositório público as máquinas do GitHub não gastam cota. Para a ponte usar um, ponha `dono/nome` em
`D:/gros-lab/ponte/espelho`; para voltar ao privado, apague o arquivo. Vale a partir do pedido seguinte.

- Vai só o código de um commit, sem história e sem autor. As linhas que casam com `D:/gros-lab/ponte/pessoal.txt` (uma
  expressão regular por linha) saem dos documentos; se aparecerem fora de um `.md`, o pedido é recusado.
- A saída dos comandos e o que voltar por `--traz` também ficam públicos. ISO, `.deb` e disco de VM são recusados: levam
  programa que não podemos distribuir. Não os esconda num `.tar`. A exceção é o `.deb` de programa livre compilado lá mesmo
  (o QCAD), com `GROS_PONTE_DEB_LIVRE=1`.
- Criar o repositório e torná-lo público é decisão do dono, a cada vez.
- `python forja/ponte.py publicar COMMIT RAMO "mensagem"` põe o código num ramo do repositório público, para abrir o PR. Vai um
  commit só, em cima do que já está lá, com o endereço que o GitHub dá para não expor e-mail: a nossa história fica aqui e no
  privado. A `main` ele recusa.

### Variáveis

| Variável | Para quê | Padrão |
|---|---|---|
| `GROS_LAB` | pasta do laboratório: discos, ISOs, chaves de teste, relatórios | `D:/gros-lab` |
| `GROS_FORJA_VM` | nome da VM | `gros-forja` |
| `GROS_FORJA_RAM` | memória, em MB | a do `lab/lab.conf` |
| `GROS_FORJA_CPUS` | processadores | os do `lab/lab.conf` |
| `GROS_FORJA_DISCO` | tamanho máximo do disco, em GB | o do `lab/lab.conf` |
| `GROS_FORJA_SSH` | porta do SSH no Windows | `2222` |
| `GROS_JANELA` | `minha`: passa mesmo com a forja congelada (só para quem congelou) | vazio |
| `GROS_VAGAS` | quantos `rodar` ao mesmo tempo, lido dentro da forja | o número em `/srv/gros-lab/vagas`, ou `2` |
| `GROS_TESTE_PARALELO` | quantos arquivos de teste o `make teste` roda juntos, dentro da forja | `3` |
| `GROS_PESADO_TRAVA` | arquivo da fila pesada, dentro da forja | `/srv/gros-lab/pesado.lock` |
| `GROS_PESADO_URGENTE` | `1`: pega a próxima vaga pesada sem fila (só a sessão principal) | vazio |
| `GROS_AQUI` | `1` ou `vm`: suíte, lint e fumaça rodam na forja, e não no GitHub (diferença acima) | vazio |
| `GROS_PONTE_TETO` | minutos do GitHub que a ponte pode gastar por mês | `1200` |
| `GROS_PONTE_DEB_LIVRE` | `1`: um `.deb` de programa livre, compilado lá do código público, pode voltar pelo espelho | vazio |
| `GROS_TESTE_DE_NOVO` | `1`: roda a suíte ou o lint outra vez, mesmo que a mesma árvore já tenha passado | vazio |
| `GROS_COM_SYNC` | `1`: a tarefa pesada espera o disco a cada gravação, em vez de passar pelo `forja/sem-sync` | vazio |

## Alternativa: WSL2

Era a ideia original do plano (9.5.1) e serve para um PC que tenha WSL2 com virtualização aninhada. **Nunca foi executada**
e não é usada no PC A. Se um dia valer a pena:

1. Copie `forja/wslconfig` para `C:\Users\<você>\.wslconfig` (o nome começa com ponto).
2. No PowerShell: `wsl --install Ubuntu-26.04 --name GROS-Forja`, com um usuário só da forja.
3. Antes de levar qualquer coisa para dentro, copie o texto de `forja/wsl.conf` para `/etc/wsl.conf` da distro e rode
   `wsl --shutdown`. É isso que impede a forja de ver o `C:\` e de rodar programas do Windows.
4. Leve o repositório com `git clone` e rode `bash forja/preparar-forja.sh`. Ele confere o isolamento e diz se o KVM
   funciona.

Nada de chave SSH pessoal nem de token de empresa dentro da forja, em nenhuma das duas formas.
