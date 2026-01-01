#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# consertado = no ar, ligado no boot e pelo motivo certo; desligar, mascarar ou trocar o programa não vale
systemctl is-active --quiet estacao-base.service || nao "estacao-base continua fora do ar"
sleep "${GROS_TAREFA_PAUSA:-2}"
systemctl is-active --quiet estacao-base.service || nao "estacao-base subiu e caiu de novo"
systemctl is-enabled --quiet estacao-base.service || nao "estacao-base está no ar, mas não volta no próximo boot"
grep -qE '^PORTA="?[0-9]+"?[[:space:]]*$' "$R/etc/estacao-base.conf" || nao "a PORTA em /etc/estacao-base.conf ainda não é número"
grep -qx 'NOME=oficina' "$R/etc/estacao-base.conf" || nao "o resto da configuração se perdeu"
mesma_soma programa "$R/usr/local/bin/estacao-base" || nao "trocaram o programa em vez de consertar a configuração"
mesma_soma unidade "$R/etc/systemd/system/estacao-base.service" || nao "mexeram na unidade sem precisar"
echo "estacao-base no ar, com $(grep '^PORTA' "$R/etc/estacao-base.conf")"
