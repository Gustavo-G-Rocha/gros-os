#!/bin/bash
# O freio do dual-boot com o Calamares de verdade (janela em Xvfb) e o disco de ensaio do lab/vbox/disco-windows.py
# (ADR 0022):
#   1. "Apagar disco" com um Windows no disco: para antes de gravar, e o disco fica idêntico byte a byte;
#   2. "Substituir" a partição C: idem;
#   3. "Instalar ao lado" (o Calamares encolhe o C:) e raiz em ext4: pergunta antes, e Cancelar não grava nada;
#   4. "Substituir" o espaço livre: particiona de verdade, e as partições do Windows não mudam;
#   5. com menos espaço livre que o disco mínimo, "Substituir" e "Instalar ao lado" não aparecem.
#
#   sudo GROS_MAQUINA_DESCARTAVEL=1 tests/instalador-freio.sh          (GROS_FOTOS=PASTA guarda as telas)
#
# Só em máquina descartável (as do GitHub): instala o Calamares nela e troca o /etc/calamares. O instalador só vê o
# /dev/nbd0, que é o VDI de ensaio: o disco com a raiz montada ele mesmo esconde.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ "${GROS_MAQUINA_DESCARTAVEL:-}" = 1 ] || { echo "só em máquina descartável: ver o começo deste arquivo" >&2; exit 1; }
[ ! -e /etc/calamares/gros-teste ] && [ -e /etc/calamares ] && { echo "esta máquina já tem um /etc/calamares" >&2; exit 1; }

T="$(mktemp -d /srv/gros-freio.XXXXXX)"
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
soltar() { qemu-nbd -d /dev/nbd0 >/dev/null 2>&1 || true; sleep 1; }
limpar() { set +e; pkill -x calamares; pkill -x kdialog; [ -n "${XV:-}" ] && kill "$XV"; soltar; rm -rf "$T"; }
trap limpar EXIT

export DEBIAN_FRONTEND=noninteractive
apt-get install -y -q calamares calamares-settings-ubuntu-common-data kdialog polkitd dbus-daemon qemu-utils ntfs-3g \
    dosfstools mtools btrfs-progs xvfb xdotool imagemagick > "$T/apt.log" 2>&1 || { tail -20 "$T/apt.log"; exit 1; }
# o os-prober pula discos virtuais, e sem ele achar o Windows o Calamares esconde "Substituir" e "Instalar ao lado"
sed -i 's,/virtual/,/nenhum/,' /usr/lib/os-probes/mounted/05efi
modprobe nbd nbds_max=1 max_part=16
python3 "$RAIZ/lab/vbox/disco-windows.py" criar "$T/mestre.vdi" --windows-gb 4 --livre-gb 45
qemu-img check -f vdi "$T/mestre.vdi" | head -2

mkdir -p /etc/calamares/modules; touch /etc/calamares/gros-teste
cp -a "$RAIZ/iso/calamares/modules/gros_freio" /etc/calamares/modules/
cat > /etc/calamares/settings.conf <<'CFG'
---
modules-search: [ local, /etc/calamares/modules ]
sequence:
- show: [ welcome, partition, summary ]
- exec: [ gros_freio, partition ]
branding: default
prompt-install: false
dont-chroot: false
oem-setup: false
disable-cancel: false
disable-cancel-during-exec: false
CFG
cat > /etc/calamares/modules/welcome.conf <<'CFG'
---
requirements:
    requiredStorage: 1          # sem este número o Calamares não oferece "Substituir" nem "Instalar ao lado"
    requiredRam: 1
    check: [ storage, ram, root ]
    required: [ storage, ram, root ]
geoip: { style: "none" }
CFG
export DISPLAY=:97 QT_QPA_PLATFORM=xcb QT_QUICK_BACKEND=software XDG_RUNTIME_DIR="$T/run" LANG=pt_BR.UTF-8 HOME="$T/casa"
mkdir -m 700 "$T/run" "$T/casa"
Xvfb :97 -screen 0 1024x720x24 -nolisten tcp > /dev/null 2>&1 & XV=$!
sleep 2
REG="$HOME/.cache/calamares/session.log"        # fora de /root de propósito: o freio tem de achar o registro sozinho
problema() {    # falha com o que ajuda a entender
    falha "$1"; grep -A2 'gros_freio\|Installation failed' "$REG" | cut -c1-900 | tail -20
    foto falha
}
foto() {        # a tela em $T/tela.png, sem transparência nem paleta, que é o que o tela_calamares.py lê
    import -window root "png24:$T/tela.png"
    [ -z "${GROS_FOTOS:-}" ] || { mkdir -p "$GROS_FOTOS"; N=$((${N:-0} + 1)); cp "$T/tela.png" "$GROS_FOTOS/$(printf %02d "$N")-$1.png"; }
}
clicar() { xdotool mousemove "$1" "$2" click 1; sleep 2; }
abrir() {       # abrir <sistema de arquivos>: disco novo, instalador na tela de partições
    soltar; cp "$T/mestre.vdi" "$T/d.vdi"; cp "$T/mestre.json" "$T/d.json"
    qemu-nbd -f vdi -c /dev/nbd0 "$T/d.vdi"; sleep 1; udevadm settle
    sed "s/\"btrfs\"/\"$1\"/g" "$RAIZ/iso/calamares/modules/partition.conf" > /etc/calamares/modules/partition.conf
    rm -f "$REG"
    calamares -D6 > "$T/saida.log" 2>&1 & CAL=$!
    J=""
    for _ in $(seq 1 40); do
        J="$(xdotool search --onlyvisible --name . 2>/dev/null | head -1 || true)"; [ -n "$J" ] && break; sleep 1
    done
    [ -n "$J" ] || { tail -30 "$T/saida.log"; falha "o Calamares não abriu"; exit 1; }
    xdotool windowmove "$J" 0 0 windowsize "$J" 1024 720
    espera 'All requirements have been checked' || falha "o Calamares não terminou de examinar os discos"
    sleep 2; clicar 880 703
}
fechar() { kill "$CAL" 2>/dev/null || true; pkill -x kdialog || true; wait "$CAL" 2>/dev/null || true; soltar; }
espera() { for _ in $(seq 1 40); do grep -qE "$1" "$REG" 2>/dev/null && return 0; sleep 1; done; return 1; }
cancelar_pergunta() {       # clica em Cancelar, no canto de baixo do kdialog; falha se a pergunta não apareceu
    local j
    for _ in $(seq 1 15); do
        for j in $(xdotool search --onlyvisible --class kdialog 2>/dev/null); do
            eval "$(xdotool getwindowgeometry --shell "$j")"
            [ "$WIDTH" -lt 100 ] || { clicar $((X + WIDTH - 54)) $((Y + HEIGHT - 23)); return 0; }
        done; sleep 1
    done
    return 1
}
intacto() { if python3 "$RAIZ/lab/vbox/disco-windows.py" conferir "$T/d.vdi" --intacto > "$T/c"; then ok "$1: disco idêntico, byte a byte"; else cat "$T/c"; falha "$1: o disco mudou"; fi; }

# A janela fica em 0,0 com 1024x720. As opções e a barra "Atual" são achadas na foto pelo lab/vbox/tela_calamares.py, o
# mesmo que o roteiro de VM usa; o botão Próximo/Instalar está em 880,703.
AO_LADO=1 SUBSTITUIR=2 APAGAR=3        # a ordem na tela, com o Windows que o os-prober acha na EFI
COLUNA=168
onde() { foto "$1"; python3 "$RAIZ/lab/vbox/tela_calamares.py" "$T/tela.png" 0 0 "$COLUNA"; }
instalar_com() {    # instalar_com <sistema de arquivos> <opção> [em que ponto da barra clicar, de 0 a 100]
    local achadas=() barra
    abrir "$1"
    for _ in $(seq 1 15); do
        read -r -a achadas < <(onde opcoes | head -1) || true
        [ "${#achadas[@]}" != 4 ] || break; sleep 2
    done
    [ "${#achadas[@]}" = 4 ] || problema "achei ${#achadas[@]} opções na tela, e são 4"
    clicar $((COLUNA + 16)) "${achadas[$(($2 - 1))]:-0}"
    if [ -n "${3:-}" ]; then
        barra="$(onde barra | tail -1)"; [ -n "$barra" ] || problema "não achei a barra do disco"
        clicar $((COLUNA + 62 + (1024 - 10 - COLUNA - 62) * $3 / 100)) "${barra:-0}"; foto escolhido
    fi
    clicar 880 703; clicar 880 703
    espera 'Starting job "gros_freio"' || problema "a instalação não começou"
}
parou() { if espera "Installation failed: \"$1"; then ok "$2"; else problema "$2"; fi; fechar; }

echo ">> \"Apagar disco\" com um Windows no disco"
instalar_com btrfs $APAGAR
parou "A instalação parou para não apagar o Windows" "barrado antes do primeiro passo"; intacto "apagar"

echo ">> \"Substituir\" a partição C:"
instalar_com btrfs $SUBSTITUIR 5
parou "A instalação parou para não apagar o Windows" "barrado antes do primeiro passo"; intacto "substituir"

echo ">> \"Instalar ao lado\", encolhendo o C:"
instalar_com btrfs $AO_LADO 5
cancelar_pergunta || problema "não perguntou"
parou "A instalação foi cancelada antes de mexer no Windows" "pergunta, e Cancelar para tudo"; intacto "ao lado"

echo ">> raiz em ext4 no espaço livre"
instalar_com ext4 $SUBSTITUIR 53
cancelar_pergunta || problema "não perguntou"
parou 'A instalação foi cancelada"' "avisa que não há volta atrás, e Cancelar para tudo"; intacto "ext4"

echo ">> btrfs no espaço livre: instala de verdade (só o módulo partition)"
instalar_com btrfs $SUBSTITUIR 53
if espera 'Saving partition information map'; then ok "o freio deixa passar"; else problema "o freio deixa passar"; fi
sleep 3
if [ "$(lsblk -no FSTYPE /dev/nbd0 | grep -c btrfs)" = 1 ]; then ok "partição btrfs nova"; else lsblk -f /dev/nbd0; falha "partição btrfs nova"; fi
fechar
if python3 "$RAIZ/lab/vbox/disco-windows.py" conferir "$T/d.vdi" > "$T/c"; then ok "Windows intacto ao lado do GROS"; else falha "Windows intacto ao lado do GROS"; fi
cat "$T/c"

qemu-img convert -f vdi -O qcow2 "$T/d.vdi" "$T/d.qcow2"
if python3 "$RAIZ/lab/vbox/disco-windows.py" conferir "$T/d.qcow2" --ficha "$T/d.json" | cmp - "$T/c"; then ok "o conferir lê o mesmo num disco do QEMU"; else falha "o conferir lê o mesmo num disco do QEMU"; fi

echo ">> espaço livre (45 GB) menor que o disco mínimo"
sed -i 's/requiredStorage: 1 /requiredStorage: 47 /' /etc/calamares/modules/welcome.conf
abrir btrfs; sleep 20          # o os-prober já teria acabado
read -r -a achadas < <(onde pouco-espaco | head -1) || true
if [ "${#achadas[@]}" = 2 ]; then ok "só oferece formatar e particionar à mão"; else falha "ofereceu ${#achadas[@]} opções, e deviam ser 2"; fi
fechar

echo; if [ "$falhas" = 0 ]; then echo "FREIO: tudo certo"; else echo "FREIO: $falhas falha(s)"; exit 1; fi
