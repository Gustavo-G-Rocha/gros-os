# shellcheck shell=bash
# Gancho da etapa "gros" (lido com "." por iso/construir.sh): a edição entrou inteira?
#
# O agente (campo `metas_opcionais`) e os programas de fornecedor (campo `externo`) são Recommends dos metapacotes, para
# poderem sair ou faltar no sistema instalado (ADR 0024). O apt pula calado um Recommends que não consegue instalar;
# aqui, na montagem, isso é erro. Olha o que cada metapacote MONTADO recomenda: com GROS_SEM_EXTERNOS=1 nada é exigido.
# Variáveis e funções do construir.sh: R, REPO, EDICAO, dentro, log.
gancho_metas="$(sed -n 's/^\[\(gros-[a-z0-9-]*\)\]$/\1/p' "$REPO/packages/metapacotes.ini" | tr '\n' ' ')"
# shellcheck disable=SC2016,SC2086
gancho_faltam="$(dentro sh -c '
    para() { dpkg-query -W -f="\${db:Status-Status} \${Recommends}\n" "$@" 2>/dev/null | sed -n "s/^installed //p"; }
    para "$@" | tr "," "\n" | sed "s/(.*//; s/|.*//; s/ //g; /^$/d" | sort -u | while read -r p; do
        [ "$(dpkg-query -W -f="\${db:Status-Status}" "$p" 2>/dev/null)" = installed ] || echo "$p"
    done' sh $gancho_metas)"
if [ -n "$gancho_faltam" ]; then
    echo "gancho gros-10: a edição $EDICAO saiu sem: ${gancho_faltam//$'\n'/ }" >&2
    echo "  o apt pulou estes recomendados; para ver o motivo: chroot $R apt-get -s install ${gancho_faltam//$'\n'/ }" >&2
    exit 1
fi
log "edição $EDICAO completa: tudo o que os metapacotes recomendam está instalado"
unset gancho_metas gancho_faltam
