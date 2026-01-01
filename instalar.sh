#!/bin/bash
# Converte um Kubuntu 26.04 instalado em GROS (plano 10, Fase 1; ADR 0039).
#
#   sudo ./instalar.sh lite|full --repo ONDE [--chave IMPRESSÃO] [--sem-assinatura] [--simular] [--sim] [--com-apps] [--hardware-real]
#
#   --repo ONDE        de onde vêm os gros-*: a pasta gros-apt feita pelo "gros distro exportar" num PC com GROS, ou a do
#                      tools/repo-apt.sh. Também aceita endereço http(s) da sua rede, com --sem-assinatura.
#   --chave IMPRESSÃO  a chave que o "gros distro exportar" mostrou, para não perguntar. Com ela, pasta sem assinatura é recusada.
#   --sem-assinatura   aceita o --repo http(s). Só na sua rede: quem estiver no caminho troca o pacote.
#   --simular          confere tudo, mostra o que mudaria e sai sem mudar nada
#   --sim              não pergunta nada (os Flatpaks continuam de fora: ver --com-apps)
#   --com-apps         aceita baixar os Flatpaks da edição sem perguntar
#   --hardware-real    deixa rodar fora de máquina virtual (só depois do Portão de Instalação Real, plano 9.7)
#
# Rodar de novo é seguro: só completa o que falta. O log fica em /var/log/gros/. Nunca reinicia sozinho.
# A ordem importa: tudo é conferido, simulado e BAIXADO antes de o primeiro programa sair. Se a rede cair até ali,
# o Kubuntu continua como estava.
#
# Teste: GROS_RAIZ é a raiz onde se lê e grava arquivo (padrão: /); GROS_SYS, o /sys.
set -euo pipefail
export LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive

REPO_GIT="$(cd "$(dirname "$0")" && pwd)"
RAIZ="${GROS_RAIZ:-}"
SYS="${GROS_SYS:-$RAIZ/sys}"
FONTE_TEMP="$RAIZ/etc/apt/sources.list.d/instalador-gros.sources"
COPIA_REPO="$RAIZ/var/cache/gros-instalar"
SOBRA="snap-antes-do-gros"           # nome que a pasta ~/snap ganha
GRUPOS="dialout plugdev video render kvm"

passo() { printf '\n>> %s\n' "$*"; }
diz()   { printf '   %s\n' "$*"; }
aviso() { printf '   AVISO: %s\n' "$*" >&2; }
erro()  { printf '\ninstalar.sh: ERRO: %s\n' "$*" >&2; exit 1; }
uso()   { sed -n '2,/^set -euo/{/^#/s/^# \{0,1\}//p}' "$0"; }

# ---------------------------------------------------------------- opções
EDICAO=""; REPO=""; CHAVE=""; SEM_ASSINATURA=0; SIMULAR=0; SIM=0; COM_APPS=0; HARDWARE_REAL=0
ARGS=("$@")
while [ $# -gt 0 ]; do
    case "$1" in
        lite|full) EDICAO="$1" ;;
        --repo) [ $# -gt 1 ] || erro "--repo pede uma pasta ou um endereço"; REPO="$2"; shift ;;
        --chave) [ $# -gt 1 ] || erro "--chave pede a impressão digital que o 'gros distro exportar' mostrou"; CHAVE="$2"; shift ;;
        --sem-assinatura) SEM_ASSINATURA=1 ;;
        --simular) SIMULAR=1 ;;
        --sim) SIM=1 ;;
        --com-apps) COM_APPS=1 ;;
        --hardware-real) HARDWARE_REAL=1 ;;
        -h|--help) uso; exit 0 ;;
        *) echo "opção desconhecida: $1" >&2; uso >&2; exit 2 ;;
    esac
    shift
done
[ -n "$EDICAO" ] || { uso >&2; exit 2; }
[ "$(id -u)" = 0 ] || erro "precisa de administrador. Rode: sudo $0 ${ARGS[*]}"

# a conversão leva mais que o tempo de o Plasma suspender o PC parado
if [ -z "${GROS_INIBIDO:-}" ] && [ -d "$RAIZ/run/systemd/system" ] && command -v systemd-inhibit >/dev/null; then
    GROS_INIBIDO=1 exec systemd-inhibit --what=sleep:idle:handle-lid-switch --who=GROS --why="convertendo o sistema em GROS" \
        "$BASH" "$REPO_GIT/$(basename "$0")" "${ARGS[@]}"
fi

ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c[sys.argv[2]].get(sys.argv[3], ""))' "$REPO_GIT/distro.conf" "$1" "$2" | tr -d '\r'; }
confirmar() {      # confirmar "pergunta" -> 0 se a pessoa digitou SIM
    local r=""
    [ "$SIM" = 1 ] && return 0
    [ -t 0 ] || erro "a confirmação precisa de um terminal (ou de --sim, se você já decidiu)"
    printf '\n%s\nPara confirmar, digite SIM: ' "$1"
    read -r r || true
    [ "${r^^}" = SIM ]
}
instalado() { [ "$(dpkg-query -W -f='${db:Status-Abbrev}' "$1" 2>/dev/null | cut -c1-2)" = ii ]; }
apt_() { apt-get -o DPkg::Lock::Timeout=600 -o Dpkg::Use-Pty=0 "$@"; }
casas() { getent passwd | awk -F: -v r="$RAIZ" '$3 >= 1000 && $3 < 60000 {print r $6}'; }      # pasta pessoal de cada pessoa
como_usuario() { runuser -u "$USUARIO" -- env HOME="$CASA" USER="$USUARIO" LOGNAME="$USUARIO" "$@"; }

# ---------------------------------------------------------------- 1. conferências (nada muda aqui)
LOG_DIR="$RAIZ/var/log/gros"; mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/instalar-$(date +%Y%m%d-%H%M%S).log"
TRAB="$(mktemp -d)"
exec 3>&1 4>&2 > >(trap '' INT; exec tee -a "$LOG") 2>&1
TEE=$!

REPOS_NOVO=0; TERMINOU=0; SNAPS_MEXIDOS=()
sair() {
    local cod=$?
    set +e
    rm -f "$FONTE_TEMP"
    rm -rf "$COPIA_REPO" "$TRAB"
    if [ "$cod" != 0 ]; then
        printf '\nParou no meio (código %s). O que foi feito está em %s\n' "$cod" "$LOG"
        [ "$TERMINOU" = 1 ] || echo "Resolvido o problema, rode o mesmo comando de novo: ele continua de onde parou."
    fi
    exec 1>&3 2>&4 3>&- 4>&-
    wait "$TEE" 2>/dev/null
    exit "$cod"
}
trap sair EXIT
trap 'exit 130' INT TERM

NOME="$(ler distro nome)"; VERSAO="$(ler distro versao)"; CODINOME="$(ler distro codinome_base)"
passo "$NOME $VERSAO, edição $EDICAO: conferindo esta máquina"
campo() { sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}\$/\1/p" "$RAIZ/etc/os-release" | head -1; }
[ "$(campo VERSION_CODENAME)" = "$CODINOME" ] \
    || erro "este sistema é '$(campo PRETTY_NAME)'; o $NOME precisa do Kubuntu 26.04 ($CODINOME). Instale ou atualize o Kubuntu antes."
[ "$(dpkg --print-architecture)" = amd64 ] || erro "só existe $NOME para PC de 64 bits (amd64); este é $(dpkg --print-architecture)."

FS="$(findmnt -no FSTYPE / || true)"
if [ "$FS" = overlay ] || [ -d "$RAIZ/run/casper" ] || [ -d "$RAIZ/cdrom/casper" ] || grep -qw boot=casper "$RAIZ/proc/cmdline" 2>/dev/null; then
    erro "esta é uma sessão ao vivo (pendrive): o que mudar aqui some ao desligar. Instale o Kubuntu no disco e rode lá."
fi
if [ "$(systemd-detect-virt 2>/dev/null || true)" = none ] && [ "$HARDWARE_REAL" = 0 ]; then
    erro "esta é uma máquina de verdade, e o $NOME ainda não passou pelo Portão de Instalação Real (plano 9.7).
  Use uma máquina virtual. Com o portão aberto, repita com --hardware-real."
fi

USUARIO="${SUDO_USER:-}"
if [ -z "$USUARIO" ] || [ "$USUARIO" = root ]; then
    erro "não sei quem é o usuário desta máquina. Entre com o seu usuário e rode com sudo, não direto como root."
fi
CASA="$RAIZ$(getent passwd "$USUARIO" | cut -d: -f6)"
[ -d "$CASA" ] || erro "a pasta pessoal de $USUARIO não existe ($CASA)."

[ -z "$(dpkg --audit)" ] || erro "há pacote instalado pela metade. Rode: sudo dpkg --configure -a && sudo apt-get -f install"
apt_ check >/dev/null || erro "o apt está com dependência quebrada. Rode: sudo apt-get -f install"

livre_mb() { df -Pm "${RAIZ:-/}" | awk 'NR == 2 {print $4}'; }
PRONTO=0; instalado "gros-$EDICAO" && PRONTO=1
MINIMO=15000; [ "$EDICAO" = full ] && MINIMO=45000
if [ "$PRONTO" = 0 ] && [ "$(livre_mb)" -lt "$MINIMO" ]; then
    erro "faltam espaço em disco: a edição $EDICAO pede $((MINIMO / 1000)) GB livres e há $(($(livre_mb) / 1000)) GB."
fi
diz "$(campo PRETTY_NAME), raiz em $FS, $(($(livre_mb) / 1000)) GB livres, usuário $USUARIO"

if [ "$FS" != btrfs ] && [ "$PRONTO" = 0 ] && [ "$SIMULAR" = 0 ]; then
    aviso "a raiz é $FS, não btrfs: NÃO HÁ VOLTA ATRÁS. Nem esta conversão nem as instalações futuras poderão ser
          desfeitas por snapshot (gros snapshot undo). Para ter isso, reinstale o Kubuntu escolhendo btrfs."
    confirmar "Continuar mesmo assim, sem volta atrás?" || { TERMINOU=1; echo "Nada foi mudado."; exit 0; }
fi

# ---------------------------------------------------------------- 2. repositórios
fonte_temporaria() {     # fonte_temporaria URI CONFIANÇA: só enquanto o instalador roda; depois vale o repositório deste PC, assinado
    mkdir -p "$(dirname "$FONTE_TEMP")"
    printf 'Types: deb\nURIs: %s\nSuites: %s\nComponents: main\nArchitectures: amd64\n%s\n' "$1" "$CODINOME" "$2" > "$FONTE_TEMP"
}
conferir_chave() {       # a cópia do que outro PC exportou: a assinatura confere, e alguém reconhece a chave de quem assinou
    local quem
    if ! command -v gpgv >/dev/null; then
        apt_ install -y -q --no-install-recommends gpgv > "$TRAB/gpgv.log" 2>&1 || { tail -5 "$TRAB/gpgv.log"; erro "não consegui instalar o gpgv, que confere a assinatura."; }
    fi
    quem="$(python3 -I "$REPO_GIT/packages/gros-repos/raiz/usr/lib/gros/repos/aptlocal.py" conferir --suite "$CODINOME" "$COPIA_REPO")" \
        || erro "$REPO foi mexido depois de exportado, ou a cópia está incompleta. Exporte de novo no outro PC."
    diz "assinado pelo PC com a chave $quem"
    if [ -n "$CHAVE" ]; then
        [ "$(tr -d '[:space:]' <<< "$CHAVE" | tr '[:lower:]' '[:upper:]')" = "$quem" ] || erro "não é a chave que você disse em --chave. Não continuo."
    else
        [ "$SIM" = 0 ] || erro "com --sim ninguém confere essa chave. Compare com a que o 'gros distro exportar' mostrou e acrescente: --chave $quem"
        confirmar "É a chave que o 'gros distro exportar' mostrou no outro PC?" || { TERMINOU=1; echo "Nada foi mudado."; exit 0; }
        CHAVE="$quem"
    fi
}
atualizar() {
    apt_ update -q -o APT::Update::Error-Mode=any > "$TRAB/update.log" 2>&1 && return 0
    grep -E '^(E|W|Err)' "$TRAB/update.log" | head -8 || tail -5 "$TRAB/update.log"
    erro "o apt não conseguiu ler os repositórios (linhas acima). Confira a internet; se o que falhou é um repositório que
  você acrescentou, desligue-o em /etc/apt/sources.list.d e rode de novo."
}

passo "repositórios"
case "$REPO" in
    "") erro "diga de onde vêm os pacotes do $NOME: sudo $0 $EDICAO --repo PASTA
  A pasta sai do 'gros distro exportar', num PC com $NOME, ou do tools/repo-apt.sh." ;;
    http://*|https://*)
        [ -z "$CHAVE" ] || erro "--chave só vale com --repo PASTA: a assinatura de um endereço não é conferida aqui."
        [ "$SEM_ASSINATURA" = 1 ] || erro "não há como conferir quem assinou $REPO. Copie a pasta para este PC e use --repo PASTA.
  Se o endereço é de uma máquina sua, na sua rede, acrescente --sem-assinatura."
        aviso "repositório sem assinatura em $REPO: nada garante de quem são os pacotes."
        fonte_temporaria "$REPO" "Trusted: yes" ;;
    *)
        [ -f "$REPO/dists/$CODINOME/Release" ] || erro "$REPO não é um repositório do $NOME (falta dists/$CODINOME/Release)."
        # cópia fora da pasta pessoal: o apt baixa como o usuário _apt, que não entra em /home/<você>
        rm -rf "$COPIA_REPO"; mkdir -p "$COPIA_REPO"; chmod 0755 "$COPIA_REPO"
        cp -r --reflink=auto "$REPO/dists" "$REPO/pool" "$COPIA_REPO/"
        confianca="Trusted: yes"
        if [ -e "$REPO/chave-publica.gpg" ] || [ -e "$REPO/dists/$CODINOME/InRelease" ]; then      # veio do gros distro exportar
            cp "$REPO/chave-publica.gpg" "$COPIA_REPO/" || erro "$REPO está incompleta: falta a chave-publica.gpg. Exporte de novo no outro PC."
            conferir_chave
            # daqui em diante quem confere índice e pacotes é o apt; Check-Date: o relógio dos dois PCs pode não bater
            confianca="Signed-By: ${COPIA_REPO#"$RAIZ"}/chave-publica.gpg"$'\n'"Check-Date: no"
        elif [ -n "$CHAVE" ]; then
            erro "$REPO não tem assinatura, então não dá para conferir a --chave. Não continuo."
        else
            aviso "$REPO não tem assinatura: o conteúdo vale pela confiança que você tem em quem montou a pasta."
        fi
        chmod -R a+rX "$COPIA_REPO"
        fonte_temporaria "file:${COPIA_REPO#"$RAIZ"}" "$confianca" ;;
esac
atualizar
apt-get -s autoremove 2>/dev/null | awk '$1 == "Remv" {print $2}' | sort > "$TRAB/orfaos-antes"
if ! instalado gros-repos; then
    apt_ install -y -q gros-repos > "$TRAB/repos.log" 2>&1 \
        || { tail -15 "$TRAB/repos.log"; erro "não consegui instalar o gros-repos (acima). O endereço em --repo está certo?"; }
    REPOS_NOVO=1
fi
"$RAIZ/usr/lib/gros/repos/fontes" verificar > "$TRAB/chaves.log" || { cat "$TRAB/chaves.log"; erro "a chave de um fornecedor não confere: não continuo."; }
atualizar
diz "$NOME, ROS, Claude, Firefox e VS Code: chaves conferidas e índices lidos"
desistir() {             # volta ao que era antes de o gros-repos entrar
    TERMINOU=1
    [ "$REPOS_NOVO" = 0 ] || apt_ purge -y -q gros-repos >/dev/null 2>&1 || aviso "o gros-repos ficou. Para tirar: sudo apt purge gros-repos"
    echo "Nada foi mudado."
    exit 0
}

# ---------------------------------------------------------------- 3. o plano, simulado
passo "o que vai mudar"
QUERO=("gros-$EDICAO" gros-hw)
SAEM=()                  # o que o gros-desktop recusa, e os atalhos do Ubuntu que só abrem snap (thunderbird, chromium)
for p in snapd plasma-discover-backend-snap modemmanager brltty; do instalado "$p" && SAEM+=("$p"); done
while read -r p; do
    if [ "$p" = firefox ]; then QUERO+=(firefox); else SAEM+=("$p"); fi
done < <(dpkg-query -W -f='${db:Status-Abbrev} ${Package} ${Version}\n' | awk '$1 == "ii" && $3 ~ /:1snap1-/ {print $2}')

# placa NVIDIA: quem decide é o mesmo gros-gpu-escolher do sistema instalado, com a lista de placas do driver
placa_nvidia() {
    local driver escolhedor="$REPO_GIT/packages/gros-hw-nvidia/raiz/usr/lib/gros/hw/gpu-escolher"
    driver="$(grep -o 'nvidia-driver-[0-9]*-open' "$REPO_GIT/packages/gros-hw-nvidia/control" | head -1)"
    apt-cache show --no-all-versions "$driver" 2>/dev/null | grep '^Modaliases:' > "$TRAB/modaliases" || return 1
    : > "$TRAB/cmdline"; mkdir -p "$TRAB/run"
    GROS_SYS="$SYS" GROS_CMDLINE="$TRAB/cmdline" GROS_RUN="$TRAB/run" GROS_MODALIASES="$TRAB/modaliases" sh "$escolhedor" >/dev/null
    grep -qx 'escolha=nvidia' "$TRAB/run/gros/gpu-escolha"
}
opcoes_apt=(-q --purge --allow-downgrades -o Dpkg::Options::=--force-confold)
simular() {              # simular PACOTE... -> $TRAB/plano; 1 se o apt não acha solução
    apt_ -s install "${opcoes_apt[@]}" "$@" "${SAEM[@]/%/-}" > "$TRAB/plano" 2>&1
}
entra_dkms() { grep -E '^Inst (dkms|[^ ]*-dkms(-[^ ]*)?) \(' "$TRAB/plano"; }      # "[versão]" antes do "(" = já estava aqui
if placa_nvidia; then
    if simular "${QUERO[@]}" gros-hw-nvidia && ! entra_dkms >/dev/null; then
        QUERO+=(gros-hw-nvidia)
        diz "placa NVIDIA aceita pelo driver: entra o gros-hw-nvidia"
    else
        aviso "há placa NVIDIA, mas o driver assinado não entra neste sistema sem compilar módulo (dkms). Fica o driver livre."
    fi
fi
if ! simular "${QUERO[@]}"; then
    grep -A12 -E 'unmet dependencies|^E:|Depends:' "$TRAB/plano" | head -20 || tail -20 "$TRAB/plano"
    erro "o apt não consegue montar a edição $EDICAO (acima). Se faltam rstudio, arduino-ide ou ros-lyrical-ldlidar*, o repositório
  foi feito sem eles: a Full pede tools/repo-apt.sh --incluir ros,extras."
fi
if entra_dkms; then erro "a instalação traria módulo de kernel compilado aqui (acima), que não carrega com Secure Boot. Não continuo."; fi

awk '$1 == "Remv" || $1 == "Purg" {print $2}' "$TRAB/plano" | sort -u > "$TRAB/saem"
ESSENCIAIS='^(linux-image-.*|linux-generic.*|network-manager|sddm|plasma-desktop|plasma-workspace|kwin-wayland|sudo|sudo-rs|systemd|grub-(pc|efi-amd64)(-signed)?|shim-signed)$'
if grep -E "$ESSENCIAIS" "$TRAB/saem"; then
    erro "o apt resolveu a instalação tirando pacote essencial (acima). Não continuo."
fi
: > "$TRAB/voltam"       # versão que desce: só o Firefox pode (o do Ubuntu, 1:1snap1, é "maior" que o da Mozilla)
while read -r pacote velha nova; do
    if dpkg --compare-versions "$nova" lt "$velha"; then echo "$pacote" >> "$TRAB/voltam"; fi
done < <(awk '$1 == "Inst" && $3 ~ /^\[/ {gsub(/[][]/, "", $3); sub(/^\(/, "", $4); print $2, $3, $4}' "$TRAB/plano")
if grep -vx firefox "$TRAB/voltam"; then erro "a instalação traria versão mais velha destes pacotes (acima). Não continuo."; fi

listar_snaps() { snap list 2>/dev/null | awk 'NR > 1 {print $1}'; }
SNAPS=""
if instalado snapd; then
    if [ -d "$RAIZ/run/systemd/system" ]; then timeout 300 snap wait system seed.loaded 2>/dev/null || true; fi
    SNAPS="$(listar_snaps || true)"
    if [ -z "$SNAPS" ] && compgen -G "$RAIZ/var/lib/snapd/snaps/*.snap" >/dev/null; then
        erro "há programas em snap, mas o snapd não responde. Rode: sudo systemctl start snapd"
    fi
fi

ENTRAM="$(grep -c '^Inst ' "$TRAB/plano" || true)"
MUDA=1; if [ "$ENTRAM" = 0 ] && [ ! -s "$TRAB/saem" ]; then MUDA=0; fi
if [ "$MUDA" = 0 ]; then
    diz "pacotes: tudo em dia"
else
    # o apt recusa por conta própria (--assume-no) e, antes, diz quanto baixa e quanto ocupa
    apt_ install --assume-no "${opcoes_apt[@]}" "${QUERO[@]}" "${SAEM[@]/%/-}" > "$TRAB/tamanho" 2>&1 || true
    em_mb() { awk -v u="$1" -v n="$2" 'BEGIN {gsub(/,/, "", n); f = u == "GB" ? 1000 : u == "MB" ? 1 : 0.001; printf "%d", n * f + 0.5}'; }
    read -r n u < <(sed -n 's/^Need to get \([0-9.,]*\) \([kMG]\{0,1\}B\).*/\1 \2/p' "$TRAB/tamanho"; echo "0 MB"); BAIXA="$(em_mb "$u" "$n")"
    read -r n u < <(sed -n 's/^After this operation, \([0-9.,]*\) \([kMG]\{0,1\}B\) of additional.*/\1 \2/p' "$TRAB/tamanho"; echo "0 MB"); OCUPA="$(em_mb "$u" "$n")"
    diz "entram ou atualizam $ENTRAM pacotes: $BAIXA MB para baixar, $OCUPA MB no disco"
    [ ! -s "$TRAB/saem" ] || diz "saem: $(tr '\n' ' ' < "$TRAB/saem")"
    if [ $((BAIXA + OCUPA + 2000)) -gt "$(livre_mb)" ]; then
        erro "não cabe: precisa de $(((BAIXA + OCUPA + 2000) / 1000)) GB livres e há $(($(livre_mb) / 1000)) GB."
    fi
fi
if [ -n "$SNAPS" ]; then
    programas="$(snap list 2>/dev/null | awk 'NR > 1 && $NF !~ /base|snapd/ && $1 !~ /^(bare|core[0-9]*|gnome-.*|gtk-common-themes|mesa-.*|kf[56]-.*|snapd.*)$/ {print $1}' | tr '\n' ' ')"
    aviso "o $NOME não usa snap. Saem estes programas: ${programas:-nenhum (só peças do próprio snap)}"
    diz "os dados deles ficam em ~/$SOBRA; o perfil do Firefox (favoritos e senhas) passa para o Firefox novo"
fi
[ "$SIMULAR" = 0 ] || { echo; desistir; }
if [ "$MUDA" = 1 ] || [ -n "$SNAPS" ]; then
    confirmar "Feche os outros programas. Converter este Kubuntu em $NOME $EDICAO?" || desistir
fi

# ---------------------------------------------------------------- 4. pacotes
ATALHOS="$CASA/.config/kglobalshortcutsrc"       # como estava antes de os pacotes do GROS chegarem
[ ! -f "$ATALHOS" ] || cp "$ATALHOS" "$TRAB/atalhos-antes"
if [ "$MUDA" = 1 ]; then
    passo "baixando (o sistema ainda não mudou)"
    apt_ install -y --download-only "${opcoes_apt[@]}" "${QUERO[@]}" "${SAEM[@]/%/-}" > "$TRAB/baixar.log" 2>&1 \
        || { grep -E '^(E|W|Err)' "$TRAB/baixar.log" | tail -8; erro "o download falhou. Nada saiu do lugar; confira a internet."; }
fi

ANTES="antes de virar GROS"
if [ "$FS" = btrfs ] && [ "$PRONTO" = 0 ]; then
    passo "snapshot de como o sistema está agora"
    apt_ install -y -q --no-install-recommends snapper btrfs-progs >> "$TRAB/snapper.log" 2>&1 || true
    N=""
    if [ -e "$RAIZ/etc/snapper/configs/root" ] || snapper --no-dbus -c root create-config / >> "$TRAB/snapper.log" 2>&1; then
        N="$(snapper --no-dbus -c root list --columns number,description 2>/dev/null | awk -F'|' -v d="$ANTES" 'index($2, d) {gsub(/[^0-9]/, "", $1); print $1; exit}')"
        [ -n "$N" ] || N="$(snapper --no-dbus -c root create --print-number --cleanup-algorithm number --userdata important=yes --description "$ANTES" 2>> "$TRAB/snapper.log" || true)"
    fi
    if [ -n "$N" ]; then
        diz "snapshot $N. Para desfazer a conversão inteira depois: sudo snapper -c root undochange $N..0, e reiniciar"
        diz "(não traz de volta os programas em snap nem o que está em /home)"
    else
        tail -5 "$TRAB/snapper.log"
        aviso "não consegui tirar o snapshot: a conversão não terá volta atrás."
        confirmar "Continuar mesmo assim?" || { diz "(o pacote snapper ficou instalado)"; desistir; }
    fi
fi

if [ -n "$SNAPS" ]; then
    passo "tirando os snaps"
    while read -r h; do
        [ -d "$h/snap" ] || continue
        [ ! -e "$h/$SOBRA" ] || erro "$h/$SOBRA já existe. Mude o nome dela e rode de novo."
        mv "$h/snap" "$h/$SOBRA"                # sem isto o "snap remove" apagaria os dados
        SNAPS_MEXIDOS+=("$h")
    done < <(casas)
    for _ in 1 2 3 4 5 6; do                    # as bases só saem depois dos programas que as usam
        for s in $(listar_snaps); do snap remove --purge "$s" >> "$TRAB/snap.log" 2>&1 || true; done
        [ -n "$(listar_snaps)" ] || break
    done
    if [ -n "$(listar_snaps)" ]; then
        tail -5 "$TRAB/snap.log"
        for h in "${SNAPS_MEXIDOS[@]}"; do [ -e "$h/snap" ] || mv "$h/$SOBRA" "$h/snap"; done
        erro "não consegui tirar: $(listar_snaps | tr '\n' ' '). Feche os programas e rode de novo."
    fi
fi

if [ "$MUDA" = 1 ]; then
    passo "instalando (de 10 minutos a mais de uma hora)"
    apt_ install -y "${opcoes_apt[@]}" "${QUERO[@]}" "${SAEM[@]/%/-}" > "$LOG_DIR/instalar-apt.log" 2>&1 || {
        tail -25 "$LOG_DIR/instalar-apt.log"
        erro "o apt parou no meio (acima; inteiro em $LOG_DIR/instalar-apt.log).
  Rode: sudo dpkg --configure -a && sudo apt-get -f install    e depois este comando de novo."; }
    # sem o metapacote kubuntu-desktop, um "apt autoremove" futuro levaria os programas que vieram com ele
    apt-get -s autoremove 2>/dev/null | awk '$1 == "Remv" && $2 !~ /^linux-/ {print $2}' | sort | comm -13 "$TRAB/orfaos-antes" - > "$TRAB/orfaos"
    [ ! -s "$TRAB/orfaos" ] || xargs apt-mark manual < "$TRAB/orfaos" >/dev/null
    apt-get clean
fi
if [ -d "$COPIA_REPO/pool" ]; then      # os pacotes ficam no repositório local, de onde o GROS se atualiza (ADR 0018)
    origem=("$COPIA_REPO/pool"); [ -z "$CHAVE" ] || origem=("--chave=$CHAVE" "$COPIA_REPO")      # a chave fica conhecida
    if python3 -I "$RAIZ/usr/lib/gros/repos/aptlocal.py" publicar --sim --de instalar.sh "${origem[@]}" > "$TRAB/local.log" 2>&1; then
        diz "repositório do $NOME neste PC: $(grep -m1 -oE '^(publicado: [0-9]+ pacote|nada novo)[^.]*' "$TRAB/local.log" || echo pronto)"
    else
        cat "$TRAB/local.log"
        aviso "os pacotes não entraram no repositório deste PC: o 'gros install' e as atualizações do $NOME dependem dele.
          Para tentar de novo: gros distro publicar $REPO"
    fi
else
    aviso "o repositório do $NOME neste PC ficou vazio, porque --repo é um endereço. Para o 'gros install' e as atualizações:
          copie a pasta para este PC e rode: gros distro publicar PASTA"
fi

# ---------------------------------------------------------------- 5. o usuário
passo "usuário $USUARIO"
for g in $GRUPOS; do
    getent group "$g" >/dev/null || groupadd --system "$g"
    if ! id -nG "$USUARIO" | tr ' ' '\n' | grep -qx "$g"; then usermod -aG "$g" "$USUARIO"; diz "entrou no grupo $g"; fi
done

while read -r h; do      # perfil do Firefox do snap -> ~/.mozilla, marcado como o do Firefox em /usr/lib/firefox
    velho="$h/$SOBRA/firefox/common/.mozilla"
    [ -f "$velho/firefox/profiles.ini" ] && [ ! -e "$h/.mozilla/firefox" ] || continue
    mkdir -p "$h/.mozilla"; cp -a --reflink=auto "$velho/firefox" "$h/.mozilla/"
    chown --reference="$velho" "$h/.mozilla"
    sed -i 's/^\[Install[0-9A-F]*\]/[Install4F96D1932A9F858E]/' "$h/.mozilla/firefox/profiles.ini"
    rm -f "$h/.mozilla/firefox/installs.ini"
    diz "perfil do Firefox copiado para $h/.mozilla (se ele abrir vazio: about:profiles)"
done < <(casas)

# atalhos: o /etc/skel só vale para usuário novo. Entra o que falta; o que a pessoa já tinha escolhido fica.
SKEL="$RAIZ/etc/skel/.config/kglobalshortcutsrc"
if [ -f "$SKEL" ]; then
    cp "$SKEL" "$TRAB/atalhos-gros"; [ -e "$TRAB/atalhos-antes" ] || : > "$TRAB/atalhos-antes"
    chmod 0755 "$TRAB"; chmod 0644 "$TRAB"/atalhos-*
    como_usuario python3 - "$ATALHOS" "$TRAB/atalhos-gros" "$TRAB/atalhos-antes" <<'PY'
import os, re, sys, time

alvo, padrao, antes = sys.argv[1:]


def ler(arq):
    """{(grupo, chave): valor} de um arquivo do KConfig."""
    itens, grupo = {}, ""
    if os.path.exists(arq):
        for linha in open(arq, encoding="utf-8", errors="surrogateescape").read().splitlines():
            if linha.startswith("["):
                grupo = linha.strip()
            elif "=" in linha and not linha.startswith("#"):
                chave, valor = linha.split("=", 1)
                itens[grupo, chave.strip()] = valor.strip()
    return itens


def teclas(valor):      # "atual,padrão,descrição" nos grupos antigos; teclas separadas por tab
    return set(re.split(r"\\t|\t", valor.split(",")[0])) - {"none", ""}


def de_fabrica(valor):  # o Plasma grava no [kwin] também o que ninguém mudou: atual igual ao padrão
    partes = valor.split(",")
    return len(partes) > 2 and partes[0] == partes[1]


atual, quero, tinha = ler(alvo), ler(padrao), ler(antes)
texto = open(alvo, encoding="utf-8", errors="surrogateescape").read() if os.path.exists(alvo) else ""
linhas, mudou = texto.splitlines(), []
# o que fica como a pessoa tinha: tudo, menos o que o GROS troca e ela nunca tinha mudado
ficam = {k: v for k, v in tinha.items() if not (k in quero and de_fabrica(v))}
for (grupo, chave), valor in quero.items():
    if (grupo, chave) in ficam or atual.get((grupo, chave)) == valor:
        continue
    ocupada = [g for (g, _), v in ficam.items() if teclas(valor) & teclas(v)]
    if ocupada:
        print(f"   atalho {valor} ficou com o que você já tinha em {ocupada[0]}")
        continue
    nova = f"{chave}={valor}"
    if grupo in (l.strip() for l in linhas):
        i = next(n for n, l in enumerate(linhas) if l.strip() == grupo) + 1
        fim = next((n for n in range(i, len(linhas)) if linhas[n].startswith("[")), len(linhas))
        linhas[i:fim] = [nova] + [l for l in linhas[i:fim] if l.split("=", 1)[0].strip() != chave]
    else:
        linhas += ([""] if linhas and linhas[-1].strip() else []) + [grupo, nova]
    mudou.append(valor)
if mudou:
    os.makedirs(os.path.dirname(alvo), exist_ok=True)
    if texto:
        copia = f"{alvo}.antes-do-gros-{time.strftime('%Y%m%d-%H%M%S')}"
        with open(copia, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
            f.write(texto)
        print(f"   atalhos: o arquivo antigo ficou em {copia}")
    with open(alvo + ".novo", "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        f.write("\n".join(linhas) + "\n")
    os.replace(alvo + ".novo", alvo)
    print("   atalhos do GROS: " + ", ".join(mudou))
PY
fi

# ---------------------------------------------------------------- 6. Flathub e os aplicativos
passo "Flathub"
flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo \
    || aviso "não consegui cadastrar o Flathub. Depois: gros apps sync"
FALTAM="$(como_usuario gros apps list 2>/dev/null | awk '$2 == "FALTA" {print $1, $3}' || true)"
if [ -z "$FALTAM" ]; then
    diz "nenhum aplicativo a baixar"
else
    ids="$(awk '$1 == "flatpak" {print $2}' <<<"$FALTAM")"
    tamanho="$(flatpak remote-ls --system --columns=application,download-size,installed-size flathub 2>/dev/null \
        | awk -F'\t' -v ids="$ids" 'BEGIN {split(ids, v, "\n"); for (i in v) quer[v[i]] = 1}
            function mb(t) {gsub(/\xc2\xa0/, " ", t); split(t, p, " "); return p[1] * (p[2] == "GB" ? 1000 : p[2] == "MB" ? 1 : 0.001)}
            $1 in quer {b += mb($2); d += mb($3)} END {if (b) printf "%d MB para baixar e %d MB no disco, mais as bases comuns", b, d}')"
    diz "a edição $EDICAO ainda pede: $(awk '{print $2}' <<<"$FALTAM" | tr '\n' ' ')"
    diz "tamanho: ${tamanho:-o Flathub não informou}"
    if [ "$COM_APPS" = 1 ] || { [ "$SIM" = 0 ] && confirmar "Baixar agora?"; }; then
        como_usuario gros apps sync || aviso "algum aplicativo não entrou. Depois: gros apps sync"
    else
        diz "ficaram de fora. Quando quiser: gros apps sync"
    fi
fi

# ---------------------------------------------------------------- 7. conferência
passo "conferindo"
ruim=0
for p in snapd modemmanager brltty; do if instalado "$p"; then aviso "$p continua instalado"; ruim=1; fi; done
for p in "${QUERO[@]}"; do instalado "$p" || { aviso "$p não ficou instalado"; ruim=1; }; done
if [[ "$(dpkg-query -W -f='${Version}' firefox 2>/dev/null)" == *:1snap1-* ]]; then aviso "o Firefox ainda é o atalho para snap"; ruim=1; fi
apt_ check >/dev/null || { aviso "o apt ficou com dependência quebrada"; ruim=1; }
if instalado gros-hw-nvidia; then
    kernel="$(find "$RAIZ/lib/modules/" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort -V | tail -1)"
    modinfo -k "$kernel" -F signer nvidia 2>/dev/null | grep -q Canonical \
        || aviso "o kernel $kernel não tem o módulo NVIDIA assinado (kernel HWE?): o vídeo vai usar o driver livre"
fi
TERMINOU=1
[ "$ruim" = 0 ] || erro "a conversão terminou com pendências (acima)."
diz "agente no nível $(cat "$RAIZ/etc/gros/agent.level" 2>/dev/null || echo '?') (1 = só consulta; muda nas Boas-vindas)"
if [ "$MUDA" = 1 ] || [ "$PRONTO" = 0 ]; then
    printf '\nPronto. Falta reiniciar, para os grupos, os snapshots e a tela de login valerem. Quando puder: sudo reboot\nLog: %s\n' "$LOG"
else
    printf '\nEste sistema já é %s %s: nada mudou.\n' "$NOME" "$EDICAO"
fi
