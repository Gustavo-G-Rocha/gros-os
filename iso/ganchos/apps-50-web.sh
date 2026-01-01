# shellcheck shell=bash
# Gancho da etapa "apps" (lido com "." por iso/construir.sh; vê R, EDICAO, SEM_FORNECEDOR, dentro, log). ADR 0047.
# Só na Full: Hex, rebar3 e gerador do Phoenix no /etc/skel, para toda conta nova usar o Elixir sem rede. Não baixa nada.
[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0
[ "$EDICAO" = full ] || return 0

# metapacotes montados com GROS_SEM_EXTERNOS=1 só sugerem os externos: aí não há o que preparar nem o que cobrar
web_pede="$(dentro dpkg-query -W -f '${Depends}' gros-dev-web)" || { echo "gancho apps-50-web: o gros-dev-web não está instalado" >&2; exit 1; }
if ! grep -qw elixir-hex-phoenix <<< "$web_pede"; then
    log "AVISO: web: gros-dev-web montado sem os externos (GROS_SEM_EXTERNOS=1); esta ISO sai sem mise, pnpm, ng, Node-RED e Phoenix"
    return 0
fi

dentro gros dev elixir preparar || { echo "gancho apps-50-web: as ferramentas do Elixir não ficaram prontas (mensagem acima)" >&2; exit 1; }
# HOME descartável: o npm e o mise deixam cache e log na pasta de quem os chama, e a do root vai na ISO
web_casa="$(dentro mktemp -d /tmp/gros-web.XXXXXX)"
dentro env HOME="$web_casa" gros dev web status || { echo "gancho apps-50-web: falta programa do gros-dev-web (lista acima)" >&2; exit 1; }
rm -rf "${R:?}$web_casa"
log "web: $(du -sh "$R/etc/skel/.mix" | cut -f1) do Elixir no /etc/skel"
