# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." pelo iso/construir.sh): põe o fuso e o modelo do teclado de volta no
# Resumo do instalador em pt_BR (defeito da tradução do pacote; ver iso/traducao-calamares.py e o ADR 0008).
# Só texto de tela: se o Calamares mudar e o conserto não se aplicar, a ISO sai com a tradução do pacote.
_qm="$R/usr/share/calamares/lang/calamares_pt_BR.qm"
rm -f "$_qm"
if python3 "$REPO/iso/traducao-calamares.py" "$R/usr/bin/calamares" "$_qm"; then
    chmod 0644 "$_qm"
    log "tradução do instalador: Resumo em pt_BR consertado"
else
    log "tradução do instalador: NÃO consertada — confira se o Resumo ainda mostra 'para 1' e reveja iso/traducao-calamares.py"
fi
unset _qm
