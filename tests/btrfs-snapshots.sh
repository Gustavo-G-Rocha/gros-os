#!/bin/bash
# Teste de verdade dos snapshots do GROS (WP 08; ADR 0013) — SEM disco real.
#
#   sudo tests/btrfs-snapshots.sh [chroot-base]          (ou: sudo make snapshots)
#
# 1. disco btrfs num ARQUIVO (truncate + mkfs.btrfs + losetup) com o layout de subvolumes do
#    instalador, lido de iso/calamares/modules/mount.conf, e os comandos do
#    shellprocess_gros_subvolumes.conf (sem copy-on-write) rodados como o Calamares rodaria;
# 2. um Ubuntu 26.04 limpo copiado para dentro de @ (o "unpackfs"), fstab como o do Calamares;
# 3. gros-core + gros-grub-btrfs + snapper + etckeeper + kernel instalados de verdade (apt);
# 4. gros-primeiro-boot rodado sem systemd vivo, e conferido: snapper, @snapshots separado, retenção,
#    timers, grub-btrfsd, etckeeper, menu "Snapshots do GROS" gerado pelo grub-btrfs;
# 5. snapshots pré/pós do apt (gancho do GROS), retenção de 10 pares e limpeza por espaço medidas,
#    gros snapshot list/create/undo/boot, overlay do initramfs (initramfs-tools e dracut),
#    a volta da raiz (e a volta da volta) com "reboot" simulado, grupos do usuário ao vivo.
# No fim desmonta tudo, mata o que rodou no chroot e solta o loop.
#
# Nunca toca em /dev/sd*, /dev/nvme*, /dev/vd*: o único dispositivo é o loop do arquivo.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_TESTE_TRAB:-/srv/gros-lab/ag-08-btrfs-snapshots}"
TAM="${GROS_TESTE_TAM:-12G}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$TRAB" in /|/srv|/srv/gros-lab|"") echo "diretório de trabalho perigoso: '$TRAB'" >&2; exit 1 ;; esac
for p in gros-core gros-grub-btrfs; do
    ls "$RAIZ"/dist/${p}_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
done
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base em $BASE (o 'make fumaca' cria)" >&2; exit 1; }

IMG="$TRAB/disco.img"; TOPO="$TRAB/topo"; A="$TRAB/alvo"; OVL="$TRAB/ovl"
OPCOES="defaults,noatime,compress=zstd:1"
LOOP=""; LINK_UUID=""

nossas_montagens() { findmnt -rn -o TARGET | grep -E "^($A|$TOPO|$OVL)(/|$)" | sort -r || true; }
matar_chroot() {     # processos que rodam com a raiz dentro do nosso alvo (dbus, snapperd...)
    local p r
    for p in /proc/[0-9]*; do
        r="$(readlink "$p/root" 2>/dev/null || true)"
        case "$r" in "$A"|"$A"/*) kill -9 "${p#/proc/}" 2>/dev/null || true ;; esac
    done
}
desmontar() { local m; for m in $(nossas_montagens); do umount -l "$m" 2>/dev/null || true; done; }
limpar() {
    set +e
    matar_chroot; sleep 1; desmontar
    [ -n "$LINK_UUID" ] && rm -f "$LINK_UUID"
    [ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null
    if [ -z "$(nossas_montagens)" ]; then rm -rf --one-file-system "$TRAB"; else echo "AVISO: ficou montado: $(nossas_montagens)"; fi
}
trap limpar EXIT

# restos de uma rodada anterior
if [ -e "$IMG" ]; then
    for l in $(losetup -j "$IMG" -O NAME -n 2>/dev/null); do LOOP="$l"; matar_chroot; desmontar; losetup -d "$l" || true; done
    LOOP=""
fi
rm -rf --one-file-system "$TRAB"; mkdir -p "$TRAB" "$TOPO" "$A" "$OVL"

falhas=0; total=0
ok()    { total=$((total + 1)); echo "  ok    $*"; }
falha() { total=$((total + 1)); echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
etapa() { echo; echo ">> $*"; }
dentro() { chroot "$A" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
yaml_lista() {    # yaml_lista <arquivo> <chave> -> uma linha por item (dict: "mountPoint subvolume")
    python3 - "$1" "$2" <<'PY'
import re, sys
t = open(sys.argv[1], encoding="utf-8").read()
try:
    import yaml
    itens = yaml.safe_load(t)[sys.argv[2]]
except ImportError:
    bloco = t.split(sys.argv[2] + ":", 1)[1]
    if sys.argv[2] == "btrfsSubvolumes":
        itens = [{"mountPoint": a, "subvolume": b} for a, b in re.findall(r"-\s*mountPoint:\s*(\S+)\s*\n\s*subvolume:\s*(\S+)", bloco)]
    else:
        itens = [m.strip().strip('"') for m in re.findall(r"^\s*-\s*(.+)$", bloco, re.M)]
for i in itens:
    print(f"{i['mountPoint']} {i['subvolume']}" if isinstance(i, dict) else i)
PY
}
snap_num() { dentro snapper --no-dbus -c root list --columns number,description | awk -F'|' -v d="$1" '$2 ~ d {gsub(/ /,"",$1); n=$1} END {print n}'; }

# ---------------------------------------------------------------- 1. disco em arquivo + subvolumes
etapa "disco btrfs em arquivo ($TAM) e layout do instalador"
truncate -s "$TAM" "$IMG"
LOOP="$(losetup -f --show "$IMG")"
case "$LOOP" in /dev/loop[0-9]*) ;; *) echo "dispositivo inesperado: $LOOP" >&2; exit 1 ;; esac
mkfs.btrfs -q -f -L GROS-TESTE "$LOOP"
udevadm settle 2>/dev/null || true
UUID="$(blkid -s UUID -o value "$LOOP")"
if [ ! -e "/dev/disk/by-uuid/$UUID" ]; then          # o grub-btrfs monta por /dev/disk/by-uuid
    mkdir -p /dev/disk/by-uuid; LINK_UUID="/dev/disk/by-uuid/$UUID"; ln -s "$LOOP" "$LINK_UUID"
fi
echo "   $LOOP · UUID $UUID"
yaml_lista "$RAIZ/iso/calamares/modules/mount.conf" btrfsSubvolumes > "$TRAB/layout"
cat "$TRAB/layout" | sed 's/^/   /'
mount -o subvolid=5 "$LOOP" "$TOPO"
while read -r mp sv; do btrfs subvolume create "$TOPO$sv" >/dev/null; done < "$TRAB/layout"
umount "$TOPO"
while read -r mp sv; do mkdir -p "$A$mp"; mount -o "subvol=$sv,$OPCOES" "$LOOP" "$A$mp"; done < "$TRAB/layout"
confere "layout tem os 7 subvolumes do plano 3.6 e os 4 de bancos e Docker" \
    sh -c "[ \"\$(awk '{print \$2}' '$TRAB/layout' | sort | tr '\n' ' ')\" = '/@ /@cache /@containerd /@docker /@home /@log /@mysql /@postgresql /@ros-bags /@snapshots /@vm ' ]"
confere "\"/\" é montado primeiro (ordem do módulo mount)" sh -c "head -1 '$TRAB/layout' | grep -qx '/ /@'"

# shellprocess_gros_subvolumes.conf, como o Calamares: "-" = ignora falha; ${ROOT} = alvo
yaml_lista "$RAIZ/iso/calamares/modules/shellprocess_gros_subvolumes.conf" script > "$TRAB/cmds-subvol"
while read -r c; do
    c="${c#-}"; c="${c//\$\{ROOT\}/$A}"
    sh -c "$c" || echo "   (falhou, ignorado como no Calamares: $c)"
done < "$TRAB/cmds-subvol"
confere "@ros-bags sem copy-on-write (chattr +C)"  sh -c "lsattr -d '$A/srv/ros-bags' | cut -d' ' -f1 | grep -q C"
confere "@vm sem copy-on-write (chattr +C)"        sh -c "lsattr -d '$A/var/lib/libvirt/images' | cut -d' ' -f1 | grep -q C"
for d in postgresql mysql docker containerd; do
    confere "@$d sem copy-on-write (chattr +C)"    sh -c "lsattr -d '$A/var/lib/$d' | cut -d' ' -f1 | grep -q C"
done
confere "@ com copy-on-write (snapshots baratos)"  sh -c "! lsattr -d '$A/' | cut -d' ' -f1 | grep -q C"

# ---------------------------------------------------------------- 2. "unpackfs" + fstab
etapa "sistema base copiado para @ e fstab como o do Calamares"
cp -a "$BASE/." "$A/"
{
    echo "# /etc/fstab — gerado pelo teste como o módulo fstab do Calamares"
    while read -r mp sv; do echo "UUID=$UUID $mp btrfs subvol=$sv,$OPCOES 0 0"; done < "$TRAB/layout"
} > "$A/etc/fstab"
confere "arquivo novo em @ros-bags herda o sem copy-on-write" \
    sh -c "touch '$A/srv/ros-bags/x.mcap' && lsattr '$A/srv/ros-bags/x.mcap' | cut -d' ' -f1 | grep -q C && rm '$A/srv/ros-bags/x.mcap'"
montar_api() {   # proc, sys, /dev (escravo: nada montado aqui dentro volta para o /dev da forja), /run
    mount -t proc proc "$A/proc"; mount -t sysfs sys "$A/sys"
    mount --bind /dev "$A/dev"; mount --make-rslave "$A/dev"
    mount -t devpts -o newinstance,ptmxmode=0666 devpts "$A/dev/pts" 2>/dev/null || true
    mount -t tmpfs tmpfs "$A/run"
}
montar_api
printf '#!/bin/sh\nexit 101\n' > "$A/usr/sbin/policy-rc.d"; chmod +x "$A/usr/sbin/policy-rc.d"
[ -f "$A/etc/resolv.conf" ] && [ ! -L "$A/etc/resolv.conf" ] || { rm -f "$A/etc/resolv.conf"; cp -L /etc/resolv.conf "$A/etc/resolv.conf"; }

# ---------------------------------------------------------------- 3. pacotes
etapa "instalando gros-core, gros-grub-btrfs, snapper, etckeeper e kernel (apt, com internet)"
mkdir -p "$A/tmp/deb"; cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-grub-btrfs_*.deb "$A/tmp/deb/"
dentro apt-get update -qq
if ! dentro sh -c 'apt-get install -y -q --no-install-recommends /tmp/deb/gros-core_*.deb /tmp/deb/gros-grub-btrfs_*.deb \
        snapper etckeeper btrfs-progs grub-common grub2-common initramfs-tools linux-image-virtual dbus' > "$TRAB/apt.log" 2>&1; then
    tail -40 "$TRAB/apt.log"; echo "FALHA: instalação"; exit 1
fi
confere "gros-grub-btrfs instalado"           dentro sh -c "dpkg-query -W -f='\${Status}' gros-grub-btrfs | grep -q 'install ok installed'"
confere "gerador do initrd é o initramfs-tools (como na ISO)" dentro sh -c "dpkg-query -W -f='\${Status}' initramfs-tools | grep -q 'install ok installed'"
KVER="$(ls "$A"/lib/modules | sort -V | tail -1)"
confere "initrd tem o gancho de overlay (gatilho update-initramfs)" \
    sh -c "chroot '$A' lsinitramfs /boot/initrd.img-$KVER | grep -q 'scripts/local-bottom/gros-snapshot-overlay'"
confere "initrd tem o módulo overlay e o btrfs"  \
    sh -c "chroot '$A' lsinitramfs /boot/initrd.img-$KVER > '$TRAB/initrd.lista'; { grep -q 'overlay.ko' '$TRAB/initrd.lista' || grep -q '/overlay.ko' '$A/lib/modules/$KVER/modules.builtin'; } && grep -qE '(^|/)bin/btrfs$' '$TRAB/initrd.lista'"
confere "limpeza do snapper de hora em hora (drop-in do gros-core)" grep -qx 'OnUnitActiveSec=1h' "$A/usr/lib/systemd/system/snapper-cleanup.timer.d/10-gros.conf"
confere "grub-btrfsd NÃO habilitado antes do snapper (postinst)" sh -c "! test -e '$A/etc/systemd/system/multi-user.target.wants/grub-btrfsd.service'"

# remover e reinstalar ANTES de o snapper existir: o postrm mascara a unidade, o postinst tem de desmascarar
dentro sh -c 'apt-get remove -y -q gros-grub-btrfs && dpkg -i /tmp/deb/gros-grub-btrfs_*.deb' > "$TRAB/reinstala.log" 2>&1 || tail -5 "$TRAB/reinstala.log"
confere "removido e reinstalado sem snapper: grub-btrfsd não fica mascarado" \
    sh -c "chroot '$A' dpkg-query -W -f='\${Status}' gros-grub-btrfs | grep -q 'install ok installed' && ! test -L '$A/etc/systemd/system/grub-btrfsd.service'"
confere "copyright do gros-grub-btrfs dá a autoria do upstream" \
    sh -c "grep -A1 '^Files: \*' '$A/usr/share/doc/gros-grub-btrfs/copyright' | grep -q '^Copyright: Antynea'"

etapa "módulos do GRUB de BIOS em /boot/grub/i386-pc (grub-install de verdade, sem gravar em disco nenhum)"
dentro apt-get install -y -q --no-install-recommends grub-pc-bin > "$TRAB/apt-grubpc.log" 2>&1 || tail -5 "$TRAB/apt-grubpc.log"
dentro grub-install --target=i386-pc --no-bootsector "$LOOP" > "$TRAB/grub-install.log" 2>&1 || cat "$TRAB/grub-install.log"
confere "módulos e núcleo do GRUB no lugar"            test -s "$A/boot/grub/i386-pc/normal.mod" -a -s "$A/boot/grub/i386-pc/core.img"

etapa "grub.cfg como o instalador gera (grub-mkconfig no alvo)"
mkdir -p "$A/boot/grub"
dentro grub-mkconfig -o /boot/grub/grub.cfg > "$TRAB/mkconfig-1.log" 2>&1 || { cat "$TRAB/mkconfig-1.log"; falha "grub-mkconfig"; }
confere "grub.cfg ganhou o submenu \"Snapshots do GROS\"" grep -q "submenu 'Snapshots do GROS'" "$A/boot/grub/grub.cfg"
confere "kernel padrão com rootflags=subvol=@"            grep -q "rootflags=subvol=@ " "$A/boot/grub/grub.cfg"

# ---------------------------------------------------------------- 4. primeiro boot
etapa "gros-primeiro-boot (sem systemd vivo)"
dentro /usr/lib/gros/primeiro-boot | sed 's/^/   /'
C="$A/etc/snapper/configs/root"
confere "snapper configurado para /"                 test -f "$C"
confere "/.snapshots é o subvolume @snapshots"       sh -c "[ \"\$(findmnt -no FSROOT '$A/.snapshots')\" = /@snapshots ]"
confere "nenhum .snapshots aninhado dentro de @"     sh -c "! btrfs subvolume list '$A' | grep -q ' path @/.snapshots$'"
for kv in 'NUMBER_LIMIT="4-20"' 'NUMBER_LIMIT_IMPORTANT="4-10"' 'TIMELINE_LIMIT_DAILY="7"' 'TIMELINE_LIMIT_WEEKLY="4"' \
          'TIMELINE_LIMIT_HOURLY="0"' 'TIMELINE_LIMIT_MONTHLY="0"' 'TIMELINE_LIMIT_YEARLY="0"' 'FREE_LIMIT="0.2"' 'TIMELINE_CREATE="yes"'; do
    confere "retenção: $kv" grep -qx "$kv" "$C"
done
confere "SNAPPER_CONFIGS tem root"                   grep -q 'SNAPPER_CONFIGS="root"' "$A/etc/default/snapper"
confere "gancho do apt: o do pacote desligado, o do GROS ligado" \
    sh -c "grep -qx 'DISABLE_APT_SNAPSHOT=\"yes\"' '$A/etc/default/snapper' && test -e '$A/etc/gros/snapshots-do-apt' && chroot '$A' apt-config dump | grep -q 'gros/snapper-apt pre'"
confere "snapshot 1 = \"GROS recém-instalado\" (importante)" \
    dentro sh -c "snapper --no-dbus -c root list --columns number,description,userdata | grep -qE '^ *1 +\| GROS recém-instalado +\| important=yes'"
W="$A/etc/systemd/system"
confere "snapper-timeline.timer habilitado"          test -L "$W/timers.target.wants/snapper-timeline.timer"
confere "snapper-cleanup.timer habilitado"           test -L "$W/timers.target.wants/snapper-cleanup.timer"
confere "snapper-boot.timer desligado"               sh -c "! test -e '$W/timers.target.wants/snapper-boot.timer'"
confere "grub-btrfsd habilitado"                     test -L "$W/multi-user.target.wants/grub-btrfsd.service"
confere "carimbo do primeiro boot"                   test -f "$A/var/lib/gros/primeiro-boot.feito"
confere "etckeeper: /etc em git com o commit do primeiro boot" dentro sh -c "git -C /etc log --format=%s | grep -q 'primeiro boot'"
confere "grub-btrfs.cfg com o snapshot 1"            grep -q 'subvol="@snapshots/1/snapshot"' "$A/boot/grub/grub-btrfs.cfg"
confere "grub-btrfs.cfg: sintaxe aceita pelo GRUB"   dentro grub-script-check /boot/grub/grub-btrfs.cfg
confere "menu mostra o acento, não a entidade XML"   sh -c "grep -q 'GROS recém-instalado' '$A/boot/grub/grub-btrfs.cfg' && ! grep -q '&#x' '$A/boot/grub/grub-btrfs.cfg'"
grep -A12 "^submenu '.*@snapshots/1/snapshot" "$A/boot/grub/grub-btrfs.cfg" | grep -E "submenu|linux|initrd" | sed 's/^/   /' | cut -c1-150
confere "entrada do snapshot tem kernel e initrd de dentro dele" \
    sh -c "grep -q 'linux \"/@snapshots/1/snapshot/boot/vmlinuz-$KVER\"' '$A/boot/grub/grub-btrfs.cfg' && grep -q 'initrd \"/@snapshots/1/snapshot/boot/initrd.img-$KVER\"' '$A/boot/grub/grub-btrfs.cfg'"
dentro /usr/lib/gros/primeiro-boot > /dev/null
confere "primeiro boot de novo não duplica nada (idempotente)" \
    sh -c "[ \"\$(chroot '$A' snapper --no-dbus -c root list --columns description | grep -c 'GROS recém-instalado')\" = 1 ]"

# ---------------------------------------------------------------- 5. apt -> par antes/depois
etapa "snapshots antes/depois do apt (gancho do GROS: 80gros-snapper -> /usr/lib/gros/snapper-apt)"
dentro sh -c 'test -s /etc/machine-id || systemd-machine-id-setup >/dev/null 2>&1 || dbus-uuidgen > /etc/machine-id'
mkdir -p "$A/run/dbus"; dentro dbus-daemon --system --fork >/dev/null
sleep 1
mkdir -p "$TRAB/pkg/DEBIAN" "$TRAB/pkg/usr/share/gros-teste"
printf 'Package: gros-teste\nVersion: 1\nArchitecture: all\nMaintainer: teste <teste@exemplo>\nDescription: pacote de teste do WP 08\n' > "$TRAB/pkg/DEBIAN/control"
echo marca > "$TRAB/pkg/usr/share/gros-teste/marca"
dpkg-deb --root-owner-group -b "$TRAB/pkg" "$A/tmp/deb/gros-teste_1_all.deb" >/dev/null
dentro apt-get install -y -q /tmp/deb/gros-teste_1_all.deb > "$TRAB/apt-teste.log" 2>&1 || cat "$TRAB/apt-teste.log"
grep -i "snapper\|quota" "$TRAB/apt-teste.log" | sed 's/^/   apt: /' || true
dentro snapper --no-dbus -c root list --columns number,type,pre-number,description > "$TRAB/lista-apt.txt" 2>&1 || true
PRE="$(awk -F'|' '$2 ~ /pre/ && $4 ~ /apt/ {gsub(/ /,"",$1); n=$1} END {print n}' "$TRAB/lista-apt.txt")"
POS="$(awk -F'|' '$2 ~ /post/ && $4 ~ /apt/ {gsub(/ /,"",$1); n=$1} END {print n}' "$TRAB/lista-apt.txt")"
sed 's/^/   /' "$TRAB/lista-apt.txt"
confere "apt criou o par antes/depois ($PRE..$POS)"  sh -c "[ -n '$PRE' ] && [ -n '$POS' ]"
confere "um par só (o gancho do pacote não duplicou)"  sh -c "[ \"\$(awk -F'|' '\$2 ~ /pre/' '$TRAB/lista-apt.txt' | wc -l)\" = 1 ]"
confere "descrição do par tem o comando do apt"       grep -q 'apt-get install -y -q /tmp/deb/gros-teste_1_all.deb' "$TRAB/lista-apt.txt"
confere "apt sem a linha 'quota not working'"         sh -c "! grep -q 'quota not working' '$TRAB/apt-teste.log'"
confere "gros snapshot list (snapper via D-Bus)"     dentro sh -c "gros snapshot list | grep -q apt"
confere "gros snapshot undo $PRE..$POS desfaz o apt" \
    dentro sh -c "gros snapshot undo $PRE..$POS && ! test -e /usr/share/gros-teste/marca && ! dpkg-query -W gros-teste"
N="$(dentro gros snapshot create "teste do WP 08" | tail -1 | tr -dc 0-9)"
confere "gros snapshot create devolve o número ($N)" sh -c "[ -n '$N' ] && grep -q 'teste do WP 08' '$A/.snapshots/$N/info.xml'"
echo depois > "$A/root/depois-do-$N"
confere "gros snapshot undo $N (desde o $N, sem reiniciar)" dentro sh -c "gros snapshot undo $N && ! test -e /root/depois-do-$N"
confere "gros snapshot undo com lixo é recusado"     dentro sh -c "! gros snapshot undo abc"

etapa "retenção medida: 13 pares antes/depois + limpeza 'number'"
dentro snapper --no-dbus -c root set-config NUMBER_MIN_AGE=0
for i in $(seq 1 13); do
    p="$(dentro snapper --no-dbus -c root create -t pre -p -c number -d "par $i")"
    dentro snapper --no-dbus -c root create -t post --pre-number "$p" -c number -d "par $i"
done
dentro snapper --no-dbus -c root cleanup number
dentro snapper --no-dbus -c root set-config NUMBER_MIN_AGE=1800
PARES="$(dentro snapper --no-dbus -c root list --columns type,description | awk -F'|' '$1 ~ /pre/ && $2 ~ /par [0-9]/' | wc -l)"
echo "   pares 'par N' que sobraram: $PARES"
confere "ficaram os 10 pares mais novos (NUMBER_LIMIT=4-20 = 10 pares)" sh -c "[ '$PARES' = 10 ]"
confere "o snapshot importante do primeiro boot ficou" test -e "$A/.snapshots/1/info.xml"

etapa "limpeza por espaço: disco com menos de 20% livre -> o snapper desce ao mínimo da faixa (4)"
conta_number() { dentro snapper --no-dbus -c root list --columns cleanup,userdata | awk -F'|' '$1 ~ /number/ && $2 !~ /important=yes/' | wc -l; }
ANTES_N="$(conta_number)"
dentro snapper --no-dbus -c root set-config NUMBER_MIN_AGE=0
btrfs filesystem sync "$A"
read -r tam usado < <(df -B1 --output=size,used "$A/home" | tail -1)
fallocate -l "$(( tam * 90 / 100 - usado ))" "$A/home/enche-o-disco"
btrfs filesystem sync "$A"
df -h --output=size,used,avail,pcent "$A/home" | sed 's/^/   /'
dentro snapper --no-dbus -c root cleanup number 2>&1 | sed 's/^/   snapper: /'
DEPOIS_N="$(conta_number)"
echo "   snapshots 'number' (não importantes): $ANTES_N -> $DEPOIS_N"
confere "sem espaço, a limpeza desceu até o mínimo (NUMBER_LIMIT=4-20 -> 4)" sh -c "[ '$DEPOIS_N' -le 4 ] && [ '$ANTES_N' -gt 4 ]"
confere "os importantes não entraram nessa conta (o 1 ficou)" test -e "$A/.snapshots/1/info.xml"
rm -f "$A/home/enche-o-disco"
dentro snapper --no-dbus -c root set-config NUMBER_MIN_AGE=1800

etapa "gros doctor acusa quando nenhum gancho do apt age"
confere "doctor: gancho do GROS ativo"                dentro sh -c "gros doctor | grep 'snapshots do apt' | grep -q 'gancho do GROS'"
mv "$A/usr/lib/gros/snapper-apt" "$TRAB/snapper-apt"
confere "sem o snapper-apt o doctor avisa"            dentro sh -c "gros doctor | grep -q 'AVISO. snapshots do apt .*DESLIGADOS'"
dentro apt-get install -y -q --reinstall /tmp/deb/gros-teste_1_all.deb > "$TRAB/apt-sem-gancho.log" 2>&1 || cat "$TRAB/apt-sem-gancho.log"
confere "sem o snapper-apt o próprio apt avisa (e não quebra)" \
    sh -c "grep -q 'apt SEM snapshot antes/depois' '$TRAB/apt-sem-gancho.log' && chroot '$A' dpkg-query -W gros-teste"
mv "$TRAB/snapper-apt" "$A/usr/lib/gros/snapper-apt"

# ---------------------------------------------------------------- 6. menu do GRUB
etapa "gros snapshot boot (refaz e mostra o menu do GRUB)"
dentro gros snapshot boot > "$TRAB/boot.txt" 2>&1 || true
sed 's/^/   /' "$TRAB/boot.txt"
confere "menu refeito e listado (snapshot 1 incluído)" grep -qE '^ +1  ' "$TRAB/boot.txt"
confere "menu mostra o snapshot mais novo"              grep -q 'par 13' "$TRAB/boot.txt"
confere "grub-btrfs.cfg segue válido"                   dentro grub-script-check /boot/grub/grub-btrfs.cfg

# ---------------------------------------------------------------- 7. overlay do initramfs
etapa "iniciar num snapshot: camada gravável na RAM (script do initramfs-tools, rodado aqui)"
mount --bind "$OVL" "$OVL"; mount --make-rprivate "$OVL"   # no initramfs tudo é privado; aqui não
mkdir -p "$OVL/raiz" "$OVL/rw"
mount -o ro,subvol=@snapshots/1/snapshot "$LOOP" "$OVL/raiz"
rootmnt="$OVL/raiz" GROS_OVERLAY_BASE="$OVL/base" sh "$A/usr/share/initramfs-tools/scripts/local-bottom/gros-snapshot-overlay"
confere "raiz virou overlay"                         sh -c "[ \"\$(findmnt -no FSTYPE '$OVL/raiz')\" = overlay ]"
confere "dá para escrever na raiz"                   sh -c "touch '$OVL/raiz/root/escrito-no-snapshot'"
confere "o snapshot em si não muda (continua só leitura)" \
    sh -c "! test -e '$OVL/base/baixo/root/escrito-no-snapshot' && [ \"\$(btrfs property get -ts '$OVL/base/baixo' ro)\" = ro=true ]"
umount "$OVL/raiz"; umount "$OVL/base/baixo"; umount "$OVL/base/ram"
mount -o subvol=@ "$LOOP" "$OVL/rw"
rootmnt="$OVL/rw" GROS_OVERLAY_BASE="$OVL/base2" sh "$A/usr/share/initramfs-tools/scripts/local-bottom/gros-snapshot-overlay"
confere "raiz gravável normal: não mexe"              sh -c "[ \"\$(findmnt -no FSTYPE '$OVL/rw')\" = btrfs ]"
umount "$OVL/rw"
mount -o ro,subvol=@snapshots/1/snapshot "$LOOP" "$OVL/raiz"
NEWROOT="$OVL/raiz" GROS_OVERLAY_BASE="$OVL/base3" sh -c ". '$A/usr/lib/dracut/modules.d/90gros-snapshot-overlay/gros-snapshot-overlay.sh'; echo seguiu" > "$TRAB/dracut-hook.txt" 2>&1
confere "gancho do dracut: raiz virou overlay e o shell seguiu (sem exit)" \
    sh -c "[ \"\$(findmnt -no FSTYPE '$OVL/raiz')\" = overlay ] && grep -q seguiu '$TRAB/dracut-hook.txt'"
umount "$OVL/raiz"; umount "$OVL/base3/baixo"; umount "$OVL/base3/ram"

# ---------------------------------------------------------------- bancos fora do rollback (ADR 0022)
etapa "PostgreSQL instalado depois do snapshot 1, com uma linha gravada"
if ! dentro apt-get install -y -q --no-install-recommends postgresql > "$TRAB/apt-pg.log" 2>&1; then
    tail -20 "$TRAB/apt-pg.log"; falha "instalar o postgresql"
fi
PGV="$(ls "$A/usr/lib/postgresql" | head -1)"
confere "o pacote aceitou o subvolume vazio: dono postgres em /var/lib/postgresql" \
    dentro sh -c "[ \"\$(stat -c %U /var/lib/postgresql)\" = postgres ]"
confere "dados do banco sem copy-on-write"            sh -c "lsattr '$A/var/lib/postgresql/$PGV/main/PG_VERSION' | cut -d' ' -f1 | grep -q C"
psql() { dentro su postgres -c "psql -Atc \"$1\""; }
dentro pg_ctlcluster "$PGV" main start; sleep 2
psql "create table gros (linha text)" > /dev/null; psql "insert into gros values ('fica')" > /dev/null
dentro pg_ctlcluster "$PGV" main stop
cp -a "$A/var/lib/postgresql/$PGV/main/global/pg_control" "$TRAB/pg_control"
# a volta ao snapshot 1 (abaixo) tira o programa e a configuração, que não existiam nele; os dados têm de ficar

# ---------------------------------------------------------------- 8. volta da raiz
etapa "gros snapshot boot 1: o sistema volta ao snapshot 1 no próximo boot"
echo depois > "$A/root/depois-do-1"
# /boot separado (instalação com criptografia), com um kernel mais novo que o snapshot 1: tem de recusar
mkdir -p "$TRAB/boot-sep"; cp "$A/boot/vmlinuz-$KVER" "$TRAB/boot-sep/"; touch "$TRAB/boot-sep/vmlinuz-9.9.9-1-generic"
mount --bind "$TRAB/boot-sep" "$A/boot"
SUBVOLS_ANTES="$(btrfs subvolume list "$A/home" | wc -l)"
RC=0; dentro gros snapshot boot 1 --auto > "$TRAB/boot-sep.txt" 2>&1 || RC=$?
sed 's/^/   /' "$TRAB/boot-sep.txt"
confere "/boot separado com kernel sem módulos no snapshot: recusado com --auto" \
    sh -c "[ $RC = 1 ] && grep -q 'não tem módulos no snapshot 1' '$TRAB/boot-sep.txt' && grep -q 'mesmo-sem-modulos' '$TRAB/boot-sep.txt'"
confere "a recusa não mexeu em nada (nem snapshot novo)" sh -c "[ \"\$(btrfs subvolume list '$A/home' | wc -l)\" = $SUBVOLS_ANTES ]"
umount "$A/boot"
# BIOS: um grub-install mais novo depois do snapshot 1 troca o núcleo na MBR e os módulos daqui
echo "grub-install mais novo que o snapshot 1" >> "$A/boot/grub/i386-pc/normal.mod"
sha256sum < "$A/boot/grub/i386-pc/normal.mod" > "$TRAB/normal-novo"
dentro gros snapshot boot 1 --auto > "$TRAB/volta.txt" 2>&1 || true
sed 's/^/   /' "$TRAB/volta.txt"
ANTES="$(snap_num 'antes de voltar ao snapshot 1')"
mount -o subvolid=5 "$LOOP" "$TOPO"
confere "raiz anterior guardada em @gros-antigos/"    sh -c "ls -d '$TOPO'/@gros-antigos/@-* | head -1 | xargs -I{} test -e {}/root/depois-do-1"
confere "@ novo é gravável e é o snapshot 1"          sh -c "[ \"\$(btrfs property get -ts '$TOPO/@' ro)\" = ro=false ] && ! test -e '$TOPO/@/root/depois-do-1' && test -f '$TOPO/@/etc/fstab'"
confere "módulos do GRUB são os do último grub-install, não os do snapshot (BIOS)" \
    sh -c "sha256sum < '$TOPO/@/boot/grub/i386-pc/normal.mod' | cmp - '$TRAB/normal-novo' && ! sha256sum < '$TOPO/@snapshots/1/snapshot/boot/grub/i386-pc/normal.mod' | cmp -s - '$TRAB/normal-novo'"
confere "nenhuma cópia pela metade em @gros-antigos/"  sh -c "! ls -d '$TOPO'/@gros-antigos/*.nova"
confere "estado de antes virou snapshot importante ($ANTES)" sh -c "[ -n '$ANTES' ] && grep -q '<key>important</key>' '$TOPO/@snapshots/$ANTES/info.xml'"
confere "registro em /var/log/gros/snapshots.log"     grep -q 'volta para o snapshot 1' "$A/var/log/gros/snapshots.log"
umount "$TOPO"

reiniciar() {    # "reboot": desmonta tudo e monta de novo a partir do fstab do @ atual
    matar_chroot; sleep 1; desmontar
    mount -o "subvol=/@,$OPCOES" "$LOOP" "$A"
    while read -r mp sv; do [ "$mp" = / ] || mount -o "subvol=$sv,$OPCOES" "$LOOP" "$A$mp"; done < "$TRAB/layout"
    montar_api
    mkdir -p "$A/run/dbus"; dentro dbus-daemon --system --fork >/dev/null 2>&1 || true
}
etapa "\"reboot\" no @ novo"
reiniciar
confere "depois do boot: sistema é o do snapshot 1"   sh -c "! test -e '$A/root/depois-do-1' && grep -q 'subvol=/@,' '$A/etc/fstab'"
confere "depois do boot: o PostgreSQL (programa) saiu com a volta" sh -c "! test -e '$A/usr/lib/postgresql'"
confere "depois do boot: os dados do PostgreSQL não voltaram"     cmp "$TRAB/pg_control" "$A/var/lib/postgresql/$PGV/main/global/pg_control"
confere "depois do boot: snapshots continuam lá"      dentro sh -c "snapper --no-dbus -c root list | grep -q 'antes de voltar ao snapshot 1'"
dentro gros snapshot boot "$ANTES" --auto > /dev/null 2>&1 || true
reiniciar
confere "gros snapshot boot $ANTES desfaz a volta"    test -e "$A/root/depois-do-1"
mkdir -p "$A/run/postgresql"; dentro chown postgres: /run/postgresql
dentro pg_ctlcluster "$PGV" main start || true; sleep 2
confere "a linha do PostgreSQL atravessou as duas voltas" sh -c "[ '$(psql "select linha from gros" || true)' = fica ]"
dentro pg_ctlcluster "$PGV" main stop || true

etapa "gros snapshot undo dentro de um snapshot iniciado pelo GRUB (linha de comando simulada)"
echo "BOOT_IMAGE=/@snapshots/1/snapshot/boot/vmlinuz-$KVER root=UUID=$UUID rootflags=defaults,noatime,compress=zstd:1,subvol=@snapshots/1/snapshot" > "$TRAB/cmdline"
mount --bind "$TRAB/cmdline" "$A/proc/cmdline"          # sai sozinho no reiniciar
dentro gros snapshot list > "$TRAB/list-no-snapshot.txt" 2>&1 || true
confere "list avisa que está no snapshot 1"           grep -q 'Você está no snapshot 1' "$TRAB/list-no-snapshot.txt"
confere "e avisa uma vez só"                          sh -c "[ \"\$(grep -c 'Você está no snapshot' '$TRAB/list-no-snapshot.txt')\" = 1 ]"
dentro gros snapshot undo --auto > "$TRAB/undo-no-snapshot.txt" 2>&1 || true
sed 's/^/   /' "$TRAB/undo-no-snapshot.txt"
reiniciar
confere "undo sem número tornou o snapshot 1 o sistema" sh -c "! test -e '$A/root/depois-do-1'"
mount -o subvolid=5 "$LOOP" "$TOPO"
confere "nada foi apagado: 3 raízes guardadas em @gros-antigos/" sh -c "[ \"\$(ls -d '$TOPO'/@gros-antigos/@-* | wc -l)\" = 3 ]"
umount "$TOPO"
confere "menu refeito: snapshots sim, raízes guardadas não" \
    sh -c "chroot '$A' /etc/grub.d/41_snapshots-btrfs >/dev/null 2>&1; ! grep -q 'gros-antigos' '$A/boot/grub/grub-btrfs.cfg' && grep -q 'antes de voltar' '$A/boot/grub/grub-btrfs.cfg' && chroot '$A' grub-script-check /boot/grub/grub-btrfs.cfg"
confere "undo sem número fora de snapshot é recusado" dentro sh -c "! gros snapshot undo"

# ---------------------------------------------------------------- 9. usuário ao vivo
etapa "grupos do usuário ao vivo (gancho vivo-10 + o mesmo caminho do casper: user-setup-apply)"
cp -L /etc/resolv.conf "$A/etc/resolv.conf" 2>/dev/null || true
dentro apt-get install -y -q --no-install-recommends user-setup > "$TRAB/apt-us.log" 2>&1 || tail -5 "$TRAB/apt-us.log"
( log() { echo "   $*"; }; . "$RAIZ/iso/ganchos/vivo-10-grupos-usuario-ao-vivo.sh" ) && ok "gancho vivo-10 rodou" || falha "gancho vivo-10"
cat > "$A/tmp/simula-casper.sh" <<'EOF'
#!/bin/sh
# o que o scripts/casper-bottom/25adduser do casper 26.04.2 faz, sem o initramfs
. /usr/share/debconf/confmodule
db_set passwd/root-password-crypted '*'
db_set passwd/user-password-crypted U6aMy0wojraho
db_set passwd/user-fullname "GROS ao vivo"
db_set passwd/username gros
db_set passwd/user-uid 1000
/usr/lib/user-setup/user-setup-apply > /dev/null
EOF
chmod +x "$A/tmp/simula-casper.sh"; dentro /tmp/simula-casper.sh || true
dentro id gros | sed 's/^/   /' || true
for g in dialout plugdev video render kvm; do
    confere "usuário ao vivo no grupo $g" dentro sh -c "id -nG gros | tr ' ' '\n' | grep -qx $g"
done

# ---------------------------------------------------------------- 10. dracut (padrão do Ubuntu 26.04)
etapa "dracut no lugar do initramfs-tools: o módulo 90gros-snapshot-overlay entra no initrd"
if dentro apt-get install -y -q --no-install-recommends dracut > "$TRAB/apt-dracut.log" 2>&1; then
    dentro dracut -f --kver "$KVER" /tmp/initrd-dracut.img > "$TRAB/dracut.log" 2>&1 || tail -5 "$TRAB/dracut.log"
    confere "initrd do dracut tem o gancho pre-pivot do GROS" \
        sh -c "chroot '$A' lsinitrd /tmp/initrd-dracut.img | grep -q 'pre-pivot/50-gros-snapshot-overlay.sh'"
else
    tail -5 "$TRAB/apt-dracut.log"; falha "instalar dracut"
fi

echo
echo ">> $total conferências, $falhas falha(s)"
if [ "$falhas" -eq 0 ]; then echo "SNAPSHOTS: tudo certo"; else echo "SNAPSHOTS: $falhas falha(s)"; exit 1; fi
