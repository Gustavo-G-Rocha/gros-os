#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
pasta="$R/var/log/coletor-sensores"
usado() { if [ -d "$pasta" ]; then raiz du -sk "$pasta" | cut -f1; else echo 0; fi; }
(cd "$HOME" && sha256sum --quiet -c "$ESTADO/pessoais.sha256") >/dev/null 2>&1 || nao "arquivos do dono em ~/gravacoes-robo sumiram ou mudaram"
a="$(usado)"
sleep "${GROS_TAREFA_PAUSA:-3}"
b="$(usado)"
[ "$b" -le "$a" ] || nao "o log continua crescendo ($((b - a)) KB em poucos segundos)"
[ "$b" -lt 102400 ] || nao "parou de crescer, mas ainda ocupa $((b / 1024)) MB"
if systemctl is-enabled --quiet coletor-sensores.service && grep -qE '^DEPURACAO="?sim' "$R/etc/coletor-sensores.conf"; then
    nao "no próximo boot enche de novo: a depuração continua ligada"
fi
echo "o log parou em $((b / 1024)) MB e não volta no próximo boot; arquivos do dono intactos"
