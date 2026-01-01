# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." por iso/construir.sh): grupos do usuário ao vivo "gros".
#
# Como o casper do 26.04 cria o usuário ao vivo (conferido no casper 26.04.2):
#   initramfs -> scripts/casper-bottom/25adduser -> chroot /root /usr/lib/user-setup/user-setup-apply
# O nome vem do /etc/casper.conf (USERNAME); os grupos extras vêm da pergunta debconf
# "passwd/user-default-groups" do pacote user-setup, lida dentro do sistema ao vivo. O padrão é
# "adm cdrom dip lpadmin plugdev sambashare debian-tor libvirtd users" — sem dialout, video, render
# nem kvm. O casper não tem outra chave para isso; o sudo vem de /etc/sudoers.d/casper.
#
# Aqui a pergunta é pré-respondida no debconf do sistema que vira o squashfs. Grupo que não existe é
# pulado pelo user-setup-apply (adduser ... || true). Depois do instalador, quem cria o usuário é o
# Calamares (users.conf), não isto.
GRUPOS_VIVO="adm cdrom dip lpadmin plugdev sambashare users dialout video render kvm"
log "usuário ao vivo: grupos $GRUPOS_VIVO"
echo "user-setup passwd/user-default-groups string $GRUPOS_VIVO" | dentro debconf-set-selections
case "$(dentro debconf-show user-setup)" in
    *"passwd/user-default-groups: $GRUPOS_VIVO"*) ;;
    *) echo "gancho vivo-10: o debconf não guardou os grupos do usuário ao vivo" >&2; return 1 ;;
esac
