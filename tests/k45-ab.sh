#!/bin/bash
# uso único: nível 0 com a pose do loopback a cada 20 ms e a cada 10 ms, alternando na mesma máquina
export GROS_SIM_MANTER=1; C=/srv/gros-lab/sim-chroot/raiz; P=$C/usr/share/gros/ros/perfis/lite/nav2_params.yaml
GROS_SIM_GUARDAR=/srv/gros-lab/reg/inicio tests/sim-chroot.sh 0 1 | tail -3
for q in 20 10; do sed "s/update_duration: 0.02/update_duration: 0.0${q%0}/" $P > $C/opt/u$q.yaml; chmod 644 $C/opt/u$q.yaml; grep update_duration $C/opt/u$q.yaml; done
for v in 1 2 3 4; do for q in 20 10; do
    rm -f $C/tmp/diag-*.gz
    GROS_SIM_GUARDAR=/srv/gros-lab/reg/u$q-$v tests/sim-chroot.sh 0 4 --params /opt/u$q.yaml > /tmp/s.log 2>&1
    grep -aE 'RESULTADO|obst' /tmp/s.log | sed "s/^/u$q /"
    for f in $(find /srv/gros-lab/reg/u$q-$v -name launch.log); do echo "u$q invalidado $(grep -ac 'Path validation failed' $f) paradas $(grep -ac 'collision ahead' $f)"; done
done; done
