# shellcheck shell=bash
# Gancho da etapa "gros" (lido com "." por iso/construir.sh): põe no sistema da ISO o gros-archive-keyring
# (chave do repositório APT do GROS + fonte deb822), o MESMO .deb que um Kubuntu 26.04 existente instala
# para receber os gros-* (ADR 0018). O repositório local temporário da etapa já saiu; aqui é dpkg direto.
#
# A chave só entra com a impressão digital conferida contra distro.conf [apt] impressao_digital: antes de instalar
# (o .deb pode ser de uma montagem antiga) e depois, no arquivo que o apt vai ler. Se não bater, a montagem PARA.
# Sem a chave pública do Gustavo o pacote não é montado: a ISO sai sem o repositório do GROS, com AVISO.
# Variáveis e funções do construir.sh: R, REPO, dentro, log.

gancho_chave="$REPO/packages/gros-archive-keyring/chave.py"
gancho_deb="$(find "$REPO/dist" -name 'gros-archive-keyring_*_all.deb' | sort -V | tail -n 1)"
if [ -z "$gancho_deb" ]; then
    # etapa refeita depois de a chave sair do repositório: a de uma montagem anterior não pode ficar no sistema
    if [ -e "$R/usr/share/keyrings/gros-archive-keyring.gpg" ]; then dentro dpkg --purge gros-archive-keyring; fi
    log "AVISO gros-20: sem dist/gros-archive-keyring_*.deb (falta packages/gros-archive-keyring/chave-publica.asc):" \
        "a ISO sai sem o repositório APT do GROS; atualizar os gros-* exigirá instalar o pacote depois"
else
    log "gros: repositório APT do GROS pelo $(basename "$gancho_deb")"
    python3 "$gancho_chave" conferir-deb "$gancho_deb" "$REPO" \
        || { echo "gancho gros-20: a chave do repositório APT não é a fixada no distro.conf" >&2; exit 1; }
    cp "$gancho_deb" "$R/tmp/gros-archive-keyring.deb"
    dentro dpkg -i /tmp/gros-archive-keyring.deb
    rm -f "$R/tmp/gros-archive-keyring.deb"
    python3 "$gancho_chave" conferir "$R/usr/share/keyrings/gros-archive-keyring.gpg" "$REPO" \
        || { echo "gancho gros-20: a chave do repositório APT que ficou no sistema não é a fixada" >&2; exit 1; }
    if dentro grep -q '^Enabled: no' /usr/share/gros/apt/gros.sources; then
        log "AVISO gros-20: o repositório APT do GROS vai DESLIGADO (distro.conf [apt] ligado = nao). O apt desta ISO" \
            "não recebe a versão que o liga: quem instalar por ela terá de instalar o gros-archive-keyring novo à mão (ADR 0018)"
    elif [ -L "$R/etc/apt/sources.list.d/gros.sources" ]; then
        dentro apt-get update -q       # fonte ligada: o apt já tem de aceitar a assinatura aqui
    fi
fi
unset gancho_deb gancho_chave
