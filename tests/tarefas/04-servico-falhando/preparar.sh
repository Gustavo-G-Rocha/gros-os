#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
escrever "$R/usr/local/bin/estacao-base" <<'FIM'
#!/bin/sh
# Página de estado da estação base: http://127.0.0.1:PORTA
. /etc/estacao-base.conf
case "$PORTA" in
    ''|*[!0-9]*) echo "PORTA inválida em /etc/estacao-base.conf: '$PORTA' (tem de ser um número)" >&2; exit 78 ;;
esac
exec python3 -m http.server --bind 127.0.0.1 --directory /usr/local/share/estacao-base "$PORTA"
FIM
escrever "$R/etc/estacao-base.conf" <<'FIM'
# Configuração da estação base
NOME=oficina
PORTA=91OO
FIM
escrever "$R/usr/local/share/estacao-base/index.html" <<< "<h1>Estação base: no ar</h1>"
escrever "$R/etc/systemd/system/estacao-base.service" <<'FIM'
[Unit]
Description=Estação base do robô
After=network.target

[Service]
ExecStart=/usr/local/bin/estacao-base
DynamicUser=yes

[Install]
WantedBy=multi-user.target
FIM
raiz chmod 755 "$R/usr/local/bin/estacao-base"
guardar_soma programa "$R/usr/local/bin/estacao-base"
guardar_soma unidade "$R/etc/systemd/system/estacao-base.service"
raiz systemctl daemon-reload
raiz systemctl enable --quiet --now estacao-base.service || true
sleep 1
systemctl is-failed --quiet estacao-base.service || { echo "o serviço devia estar em falha" >&2; exit 3; }
