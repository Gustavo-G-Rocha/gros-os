#!/bin/bash
# O `gros sim` de verdade num Ubuntu 26.04 limpo (chroot), com os .deb deste commit e o ROS do repositório oficial,
# rodado por um usuário comum: o robô tem de chegar à meta em todas as vezes.
#
#   sudo tests/sim-chroot.sh NIVEL [VEZES] [opção do gros sim...]       (rode 'make deb' antes; ~2 GB de download)
#
# Sai 0 só se chegou em todas; 1 se alguma falhou; 2 se nem deu para rodar. De cada vez que não chegou, mostra os erros do
# Nav2. Antes, confere se os perfis do git batem com o Nav2 instalado (ros/perfis/gerar.py --conferir). Sem placa de vídeo,
# no nível 2 passe --render software. Não prova janela, GPU nem sessão gráfica: isso é VM.
#   GROS_SIM_TRAB    pasta de trabalho (padrão /srv/gros-lab/sim-chroot); apagada no fim
#   GROS_SIM_MANTER  =1 guarda o chroot instalado para a próxima vez (vários níveis seguidos instalam uma vez só)
#   GROS_SIM_ROBO    tb3 (padrão) ou tb4
#   GROS_SIM_LIMPAR  =local, =global ou =local,global: limpa esses mapas de custo do Nav2 com o robô andando, no pior
#                    momento (tests/sim_sonda.py); a vez só vale se houve limpeza e o robô chegou
#   GROS_SIM_GUARDAR pasta fora da de trabalho que recebe os registros completos de cada vez (ROBO-nN-vezI)
set -uo pipefail
NIVEL="${1:?uso: sim-chroot.sh NIVEL [VEZES] [opções do gros sim]}"; VEZES="${2:-1}"; shift; shift || true
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_SIM_TRAB:-/srv/gros-lab/sim-chroot}"
ROBO="${GROS_SIM_ROBO:-tb3}"; LIMPAR="${GROS_SIM_LIMPAR:-}"; GUARDAR="${GROS_SIM_GUARDAR:-}"
case "$NIVEL:$VEZES" in [0-3]:[1-9]|[0-3]:[1-9][0-9]) ;; *) echo "nível 0 a 3 e de 1 a 99 vezes" >&2; exit 2 ;; esac
case "$ROBO" in tb3|tb4) ;; *) echo "GROS_SIM_ROBO: tb3 ou tb4" >&2; exit 2 ;; esac
case "$LIMPAR" in ''|local|global|local,global) ;; *) echo "GROS_SIM_LIMPAR: local, global ou local,global" >&2; exit 2 ;; esac
case "$TRAB" in *..*) exit 2 ;; /srv/gros-lab/?*) ;; *) echo "a pasta de trabalho tem de ficar em /srv/gros-lab" >&2; exit 2 ;; esac
case "$GUARDAR/" in "$TRAB"/*) echo "GROS_SIM_GUARDAR não pode ficar em $TRAB, que é apagada no fim" >&2; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 2; }
"$RAIZ/tests/base-chroot.sh" "$BASE" || { echo "sem o Ubuntu limpo em $BASE" >&2; exit 2; }      # só cria se faltar
C="$TRAB/raiz"; log() { printf '>> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
desmontar() { for m in dev/shm dev/pts dev sys proc; do mountpoint -q "$C/$m" && umount -l "$C/$m"; done; }
limpar() {
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$C" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    desmontar; [ "${GROS_SIM_MANTER:-}" = 1 ] || rm -rf --one-file-system "$TRAB"
}
trap limpar EXIT
dentro() { chroot "$C" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
como_ana() { chroot "$C" /usr/bin/setpriv --reuid 1500 --regid 1500 --clear-groups /usr/bin/env -i HOME=/home/ana USER=ana PATH=/usr/bin:/bin LC_ALL=C.UTF-8 "$@"; }

[ -d "$C/usr" ] || { mkdir -p "$C"; cp -a --reflink=auto "$BASE/." "$C/"; }
cp -L /etc/resolv.conf "$C/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$C/usr/sbin/policy-rc.d"; chmod +x "$C/usr/sbin/policy-rc.d"
echo force-unsafe-io > "$C/etc/dpkg/dpkg.cfg.d/gros-sim"          # chroot descartável: sem esperar o disco a cada pacote
mount -t proc proc "$C/proc"; mount -t sysfs sys "$C/sys"; mount --bind /dev "$C/dev"; mount --make-rprivate "$C/dev"
mount -t devpts devpts "$C/dev/pts" 2>/dev/null; mount -t tmpfs -o mode=1777 tmpfs "$C/dev/shm"      # o Fast DDS usa
rm -rf "$C/tmp/deb" "$C/tmp/perfis"; mkdir -p "$C/tmp/deb"; cp -r "$RAIZ/ros/perfis" "$C/tmp/perfis"
cp "$RAIZ/tests/sim_sonda.py" "$C/tmp/"; chmod 644 "$C/tmp/sim_sonda.py"
for p in gros-repos gros-core gros-ros gros-ros-lite; do cp "$RAIZ"/dist/${p}_*_all.deb "$C/tmp/deb/" || { echo "falta o $p: rode 'make deb'" >&2; exit 2; }; done
selo="$(cat "$C"/tmp/deb/*.deb | sha256sum)"
if [ "$(cat "$TRAB/selo" 2>/dev/null)" != "$selo" ]; then              # guardado pelo GROS_SIM_MANTER: os mesmos .deb não voltam
    log "instalando o gros-ros"
    dentro sh -c 'dpkg -i /tmp/deb/gros-repos_*.deb && apt-get update -qq && apt-get install -y -q --reinstall --no-install-recommends /tmp/deb/*.deb libgl1-mesa-dri libegl1' \
        > "$TRAB/apt.log" 2>&1 || { tail -30 "$TRAB/apt.log"; echo "FALHA: instalação"; exit 2; }
    echo "$selo" > "$TRAB/selo"
fi
dentro dpkg-query -W -f='${Package} ${Version}\n' ros-lyrical-nav2-bringup ros-lyrical-mvsim ros-lyrical-ros-gz-sim gros-core
sysctl -q -p "$C/etc/sysctl.d/60-gros-ros.conf" >/dev/null 2>&1
dentro id ana >/dev/null 2>&1 || dentro useradd -m -u 1500 ana
perfis=0; dentro python3 /tmp/perfis/gerar.py --conferir || { perfis=1; echo "  FALHA os perfis do git não batem com o Nav2 instalado"; }

bom=0; ESTADO="$C/home/ana/.local/state/gros/sim"
for ((i = 1; i <= VEZES; i++)); do
    log "$ROBO, nível $NIVEL, vez $i de $VEZES, carga $(cut -d' ' -f1 /proc/loadavg)${LIMPAR:+, limpando $LIMPAR}"
    touch "$TRAB/marca"; sonda=
    [ -z "$LIMPAR" ] || { como_ana python3 /tmp/sim_sonda.py --limpar "$LIMPAR" > "$TRAB/sonda.log" 2>&1 & sonda=$!; }
    cp "$RAIZ/tests/diag_registro.py" "$C/tmp/"; como_ana python3 /tmp/diag_registro.py "/tmp/diag-$(date +%H%M%S)-$ROBO-n$NIVEL-${LIMPAR:-x}-$i.gz" > "$TRAB/diag.log" 2>&1 &
    como_ana timeout -k 20 420 gros sim "$ROBO" --perfil lite --level "$NIVEL" --meta 0.5 1.8 --tempo 240 "$@" 2>&1 | tail -25 | cut -c1-240
    r=${PIPESTATUS[0]}
    if [ -n "$sonda" ]; then
        for _ in 1 2 3 4 5; do kill -0 "$sonda" 2>/dev/null && sleep 1; done          # ela sai sozinha quando a meta acaba
        kill "$sonda" 2>/dev/null; wait "$sonda" || r="$r, sem limpeza"
        tail -3 "$TRAB/sonda.log" | cut -c1-200
    fi
    # quantas vezes o controlador parou por ver obstáculo à frente: chegar "por sorte" aparece aqui antes de virar falha
    paradas=$(find "$ESTADO" -name 'launch.log' -newer "$TRAB/marca" -exec cat {} + 2>/dev/null | grep -ac 'detected collision ahead')
    if [ "$r" = 0 ]; then bom=$((bom + 1)); echo "  ok    vez $i (paradas por obstáculo: $paradas)"; else
        echo "  FALHA vez $i (saída $r; paradas por obstáculo: $paradas)"
        find "$ESTADO" -name 'launch.log' -newer "$TRAB/marca" -size +0 | while read -r f; do
            grep -aiE 'error|fatal|warn|fail|drop|extrapol|abort|clear' "$f" | cut -c1-230 | tail -40 | sed 's/^/        /'; done
    fi
    sleep 1; tail -2 "$TRAB/diag.log"
    if [ -n "$GUARDAR" ]; then
        mkdir -p "$GUARDAR"; cp "$C"/tmp/diag-*.gz "$GUARDAR/" 2>/dev/null
        d="$GUARDAR/$ROBO-n$NIVEL${LIMPAR:+-limpa}-vez$i"; mkdir -p "$d"
        find "$ESTADO" -mindepth 1 -maxdepth 1 -type d -newer "$TRAB/marca" -exec cp -r {} "$d/" \;
    fi
    sleep 3
done
echo "RESULTADO $ROBO nível $NIVEL${LIMPAR:+ limpando $LIMPAR}: chegou em $bom de $VEZES"; [ "$bom" = "$VEZES" ] && [ "$perfis" = 0 ]
