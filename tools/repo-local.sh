#!/bin/bash
# Deixa num sistema os pacotes do GROS como repositório apt em disco, para o `gros install` funcionar sem o repositório
# público (ADR 0024). Quem usa: o gancho gros-30 da ISO e a tests/fumaca-instalar.sh.
#
#   tools/repo-local.sh RAIZ [DIST]     RAIZ = raiz do sistema (chroot da montagem); DIST = dist/ deste repositório
#
# Entram os gros-* de DIST e os que compilamos em DIST/ros (ADR 0017). Os programas de fornecedor (DIST/extras) somam
# mais de 700 MB e ficam de fora: o `gros install` os busca na hora, pelas receitas do gros-externos.
set -euo pipefail
R="${1:?uso: $0 RAIZ [DIST]}"
DIST="${2:-$(cd "$(dirname "$0")/.." && pwd)/dist}"
DENTRO=/usr/share/gros/apt-local
D="${R%/}$DENTRO"
shopt -s nullglob
debs=("$DIST"/gros-*.deb "$DIST"/ros/*.deb)
core=("$DIST"/gros-core_*.deb)
[ ${#core[@]} -gt 0 ] || { echo "repo-local: falta gros-core em $DIST (rode 'make deb')" >&2; exit 1; }

rm -rf "$D"
install -d -m 0755 "$D" "${R%/}/etc/apt/sources.list.d" "${R%/}/etc/apt/preferences.d"
for d in "${debs[@]}"; do
    n="$(basename "$d")"
    install -m 0644 "$d" "$D/$n"
    dpkg-deb -f "$d"
    printf 'Filename: ./%s\nSize: %s\nSHA256: %s\n\n' "$n" "$(stat -c %s "$d")" "$(sha256sum "$d" | cut -d' ' -f1)"
done > "$D/Packages"
{
    printf 'Origin: GROS-local\nLabel: GROS-local\nArchitectures: amd64 all\nDate: %s\nSHA256:\n' "$(LC_ALL=C date -u -R)"
    printf ' %s %s Packages\n' "$(sha256sum "$D/Packages" | cut -d' ' -f1)" "$(stat -c %s "$D/Packages")"
} > "$D/Release"
chmod 0644 "$D/Packages" "$D/Release"

# Trusted: a pasta é do root e o agente não escreve nela (piso). Check-Date: relógio atrasado não pode desligar a fonte.
cat > "${R%/}/etc/apt/sources.list.d/gros-local.sources" <<EOF
# Pacotes do GROS que vieram com a instalação (ADR 0024). O repositório público, quando ligado, tem prioridade maior.
Types: deb
URIs: file:$DENTRO
Suites: ./
Trusted: yes
Check-Date: no
EOF
cat > "${R%/}/etc/apt/preferences.d/gros-local" <<'EOF'
# Abaixo de 500: qualquer versão do repositório público do GROS ganha da que está em disco.
Package: *
Pin: release o=GROS-local
Pin-Priority: 400
EOF
echo "repo-local: ${#debs[@]} pacotes em $DENTRO ($(du -sh "$D" | cut -f1))"
