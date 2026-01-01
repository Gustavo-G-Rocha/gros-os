#!/bin/bash
# Caixa do teste de contrato (ADR 0021): roda um comando dentro de RAIZ sem disco, sem rede e sem a máquina à vista.
#
#   caixa.sh RAIZ comando [argumentos]        (root)
#
# O que o portão deixar passar roda de verdade, então aqui dentro: /dev próprio (null, zero, random, tty, pts), sem
# /sys, só a interface de rede "lo", processos próprios, a raiz antiga desmontada, e sem as capacidades de montar,
# criar nó de dispositivo, mexer em módulo, relógio, rede ou desligar. As montagens somem com o processo.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/montagens.sh"

R="$(readlink -f "${1:?uso: caixa.sh RAIZ comando...}")"; shift
[ "$(id -u)" = 0 ] || { echo "caixa: precisa de root" >&2; exit 1; }
[ "$R" != / ] && [ -e "$R/etc/gros-contrato" ] || { echo "caixa: $R não é uma raiz do contrato" >&2; exit 1; }

if [ "${GROS_CAIXA:-}" != dentro ]; then
    exec env GROS_CAIXA=dentro unshare --mount --pid --net --ipc --uts --fork --kill-child --propagation private \
        /bin/bash "$(readlink -f "$0")" "$R" "$@"
fi

mount --bind "$R" "$R"
dev_proprio "$R"
mount -t proc proc "$R/proc"
for p in sys irq bus fs; do
    [ -d "$R/proc/$p" ] || continue
    mount --bind "$R/proc/$p" "$R/proc/$p"
    mount -o remount,ro,bind "$R/proc/$p"
done
for p in sysrq-trigger partitions diskstats kcore; do
    [ ! -e "$R/proc/$p" ] || mount --bind "$R/dev/null" "$R/proc/$p"
done
mount -t tmpfs -o mode=755,ro tmpfs "$R/sys"
mount -t tmpfs -o mode=755 tmpfs "$R/run"
mount -t tmpfs -o mode=1777 tmpfs "$R/tmp"
ip link set lo up
hostname contrato
mkdir -p "$R/.velha"
cd "$R"
pivot_root . .velha
# O umount é o da máquina, pelo caminho antigo: o de dentro pode já ser um dos falsos do rodar.py, que só anota e
# deixaria a raiz da máquina à vista. Por isso também se confere, com o próprio bash.
/.velha/usr/bin/umount -l /.velha
shopt -s nullglob dotglob
sobrou=(/.velha/*)
[ ${#sobrou[@]} = 0 ] || { echo "caixa: a raiz da máquina continua à vista" >&2; exit 1; }
rmdir /.velha
exec /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
    /usr/bin/setpriv --inh-caps=-all \
    --bounding-set=-all,+chown,+dac_override,+fowner,+fsetid,+kill,+setgid,+setuid,+setpcap,+net_bind_service,+audit_write,+sys_resource \
    -- "$@"
