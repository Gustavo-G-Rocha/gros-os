# k15-toolchains-e-placas: Fumaça de cada linguagem, banco e sketch, e núcleos AVR, ESP32 e Heltec prontos (portão da Fase 5)

- Prioridade 1 · uso da forja: pesado · prova em VM: não
- Depende de: k00-terreno
- Arquivos principais: tests/fumaca-toolchains.sh (novo); mk/k15.mk (novo); tools/gros/cli/_dev_arduino.py (novo); iso/ganchos/apps-30-arduino.sh (novo); packages/gros-core/raiz/usr/lib/udev/rules.d/99-platformio-udev.rules (novo); packages/metapacotes.ini (nota do gros-embedded); docs/evidencias/fumaca-toolchains.md (novo); docs/adr/0027-toolchains-e-placas.md (novo)
- Lacunas que fecha: programas/8.2-fumaca-linguagens, programas/8.2-cores-arduino-esp32-heltec, programas/8.2-udev-platformio, laboratorio-e-testes/11-fumaca-metapacotes-ola-mundo, instalador-e-riscos/10-5-nucleos-arduino, instalador-e-riscos/10-5-fumaca-das-linguagens

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k15 -b wp/k15-toolchains-e-placas noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, packages/metapacotes.ini, externos/LEIA-ME.md, os ADRs 0004, 0016 e 0017 e o plano (docs/PLANO_MESTRE_GROS.md) 2, 8.2, 8.4, 10 (Fase 5) e 11. A auditoria leu o commit acf8915: confira o que ainda está aberto. Tudo roda na forja, na fila de vagas; os grupos baixam de 88 MB a 1,3 GB, use cache. Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. Alvo de make em mk/k15.mk. Nada de -march=native nem AVX2; download de terceiro com versão fixada e soma conferida. ADR: 0027.

CONTEXTO. O portão da Fase 5 pede compilar e rodar em cada linguagem, conectar nos bancos, compilar sketch para Uno e ESP32, e que o Gustavo grave um ESP32 sem configurar nada. Nenhum teste faz isso hoje e os núcleos de placa não vêm instalados.

A. FUMAÇA (primeiro, com o que já existe). tests/fumaca-toolchains.sh [grupo], em chroot descartável do 26.04 com dist/ e o gros-repos: um olá mundo de verdade por item, com a saída conferida. C e C++ (gcc e clang, CMake com Ninja, ccache e mold), Java (javac, Maven, Gradle), C# de console e ASP.NET (responde a um curl), Python com uv, Node e TypeScript, Elixir (mix), Assembly AVR (avra e avr-gcc rodando no simavr), PostgreSQL e MySQL (sobem num diretório temporário, criam tabela, consultam e param), SQLite, Mosquitto (publica e recebe), ngspice, GHDL, Icarus, Verilator, Octave, R, Maxima, Scilab, um .tex com abntex2 virando PDF e um `colcon build` de um pacote C++ e um Python. No fim, nenhum serviço ficou ligado. Relatório por grupo em docs/evidencias/fumaca-toolchains.md. O mesmo roteiro tem de rodar dentro de uma VM com a Full.

B. PLACAS. arduino:avr, esp32:esp32 e o pacote da Heltec com versão fixada, mais as bibliotecas LoRa: a da própria Heltec ('Heltec ESP32 Dev-Boards') e a RadioLib; liste no relatório para o Gustavo confirmar quais os sketches dele usam. Tem de valer para arduino-cli, Arduino IDE 2 e todo usuário novo, sem rede e sem configurar. Caminho sugerido: pasta do sistema /opt/gros/arduino, preenchida na montagem da Full pelo gancho iso/ganchos/apps-30-arduino.sh, e a mesma lógica em `gros dev arduino preparar|status` (tools/gros/cli/_dev_arduino.py; o k00 criou o dev.py que carrega esses arquivos) para a Lite. Descubra como cada programa acha a pasta de dados: o arduino-cli tem arquivo de configuração e variáveis próprias; a IDE usa outra pasta. O núcleo ESP32 baixa cerca de 2 GB: meça o espaço e registre no ADR se vai pré-instalado na Full, que é o que o portão pede, ou no primeiro uso. Confira que as ferramentas rodam sem AVX2.
Inclua a 99-platformio-udev.rules oficial, da mesma versão do PlatformIO, sem brigar com a 60-gros-serial.rules. O uv e o PlatformIO em si são do k06.
NÃO FAÇA: pydata e R são do k28; Node-RED, pnpm, Angular e gerenciador de versões são do k39; não crie opção de CLI que receba caminho. Gravar a placa real é do Gustavo.

## Prova

`sudo make fumaca-toolchains` verde na forja, sem AVX2, com relatório por grupo. Num chroot sem rede, como usuário novo, compilam Blink para arduino:avr:uno, Blink para ESP32 e um sketch LoRa da Heltec. Depois o mesmo roteiro na VM com a Full, e o Gustavo grava um ESP32 real.
