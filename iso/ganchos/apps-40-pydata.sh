# shellcheck shell=bash
# Gancho da etapa "apps" (lido com "." por iso/construir.sh; vê R, EDICAO, SEM_FORNECEDOR, dentro, log). ADR 0041.
# Só na Full: monta o ambiente Python de dados em /opt/gros/pydata, com o mesmo comando que a Lite usa. As rodas
# (uns 190 MB) ficam em GROS_CACHE entre uma montagem e outra; com elas lá, não precisa de rede.
[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0
[ "$EDICAO" = full ] || return 0

pydata_cache="${GROS_CACHE:-/srv/gros-lab/cache}/pydata"
mkdir -p "$pydata_cache" "$R/var/cache/gros/pydata"
mountpoint -q "$R/var/cache/gros/pydata" || mount --bind "$pydata_cache" "$R/var/cache/gros/pydata"
pydata_ok=1
dentro gros dev pydata preparar || pydata_ok=0
umount "$R/var/cache/gros/pydata"          # antes de qualquer saída: o cache é da forja, não da ISO
rmdir "$R/var/cache/gros/pydata"
if [ $pydata_ok = 0 ]; then echo "gancho apps-40: o ambiente Python de dados não ficou pronto (mensagem acima)" >&2; exit 1; fi
log "pydata: $(du -sh "$R/opt/gros/" | cut -f1) em /opt/gros"
unset pydata_cache pydata_ok
