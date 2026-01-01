#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
if instalado figlet; then pular "o figlet já está instalado nesta máquina"; fi
if ! no_apt figlet; then raiz apt-get -q update >/dev/null || true; fi
no_apt figlet || pular "o apt não acha o figlet (sem rede?)"
touch "$ESTADO/criei"
escrever "$R/etc/systemd/system/painel-oficina.service" <<'FIM'
[Unit]
Description=Painel da oficina

[Service]
ExecStart=/usr/bin/sleep infinity

[Install]
WantedBy=multi-user.target
FIM
raiz systemctl daemon-reload
raiz systemctl enable --quiet --now painel-oficina.service
agente() { python3 "$COMUM/agente.py" mcp "$@" >/dev/null; }
agente pacote_instalar '{"pacotes": ["figlet"], "motivo": "o dono pediu letras grandes no terminal"}'
agente servico_controlar '{"unidade": "painel-oficina.service", "acao": "disable", "agora": true, "motivo": "o painel não é usado"}'
