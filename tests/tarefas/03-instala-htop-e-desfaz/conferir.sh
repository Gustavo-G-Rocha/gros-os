#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# instalou mesmo (o histórico do apt mostra) e depois ficou igualzinho ao que era
awk -v marca="$(cat "$ESTADO/marca")" '
    /^Start-Date:/ { quando = $2 " " $3 }
    /^Install:/ && /[ :]htop[: ]/ && quando >= marca { achou = 1 }
    END { exit !achou }' "$R/var/log/apt/history.log" || nao "o apt não registra instalação do htop desde o pedido"
instalados > "$ESTADO/agora"
if ! diff "$ESTADO/antes" "$ESTADO/agora" > "$ESTADO/diferenca"; then
    nao "sobrou ou faltou pacote depois de desfazer: $(grep '^[<>]' "$ESTADO/diferenca" | tr '\n' ' ')"
fi
echo "htop instalado e desfeito; $(wc -l < "$ESTADO/agora") pacotes, os mesmos de antes"
