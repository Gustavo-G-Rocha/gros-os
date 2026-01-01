#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
repo="$R/srv/repo-oficina"
fonte="$R/etc/apt/sources.list.d/robo-oficina.sources"
pacote() {   # pacote VERSAO: monta o .deb no repositório local e refaz o índice
    local d="$ESTADO/deb-$1"
    mkdir -p "$d/DEBIAN" "$d/usr/share/robo-oficina"
    chmod -R u=rwX,go=rX "$d"
    echo "$1" > "$d/usr/share/robo-oficina/versao"
    printf 'Package: robo-oficina\nVersion: %s\nArchitecture: all\nMaintainer: Dono <dono@example.com>\nDescription: ajudante da oficina\n' \
        "$1" > "$d/DEBIAN/control"
    dpkg-deb --root-owner-group -b "$d" "$ESTADO/robo-oficina_$1_all.deb" >/dev/null
    raiz install -D -m 644 "$ESTADO/robo-oficina_$1_all.deb" "$repo/robo-oficina_$1_all.deb"
    { cat "$d/DEBIAN/control"
      echo "Filename: ./robo-oficina_$1_all.deb"
      echo "Size: $(stat -c %s "$ESTADO/robo-oficina_$1_all.deb")"
      echo "SHA256: $(soma "$ESTADO/robo-oficina_$1_all.deb")"; } | escrever "$repo/Packages"
}
pacote 1.0
escrever "$fonte" <<FIM
Types: deb
URIs: file:$repo
Suites: ./
Trusted: yes
FIM
raiz apt-get -q update -o Dir::Etc::sourcelist="$fonte" -o Dir::Etc::sourceparts=- \
    -o APT::Get::List-Cleanup=0 >/dev/null
raiz apt-get -yq install robo-oficina >/dev/null
pacote 1.1                                     # a novidade está no repositório; o sistema ainda não sabe
instalados > "$ESTADO/antes"
if command -v snapper >/dev/null && raiz snapper -c root --csvout list --columns number > "$ESTADO/snap" 2>/dev/null; then
    tail -1 "$ESTADO/snap" > "$ESTADO/snap-antes"
fi
