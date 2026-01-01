#!/bin/bash
# instalar.sh de verdade (ADR 0039): um Ubuntu 26.04 com os pacotes do Kubuntu vira GROS Lite. SEM disco real.
#
#   sudo tests/instalar-chroot.sh [chroot-base]          (ou: sudo make fumaca-converter; horas e ~5 GB de download)
#
# 1. disco btrfs num ARQUIVO, com os subvolumes que o instalador do Kubuntu cria (@ e @home; sem o @snapshots do GROS);
# 2. kubuntu-desktop, snapd, modemmanager, brltty e o Firefox de transição, instalados do Ubuntu;
# 3. instalar.sh a partir de um repositório do tools/repo-apt.sh --sem-assinatura: --simular (Lite, Lite com placa
#    NVIDIA e, com dist/ros e dist/extras, Full), a conversão, e a segunda rodada, que não pode mudar nada;
# 4. o Firefox da Mozilla abre com o perfil que era do snap;
# 5. snapshots nesse layout: primeiro boot, desfazer uma instalação, o que não funciona, e desfazer a conversão inteira;
# 6. o caminho do repositório público, assinado por uma chave de TESTE e servido em 127.0.0.1.
# Não prova: boot, sessão gráfica e snapd rodando (o "snap" daqui é de mentira). Isso é do lab/vbox/caso-fase1.py.
#
# GROS_TESTE_TRAB (padrão /srv/gros-lab/instalar-chroot) · GROS_TESTE_MANTER=1 guarda o disco: a rodada seguinte
# reaproveita o Kubuntu pronto; com GROS_TESTE_SO_KUBUNTU=1 também, só o prepara. No fim desmonta, mata o que rodou no chroot e solta o loop.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_TESTE_TRAB:-/srv/gros-lab/instalar-chroot}"
MANTER="${GROS_TESTE_MANTER:-0}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$TRAB" in /|/srv|/srv/gros-lab|"") echo "diretório de trabalho perigoso: '$TRAB'" >&2; exit 1 ;; esac
compgen -G "$RAIZ/dist/gros-lite_*.deb" >/dev/null || { echo "rode 'make deb' antes" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base em $BASE (o 'make fumaca' cria)" >&2; exit 1; }

IMG="$TRAB/disco.img"; TOPO="$TRAB/topo"; A="$TRAB/alvo"; T="$TRAB/tmp"
LOOP=""; SERVIDOR=""
montagens() { findmnt -rn -o TARGET | grep -E "^($A|$TOPO)(/|$)" | sort -r || true; }
matar_chroot() {
    local p r
    for p in /proc/[0-9]*; do
        r="$(readlink "$p/root" 2>/dev/null || true)"
        case "$r" in "$A"|"$A"/*) kill -9 "${p#/proc/}" 2>/dev/null || true ;; esac
    done
}
desmontar() { local m; matar_chroot; sleep 1; for m in $(montagens); do umount -l "$m" 2>/dev/null || true; done; }
limpar() {
    set +e
    [ -z "$SERVIDOR" ] || kill "$SERVIDOR" 2>/dev/null
    desmontar
    [ -z "$LOOP" ] || losetup -d "$LOOP"
    if [ -n "$(montagens)" ]; then echo "AVISO: ficou montado: $(montagens)"; return; fi
    rm -rf --one-file-system "$T" "$A" "$TOPO"
    [ "$MANTER" = 1 ] || rm -rf --one-file-system "$TRAB"
}
trap limpar EXIT
mkdir -p "$TRAB"; desmontar
rm -rf --one-file-system "$T"; mkdir -p "$TOPO" "$A" "$T"

falhas=0; total=0
ok()    { total=$((total + 1)); echo "  ok    $*"; }
falha() { total=$((total + 1)); echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
etapa() { printf '\n>> [%s] %s\n' "$(date +%H:%M:%S)" "$*"; }
dentro() { chroot "$A" /usr/bin/env -i HOME=/root PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
tem() { dentro dpkg-query -W -f='${db:Status-Abbrev}' "$1" 2>/dev/null | grep -q '^ii'; }
nao() { ! "$@"; }
instalar() { dentro env SUDO_USER=ana "$@" < /dev/null 2>&1 | tee "$T/saida" | sed 's/^/   | /'; return "${PIPESTATUS[0]}"; }
confere_instalar() { local d="$1"; shift; if instalar "$@"; then ok "$d"; else falha "$d"; fi; }      # mostra a saída
retrato() {      # tudo que a segunda rodada não pode mudar
    dentro dpkg-query -W -f='${db:Status-Abbrev} ${Package} ${Version}\n'
    dentro apt-mark showmanual | sort
    dentro id ana
    ( cd "$A" && find etc home/ana usr/share/keyrings var/lib/gros -xdev -type f ! -path 'etc/.git/*' ! -path '*/.cache/*' -print0 2>/dev/null | sort -z | xargs -0 md5sum ) || true
    find "$A/etc" -xdev -type l -printf '%p -> %l\n' | sort
}
montar() {       # o @ e o @home, como o fstab do Kubuntu, e o que um chroot precisa
    mount -o subvol=@,noatime "$LOOP" "$A"; mount -o subvol=@home,noatime "$LOOP" "$A/home"
    mount -t proc proc "$A/proc"; mount -t sysfs sys "$A/sys"
    # /dev próprio, nunca o da forja: pós-instalação que mexa em /dev/null aqui dentro não atrapalha ninguém
    mount -t tmpfs -o mode=0755 tmpfs "$A/dev"; mkdir -p "$A"/dev/{pts,shm,disk/by-uuid}
    cp -a /dev/{null,zero,full,random,urandom,tty} "$LOOP" "$A/dev/"
    ln -s /proc/self/fd "$A/dev/fd"; ln -s fd/0 "$A/dev/stdin"; ln -s fd/1 "$A/dev/stdout"; ln -s fd/2 "$A/dev/stderr"
    ln -s pts/ptmx "$A/dev/ptmx"; ln -s "../../${LOOP#/dev/}" "$A/dev/disk/by-uuid/$(blkid -s UUID -o value "$LOOP")"
    mount -t devpts -o newinstance,ptmxmode=0666 devpts "$A/dev/pts"
    mount -t tmpfs tmpfs "$A/run"
    printf '#!/bin/sh\nexit 101\n' > "$A/usr/sbin/policy-rc.d"; chmod +x "$A/usr/sbin/policy-rc.d"
    rm -f "$A/etc/resolv.conf"; cp -L /etc/resolv.conf "$A/etc/resolv.conf"
}

# ---------------------------------------------------------------- 1 e 2. o Kubuntu
if [ ! -e "$TRAB/kubuntu.pronto" ]; then
    etapa "disco em arquivo e um Kubuntu 26.04 (demora)"
    rm -f "$IMG"; truncate -s 60G "$IMG"
    LOOP="$(losetup -f --show "$IMG")"
    mkfs.btrfs -q -f -L KUBUNTU-TESTE "$LOOP"
    mount "$LOOP" "$TOPO"; btrfs subvolume create "$TOPO/@" >/dev/null; btrfs subvolume create "$TOPO/@home" >/dev/null
    mkdir "$TOPO/@/home"; cp -a "$BASE/." "$TOPO/@/"
    UUID="$(blkid -s UUID -o value "$LOOP")"
    printf 'UUID=%s / btrfs subvol=/@,defaults 0 0\nUUID=%s /home btrfs subvol=/@home,defaults 0 0\n' "$UUID" "$UUID" > "$TOPO/@/etc/fstab"
    printf 'deb http://archive.ubuntu.com/ubuntu %s main universe restricted multiverse\n' resolute resolute-updates > "$TOPO/@/etc/apt/sources.list"
    echo 'deb http://security.ubuntu.com/ubuntu resolute-security main universe restricted multiverse' >> "$TOPO/@/etc/apt/sources.list"
    montar
    dentro apt-get update -qq
    dentro apt-get install -y -q -o Dpkg::Options::=--force-unsafe-io kubuntu-desktop snapd plasma-discover-backend-snap modemmanager \
        brltty firefox thunderbird linux-image-virtual sudo > "$TRAB/kubuntu.log" 2>&1 || { tail -30 "$TRAB/kubuntu.log"; exit 1; }
    dentro apt-get clean
    dentro useradd -m -s /bin/bash -G sudo ana
    chmod 0750 "$A/home/ana"                # como o Ubuntu cria: o _apt não entra
    desmontar; mount "$LOOP" "$TOPO"
    btrfs subvolume snapshot -r "$TOPO/@" "$TOPO/@kubuntu" >/dev/null; btrfs subvolume snapshot -r "$TOPO/@home" "$TOPO/@kubuntu-home" >/dev/null
    umount "$TOPO"; touch "$TRAB/kubuntu.pronto"
    [ "${GROS_TESTE_SO_KUBUNTU:-0}" = 0 ] || { MANTER=1; echo "Kubuntu pronto em $IMG"; exit 0; }
else
    LOOP="$(losetup -f --show "$IMG")"
fi
mount -o subvolid=5 "$LOOP" "$TOPO"
btrfs subvolume list -o "$TOPO/@" | awk '{print $NF}' | sort -r | while read -r s; do btrfs subvolume delete "$TOPO/$s" >/dev/null; done
for s in "" home; do
    btrfs subvolume delete "$TOPO/@$s" >/dev/null
    btrfs subvolume snapshot "$TOPO/@kubuntu${s:+-$s}" "$TOPO/@$s" >/dev/null
done
umount "$TOPO"; montar

etapa "o ponto de partida"
for p in kubuntu-desktop snapd plasma-discover-backend-snap modemmanager brltty firefox thunderbird; do confere "tem $p" tem "$p"; done
confere "Firefox é o atalho para snap" dentro sh -c "dpkg-query -W -f='\${Version}' firefox | grep -q ':1snap1-'"
dentro dpkg-query -W -f='${Package}\n' | sort > "$T/pacotes-kubuntu"
echo "   $(wc -l < "$T/pacotes-kubuntu") pacotes, $(du -shx "$A" | cut -f1)"
# snap de mentira (não há snapd rodando num chroot): lista e apaga como o de verdade, inclusive os dados da pessoa
mkdir -p "$A/usr/local/bin" "$A/opt/snaps"; touch "$A/opt/snaps/firefox" "$A/opt/snaps/core24"
cat > "$A/usr/local/bin/snap" <<'EOF'
#!/bin/sh
case "$1" in
    list) [ -n "$(ls /opt/snaps)" ] || exit 0
          echo "Name Version Rev Tracking Publisher Notes"
          for s in $(ls /opt/snaps); do n=-; [ "$s" = core24 ] && n=base; echo "$s 1 1 latest x $n"; done ;;
    remove) for s in "$@"; do :; done
          if [ "$s" = core24 ] && [ -e /opt/snaps/firefox ]; then echo "error: em uso" >&2; exit 1; fi
          rm -rf "/opt/snaps/$s" "/home/ana/snap/$s" ;;
esac
EOF
chmod +x "$A/usr/local/bin/snap"
P="$A/home/ana/snap/firefox/common/.mozilla/firefox"; mkdir -p "$P/abcd1234.default"
printf '[Install0123456789ABCDEF]\nDefault=abcd1234.default\nLocked=1\n\n[Profile0]\nName=default\nIsRelative=1\nPath=abcd1234.default\nDefault=1\n\n[General]\nStartWithLastProfile=1\nVersion=2\n' > "$P/profiles.ini"
echo 'user_pref("gros.teste.perfil", "do snap");' > "$P/abcd1234.default/prefs.js"
mkdir -p "$A/home/ana/.config"; printf '[kwin]\nOverview=Meta+W,Meta+W,Visão geral\n' > "$A/home/ana/.config/kglobalshortcutsrc"
dentro chown -R ana:ana /home/ana

etapa "repositório de laboratório e o instalar.sh na pasta da pessoa"
git -c safe.directory="$RAIZ" -C "$RAIZ" archive --prefix=gros-os/ HEAD | tar -x -C "$A/home/ana"
incluir=(); completo=0
if compgen -G "$RAIZ/dist/ros/*.deb" >/dev/null && compgen -G "$RAIZ/dist/extras/*.deb" >/dev/null; then incluir=(--incluir "ros,extras"); completo=1; fi
"$RAIZ/tools/repo-apt.sh" --sem-assinatura --saida "$A/home/ana/apt" "${incluir[@]}" | sed 's/^/   /'
dentro chown -R ana:ana /home/ana/gros-os /home/ana/apt
I=/home/ana/gros-os/instalar.sh; DO_REPO=(--repo /home/ana/apt)

# ---------------------------------------------------------------- 3. simular, converter, repetir
etapa "--simular não muda nada"
retrato > "$T/antes"
confere_instalar "Lite: simula" "$I" lite "${DO_REPO[@]}" --simular
confere "Lite: diz que o kubuntu-desktop e o snapd saem" sh -c "grep 'saem:' '$T/saida' | grep kubuntu-desktop | grep -q snapd"
d="$A/tmp/sysfalso/bus/pci/devices/0000:01:00.0"; mkdir -p "$d"
echo 0x10de > "$d/vendor"; echo 0x1f82 > "$d/device"; echo 0x030000 > "$d/class"
confere_instalar "Lite com uma GTX 1650: simula" env GROS_SYS=/tmp/sysfalso "$I" lite "${DO_REPO[@]}" --simular
confere "e entra o driver assinado, sem dkms" grep -q 'entra o gros-hw-nvidia' "$T/saida"
if [ "$completo" = 1 ]; then confere_instalar "Full: simula" "$I" full "${DO_REPO[@]}" --simular; else echo "   (Full não simulada: faltam dist/ros e dist/extras)"; fi
retrato > "$T/depois"
confere "pacotes, /etc e pasta pessoal iguais" diff "$T/antes" "$T/depois"
diff "$T/antes" "$T/depois" | head -20 || true

etapa "a conversão"
inicio=$SECONDS
if instalar "$I" lite "${DO_REPO[@]}" --sim; then ok "terminou sem erro em $(((SECONDS - inicio) / 60)) min"; else
    falha "instalar.sh saiu com erro"; tail -60 "$A/var/log/gros/instalar-apt.log" || true; exit 1; fi
for p in snapd modemmanager brltty plasma-discover-backend-snap thunderbird dkms; do confere "sem $p" nao tem "$p"; done
for p in gros-lite gros-core gros-desktop gros-agent gros-hw gros-repos claude-code ros-lyrical-desktop; do confere "com $p" tem "$p"; done
confere "sem gros-hw-nvidia (não há placa)" nao tem gros-hw-nvidia
confere "apt-get check limpo" dentro apt-get check
confere "dpkg --audit vazio" sh -c "[ -z \"\$(chroot '$A' dpkg --audit)\" ]"
confere "nenhum resto de configuração do que saiu" sh -c "! chroot '$A' dpkg-query -W -f='\${db:Status-Abbrev} \${Package}\n' | grep -E '^rc (snapd|modemmanager|brltty) *$'"
dentro apt-get -s autoremove | awk '$1 == "Remv" {print $2}' | sort > "$T/orfaos"
confere "apt autoremove não levaria nada do Kubuntu" sh -c "[ -z \"\$(comm -12 '$T/orfaos' '$T/pacotes-kubuntu' | grep -v '^linux-')\" ]"
comm -12 "$T/orfaos" "$T/pacotes-kubuntu" | head | sed 's/^/   levaria: /'
dentro dpkg-query -W -f='${Package}\n' | sort > "$T/pacotes-gros"
echo "   saíram do Kubuntu: $(comm -23 "$T/pacotes-kubuntu" "$T/pacotes-gros" | tr '\n' ' ')"
echo "   $(wc -l < "$T/pacotes-gros") pacotes, $(du -shx --exclude=.snapshots "$A" | cut -f1)"
confere "ana nos 5 grupos" sh -c "[ \"\$(chroot '$A' id -nG ana | tr ' ' '\n' | grep -cxE 'dialout|plugdev|video|render|kvm')\" = 5 ]"
confere "atalho dela ficou e o do GROS entrou" sh -c "grep -q 'Overview=Meta+W' '$A/home/ana/.config/kglobalshortcutsrc' && grep -q '_launch=Meta+R' '$A/home/ana/.config/kglobalshortcutsrc'"
confere "e o arquivo é dela" sh -c "[ \"\$(stat -c %U:%G '$A/home/ana/.config/kglobalshortcutsrc')\" = \"\$(stat -c %U:%G '$A/home/ana')\" ]"
confere "agente no nível 3, o de fábrica" grep -qx 3 "$A/etc/gros/agent.level"
confere "Remote Control ligado de fábrica" test -L "$A/etc/systemd/user/default.target.wants/gros-remote.service"
confere "Flathub cadastrado" dentro sh -c "flatpak remotes --system | grep -q flathub"
confere "a fonte sem assinatura saiu" sh -c "! grep -rq 'Trusted: yes' '$A/etc/apt/sources.list.d/'"
confere "apt update sem aviso nem erro" sh -c "! chroot '$A' apt-get update 2>&1 | grep -E '^(W|E):'"
confere "primeiro boot do GROS está armado" sh -c "[ ! -e '$A/var/lib/gros/primeiro-boot.feito' ]"
dentro gros doctor | sed 's/^/   /' || true

etapa "a segunda rodada não muda nada"
retrato > "$T/antes"
confere_instalar "termina sem erro e sem perguntar" "$I" lite "${DO_REPO[@]}"
confere "e diz que nada mudou" grep -q 'nada mudou' "$T/saida"
retrato > "$T/depois"
confere "pacotes, /etc e pasta pessoal iguais" diff "$T/antes" "$T/depois"
diff "$T/antes" "$T/depois" | head -20 || true

# ---------------------------------------------------------------- 4. Firefox
etapa "o Firefox da Mozilla abre o perfil que era do snap"
confere "Firefox não é mais o atalho" dentro sh -c "! dpkg-query -W -f='\${Version}' firefox | grep -q snap"
dentro runuser -u ana -- env HOME=/home/ana timeout 120 firefox --headless --screenshot /tmp/firefox.png about:blank > "$T/firefox.log" 2>&1 || tail -5 "$T/firefox.log"
F="$A/home/ana/.mozilla/firefox"
sed 's/^/   /' "$F/profiles.ini"
confere "usou o perfil antigo" sh -c "[ -e '$F/abcd1234.default/compatibility.ini' ] && grep -q 'do snap' '$F/abcd1234.default/prefs.js'"
confere "e não criou outro" sh -c "[ \"\$(grep -c '^\[Profile' '$F/profiles.ini')\" = 1 ]"

# ---------------------------------------------------------------- 5. snapshots sem os subvolumes do GROS
etapa "snapshots no layout do Kubuntu (sem @snapshots)"
dentro /usr/lib/gros/primeiro-boot | sed 's/^/   /'
snaps() { dentro snapper --no-dbus -c root list --columns number,type,description; }
snaps | sed 's/^/   /'
CONV="$(snaps | awk -F'|' '/antes de virar GROS/ {gsub(/ /, "", $1); print $1}')"
confere "há o snapshot de antes da conversão ($CONV)" test -n "$CONV"
confere "primeiro boot fez o dele" sh -c "chroot '$A' snapper --no-dbus -c root list | grep -q 'GROS recém-instalado'"
dentro sh -c 'test -s /etc/machine-id || dbus-uuidgen > /etc/machine-id'
mkdir -p "$A/run/dbus"; dentro dbus-daemon --system --fork; sleep 1
confere "pacote de teste ainda não está" nao tem sl
dentro apt-get install -y -q sl > "$T/sl.log" 2>&1
par="$(snaps | awk -F'|' '$2 ~ /post/ && /install -y -q sl/ {gsub(/ /, "", $1); print $1}' | tail -1)"
confere "o apt criou o par antes/depois" test -n "$par"
confere "gros snapshot undo $((par - 1))..$par desfaz a instalação" dentro sh -c "gros snapshot undo $((par - 1))..$par && ! test -e /usr/games/sl"
confere "e o dpkg concorda" nao tem sl
dentro gros snapshot boot "$CONV" --auto > "$T/boot-n" 2>&1 && falha "gros snapshot boot N deveria recusar" || ok "gros snapshot boot N recusa"
sed 's/^/   /' "$T/boot-n"
confere "e explica o limite" grep -q 'não tem o subvolume @snapshots' "$T/boot-n"
mkdir -p "$A/boot/grub"; dentro grub-mkconfig -o /boot/grub/grub.cfg > "$T/mkconfig" 2>&1 || tail -3 "$T/mkconfig"
dentro /etc/grub.d/41_snapshots-btrfs > /dev/null 2>&1 || true
echo "   entradas de snapshot no menu do GRUB: $(grep -c "^submenu '" "$A/boot/grub/grub-btrfs.cfg" 2>/dev/null || true)"
grep "^submenu '" "$A/boot/grub/grub-btrfs.cfg" 2>/dev/null | head -3 | cut -c1-140 | sed 's/^/   /' || true
dentro gros snapshot boot 2>&1 | head -4 | sed 's/^/   /' || true

# ---------------------------------------------------------------- 6. repositório público, com chave de teste
etapa "sem --repo: o repositório público (chave de teste, 127.0.0.1)"
G="$T/git"; mkdir -p "$G" "$T/gpg"; chmod 700 "$T/gpg"
git -c safe.directory="$RAIZ" -C "$RAIZ" archive HEAD | tar -x -C "$G"
export GNUPGHOME="$T/gpg"
gpg --batch --quiet --passphrase '' --quick-gen-key 'GROS TESTE <teste@exemplo>' ed25519 sign 1y
FPR="$(gpg --batch --with-colons --list-keys | awk -F: '$1 == "fpr" {print $10; exit}')"
PORTA="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
gpg --batch --armor --export "$FPR" > "$G/packages/gros-archive-keyring/chave-publica.asc"
sed -i -e "s|^endereco = .*|endereco = http://127.0.0.1:$PORTA/apt|" -e 's/^ligado = .*/ligado = sim/' -e "s/^impressao_digital =.*/impressao_digital = $FPR/" "$G/distro.conf"
mkdir -p "$G/dist" "$T/www"
( cd "$G" && SOURCE_DATE_EPOCH="$(date +%s)" tools/build-deb.sh gros-archive-keyring ) > "$T/keyring.log" 2>&1 || tail -5 "$T/keyring.log"
for f in "$RAIZ"/dist/gros-*.deb; do [ -e "$G/dist/$(basename "$f")" ] || cp "$f" "$G/dist/"; done
GROS_APT_CHAVE="$FPR" "$G/tools/repo-apt.sh" --saida "$T/www/apt" | sed 's/^/   /'
( cd "$T/www" && exec python3 -m http.server --bind 127.0.0.1 "$PORTA" ) > /dev/null 2>&1 & SERVIDOR=$!
sleep 1
rm -rf "$A/home/ana/gros-publico"; mkdir "$A/home/ana/gros-publico"
( cd "$G" && tar -c instalar.sh distro.conf packages ) | tar -x -C "$A/home/ana/gros-publico"
confere_instalar "instala o gros-archive-keyring pela fonte assinada" /home/ana/gros-publico/instalar.sh lite --sim
confere "a fonte que fica é a do pacote" sh -c "[ \"\$(readlink '$A/etc/apt/sources.list.d/gros.sources')\" = /usr/share/gros/apt/gros.sources ] && ! test -e '$A/etc/apt/sources.list.d/instalador-gros.sources'"
confere "apt update aceita a assinatura" sh -c "! chroot '$A' apt-get update 2>&1 | grep -E '^(W|E|Err)'"
confere "e os gros-* vêm dela" dentro sh -c "apt-cache policy gros-lite | grep -q 127.0.0.1"
kill "$SERVIDOR"; SERVIDOR=""; gpgconf --kill all

# ---------------------------------------------------------------- 7. a conversão inteira para trás
etapa "desfazer a conversão inteira (snapper undochange $CONV..0)"
inicio=$SECONDS
dentro snapper --no-dbus -c root undochange "$CONV..0" > "$T/undo.log" 2>&1 || tail -5 "$T/undo.log"
echo "   levou $((SECONDS - inicio)) s"
dentro dpkg-query -W -f='${Package}\n' | sort > "$T/pacotes-voltou"
confere "os pacotes são os do Kubuntu de novo" sh -c "diff '$T/pacotes-kubuntu' '$T/pacotes-voltou' | grep -E '^[<>]' | grep -vE ' (snapper|btrfs-progs|gros-repos|lib(snapper|btrfs|boost).*)$' | sh -c '! grep .'"
diff "$T/pacotes-kubuntu" "$T/pacotes-voltou" | grep -E '^[<>]' | head -8 | sed 's/^/   /' || true
confere "apt-get check limpo" dentro apt-get check
confere "sem /opt/ros" sh -c "! test -e '$A/opt/ros/lyrical/bin/ros2'"

echo
if [ "$falhas" = 0 ]; then echo "INSTALAR: tudo certo ($total conferências)"; else echo "INSTALAR: $falhas de $total FALHARAM"; exit 1; fi
