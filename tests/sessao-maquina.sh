#!/bin/bash
# Prova da sessão do GROS (ADR 0040) com o Plasma e o systemd DE VERDADE, sem VM: a falta de RAM com a sessão de pé, a RAM
# parada e o tempo do login antes e depois, o custo do splash e o clique do SSH. NÃO é parte do `make teste`: instala o
# gros-desktop NESTA máquina e esgota a RAM dela. Só para máquina descartável; na do GitHub, de dentro da worktree:
#   python forja/ponte.py rodar HEAD 'make deb && sudo tests/sessao-maquina.sh [partes]' --id k23-sessao --limite 40
# partes: memoria numeros splash ssh (padrão: todas). Sem placa de vídeo: o KWin desenha numa tela virtual, por software.
# Os tempos servem para comparar rodadas da mesma máquina; o login pelo SDDM e o teclado são do lab/vbox/caso-sessao.py.
# shellcheck disable=SC2046,SC2009  # as listas de PID são para separar em palavras
set -uo pipefail
[ "${GITHUB_ACTIONS:-${GROS_DESCARTAVEL:-}}" ] || [ -d /home/runner ] || { echo "só em máquina descartável (GROS_DESCARTAVEL=1)" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
PARTES=" ${*:-memoria numeros splash ssh} "
U=ana K=/var/tmp/k23; export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
falhas=0
ok() { echo "  ok     $*"; }
ruim() { echo "  FALHOU $*"; falhas=$((falhas + 1)); }
confere() { local n="$1"; shift; if "$@" >"$K/ultimo.log" 2>&1; then ok "$n"; else ruim "$n"; tail -12 "$K/ultimo.log" | sed 's/^/         /'; fi; }
quer() { case "$PARTES" in *" $1 "*) return 0 ;; esac; return 1; }
agora() { date +%s.%N; }
desde() { awk -v a="$1" -v b="$(agora)" 'BEGIN { printf "%.1f", b - a }'; }
meio() { printf '%s\n' "$@" | sort -n | awk '{v[NR]=$1} END {print v[int((NR + 1) / 2)]}'; }
rm -rf "$K"; install -d -m 1777 "$K"

echo "== instalando"
t=$(agora)
timeout 300 apt-get update -qq
timeout 1500 apt-get install -y -q --no-install-recommends plasma-workspace plasma-desktop plasma-session-wayland plasma-integration kwin-wayland xwayland konsole \
    kde-cli-tools kdialog milou powerdevil breeze sddm ksshaskpass systemd-oomd systemd-zram-generator plasma-discover plasma-discover-backend-flatpak \
    openssh-server xvfb xdotool libglib2.0-bin procps python3 acl > "$K/apt.log" 2>&1 || { tail -30 "$K/apt.log"; exit 1; }
if quer numeros; then           # o login de antes: o notificador, que o Conflicts do gros-desktop deixa de fora
    apt-get install -y -q --no-install-recommends packagekit >> "$K/apt.log" 2>&1 || { tail -30 "$K/apt.log"; exit 1; }
fi
dpkg -i --force-depends --force-conflicts --force-confnew "$RAIZ"/dist/gros-{core,theme,mime,desktop}_*.deb >> "$K/apt.log" 2>&1 || { tail -30 "$K/apt.log"; exit 1; }
echo "   em $(desde "$t") s; $(dpkg-query -W -f='plasma ${Version}' plasma-workspace); $(nproc) CPUs"
systemctl stop unattended-upgrades docker docker.socket containerd 2>/dev/null
sysctl -q --system 2>/dev/null; systemctl daemon-reload; swapoff -a; systemctl start systemd-zram-setup@zram0.service
systemctl restart systemd-oomd  # o do postinst nasceu antes de o D-Bus reler a política; num boot a ordem é a certa
swapon --show; free -m | head -2
sed -i '/runner/d;/^XDG_/d' /etc/environment    # a imagem do GitHub manda todo usuário usar a configuração do "runner"
# e a pasta /home dela tem ACL padrão, que abre a chave privada recém-criada (o ssh a recusa)
getfacl -pcd /home /etc/skel | grep . | tr '\n' ' '; echo; setfacl -R -k /home /etc/skel
userdel -r $U 2>/dev/null; useradd -m -s /bin/bash $U; N=$(id -u $U) H=/home/$U; loginctl enable-linger $U; sleep 3
como() { runuser -u $U -- env -i HOME=$H USER=$U LOGNAME=$U SHELL=/bin/bash PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 XDG_RUNTIME_DIR=/run/user/"$N" \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/"$N"/bus "$@"; }
sc() { como systemctl --user "$@"; }
install -d /etc/systemd/user/plasma-kwin_wayland.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/bin/kwin_wayland_wrapper --xwayland --virtual --width 1280 --height 800\n' > /etc/systemd/user/plasma-kwin_wayland.service.d/90-teste.conf
sc daemon-reload

entrar() {      # sobe a sessão Plasma num systemd de usuário novo; T_PLASMA = segundos até o plasmashell pronto; BASE = RAM de antes
    local t0; systemctl start user@"$N"; sleep 4; sync; echo 3 > /proc/sys/vm/drop_caches; sleep 1; BASE=$(disponivel)
    t0=$(cut -d' ' -f1 /proc/uptime)
    como env XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE XDG_SESSION_DESKTOP=KDE XDG_CONFIG_DIRS=/etc/xdg XDG_DATA_DIRS=/usr/share \
        QT_QUICK_BACKEND=software startplasma-wayland > "$K/plasma.log" 2>&1 &
    for _ in $(seq 1 300); do
        if [ "$(sc is-active plasma-plasmashell.service)" = active ]; then
            T_PLASMA=$(sc show plasma-plasmashell.service -p ActiveEnterTimestampMonotonic --value | awk -v a="$t0" '{printf "%.2f", $1 / 1e6 - a}'); return 0
        fi
        sleep 0.3
    done
    echo "a sessão não subiu"; tail -20 "$K/plasma.log"; sc --no-pager list-units 'plasma*'; exit 1
}
sair() {        # sai de verdade: o systemd do usuário para, e com ele o que o login abriu
    sc stop graphical-session.target plasma-workspace.target plasma-kwin_wayland.service 2>/dev/null; sleep 1
    systemctl stop user@"$N"; pkill -9 -u $U; systemctl stop packagekit 2>/dev/null; sleep 1
}
pids() { local p; for p in plasmashell kwin_wayland Xwayland ksmserver kded6; do echo "$p=$(pgrep -u $U -x $p | head -1)"; done | tr '\n' ' '; }
pss() { local p s=0 v; for p in "$@"; do v=$(awk '/^Pss:/{print $2}' "/proc/$p/smaps_rollup" 2>/dev/null); s=$((s + ${v:-0})); done; echo $((s / 1024)); }
disponivel() { awk '/^MemAvailable/{print int($2/1024)}' /proc/meminfo; }

echo "== primeiro login"
entrar; echo "   plasmashell pronto em $T_PLASMA s"; sleep 15
echo "   splash que o Plasma gravou: $(grep -h = $H/.config/kdedefaults/ksplashrc | tr '\n' ' ')"
printf '[Daemon]\nAutolock=false\nLockOnResume=false\n' > $H/.config/kscreenlockerrc; chown $U: $H/.config/kscreenlockerrc

if quer memoria; then
    echo "== falta de RAM"
    oomctl > "$K/oomctl.txt" 2>&1; grep -E 'Path:|Limit:' "$K/oomctl.txt" | sed 's/^/  /'
    confere "vigia a app.slice" grep -qE "Path: .*/user@$N.service/app.slice$" "$K/oomctl.txt"
    confere "não vigia nada que tenha o Plasma ou o SDDM dentro" sh -c "! grep -E 'Path: (/|/system.slice|/user.slice|.*/user-$N.slice|.*/user@$N.service|.*/session.slice)\$' $K/oomctl.txt"
    cat > "$K/guloso.py" <<'E'
import os, sys, time
tipo, alvo_mb, por_s, arq = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
bloco = os.urandom(16 << 20)
if tipo == "metade":                       # comprime 2 para 1, como dado de programa comum
    bloco = b"".join(os.urandom(2048) + bytes(2048) for _ in range(4096))
guarda, t0 = [], time.time()
while len(guarda) * 16 < alvo_mb:
    guarda.append(bytearray(bloco))
    with open(arq, "w") as f:
        print(f"{len(guarda) * 16} MB em {time.time() - t0:.1f} s", file=f)
    if por_s:
        time.sleep(max(0, len(guarda) * 16 / por_s - (time.time() - t0)))
time.sleep(600)
E
    mapfile -t TELA < <(sc show-environment | grep -E '^(WAYLAND_DISPLAY|DISPLAY|XAUTHORITY)=')
    rodada() {  # rodada ROTULO tipo MB/s quem-mata
        local antes depois arq=$K/r.txt desde_; rm -f "$arq"; antes="$(pids)"; desde_="$(date '+%F %T')"
        como env "${TELA[@]}" systemd-run --user --scope -q --slice=app.slice --unit="app-org.kde.konsole-$RANDOM" \
            konsole -e python3 "$K/guloso.py" "$2" 64000 "$3" "$arq" >/dev/null 2>&1 &
        for _ in $(seq 1 60); do [ -s "$arq" ] && break; sleep 0.25; done
        for _ in $(seq 1 300); do pgrep -u $U -f '^[^ ]*python3 .*guloso.py' >/dev/null || break; sleep 0.5; done
        if pgrep -u $U -f '^[^ ]*python3 .*guloso.py' >/dev/null || [ ! -s "$arq" ]; then ruim "$1: o guloso não morreu (ou nem abriu)"; else ok "$1: morto com $(cat "$arq")"; fi
        sleep 3; depois="$(pids)"
        echo "       Konsole de pé: $(pgrep -u $U -x konsole | wc -l); $depois"
        if [ "$antes" = "$depois" ] && ! grep -qE '(plasmashell|kwin_wayland|Xwayland)= ' <<< "$depois "; then ok "$1: a sessão ficou, com os mesmos PIDs"; else ruim "$1: antes era $antes"; fi
        journalctl --since "$desde_" --no-pager -o cat | grep -E "Killed /|Killed process|oom-kill:" | cut -c1-250 | head -6 | sed 's/^/       /'
        if [ "$4" = oomd ]; then confere "$1: quem agiu foi o systemd-oomd, e só no grupo do Konsole" sh -c \
            "journalctl --since '$desde_' --no-pager -o cat | grep -E '^Killed /' | tee /dev/stderr | grep -q 'app-org.kde.konsole' && ! journalctl --since '$desde_' --no-pager -o cat | grep -E '^Killed /' | grep -qv 'app-org.kde.konsole'"; fi
        pkill -9 -u $U -f guloso.py; pkill -u $U -x konsole; sleep 10
    }
    rodada "aleatório, sem freio" aleatorio 0 oomd
    rodada "comprime 2:1, sem freio" metade 0 oomd
    rodada "comprime 2:1, 600 MB/s" metade 600 oomd
    systemctl stop systemd-oomd.socket systemd-oomd.service
    rodada "sem o oomd, só o kernel" metade 0 kernel
    systemctl start systemd-oomd.socket systemd-oomd.service
fi
sair

if quer numeros; then
    echo "== RAM parada e login: antes (sem o que o ADR 0040 trouxe) e depois"
    # em "antes" saem os arquivos do ADR 0040, volta o gancho do PackageKit e o notificador abre no login, como era
    NOVOS=(/etc/apt/apt.conf.d/21gros-packagekit /etc/ssh/ssh_config.d/50-gros.conf /etc/xdg/krunnerrc /etc/xdg/plasma-workspace/env/gros-ssh.sh
        /usr/lib/systemd/oomd.conf.d/20-gros.conf /usr/lib/systemd/system/user@.service.d/20-gros-memoria.conf
        /usr/lib/systemd/user/{app.slice.d,background.slice.d,plasma-.service.d,app-org.kde.konsole-.scope.d,app-org.kde.konsole@.service.d}/10-gros-memoria.conf
        /usr/lib/systemd/user/ssh-agent.service.d/10-gros.conf)
    for f in "${NOVOS[@]}"; do [ -e "$f" ] || ruim "não existe: $f"; done
    (cd "$K" && apt-get download -q plasma-discover-notifier >/dev/null 2>&1); AVISO=$(ls "$K"/plasma-discover-notifier_*.deb) || ruim "sem o notificador para comparar"
    modo() {
        local f
        for f in "${NOVOS[@]}"; do if [ "$1" = antes ]; then [ ! -e "$f" ] || mv "$f" "$f.fora"; else [ ! -e "$f.fora" ] || mv "$f.fora" "$f"; fi; done
        if [ "$1" = antes ]; then dpkg -i --force-conflicts --force-depends "$AVISO" >/dev/null 2>&1; systemctl mask --runtime --now -q systemd-oomd.socket systemd-oomd.service
        else dpkg -P --force-depends plasma-discover-notifier >/dev/null 2>&1; systemctl unmask --runtime -q systemd-oomd.socket systemd-oomd.service; systemctl start systemd-oomd.socket systemd-oomd.service; fi
        systemctl daemon-reload
    }
    declare -A L R D
    for v in 1 2 3 4 5; do for m in $([ $((v % 2)) = 1 ] && echo antes depois || echo depois antes); do
        modo $m; entrar; sleep 40
        avisa=$(pgrep -u $U -f DiscoverNotifier | head -1)
        # sem isto a comparação não compara nada: antes tem de ter o notificador de pé, e depois não
        if [ "$m" = antes ] && [ -z "$avisa" ]; then ruim "volta $v: o notificador não subiu no antes"; fi
        if [ "$m" = depois ] && [ -n "$avisa" ]; then ruim "volta $v: notificador de pé no depois: $(tr '\0' ' ' < "/proc/$avisa/cmdline") em $(cat "/proc/$avisa/cgroup")"; fi
        s=$(pss $(pgrep -u $U) $(pgrep -x packagekitd) $(pgrep -x systemd-oomd)); d=$((BASE - $(disponivel)))
        echo "   volta $v, $m: login $T_PLASMA s; processos da sessão $s MB; a RAM disponível caiu $d MB; packagekitd $(pss $(pgrep -x packagekitd)) MB, notificador $(pss $(pgrep -u $U -f DiscoverNotifier)) MB, oomd $(pss $(pgrep -x systemd-oomd)) MB"
        L[$m]+=" $T_PLASMA"; R[$m]+=" $s"; D[$m]+=" $d"; sair
    done; done
    # shellcheck disable=SC2086
    for m in antes depois; do echo "   MEDIANA $m: login $(meio ${L[$m]}) s; sessão $(meio ${R[$m]}) MB; disponível caiu $(meio ${D[$m]}) MB"; done
    # shellcheck disable=SC2086
    confere "a sessão parada não ficou mais pesada" [ "$(meio ${R[depois]})" -le "$(meio ${R[antes]})" ]
fi

if quer splash; then
    echo "== splash: quanto custa no login"
    declare -A S
    for v in 1 2 3 4 5 6; do for m in $([ $((v % 2)) = 1 ] && echo com sem || echo sem com); do
        rm -f $H/.config/ksplashrc
        [ $m = com ] || { printf '[KSplash]\nEngine=none\nTheme=None\n' > $H/.config/ksplashrc; chown $U: $H/.config/ksplashrc; }
        entrar; S[$m]+=" $T_PLASMA"; sleep 6; sair
    done; done
    rm -f $H/.config/ksplashrc
    # shellcheck disable=SC2086
    echo "   com:${S[com]} (mediana $(meio ${S[com]}) s); sem:${S[sem]} (mediana $(meio ${S[sem]}) s)"
    # shellcheck disable=SC2086
    confere "o splash custa até 1 s" awk -v a="$(meio ${S[com]})" -v b="$(meio ${S[sem]})" 'BEGIN { exit !(a - b <= 1) }'
fi

if quer ssh; then
    echo "== SSH: cada uso da chave pede um clique, com o ssh-agent do systemd"
    "$RAIZ/tests/ssh-confirmacao.sh" || falhas=$((falhas + 1))
fi
echo "falhas: $falhas"; exit $((falhas > 0))
