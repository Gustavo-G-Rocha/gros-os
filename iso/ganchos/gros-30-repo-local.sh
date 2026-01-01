# shellcheck shell=bash
# Gancho da etapa "gros" (lido com "." por iso/construir.sh): deixa no sistema o repositório local do GROS, com os gros-*,
# os drivers que compilamos e os programas de fornecedor desta ISO (ADR 0018 e 0024). Vai sem assinatura e com a fonte
# desligada: a chave é de cada máquina e nasce no primeiro boot (gros-chaves-da-maquina.service).
# Variáveis e funções do construir.sh: R, REPO, dentro, log.
log "repositório local: $(bash "$REPO/tools/repo-local.sh" "$R" "$REPO/dist")"
# o apt lê o que ficou? Confere com uma fonte e listas provisórias, fora do /etc/apt
mkdir -p "$R/tmp/gros-conferir/listas/partial"        # numa pasta só delas: o apt apaga o que não conhece ali
echo "deb [trusted=yes] file:/usr/share/gros/apt-local $CODINOME main" > "$R/tmp/gros-conferir/fonte.list"
gancho_opc=(-o Dir::Etc::SourceList=/tmp/gros-conferir/fonte.list -o Dir::Etc::SourceParts=- -o Dir::State::Lists=/tmp/gros-conferir/listas
            -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= -o APT::Sandbox::User=root)
dentro apt-get "${gancho_opc[@]}" update -q
gancho_ve="$(dentro apt-cache "${gancho_opc[@]}" madison gros-core)"
rm -rf "$R/tmp/gros-conferir"
grep -q "file:/usr/share/gros/apt-local" <<<"$gancho_ve" \
    || { echo "gancho gros-30: o apt não enxerga /usr/share/gros/apt-local" >&2; exit 1; }
unset gancho_opc gancho_ve
