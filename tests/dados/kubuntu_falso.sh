# shellcheck shell=bash
# As perguntas baratas do Kubuntu de mentira (tests/test_instalar.py), como funções do bash: o instalar.sh as herda por
# BASH_ENV e cada resposta sai sem abrir processo. O resto (apt-get, snap...) é o kubuntu_falso.py.
# Estado em $FALSO: pacotes ("nome versão" por linha), grupos, grupos_do_sistema; o resto vem de FALSO_*.
id() { if [ "$1" = -u ]; then echo 0; else tr '\n' ' ' < "$FALSO/grupos"; fi; }
findmnt() { echo "$FALSO_FS"; }
df() { printf 'Filesystem 1M-blocks Used Available\n/dev/x 1 1 %s 1%% /\n' "$FALSO_LIVRE"; }
systemd-detect-virt() { echo "$FALSO_VIRT"; }
usermod() { echo "$2" >> "$FALSO/grupos"; }
groupadd() { echo "$2" >> "$FALSO/grupos_do_sistema"; }
getent() {
    case "$*" in
        group\ *) grep -qx "$2" "$FALSO/grupos_do_sistema" ;;
        *root) echo root:x:0:0::/root:/bin/sh ;;
        passwd*) echo ana:x:1000:1000::/home/ana:/bin/bash ;;
    esac
}
dpkg() {
    case "$1" in
        --audit) echo "$FALSO_AUDIT" ;;
        --print-architecture) echo "$FALSO_ARQ" ;;
        --compare-versions)         # basta para as versões daqui: época e primeiro número
            local a="$2" b="$4" ea=0 eb=0
            case "$a" in *:*) ea="${a%%:*}"; a="${a#*:}" ;; esac
            case "$b" in *:*) eb="${b%%:*}"; b="${b#*:}" ;; esac
            (( ea < eb || (ea == eb && ${a%%[!0-9]*} < ${b%%[!0-9]*}) )) ;;
    esac
}
dpkg-query() {
    local fmt="${2#-f=}" nome versao linha achou=1
    while read -r nome versao; do
        [ -z "${3:-}" ] || [ "$3" = "$nome" ] || continue
        linha="${fmt//'${db:Status-Abbrev}'/ii }"; linha="${linha//'${Package}'/$nome}"; linha="${linha//'${Version}'/$versao}"
        printf '%b' "$linha"; achou=0
    done < "$FALSO/pacotes"
    return "$achou"
}
