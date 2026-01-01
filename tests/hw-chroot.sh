#!/bin/bash
# Teste do hardware (ADR 0014) num Ubuntu 26.04 limpo (chroot) COM kernel, como na ISO:
#   - o gancho da ISO (iso/ganchos/gros-50-nvidia.sh) instala gros-hw e gros-hw-nvidia sem DKMS, com o
#     módulo nvidia aberto assinado pela Canonical, partindo de um kernel mais velho que o do archive (etapa
#     "sistema" carimbada antes): sobra só o kernel novo;
#   - o ubuntu-drivers recomenda, para a GTX 1650, o mesmo ramo do control do gros-hw-nvidia (se não, avisa);
#   - a proibição do nouveau do pacote da NVIDIA é substituída pelo gros-gpu-escolher só quando deve
#     (confere com o modprobe de verdade);
#   - o initramfs não leva o nvidia e leva a proibição do nouveau;
#   - o grub-mkconfig gera as entradas "simula PC B", "baixa latência" e "driver livre" clonadas da padrão,
#     e o grub.cfg passa no grub-script-check;
#   - gros hw gpu e gros doctor rodam; "gros remove hw-nvidia" leva o driver todo e o nouveau volta a carregar.
# Mede o tamanho do driver (download e instalado). NÃO testa boot nem placa de verdade (Fase 8a).
#
# Uso (root):  tests/hw-chroot.sh [chroot-base]       (padrão: /srv/gros-lab/chroots/resolute)
# Trabalha numa cópia descartável em $GROS_HW_TRAB (padrão /srv/gros-lab) e apaga no fim.
# Nunca escreve em disco real: o grub-mkconfig só gera um arquivo dentro do chroot (grub-probe só lê).
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
ESPELHO="${GROS_ESPELHO:-http://archive.ubuntu.com/ubuntu}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base $BASE (rode make fumaca uma vez)" >&2; exit 1; }
for p in gros-core gros-hw gros-hw-nvidia; do
    ls "$RAIZ"/dist/${p}_*.deb >/dev/null 2>&1 || { echo "falta dist/${p}_*.deb: rode 'make deb'" >&2; exit 1; }
done
ramo="$(grep -o 'nvidia-driver-[0-9]*-open' "$RAIZ/packages/gros-hw-nvidia/control" | head -1)"
ramo="${ramo#nvidia-driver-}"; ramo="${ramo%-open}"

T="$(mktemp -d "${GROS_HW_TRAB:-/srv/gros-lab}/hw-chroot.XXXXXX")"
limpar() {
    for m in dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
echo ">> cópia da base em $T"
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
mount -t devpts devpts "$T/dev/pts" 2>/dev/null || true
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true
cat > "$T/etc/apt/sources.list" <<EOF
deb $ESPELHO resolute main restricted universe multiverse
deb $ESPELHO resolute-updates main restricted universe multiverse
deb http://security.ubuntu.com/ubuntu resolute-security main restricted universe multiverse
EOF

dentro() { chroot "$T" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
falhas=0; avisos=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
aviso() { echo "  AVISO $*"; avisos=$((avisos + 1)); }
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$desc"; else falha "$desc"; fi; }
instalar() { dentro apt-get install -y -q -o Dpkg::Options::=--force-confold "$@" > "$T/tmp/apt.log" 2>&1 || { tail -30 "$T/tmp/apt.log"; echo "FALHA: apt-get install $*"; exit 1; }; }

echo ">> base: kernel do lançamento (mais velho que o do archive), GRUB (só as ferramentas), plymouth e mesa-utils"
dentro apt-get update -q >/dev/null
# o kernel do lançamento fica para sempre no archive: faz o papel de uma etapa "sistema" que ficou para trás
kvelho="$(dentro apt-cache madison linux-generic | awk -F'|' '$3 ~ /resolute\/main/ {gsub(/ /, "", $2); print $2; exit}')"
[ -n "$kvelho" ] || { echo "não achei o linux-generic do lançamento no archive" >&2; exit 1; }
# sem grub-pc/grub-efi: os postinst deles tentariam gravar o carregador num disco
instalar --no-install-recommends "linux-generic=$kvelho" "linux-image-generic=$kvelho" "linux-headers-generic=$kvelho" grub-common grub2-common kmod initramfs-tools \
    plymouth plymouth-theme-spinner mesa-utils mesa-utils-bin pciutils ubuntu-drivers-common python3-apt
KVELHO="$(find "$T/lib/modules" -mindepth 2 -maxdepth 2 -name modules.dep -printf '%P\n' | cut -d/ -f1 | sort -V | tail -1)"
echo "   kernel: $KVELHO · ramo do driver no control: $ramo"

echo ">> simulação (apt-get -s) com os .deb do GROS"
mkdir -p "$T/tmp/deb"
for p in gros-core gros-hw gros-hw-nvidia; do cp "$RAIZ"/dist/${p}_*.deb "$T/tmp/deb/"; done
dentro sh -c 'apt-get -s install /tmp/deb/*.deb' > "$T/tmp/sim.txt" 2>&1 || { tail -20 "$T/tmp/sim.txt"; echo "FALHA: simulação"; exit 1; }
confere "simulação: sem dkms nem nvidia-dkms" sh -c "! grep -E '^Inst (dkms|nvidia-dkms)' '$T/tmp/sim.txt'"
confere "simulação: nenhum kernel a mais (ex.: o da AWS)" sh -c "! grep -E '^Inst linux-(image|modules)-[0-9.]+-[0-9]+-(aws|azure|gcp|oracle|lowlatency)' '$T/tmp/sim.txt'"
confere "simulação: módulo assinado do kernel do archive" grep -q "^Inst linux-modules-nvidia-$ramo-open-[0-9].*-generic " "$T/tmp/sim.txt"
tam="$(dentro sh -c 'apt-get install --assume-no /tmp/deb/*.deb 2>&1' | grep -E 'newly installed|Need to get|disk space' || true)"
printf '%s\n' "$tam" | while IFS= read -r l; do echo "   $l"; done

echo ">> instalação de verdade: gros-core, depois o gancho da ISO (iso/ganchos/gros-50-nvidia.sh) como o construir.sh o roda"
instalar "/tmp/deb/$(basename "$(find "$T/tmp/deb" -name 'gros-core_*.deb' | head -1)")"
if (
    set -euo pipefail
    # o mesmo ambiente que o iso/construir.sh dá aos ganchos
    R="$T"; REPO="$RAIZ"; EDICAO=lite; SEM_FORNECEDOR=0
    log() { printf '   >> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
    apt_instalar() { dentro apt-get install -y -q -o Dpkg::Options::=--force-confold -o APT::Install-Suggests=false "$@" > "$T/tmp/apt-gancho.log" 2>&1 || { tail -30 "$T/tmp/apt-gancho.log"; return 1; }; }
    export R REPO EDICAO SEM_FORNECEDOR
    # shellcheck disable=SC1091
    . "$RAIZ/iso/ganchos/gros-50-nvidia.sh"
); then ok "gancho gros-50-nvidia da ISO"; else falha "gancho gros-50-nvidia da ISO"; fi
KV="$(find "$T/lib/modules" -mindepth 2 -maxdepth 2 -name modules.dep -printf '%P\n' | cut -d/ -f1 | sort -V | tail -1)"
echo "   kernel depois do gancho: $KV"
confere "o kernel velho ($KVELHO) saiu: módulos, vmlinuz, initramfs e pacotes" sh -c "[ '$KV' != '$KVELHO' ] && ! ls -d '$T'/lib/modules/$KVELHO '$T'/boot/*-$KVELHO 2>/dev/null | grep -q . && ! chroot '$T' dpkg-query -W -f='\${db:Status-Abbrev} \${Package}\n' 'linux-*' | grep -E '^(ii|rc).*-${KVELHO%-*}(-|\$)'"
confere "sobrou um kernel só, com vmlinuz e initramfs" sh -c "[ \$(ls '$T'/lib/modules/*/modules.dep | wc -l) = 1 ] && test -e '$T/boot/vmlinuz-$KV' && test -e '$T/boot/initrd.img-$KV'"
confere "gros-hw-nvidia instalado" sh -c "chroot '$T' dpkg-query -W -f='\${Status}' gros-hw-nvidia | grep -q 'install ok installed'"
confere "sem dkms" sh -c "! chroot '$T' dpkg-query -W -f='\${Status}' dkms 2>/dev/null | grep -q 'install ok installed'"
confere "módulo nvidia aberto para o kernel $KV" sh -c "ls '$T'/lib/modules/$KV/kernel/nvidia-$ramo-open/nvidia.ko*"
sig="$(dentro modinfo -k "$KV" -F signer nvidia 2>/dev/null || true)"
confere "módulo assinado pela Canonical ($sig)" test "$sig" = "Canonical Ltd. Kernel Module Signing"
confere "nvidia-drm: modeset e fbdev ligados por padrão (modinfo)" sh -c "chroot '$T' modinfo -k $KV -p nvidia_drm | grep -q '^modeset:.*1 = enable (default)' && chroot '$T' modinfo -k $KV -p nvidia_drm | grep -q '^fbdev:.*1 = enable (default)'"
confere "serviços de suspensão da NVIDIA habilitados" sh -c "test -L '$T/etc/systemd/system/systemd-suspend.service.wants/nvidia-suspend.service' && test -L '$T/etc/systemd/system/systemd-suspend.service.wants/nvidia-resume.service' && test -L '$T/etc/systemd/system/systemd-hibernate.service.wants/nvidia-hibernate.service'"
confere "gros-gpu-escolher ligado no sysinit" test -e "$T/usr/lib/systemd/system/sysinit.target.wants/gros-gpu-escolher.service"
if dentro systemd-analyze verify /usr/lib/systemd/system/gros-gpu-escolher.service > "$T/tmp/verify.log" 2>&1; then
    ok "unidade gros-gpu-escolher válida (systemd-analyze verify)"
else
    falha "unidade gros-gpu-escolher válida (systemd-analyze verify)"; sed 's/^/      /' "$T/tmp/verify.log"
fi

echo ">> o ubuntu-drivers recomenda o mesmo ramo para a GTX 1650 (10de:1f82)?"
F="$T/tmp/sysfalso/devices/pci0000:00/0000:01:00.0"
mkdir -p "$F"
echo pci:v000010DEd00001F82sv00001043sd00008774bc03sc00i00 > "$F/modalias"
printf '0x10de\n' > "$F/vendor"; printf '0x1f82\n' > "$F/device"; printf '0x030000\n' > "$F/class"
rec="$(dentro env UBUNTU_DRIVERS_SYS_DIR=/tmp/sysfalso ubuntu-drivers list --recommended 2>/dev/null | grep -o '^nvidia-driver-[^ ,]*' | head -1 || true)"
# (com kernel instalado ele imprime o par na mesma linha: "nvidia-driver-N-open linux-modules-nvidia-N-open-generic")
mods="$(dentro python3 -c 'import apt_pkg, sys, UbuntuDrivers.detect as d; apt_pkg.init(); print(d.get_linux_modules_metapackage(apt_pkg.Cache(None), sys.argv[1]))' "nvidia-driver-$ramo-open" 2>/dev/null | tail -1 || true)"
echo "   ubuntu-drivers: $rec + $mods"
confere "o ubuntu-drivers oferece algum driver" test -n "$rec"
# a recomendação muda sozinha quando sai ramo novo no archive: o nosso segue funcionando, então avisa em vez de falhar
if [ "$rec" = "nvidia-driver-$ramo-open" ]; then
    ok "ubuntu-drivers recomenda nvidia-driver-$ramo-open"
else
    aviso "o ubuntu-drivers agora recomenda $rec, não o $ramo do control: decidir se o GROS troca de ramo (ADR 0014)"
fi
confere "o driver $ramo aceita a GTX 1650" sh -c "chroot '$T' dpkg-query -W -f='\${Modaliases}' nvidia-driver-$ramo-open | grep -qi 'v000010DEd00001F82'"
confere "e o módulo pré-compilado linux-modules-nvidia-$ramo-open-generic" test "$mods" = "linux-modules-nvidia-$ramo-open-generic"

echo ">> modprobe: proibição do nouveau e a substituição do gros-gpu-escolher"
# o udev carrega o driver de uma placa pelo modalias, aplicando a lista de bloqueio (modprobe -b);
# carrega <modalias|nome> lista os módulos que entrariam (sem carregar nada: -n)
carrega() { chroot "$T" modprobe -S "$KV" -b -n -v "$1" 2>/dev/null | grep -o '[^/]*\.ko' | sed 's/\.ko$//' | sort -u | tr '\n' ' '; }
GTX1650=pci:v000010DEd00001F82sv00001043sd00008774bc03sc00i00
GTX1060=pci:v000010DEd00001C03sv00001043sd000085B0bc03sc00i00
so_nvidia()  { local m; m="$(carrega "$1")"; [[ " $m" == *" nvidia "* && " $m" != *" nouveau "* ]]; }
so_nouveau() { local m; m="$(carrega "$1")"; [[ " $m" == *" nouveau "* && " $m" != *" nvidia "* ]]; }
nenhum()     { local m; m="$(carrega "$1")"; [[ " $m" != *" nouveau "* && " $m" != *" nvidia "* ]]; }
echo "   padrão, GTX 1650: $(carrega $GTX1650)"
confere "padrão do pacote: a GTX 1650 pega o nvidia, não o nouveau" so_nvidia $GTX1650
confere "padrão do pacote: nem pedindo pelo nome o nouveau entra (alias off)" nenhum nouveau
# GTX 1060 (Pascal, 10de:1c03): o driver aberto não aceita -> libera o nouveau
G="$T/tmp/sys1060/bus/pci/devices/0000:01:00.0"; mkdir -p "$G"
printf '0x10de\n' > "$G/vendor"; printf '0x1c03\n' > "$G/device"; printf '0x030000\n' > "$G/class"
echo "ro quiet splash" > "$T/tmp/cmdline"
dentro env GROS_SYS=/tmp/sys1060 GROS_CMDLINE=/tmp/cmdline /usr/lib/gros/hw/gpu-escolher | sed 's/^/   /'
confere "placa antiga: escolha = livre (lista lida do dpkg)" grep -q '^escolha=livre$' "$T/run/gros/gpu-escolha"
echo "   livre, GTX 1060: $(carrega $GTX1060)"
confere "placa antiga: a placa pega o nouveau, não o nvidia" so_nouveau $GTX1060
confere "placa antiga: nem pedindo pelo nome o nvidia entra" nenhum nvidia
# GTX 1650 (10de:1f82): aceita -> volta ao padrão
sed -i 's/0x1c03/0x1f82/' "$G/device"
dentro env GROS_SYS=/tmp/sys1060 GROS_CMDLINE=/tmp/cmdline /usr/lib/gros/hw/gpu-escolher | sed 's/^/   /'
confere "GTX 1650: escolha = nvidia e sem arquivo em /run/modprobe.d" sh -c "grep -q '^escolha=nvidia$' '$T/run/gros/gpu-escolha' && ! test -e '$T/run/modprobe.d/nvidia-graphics-drivers.conf'"
confere "GTX 1650: de volta ao nvidia" so_nvidia $GTX1650
echo "ro gros.video=nenhum" > "$T/tmp/cmdline"
dentro env GROS_SYS=/tmp/sys1060 GROS_CMDLINE=/tmp/cmdline /usr/lib/gros/hw/gpu-escolher >/dev/null
confere "gros.video=nenhum: a placa não pega nem nvidia nem nouveau" nenhum $GTX1650
rm -rf "$T/run/modprobe.d" "$T/run/gros"

echo ">> initramfs"
dentro update-initramfs -u -k "$KV" >/dev/null 2>&1 || true
dentro lsinitramfs "/boot/initrd.img-$KV" > "$T/tmp/initrd.txt"
confere "initramfs sem o módulo nvidia (ele carrega do disco, depois do gros-gpu-escolher)" sh -c "! grep -qE '/nvidia(-drm|-modeset|-uvm)?\.ko' '$T/tmp/initrd.txt'"
confere "initramfs com a proibição do nouveau do pacote" grep -q 'modprobe.d/nvidia-graphics-drivers.conf' "$T/tmp/initrd.txt"
if grep -q '/nouveau\.ko' "$T/tmp/initrd.txt"; then echo "   (o nouveau.ko está no initramfs — vem do plymouth — e fica proibido lá dentro)"; else echo "   (o nouveau.ko não está no initramfs)"; fi

echo ">> GRUB: grub-mkconfig com o 12_gros"
mkdir -p "$T/etc/default/grub.d" "$T/boot/grub"
printf 'GRUB_DISTRIBUTOR="GROS"\n' > "$T/etc/default/grub.d/50-gros.cfg"
confere "12_gros instalado e executável" test -x "$T/etc/grub.d/12_gros"
if dentro grub-mkconfig -o /tmp/grub.cfg > "$T/tmp/mkconfig.log" 2>&1; then
    ok "grub-mkconfig rodou"
    confere "grub.cfg válido (grub-script-check)" dentro grub-script-check /tmp/grub.cfg
    confere "entrada 'simula PC B' com id próprio" grep -q "^menuentry 'GROS — simula PC B (8 GB, 4 CPUs, vídeo da placa-mãe)'.*'gros-simula-pc-b' {" "$T/tmp/grub.cfg"
    confere "entrada 'baixa latência' com id próprio" grep -q "^menuentry 'GROS — baixa latência (preempt=full)'.*'gros-baixa-latencia' {" "$T/tmp/grub.cfg"
    confere "entrada 'driver livre' com id próprio" grep -q "^menuentry 'GROS — NVIDIA com o driver livre (nouveau)'.*'gros-driver-livre' {" "$T/tmp/grub.cfg"
    padrao="$(awk '/gnulinux-simple/{f=1} f && /^\tlinux/{print; exit}' "$T/tmp/grub.cfg")"
    simula="$(awk '/gros-simula-pc-b/{f=1} f && /^\tlinux/{print; exit}' "$T/tmp/grub.cfg")"
    baixa="$(awk '/gros-baixa-latencia/{f=1} f && /^\tlinux/{print; exit}' "$T/tmp/grub.cfg")"
    livre="$(awk '/gros-driver-livre/{f=1} f && /^\tlinux/{print; exit}' "$T/tmp/grub.cfg")"
    echo "   padrão: $padrao"; echo "   simula: $simula"; echo "   baixa:  $baixa"; echo "   livre:  $livre"
    base_padrao="${padrao% \$vt_handoff}"          # o 10_linux da Ubuntu termina a linha com $vt_handoff
    if [ -n "$padrao" ] && [[ "$simula" == "$base_padrao"* ]] && [[ "$baixa" == "$base_padrao"* ]] && [[ "$livre" == "$base_padrao"* ]]; then
        ok "clones começam igual à entrada padrão (kernel, raiz, parâmetros)"
    else
        falha "clones começam igual à entrada padrão (kernel, raiz, parâmetros)"
    fi
    if [[ "$simula" == *" mem=8G maxcpus=4 gros.perfil=pc-b gros.video=nenhum modprobe.blacklist=nouveau,nova,nova_core,nvidia,"* && "$simula" == *" module_blacklist=nouveau,"* ]]; then
        ok "simula PC B: mem=8G maxcpus=4 e vídeo dedicado barrado"
    else
        falha "simula PC B: mem=8G maxcpus=4 e vídeo dedicado barrado"
    fi
    if [[ "$baixa" == *" preempt=full gros.perfil=baixa-latencia"* ]]; then ok "baixa latência: preempt=full"; else falha "baixa latência: preempt=full"; fi
    if [[ "$livre" == *" gros.video=livre module_blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm,nvidia_peermem"* ]]; then
        ok "driver livre: nvidia barrado, nouveau não"
    else
        falha "driver livre: nvidia barrado, nouveau não"
    fi
    confere "'Found linux image' sem repetição" sh -c "[ \$(grep -c 'Found linux image' '$T/tmp/mkconfig.log') -le 1 ]"
    cp "$T/tmp/grub.cfg" "${GROS_HW_GRUBCFG:-/dev/null}" 2>/dev/null || true
else
    cat "$T/tmp/mkconfig.log"; falha "grub-mkconfig"
fi

echo ">> gros hw gpu e gros doctor dentro do chroot"
confere "gros hw gpu roda" dentro gros hw gpu --nao-gravar
dentro gros hw gpu --nao-gravar 2>&1 | sed 's/^/   /'
confere "gros doctor roda e mostra o vídeo" sh -c "chroot '$T' /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 gros doctor | grep -q 'vídeo'"

echo ">> remoção"
if dentro gros remove hw-nvidia > "$T/tmp/remover.log" 2>&1; then ok "gros remove hw-nvidia"; else tail -20 "$T/tmp/remover.log"; falha "gros remove hw-nvidia"; fi
# a libxnvctrl0 vem do fonte nvidia-settings, mas é uma biblioteca do X que outros programas usam: fica para o autoremove
sobrou="$(dentro dpkg-query -W -f='${db:Status-Abbrev} ${Package} ${source:Package}\n' | awk '$1 != "un" && $2 != "libxnvctrl0" && ($3 ~ /^nvidia-/ || $2 ~ /^linux-modules-nvidia-/ || $2 == "gros-hw-nvidia") {printf "%s ", $2}')"
confere "não sobrou pacote do driver (${sobrou:-nenhum})" test -z "$sobrou"
confere "não sobrou proibição do nouveau no modprobe.d" sh -c "! grep -rlE '^(blacklist|alias) nouveau' '$T/usr/lib/modprobe.d' '$T/etc/modprobe.d'"
echo "   sem o driver, GTX 1060: $(carrega $GTX1060)· GTX 1650: $(carrega $GTX1650)"
confere "o nouveau volta a carregar (GTX 1060 e GTX 1650)" sh -c "exit $(so_nouveau $GTX1060 && so_nouveau $GTX1650 && echo 0 || echo 1)"
dentro lsinitramfs "/boot/initrd.img-$KV" > "$T/tmp/initrd2.txt"
confere "o initramfs foi refeito sem a proibição do nouveau" sh -c "test -s '$T/tmp/initrd2.txt' && ! grep -q 'nvidia-graphics-drivers' '$T/tmp/initrd2.txt'"
dentro grub-mkconfig -o /tmp/grub2.cfg >/dev/null 2>&1 || true
confere "a entrada 'driver livre' sai do menu, as outras ficam" sh -c "grep -q gros-simula-pc-b '$T/tmp/grub2.cfg' && ! grep -q gros-driver-livre '$T/tmp/grub2.cfg'"
confere "o kernel continua instalado" test -e "$T/boot/vmlinuz-$KV"
confere "gros remove hw-nvidia de novo não dá erro" dentro gros remove hw-nvidia
confere "purge do gros-hw tira o 12_gros" sh -c "chroot '$T' /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive apt-get purge -y -q gros-hw && ! test -e '$T/etc/grub.d/12_gros'"

echo
[ "$avisos" -eq 0 ] || echo "HW: $avisos aviso(s) acima, que não reprovam"
if [ "$falhas" -eq 0 ]; then echo "HW: tudo certo"; else echo "HW: $falhas falha(s)"; exit 1; fi
