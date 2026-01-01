#!/bin/bash
# `gros install` de verdade num Ubuntu 26.04 limpo que só tem os pacotes do GROS em disco, como a ISO deixa (ADR 0024).
#
#   sudo tests/fumaca-instalar.sh [GRUPO...] [--base CHROOT]        (rode 'make deb' antes)
#
#   base            repositório local: prioridade, nome que não existe, listas vazias, aviso, pacote do Ubuntu; o gancho da
#                   ISO que põe o uv e o PlatformIO; o tamanho dos Flatpaks antes de instalar
#   lite            gros-lite inteira pela fonte local, com os ganchos da etapa "gros"; tirar o agente não leva a edição, o desktop nem o kernel
#   eng-cad         apt + Flatpak (FreeCAD)
#   embedded        apt + pipx (PlatformIO) + programa de fornecedor (Arduino IDE)
#   robot-drivers   ROS + os drivers que o GROS compila: precisa de dist/ros/*.deb (make ros-deb), que só a forja tem
#
# Sem grupo: base, eng-cad e embedded. Cada grupo parte de uma cópia nova da base e a apaga no fim.
# Precisa de root, internet e de 3 a 12 GB livres, conforme o grupo.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE=/srv/gros-lab/chroots/resolute
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
GRUPOS=()
while [ $# -gt 0 ]; do
    case "$1" in
        --base) BASE="$2"; shift 2 ;;
        *) GRUPOS+=("$1"); shift ;;
    esac
done
[ ${#GRUPOS[@]} -gt 0 ] || GRUPOS=(base eng-cad embedded)
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
"$RAIZ/tests/base-chroot.sh" "$BASE"
# shellcheck source=tools/trava-pesado.sh
. "$RAIZ/tools/trava-pesado.sh"
pegar_trava_pesado

T=""
limpar() {
    [ -n "$T" ] || return 0
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in dev/pts dev/shm proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    if [ -d "$T/var/lib/gros/agent" ]; then chattr -R -a "$T/var/lib/gros/agent" 2>/dev/null || true; fi      # registro do agente: chattr +a
    rm -rf --one-file-system "$T"
    T=""
}
trap limpar EXIT
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=C.UTF-8 HOME=/root "$@"; }
FALHAS=0
confere() { local d="$1"; shift; if "$@" >"$T/tmp/saida" 2>&1; then echo "  ok     $d"; else echo "  FALHA  $d"; tail -25 "$T/tmp/saida"; FALHAS=$((FALHAS + 1)); fi; }
nao() { ! "$@"; }
instalado() { [ "$(dentro dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" = installed ]; }
diz() { local texto="$1"; shift; [ -n "$texto" ] || return 1; "$@" 2>&1 | tee "$T/tmp/diz" >/dev/null || true; grep -qF -- "$texto" "$T/tmp/diz" || { cat "$T/tmp/diz"; return 1; }; }
gancho() {              # roda um gancho da ISO neste sistema, com o que o iso/construir.sh dá a ele
    (
        # shellcheck disable=SC2034
        R="$T" REPO="$RAIZ" EDICAO="$1" SEM_FORNECEDOR=0 CODINOME=resolute
        log() { echo "$*"; }
        ler() { sed -n "/^\[$1\]/,/^\[/s/^$2 *= *//p" "$RAIZ/distro.conf"; }
        # shellcheck disable=SC1090
        . "$RAIZ/iso/ganchos/$2"
    )
}
aptlocal() { dentro /usr/bin/python3 -I /usr/lib/gros/repos/aptlocal.py "$@"; }
gros_install() {        # roda e mostra o começo (o plano) e o fim; o meio é o apt
    local rc=0 t0=$SECONDS
    dentro gros install "$@" > "$T/tmp/install.log" 2>&1 || rc=$?
    sed -n '/^gros install/,/livre no disco/p; /^AVISO/p; /^pronto/p; /^externos:/p; /^gros:/p' "$T/tmp/install.log" | sed 's/^/    | /'
    echo "    saiu $rc em $((SECONDS - t0)) s; ocupado: $(du -shx "$T" 2>/dev/null | cut -f1)"
    [ $rc = 0 ] || tail -40 "$T/tmp/install.log"
    return $rc
}

preparar() {
    T="$(mktemp -d "$TRAB/fumaca-instalar.XXXXXX")"
    chmod 0755 "$T"
    cp -a --reflink=auto "$BASE/." "$T/"
    mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
    mount -t devpts -o newinstance,ptmxmode=0666 devpts "$T/dev/pts" 2>/dev/null || true
    printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
    cp -L /etc/resolv.conf "$T/etc/resolv.conf"
    # como fica depois do primeiro boot: gros-core, os repositórios de fornecedor e o local ligado, com as listas do apt vazias
    mkdir "$T/tmp/deb"; cp "$RAIZ"/dist/gros-{core,repos}_*.deb "$T/tmp/deb/"
    dentro sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends /tmp/deb/*.deb' \
        > "$T/tmp/prep.log" 2>&1 || { tail -20 "$T/tmp/prep.log"; echo "FALHA: preparo"; exit 1; }
    "$RAIZ/tools/repo-local.sh" "$T" "$RAIZ/dist"
    aptlocal iniciar
    dentro apt-get clean
    rm -rf "$T"/var/lib/apt/lists/* "$T"/var/cache/apt/*.bin
}

grupo_base() {
    confere "nome que não existe explica e sai com erro" diz "não existe o pacote gros-nao-existe" dentro gros install nao-existe
    confere "e o código é 1" sh -c "chroot '$T' gros install nao-existe >/dev/null 2>&1; [ \$? = 1 ]"
    confere "as listas vazias foram atualizadas sozinhas" sh -c "ls '$T'/var/lib/apt/lists | grep -q _Packages"
    confere "programa do Ubuntu: diz como instalar" diz "sudo apt install htop" dentro gros install htop
    confere "a segunda vez não atualiza de novo" nao diz "Atualizando" dentro gros install core
    confere "gros-eng-cad vem do repositório local" diz "500 file:/usr/share/gros/apt-local" dentro apt-cache policy gros-eng-cad
    confere "apt update sem aviso nem erro" sh -c "! chroot '$T' apt-get update 2>&1 | grep -E '^[WE]:'"
    dentro apt-get update -qq
    touch -d '2 days ago' "$T/var/lib/apt/lists" "$T/var/lib/apt/lists/partial"; rm -f "$T/var/lib/apt/periodic/update-success-stamp"
    dentro apt-get update -qq
    confere "apt update sem novidade também conta como atualizado" nao diz "Atualizando" dentro gros install core
    confere "o aviso do metapacote passa pelo índice" diz "clientes não oficiais" dentro apt-cache show gros-extra-jogos
    # assinado "em 2035" é o que vê um PC cujo relógio atrasou
    aptlocal esquecer; dentro env SOURCE_DATE_EPOCH=2051222400 /usr/bin/python3 -I /usr/lib/gros/repos/aptlocal.py iniciar
    confere "o índice é mesmo do futuro" grep -q '^Date: .* 2035' "$T/usr/share/gros/apt-local/dists/resolute/InRelease"
    confere "relógio atrasado não desliga a fonte" sh -c "! chroot '$T' apt-get update 2>&1 | grep -E '^[WE]:'"
    aptlocal esquecer                       # como na montagem da ISO: sem chave
    confere "gancho gros-30 refaz o repositório e o apt o lê" gancho lite gros-30-repo-local.sh
    confere "e não deixa fonte ligada" test ! -e "$T/etc/apt/sources.list.d/gros-local.sources"
    aptlocal iniciar; dentro apt-get update -qq

    # o que a etapa "apps" da ISO deixa: o Flathub cadastrado e as ferramentas do pipx global
    dentro env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq flatpak pipx > "$T/tmp/apps.log" 2>&1 || tail -5 "$T/tmp/apps.log"
    dentro flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    printf 'n\n' | dentro script -qec 'gros install eng-cad estatistica' /dev/null > "$T/tmp/plano" 2>&1 || true
    grep -E 'apt  |Flatpak|fornecedor|livre' "$T/tmp/plano" | sed 's/^/    | /'
    confere "diz o tamanho dos Flatpaks antes" grep -Eq 'Flatpak .*FreeCAD.*até [0-9,]+ GB para baixar, [0-9,]+ GB no disco' "$T/tmp/plano"
    confere "respondi não: nada foi instalado" nao instalado gros-eng-cad
    mkdir -p "$T/usr/share/gros/pipx"
    for m in gros-dev-native gros-embedded; do dpkg-deb --fsys-tarfile "$RAIZ"/dist/${m}_*.deb | tar -x -C "$T" ./usr/share/gros/pipx; done
    confere "gancho apps-20 instala o uv e o PlatformIO" gancho full apps-20-pipx.sh
    confere "uv na versão da lista, neste processador" diz "uv $(sed -n 's/^uv==//p' "$T/usr/share/gros/pipx/gros-dev-native.list")" dentro /usr/local/bin/uv --version
    confere "o uv cria um ambiente com o Python do sistema" dentro /usr/local/bin/uv venv --python /usr/bin/python3 /tmp/amb
    confere "gros apps list não acusa falta" nao diz FALTA dentro gros apps list
    echo "    /opt/pipx: $(du -sh "$T/opt/pipx" | cut -f1)"

    mv "$T/etc/apt/sources.list.d/gros-local.sources" "$T/tmp/"
    dentro apt-get update -qq
    confere "sem a fonte, explica" diz "sudo gros repos sincronizar" dentro gros install eng-cad
    dentro gros repos sincronizar > /dev/null; dentro apt-get update -qq
    confere "e o que ele ensina resolve" diz "500 file:/usr/share/gros/apt-local" dentro apt-cache policy gros-eng-cad
}

grupo_eng-cad() {
    confere "gros install eng-cad" gros_install eng-cad; cat "$T/tmp/saida"
    confere "o apt instalou" instalado gros-eng-cad
    confere "FreeCAD está no Flatpak do sistema" diz org.freecad.FreeCAD dentro flatpak list --system --app --columns=application
    confere "gros apps list não acusa falta" nao diz FALTA dentro gros apps list
    confere "repetir não faz nada" diz "já instalado" dentro gros install eng-cad
    confere "gros remove oferece o Flatpak órfão" diz "Ninguém mais pede: org.freecad.FreeCAD" dentro gros remove eng-cad
    confere "e removeu" nao instalado gros-eng-cad
}

grupo_embedded() {
    confere "gros install embedded" gros_install embedded; cat "$T/tmp/saida"
    confere "pio na versão da lista" diz "$(sed -n 's/^platformio==//p' "$T/usr/share/gros/pipx/gros-embedded.list")" dentro /usr/local/bin/pio --version
    confere "arduino-ide instalado pela receita" instalado arduino-ide
    confere "marcado como automático (sai com o metapacote)" diz arduino-ide dentro apt-mark showauto arduino-ide
    confere "nenhum download ficou no disco" sh -c "[ -z \"\$(find '$T/var/cache/gros/externos' '$T/var/cache/apt/archives' -type f ! -name lock)\" ]"
    confere "gros apps list não acusa falta" nao diz FALTA dentro gros apps list
    dentro useradd -m teste
    confere "usuário comum vê o pipx global e o externo" nao diz FALTA dentro setpriv --reuid=teste --regid=teste --clear-groups gros apps list
    confere "repetir não faz nada" diz "já instalado" dentro gros install embedded
}

grupo_robot-drivers() {
    confere "gros install robot-drivers" gros_install robot-drivers; cat "$T/tmp/saida"
    confere "driver compilado pelo GROS veio do repositório local" instalado ros-lyrical-ldlidar-stl-ros2
    confere "repetir não faz nada" diz "já instalado" dentro gros install robot-drivers
}

grupo_lite() {
    confere "gros install lite" gros_install lite --sim; cat "$T/tmp/saida"
    confere "o agente veio junto (recomendado)" instalado gros-agent
    confere "os .deb baixados não ficaram no disco" sh -c "[ -z \"\$(find '$T/var/cache/apt/archives' -name '*.deb')\" ]"
    confere "gancho gros-10: a edição está completa" gancho lite gros-10-edicao-completa.sh
    dentro apt-get -s remove gros-agent > "$T/tmp/remv" 2>&1 || true
    echo "    apt-get -s remove gros-agent tira: $(sed -n 's/^Remv \([^ ]*\).*/\1/p' "$T/tmp/remv" | tr '\n' ' ')"
    confere "apt remove gros-agent não leva edição, desktop nem kernel" nao grep -E '^Remv (gros-(lite|desktop|core|theme|boas-vindas)|plasma|linux-image)' "$T/tmp/remv"
    confere "e nada disso vira sobra do autoremove" nao sh -c "chroot '$T' apt-get -s --auto-remove remove gros-agent | grep -E '^Remv (gros-(lite|desktop|core)|plasma-desktop)'"
    confere "gros remove desktop é recusado" diz recusado dentro gros remove desktop --sim
    confere "gros remove agent" dentro gros remove agent --sim
    confere "gancho gros-10 para a montagem sem o agente" diz "saiu sem: gros-agent gros-mcp" gancho lite gros-10-edicao-completa.sh
    confere "o agente saiu e a edição ficou" sh -c "[ \"\$(chroot '$T' dpkg-query -W -f='\${db:Status-Status} ' gros-lite gros-desktop)\" = 'installed installed ' ] && [ \"\$(chroot '$T' dpkg-query -W -f='\${db:Status-Status}' gros-agent)\" != installed ]"
}

for g in "${GRUPOS[@]}"; do
    declare -F "grupo_$g" >/dev/null || { echo "grupo desconhecido: $g" >&2; exit 2; }
    echo ">> $g"
    preparar
    "grupo_$g"
    limpar
done
[ $FALHAS = 0 ] && echo "FUMAÇA-INSTALAR: tudo certo (${GRUPOS[*]})" || { echo "FUMAÇA-INSTALAR: $FALHAS falha(s)"; exit 1; }
