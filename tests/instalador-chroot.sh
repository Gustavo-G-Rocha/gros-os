#!/bin/bash
# Instalador do GROS sem VM (ADR 0022), num Ubuntu 26.04 limpo dentro de um disco em ARQUIVO (GPT com FAT em /boot/efi):
#   1. pasta EFI: o grub-install que o Calamares roda, e depois a reinstalação do grub-efi-amd64-signed e do shim-signed
#      (o que uma atualização faz), só escrevem em EFI/ubuntu e EFI/BOOT; o Windows ao lado fica intacto;
#   2. sobras: com o casper e o Calamares instalados e o iso/calamares copiado, o que o módulo "packages" e o
#      shellprocess_gros_final fazem não deixa nada do instalador para trás;
#   3. nível do agente: 1 na imagem com o casper, 3 no disco instalado (com dist/gros-agent*.deb montado).
#
#   sudo tests/instalador-chroot.sh [chroot-base]          (ou: sudo make fumaca-instalador)
#
# Não grava na NVRAM da máquina (o /sys/firmware do chroot é vazio) e só usa o loop do próprio arquivo.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base em $BASE (tests/base-chroot.sh)" >&2; exit 1; }
T="$(mktemp -d "${GROS_TESTE_BASE:-/srv/gros-lab}/k04-instalador.XXXXXX")"
A="$T/a"; LOOP=""; falhas=0; total=0
limpar() {
    set +e
    for m in $(findmnt -rn -o TARGET | grep -E "^$A(/|$)" | sort -r); do umount -l "$m"; done
    [ -z "$LOOP" ] || losetup -d "$LOOP"
    findmnt -rn -o TARGET | grep -q "^$A" || rm -rf --one-file-system "$T"
}
trap limpar EXIT
confere() { local d="$1"; shift; total=$((total + 1)); if "$@" > /dev/null 2>&1; then echo "  ok    $d"; else echo "  FALHA $d"; falhas=$((falhas + 1)); fi; }
dentro() { chroot "$A" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
instalar() { dentro apt-get install -y -q --no-install-recommends "$@" > "$T/apt.log" 2>&1 || { tail -30 "$T/apt.log"; exit 1; }; }
chave() { sed -nE "s/^$1: *\"?([^\"#]*[^\"# ])\"?.*/\1/p" "$RAIZ/iso/calamares/modules/bootloader.conf"; }

echo ">> disco em arquivo e Ubuntu limpo"
truncate -s 8G "$T/disco.img"
printf 'label: gpt\nsize=100M, type=U\ntype=L\n' | sfdisk -q "$T/disco.img"
LOOP="$(losetup -Pf --show "$T/disco.img")"; udevadm settle
mkfs.vfat -F 32 "${LOOP}p1" > /dev/null; mkfs.ext4 -q "${LOOP}p2"
mkdir "$A"; mount "${LOOP}p2" "$A"; cp -a "$BASE/." "$A/"
mkdir -p "$A/boot/efi"; mount "${LOOP}p1" "$A/boot/efi"
mount -t proc proc "$A/proc"; mount -t sysfs sys "$A/sys"; mount -t tmpfs vazio "$A/sys/firmware"
mount --rbind /dev "$A/dev"; mount --make-rslave "$A/dev"; mount -t tmpfs tmpfs "$A/run"
rm -f "$A/etc/resolv.conf"; cp -L /etc/resolv.conf "$A/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$A/usr/sbin/policy-rc.d"; chmod +x "$A/usr/sbin/policy-rc.d"
dentro apt-get update -qq || true

echo ">> pasta EFI"
E="$A/boot/efi/EFI"
mkdir -p "$E/Microsoft/Boot" "$E/Boot"; echo windows | tee "$E/Microsoft/Boot/bootmgfw.efi" > "$E/Boot/bootx64.efi"
instalar grub-efi-amd64-signed shim-signed grub2-common grub-efi-amd64-bin efibootmgr
mkdir -p "$A/etc/default/grub.d"
cp "$RAIZ/packages/gros-desktop/raiz/etc/default/grub.d/50-gros.cfg" "$A/etc/default/grub.d/"
# o que o módulo grubcfg do Calamares escreve: o nome vem da marca do instalador
printf "GRUB_CMDLINE_LINUX_DEFAULT='quiet splash'\nGRUB_DISTRIBUTOR='GROS'\n" > "$A/etc/default/grub"
pastas() { [ "$(ls "$E" | tr '[:upper:]' '[:lower:]' | sort | tr '\n' ' ')" = "boot microsoft ubuntu " ]; }
mesmo() { cmp "$A/$1" "$E/$2"; }
SHIM=usr/lib/shim/shimx64.efi.signed.latest; [ -e "$A/$SHIM" ] || SHIM=usr/lib/shim/shimx64.efi.signed
GRUB=usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed
# como o módulo bootloader do Calamares chama (mais --no-nvram)
dentro "$(chave grubInstall)" --target=x86_64-efi --efi-directory=/boot/efi "--bootloader-id=$(chave efiBootloaderId)" \
    --force --no-nvram > "$T/gi.log" 2>&1 || cat "$T/gi.log"
confere "instalador: só EFI/ubuntu e EFI/BOOT (mais a do Windows)"     pastas
confere "o GRUB assinado procura a configuração em EFI/ubuntu"         sh -c "strings '$A/$GRUB' | grep -qi '^/EFI/ubuntu'"
confere "e ela está lá"                                                test -s "$E/ubuntu/grub.cfg"
confere "cópia de reserva EFI/BOOT/BOOTX64.EFI é o shim assinado"      mesmo "$SHIM" Boot/bootx64.efi
confere "o Calamares não troca esse shim pelo GRUB"                    grep -qx 'installEFIFallback: false' "$RAIZ/iso/calamares/modules/bootloader.conf"
rm "$E/ubuntu/grubx64.efi"; echo velho > "$E/Boot/bootx64.efi"
dentro apt-get install --reinstall -y -q grub-efi-amd64-signed shim-signed > "$T/re.log" 2>&1 || cat "$T/re.log"
confere "atualização do GRUB e do shim: nenhuma pasta nova na EFI"     pastas
confere "atualização grava o GRUB novo em EFI/ubuntu"                  mesmo "$GRUB" ubuntu/grubx64.efi
confere "atualização refaz a cópia de reserva com o shim"              mesmo "$SHIM" Boot/bootx64.efi
confere "EFI/Microsoft intacta"                                        grep -qx windows "$E/Microsoft/Boot/bootmgfw.efi"
touch "$A/boot/vmlinuz-9.9-generic"
dentro grub-mkconfig > "$T/grub.cfg" 2>/dev/null || true
confere "títulos do menu continuam GROS"                               grep -q "^menuentry 'GROS GNU/Linux'" "$T/grub.cfg"
confere "e nenhum título diz Ubuntu"                                   sh -c "! grep -E '^\s*(menuentry|submenu) ' '$T/grub.cfg' | grep -q Ubuntu"

# com um menu anterior sem Windows, que é quando o padrão do Ubuntu não procura; o os-prober é de mentira: não vê o loop
touch "$A/boot/grub/grub.cfg"
printf '#!/bin/sh\necho "%s@/EFI/Microsoft/Boot/bootmgfw.efi:Windows Boot Manager:Windows:efi"\n' "${LOOP}p1" > "$A/usr/bin/os-prober"
cp "$A/usr/bin/os-prober" "$A/usr/bin/linux-boot-prober"; chmod 755 "$A/usr/bin/os-prober" "$A/usr/bin/linux-boot-prober"
dentro grub-mkconfig > "$T/grub.cfg" 2> "$T/mk.log" || cat "$T/mk.log"
confere "Windows na EFI: entra no menu do GROS"                        grep -q "^menuentry 'Windows Boot Manager" "$T/grub.cfg"
mv "$E/Microsoft" "$T/"
dentro grub-mkconfig > "$T/grub.cfg" 2>/dev/null || true
confere "sem Windows na EFI: não procura outros sistemas"              sh -c "grep -q '^menuentry .GROS' '$T/grub.cfg' && ! grep -q Windows '$T/grub.cfg'"
mv "$T/Microsoft" "$E/"; rm "$A/usr/bin/os-prober" "$A/usr/bin/linux-boot-prober"

echo ">> sobras do instalador"
instalar casper calamares calamares-settings-ubuntu-common-data initramfs-tools
# o gros-agent entra com o casper já na imagem, como na etapa "gros" da ISO, e passa pelo gancho vivo-60
mkdir "$A/tmp/deb"; cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-agent_*.deb "$A/tmp/deb/"
dentro sh -c 'apt-get install -y -q --no-install-recommends /tmp/deb/*.deb' > "$T/apt.log" 2>&1 || { tail -30 "$T/apt.log"; exit 1; }
confere "imagem: agente no nível 1, com a marca para o instalador"     sh -c "grep -qx 1 '$A/etc/gros/agent.level' && test -e '$A/var/lib/gros/agent/nivel-pela-imagem'"
( set +e; log() { :; }; R="$A"; . "$RAIZ/iso/ganchos/vivo-60-nivel-do-agente.sh" ) > "$T/g60.log" 2>&1 && r=0 || r=$?
confere "gancho vivo-60 aceita a imagem no nível 1"                    test "$r" = 0
echo 3 > "$A/etc/gros/agent.level"
( set +e; log() { :; }; R="$A"; . "$RAIZ/iso/ganchos/vivo-60-nivel-do-agente.sh" ) > "$T/g60.log" 2>&1 && r=0 || r=$?
confere "e para a montagem com ela no 3"                               test "$r" != 0
echo 1 > "$A/etc/gros/agent.level"
cp -a "$RAIZ/iso/calamares/." "$A/etc/calamares/"
mkdir -p "$A/usr/share/calamares/lang"; touch "$A/usr/share/calamares/lang/calamares_pt_BR.qm" "$A/etc/casper.conf"
install -D -m 0644 "$RAIZ/iso/extras/gros-instalar.desktop" "$A/usr/share/applications/gros-instalar.desktop"
install -D -m 0755 "$RAIZ/iso/extras/gros-instalar.desktop" "$A/etc/skel/Desktop/gros-instalar.desktop"
touch "$A/etc/xdg/kscreenlockerrc" 2>/dev/null || { mkdir -p "$A/etc/xdg"; touch "$A/etc/xdg/kscreenlockerrc"; }
mkdir -p "$A/srv/ros-bags"
dentro useradd -m -s /bin/bash gustavo                       # o /etc/skel vai junto, como no módulo users
confere "antes de limpar há o que limpar"                              test -e "$A/home/gustavo/Desktop/gros-instalar.desktop"
# shellcheck disable=SC2046  # a lista de pacotes é para separar
dentro apt-get --purge -q -y remove $(sed -n 's/^      - //p' "$RAIZ/iso/calamares/modules/packages.conf") > "$T/rm.log" 2>&1 || cat "$T/rm.log"
dentro apt-get --purge -q -y autoremove >> "$T/rm.log" 2>&1 || cat "$T/rm.log"
python3 - "$RAIZ/iso/calamares/modules/shellprocess_gros_final.conf" > "$T/final.sh" <<'PY'
import sys, yaml
for c in yaml.safe_load(open(sys.argv[1], encoding="utf-8"))["script"]:
    print(c.lstrip("-"))
PY
while read -r c; do ROOT="$A" USER=gustavo sh -c "$c" < /dev/null > /dev/null 2>&1 || true; done < "$T/final.sh"
find "$A/etc" "$A/usr" "$A/home" "$A/var/lib" "$A/boot" -xdev \( -iname '*calamares*' -o -iname '*casper*' -o -name 'gros-instalar*' \
    -o -name kscreenlockerrc \) ! -path '*/var/lib/apt/*' ! -path '*/var/lib/dpkg/*' \
    ! -path '*/skills/gros-instalar-app*' > "$T/restos" || true
sed 's/^/   resto: /' "$T/restos"
confere "nenhum arquivo do Calamares, do casper ou do atalho"          test ! -s "$T/restos"
confere "sem pasta Desktop vazia no usuário nem no /etc/skel"          test ! -e "$A/home/gustavo/Desktop" -a ! -e "$A/etc/skel/Desktop"
confere "disco instalado: agente no nível 3, sem a marca"             sh -c "grep -qx 3 '$A/etc/gros/agent.level' && ! test -e '$A/var/lib/gros/agent/nivel-pela-imagem'"
confere "com o modo do nível 3 e o Remote Control ligado"              sh -c "grep -q bypassPermissions '$A/etc/claude-code/managed-settings.d/20-gros-nivel.json' && test -L '$A/etc/systemd/user/default.target.wants/gros-remote.service' && grep -qx '[*]' '$A/var/lib/gros/agent/remoto-de-fabrica'"
confere "atalho ros-bags do usuário aponta para /srv/ros-bags"          test "$(readlink "$A/home/gustavo/ros-bags")" = /srv/ros-bags

echo; echo ">> $total conferências, $falhas falha(s)"
[ "$falhas" = 0 ] && echo "INSTALADOR: tudo certo" || { echo "INSTALADOR: falhou"; exit 1; }
