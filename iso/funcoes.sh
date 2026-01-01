# shellcheck shell=bash
# Funções da montagem da ISO, lidas com "." pelo iso/construir.sh e pela tests/fumaca-iso.sh.
# Usam R (raiz do sistema montado), TRAB, REPO, CODINOME, ESPELHO, ESPELHO_SEG e DATA de quem lê. Os ganchos veem todas.

log() { printf '\n>> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
montar() {
    mountpoint -q "$R/proc" || mount -t proc proc "$R/proc"
    mountpoint -q "$R/sys"  || mount -t sysfs sys "$R/sys"
    mountpoint -q "$R/dev"  || { mount --bind /dev "$R/dev"; mount --make-rprivate "$R/dev"; }
    mountpoint -q "$R/dev/pts" || mount -t devpts devpts "$R/dev/pts" 2>/dev/null || true
    # serviços não sobem dentro do chroot
    printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod +x "$R/usr/sbin/policy-rc.d"
}
desmontar() {
    for m in dev/pts dev sys proc; do mountpoint -q "$R/$m" 2>/dev/null && umount -l "$R/$m" || true; done
}
dentro() { chroot "$R" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
apt_instalar() { dentro apt-get install -y -q -o Dpkg::Options::=--force-confold -o APT::Install-Suggests=false "$@"; }
# O Flatpak roda os gatilhos (tipos de arquivo, ícones) e o extra-data no bwrap, que o kernel recusa dentro de um chroot:
# os gatilhos falham calados. Aqui $R vira a raiz de verdade, num espaço de montagem que some com o comando. ADR 0023.
dentro_raiz() {
    # shellcheck disable=SC2016
    unshare --mount --propagation private sh -c 'mount --rbind "$1" "$1" && cd "$1" && pivot_root . . && umount -l . && cd / && shift &&
        exec /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 "$@"' sh "$R" "$@"
}
fontes_do_ubuntu() {   # ESPELHO ESPELHO_DE_SEGURANCA
    printf 'deb %s main universe restricted multiverse\n' "$1 $CODINOME" "$1 $CODINOME-updates" "$2 $CODINOME-security" \
        > "$R/etc/apt/sources.list"
}
# Só durante a montagem (a etapa vivo desfaz): fontes na data pedida, todo pacote em liberação gradual entra (o apt sorteia
# por máquina, e duas montagens iguais sairiam diferentes) e o dpkg não espera o disco a cada arquivo.
# Com DATA, só os índices vêm do snapshot.ubuntu.com, que recusa quem baixa milhares de arquivos: os .deb vêm do espelho
# normal, conferidos pela soma do índice, e do snapshot só os que o normal já apagou.
apt_da_montagem() {
    local lista=/etc/apt/gros-montagem.espelhos
    if [ -n "${DATA:-}" ]; then
        printf '%s\tpriority:1\ttype:deb\n%s\tpriority:2\n' "$ESPELHO" "https://snapshot.ubuntu.com/ubuntu/$DATA" > "$R$lista"
        fontes_do_ubuntu "mirror+file:$lista" "mirror+file:$lista"
    else
        fontes_do_ubuntu "$ESPELHO" "$ESPELHO_SEG"
    fi
    printf 'APT::Get::Always-Include-Phased-Updates "true";\nAcquire::Retries "5";\n' > "$R/etc/apt/apt.conf.d/99gros-montagem"
    echo force-unsafe-io > "$R/etc/dpkg/dpkg.cfg.d/gros-montagem"
}
apt_do_sistema() {
    fontes_do_ubuntu http://archive.ubuntu.com/ubuntu http://security.ubuntu.com/ubuntu
    rm -f "$R/etc/apt/apt.conf.d/99gros-montagem" "$R/etc/dpkg/dpkg.cfg.d/gros-montagem" "$R/etc/apt/gros-montagem.espelhos"
}
# de que canal veio cada pacote: só dá para saber enquanto as listas do apt existem (ganchos gros-90 e apps-90)
anotar_origens() {
    # shellcheck disable=SC2016
    dentro dpkg-query -W -f='${db:Status-Abbrev} ${Package} ${Version}\n' | awk '$1 == "ii" {print $2, $3}' > "$TRAB/pacotes"
    canais="$(python3 "$REPO/tools/manifesto-iso.py" origens --raiz "$R" --dist "$REPO/dist" --pacotes "$TRAB/pacotes" --saida "$TRAB/origens.tsv")"
    log "canais: $canais"
}
commit_do_repo() {   # com "+mudancas" se a pasta tiver algo fora do commit
    local g=(git -c "safe.directory=$REPO" -C "$REPO") c
    c="$("${g[@]}" rev-parse HEAD 2>/dev/null)" || { echo desconhecido; return 0; }
    [ -z "$("${g[@]}" status --porcelain 2>/dev/null | head -1)" ] || c="$c+mudancas"
    echo "$c"
}
