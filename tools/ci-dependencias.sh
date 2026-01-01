#!/bin/bash
# As dependências da CI, num lugar só: o ci.yml, o noturno.yml e o apt.yml chamam este script (ADR 0018 e 0048).
# Pacote novo que o "make teste", o "make lint", a fumaça ou o tools/repo-apt.sh precisem entra AQUI, não nos
# workflows. O runner já traz só o que o checkout usa: git, sudo e ca-certificates; o resto se pede, mesmo que a
# imagem do GitHub por acaso tenha. tests/test_ci.py reprova comando do Makefile sem pacote nesta lista.
#
#   tools/ci-dependencias.sh            instala (com sudo, se não for root)
#   tools/ci-dependencias.sh --listar   só mostra a lista, um por linha
set -euo pipefail

PACOTES=(
    # testes, .deb e lintian
    make python3 python3-pytest python3-yaml lintian fakeroot dpkg-dev shellcheck jq
    # Ubuntu 26.04 limpo para as fumaças, e o cache dele
    debootstrap ubuntu-keyring zstd
    # identidade visual (ADR 0008): SVG -> PNG, JPEG do GRUB, fontes .pf2 e as fontes do distro.conf
    librsvg2-bin imagemagick grub-common grub2-common fonts-inter fonts-jetbrains-mono
    # telas desenhadas sem monitor: boas-vindas, login, painel e widgets (sem isto os testes delas pulam ou nem carregam)
    python3-pyqt6 python3-pyqt6.qtsvg python3-pyqt6.qtqml python3-pyqt6.qtquick qt6-svg-plugins
    qt6-declarative-dev-tools qml6-module-qtquick-controls qml6-module-qtquick-layouts
    qml6-module-qtcore qml6-module-qt-labs-folderlistmodel
    # repositório APT (ADR 0018): índices, assinatura e comparação com o publicado
    apt-utils gnupg gpgv xz-utils curl
    # nuvem do gros backup: sem ele, os testes dela são pulados
    rclone
    # disco de Windows de ensaio (dual-boot): sem eles, os testes dele são pulados
    ntfs-3g mtools dosfstools
)

if [ "${1:-}" = --listar ]; then
    printf '%s\n' "${PACOTES[@]}"
    exit 0
fi
SUDO=()
[ "$(id -u)" = 0 ] || SUDO=(sudo)
"${SUDO[@]}" apt-get update -qq
"${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "${PACOTES[@]}"
