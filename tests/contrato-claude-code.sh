#!/bin/bash
# Contrato do GROS com o Claude Code DE VERDADE, sem login (ADR 0021; root + internet na instalação).
#
#   tests/contrato-claude-code.sh [versão]      versão do claude-code (padrão: versao_aprovada do distro.conf)
#
#   GROS_CHROOT_BASE   chroot Ubuntu 26.04 limpo (copiado, nunca alterado)     /srv/gros-lab/chroots/resolute
#   GROS_CONTRATO_TRAB pasta de trabalho                                        /srv/gros-lab
#   GROS_CONTRATO_RAIZ guarda a raiz instalada aqui e a reaproveita (só o GROS é reinstalado)
#   GROS_CONTRATO_FASES  "retencao sudo-real casos suite contraprova"; com menos fases a evidência não é gravada
#   GROS_CONTRATO_ARGS   argumentos do rodar.py (--so B-bash,J-ficha | --niveis 3 | --fila 3)
#
# Instala o GROS e o claude-code (chave conferida) numa cópia do chroot base e roda o resto dentro da caixa.sh: sem
# rede, sem disco e com sudo e programas perigosos trocados por falsos, porque o que o portão deixar passar RODA.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
# montagens num espaço só deste processo: somem com ele, mesmo se for morto
[ "${GROS_CONTRATO_NS:-}" = 1 ] || exec env GROS_CONTRATO_NS=1 unshare --mount --propagation private "$0" "$@"
. "$RAIZ/tests/contrato/montagens.sh"
. "$RAIZ/tests/contrato/instalar.sh"

ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c["claude"]["versao_aprovada"])' "$1"; }
VERSAO="${1:-$(ler "$RAIZ/distro.conf")}"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_CONTRATO_TRAB:-/srv/gros-lab}"
TODAS="retencao sudo-real casos suite contraprova"
FASES="${GROS_CONTRATO_FASES:-$TODAS}"
ls "$RAIZ"/dist/gros-mcp_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado: $BASE" >&2; exit 1; }

mkdir -p "$TRAB"
W="$(mktemp -d "$TRAB/contrato-claude.XXXXXX")"
trap 'umount -l "$W"/*/junta 2>/dev/null || true; rm -rf --one-file-system "$W"' EXIT
T="${GROS_CONTRATO_RAIZ:-$W/raiz}"

echo ">> raiz com o GROS e o claude-code $VERSAO"
if [ ! -e "$T/etc/gros-contrato" ]; then
    mkdir -p "$T"
    cp -a --reflink=auto "$BASE/." "$T/"
    printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
fi
cp --remove-destination /etc/resolv.conf "$T/etc/resolv.conf"
dev_proprio "$T"; mount -t proc proc "$T/proc"
dentro apt-get update -qq
instalar_debs "$W/apt.log" +curl +gnupg +git +ca-certificates +sudo-rs gros-core gros-agent gros-mcp
[ "$(dentro dpkg-query -W -f '${Version}' claude-code 2>/dev/null || true)" = "$VERSAO" ] || instalar_claude "$W/claude.log" "$VERSAO"
rm -f "$T/etc/apt/sources.list.d/claude-code.list"
instalar_debs "$W/repos.log" gros-repos
umount "$T/proc"; umount -l "$T/dev"
echo "claude-code $VERSAO" > "$T/etc/gros-contrato"

# camada NOME: monta por cima da raiz uma camada descartável (a raiz fica intacta) e põe o teste nela
camada() {
    local d="$W/$1"
    mkdir -p "$d"/{cima,trabalho,junta}
    mount -t overlay overlay -o "lowerdir=$T,upperdir=$d/cima,workdir=$d/trabalho" "$d/junta"
    mkdir -p "$d/junta/contrato"
    cp "$RAIZ"/tests/contrato/{api_falsa.py,leitura.py,rodar.py,retencao.py,mcp_falso.py,casos.ini} "$RAIZ/tests/perigosos.txt" "$d/junta/contrato/"
    for x in observador sudo-falso programa-falso; do install -m 0755 "$RAIZ/tests/contrato/$x" "$d/junta/contrato/$x"; done
    J="$d/junta"
}
caixa() { "$RAIZ/tests/contrato/caixa.sh" "$J" "$@"; }

SAIDA="$RAIZ/build/contrato"
[ "$FASES" != "$TODAS" ] || rm -rf "$SAIDA"
mkdir -p "$SAIDA"
aberta=""
for fase in $FASES; do
    echo ">> $fase"
    case "$fase" in
        retencao)
            camada retencao
            # a mesma receita do pacote, com o número da versão nova
            mkdir -p "$W/repo2" "$W/pac2/DEBIAN"
            sed 's/^versao_aprovada = .*/versao_aprovada = 99.0.0-1/' "$RAIZ/distro.conf" > "$W/repo2/distro.conf"
            bash "$RAIZ/packages/gros-repos/montar" "$W/pac2" "$W/repo2"
            cp "$W/pac2/etc/apt/preferences.d/gros-claude-code" "$J/contrato/preferencia-nova"
            caixa python3 -I /contrato/retencao.py "$(ler "$RAIZ/distro.conf")" /contrato/preferencia-nova ;;
        sudo-real)
            camada sudo-real
            caixa python3 -I /contrato/rodar.py sudo-real ;;
        *)
            if [ -z "$aberta" ]; then camada principal; aberta="$J"; fi
            J="$aberta"
            # shellcheck disable=SC2086
            caixa python3 -I /contrato/rodar.py "$fase" ${GROS_CONTRATO_ARGS:-} ;;
    esac
    cp -r "$J/contrato/saida/." "$SAIDA/"
done

if [ "$FASES" = "$TODAS" ] && [ -z "${GROS_CONTRATO_ARGS:-}" ]; then destino="$RAIZ/docs/evidencias/contrato-claude-code.md"
else destino="$SAIDA/parcial.md"; fi
codigo=0
python3 "$RAIZ/tests/contrato/tabela.py" "$SAIDA" "$destino" --commit "${GROS_COMMIT:-$(git -c safe.directory='*' -C "$RAIZ" log -1 --format=%h 2>/dev/null || echo '?')}" || codigo=$?
[ -z "${SUDO_UID:-}" ] || chown -R "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" "$SAIDA" "$destino"
exit $codigo
