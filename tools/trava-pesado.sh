# shellcheck shell=bash
# Uma tarefa pesada por vez na forja: /srv/gros-lab/pesado.lock, a MESMA trava com que a ISO é montada
# (lab/vbox/forja.sh). Lido com "." pelos scripts pesados dos externos (fumaça e compilação).
#
#   pegar_trava_pesado    espera a vez e segura a trava até o script terminar (descritor 9)
#
# Se quem chamou já segura a trava (ex.: sudo flock /srv/gros-lab/pesado.lock make fumaca-externos), não
# pega de novo: esperaria por si mesmo para sempre. Fora da forja (sem /srv/gros-lab), não há trava.
#   GROS_TRAVA_PESADO     outro arquivo de trava (padrão /srv/gros-lab/pesado.lock)

pegar_trava_pesado() {
    local trava="${GROS_TRAVA_PESADO:-/srv/gros-lab/pesado.lock}" ino dono q
    [ -d "$(dirname "$trava")" ] || return 0
    [ -e "$trava" ] || : >> "$trava"
    ino="$(stat -c %i "$trava")"
    # quem segura a trava está em /proc/locks ("N: FLOCK ADVISORY WRITE <pid> <maj:min:inode> ..."; quem
    # espera aparece com "->" e fica de fora). Se o dono é um ancestral deste processo, a trava já é nossa.
    for dono in $(awk -v ino="$ino" '$2 == "FLOCK" { n = split($6, a, ":"); if (a[n] == ino) print $5 }' /proc/locks 2>/dev/null); do
        q=$$
        while [ -n "$q" ] && [ "$q" -gt 1 ]; do
            if [ "$q" = "$dono" ]; then
                echo ">> trava $trava: quem chamou já segura"
                return 0
            fi
            q="$(awk '/^PPid:/ {print $2}' "/proc/$q/status" 2>/dev/null)"
        done
    done
    exec 9>>"$trava"
    if ! flock -n 9; then
        echo ">> esperando a vez em $trava (uma tarefa pesada por vez na forja; a ISO usa a mesma trava)"
        flock 9
    fi
    echo ">> trava $trava pega"
}
