# ADR 0044 — `gros backup`: cópia da pasta pessoal para disco externo ou nuvem

- **Data:** 22/12/2026 · **Estado:** proposto. Provado na forja, com discos em arquivo nos cinco formatos e o rclone de
  verdade; falta a VM (`lab/vbox/testar-backup.py`) e uma conta de nuvem real.
- **Plano:** 8.7 (backup do `/home` para disco ou nuvem, configurável no primeiro boot), Fase 6 passo 7. Os snapshots
  (ADR 0013) protegem o sistema e ficam no mesmo disco; isto protege os arquivos do dono e fica fora dele.

## A ferramenta

Já estão na ISO o Kup, o bup e o rsync; o rclone vem no `gros-files`. O que pesou, nesta ordem:

| Critério | rsync com links | bup (e o Kup por cima dele) | **motor próprio + rclone** |
|---|---|---|---|
| Restaurar sem o GROS | sim, são arquivos | não: precisa do bup | sim, são arquivos |
| Conferir se está inteira | não guarda soma | `bup fsck` | sha256 de cada arquivo no índice |
| HD formatado para o Windows (o caso comum) | exFAT e FAT não têm link: cada versão seria uma cópia inteira; `:` e `?` no nome falham | funciona | funciona: o índice guarda nome, permissão e atalho |
| Versões antigas somem sozinhas | sim | só com `bup gc --unsafe` | sim |
| Mesma forma no disco e na nuvem | não | não | sim |
| Pede senha | não | não | não |

O restic e o borg perderam porque exigem uma senha que o GROS teria de guardar, e não abrem sem o programa.

O preço é manter cerca de 900 linhas nossas (`tools/gros/cli/_backuplib.py`). Por isso o teste principal não confere casos
escolhidos: mexe numa pasta ao acaso, derruba a cópia no meio e exige que toda versão terminada volte idêntica.

## O formato

`<pasta>/gros-backup/<usuário>@<máquina>/` tem `atual/` (a pasta pessoal como na última cópia), `versoes/<id>/` (o que a
cópia `<id>` trocou ou tirou, como era antes dela) e `indice/<id>.jsonl.gz` (caminho, tamanho, data, permissão e sha256).
Um arquivo da versão V está na primeira `versoes/<id>` com id maior que V que o tenha, ou em `atual/`. O índice é a última
coisa gravada: sem ele a versão não existe, e o que uma cópia interrompida afastou continua sendo achado pela mesma regra.

- A cópia seguinte confere tamanho e data de cada arquivo de `atual/` antes de confiar nele, e refaz o que sumiu.
- Versões com mais de 90 dias saem (`gros backup configurar guardar DIAS`); a última nunca sai.
- Se mais da metade dos arquivos sumiu desde a última cópia, para e pergunta: é o que aconteceria numa máquina
  recém-reinstalada ou depois de um desastre.
- Arquivo ou pasta que hoje não abre fica com a versão anterior; não é tratado como apagado.

## Decisões

1. **O disco é o UUID**, mais o subvolume e a pasta dentro dele. Só é usado se já estiver montado. Pasta no sistema de arquivos do
   `/home` é recusada; outra partição do mesmo disco físico passa com aviso.
2. **Nuvem** é um remoto que o dono criou no `rclone config`. O rclone roda sempre com `--ask-password=false`: configuração com senha faz
   falhar, não perguntar.
3. **Segredos não vão para a nuvem** (`excluir-nuvem.txt`), e o usuário não consegue cancelar essas regras. No disco dele, vão. Um
   teste compara a lista com a do classificador. A cópia não é cifrada: o `configurar` avisa.
4. **Exclusão de build e ambiente pela marca de quem gerou** (`COLCON_IGNORE`, `CMakeCache.txt`, `pyvenv.cfg`), não pelo nome: uma pasta do usuário
   chamada `build` não pode sumir da cópia calada. O usuário acrescenta e cancela regras em `~/.config/gros/backup-excluir.txt`.
5. **Snapshot do `/home`**, se existir a configuração `home` do snapper e o usuário puder criar e ler o snapshot; senão, a pasta
   viva, com aviso.
6. **Timer de usuário, desligado de fábrica.** Passa de hora em hora, porque o disco pode aparecer a qualquer momento, e copia uma vez
   por dia. Não começa no Modo ROS nem na bateria, e para no meio se um dos dois acontecer. Uma vez por mês relê tudo.
   Aviso só depois de 3 dias sem cópia, no máximo um por dia. Escolher uma pasta no passo 7 do assistente liga o timer.
7. **Restaurar** traz a versão mais nova que tenha o arquivo, só grava o que bate com o sha256 e não apaga nada. Se algo
   seria sobrescrito, pergunta; sem terminal, só com `--ao-lado`.

## Limites conhecidos

- Mudança que não altera nem tamanho nem data do arquivo só é vista se a data mudar (o mesmo critério do rsync).
- Mudar uma pasta grande de lugar copia tudo de novo. Donos, ACL e atributos estendidos não são guardados.
- Subvolume btrfs criado dentro do `/home` fica vazio num snapshot, e portanto fora da cópia feita a partir dele.
- Serviço de nuvem que não informa sha256 é conferido só pelo tamanho; o `status` diz quantos.
- Serviço que junta maiúscula com minúscula (OneDrive, Dropbox) guarda só um de dois arquivos que diferem nisso.

## Como se prova

`tests/test_backup.py` (motor, CLI, nuvem com remoto local do rclone); `sudo tests/backup-disco.sh` (findmnt e UUID de verdade em
ext4, btrfs, NTFS, exFAT e FAT32, com o disco sumindo no meio); `python lab/vbox/testar-backup.py inst` (VM instalada, segundo disco
virtual, timer pelo systemd).
