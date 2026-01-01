# 01 — Instalar o GROS numa máquina virtual

**Onde:** no seu PC, com o Windows ligado, dentro do VirtualBox. Nada aqui toca no seu disco nem no seu Windows.
**Tempo:** reserve 1h30 na primeira vez. Só a cópia dos arquivos leva uns 11 minutos.
**Para que serve:** é o portão da Fase 6. Ele passa quando você chega ao fim sem perguntar nada a ninguém. Se travou e
precisou perguntar, o roteiro falhou, não você: anote o passo e me mande.

Na coluna **Resultado**, troque o `[ ]` por `ok` ou escreva o que apareceu. Se preferir, só me diga "C5 falhou" e
mande a captura.

## O que já foi visto e o que falta

| Parte | Situação em 22/12/2026 |
|---|---|
| Menu da ISO, sessão ao vivo e telas do instalador (UEFI) | vistas em VM em 23/11/2026, numa ISO anterior à de hoje |
| Instalador em BIOS, e no modo Secure Boot | falta |
| Tudo depois de instalar (partes D a H) | falta: ninguém viu ainda. Os textos vêm do código, não de uma tela |
| Edição Full | falta: a ISO ainda não existe (chega com k05) |

## Os comandos da parte A

Abra a pasta `gros-os` no Explorador, clique com o botão direito num espaço vazio e escolha **Abrir no Terminal**.
Use a mesma janela do começo ao fim. Cada bloco: copiar, colar, Enter.

**Comando 1: escolher a ISO mais nova e calcular a "impressão digital" dela** (leva cerca de 1 minuto)

```powershell
$iso = (Get-ChildItem D:\gros-lab\iso\gros-lite-*.iso | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
$iso
(Get-FileHash $iso -Algorithm SHA256).Hash.ToLower()
```

Quem entrega a ISO preenche aqui, antes de te chamar:

- arquivo: `____________________`
- sha256 esperado: `____________________`

**Comando 2: criar a VM** (escolha **um** dos três; na primeira vez, o `chk-uefi`)

```powershell
python lab/vbox/vm.py criar chk-uefi --perfil a-normal --firmware uefi --ram 4096 --cpus 2 --iso $iso
```

```powershell
python lab/vbox/vm.py criar chk-sb --perfil a-normal --firmware uefi --secureboot --ram 4096 --cpus 2 --iso $iso
```

```powershell
python lab/vbox/vm.py criar chk-bios --perfil a-normal --firmware bios --ram 4096 --cpus 2 --iso $iso
```

Daqui para baixo o roteiro usa `chk-uefi`. Na segunda e na terceira vez, troque pelo nome que você criou.

## A. Preparar

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| A1 | Abra o Gerenciador de Tarefas (Ctrl+Shift+Esc), aba **Desempenho**, **Memória** | **Disponível** com 5 GB ou mais | Feche navegador e programas pesados. Se não bastar e nenhum Claude estiver trabalhando, rode `python lab/vbox/forja.py desligar` | [ ] |
| A2 | Rode o comando 1 | O caminho de um arquivo `.iso` e, embaixo, uma linha de 64 letras e números | Sem `.iso` na pasta: a ISO não foi entregue. Pare e me avise | [ ] |
| A3 | Compare a linha comprida com o **sha256 esperado** acima | As duas são iguais do começo ao fim | Diferentes: a cópia veio estragada. Não use. Espaço em branco no "esperado": me peça o número | [ ] |
| A4 | Rode o comando 2 | Uma linha que começa com `gros-lab-chk-uefi: 2 vCPU · 4096 MB · 64 GB · uefi` (no `chk-sb`, com `+ Secure Boot`; no `chk-bios`, com `bios`) | `já existe`: sobrou de outro teste. Se pode jogar fora, rode `python lab/vbox/vm.py destruir chk-uefi` e repita | [ ] |
| A5 | Abra o programa **Oracle VirtualBox** e dê dois cliques em **gros-lab-chk-uefi** | Abre uma janela nova, e nela o menu do GROS | Erro de memória: volte ao A1. Outro erro: captura da mensagem | [ ] |

Se o mouse ficar preso dentro da janela, aperte a tecla **Ctrl da direita** para soltar.

## B. Menu da ISO e sessão ao vivo

O menu espera 8 segundos e segue sozinho. Para ler com calma, clique na janela e aperte a **seta para baixo**.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| B1 | Leia o menu | As entradas da lista logo abaixo desta tabela | Tela preta por mais de 1 minuto: captura, e vá para "Se der errado" | [ ] |
| B2 | Deixe marcada a primeira, **experimentar ou instalar**, e aperte Enter | O logo do GROS e, em 2 a 4 minutos, a área de trabalho | Passou de 6 minutos: reinicie a VM e escolha **modo gráfico seguro** | [ ] |
| B3 | Espere a janela **Este é o GROS ao vivo** | Dois botões: **Experimentar** e **Instalar o GROS** | Use o ícone **Instalar o GROS** da área de trabalho e anote que a janela não abriu | [ ] |
| B4 | Olhe o ícone de rede, perto do relógio | Rede conectada | O PC está sem internet? Conecte. A instalação anda sem rede, mas a parte G precisa dela | [ ] |

As entradas do menu da ISO (o começo da primeira muda com a versão e a edição):

- `GROS 0.1.0 lite — experimentar ou instalar`
- `GROS — NVIDIA com o driver livre (nouveau), se o oficial falhar` (não use na VM)
- `GROS — modo gráfico seguro (se a tela ficar preta)`
- `GROS — tudo na RAM (libera o pendrive; precisa de 8 GB+)`
- `GROS — boot com mensagens (diagnóstico; tecla D)`
- `Configuração do firmware (UEFI)` (não aparece no `chk-bios`)

## C. O instalador, tela a tela

A janela se chama **Instalador GROS**. À esquerda fica a lista das etapas; embaixo, **Voltar**, **Próximo** e **Cancelar**.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| C1 | Clique em **Instalar o GROS**. Se ele perguntar o que fazer com o arquivo, escolha **Executar** | **Bem-vindo ao instalador**, em português (Brasil) | Outro idioma: troque na lista. Aviso de memória ou disco: captura | [ ] |
| C2 | **Próximo** | **Localização**: região America, área Sao Paulo | Escolha as duas nas listas | [ ] |
| C3 | **Próximo** | **Teclado**: Portuguese (Brazil). Escreva `ção @ /` no campo de teste | Saiu errado: escolha o seu teclado e teste de novo | [ ] |
| C4 | **Próximo** | **Partições**, com um disco só, **VBOX HARDDISK** de 64 GiB. Nada marcado e o **Próximo** apagado | Outro disco na lista: **pare**, não clique em nada e me avise | [ ] |
| C5 | Marque **Formatar o disco**. Aqui é o certo: o disco é um arquivo da VM, vazio. Deixe **Criptografar sistema** desmarcado | Embaixo, o desenho do "depois": uma partição **btrfs** quase do tamanho do disco (em UEFI, mais uma pequena, FAT32, de 300 MiB). O texto do desenho está escuro demais: é defeito conhecido | A opção não existe: captura | [ ] |
| C6 | **Próximo** | **Usuários**: nome, nome para entrar, nome do computador e senha duas vezes | Captura | [ ] |
| C7 | Invente um nome para entrar, em minúsculas e **diferente de** `gros`. Senha com **8 caracteres ou mais**; não use uma senha sua de verdade. Deixe desmarcado **Entrar automaticamente** | Um sinal verde ao lado de cada campo | O campo sem o sinal diz embaixo o que falta | [ ] |
| C8 | **Próximo** | **Resumo**: fuso, teclado e a frase que diz que vai limpar o disco **VBOX HARDDISK** | Fala de outro disco: **Voltar** e me avise. "Configure timezone para 1" é erro de tradução, sem efeito | [ ] |
| C9 | Clique em **Instalar** e, na pergunta, em **Instalar Agora** | A barra anda. Fica minutos em "Descompactando imagem 1/1": é normal, são uns 11 minutos | Parada no mesmo ponto por 30 minutos, ou janela de erro: vá para "Se der errado" **antes** de fechar | [ ] |
| C10 | Espere a última tela | **Concluir**, dizendo que o GROS foi instalado | Janela de erro: idem | [ ] |
| C11 | **Desmarque** a caixa de reiniciar agora e clique em **Concluir** | Volta para a área de trabalho | Se reiniciou sozinho e caiu de novo no menu da ISO, tudo bem: feche a janela da VM, escolha **Desligar a máquina** e vá para o D2 | [ ] |

## D. Tirar a ISO e ligar o sistema instalado

A VM sempre tenta o DVD antes do disco. Sem tirar a ISO, ela volta para o instalador.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| D1 | No menu do GROS (canto de baixo, à esquerda), **Desligar**. Se ele pedir para tirar a mídia, aperte Enter | A janela da VM fecha e o VirtualBox mostra **Desligada** | Depois de 3 minutos, feche a janela da VM e escolha **Desligar a máquina** | [ ] |
| D2 | No PowerShell: `python lab/vbox/vm.py iso chk-uefi nenhuma` | `ok` | Leia o nome da VM: é o que você criou no A4 | [ ] |
| D3 | No VirtualBox, dois cliques em **gros-lab-chk-uefi** | Um menu com **GROS**, **Snapshots do GROS**, **GROS — simula PC B** (o nome é maior) e **GROS — baixa latência**. Dura só 3 segundos | Voltou ao menu da ISO: refaça o D1 e o D2. "No bootable" ou tela de letras: captura | [ ] |
| D4 | Não mexa: ele escolhe **GROS** sozinho | A tela de login, com o seu usuário, em até 3 minutos | Passou de 6 minutos: captura, e vá para "Se der errado" | [ ] |
| D5 | Digite a senha e clique em **Entrar**. A **Sessão**, embaixo, fica em **Plasma (Wayland)** | A área de trabalho e a janela **Boas-vindas ao GROS** | Senha recusada: a tecla Caps Lock está ligada? Janela não abriu: menu, **Boas-vindas do GROS** | [ ] |

## E. Os 8 passos das Boas-vindas

Clique em **Começar**. Qualquer passo pode ser pulado, e nenhum é definitivo.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| E1 | **Aparência e máquina**: escolha **Claro** e **Modesta** (a VM tem 4 GB). **Avançar** | Depois do **Avançar**, as cores mudam em poucos segundos | Captura | [ ] |
| E2 | **Git e GitHub**: nome e e-mail inventados. **Não** clique no botão do GitHub: neste roteiro não há login. **Avançar** | Em **Login no GitHub**, a frase "O terminal roda gh auth login" e o botão **Entrar no GitHub (abre o terminal)**. Depois do **Avançar**, o próximo passo | E-mail recusado: confira se tem `@` e ponto. Botão do GitHub apagado: anote, faltou um programa na ISO | [ ] |
| E3 | **Conta Claude**: neste roteiro, **Pular**. O login fica para o roteiro 02 | Passa para o próximo | Captura | [ ] |
| E4 | **Quanto o Claude pode fazer sozinho?**: leia a tela, com **Controle total** (nível 3) já marcado. Clique em **Baixar para o nível 1 agora** e depois em **Avançar** | "O nível 3 já está ligado nesta máquina" no alto. O clique baixa **sem pedir senha**: a marca passa para **Consulta** e embaixo aparece "Hoje esta máquina está no nível" 1 | A tela já abriu no nível 1, com um aviso: copie o aviso, faltou uma trava. Pediu senha para baixar: captura | [ ] |
| E5 | **Remote Control e rotinas**: a caixa **Remote Control ligado** já vem marcada. Não mexa. **Avançar** | "Está ligado, esperando o login do Claude" | Caixa desmarcada: captura | [ ] |
| E6 | **Rede do ROS 2**: deixe o número sorteado e **Só esta máquina**. **Avançar** | Um número de 1 a 101 | Captura | [ ] |
| E7 | **Backup da pasta pessoal**: **Configurar depois**. **Avançar** | Ao lado de **Configurar depois**, a frase **nenhum backup por enquanto**. Embaixo, uma nota sobre o disco externo, a nuvem e o comando `gros backup` | Captura | [ ] |
| E8 | **Varredura do hardware**: espere terminar e leia as sugestões. Não instale nada. **Avançar** | A lista do computador e a frase "Máquina virtual" | "O gros doctor não rodou": captura | [ ] |
| E9 | Leia **Tudo pronto** e clique em **Concluir** | Um resumo sem nenhum "não deu certo". Os pulados aparecem como pulados | Anote qual passo não deu certo | [ ] |
| E10 | Reinicie pelo menu do GROS e entre de novo | As Boas-vindas **não** abrem desta vez, e as cores continuam claras | Abriram de novo: anote | [ ] |

## F. Dez conferências

Abra o terminal: menu do GROS, digite `konsole`, Enter. Os comandos vão nele.
Se o Windows roubar a tecla **Meta** (a do logo do Windows), clique dentro da VM e repita. Se ainda assim não for, mande
a tecla pelo PowerShell: `python lab/vbox/vm.py tecla chk-uefi meta+c`.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| F1 | `gros version` | `GROS` e o número da versão | Captura | [ ] |
| F2 | `gros doctor` | Uma lista **sem nenhuma linha** `[FALHA]`. `[AVISO]` de memória (4 GB) e "AVX2 NÃO" são esperados na VM | Captura da lista inteira | [ ] |
| F3 | `ls /sys/firmware/efi` | Em UEFI, uma lista de nomes. No `chk-bios`, "Arquivo ou diretório inexistente" | O contrário disso: a VM foi criada no modo errado. Refaça o A4 | [ ] |
| F4 | `mokutil --sb-state` | No `chk-sb`, `SecureBoot enabled`. No `chk-uefi`, `disabled`. No `chk-bios`, diz que não há suporte | No `chk-sb` deu `disabled`: anote, é falha | [ ] |
| F5 | `gros snapshot list` (pede a senha) | Uma tabela com a linha **GROS recém-instalado** | Captura | [ ] |
| F6 | `gros ros status` | O estado do ROS 2, com a versão `lyrical` | Captura | [ ] |
| F7 | Aperte **Meta+R** duas vezes, com uns 10 segundos entre elas | Aviso **Modo ROS ligado** e depois **Modo ROS desligado**. Pode pedir a senha | `gros mode status` no terminal, e captura | [ ] |
| F8 | Aperte **Meta+C** | Uma janela de terminal com o Claude pedindo login. Feche a janela | Captura | [ ] |
| F9 | Aperte **Meta+Shift+C** (o freio de emergência) e depois rode `gros agent status` | Aviso **GROS: agente parado** e, no terminal, `agente: PARADO (emergência)` | Captura | [ ] |
| F10 | `gros agent start` (pede a senha), depois `gros agent status` | O `status` diz `agente: nível 1` | Captura | [ ] |

## G. Instalar um programa e desfazer

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| G1 | `echo guardar > ~/meu-arquivo.txt` e depois `gros snapshot create antes do teste` | O número do snapshot criado: ____ | Captura | [ ] |
| G2 | `sudo apt update`, depois `sudo apt install cowsay` | Termina sem erro. `cowsay oi` desenha uma vaca | "Não foi possível localizar": sem internet na VM | [ ] |
| G3 | `sudo gros changes list` | No alto da lista, uma linha começando com `apt-`, com a hora de agora e o nome `cowsay`. Anote o código: ____ | Captura | [ ] |
| G4 | `sudo gros changes undo CODIGO`, trocando `CODIGO` pelo que você anotou. Leia e digite `SIM` | `pronto:` seguido do código e de `desfeito` | "não dá": captura da mensagem inteira | [ ] |
| G5 | `ls /usr/games/cowsay` | "Arquivo ou diretório inexistente" (ou "No such file or directory") | Ainda existe: captura | [ ] |

## H. Voltar no tempo pelo menu de boot

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| H1 | Instale de novo: `sudo apt install cowsay`. Depois `sudo reboot` | A VM reinicia | Desligue e ligue pelo VirtualBox | [ ] |
| H2 | Clique logo na janela e aperte a **seta para baixo** assim que o menu aparecer. São só 3 segundos | O menu fica parado | Passou direto: `sudo reboot` e tente de novo | [ ] |
| H3 | Escolha **Snapshots do GROS**, Enter. Na lista, a linha com **antes do teste**, Enter, e Enter outra vez se abrir mais uma lista | A tela de login | Captura. Para sair, reinicie a VM: ela volta ao normal sozinha | [ ] |
| H4 | Entre e rode `gros snapshot list` | A frase **Você está no snapshot**, com o número do G1 | Você entrou no sistema normal: volte ao H1, sem instalar de novo | [ ] |
| H5 | `ls /usr/games/cowsay` | "inexistente": o sistema é o de antes do programa | Captura | [ ] |
| H6 | `gros snapshot undo` e digite `SIM`. Isto faz do snapshot o seu sistema de vez | `Pronto: no próximo boot o sistema é o snapshot`, com o número | Captura | [ ] |
| H7 | `sudo reboot`, sem mexer no menu. Entre e rode `gros snapshot list` | A tabela, **sem** a frase "Você está no snapshot" | Captura | [ ] |
| H8 | `ls /usr/games/cowsay` e `cat ~/meu-arquivo.txt` | O programa não existe; o arquivo responde `guardar`. O sistema voltou e os seus arquivos ficaram | O arquivo sumiu: **é falha grave**, me avise | [ ] |

## I. Fechar

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| I1 | Desligue a VM pelo menu do GROS | **Desligada** no VirtualBox | Feche a janela, **Desligar a máquina** | [ ] |
| I2 | Preencha a linha dela no registro, lá embaixo | Uma linha com data e resultado | Me diga o resultado que eu preencho | [ ] |
| I3 | Só se deu tudo certo: `python lab/vbox/vm.py destruir chk-uefi` | `gros-lab-chk-uefi destruída` | Se algo falhou, **não** destrua: a VM é a prova | [ ] |

## Se der errado

Não precisa entender o erro. Me mande estas três coisas:

1. **O número do passo** (por exemplo, C9).
2. **A tela.** Com a VM ligada, no PowerShell: `python lab/vbox/vm.py tela chk-uefi`. Ele responde com o caminho da
   imagem, dentro de `D:\gros-lab\vms`.
3. **O diário da instalação**, se o problema foi na parte C ou D: na VM, abra o `konsole` e rode
   `sudo tail -n 60 /var/log/installer/calamares.log`. Se esse arquivo não existir (a instalação parou no meio), rode
   `sudo tail -n 60 /root/.cache/calamares/session.log`. Tire uma captura do que sair.

Deixe a VM como está. Pode fechar a janela com **Salvar o estado da máquina**: ela volta no mesmo ponto.

## Repetir e registrar

O portão pede as combinações abaixo. Na primeira de cada edição, faça tudo. Nas outras pode pular a parte E:
feche as Boas-vindas e siga.

Para a Full (chega com k05), troque `gros-lite-` por `gros-full-` no comando 1, e no comando 2 acrescente `--disco 128`
e use os nomes `chk-full-uefi`, `chk-full-sb` e `chk-full-bios`.

| Edição | Modo | Nome da VM | Data | sha256 da ISO (8 primeiros) | Passou? | Passos que falharam |
|---|---|---|---|---|---|---|
| Lite | UEFI | `chk-uefi` | falta | | | |
| Lite | UEFI com Secure Boot | `chk-sb` | falta | | | |
| Lite | BIOS | `chk-bios` | falta | | | |
| Full | UEFI | `chk-full-uefi` | falta | | | |
| Full | UEFI com Secure Boot | `chk-full-sb` | falta | | | |
| Full | BIOS | `chk-full-bios` | falta | | | |

**Precisou perguntar alguma coisa a alguém?** Passo e pergunta: ____________________
