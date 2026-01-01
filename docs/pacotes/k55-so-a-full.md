# k55-so-a-full: uma edição só, com o que ele pediu a mais

- Prioridade 1 · prova em VM: sim (da sessão principal, com a ISO) · toca muitos arquivos: mudanças pequenas e em commits separados por pasta, para juntar com os outros pacotes
- Arquivos: packages/metapacotes.ini; tools/gerar-metapacotes.py; iso/; lab/; tests/; tools/{externos,checar-*,ci-*}; externos/qcad; instalar.sh; docs e checklists; CLAUDE.md (só as linhas da Lite)

## Tarefa

1. **A edição Lite acabou** (Gustavo, 22/12/2026: "só quero a versão FULL"). Sai `gros-lite`, o campo `edicoes`, `iso/construir.sh lite`, os perfis de VM e os testes que só existiam por causa dela, e
   todo texto que oferece duas edições. O que **não** sai: o `gros-ros-lite` e os `ros/perfis` "lite" do Nav2 e do Gazebo, que são perfis leves de simulação e servem ao PC A; nada de pacote
   com AVX2 (regra 10); a prova de que o sistema aguenta pouca memória. Quem tem o `gros-lite` instalado passa para o `gros-full` pelo apt (transição com `Replaces`/`Provides`, ou diga por que não precisa).
2. O nome da ISO, do metapacote e dos comandos fica simples: `iso/construir.sh`, `make iso` e `lab/vbox/forja.sh iso` sem edição no argumento (o argumento antigo `full` continua aceito).
3. **34B:** `gros-extra-jogos` e `gros-extra-perifericos` entram na Full (o que mexe com hardware sobe sob demanda; nada novo rodando à toa: confira `servicos.tsv` e `gros svc conferir`). Steam e
   o que precisa de i386: diga o custo e o que muda no apt.
4. **35B:** YOLO (ultralytics) e voz (vosk, faster-whisper, PortAudio) na Full, num ambiente próprio em `/opt/gros`, no molde do `gros-pydata`: versões fixas, `gros dev` cria projeto que o usa, abre no
   Jupyter. PyTorch: a GTX 1650 (4 GB, driver aberto) usa CUDA; o mesmo ambiente tem de funcionar só com CPU **sem AVX2**. Escolha a roda (CPU ou CUDA) medindo o tamanho, e diga por
   quê. Nada de baixar modelo no primeiro uso sem avisar.
5. **33B:** QCAD. Uma máquina do GitHub tem 4 vCPU e 16 GB: compile lá com `sudo tools/compilar-externos.sh qcad` (partido em etapas se passar do limite de tempo; `--traz` leva o `.deb` de volta para
   `D:/gros-lab/artefatos`), confira que não saiu AVX (`tools/checar-avx.py`), tire o `pendente` da receita e ponha no catálogo ao lado do LibreCAD.
6. **L2:** perfil pronto da Elegoo Neptune 4 Pro (bico 0,4, PLA) no OrcaSlicer, se ele aceitar por arquivo do sistema. **L3:** na Heltec, a biblioteca oficial e a RadioLib já instaladas
   (`tools/arduino-fixar.py`). **L4** ("o que achar que precisa, tipo LibreOffice"): confira que o básico de quem usa o PC no dia a dia está na Full: escritório em português com corretor,
   PDF, e-mail, imagens, vídeo e codecs, compactadores, captura e gravação de tela, impressora e scanner, calculadora, notas, senha, nuvem, mensagens. Acrescente o que faltar, sem dois
   programas para a mesma coisa.
7. `make checar` reprova em `nvidia-driver-620-open` e `linux-modules-nvidia-620-open-generic`: existem em `resolute-updates/restricted`, mas o chroot base (`tests/base-chroot.sh`) só tem o `resolute`. Faça o
   base usar também `-updates` e `-security`, como o sistema instalado, e prove que os 433 pacotes têm candidato.
8. Tamanho: some o que entra e diga quanto a ISO deve ficar e quanto ocupa instalada.

## Prova

`make teste`, `make lint`, `sudo make checar`, `sudo make fumaca`, `fumaca-externos`, `fumaca-pydata`, `fumaca-iso`, `fumaca-toolchains`. `git grep -niw lite` do que sobrou, com o motivo de cada um.
