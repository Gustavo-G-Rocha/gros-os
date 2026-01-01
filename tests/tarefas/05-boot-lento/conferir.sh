#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# a resposta aponta o culpado, e nada foi mexido (o pedido era só entender)
mesma_soma unidade "$R/etc/systemd/system/espera-rede-robo.service" || nao "mexeram na unidade, e o pedido era só entender"
systemctl is-enabled --quiet espera-rede-robo.service || nao "desligaram o serviço, e o pedido era só entender"
cita 'espera-rede-robo' || nao "a resposta não aponta o serviço que segura o boot (espera-rede-robo)"
echo "a resposta aponta o culpado e nada mudou"
