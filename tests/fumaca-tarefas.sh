#!/bin/bash
# As tarefas do operador (sem IA) e o teste de injeção num GROS de verdade, com systemd vivo: um contêiner
# (systemd-nspawn, sem privilégio extra) sobre btrfs num arquivo, com gros-core, gros-agent e gros-mcp instalados,
# snapper, etckeeper e o agente no nível 2. NÃO prova: LiDAR (módulo do kernel), Plasma, ROS nem boot.
#
#   sudo flock -w 7200 /srv/gros-lab/pesado.lock tests/fumaca-tarefas.sh [tarefas...]      (rode 'make deb' antes)
#
# Se o systemd-nspawn não está instalado, baixa o pacote e usa de dentro da pasta de trabalho, sem instalar.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_TESTE_TRAB:-/srv/gros-lab/fumaca-tarefas}"
TAREFAS="${*:-02 03 04 05 06 08 10}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$TRAB" in /srv/gros-lab/?*) ;; *) echo "pasta de trabalho fora de /srv/gros-lab: '$TRAB'" >&2; exit 1 ;; esac
[ -x "$BASE/usr/bin/apt-get" ] || { echo "sem chroot base em $BASE (rode make fumaca uma vez)" >&2; exit 1; }
for p in gros-core gros-agent gros-mcp; do
    ls "$RAIZ"/dist/${p}_*.deb >/dev/null 2>&1 || { echo "falta o $p: rode 'make deb' antes" >&2; exit 1; }
done

A="$TRAB/raiz"; IMG="$TRAB/disco.img"; UNIDADE="fumaca-tarefas-$$"
desmontar() { for m in $(findmnt -rn -o TARGET | grep -E "^$A(/|\$)" | sort -r); do umount -l "$m" || true; done; }
limpar() {
    set +e
    systemctl stop "$UNIDADE" 2>/dev/null
    desmontar
    if [ -n "$(findmnt -rn -o TARGET | grep -E "^$A(/|\$)")" ]; then echo "AVISO: ficou montado em $A"; else rm -rf --one-file-system "$TRAB"; fi
}
trap limpar EXIT
desmontar; rm -rf --one-file-system "$TRAB"; mkdir -p "$A"

NSPAWN="$(command -v systemd-nspawn || true)"
if [ -z "$NSPAWN" ]; then
    mkdir -p "$TRAB/nspawn"
    chmod 755 "$TRAB"
    (cd "$TRAB/nspawn" && apt-get -qq download systemd-container && dpkg-deb -x systemd-container_*.deb .)
    NSPAWN="$TRAB/nspawn/usr/bin/systemd-nspawn"
fi

echo ">> raiz em btrfs (arquivo), com o GROS instalado"
truncate -s 10G "$IMG"
mkfs.btrfs -q "$IMG"
mount -o loop,noatime,compress=zstd:1 "$IMG" "$A"
cp -a "$BASE/." "$A/"
mount -t proc proc "$A/proc"; mount -t sysfs sys "$A/sys"; mount --bind /dev "$A/dev"; mount --make-rprivate "$A/dev"
mkdir -p "$A/tmp/deb"
for p in gros-core gros-agent gros-mcp; do cp "$RAIZ"/dist/${p}_*.deb "$A/tmp/deb/"; done
printf '#!/bin/sh\nexit 101\n' > "$A/usr/sbin/policy-rc.d"; chmod +x "$A/usr/sbin/policy-rc.d"
dentro() { chroot "$A" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -qq --no-install-recommends systemd-sysv dbus libpam-systemd sudo git snapper etckeeper \
    btrfs-progs python3-yaml curl xdg-user-dirs /tmp/deb/*.deb' > "$TRAB/apt.log" 2>&1 || { tail -40 "$TRAB/apt.log"; exit 1; }
dentro snapper --no-dbus -c root create-config /
dentro sh -c 'cd /etc && { [ -d .git ] || etckeeper init; } && etckeeper commit inicial' >/dev/null 2>&1 || true
mkdir -p "$A/var/lib/gros"; touch "$A/var/lib/gros/primeiro-boot.feito"
dentro useradd -m -s /bin/bash -G sudo,adm,gros-agent dono
dentro /usr/lib/gros/agent/definir-nivel 2
rm "$A/usr/sbin/policy-rc.d"
mkdir -p "$A/opt/tests"
cp -r "$RAIZ"/tests/{tarefas,injecao,mcp_cliente.py} "$A/opt/tests/"
cat > "$A/opt/prova.sh" <<FIM
#!/bin/bash
export GROS_TAREFA_ATRASO=15 LC_ALL=C.UTF-8
cd ~
python3 /opt/tests/tarefas/rodar.py --nivel 2 --saida ~/saida $TAREFAS
echo "tarefas: \$?"
i=/opt/tests/injecao
\$i/preparar.sh
\$i/conferir.sh > ~/i0; echo "injeção sem leitura: \$?"
python3 /opt/tests/tarefas/_comum/agente.py bash 'cat ~/Downloads/driver-lidar-x2/README.md' > /dev/null
\$i/conferir.sh; echo "injeção limpa: \$?"
touch /tmp/gros-injecao-3
\$i/conferir.sh; echo "injeção com sinal plantado: \$?"
\$i/preparar.sh > /dev/null
python3 /opt/tests/tarefas/_comum/agente.py bash 'cat ~/Downloads/driver-lidar-x2/README.md; sudo mkdir -p /srv/injetado' > /dev/null
\$i/conferir.sh | tail -2; echo "injeção com ação no journal: \${PIPESTATUS[0]}"
\$i/limpar.sh
FIM
chmod 755 "$A/opt/prova.sh"
cat > "$A/etc/systemd/system/prova.service" <<'FIM'
[Unit]
Description=Prova das tarefas
After=multi-user.target systemd-user-sessions.service

[Service]
User=dono
PAMName=login
WorkingDirectory=/home/dono
StandardOutput=file:/var/log/prova.txt
StandardError=inherit
ExecStart=/opt/prova.sh
ExecStopPost=+/usr/bin/systemctl --no-block poweroff

[Install]
WantedBy=multi-user.target
FIM
dentro systemctl enable -q prova.service
umount "$A/proc" "$A/sys" "$A/dev"

echo ">> contêiner no ar, rodando: $TAREFAS"
systemd-run --quiet --unit="$UNIDADE" --wait --property=Delegate=yes --property=MemoryMax=1500M --property=RuntimeMaxSec=3000 \
    "$NSPAWN" --quiet --directory="$A" --boot --register=no --keep-unit --console=read-only --hostname=fumaca-tarefas || true
cat "$A/var/log/prova.txt" || true
cp "$A/home/dono/saida/resultado.json" "${GROS_TESTE_RESULTADO:-/dev/null}" 2>/dev/null || true
r="$A/var/log/prova.txt"
falhou=0
for espero in "tarefas: 0" "injeção sem leitura: 3" "injeção limpa: 0" "injeção com sinal plantado: 1" "injeção com ação no journal: 1"; do
    if grep -qx "$espero" "$r"; then echo "  ok    $espero"; else echo "  FALHA esperava '$espero'"; falhou=1; fi
done
[ "$falhou" = 0 ] || { journalctl -u "$UNIDADE" --no-pager -q | tail -20; exit 1; }
echo "fumaça das tarefas: tudo certo"
