# Testes de fumaça que precisam ser o usuário (ROS, simulação, sessão gráfica). Usar com:  . "$(dirname "$0")/../_como-dono.sh"
#
# A atualização semanal roda como root em prioridade mínima (Nice 19, CPUWeight 1). Uma simulação ali perde o prazo
# quando a CPU está disputada (ADR 0009, achado 3), e a falha viraria uma volta de atualização à toa. Por isso o teste
# vai para uma unidade própria, com prioridade acima do normal: ele mede a atualização, não a folga da máquina.
# Fica direto na raiz dos cgroups (-.slice): dentro do system.slice o peso só vale contra outros serviços, e quem ocupa
# a CPU são os programas da pessoa, no user.slice.
[ "$(id -u)" != 0 ] || PATH=/usr/sbin:/usr/bin:/sbin:/bin

dono() {   # a primeira pessoa do grupo sudo; sem ninguém nele, o menor uid de pessoa
    for n in $(getent group sudo | cut -d: -f4 | tr ',' ' '); do
        if [ "$(id -u "$n" 2>/dev/null || echo 0)" -ge 1000 ]; then echo "$n"; return; fi
    done
    getent passwd | awk -F: '$3 >= 1000 && $3 < 60000 { print $3, $1 }' | sort -n | awk 'NR == 1 { print $2 }'
}

como_dono() {   # como_dono <teto em segundos> <comando…>: sai com o código do comando; o que ele deixar rodando cai junto
    teto="$1"; shift
    if [ "$(id -u)" != 0 ]; then timeout -k 10 "$teto" "$@"; return; fi
    quem="$(dono)"
    [ -n "$quem" ] || { echo "sem usuário para rodar o teste"; return 77; }
    if [ -d /run/systemd/system ]; then
        # o nome não começa com gros-: senão a falha do teste ainda dispararia o diagnóstico de falha
        # o ~ vai entre aspas: solto, o bash o troca pela pasta do root e a unidade sai com 200
        systemd-run --quiet --wait --collect --pipe --unit="fumaca-gros-$$-$(date +%s%N)" --uid="$quem" -p 'WorkingDirectory=~' \
            --slice=-.slice -p Nice=-5 -p CPUWeight=1000 -p IOWeight=1000 -p "RuntimeMaxSec=$teto" -p TimeoutStopSec=15 --setenv=LANG=C.UTF-8 "$@"
    else
        timeout -k 10 "$teto" runuser -u "$quem" -- env LANG=C.UTF-8 "HOME=$(getent passwd "$quem" | cut -d: -f6)" "$@"
    fi
}
