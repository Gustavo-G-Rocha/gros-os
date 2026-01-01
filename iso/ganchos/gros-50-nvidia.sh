# shellcheck shell=bash
# Gancho da etapa "gros" (lido com "." por iso/construir.sh): hardware e driver NVIDIA. ADR 0014.
#
# Instala gros-hw (entradas extras do GRUB) e gros-hw-nvidia (driver NVIDIA com os módulos
# ABERTOS pré-compilados e assinados pela Canonical) em TODA ISO, Lite e Full, com ou sem fornecedor:
# o driver vem do archive da Ubuntu (restricted), não de repositório de terceiro.
# O sistema ao vivo e o instalado (o Calamares copia o squashfs) saem iguais.
#
# Antes, põe o kernel em dia e deixa UM só: o módulo assinado só existe no archive para o kernel mais novo, e a etapa
# "sistema" pode ter sido carimbada semanas antes, com um kernel que ficou para trás.
#
# Falha alto (a ISO não sai) se: o DKMS entrar (módulo sem assinatura = não carrega com Secure Boot),
# algum kernel instalado ficar sem o módulo nvidia, ou a assinatura não for da Canonical.

# o metapacote do kernel é o mesmo da etapa "sistema" (a lista do apt a etapa "gros" acabou de atualizar)
hw_meta="$(grep -m1 -E '^linux-generic' "$REPO/iso/pacotes-live.txt")"
apt_instalar "$hw_meta"
hw_novo="$(find "$R/boot" -maxdepth 1 -name 'vmlinuz-*' -printf '%f\n' | sort -V | tail -1)"
hw_novo="${hw_novo#vmlinuz-}"
[ -n "$hw_novo" ] || { echo "nvidia: nenhum kernel em $R/boot" >&2; exit 1; }
for hw_k in "$R"/lib/modules/*/; do
    hw_kv="$(basename "$hw_k")"
    [ "$hw_kv" != "$hw_novo" ] && [ -e "$hw_k/modules.dep" ] || continue
    # tudo que leva a versão no nome: linux-image-7.0.0-44-generic, linux-headers-7.0.0-44, linux-modules-nvidia-...
    hw_abi="${hw_kv%-*}"
    # shellcheck disable=SC2016
    hw_velhos="$(dentro dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'linux-*' |
        awk -v abi="-$hw_abi" '$1 != "un" { n = index($2 "-", abi "-"); if (n) print $2 }')"
    log "nvidia: kernel $hw_kv ficou para trás do archive (agora é o $hw_novo): removendo"
    # shellcheck disable=SC2086
    [ -z "$hw_velhos" ] || dentro apt-get purge -y -q $hw_velhos
    # o que a remoção não apaga (módulo gerado na máquina, initramfs) não pode ir na ISO
    rm -rf --one-file-system "${R:?}/lib/modules/$hw_kv" "$R/boot/initrd.img-$hw_kv" "$R/var/lib/initramfs-tools/$hw_kv"
done

log "nvidia: instalando gros-hw e gros-hw-nvidia (driver da NVIDIA, módulos assinados)"
hw_debs=""
for hw_p in gros-hw gros-hw-nvidia; do
    hw_deb="$(find "$REPO/dist" -maxdepth 1 -name "${hw_p}_*.deb" | sort -V | tail -1)"
    [ -n "$hw_deb" ] || { echo "nvidia: falta dist/${hw_p}_*.deb (rode 'make deb')" >&2; exit 1; }
    cp "$hw_deb" "$R/tmp/"
    hw_debs="$hw_debs /tmp/$(basename "$hw_deb")"
done
# shellcheck disable=SC2086
apt_instalar $hw_debs
for hw_deb in $hw_debs; do rm -f "$R$hw_deb"; done

# shellcheck disable=SC2016
if dentro dpkg-query -W -f='${Status}' dkms 2>/dev/null | grep -q 'install ok installed'; then
    echo "nvidia: o DKMS entrou no sistema — o módulo compilado na máquina não é assinado (Secure Boot)" >&2
    exit 1
fi
hw_n=0
for hw_k in "$R"/lib/modules/*/; do
    hw_kv="$(basename "$hw_k")"
    [ -e "$hw_k/modules.dep" ] || continue
    hw_sig="$(dentro modinfo -k "$hw_kv" -F signer nvidia 2>/dev/null || true)"
    if [ "$hw_sig" != "Canonical Ltd. Kernel Module Signing" ]; then
        echo "nvidia: kernel $hw_kv sem o módulo nvidia assinado pela Canonical (assinatura: '${hw_sig:-nenhuma}')" >&2
        exit 1
    fi
    hw_n=$((hw_n + 1))
done
[ "$hw_n" -gt 0 ] || { echo "nvidia: nenhum kernel em $R/lib/modules" >&2; exit 1; }
log "nvidia: ok — $hw_n kernel(s) com o módulo nvidia aberto assinado; sem DKMS"
unset hw_debs hw_p hw_deb hw_k hw_kv hw_sig hw_n hw_meta hw_novo hw_abi hw_velhos
