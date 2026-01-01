#!/bin/bash
# Ensaia na forja, sem VM, o que os roteiros caso-*.py (k38) fazem DENTRO da VM: lab/vbox/na-vm/*.py de verdade contra o
# KWin, o Dolphin, o udisks e o kernel. NÃO é parte do `make teste`. Uso (root, na forja, da raiz do repositório):
#   tests/casos-desktop-chroot.sh preparar DIR    # camada gravável por cima do filesystem.squashfs da ISO Lite, com Xvfb e afins
#   tests/casos-desktop-chroot.sh janelas DIR     # listar, ativar, redimensionar e fechar janela pelo script do KWin
#   tests/casos-desktop-chroot.sh menu DIR        # botão direito no Dolphin, lido pela acessibilidade, e uma ação acionada
#   tests/casos-desktop-chroot.sh entrada DIR     # o mouse e o teclado virtuais, lidos de volta do kernel
#   tests/casos-desktop-chroot.sh discos DIR      # cada sistema de arquivos, LUKS, BitLocker e APFS (só discos em arquivo)
#   tests/casos-desktop-chroot.sh rede DIR        # SMB, SFTP, FTP e WebDAV lidos pelo kioclient (o NFS é do kernel: só na VM)
#   tests/casos-desktop-chroot.sh apagar DIR
# DIR fica em /srv/gros-lab/<pacote>/. O que o ensaio não prova: sessão pelo SDDM, polkit de sessão ativa, KWin lendo o
# libinput e desenho com aceleração. Isso é da VM.
set -euo pipefail
exec </dev/null                       # num tmux, sob o timeout, o apt pegaria o terminal e pararia (SIGTTOU)
acao="${1:?preparar|janelas|menu|entrada|discos|rede|apagar}"; D="${2:?dir}"; shift 2
SQUASH="${GROS_SQUASHFS:-/srv/gros-lab/iso/lite/filesystem.squashfs}"
AQUI="$(cd "$(dirname "$0")/.." && pwd)"
U=k38; ID=38038                       # fora da faixa dos usuários da forja: o /proc é o mesmo
T="$D/raiz"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$D" in /srv/gros-lab/k*/*|/srv/gros-lab/ag-*/*) ;; *) echo "DIR tem de ficar em /srv/gros-lab/<pacote>/" >&2; exit 1 ;; esac

montar() {
    mountpoint -q "$D/iso" || mount -o loop,ro "$SQUASH" "$D/iso"
    mountpoint -q "$T" || mount -t overlay overlay -o "lowerdir=$D/iso,upperdir=$D/cima,workdir=$D/trabalho" "$T"
    mountpoint -q "$T/proc" || mount -t proc proc "$T/proc"
    mountpoint -q "$T/sys" || mount -t sysfs -o ro sys "$T/sys"
    mountpoint -q "$T/dev" || { mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"; }
    mountpoint -q "$T/dev/pts" || mount -t devpts devpts "$T/dev/pts"
    mountpoint -q "$T/dev/shm" || mount -t tmpfs -o mode=1777 shm "$T/dev/shm"
    mountpoint -q "$T/run" || mount -t tmpfs -o mode=755 run "$T/run"
}
desmontar() {
    # só o que ficou rodando DENTRO deste chroot
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null || true; done
    sleep 1
    for m in run dev/shm dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount "$T/$m" || true; done
    # o que acabou de morrer pode segurar a montagem por uns segundos
    for m in "$T" "$D/iso"; do for _ in 1 2 3 4 5; do mountpoint -q "$m" || break; umount "$m" 2>/dev/null || sleep 2; done; done
}
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }

preparar_usuario() {
    install -d "$T/var/tmp/k38"; cp "$AQUI"/lab/vbox/na-vm/*.py "$T/var/tmp/k38/"
    dentro id "$U" >/dev/null 2>&1 || dentro useradd -m -u "$ID" -s /bin/bash "$U"
    dentro install -d -m 700 -o "$U" -g "$U" "/run/user/$ID"
}
# comando do usuário numa sessão D-Bus própria, com o ambiente que o ambiente() dos ajudantes vai ler do /proc
sessao() { dentro runuser -u "$U" -- env HOME="/home/$U" USER="$U" XDG_RUNTIME_DIR="/run/user/$ID" LANG=pt_BR.UTF-8 "$@"; }
espera() { for _ in $(seq "$1"); do "${@:2}" >/dev/null 2>&1 && return 0; sleep 1; done; echo "FALHOU: não apareceu: ${*:2}" >&2; return 1; }
ajudante() { dentro env K38_DIRETO=1 ${X:-} python3 /var/tmp/k38/desktop.py "$@" | sed -n 's/^@@//p'; }
confere() { python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert eval(sys.argv[2]), sys.argv[1][:1500]' "$1" "$2" && echo "ok: $3"; }

case "$acao" in
    preparar)
        mkdir -p "$D"/{iso,cima,trabalho,raiz}
        montar; trap desmontar EXIT
        printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"
        rm -f "$T/etc/resolv.conf"; cp /etc/resolv.conf "$T/etc/resolv.conf"
        dentro apt-get update -qq
        dentro apt-get install -y -qq --no-install-recommends xvfb xdotool xauth >/dev/null
        echo "preparado: $T" ;;
    janelas)
        montar; trap desmontar EXIT; preparar_usuario
        sessao dbus-run-session -- kwin_wayland --virtual --width 1280 --height 800 --xwayland --no-lockscreen \
            --exit-with-session=/usr/bin/konsole > "$D/kwin.log" 2>&1 &
        for _ in $(seq 40); do j="$(ajudante janelas "$U" 2>/dev/null || true)"; case "$j" in *konsole*) break ;; esac; sleep 1; done
        echo "$j"
        confere "$j" 'd["tela"]==[1280,800] and any("konsole" in x["classe"] and x["normal"] and x["plataforma"]=="wayland" for x in d["janelas"])' "o KWin conta as janelas"
        id="$(python3 -c 'import json,sys; print(next(x["id"] for x in json.loads(sys.argv[1])["janelas"] if "konsole" in x["classe"]))' "$j")"
        ajudante janela "$U" "$id" geometria 40 50 700 500 >/dev/null
        for _ in $(seq 10); do sleep 2; j="$(ajudante janelas "$U")"; case "$j" in *'"l": 700'*) break ;; esac; done
        echo "$j"
        confere "$j" 'any((x["x"],x["y"],x["l"],x["a"])==(40,50,700,500) for x in d["janelas"])' "a janela mudou de tamanho"
        ajudante janela "$U" "$id" fechar >/dev/null || true
        wait; echo "ok: fechar o Konsole encerrou o KWin" ;;
    menu)
        montar; trap desmontar EXIT; preparar_usuario
        dentro env K38_DIRETO=1 python3 /var/tmp/k38/desktop.py preparar-arquivos "$U"
        ajudante registrar-acoes ligar
        sessao dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24' bash -c \
            'env QT_QPA_PLATFORM=xcb QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 XDG_CURRENT_DESKTOP=KDE dolphin --new-window "$HOME/k38-tipos"' > "$D/dolphin.log" 2>&1 &
        espera 60 pgrep -u "$ID" -x dolphin; sleep 8
        export X="K38_ENTRADA=xdotool K38_SEM_KWIN=1 DISPLAY=$(tr '\0' '\n' < "/proc/$(pgrep -u "$ID" -x dolphin | head -1)/environ" | sed -n 's/^DISPLAY=//p')"
        X="$X XAUTHORITY=$(tr '\0' '\n' < "/proc/$(pgrep -u "$ID" -x dolphin | head -1)/environ" | sed -n 's/^XAUTHORITY=//p')"
        ajudante acessibilidade "$U"
        for a in robo.urdf gravacao.mcap notas.txt pasta-comum; do echo "== $a"; ajudante menu "$U" "$a"; done
        if [ $# -ge 2 ]; then echo "== acionar $1: $2"; ajudante menu "$U" "$1" "$2"; sleep 4; ajudante registrar-acoes ler; fi
        ajudante registrar-acoes desligar ;;
    entrada)
        montar; trap desmontar EXIT; preparar_usuario
        dentro python3 - <<'PY'
import glob, os, select, struct, sys, time
sys.path.insert(0, "/var/tmp/k38")
import desktop
e = desktop.Entrada((1280, 800))
nos = {}
for d in glob.glob("/sys/class/input/event*"):
    nome = open(d + "/device/name").read().strip()
    if nome.startswith("K38 "):
        nos[nome[4:]] = os.open("/dev/input/" + os.path.basename(d), os.O_RDONLY | os.O_NONBLOCK)
assert set(nos) == {"mouse", "teclado"}, nos
e.clicar(640, 400, "dir"); e.rodar_roda(640, 400, -2); e.tecla("enter")
lidos = {}
for nome, fd in nos.items():
    dados = os.read(fd, 24 * 500)
    lidos[nome] = [struct.unpack("llHHi", dados[i:i + 24])[2:] for i in range(0, len(dados), 24)]
print(lidos)
m = lidos["mouse"]
assert (1, 0x111, 1) in m and (1, 0x111, 0) in m and m.count((2, 8, -1)) == 2
assert any(t == 3 and c == 0 and abs(v / 65535 * 1279 - 640) < 1 for t, c, v in m)
assert [x for x in lidos["teclado"] if x[0] == 1] == [(1, 28, 1), (1, 28, 0)]
e.fechar()
print("ok: mouse e teclado virtuais")
PY
        ;;
    discos)
        # direto na forja, que tem udisks de pé; as ferramentas que faltam vêm dos pacotes, sem instalar
        F="$D/ferramentas"; mkdir -p "$F/deb"
        ( cd "$F/deb"; for p in hfsprogs f2fs-tools udftools apfsprogs libfsapfs-utils libfsapfs1t64 xfsprogs btrfs-progs exfatprogs ntfs-3g dosfstools cryptsetup-bin rclone; do
            ls "$p"_*.deb >/dev/null 2>&1 || apt-get download -qq "$p" 2>/dev/null || echo "sem pacote $p"; done
          for d in ./*.deb; do dpkg -x "$d" "$F"; done )
        export PATH="$F/usr/sbin:$F/usr/bin:$F/sbin:$F/bin:$PATH" K38_DIRETO=1 PYTHONDONTWRITEBYTECODE=1
        LD_LIBRARY_PATH="$(find "$F" -name '*.so*' -printf '%h\n' | sort -u | paste -sd:)"; export LD_LIBRARY_PATH
        for t in ntfs exfat fat hfs+ ext4 btrfs xfs f2fs udf; do printf '%-10s ' "$t"; python3 lab/vbox/na-vm/discos.py fs "$t" root || true; done
        for t in luks bitlocker apfs; do printf '%-10s ' "$t"; python3 lab/vbox/na-vm/discos.py "$t" root || true; done
        python3 lab/vbox/na-vm/discos.py limpar ;;
    rede)
        montar; trap desmontar EXIT; preparar_usuario
        # não há systemd no chroot: estes dois fazem o que o discos.py pede dele
        C="$T/opt/k38-falsos"; mkdir -p "$C"
        cat > "$C/systemd-run" <<'S'
#!/bin/bash
u=x; while [[ "${1:-}" == --* ]]; do case "$1" in --unit=*) u="${1#*=}" ;; --setenv=*) export "${1#*=}" ;; esac; shift; done
setsid "$@" >"/run/$u.log" 2>&1 </dev/null & echo $! >"/run/$u.pid"
S
        cat > "$C/systemctl" <<'S'
#!/bin/bash
p="$(cat "/run/$2.pid" 2>/dev/null)"
case "$1" in stop) [ -n "$p" ] && kill -- "-$p"; rm -f "/run/$2.pid"; true ;; is-active) [ -n "$p" ] && kill -0 "$p" ;; esac
S
        printf '#!/bin/bash\ntail -8 "/run/$2.log"\n' > "$C/journalctl"
        chmod +x "$C"/*
        for t in ${REDE:-smb sftp ftp webdav}; do printf '%-7s ' "$t"
            dentro env PATH=/opt/k38-falsos:/usr/sbin:/usr/bin:/sbin:/bin K38_DIRETO=1 QT_QPA_PLATFORM=offscreen \
                python3 /var/tmp/k38/discos.py rede "$t" "$U" || true; done ;;
    apagar)
        desmontar
        grep -q " $D/" /proc/mounts && { echo "ainda há coisa montada em $D" >&2; exit 1; }
        rm -rf --one-file-system "$D"; echo "apagado: $D" ;;
    *) echo "ação desconhecida: $acao" >&2; exit 2 ;;
esac
