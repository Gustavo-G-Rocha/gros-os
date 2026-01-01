# 05 — GROS no PC A de verdade

> **PARE. Só depois do Portão de Instalação Real.** Enquanto o `STATUS.md` não registrar os 10 critérios cumpridos e o
> seu ok, nada deste roteiro pode ser feito, nem a sessão ao vivo pelo pendrive. O portão é o roteiro
> `03-portao-de-instalacao-real.md`. Em 22/12/2026 ele está **fechado**.

**Onde:** no PC A (i5-10400, 16 GB, GTX 1650), edição Full.
**Quem faz:** você. A IA não grava pendrive, não mexe no disco do seu PC e não toca no Windows.
**Situação:** nada daqui foi testado em hardware real. Onde o texto diz "esperado", é o que o código promete.

São 3 degraus. **Cada um só começa quando o anterior terminou inteiro.** Deixe este roteiro aberto no celular: em
alguns passos o PC fica sem sistema na tela.

## Degrau 1 — Sessão ao vivo pelo pendrive

O disco não é tocado. É o jeito de descobrir problema de vídeo, som e Wi-Fi sem risco.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 1.1 | Confira o sha256 da ISO Full, como no passo A3 do [roteiro 01](01-instalar-iso-em-vm.md) | Igual ao esperado | Não grave. Peça a ISO de novo | [ ] |
| 1.2 | **Tire da tomada o HD externo de backup.** Espete um pendrive de 16 GB ou mais que possa ser apagado | Só o pendrive aparece como disco removível | Não siga com dois discos USB ligados | [ ] |
| 1.3 | Grave com o Rufus. Escolha o pendrive **conferindo nome e tamanho**, a ISO e, quando ele perguntar, **Gravar no modo Imagem DD** | "Pronto". O Windows pode dizer que precisa formatar o pendrive: **Cancelar** | Tamanho que não é o do pendrive: pare | [ ] |
| 1.4 | Se o BitLocker estiver ligado (roteiro 00), faça antes o passo 2.3 | A chave guardada fora do PC | Sem a chave, não reinicie pelo pendrive | [ ] |
| 1.5 | Reinicie apertando a tecla do menu de boot (F8, F11 ou F12, muda com a placa-mãe) e escolha o pendrive com **UEFI** na frente | O menu do GROS | Entrou no Windows: tente outra tecla. "Secure Boot violation": anote e pare | [ ] |
| 1.6 | Primeira entrada, Enter. Na janela de boas-vindas, **Experimentar** | A área de trabalho | Tela preta: reinicie e escolha a entrada **driver livre (nouveau)**; se não der, **modo gráfico seguro** | [ ] |
| 1.7 | Teste: Wi-Fi ou cabo, som, microfone, Bluetooth, teclado e resolução da tela | Tudo responde | Anote o que falhou. **Não** instale nada por cima | [ ] |
| 1.8 | No `konsole`: `gros doctor` e `gros hw gpu` | Nenhuma linha `[FALHA]`; a placa GTX 1650 aparece | Captura das duas respostas | [ ] |
| 1.9 | Desligue pelo menu, tire o pendrive e ligue | O Windows, igual a antes | Pediu a chave do BitLocker: digite a que você guardou | [ ] |

**Só siga se todos passaram.** Se vídeo, rede ou som falhou, me mande e espere: é mais fácil consertar antes.

## Degrau 2 — Backup e BitLocker

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 2.1 | Ligue o HD externo de 1 TB. Copie à mão, para uma pasta dele, os arquivos que você não pode perder | Você abre 3 deles **a partir do HD** e eles funcionam | Refaça a cópia | [ ] |
| 2.2 | **Painel de Controle**, **Backup e Restauração (Windows 7)**, **Criar uma imagem do sistema**, no HD externo | No fim, uma pasta `WindowsImageBackup` no HD | Falta de espaço: libere. Sem imagem, não siga | [ ] |
| 2.3 | Terminal (Administrador): `manage-bde -status`. Se a proteção estiver ligada, abra a sua conta Microsoft no celular, em "chaves de recuperação" | A chave de 48 números aparece no celular. **Guarde em papel ou no seu cofre. Não me mande** | Sem achar a chave, não siga: mudar o boot faz o Windows pedi-la | [ ] |
| 2.4 | Crie uma **unidade de recuperação** do Windows em **outro** pendrive | O assistente termina | Sem ela, consertar o Windows depois é bem mais difícil | [ ] |
| 2.5 | **Painel de Controle**, **Opções de Energia**, **Escolher a função dos botões de energia**: desmarque **Ligar inicialização rápida** | A caixa fica desmarcada depois de salvar | Clique antes em "Alterar configurações não disponíveis no momento" | [ ] |
| 2.6 | **Desligue o HD externo da tomada** e guarde | Ele não aparece mais no Explorador | Não instale com ele ligado: é a sua única cópia | [ ] |

## Degrau 3 — Dual-boot

É o passo com mais risco do roteiro. Este caminho **ainda não foi executado nem em VM**. O freio contra apagar o
Windows já existe e foi provado; o ensaio em VM ao lado de um Windows de mentira (`testar-dual-boot.py`) ainda não rodou:
**não faça antes de ele passar.**

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 3.1 | No Windows: botão direito no Iniciar, **Gerenciamento de Disco**, botão direito no **C:**, **Diminuir Volume**, `122880` MB | Um bloco preto **Não alocado** de uns 120 GB | Não deixa diminuir tanto: aceite até `112640` MB (110 GB). Com menos de 100 GB o instalador nem oferece o passo 3.5: pare e me diga | [ ] |
| 3.2 | Reinicie e entre no Windows **uma vez** | Ele abre normal | Pare aqui | [ ] |
| 3.3 | Fotografe a tela do **Gerenciamento de Disco** | Dá para ler nome e tamanho de cada bloco | Você vai comparar com o instalador | [ ] |
| 3.4 | Boot pelo pendrive (como em 1.5) e **Instalar o GROS**. Siga as telas do roteiro 01 até **Partições** | O SSD certo, com o espaço livre de uns 120 GB | Outro disco: **Cancelar** | [ ] |
| 3.5 | Escolha **Substituir uma partição** e clique **no bloco de espaço livre**. **Nunca** escolha **Formatar o disco**: ela apaga o Windows inteiro | O desenho do "depois" mantém todos os blocos do Windows, do mesmo tamanho | Um bloco do Windows sumiu do desenho: **Voltar** | [ ] |
| 3.6 | Leia o **Resumo** devagar e fotografe | Nenhuma partição do Windows ("Basic data partition", "Microsoft reserved", "Windows RE") aparece como apagada ou formatada | Apareceu alguma: **Cancelar**. Nada foi escrito ainda | [ ] |
| 3.7 | **Instalar**, **Instalar Agora** e esperar. Não desligue | **Concluir** | Fotografe o erro **antes** de fechar. O diário fica em `/root/.cache/calamares/session.log` | [ ] |
| 3.8 | Desligue, tire o pendrive e ligue | O menu do GROS e, depois, a tela de login | Entrou direto no Windows: escolha o GROS no menu de boot da placa-mãe | [ ] |
| 3.9 | Reinicie e entre no **Windows** | Ele abre | Não está no menu do GROS: use o menu de boot da placa-mãe e **Windows Boot Manager**. Não abre: vá para "Se o Windows não iniciar" | [ ] |
| 3.10 | De volta ao GROS, faça as partes E, F, G e H do roteiro 01 | Tudo ok | Anote os passos | [ ] |

## Depois de instalado — o que a VM não consegue provar

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 4.1 | `gros hw gpu` | Driver **nvidia** em uso e **modeset ligado** | Captura. O sistema funciona sem ele, só mais lento | [ ] |
| 4.2 | `mokutil --sb-state` | `SecureBoot enabled`, se estava ligado no Windows | Anote | [ ] |
| 4.3 | Use a sessão **Plasma (Wayland)** por uma hora: vídeo, navegador, duas janelas lado a lado, troca de tema | Sem tela piscando, sem janela preta | Anote o programa e a hora | [ ] |
| 4.4 | Num terminal comum: `gros sim tb3 --level 3` | O Gazebo abre com o robô e a imagem anda lisa | Rode `gros hw gpu --motor ogre` e tente de novo | [ ] |
| 4.5 | Suspenda pelo menu, espere 5 minutos e acorde. Repita 3 vezes | A tela volta em segundos, com som e rede | Não acordou: segure o botão de ligar. Anote em qual das 3 | [ ] |
| 4.6 | Som pela caixa e pelo fone, microfone, som pelo HDMI | Tudo sai | Anote qual | [ ] |
| 4.7 | Wi-Fi: conecte, baixe algo grande, reinicie | Reconecta sozinho | Anote | [ ] |
| 4.8 | Ligue um ESP32 ou Arduino e rode `gros doctor` | Na linha **seriais**, `ttyUSB0` ou `ttyACM0`. Em **grupos**, nada faltando | Troque o cabo: muitos só carregam | [ ] |
| 4.9 | Ligue o LiDAR (LD06 ou LD19) e rode `ls -l /dev/ldlidar` | Uma seta apontando para uma serial | Captura. O drive **nunca** foi testado com sensor de verdade | [ ] |
| 4.10 | `ros2 launch ldlidar_stl_ros2 ld19.launch.py` (ou `ld06.launch.py`), no perfil **GROS ROS** do Konsole. Em outro, `ros2 topic hz /scan` | Um número perto de 10 por segundo | Captura das duas janelas | [ ] |
| 4.11 | RealSense numa porta USB 3: `ros2 launch realsense2_camera rs_launch.py` | O nome da câmera e nenhum erro repetindo | Captura | [ ] |
| 4.12 | Feche tudo e rode `gros bench --perfil padrao --saida pca-normal.json` | "metas" com 4 ou mais, e o arquivo criado | Captura. Me mande o arquivo | [ ] |

## Fingindo ser o note B

Mede quanto o GROS aguenta numa máquina fraca, sem precisar do note.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 5.1 | Desligue. **Passe o cabo do monitor para a saída da placa-mãe**, não a da GTX | — | Sem isso a tela fica preta: a GTX é desligada de propósito neste modo | [ ] |
| 5.2 | Ligue e, no menu, escolha **GROS — simula PC B (8 GB, 4 CPUs, vídeo da placa-mãe)** | A tela de login | Tela preta: na BIOS, ligue o vídeo integrado ("iGPU Multi-Monitor" ou "IGFX"). Para sair, volte o cabo e escolha **GROS** | [ ] |
| 5.3 | `gros doctor` | Memória perto de 8 GB e 4 threads | Entrou no modo normal: repita o 5.2 | [ ] |
| 5.4 | `gros bench --perfil lite --saida pca-simula-b.json` | "metas" com 4 ou mais, e o arquivo criado | Captura. Me mande o arquivo | [ ] |
| 5.5 | Volte o cabo para a GTX e ligue pela entrada **GROS** | Tudo como antes | — | [ ] |

## Se o Windows não iniciar

Calma: na maioria das vezes ele está inteiro e só o menu mudou. Vá em ordem e pare no primeiro que resolver.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 6.1 | Ligue apertando a tecla do menu de boot e escolha **Windows Boot Manager** | O Windows | Siga | [ ] |
| 6.2 | Pediu a chave do BitLocker: digite a que você guardou no 2.3 | O Windows. Ele não pede de novo | Siga | [ ] |
| 6.3 | Ligue pela **unidade de recuperação** do 2.4: **Solução de Problemas**, **Opções Avançadas**, **Reparo de Inicialização** | O Windows, depois de reiniciar | Siga | [ ] |
| 6.4 | Pare de mexer e me chame com foto da tela e do 3.6. **Não formate nem reinstale nada** | — | — | [ ] |
| 6.5 | Último recurso: na unidade de recuperação, **Recuperação da Imagem do Sistema**, com o HD externo ligado. Volta tudo ao dia do backup e **apaga o GROS** | O Windows do dia do backup | — | [ ] |

## Registro

| Degrau | Data | Versão da ISO e sha256 (8 primeiros) | Passou? | O que falhou |
|---|---|---|---|---|
| 1 Sessão ao vivo | falta | | | |
| 2 Backup | falta | | | |
| 3 Dual-boot | falta | | | |
| Hardware real | falta | | | |
| Simula PC B | falta | | | |
