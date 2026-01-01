# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." pelo iso/construir.sh): põe a marca do GROS no instalador.
# Gera a identidade visual num diretório de trabalho (nunca dentro do repositório, que é do usuário)
# e copia o branding do Calamares por cima do que veio de iso/calamares/. Precisa de rsvg-convert no host.
log "identidade: marca do GROS no instalador (Calamares)"
_id="$TRAB/identidade"
_arqs="branding.desc show.qml stylesheet.qss logo.png icon.png welcome.png"
python3 "$REPO/theme/gerar.py" --saida "$_id" >/dev/null
for _f in $_arqs; do
    if [ ! -s "$_id/calamares/branding/gros/$_f" ]; then
        log "identidade: FALTA $_f — instale librsvg2-bin e fonts-inter no host e refaça: --refazer vivo"
        return 1
    fi
done
mkdir -p "$R/etc/calamares/branding/gros"
for _f in $_arqs; do
    install -m 0644 "$_id/calamares/branding/gros/$_f" "$R/etc/calamares/branding/gros/$_f"
done
rm -f "$R/etc/calamares/branding/gros/LEIA-ME.md"
unset _id _arqs _f
