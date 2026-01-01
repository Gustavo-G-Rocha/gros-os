# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." por iso/construir.sh): nada na ISO pode ser segredo, nem igual em toda máquina que
# instalar por ela (plano 5.12, ADR 0023). Primeiro sai o que os pacotes geraram ao instalar (a gros-chaves-da-maquina.service
# refaz no primeiro boot); depois a procura, que para a montagem se achar chave, token, login ou conexão salva.
# Variáveis e funções do construir.sh: R, REPO, dentro, log.
dentro /usr/lib/gros/chaves-da-maquina apagar
if ! seg_achados="$(python3 "$REPO/tools/sem-segredos.py" "$R")"; then
    echo "sem-segredos: isto não pode ir numa ISO:" >&2
    echo "$seg_achados" >&2
    exit 1
fi
log "sem segredos: $seg_achados"
unset seg_achados
