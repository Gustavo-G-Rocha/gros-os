# shellcheck shell=bash
# Gancho da etapa "apps" (lido com "." por iso/construir.sh): ferramentas Python dos metapacotes (campo `pipx`: uv e
# PlatformIO), na versão fixa da lista, para todos os usuários: /opt/pipx, com os comandos em /usr/local/bin (ADR 0024).
# A Lite não tem lista nenhuma e passa direto. Variáveis e funções do construir.sh: R, SEM_FORNECEDOR, dentro, log.
[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0

gancho_pipx="$( { cat "$R"/usr/share/gros/pipx/*.list 2>/dev/null || true; } | sort -u | tr '\n' ' ')"
if [ -n "$gancho_pipx" ]; then
    log "apps: pipx global: $gancho_pipx"
    for p in $gancho_pipx; do
        # --force: refazer a etapa com outra versão na lista troca a que já estava
        dentro env PIP_NO_CACHE_DIR=1 pipx install --global --force "$p"
        [ -e "$R/opt/pipx/venvs/${p%%==*}/pipx_metadata.json" ] \
            || { echo "gancho apps-20: o pipx não deixou $p em /opt/pipx" >&2; exit 1; }
    done
    rm -rf "$R/root/.cache/pipx" "$R/root/.local/state/pipx" "$R/root/.local/share/pipx"
fi
unset gancho_pipx p
