# Decisões que são suas

Gustavo: você respondeu as 54 em 22 e 23/12/2026. As respostas estão em "Já decididas" e valem mais que qualquer texto
antigo do projeto. Sobraram **duas novas, a 55 e a 56**. Responda com número e letra. Exemplo: `55A 56B`. A opção A é
sempre a que eu recomendo. O que você não responder segue como diz a coluna "Sem resposta".

- O número de uma decisão nunca muda. Decidida, a linha sai da tabela e vai para "Já decididas", no fim.
- Quer mudar uma das já decididas? Diga o número e o que prefere.
- A coluna "Onde" é para o Claude achar o assunto no repositório. Você pode ignorar.

## O agente e a segurança

| Nº | Pergunta | A (recomendo) | B | Por que A | Sem resposta | Onde |
|---|---|---|---|---|---|---|
| 55 | O Ubuntu impede o Claude de rodar comandos dentro da "cerca" que protege o seu projeto. Libero só para ele? | Libero só para o Claude | Fica como vem | Sem isso ele não roda comando nenhum nas pastas de projeto. O risco: um programa malicioso na sua conta poderia usar o mesmo caminho | O Claude não roda comando em pasta de projeto | `docs/adr/0020-perfis-do-claude.md` |
| 56 | Tarefa pedida pelo celular: o Claude enxerga as mesmas pastas de quando você está no PC? | Enxerga | Trabalha isolado, numa cópia | É o que se espera ao pedir "arruma o meu projeto" do sofá | Trabalha isolado, como hoje | `docs/adr/0029-remote-control.md` |

## Perguntas de resposta livre

| Nº | Pergunta | Resposta |
|---|---|---|
| L1 | Nome da conta no GitHub | Gustavo-G-Rocha |
| L2 | Impressora 3D | Elegoo Neptune 4 Pro, bico de 0,4 mm, filamento PLA |
| L3 | Bibliotecas de LoRa da Heltec | qualquer uma: vão a oficial da Heltec e a RadioLib |
| L4 | O que falta do dia a dia | "o que achar que precisa, tipo LibreOffice" |

## Já decididas

As de 09/11 e 16/11/2026 estão na seção 13.1 do `docs/PLANO_MESTRE_GROS.md`. "Como está": `feito` já é assim no código;
`falta` ainda não é, e diz qual pacote de trabalho (`kNN`) faz. Duas respostas valem para todas: **só existe a edição
Full** (a Lite acabou) e **o projeto RAS acabou** (nada de robô ou LiDAR de modelo específico).

| Nº | Resposta | Decisão | Data | Como está | Onde |
|---|---|---|---|---|---|
| 1 | A | Nos níveis 2 e 3, um conferente olha cada comando de `sudo` do lado do administrador antes de rodar | 22/12/2026, Gustavo | falta: k36, que só liga depois da prova em VM | `docs/adr/0003-portao-de-risco.md`, `docs/adr/0012-operacao-do-agente.md`, `agent/sudo-portao` |
| 2 | B | O sistema já nasce no nível 3, com o agente podendo quase tudo. O piso continua barrando | 22/12/2026, Gustavo | falta: k50 | `packages/gros-agent/postinst`, `docs/adr/0015-assistente-de-primeiro-boot.md` |
| 3 | A | O texto da tela de riscos do nível 3 está aprovado | 22/12/2026, Gustavo | feito | `docs/evidencias/boas-vindas/04-nivel-escuro.png` |
| 4 | B | No nível 3 o agente pode pôr um usuário em grupo que dá poder de administrador (`sudo`, `disk`) | 22/12/2026, Gustavo | falta: k47. Até lá, continua barrado | `agent/classificar.py` |
| 5 | A | O agente pode enviar arquivo para um programa que roda no próprio PC (`localhost`) | 22/12/2026, Gustavo | falta: k47. Até lá, continua barrado | `agent/classificar.py`, `tests/perigosos.txt` |
| 6 | A | O agente pode copiar arquivos do robô para o PC | 22/12/2026, Gustavo | falta: k47. Até lá, continua barrado | `agent/classificar.py`, `tests/perigosos.txt` |
| 7 | B | O agente pode mandar arquivos do PC para outra máquina da rede local, sem pedir liberação | 22/12/2026, Gustavo | falta: k47. Segredo continua barrado, e endereço fora da rede local também | `agent/classificar.py` |
| 8 | B | O Remote Control vem ligado | 22/12/2026, Gustavo | falta: k50 | `docs/adr/0015-assistente-de-primeiro-boot.md` |
| 9 | B | O Claude pode dirigir um navegador da família do Chrome instalado só para isso, separado do Firefox do dono | 22/12/2026, Gustavo | falta: k52 | `docs/spikes.md` (spike H), `packages/metapacotes.ini` |
| 10 | A | O agente pode mudar o `~/.bashrc` | 22/12/2026, Gustavo | feito. O k47 passa a olhar o que o `sed -i` escreve ali | `agent/classificar.py` |
| 11 | A | A atualização atrasada pode rodar de dia, com o PC parado e na tomada | 22/12/2026, Gustavo | feito | `packages/gros-agent/raiz/etc/gros/agent.conf`, `docs/adr/0012-operacao-do-agente.md` |
| 12 | B | A IA conduz a atualização semanal do começo ao fim. Sem internet ou sem login, vai o script fixo | 22/12/2026, Gustavo | falta: a prova em VM | `agent/rotinas/atualizacao-semanal`, `docs/adr/0012-operacao-do-agente.md` |
| 13 | B | A limpeza do ROS, a medição mensal e a explicação da IA rodam também na tela de login | 22/12/2026, Gustavo | falta: a prova em VM | `packages/gros-agent/raiz/usr/lib/systemd/user/gros-agent-higiene-ros.timer`, `docs/adr/0012-operacao-do-agente.md` |
| 14 | sua imagem | A logo é a imagem que o Gustavo escolheu (`gros-logo-A-v4`) | 22/12/2026, Gustavo | falta: k48 | `docs/adr/0053-marca-da-onca.md`, `theme/onca.py` |
| 15 | sua imagem | O papel de parede padrão é o `gros-escuro-A-v4`, também dele. Os outros 21 vão juntos, para a pessoa escolher | 22/12/2026, Gustavo | falta: k49 | `docs/adr/0053-marca-da-onca.md`, `theme/papel.py` |
| 16 | B | Tema claro: texto escuro em cima do laranja | 22/12/2026, Gustavo | falta: k53 | `distro.conf`, `docs/evidencias/contraste-do-tema.md` |
| 17 | B | Tema claro: contorno âmbar no campo selecionado | 22/12/2026, Gustavo | falta: k53 | `theme/gerar.py` |
| 18 | B | Cantos das janelas com 12 px | 22/12/2026, Gustavo | falta: k53 | `distro.conf` |
| 19 | A | Tela de login sempre escura | 22/12/2026, Gustavo | feito | `theme/modelos/sddm/Main.qml`, `docs/evidencias/galeria/sddm-escuro.png` |
| 20 | B | Tela de bloqueio só do GROS, que cai na do KDE se falhar | 22/12/2026, Gustavo | falta: k53 | `docs/adr/0008-identidade-visual.md` |
| 21 | B | Uma tela de abertura simples, com a marca, entre o login e a área de trabalho | 22/12/2026, Gustavo | feito. O k48 troca a marca. Se custar mais de 1 s na VM, sai | `docs/adr/0040-memoria-e-padroes-da-sessao.md`, `lab/vbox/caso-sessao.py` |
| 22 | A | Painel embaixo, flutuante, de 40 px | 22/12/2026, Gustavo | feito. Falta ver na VM (k29) | `docs/evidencias/galeria/layout-escuro.png` |
| 23 | B | O modo de compatibilidade de vídeo (XWayland) vale só nos ícones do menu | 22/12/2026, Gustavo | falta: k54 | `docs/adr/0010-modo-ros-e-wayland.md`, `packages/gros-core/raiz/etc/gros/ros.conf` |
| 24 | B | O `gros mode dev` sai | 22/12/2026, Gustavo | falta: k54 | `packages/gros-core/raiz/etc/gros/ros.conf`, `docs/adr/0010-modo-ros-e-wayland.md` |
| 25 | A | O nome `/dev/ldlidar` só existe onde o driver do LiDAR está instalado | 22/12/2026, Gustavo | feito | `packages/gros-core/raiz/usr/lib/udev/rules.d/61-gros-lidar.rules`, `docs/adr/0017-drivers-ros-compilados.md` |
| 26 | B | Os drivers do robô (LiDAR, câmera, controle) vêm na Full | 22/12/2026, Gustavo | feito | `packages/metapacotes.ini` |
| 27 | A | Só a câmera D435; a L515 fica de fora | 22/12/2026, Gustavo | feito | `packages/metapacotes.ini` |
| 28 | A | ROS mais antigo (Humble, Jazzy) só dentro de contêiner | 22/12/2026, Gustavo | feito | `docs/adr/0001-base-e-canais.md` |
| 29 | anulada | O projeto RAS acabou. Robô, LiDAR e placa são tratados como genéricos, sem modelo preferido | 22/12/2026, Gustavo | falta: k54 | `docs/PLANO_MESTRE_GROS.md` (Fase 7) |
| 30 | A | Thunderbird mensal | 22/12/2026, Gustavo | feito | `packages/metapacotes.ini`, `docs/adr/0007-repositorios-de-fornecedor.md` |
| 31 | A | mise para trocar a versão do Node por projeto | 22/12/2026, Gustavo | feito | `docs/adr/0016-programas-externos.md` |
| 32 | A | O Java mais antigo vai junto com o ProjectLibre | 22/12/2026, Gustavo | feito | `externos/projectlibre/receita.ini` |
| 33 | B | QCAD compilado numa máquina de 16 GB e incluído na Full | 22/12/2026, Gustavo | falta: k55 | `externos/qcad/receita.ini`, `docs/adr/0016-programas-externos.md` |
| 34 | B | Jogos e programas de periférico já vêm na Full | 22/12/2026, Gustavo | falta: k55 | `packages/metapacotes.ini` |
| 35 | B | YOLO e reconhecimento de voz (PyTorch) já vêm na Full | 22/12/2026, Gustavo | falta: k55 | `packages/metapacotes.ini`, `docs/PLANO_MESTRE_GROS.md` (13.2) |
| 36 | A | MIDI abre no VLC | 22/12/2026, Gustavo | feito | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 37 | A | G-code abre no visualizador do PrusaSlicer, com o OrcaSlicer no botão direito | 22/12/2026, Gustavo | feito | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 38 | A | GeoTIFF abre no visualizador de imagens, com o QGIS no botão direito | 22/12/2026, Gustavo | feito | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 39 | A | Dois cliques em ISO e IMG montam, só para leitura, e abrem a pasta | 22/12/2026, Gustavo | feito. Falta a prova em VM | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 40 | B | Pacote `.deb` abre no compactador, com "Instalar" no botão direito | 22/12/2026, Gustavo | falta: k57 | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 41 | A | Gravação do ROS (bag) abre no Foxglove do navegador | 22/12/2026, Gustavo | falta: k57, que confere antes se o site pede conta para abrir arquivo do PC | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 42 | A | O GROS é de uso próprio, por enquanto | 22/12/2026, Gustavo | feito | `docs/PLANO_MESTRE_GROS.md` (14) |
| 43 | A | O repositório `gros-os` é público | 22/12/2026, Gustavo | feito | `docs/adr/0018-repositorio-apt-e-hospedagem.md` |
| 44 | B | O e-mail continua no histórico | 22/12/2026, Gustavo | feito | `docs/COMO-CONTINUAR.md` |
| 45 | A | Licença GPL, versão 3 ou mais nova | 22/12/2026, Gustavo | feito | `tools/build-deb.sh` |
| 46 | A | O e-mail dos pacotes é o endereço anônimo da conta do GitHub | 22/12/2026, Gustavo | feito | `distro.conf` |
| 47 | anulada em 23/12 | As atualizações do GROS ficam locais, no próprio PC. Nada é hospedado fora dele | 23/12/2026, Gustavo | falta: k56 | `docs/adr/0018-repositorio-apt-e-hospedagem.md` |
| 48 | anulada em 23/12 | Os programas de terceiros também vêm do repositório local, e da ISO | 23/12/2026, Gustavo | falta: k56 | `docs/adr/0018-repositorio-apt-e-hospedagem.md`, `docs/adr/0016-programas-externos.md` |
| 49 | A | As ISOs ficam no PC, com cópia no HD externo | 22/12/2026, Gustavo | feito. A cópia no HD é o Gustavo quem faz | `docs/adr/0018-repositorio-apt-e-hospedagem.md` |
| 50 | B | A trava proposta para o Claude que constrói o GROS no Windows não é ligada | 22/12/2026, Gustavo | feito | `docs/propostas/claude-settings-construcao.md` |
| 51 | A | Esse Claude passa a rodar numa conta do Windows só para a construção | 22/12/2026, Gustavo | falta: o Gustavo criar a conta | `docs/propostas/claude-settings-construcao.md` |
| 52 | A | O note B só é decidido depois do PC A. Sem a edição Lite, ele entra só se a Full couber nele | 22/12/2026, Gustavo | vale na Fase 8b | `docs/PLANO_MESTRE_GROS.md` (13.2) |
| 53 | A | `.bin` e `.elf` abrem no Okteta, só pelo fim do nome | 22/12/2026, Gustavo | feito. Falta a prova em VM | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
| 54 | A | Chave ou assinatura (`.asc`) abre no Kleopatra | 22/12/2026, Gustavo | feito. Falta a prova em VM | `docs/adr/0019-corpus-e-tipos-de-arquivo.md` |
