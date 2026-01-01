# ADR 0019 — Corpus de arquivos, tipos MIME e ações do Dolphin

- **Data:** 23/11/2026, revisto em 22/12/2026 (WP 14 e pacote k27) · **Estado:** proposto (WP 14; plano mestre 8.3, 11 e Apêndice I; PIR item 6)

## Decisão

1. **Corpus gerado por código, quase todo.** `mime/corpus.py` + `mime/formatos.py` escrevem ~240 arquivos
   pequenos e válidos (um por tipo da tabela 8.3), só com a biblioteca padrão e sem data/hora dentro: a mesma
   versão do Python gera os mesmos bytes. Os 39 que exigem um programa de verdade (vídeo, áudio, AVIF, HEIC, JPEG XL, HDF5, discos
   qcow2/vdi/vhd, Office 97, SPSS, Stata, R, Parquet, RPM, MSI, FBX, ondas) são feitos **uma vez** num 26.04
   (`tests/corpus-chroot.sh --fixos`, ou `--fixos-faltando` para só os novos) e ficam em `mime/fixos/`, cada um < 50 KB (o que passa fica em `.xz`), com sha256 no `LEIA-ME.md`
   (o teste confere). Motivo: binário opaco no git só onde não há outro jeito; o resto se lê e se revisa.
   O VMDK é escrito à mão: o `qemu-img` arredonda o começo dos dados para 64 KiB e passaria do limite. Refazer
   os fixos muda bytes (os discos levam UUID ou data): refaça só quando mudar uma receita. Sem `mime/fixos` o
   `.deb` do `gros-mime` não monta; num sistema com um fixo faltando, o `checar-mime` avisa e segue.
2. **Pacote novo `gros-mime`** (o `gros-desktop` depende dele, então entra na Lite e na Full): os tipos
   MIME do GROS, os menus do Dolphin, os lançadores que abrem arquivo do ROS, o ajudante
   `/usr/lib/gros/mime/acao`, o corpus e o conferidor `checar-mime`. O `mimeapps.list` continua no
   `gros-desktop` (plano 8.3). Pacote separado para não depender do Plasma inteiro nos testes e para não
   brigar com o `montar` do `gros-desktop` que outro WP já usa.
3. **Nomes de tipo = os do shared-mime-info 2.4 do Ubuntu 26.04**, conferidos no XML de verdade, não de cabeça.
   O `mimeapps.list` antigo tinha `image/heic`, que no 26.04 é só apelido de `image/heif`; outros nomes que
   mudaram: AVI = `video/vnd.avi`, WAV = `audio/vnd.wave`, ISO = `application/vnd.efi.iso`,
   EXE = `application/x-msdownload`. O conferidor reprova apelido.
4. **Tipos do ROS** em `/usr/share/mime/packages/gros-ros.xml`: família `application/x-ros-bag`
   (o nome do Apêndice I; `.bag` do ROS 1) com `application/x-rosbag2-sqlite3` (`.db3`) e `application/x-mcap`
   como subtipos; `application/x-urdf+xml`, `application/x-xacro+xml`, `application/x-sdf+xml` (`.sdf` e
   `.world`), `application/x-rviz`, os três `launch` (Python/XML/YAML) e `application/x-pcd`. Pesos de glob
   medidos: no 26.04 o `*.py` vale **60**, então o `*.launch.py` precisa de 80; o `*.pcd` é Kodak Photo CD
   (peso 50) e o `*.sdf` é molécula no `chemical-mime-data` (que o MeshLab puxa, peso 50), então
   os nossos valem 60.
5. **`gros-arquivos.xml`**: tipos da 8.3 que **nenhum** pacote da Full define no 26.04 — STEP, IFC, FCStd,
   LAS/LAZ, draw.io e, desde o k27, mais 41 (Parquet, SPSS, Stata, BREP, firmware, discos...). Os nomes são os que os próprios aplicativos já declaram (FreeCAD: `model/step`; draw.io:
   `application/vnd.jgraph.mxfile`) ou os da IANA. Leva também o peso 60 do `*.stl`: o MeshLab e o PrusaSlicer
   trazem o mesmo glob como `application/sla`, com peso igual.
6. **Ações do Dolphin sem shell.** Cada menu chama `/usr/lib/gros/mime/acao <ação> %f`; o caminho vai sempre
   como um argumento separado. Onde é preciso o ambiente do ROS, o script do bash é fixo e o arquivo chega
   como `"$@"`; os launches do GROS leem o caminho de `GROS_ARQUIVO`. "Perguntar ao Claude sobre isto" abre o
   Claude **só com ferramentas de leitura** (ADR 0032), com o caminho escapado (controle e bidi viram
   `\uXXXX`) e o aviso de que o conteúdo é dado, não instrução; com o agente no nível 0 ou parado, não abre.
7. **Conferência em dois modos** (`tools/checar-mime.py`): `estatico` (CI) usa uma foto dos tipos do 26.04 +
   XMLs de **tudo que a Full puxa, dependências incluídas** (`mime/tipos-resolute.tsv`, porque a CI roda no 24.04;
   a lista dos pacotes está em `COM_TIPOS`, no `tests/corpus-chroot.sh`) e `mime/aplicativos.ini`
   (de onde vem cada `.desktop`, conferido no Contents-amd64 e no AppStream do Flathub); `sistema` roda no GROS
   instalado com o `xdg-mime` de verdade e, com `--abrir`, abre cada arquivo no programa padrão (evidência do
   item 6 do PIR).

8. **Tabela-verdade** (`mime/tabela-8.3.tsv`, pacote k27): uma linha por tipo do plano 8.3, com o programa do plano, o que abre
   no GROS, o motivo quando diferem e a exceção. O `tests/test_tabela_8_3.py` tira as extensões do próprio plano e reprova padrão,
   amostra ou motivo que falte, e exceção vencida. "sem programa" = ainda não abre; "sem amostra" = tem programa, falta arquivo de teste.
9. **Ações que abrem o que o programa não abria sozinho** (`acao`, pacote k27). Todas seguem a regra do item 6.
   - *Disco de VM* (qcow2, VDI, VMDK, VHD, VHDX, OVA): QEMU com `-snapshot`, sem rede e com o formato lido do conteúdo, nunca adivinhado
     pelo QEMU (um disco cru pode se passar por qcow2). Disco encadeado só abre se a base estiver na mesma pasta: um disco baixado não
     escolhe outro arquivo do PC. A OVA é lida no lugar, sem extrair.
   - *MBOX, MSG e PST*: viram `.eml` em `~/.cache/gros/email` (pasta 0700, apagada depois de 7 dias, na próxima conversão).
   - *ISO e IMG*: `udisksctl` monta só para leitura, sem senha, e o Dolphin abre; ao desmontar, o dispositivo é solto (`docs/DECISOES.md`, 39).
   - *MAT*: Octave com `load()` e o caminho em `GROS_ARQUIVO`; abrir direto faria o Octave executar o arquivo.
   - *HDF5*: ViTables com `--mode r` (o normal dele é edição). *Parquet e Feather*: VisiData.
   - *JAR*: o lançador do OpenJDK recusa arquivo sem permissão de execução e roda sem perguntar o que a tem; a ação sempre pergunta.
   - *DEB* ("Instalar com o apt") e *APK* ("Inspecionar aplicativo Android") ficam no botão direito. Sem tela para confirmar, nada roda.
   - *Netlist SPICE* abre no Kate: um netlist pode mandar o ngspice rodar comando. *Eagle, Altium e LTspice* (esquema): o `eeschema` não
     recebe esses arquivos na linha de comando; a ação mostra o menu Importar. *CAD fechado*: explica e sugere pedir STEP.
10. **CloudCompare do Flathub** no lugar do archive, que vem sem os leitores de PCD e E57.

## Notas que valem para quem mexer depois

- `*.asc` (texto, chave PGP, LTspice), `*.sch` (Eagle, KiCad antigo), `*.vhd` (VHDL, disco) e `*.ts` empatam de propósito: decide o conteúdo.
- O tipo genérico de executável continua sem padrão. BIN, ELF e UF2 abrem no Okteta só pela extensão (`application/x-gros-firmware`).
- As miniaturas do F3D usam nomes de tipo que o 26.04 não tem (`application/vnd.step`...): o `gros-mime` traz `.thumbnailer` com os certos.
- A prévia de Markdown do Kate é guardada por sessão do usuário, sem arquivo de sistema: entrou o `markdownpart` e o Okular no "Abrir com".

- Ordem de leitura (especificação mime-apps): `/etc/xdg/mimeapps.list` (nosso) vem antes de
  `/usr/share/applications/kde-mimeapps.list` (do `plasma-desktop`). Se o nosso padrão não estiver instalado
  (Lite), vale o do Plasma — é o reserva natural.
- O kservice trata `[Default Applications]` como associação: o padrão funciona mesmo quando o `.desktop` não
  lista o tipo (o `org.kde.okular.desktop`, por exemplo, só declara o tipo de arquivo do Okular; quem declara
  PDF são os `okularApplication_*.desktop`). O AppStream mostra quem declara o quê (coluna "Declara").
- Um pacote que entra como dependência pode mudar o nome de um tipo. O `gcr` (o Kleopatra o puxa pelo `gnome-keyring`) troca
  `application/x-x509-ca-cert` por `application/pkix-cert`: a lista de padrões leva os dois nomes, e o conferidor só
  aceita apelido com o nome canônico ao lado, no mesmo programa. `*.hdr` é `image/x-hdr`, do KDE Frameworks.
- O que vale na conferência é a sessão do Plasma (`kmimetypefinder`, o mesmo motor do Dolphin). Fora dela o
  `xdg-mime` usa o File::MimeInfo do Perl, que erra os empates de extensão (`.vhd`, `.obj`, `.gbr`, `.hex`, `.gpg`):
  esse relatório é informativo.
- Os menus do Dolphin são `.desktop` do formato do KDE (`Type=Service`); o `desktop-file-validate` reclama de
  todos (também dos do próprio KDE) e não serve para eles. Quem confere é o `tests/test_mime.py`.
- O menu do YAML não aparece em `.rviz`/`launch.yaml` por causa de `ExcludeServiceTypes`, a chave que o KIO 6
  conhece (`ExcludeMimeType` não existe nele e seria ignorada em silêncio), com a lista separada por **vírgula**.
  Se o menu aparecer a mais, o `acao` recusa o YAML que não é mapa, com mensagem.
- O PlotJuggler do ROS não fica no PATH do `setup.bash` (mora em `/opt/ros/<distro>/lib/plotjuggler/`): a ação usa
  `ros2 run plotjuggler plotjuggler`. O `.db3` precisa do plugin `plotjuggler-ros`, que o
  GROS compila (ADR 0049); sem ele a ação cai para "Informações do bag".
- Dois cliques não executam conteúdo do arquivo: launch e SDF abrem no Kate. Um `.sdf`/`.world` pode carregar
  plugin `.so` por caminho absoluto, então o Gazebo só abre pelo botão direito ou pelo "Abrir com".

## Como se prova que um arquivo abriu (k14, 22/12/2026)

- **O critério** (`mime/abrir.py`): uma janela nova com o nome do arquivo no título, lida do KWin por um script carregado
  pelo D-Bus e descarregado em seguida, sem diálogo de erro, por 2 s, e sem o processo sair com erro. Ficar de pé não
  prova: a conferência antiga aprovava um programa que só mostrava "erro ao abrir". A janela pode ser de outro processo
  (Kate, Okular e outros entregam o arquivo a quem já está aberto).
- **Exceções escritas** (`mime/abertura.ini`): quem não põe o nome no título tem critério próprio, com o motivo. Título de
  erro nunca vira exceção, e um teste cobra isso. Pergunta que só aparece na primeira vez é fechada pelo conferidor e anotada.
- **Recortes:** `--grupo` (os do corpus), `--edicao lite|full` (pelo pacote que traz o programa padrão) e
  `gros files programas --grupo <metapacote>`, que abre cada entrada de menu do metapacote, venha de .deb, Flatpak ou externo.
- **`--abrir` agora reprova:** antes saía 0 mesmo com programa que não abriu. O relatório tem de ser `.md`; ao lado saem
  `X.md.json` e `X.md.capturas/`. O nome do JSON é derivado, e assim nunca é um `settings.json` que o portão do agente não viu.
- **As capturas são do Spectacle:** é o programa que o KWin autoriza a fotografar a tela. Falha de captura fica no
  relatório e não reprova.
- **Fecha com jeito:** pede às janelas para fechar, de novo a cada 1,5 s, e só depois mata; processo que já existia não é
  morto. LibreOffice morto oferece recuperação a todos os arquivos seguintes.

## Onde o padrão não é o da tabela 8.3 (e por quê)

A lista completa está na `mime/tabela-8.3.tsv`; aqui, as que já tinham sido discutidas.

| Tipo | Plano | Ficou | Motivo |
|---|---|---|---|
| DEB | Discover | Ark | o Discover não está no catálogo e o notificador dele roda no login (plano 7.1) |
| G-code | OrcaSlicer | visualizador de G-code do PrusaSlicer (deb); Orca em "Abrir com" | o Flatpak do Orca não declara G-code |
| MIDI | "player com FluidSynth" | VLC + `vlc-plugin-fluidsynth` (entrou no `gros-files`) | Haruna e Elisa não tocam MIDI |
| `.sdf`, `.world` | Gazebo | Kate; "Abrir mundo no Gazebo" no botão direito | um mundo baixado pode carregar plugin nativo (ver nota acima) |
| GeoTIFF | QGIS | Gwenview; QGIS no "Abrir com" | é `image/tiff`, igual a qualquer TIFF |
| `.bag` "Abrir no Foxglove" | ação | não feita | o Foxglove de desktop é fechado e não está no catálogo |

O Flatpak do Thunderbird mudou de ID no Flathub (`org.mozilla.thunderbird`, minúsculo); o catálogo foi corrigido.

## Programas externos (ADR 0016, WP 11)

Arduino IDE 2, Digital e ProjectLibre não existem no archive: entram pelo `make externos` (`externos/<pacote>/`).
Os tipos que faltam no 26.04 vêm nos pacotes deles: `text/x-arduino` (`*.ino`, filho de C++), `text/x-digital`
(`*.dig`), `application/vnd.ms-project` (`*.mpp` com a assinatura OLE2: o Musepack, `*.mpp` de áudio, continua áudio)
e `application/x-projectlibre` (`*.pod`, peso acima do POD do Perl). Padrões conforme a tabela 8.3: `.ino` → Arduino
IDE (Kate em "Abrir com"), `.dig` → Digital, `.mpp`/`.pod` → ProjectLibre. O conferidor lê os XMLs e os `.desktop`
direto de `externos/*/raiz/` (canal `[externo]` do `aplicativos.ini`: o pacote tem de ser pedido pela Full), e o
`tests/corpus-chroot.sh` os copia para o chroot. No modo `sistema`, além da foto, valem os XMLs instalados de
verdade: com o RStudio (`.deb` da Posit) o `.R` vira `text/x-r-source`, filho de `text/plain` — não é "tipo errado".

## Lacunas conhecidas (exceções da tabela; quem aceita é o Gustavo)

- **`.bag`** do ROS 1: nem o ROS 2 Lyrical nem o PlotJuggler leem; dois cliques mostram um aviso
  pedindo para converter para MCAP ou rosbag2.
- **USD** (`.usd`, `.usda`, `.usdc`, `.usdz`): o F3D e o Blender do archive vêm sem a biblioteca OpenUSD.
- **ORC**: o `pyarrow` do archive vem sem o leitor (visto no 26.04).
- **CAD fechado** (SolidWorks, Inventor, CATIA, SketchUp, Fusion): sem leitor livre; dois cliques explicam.
- **Sem amostra**: os tipos marcados na tabela têm programa, mas nenhum arquivo de teste ainda.

## Evidência

Em `docs/evidencias/`, rodada de 22/12/2026 na forja (Ubuntu 26.04), **antes** do pacote k27:

| Relatório | Feito por | Resultado |
|---|---|---|
| `corpus-validade.md` | `tests/corpus-chroot.sh` | 164 de 164 arquivos válidos, cada um aberto por uma ferramenta de verdade |
| `corpus-sistema-kde.md` | `tests/corpus-chroot.sh` | sessão Plasma simulada: tipo certo em 160 de 160 (fora as 4 lacunas); padrão escolhido em 150 |
| `corpus-sistema-generico.md` | `tests/corpus-chroot.sh` | fora do Plasma, informativo: tipo certo em 155 de 160 |
| `corpus-estatico.md` | `checar-mime estatico` com os índices do archive e do Flathub | 160 de 160, 0 problemas, 4 lacunas |
| `corpus-ros.md` | `tests/corpus-ros.sh` | bags, URDF, mapa, launch, Gazebo, PlotJuggler e RViz contra o ROS 2 Lyrical: tudo certo |

No chroot os aplicativos não estão instalados: entram só os `.desktop` e XMLs deles e um executável vazio no lugar
do programa, então a rodada prova o tipo e a escolha do padrão, não que o programa abre o arquivo. Os 10 sem padrão
ali são os que abrem em Flatpak (draw.io, Thunderbird, Bottles, FreeCAD e DBeaver), que o chroot não tem.

Do pacote k27, em 22/12/2026, em máquinas 26.04 da CI (sem Plasma, programas do archive instalados de verdade):

- **Disco de VM não muda.** Um setor de boot que grava no próprio disco rodou pela ação em qcow2, VDI, VMDK, VHD, VHDX e OVA: a
  convidada rodou e o sha256 ficou igual em todos. O mesmo disco sem `-snapshot` mudou, então o teste enxerga a gravação.
- **ISO**: montada só para leitura pelo `udisksctl`; o segundo clique não cria outro dispositivo, e ele é do tipo que se solta sozinho.
- **MSG e MBOX** viram `.eml`; o **MAT** carrega no Octave; **Parquet e Feather** saem certos do VisiData; o **HDF5** fica igual
  depois do ViTables; as miniaturas do F3D abrem FBX, OFF, 3MF, OBJ, STL, PLY, GLTF, GLB e STEP com imagem.

## Pendências

- O DWG no LibreCAD não foi provado: o conversor de linha de comando dele não aceitou o arquivo; falta abrir pela janela.

- Amostras de `.mpp` e `.pod` no corpus: precisam de um arquivo real salvo pelo ProjectLibre (MS Project é OLE2
  com fluxos próprios; `.pod` é formato binário do ProjectLibre) — fazer uma vez na VM e guardar em `mime/fixos/`.
- Rodar `lab/vbox/caso-corpus.py` numa VM com a Lite e noutra com a Full (PIR item 6): é onde os Flatpaks e o ROS aparecem.
- Os menus do Dolphin só foram conferidos por arquivo e teste; falta vê-los num Dolphin de verdade (VM).
