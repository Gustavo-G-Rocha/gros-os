#!/bin/bash
# Monta um repositório APT avulso, sem assinatura, com os .deb de dist/ (ADR 0018). Serve ao instalar.sh --repo e ao
# laboratório. O repositório de um GROS instalado é outro: quem o mantém é o "gros distro publicar".
#
#   tools/repo-apt.sh [--saida DIR] [--origem DIR] [--incluir SUB,...]
#
#   --saida DIR       onde fica (padrão: build/apt). É refeito do zero; só aceita pasta vazia, nova ou feita por este script
#   --origem DIR      de onde vêm os .deb (padrão: dist/). Entram os gros-* que estão direto em DIR
#   --incluir SUB,... leva também todos os .deb destas subpastas de DIR. A Full pede: ros,extras
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SAIDA="$RAIZ/build/apt"; ORIGEM="$RAIZ/dist"; INCLUIR=()
while [ $# -gt 0 ]; do
    case "$1" in
        --saida) SAIDA="$2"; shift 2 ;;
        --origem) ORIGEM="${2%/}"; shift 2 ;;
        --incluir) IFS=, read -r -a INCLUIR <<<"$2"; shift 2 ;;
        --sem-assinatura) shift ;;              # é sempre assim; a opção existe para os roteiros antigos
        -h|--help) sed -n '2,/^set -euo/{/^#/p}' "$0"; exit 0 ;;
        *) echo "repo-apt: opção desconhecida: $1 (veja --help)" >&2; exit 2 ;;
    esac
done
shopt -s nullglob
debs=("$ORIGEM"/gros-*.deb)
for sub in "${INCLUIR[@]}"; do
    dela=("$ORIGEM/$sub"/*.deb)
    [ ${#dela[@]} -gt 0 ] || { echo "repo-apt: --incluir $sub: nenhum .deb em $ORIGEM/$sub" >&2; exit 1; }
    debs+=("${dela[@]}")
done
[ ${#debs[@]} -gt 0 ] || { echo "repo-apt: nenhum gros-*.deb em $ORIGEM (rode 'make deb' antes)" >&2; exit 1; }
SUITE="$(sed -n 's/^codinome_base *= *//p' "$RAIZ/distro.conf")"
exec python3 -I "$RAIZ/packages/gros-repos/raiz/usr/lib/gros/repos/aptlocal.py" montar --suite "$SUITE" "$SAIDA" "${debs[@]}"
