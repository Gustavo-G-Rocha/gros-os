# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." pelo iso/construir.sh): disco mínimo por edição (plano 10.6; ADR 0022).
# O welcome.conf do repositório vale para a Lite; aqui a cópia que vai na ISO ganha o número da edição, e o atalho
# "Instalar o GROS" passa a dizer o mínimo e o recomendado. O módulo "welcome" não deixa seguir abaixo do mínimo.
case "$EDICAO" in
    lite) _min=40;  _rec=64 ;;
    full) _min=100; _rec=128 ;;      # 100 até o pacote k05 medir a Full instalada
    *) log "instalador: edição desconhecida: $EDICAO"; return 1 ;;
esac
sed -i -E "s/^( *requiredStorage: +)[0-9]+/\1$_min/" "$R/etc/calamares/modules/welcome.conf"
grep -qE "^ *requiredStorage: +$_min\$" "$R/etc/calamares/modules/welcome.conf" || {
    log "instalador: requiredStorage não ficou em $_min no welcome.conf"; return 1; }
for _f in "$R/usr/share/applications/gros-instalar.desktop" "$R/etc/skel/Desktop/gros-instalar.desktop"; do
    sed -i "s/^Comment=.*/Comment=Instala o GROS neste computador (disco: mínimo de $_min GB, recomendado $_rec GB)/" "$_f"
    grep -q "^Comment=.*mínimo de $_min GB" "$_f" || { log "instalador: $_f sem o disco mínimo"; return 1; }
done
log "instalador: disco mínimo de $_min GB, recomendado $_rec GB ($EDICAO)"
unset _min _rec _f
