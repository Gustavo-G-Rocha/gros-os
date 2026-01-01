# shellcheck shell=bash
# Gancho da etapa "repos" (lido com "." por iso/construir.sh): ensaio da etapa gros. ADR 0023.
# O apt simula a instalação da edição inteira com o que está em dist/: dependência sem candidato, ou pacote que o GROS não
# leva, aparece aqui em segundos, e não depois de uma hora baixando. Só o índice dos .deb entra no sistema: simular não os lê.
# Variáveis e funções do construir.sh: R, REPO, EDICAO, dentro, log. Precisa do dpkg-dev em quem monta.
ensaio=/var/local/gros-ensaio
ensaio_fonte=/etc/apt/sources.list.d/gros-ensaio.list
ensaio_limpar() { rm -rf "$R$ensaio" "$R$ensaio_fonte" "$R"/var/lib/apt/lists/_var_local_gros-ensaio*; }
ensaio_limpar; mkdir -p "$R$ensaio"
( cd "$REPO/dist" && dpkg-scanpackages -m . 2>/dev/null ) > "$R$ensaio/Packages"
[ -s "$R$ensaio/Packages" ] || { echo "ensaio: não consegui ler dist/ (rode 'make deb'; precisa do dpkg-dev)" >&2; ensaio_limpar; exit 1; }
echo "deb [trusted=yes] file:$ensaio ./" > "$R$ensaio_fonte"
ensaio_ok=1
ensaio_plano="$(dentro apt-get update -q -o Dir::Etc::sourcelist="$ensaio_fonte" -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0 2>&1 &&
    dentro apt-get -s install -o APT::Install-Suggests=false "gros-$EDICAO" gros-hw gros-hw-nvidia 2>&1)" || ensaio_ok=0
if [ $ensaio_ok = 0 ]; then
    echo "ensaio: a edição $EDICAO não instala:" >&2
    tail -n 25 <<<"$ensaio_plano" >&2
else
    # dkms: módulo sem a assinatura da Canonical não carrega com Secure Boot (ADR 0014); os outros, ver gros-desktop
    ensaio_entram="$(awk '$1 == "Inst" {print $2}' <<<"$ensaio_plano" | sort -u)"
    for p in dkms snapd modemmanager brltty gnome-keyring; do
        if grep -qx "$p" <<<"$ensaio_entram"; then
            echo "ensaio: a edição $EDICAO traria o $p, pedido por: $(dentro apt-cache rdepends --no-suggests --no-conflicts --no-breaks \
                --no-replaces --no-enhances "$p" | sed -n 's/^[ |]*//p' | sort -u | grep -xFf - <(echo "$ensaio_entram") | tr '\n' ' ')" >&2
            ensaio_ok=0
        fi
    done
fi
ensaio_limpar
[ $ensaio_ok = 1 ] || exit 1
log "ensaio: gros-$EDICAO instala $(wc -l <<<"$ensaio_entram") pacotes novos, todos com candidato"
unset ensaio ensaio_fonte ensaio_ok ensaio_plano ensaio_entram p
