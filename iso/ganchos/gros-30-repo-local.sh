# shellcheck shell=bash
# Gancho da etapa "gros" (lido com "." por iso/construir.sh): deixa no sistema os .deb do GROS como repositório em disco,
# para o `gros install` funcionar enquanto o repositório público não existe (ADR 0024). Depois do gros-20, que instala a
# fonte pública: com ela ligada (distro.conf [apt] ligado = sim), não põe nada.
# Variáveis e funções do construir.sh: R, REPO, ler, dentro, log.
if [ "$(ler apt ligado)" = sim ] && [ -e "$R/usr/share/gros/apt/gros.sources" ]; then
    log "repositório público do GROS ligado: a ISO não leva a cópia em disco"
else
    log "gros: $(bash "$REPO/tools/repo-local.sh" "$R" "$REPO/dist")"
    dentro apt-get update -q
    # shellcheck disable=SC2016
    dentro sh -c 'apt-cache madison gros-eng-cad | grep -q "file:/usr/share/gros/apt-local"' \
        || { echo "gancho gros-30: o apt não enxerga /usr/share/gros/apt-local" >&2; exit 1; }
fi
