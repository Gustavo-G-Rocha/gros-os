# shellcheck shell=bash
# Gancho da etapa "apps" (lido com "." por iso/construir.sh): os Flatpaks entraram mesmo? ADR 0023.
# O flatpak sai com 0 quando um gatilho falha (tipos de arquivo, ícones): o programa estaria lá, mas nenhum arquivo abriria
# com ele. Aqui se confere o resultado: cada programa da lista instalado, e cada cache mais novo do que o que ele resume.
# Variáveis e funções do construir.sh: R, SEM_FORNECEDOR, dentro, log. Na Lite não há lista, e passa direto.
[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0
flat_ids="$( { cat "$R"/usr/share/gros/flatpak/*.list 2>/dev/null || true; } | sort -u)"
[ -n "$flat_ids" ] || return 0
flat_faltam="$(comm -23 <(echo "$flat_ids") <(dentro flatpak list --system --app --columns=application | sort -u))"
[ -z "$flat_faltam" ] || { echo "apps: Flatpak pedido e não instalado: ${flat_faltam//$'\n'/ }" >&2; exit 1; }
flat_exp="$R/var/lib/flatpak/exports/share"
for flat_par in "applications *.desktop applications/mimeinfo.cache update-desktop-database" \
                "mime/packages *.xml mime/mime.cache update-mime-database" \
                "icons/hicolor * icons/hicolor/icon-theme.cache gtk-update-icon-cache"; do
    set -f; read -r flat_pasta flat_nome flat_cache flat_prog <<<"$flat_par"; set +f
    # o Flatpak pula o gatilho de programa que o sistema não tem: só o do ícone é opcional (o Plasma não usa esse cache)
    [ "$flat_prog" != gtk-update-icon-cache ] || [ -x "$R/usr/bin/$flat_prog" ] || continue
    [ -n "$(find "$flat_exp/$flat_pasta" -name "$flat_nome" ! -type d ! -name '*.cache' -print -quit 2>/dev/null)" ] || continue
    if [ ! -s "$flat_exp/$flat_cache" ] ||
       [ -n "$(find "$flat_exp/$flat_pasta" -name "$flat_nome" ! -type d ! -name '*.cache' -newer "$flat_exp/$flat_cache" -print -quit)" ]; then
        echo "apps: o gatilho do Flatpak que faz o $flat_cache não rodou ($flat_prog)" >&2; exit 1
    fi
done
log "apps: $(wc -l <<<"$flat_ids") Flatpaks instalados, com tipos de arquivo e ícones registrados ($(du -sh "$R/var/lib/flatpak" | cut -f1))"
unset flat_ids flat_faltam flat_exp flat_par flat_pasta flat_nome flat_cache flat_prog
