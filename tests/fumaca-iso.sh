#!/bin/bash
# Prova as partes novas da receita da ISO (ADR 0023) num Ubuntu 26.04 limpo, sem montar a ISO.
#
#   sudo tests/fumaca-iso.sh [ensaio] [flatpak] [chaves]        sem argumento: os três
#
#   ensaio   simula a instalação da edição e para com pacote sem candidato ou proibido. A Full só entra com dist/extras
#            (make externos) e dist/ros (make ros-deb)
#   flatpak  instala um Flatpak pequeno como a etapa apps e confere gatilhos, extra-data e manifesto
#   chaves   tira da ISO as chaves geradas na instalação, planta segredos de mentira e refaz as chaves em duas "máquinas"
#
# Chaves e tokens daqui são de mentira, feitos na hora. Tudo em cópias descartáveis do chroot base.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$REPO"/dist/gros-core_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
"$REPO/tests/base-chroot.sh" "$BASE"

CODINOME=resolute; ESPELHO=http://archive.ubuntu.com/ubuntu; ESPELHO_SEG=http://security.ubuntu.com/ubuntu
export SEM_FORNECEDOR=0
TRAB="$(mktemp -d /srv/gros-lab/fumaca-iso.XXXXXX)"; R="$TRAB/root"
# shellcheck source=iso/funcoes.sh
. "$REPO/iso/funcoes.sh"
sair() { desmontar; rm -rf --one-file-system "$TRAB"; }
trap sair EXIT
falhas=0
ok()    { echo "  ok     $*"; }
falha() { echo "  FALHA  $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
nao() { ! "$@"; }
novo() { desmontar; rm -rf --one-file-system "$R"; cp -a --reflink=auto "$BASE" "$R"; apt_da_montagem; montar; dentro apt-get update -q >/dev/null; }
# shellcheck disable=SC1090
gancho() { ( . "$REPO/iso/ganchos/$1" ) 2>&1; }      # como o construir.sh lê, mas sem levar a fumaça junto no exit
# gancho_para NOME TRECHO DESCRIÇÃO: o gancho tem de parar a montagem dizendo TRECHO
gancho_para() {
    local s rc=0; s="$(gancho "$1")" || rc=$?
    if [ $rc != 0 ] && grep -q -- "$2" <<<"$s"; then ok "$3"; else falha "$3 (saiu $rc)"; tail -5 <<<"$s"; fi
}

ensaio() {
    echo ">> ensaio"
    novo; EDICAO=lite
    gancho repos-10-fornecedores.sh > "$TRAB/log" || { tail -20 "$TRAB/log"; falha "repositórios de fornecedor"; return; }
    if s="$(gancho repos-60-simular.sh)"; then ok "$(grep -o 'gros-lite instala.*' <<<"$s")"; else falha "Lite"; echo "$s"; fi
    confere "o ensaio não deixa rastro no apt" nao grep -rq gros-ensaio "$R/etc/apt" "$R/var/lib/apt/lists"
    if ls "$REPO"/dist/extras/*.deb "$REPO"/dist/ros/*.deb >/dev/null 2>&1; then
        EDICAO=full
        if s="$(gancho repos-60-simular.sh)"; then ok "$(grep -o 'gros-full instala.*' <<<"$s")"; else falha "Full"; echo "$s"; fi
        EDICAO=lite
    else
        echo "  --     Full não ensaiada: falta dist/extras ou dist/ros"
    fi
    # um gros-lite adulterado, numa cópia do dist/
    local certo="$REPO" caso
    mkdir -p "$TRAB/repo/dist"
    for caso in "pacote-que-nao-existe:pacote-que-nao-existe" "dkms:traria o dkms"; do
        cp -f "$certo"/dist/gros-*.deb "$TRAB/repo/dist/"; rm -f "$TRAB"/repo/dist/gros-lite_*.deb; rm -rf "$TRAB/ruim"
        mkdir -p "$TRAB/ruim/DEBIAN"
        printf 'Package: gros-lite\nVersion: 9\nArchitecture: all\nMaintainer: x <x@x>\nDepends: %s\nDescription: x\n' "${caso%%:*}" > "$TRAB/ruim/DEBIAN/control"
        dpkg-deb --build "$TRAB/ruim" "$TRAB/repo/dist/gros-lite_9_all.deb" >/dev/null
        ganchos_de="$certo"; s=""; rc=0
        s="$( ( REPO="$TRAB/repo"; . "$ganchos_de/iso/ganchos/repos-60-simular.sh" ) 2>&1 )" || rc=$?
        if [ $rc != 0 ] && grep -q "${caso#*:}" <<<"$s"; then ok "para com ${caso%%:*}"; else falha "não parou com ${caso%%:*}"; echo "$s"; fi
    done
}

flatpak_() {
    echo ">> flatpak"
    novo; EDICAO=full
    dentro apt-get install -y -q flatpak desktop-file-utils shared-mime-info gtk-update-icon-cache >"$TRAB/log" 2>&1 || { tail "$TRAB/log"; falha apt; return; }
    mkdir -p "$R/usr/share/gros/flatpak"; echo com.github.reds.LogisimEvolution > "$R/usr/share/gros/flatpak/gros-teste.list"
    dentro flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    dentro flatpak config --system --set languages 'pt;en'
    gancho_para apps-10-flatpak.sh "não instalado" "para com Flatpak que falta"
    # o openh264 tem extra-data: o Flatpak baixa e abre no bwrap, na instalação
    dentro_raiz flatpak install --system --noninteractive -y --or-update flathub com.github.reds.LogisimEvolution org.freedesktop.Platform.openh264//2.5.1 \
        > "$TRAB/log" 2>&1 || { tail -20 "$TRAB/log"; falha "instalar Flatpak com extra-data"; }
    confere "nenhum gatilho reclamou" nao grep -q bwrap "$TRAB/log"
    if s="$(gancho apps-10-flatpak.sh)"; then ok "$(grep -o '1 Flatpaks.*' <<<"$s")"; else falha "gancho apps-10"; echo "$s"; fi
    confere "o tipo de arquivo do programa chegou ao cache" grep -q LogisimEvolution "$R/var/lib/flatpak/exports/share/applications/mimeinfo.cache"
    confere "só português e inglês" sh -c "ls -d '$R'/var/lib/flatpak/runtime/*.Locale/x86_64/*/*-en-pt"
    confere "a montagem não vaza para fora" nao sh -c "grep '$R' /proc/mounts | grep -v -E ' $R/(proc|sys|dev|dev/pts) '"
    anotar_origens || falha "canais"
    python3 "$REPO/tools/manifesto-iso.py" gerar --raiz "$R" --pacotes "$TRAB/pacotes" --origens "$TRAB/origens.tsv" --edicao teste --commit "$(commit_do_repo)" --saida "$TRAB/a.manifest"
    grep -E '^#|^flatpak' "$TRAB/a.manifest" | sed 's/^/    | /'
    confere "Flatpak no manifesto com versão e commit" grep -qP '^flatpak\tcom\.github\.reds\.LogisimEvolution//stable\t[0-9.]+\tflathub@[0-9a-f]{64}$' "$TRAB/a.manifest"
    rm "$R/var/lib/flatpak/exports/share/applications/mimeinfo.cache"
    gancho_para apps-10-flatpak.sh "mimeinfo.cache não rodou" "para com gatilho que não rodou"
}

chaves() {
    echo ">> chaves"
    novo; EDICAO=full
    dentro apt-get install -y -q etckeeper >"$TRAB/log" 2>&1
    dentro apt-get install -y -q ssl-cert default-mysql-server openssh-server open-iscsi postgresql >>"$TRAB/log" 2>&1 || { tail "$TRAB/log"; falha apt; return; }
    cp "$REPO"/dist/gros-core_*.deb "$R/tmp/core.deb"
    dentro apt-get install -y -q --no-install-recommends /tmp/core.deb >>"$TRAB/log" 2>&1 || { tail "$TRAB/log"; falha gros-core; return; }
    cp "$REPO"/dist/gros-repos_*.deb "$R/tmp/repos.deb"
    dentro apt-get install -y -q --no-install-recommends /tmp/repos.deb >>"$TRAB/log" 2>&1 || { tail "$TRAB/log"; falha gros-repos; return; }
    if gancho gros-30-repo-local.sh > "$TRAB/log"; then ok "$(tail -1 "$TRAB/log")"; else falha "gros-30"; tail "$TRAB/log"; return; fi
    dentro /usr/bin/python3 -I /usr/lib/gros/repos/aptlocal.py iniciar > /dev/null       # como se alguém o tivesse ligado na montagem
    : > "$R/etc/machine-id"
    antes="$(python3 "$REPO/tools/sem-segredos.py" "$R" || true)"
    for c in ssh_host_ed25519_key ssl-cert-snakeoil.key /var/lib/mysql/server-key.pem auto.cnf /etc/.git/HEAD /root/.gnupg/gros-apt/private-keys-v1.d; do
        confere "sem o gancho, acusa $c" grep -q -- "$c" <<<"$antes"
    done
    confere "o etckeeper tinha a chave no histórico" dentro git -C /etc cat-file -e HEAD:ssl/private/ssl-cert-snakeoil.key
    if s="$(gancho vivo-90-sem-segredos.sh)"; then ok "$(tail -1 <<<"$s")"; else falha "vivo-90"; echo "$s"; fi
    confere "iSCSI com nome por gerar" grep -qx GenerateName=yes "$R/etc/iscsi/initiatorname.iscsi"
    confere "a marca para o primeiro boot" test -e "$R/var/lib/gros/chaves-da-maquina.refazer"
    confere "a unidade está ligada e é válida" dentro sh -c 'test -e /usr/lib/systemd/system/multi-user.target.wants/gros-chaves-da-maquina.service && systemd-analyze verify gros-chaves-da-maquina.service'
    confere "o apt segue funcionando sem o /etc/.git" dentro apt-get install -y -q hello

    # cada segredo de mentira, plantado sozinho, para a montagem
    planta() {   # CAMINHO CONTEÚDO TRECHO
        mkdir -p "$(dirname "$R$1")"; [ ! -e "$R$1" ] || cp -a "$R$1" "$TRAB/guardado"
        printf '%b\n' "$2" >> "$R$1"
        gancho_para vivo-90-sem-segredos.sh "$1: .*$3" "para com $3 em $1"
        rm -f "$R$1"; [ ! -e "$TRAB/guardado" ] || mv "$TRAB/guardado" "$R$1"
    }
    ssh-keygen -q -t ed25519 -N '' -C mentira -f "$TRAB/mentira" </dev/null
    local miolo; miolo="$(head -c 60 /dev/urandom | base64 -w0 | tr -dc A-Za-z0-9 | head -c 40)"
    planta /opt/coisa/chave "$(cat "$TRAB/mentira")" "chave privada"
    planta /etc/skel/.ssh/id_ed25519 "$(cat "$TRAB/mentira")" "arquivo de SSH"
    planta /root/.claude/.credentials.json '{}' "login do Claude"
    planta /etc/skel/.claude.json '{}' "login do Claude"
    planta /root/.config/gh/hosts.yml 'github.com:' "login do GitHub"
    planta /var/lib/coisa/config "chave: sk-ant-$miolo" "token"
    planta /usr/share/gros/nota "x gh""p_$miolo" "token"
    planta /etc/environment "GITHUB_TOKEN=$miolo" "token"
    planta /etc/NetworkManager/system-connections/casa.nmconnection '[wifi-security]\npsk=mentira' "conexão de rede"
    planta /etc/netplan/90-NM-casa.yaml 'network:' "conexão de rede"
    planta /etc/apt/sources.list.d/x.list 'deb [arch=amd64 trusted=yes] http://exemplo.invalid ./' "sem assinatura"
    planta /etc/apt/sources.list.d/x.sources 'Types: deb\nURIs: http://exemplo.invalid\nSuites: ./\nTrusted: yes' "sem assinatura"
    planta /etc/shadow 'fulano:$y$mentira:1::::::' "tem senha"
    confere "a ISO leva o repositório do GROS" test -s "$R/usr/share/gros/apt-local/dists/resolute/Release"
    for c in root/.gnupg/gros-apt usr/share/keyrings/gros-local.gpg usr/share/gros/apt-local/dists/resolute/InRelease etc/apt/sources.list.d/gros-local.sources; do
        confere "e sem /$c" nao test -e "$R/$c"
    done

    # duas máquinas instaladas pela mesma ISO
    desmontar
    for m in 1 2; do
        rm -rf "$TRAB/m$m"; cp -a --reflink=auto "$R" "$TRAB/m$m"
        chroot "$TRAB/m$m" /usr/lib/gros/chaves-da-maquina refazer >"$TRAB/log" 2>&1 || { tail "$TRAB/log"; falha "refazer na máquina $m"; }
        mount -t proc proc "$TRAB/m$m/proc"
        mkdir -p "$TRAB/m$m/run/mysqld"; chroot "$TRAB/m$m" chown mysql:mysql /run/mysqld
        # o MySQL liga e desliga uma vez: tem de refazer sozinho o certificado e o identificador
        chroot "$TRAB/m$m" sh -c 'mysqld --user=mysql --daemonize --skip-networking --pid-file=/run/mysqld/x.pid >/dev/null 2>&1 && kill "$(cat /run/mysqld/x.pid)"' || falha "o MySQL não ligou na máquina $m"
        for _ in $(seq 60); do [ -e "$TRAB/m$m/run/mysqld/x.pid" ] || break; sleep 0.5; done
        # o que o serviço dele faz ao ligar (open-iscsi)
        chroot "$TRAB/m$m" /usr/lib/open-iscsi/startup-checks.sh || falha "iSCSI na máquina $m"
        umount -l "$TRAB/m$m/proc"
    done
    for c in etc/ssh/ssh_host_ed25519_key etc/ssh/ssh_host_rsa_key etc/ssl/private/ssl-cert-snakeoil.key var/lib/mysql/server-key.pem var/lib/mysql/auto.cnf etc/iscsi/initiatorname.iscsi usr/share/keyrings/gros-local.gpg; do
        confere "/$c: existe e é diferente em duas máquinas" sh -c "[ -s '$TRAB/m1/$c' ] && [ -s '$TRAB/m2/$c' ] && ! cmp -s '$TRAB/m1/$c' '$TRAB/m2/$c'"
    done
    confere "o apt da máquina 1 lê o repositório assinado por ela" sh -c "! chroot '$TRAB/m1' apt-get update 2>&1 | grep -E '^[WE]:.*apt-local' && chroot '$TRAB/m1' apt-cache policy gros-core | grep -q '500 file:/usr/share/gros/apt-local'"
    cp "$TRAB/m2/usr/share/gros/apt-local/dists/resolute/InRelease" "$TRAB/m1/usr/share/gros/apt-local/dists/resolute/InRelease"
    confere "e recusa o assinado pela máquina 2" sh -c "chroot '$TRAB/m1' apt-get update 2>&1 | grep -qE 'NO_PUBKEY|not signed|Missing key'"
    confere "a marca saiu: não roda de novo" nao test -e "$TRAB/m1/var/lib/gros/chaves-da-maquina.refazer"
}

for g in "${@:-tudo}"; do
    case "$g" in
        tudo) ensaio; flatpak_; chaves ;;
        flatpak) flatpak_ ;;
        ensaio|chaves) "$g" ;;
        *) echo "grupo desconhecido: $g" >&2; exit 2 ;;
    esac
done
[ $falhas = 0 ] && echo "FUMAÇA OK" || { echo "FUMAÇA: $falhas falha(s)"; exit 1; }
