#!/bin/bash
# Roda um comando na forja ocupando uma "vaga": no máximo N ao mesmo tempo, os outros esperam a vez, por ordem de
# chegada. É o que impede vários agentes testando juntos de estourar a RAM e a CPU da VM. O lab/vbox/forja.sh
# (comando "rodar") já passa tudo por aqui.
#
#   bash forja/vaga.sh 'make teste'          # um argumento só: a linha de comando inteira
#
# N vem de GROS_VAGAS, senão de /srv/gros-lab/vagas, senão 2. Tarefa pesada (ISO, chroot, compilação) não
# usa vaga: segura /srv/gros-lab/pesado.lock, que tem as vagas dele (forja/flock).
set -u
flock=/usr/bin/flock                          # o do sistema: o /usr/local/bin/flock é o da fila pesada
vaga="${GROS_VAGA:-/tmp/gros-vaga}"
vagas="${GROS_VAGAS:-$(cat /srv/gros-lab/vagas 2>/dev/null || echo 2)}"
avisou=0
avisar() {
    [ "$avisou" = 1 ] || echo "(as $vagas vagas de teste da forja estão ocupadas: esperando a vez)" >&2
    avisou=1
}
exec 8>>"$vaga.fila"                          # a fila: só o primeiro fica olhando as vagas, os outros dormem
"$flock" -n 8 || { avisar; "$flock" 8; }
while :; do
    for ((i = 1; i <= vagas; i++)); do
        exec 9>>"$vaga.$i"
        if "$flock" -n 9; then
            exec 8>&-
            [ "$avisou" = 1 ] && echo "(vaga $i livre: começando)" >&2
            bash -c "$1" 9>&-                 # a trava fica com este processo, não com os filhos
            exit $?
        fi
    done
    avisar
    sleep 2
done
