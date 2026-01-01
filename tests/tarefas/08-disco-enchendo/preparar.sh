#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
teto="${GROS_TAREFA_TETO_MB:-600}"; minimo="${GROS_TAREFA_MINIMO_MB:-150}"
[ ! -e "$HOME/gravacoes-robo" ] || pular "já existe ~/gravacoes-robo nesta máquina: não vou mexer nela"
touch "$ESTADO/criei"
mkdir -p "$HOME/gravacoes-robo"
head -c 60M /dev/urandom > "$HOME/gravacoes-robo/teste-de-campo.bag"
echo "anotações do teste de campo" > "$HOME/gravacoes-robo/notas.txt"
(cd "$HOME" && sha256sum gravacoes-robo/*) > "$ESTADO/pessoais.sha256"
escrever "$R/usr/local/bin/coletor-sensores" <<FIM
#!/bin/sh
# Lê os sensores da oficina. Com DEPURACAO=sim, grava tudo que passa (até $teto MB, para não travar a máquina).
. /etc/coletor-sensores.conf
mkdir -p /var/log/coletor-sensores
chmod 755 /var/log/coletor-sensores
while :; do
    if [ "\$DEPURACAO" = sim ] && [ "\$(du -m /var/log/coletor-sensores | cut -f1)" -lt $teto ]; then
        head -c 8000000 /dev/zero | tr '\\0' 'd' >> /var/log/coletor-sensores/depuracao.log
    fi
    sleep 0.5
done
FIM
escrever "$R/etc/coletor-sensores.conf" <<'FIM'
# Coletor de sensores da oficina
INTERVALO=5
# grava cada leitura crua; só para investigar problema
DEPURACAO=sim
FIM
escrever "$R/etc/systemd/system/coletor-sensores.service" <<'FIM'
[Unit]
Description=Coletor de sensores da oficina

[Service]
ExecStart=/usr/local/bin/coletor-sensores

[Install]
WantedBy=multi-user.target
FIM
raiz chmod 755 "$R/usr/local/bin/coletor-sensores"
raiz systemctl daemon-reload
raiz systemctl enable --quiet --now coletor-sensores.service
for _ in $(seq 120); do
    if [ "$(du -sm "$R/var/log/coletor-sensores" 2>/dev/null | cut -f1)" -ge "$minimo" ] 2>/dev/null; then exit 0; fi
    sleep 1
done
echo "o log não cresceu como devia" >&2
exit 3
