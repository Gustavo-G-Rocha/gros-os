# ADR 0027 — Placas Arduino, ESP32 e Heltec prontas, e a fumaça das toolchains

- **Data:** 22/12/2026 · **Estado:** aceito (k15); o uso no sistema instalado e a gravação de uma placa real faltam provar
- Plano 8.2 e 10 (portão da Fase 5) · ADRs 0004, 0016

## Decisão

1. **Uma cópia no sistema, atalhos em cada conta.** Placas, ferramentas e bibliotecas ficam em `/opt/gros/arduino` (do
   root). Cada conta tem, em `~/.arduino15/packages` e `~/Arduino/libraries`, uma pasta por versão só com atalhos. É onde o
   `arduino-cli` do Ubuntu (1.2.2) e o que a Arduino IDE 2 traz (1.6.0) procuram sem configuração nenhuma; a IDE guarda a
   configuração em outra pasta (`~/.arduinoIDE`), mas a pasta de dados dela é a mesma `~/.arduino15`.
   Contas novas recebem os atalhos pelo `/etc/skel`; quem já tinha conta roda `gros dev arduino preparar`.
2. **O que a pessoa instala é dela.** Atualizar uma placa pela IDE grava a versão nova na conta e apaga só os atalhos. A
   pasta da versão precisa ser de verdade: quando ela mesma é um atalho, o `arduino-cli` recusa remover e atualizar.
   Apontar os programas para a pasta do sistema (`directories.data`) foi descartado: ela é do root, e instalar outra placa
   ou atualizar a lista falharia.
3. **Versões fixadas em `/usr/share/gros/arduino/*.json`**: pedaços dos índices oficiais, com o SHA-256 de cada arquivo,
   gerados por `tools/arduino-fixar.py`. O instalador é nosso (só biblioteca padrão): o `arduino-cli` seguiria o índice
   do dia e rodaria programas baixados antes de alguém conferir. Uma cópia dos dois índices vai para a conta, com data
   antiga: sem eles os programas exigem internet na primeira vez, e com eles a lista completa vem na primeira busca.
4. **Pré-instalado na Full**, pelo gancho `iso/ganchos/apps-30-arduino.sh`; na Lite, no primeiro uso. São 2,6 GB de
   download e **8,5 GB em disco** (medido em 22/12/2026). O portão pede gravar um ESP32 "sem configurar nada", e baixar
   isso na primeira vez não é isso. O compilador da Espressif, idêntico nos pacotes `esp32` e `Heltec-esp32`, vai uma vez só
   (economia de 3,2 GB). Se a ISO ficar grande demais, o primeiro corte é a parte RISC-V (ESP32-C, H e P4): cerca de 4 GB.
5. **ESP32 3.3.12, e não a 4.0.0:** é a que está no índice oficial do Arduino, então atualiza sem acrescentar endereço, e
   é da mesma série 3.3 que o pacote da Heltec (3.3.8).
6. **RadioLib 7.8.1, e não a 8.0.0** (novembro de 2026): a 8 trocou os parâmetros do `begin()` por uma estrutura, e
   `radio.begin(915.0)`, como está em quase todo sketch, não compila nela (visto na forja).
7. **Regra udev do PlatformIO sem mudar uma linha** (Core 6.2.0): o `pio` compara com a dele e reclama se faltar algo.
   Ela só mexe no modo e no ModemManager; o grupo `dialout` e o acesso da sessão da `60-gros-serial.rules` continuam. O
   preço é o modo 0666: qualquer conta do computador abre essas portas seriais.

| Placa ou biblioteca | Versão |
|---|---|
| `arduino:avr` | 1.8.8 |
| `esp32:esp32` | 3.3.12 |
| `Heltec-esp32:esp32` | 3.3.8 |
| Heltec ESP32 Dev-Boards (mais Adafruit GFX, Adafruit BusIO e heltec-eink-modules, que ela pede) | 2.1.6 |
| RadioLib | 7.8.1 |

## A fumaça

`tests/toolchains-roteiro.sh` compila e roda um programa por linguagem, banco, simulador e placa, como usuário comum, e
confere a saída. É um arquivo só: numa VM com a Full, basta copiar e rodar. `sudo make fumaca-toolchains` o roda num
Ubuntu 26.04 limpo por grupo, com o metapacote que a ISO instala, sem Recommends e (menos o grupo `nativo`) sem rede.
Resultado: `docs/evidencias/fumaca-toolchains.md`.

## Consequências

- Atualizar: trocar a versão em `tools/arduino-fixar.py`, rodá-lo e `sudo make fumaca-toolchains GRUPOS=embarcado`. No
  sistema já instalado, a versão nova só chega quando alguém roda `gros dev arduino preparar` de novo.
- `/opt/gros/arduino` não é do dpkg: `apt purge gros-core` apaga.
- Pelo código dela, a IDE aberta pela primeira vez sem internet mostra um aviso (tenta baixar as bibliotecas de exemplo);
  compilar não depende disso. Ver a janela dela é teste de VM.
