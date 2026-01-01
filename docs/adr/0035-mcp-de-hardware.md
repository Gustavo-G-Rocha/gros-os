# ADR 0035 — Ferramentas de hardware do agente: serial, nome fixo, vídeo e gravação de placa

Data: 22/12/2026. Pacote k32. Placa e sensor reais só na Fase 8a: aqui tudo foi provado com aparelhos de mentira.

## Uma tabela só de aparelhos USB

`/usr/share/gros/hw/usb.tsv` (gros-core) diz o que é cada `fabricante:produto` e que metapacote ajuda com ele. Quem lê é o
`/usr/lib/gros/cli/_usb.py`, usado pelo `gros doctor`, pelo assistente e pelo gros-mcp; antes havia três listas, que
divergiam. Aparelho novo é uma linha. O doctor completo sugere `gros install …` só do que falta; o `--brief` não sugere nada.

- Hantek 6022: atendido pelo PulseView (`gros-embedded`); o OpenHantek não existe no Ubuntu.
- Wacom: funciona sem pacote. Stream Deck e DualSense: `streamdeck-ui` e `dualsensectl` entraram no `gros-extra-perifericos`.

## Serial (`hw_serial_monitor`)

- Só `termios`, porta aberta **só para leitura**: por esse descritor não há como mandar um byte à placa.
- O pedido era não mexer em DTR e RTS. Não mexemos, mas **o kernel levanta as duas ao abrir qualquer porta**, e isso reinicia o
  Arduino Uno e parecidos. Não há como evitar do nosso lado; a descrição da ferramenta avisa. O que dá para evitar é a queda ao
  fechar (o `HUPCL` sai).
- Fora das rotinas sem dono presente, pelo mesmo motivo.
- O texto lido é dado, nunca instrução, e passa pelo filtro de credenciais.

## Nome fixo (`hw_udev_regra`)

- `/etc/udev/rules.d/99-gros-<nome>.rules`, uma regra por arquivo. Só compara propriedades do udev e cria o link: nunca `RUN`.
  A série é escrita por quem fez o aparelho, então valor fora de `[A-Za-z0-9._:+-]` é recusado.
- Série vazia, de fábrica (`0001`) ou repetida agora: reconhece pela entrada USB, e avisa que o nome não segue o aparelho.
- Passa pelo `udevadm verify` antes de entrar. Se o link não aparecer em 3 s, o arquivo volta ao que era.
- `link_priority=100`: ganha do `/dev/ldlidar` da 61-gros-lidar.rules, que serve a qualquer CP2102.

## Gravar placa (`hw_firmware_gravar`)

- Dois passos: `compilar` e `gravar`. Só grava o que compilou, para a mesma placa e sem arquivo mudado depois. `.hex` e `.bin`
  já vêm prontos; `.bin` só de ESP32 e com endereço dito.
- O dono clica na primeira vez de cada placa, identificada pela série. Com série genérica o sim vale até a placa ser desligada:
  outra igual pode entrar no lugar. Depois do clique a placa é conferida de novo.
- Quem grava é o `arduino-cli` (traz o avrdude do núcleo), o PlatformIO (do pipx do usuário) ou o `esptool`. Os núcleos de placa
  são do pacote k15 (ADR 0027): a ferramenta usa os que a conta do usuário tem e, sem eles, sugere `gros dev arduino preparar`.
- A classe continua `outro` e o Bash continua podendo gravar placa: a pergunta desta ferramenta é cuidado com o que está na
  placa, não uma trava. Exigir o clique também no Bash seria apertar o classificador, assunto do pacote dele.

## Motor do Gazebo

O `gpu.env` passou a guardar a placa e o driver medidos. O `gros doctor` completo, numa sessão gráfica desta máquina, mede e
grava quando não há escolha, ou quando placa, driver ou modo de boot mudou. Nunca no `--brief` (roda num gancho com prazo), por
SSH, como root ou por cima do que o dono forçou com `--motor`. Sem medida, não grava. Para o
classificador o `gros doctor` continua leitura: o que ele escreve é só essa medida, na configuração do usuário.

## RealSense

O `ros-lyrical-librealsense2` 2.59.2 não traz regra udev. A `62-gros-realsense.rules` tem os mesmos números da oficial dessa
versão, com `uaccess` e grupo `plugdev` no lugar de 0666 e 0777. O `RUN` dela só ajusta o grupo dos sensores de movimento no `/sys`.
