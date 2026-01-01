#!/bin/bash
# uso único: perfil de antes contra o de agora, na mesma máquina
set -uo pipefail
export GROS_SIM_MANTER=1; C=/srv/gros-lab/sim-chroot/raiz; P=/usr/share/gros/ros/perfis/lite/nav2_params.yaml
echo "== agora, nível 0, limpando"; GROS_SIM_LIMPAR=local,global tests/sim-chroot.sh 0 2
python3 - "$C" "$P" <<'E'
import sys
c, p = sys.argv[1:]
t = open(c + p).read()
for a, b in (("costmap_update_timeout: 0.5", "costmap_update_timeout: 0.3"), ("failure_tolerance: 0.5", "failure_tolerance: 0.3"),
             ("      lookahead_dist: 0.4", "      lookahead_dist: 0.6"), ("robot_radius: 0.29", "robot_radius: 0.22"),
             ("cost_scaling_factor: 10.0", "cost_scaling_factor: 3.0"), ("costmap_update_timeout: 3.0", "costmap_update_timeout: 1.0"),
             ("    scan_noise_std: 0.0\n", "")):
    assert t.count(a) == 1, (a, t.count(a))
    t = t.replace(a, b)
open(c + "/opt/antes.yaml", "w").write(t)
E
chmod 644 $C/opt/antes.yaml
cp $C$P /tmp/agora.yaml
mount -t proc proc $C/proc; mount -t sysfs sys $C/sys; mount --bind /dev $C/dev; mount -t devpts devpts $C/dev/pts; mount -t tmpfs -o mode=1777 tmpfs $C/dev/shm
ana() { chroot $C /usr/bin/setpriv --reuid 1500 --regid 1500 --clear-groups /usr/bin/env -i HOME=/home/ana USER=ana PATH=/usr/bin:/bin LC_ALL=C.UTF-8 "$@"; }
for i in 1 2 3; do for q in antes agora; do
    x=(); [ $q = antes ] && x=(--params /opt/antes.yaml)
    ana timeout -k 20 400 gros bench --perfil lite --level 2 --render software --duracao 90 --nota "k45 $q" --saida /home/ana/$q-$i.json "${x[@]}" > /tmp/b.log 2>&1 || { echo "bench $q $i saiu $?"; tail -8 /tmp/b.log; }
    python3 - $C/home/ana/$q-$i.json $q $i <<'E'
import json, sys
try: d = json.load(open(sys.argv[1]))
except OSError as e: sys.exit(f"sem json: {e}")
r = d["resultados"]; m = r["metas"]; t = r["total"]
if sys.argv[2:] == ["antes", "1"]: print(d["maquina"])
nav = next((v["cpu_medio_pct"] for k, v in r["processos"].items() if "nav2_container" in k), None)
print("BENCH", *sys.argv[2:], "| cpu/s sim", t["cpu_por_segundo_simulado_pct"], "| nav2", nav, "| ftr", r["fator_tempo_real"], "| pss", t["pss_medio_mb"],
      "| perdidos", r["ciclos_perdidos"]["contagem"], "| metas", m["alcancadas"], m["falhas"], "| médio", m["tempo_medio_s"], "|",
      [(x["resultado"][:6], x["duracao_s"]) for x in m["lista"]])
E
done; done
for m in dev/shm dev/pts dev sys proc; do umount -l $C/$m; done
mount --bind $C/opt/antes.yaml $C$P
echo "== ANTES, nível 0"; tests/sim-chroot.sh 0 10 2>&1 | grep -aE 'RESULTADO|vez|perfis|sonda'
echo "== ANTES, nível 0, limpando o local"; GROS_SIM_LIMPAR=local tests/sim-chroot.sh 0 3 2>&1 | grep -aE 'RESULTADO|vez|sonda|exceeded|timed out|Goal failed' | cut -c1-200
echo "== ANTES, nível 1, limpando os dois"; GROS_SIM_LIMPAR=local,global tests/sim-chroot.sh 1 3 2>&1 | grep -aE 'RESULTADO|vez|sonda|exceeded|timed out|Goal failed' | cut -c1-200
umount $C$P; true
