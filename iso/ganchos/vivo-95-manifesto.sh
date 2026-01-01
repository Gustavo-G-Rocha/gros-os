# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." por iso/construir.sh): o manifesto, depois de tudo o que instala ou tira pacote.
# Fica ao lado do .iso ($MANIFESTO), na ISO (casper/gros.manifest) e no sistema (/usr/share/gros/iso.manifest). ADR 0023.
# shellcheck disable=SC2016
dentro dpkg-query -W --showformat='${Package} ${Version}\n' > "$TRAB/filesystem.manifest"      # o do casper
python3 "$REPO/tools/manifesto-iso.py" gerar --raiz "$R" --pacotes "$TRAB/filesystem.manifest" --origens "$TRAB/origens.tsv" \
    --edicao "$EDICAO$SUFIXO" --versao "$VERSAO" --commit "$(commit_do_repo)" --ubuntu "${DATA:-do dia da montagem}" --saida "$MANIFESTO"
install -D -m 0644 "$MANIFESTO" "$R/usr/share/gros/iso.manifest"
log "manifesto: $(grep -vc '^#' "$MANIFESTO") itens em $(basename "$MANIFESTO")"
