#!/bin/bash
# Monta os .deb do GROS em dist/ (ADR 0002). Uso: tools/build-deb.sh [pacote...]
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$RAIZ"

ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read("distro.conf", encoding="utf-8"); print(c[sys.argv[1]][sys.argv[2]])' "$1" "$2"; }
VERSAO="$(ler distro versao)"
MANTENEDOR="$(ler distro mantenedor)"
DATA="$(date -R -d "@${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || date +%s)}")"

python3 theme/gerar.py >/dev/null            # falha aqui = contraste abaixo do mínimo
python3 tools/gerar-metapacotes.py >/dev/null

# pacotes "de verdade" (packages/<nome>/) + metapacotes gerados (build/meta/<nome>/)
declare -A ONDE
for d in packages/*/ build/meta/*/; do
    [ -f "$d/control" ] && ONDE["$(basename "$d")"]="${d%/}"
done
PACOTES=("$@")
[ ${#PACOTES[@]} -eq 0 ] && PACOTES=($(printf '%s\n' "${!ONDE[@]}" | sort))

mkdir -p dist
[ $# -eq 0 ] && rm -f dist/*.deb
TRAB="$(mktemp -d)"
trap 'rm -rf "$TRAB"' EXIT

for p in "${PACOTES[@]}"; do
    src="${ONDE[$p]:-}"
    [ -n "$src" ] && [ -f "$src/control" ] || { echo "pacote desconhecido: $p" >&2; exit 1; }
    d="$TRAB/$p"
    mkdir -p "$d/DEBIAN"
    [ -d "$src/raiz" ] && cp -a "$src/raiz/." "$d/"

    # arquivos gerados ou compartilhados entram aqui (nunca duplicados no git)
    case "$p" in
        gros-core)
            install -D -m 0755 tools/gros/gros "$d/usr/bin/gros"
            install -D -m 0644 distro.conf "$d/etc/gros/distro.conf"
            ;;
        gros-theme)
            install -d "$d/usr/share/color-schemes" "$d/usr/share/konsole"
            install -m 0644 theme/saida/color-schemes/*.colors "$d/usr/share/color-schemes/"
            install -m 0644 theme/saida/konsole/*.colorscheme theme/saida/konsole/*.profile "$d/usr/share/konsole/"
            install -D -m 0644 theme/saida/xdg/kdeglobals "$d/etc/xdg/kdeglobals"
            ;;
        gros-agent)
            install -D -m 0755 agent/hooks/portao-de-risco "$d/usr/lib/gros/agent/hooks/portao-de-risco"
            install -D -m 0644 agent/classificar.py "$d/usr/lib/gros/agent/classificar.py"
            install -D -m 0644 agent/ficha.py "$d/usr/lib/gros/agent/ficha.py"
            install -D -m 0755 agent/definir-nivel "$d/usr/lib/gros/agent/definir-nivel"
            ;;
    esac

    # documentação obrigatória
    doc="$d/usr/share/doc/$p"
    mkdir -p "$doc"
    printf '%s (%s) resolute; urgency=medium\n\n  * Versão %s do GROS. Histórico completo no git do gros-os.\n\n -- %s  %s\n' \
        "$p" "$VERSAO" "$VERSAO" "$MANTENEDOR" "$DATA" | gzip -9n > "$doc/changelog.gz"
    cat > "$doc/copyright" <<EOF
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: gros-os
Source: repositório gros-os (ainda sem endereço público)

Files: *
Copyright: 2026 Gustavo Rocha
License: GPL-3+
 Este programa é software livre: você pode redistribuí-lo e/ou modificá-lo sob os
 termos da GNU General Public License, versão 3 ou posterior.
 .
 Em sistemas Debian, o texto completo está em /usr/share/common-licenses/GPL-3.
EOF

    # permissões normalizadas
    find "$d" -type d -exec chmod 0755 {} +
    find "$d" -type f ! -perm -u+x -exec chmod 0644 {} +
    find "$d" -type f -perm -u+x -exec chmod 0755 {} +

    # control
    {
        sed -e "s/\${versao}/$VERSAO/g" "$src/control" | awk -v v="$VERSAO" -v m="$MANTENEDOR" \
            'NR==1{print; print "Version: " v; print "Maintainer: " m; next} {print}'
    } > "$d/DEBIAN/control"
    # no pacote binário, Depends/Recommends/Suggests/Conflicts ficam numa linha só
    python3 - "$d/DEBIAN/control" <<'PY'
import re, sys
t = open(sys.argv[1], encoding="utf-8").read()
def uma_linha(m):
    return m.group(1) + ": " + " ".join(m.group(2).split()) + "\n"
t = re.sub(r"^((?:Pre-)?Depends|Recommends|Suggests|Conflicts|Breaks|Replaces|Provides):((?:.*\n)(?:[ \t].*\n)*)", uma_linha, t, flags=re.M)
open(sys.argv[1], "w", encoding="utf-8").write(t)
PY
    tam=$(du -sk --exclude=DEBIAN "$d" | cut -f1)
    sed -i "/^Architecture:/a Installed-Size: $tam" "$d/DEBIAN/control"

    # conffiles = tudo em /etc
    ( cd "$d" && find etc -type f 2>/dev/null | sed 's|^|/|' | sort ) > "$d/DEBIAN/conffiles" || true
    [ -s "$d/DEBIAN/conffiles" ] || rm -f "$d/DEBIAN/conffiles"

    for s in preinst postinst prerm postrm; do
        [ -f "$src/$s" ] && install -m 0755 "$src/$s" "$d/DEBIAN/$s"
    done
    ( cd "$d" && find . -type f ! -path './DEBIAN/*' -printf '%P\0' | sort -z | xargs -0 md5sum ) > "$d/DEBIAN/md5sums"
    chmod 0644 "$d/DEBIAN/md5sums" "$d/DEBIAN/control"

    saida="dist/${p}_${VERSAO}_all.deb"
    SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(date -d "$DATA" +%s)}" dpkg-deb --root-owner-group -Zxz --build "$d" "$saida" >/dev/null
    [ "${GROS_SILENCIOSO:-0}" = 1 ] || echo "montado: $saida"
done
