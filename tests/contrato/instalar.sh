# shellcheck shell=bash
# Instalação do Claude Code num chroot de teste (lido com "." por tests/integracao-claude-code.sh e
# tests/contrato-claude-code.sh). Quem chama define T (a raiz) e RAIZ (o repositório) e já copiou o chroot base.
#
# A chave do repositório oficial da Anthropic é a do pacote gros-repos, e só vale com a impressão digital da
# documentação (code.claude.com/docs/en/setup).
DIGITAL=31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE

dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }

# instalar_debs LOG pacote...: os .deb do GROS em dist/ (nomes sem versão) e pacotes do Ubuntu (com "+" na frente)
instalar_debs() {
    local log="$1" p lista=(); shift
    mkdir -p "$T/tmp/deb"
    for p in "$@"; do
        case "$p" in
            +*) lista+=("${p#+}") ;;
            *) cp "$RAIZ"/dist/"${p}"_*.deb "$T/tmp/deb/"; lista+=("/tmp/deb/$(basename "$(ls "$RAIZ"/dist/"${p}"_*.deb | head -1)")") ;;
        esac
    done
    dentro apt-get install -y -qq --reinstall --no-install-recommends "${lista[@]}" > "$log" 2>&1 \
        || { tail -20 "$log"; echo "FALHA: instalação de $*"; return 1; }
    rm -rf "$T/tmp/deb"
}

# instalar_claude LOG [versão]: sem versão, a mais nova do canal stable
instalar_claude() {
    local log="$1" versao="${2:-}" achada anel=/etc/apt/keyrings/claude-code.asc
    install -D -m 0644 "$RAIZ/packages/gros-repos/raiz/usr/share/keyrings/gros-anthropic.asc" "$T$anel"
    achada="$(dentro gpg --show-keys --with-colons "$anel" 2>/dev/null | awk -F: '/^fpr/{print $10; exit}')"
    if [ "$achada" != "$DIGITAL" ]; then
        echo "FALHA: impressão digital da chave não confere ($achada); nada foi instalado da Anthropic"
        return 1
    fi
    echo "deb [signed-by=$anel] https://downloads.claude.ai/claude-code/apt/stable stable main" \
        > "$T/etc/apt/sources.list.d/claude-code.list"
    dentro apt-get update -qq
    dentro apt-get install -y -qq --allow-downgrades "claude-code${versao:+=$versao}" > "$log" 2>&1 \
        || { tail -20 "$log"; echo "FALHA: claude-code $versao"; return 1; }
}
