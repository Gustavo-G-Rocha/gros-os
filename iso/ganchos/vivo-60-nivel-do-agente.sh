# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." por iso/construir.sh): a sessão ao vivo nunca nasce no nível 3. A senha dela é
# pública e o sudo não pede nada; o nível 3 só entra no disco, no último passo do instalador (nivel-de-fabrica).
log "agente: a sessão ao vivo fica no nível 1, e o instalador liga o 3 no disco"
# sem agent.level, ou com um que esta mesma receita pôs, o programa vê o casper na imagem, fica no 1 e deixa a marca
dentro /usr/lib/gros/agent/nivel-de-fabrica || { echo "gancho vivo-60: o nivel-de-fabrica falhou" >&2; return 1; }
if [ "$(cat "$R/etc/gros/agent.level")" != 1 ] || [ ! -e "$R/var/lib/gros/agent/nivel-pela-imagem" ]; then
    echo "gancho vivo-60: a imagem sairia com o agente no nível $(cat "$R/etc/gros/agent.level") ou sem a marca do instalador" >&2
    return 1
fi
if [ -e "$R/etc/sudoers.d/gros-agent" ] || grep -qs bypassPermissions "$R/etc/claude-code/managed-settings.d/20-gros-nivel.json"; then
    echo "gancho vivo-60: sobrou autonomia de nível 2 ou 3 na imagem ao vivo" >&2
    return 1
fi
