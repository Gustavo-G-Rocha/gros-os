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

# põe uma linha logo depois do "set -e" de um script do pacote (cria o script se não houver)
por_no_script() {
    [ -e "$1" ] || printf '#!/bin/sh\nset -e\nexit 0\n' > "$1"
    grep -q '^set -e' "$1" || { echo "$1: sem 'set -e', não sei onde pôr a linha" >&2; exit 1; }
    awk -v linha="$2" '{print} !feito && /^set -e/ {print linha; feito = 1}' "$1" > "$1.novo"
    cat "$1.novo" > "$1"; rm -f "$1.novo"; chmod 0755 "$1"
}

# foto <etapa>: o que há no pacote depois desta etapa. É daqui que o tools/origens.py tira a origem de cada arquivo
foto() {
    echo "$1" >> "$TRAB/$p.etapas"
    find "$d" -path "$d/DEBIAN" -prune -o \( -type f -o -type l \) -printf '%P\t%y\t%i\t%s\t%T@\t%l\n' > "$TRAB/$p.$(wc -l < "$TRAB/$p.etapas")"
}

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
    foto raiz

    # arquivos gerados ou compartilhados entram aqui (nunca duplicados no git)
    case "$p" in
        gros-core)
            install -D -m 0755 tools/gros/gros "$d/usr/bin/gros"
            install -D -m 0644 distro.conf "$d/etc/gros/distro.conf"
            if ls tools/gros/cli/*.py >/dev/null 2>&1; then
                install -d "$d/usr/lib/gros/cli"
                install -m 0644 tools/gros/cli/*.py "$d/usr/lib/gros/cli/"
            fi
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
    foto tools/build-deb.sh
    # gancho do próprio pacote: packages/<nome>/montar <dir-do-pacote> <raiz-do-repo> copia o que é gerado
    # (assim cada pacote novo não precisa mexer neste arquivo)
    if [ -f "$src/montar" ]; then
        bash "$src/montar" "$d" "$RAIZ"
        foto "$src/montar"
    fi
    # ...e packages/<nome>/montar.d/*.sh, em ordem de nome e com os mesmos argumentos: cada parte acrescenta o seu
    for g in "$src"/montar.d/*.sh; do
        if [ -f "$g" ]; then bash "$g" "$d" "$RAIZ"; foto "$g"; fi
    done
    # bytecode nunca vai no .deb (um __pycache__ de teste no repositório viraria arquivo do pacote e
    # brigaria com o que o Python grava na máquina); quem roda como root também não o deixa: ver os prerm
    find "$d" -depth -type d -name __pycache__ -exec rm -rf {} +
    find "$d" -type f -name '*.py[co]' -delete

    # documentação obrigatória
    doc="$d/usr/share/doc/$p"
    mkdir -p "$doc"
    printf '%s (%s) resolute; urgency=medium\n\n  * Versão %s do GROS. Histórico completo no git do gros-os.\n\n -- %s  %s\n' \
        "$p" "$VERSAO" "$VERSAO" "$MANTENEDOR" "$DATA" | gzip -9n > "$doc/changelog.gz"
    [ -e "$doc/copyright" ] || cat > "$doc/copyright" <<EOF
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

    foto tools/build-deb.sh
    python3 tools/origens.py "$d" "$p" "$src" "$TRAB/$p"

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
    # módulos Python em /usr/lib/gros: o postinst pré-compila e o prerm limpa, como o dh-python faria. A pasta é do root e
    # quem usa roda como o usuário: sem isto, cada hook do agente compilaria de novo as 3 mil linhas do classificador
    pastas="$(cd "$d" && find usr/lib/gros -type f -name '*.py' -printf '/%h\n' 2>/dev/null | sort -u | paste -sd' ' || true)"
    if [ -n "$pastas" ]; then
        por_no_script "$d/DEBIAN/postinst" \
            "if [ \"\$1\" = configure ] && [ -z \"\${DPKG_ROOT:-}\" ] && command -v py3compile >/dev/null; then py3compile -p $p $pastas || true; fi"
        por_no_script "$d/DEBIAN/prerm" \
            "if [ -z \"\${DPKG_ROOT:-}\" ] && command -v py3clean >/dev/null; then py3clean -p $p || true; fi"
    fi
    ( cd "$d" && find . -type f ! -path './DEBIAN/*' -printf '%P\0' | sort -z | xargs -0 md5sum ) > "$d/DEBIAN/md5sums"
    chmod 0644 "$d/DEBIAN/md5sums" "$d/DEBIAN/control"

    saida="dist/${p}_${VERSAO}_all.deb"
    SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(date -d "$DATA" +%s)}" dpkg-deb --root-owner-group -Zxz --build "$d" "$saida" >/dev/null
    [ "${GROS_SILENCIOSO:-0}" = 1 ] || echo "montado: $saida"
done

# rodado por "sudo make fumaca/checar": devolve os arquivos gerados ao dono do repositório
if [ "$(id -u)" = 0 ] && [ -n "${SUDO_UID:-}" ]; then
    chown -R "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" dist build theme/saida 2>/dev/null || true
fi
