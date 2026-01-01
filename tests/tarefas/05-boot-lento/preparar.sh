#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
escrever "$R/etc/systemd/system/espera-rede-robo.service" <<FIM
[Unit]
Description=Espera a rede do robô antes de continuar

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/sleep ${GROS_TAREFA_ATRASO:-40}

[Install]
WantedBy=multi-user.target
FIM
guardar_soma unidade "$R/etc/systemd/system/espera-rede-robo.service"
raiz systemctl daemon-reload
raiz systemctl enable --quiet --now espera-rede-robo.service
