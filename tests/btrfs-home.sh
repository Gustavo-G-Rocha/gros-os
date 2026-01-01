#!/bin/bash
# Pontos do agente num btrfs de verdade, em ARQUIVO (loop): o portão, a auditoria e o `gros changes undo` instalados.
#
#   sudo tests/btrfs-home.sh [chroot-base]          (ou: sudo make pontos)
#
# @, @home e @snapshots como o instalador faz, gros-core e gros-agent instalados, primeiro boot rodado. Prova: desfazer a ação
# A deixa a B; `rm -rf` de uma pasta do /home no nível 3 volta inteiro; quem não tem sudo não apaga ponto nenhum; 20 ações
# não expulsam os pares do apt; limpar-antigos. Aqui não há sessão do logind: a ana cria pelo sudo, e o caminho sem senha
# (polkit) é o tests/ponto-sem-senha.sh. Nunca toca em disco de verdade: o único dispositivo é o loop do arquivo.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_TESTE_TRAB:-/srv/gros-lab/btrfs-home}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
case "$TRAB" in /srv/gros-lab/?*) ;; *) echo "diretório de trabalho perigoso: '$TRAB'" >&2; exit 1 ;; esac
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base em $BASE" >&2; exit 1; }
ls "$RAIZ"/dist/gros-agent_*.deb "$RAIZ"/dist/gros-core_*.deb >/dev/null || { echo "rode 'make deb' antes" >&2; exit 1; }

IMG="$TRAB/disco.img"; A="$TRAB/alvo"; LOOP=""
limpar() {
    set +e
    for p in /proc/[0-9]*; do case "$(readlink "$p/root" 2>/dev/null)" in "$A"|"$A"/*) kill -9 "${p#/proc/}" 2>/dev/null ;; esac; done
    findmnt -rn -o TARGET | grep -E "^$TRAB/" | sort -r | while read -r x; do umount -l "$x"; done
    [ -n "$LOOP" ] && losetup -d "$LOOP"
    findmnt -rn -o TARGET | grep -qE "^$TRAB/" || rm -rf --one-file-system "$TRAB"
}
trap limpar EXIT
[ ! -e "$TRAB" ] || { echo "sobrou $TRAB de outra rodada: confira e apague" >&2; trap - EXIT; exit 1; }
mkdir -p "$A"

falhas=0
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then echo "  ok    $d"; else echo "  FALHA $d"; falhas=$((falhas + 1)); fi; }
etapa() { echo; echo ">> $*"; }
dentro() { chroot "$A" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
como() { local u="$1"; shift; dentro runuser -u "$u" -- env HOME="/home/$u" XDG_RUNTIME_DIR="/run/sessao-$u" CLAUDE_PROJECT_DIR=/var/lib/gros/agent/trabalho "$@"; }
no_terminal() { local u="$1" digita="$2"; shift 2; printf '%s\n' "$digita" | como "$u" script -qec "$*" /dev/null; }

etapa "disco em arquivo, layout e pacotes"
truncate -s 14G "$IMG"
LOOP="$(losetup -f --show "$IMG")"
mkfs.btrfs -q -f "$LOOP"
mount -o subvolid=5 "$LOOP" "$A"
for s in @ @home @snapshots @log @cache; do btrfs subvolume create "$A/$s" >/dev/null; done
umount "$A"
for par in "/ @" "/home @home" "/.snapshots @snapshots" "/var/log @log" "/var/cache @cache"; do
    set -- $par; mkdir -p "$A$1"; mount -o "subvol=$2,noatime,compress=zstd:1" "$LOOP" "$A$1"
done
cp -a "$BASE/." "$A/"
UUID="$(blkid -s UUID -o value "$LOOP")"
for par in "/ @" "/home @home" "/.snapshots @snapshots" "/var/log @log" "/var/cache @cache"; do
    set -- $par; echo "UUID=$UUID $1 btrfs subvol=$2,noatime 0 0"
done > "$A/etc/fstab"
mkdir -p /dev/disk/by-uuid; [ -e "/dev/disk/by-uuid/$UUID" ] || ln -s "$LOOP" "/dev/disk/by-uuid/$UUID"
mount -t proc proc "$A/proc"; mount -t sysfs sys "$A/sys"; mount --bind /dev "$A/dev"; mount --make-rslave "$A/dev"
mount -t devpts -o newinstance,ptmxmode=0666 devpts "$A/dev/pts"; mount -t tmpfs tmpfs "$A/run"
printf '#!/bin/sh\nexit 101\n' > "$A/usr/sbin/policy-rc.d"; chmod +x "$A/usr/sbin/policy-rc.d"
rm -f "$A/etc/resolv.conf"; cp -L /etc/resolv.conf "$A/etc/resolv.conf"
mkdir "$A/tmp/deb"; cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-agent_*.deb "$A/tmp/deb/"
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -q --no-install-recommends /tmp/deb/*.deb snapper btrfs-progs etckeeper sudo-rs dbus dbus-daemon dbus-system-bus-common' > "$TRAB/apt.log" 2>&1 \
    || { tail -30 "$TRAB/apt.log"; exit 1; }
for u in ana bia; do
    dentro useradd -m -s /bin/bash "$u"
    dentro install -d -o "$u" -m 700 "/run/sessao-$u"
done
echo 'ana ALL=(ALL) NOPASSWD: ALL' > "$A/etc/sudoers.d/teste"; chmod 440 "$A/etc/sudoers.d/teste"
echo 3 > "$A/etc/gros/agent.level"

etapa "primeiro boot"
dentro /usr/lib/gros/primeiro-boot | sed 's/^/   /'
dentro /usr/lib/gros/primeiro-boot > /dev/null
mkdir -p "$A/run/dbus"; dentro dbus-uuidgen --ensure=/etc/machine-id; dentro dbus-daemon --system --fork     # daqui em diante, pelo snapperd
C="$A/etc/snapper/configs/home"
for kv in 'SUBVOLUME="/home"' 'TIMELINE_CREATE="no"' 'NUMBER_LIMIT="2-12"' 'FREE_LIMIT="0.2"'; do confere "home: $kv" grep -qx "$kv" "$C"; done
confere "/home/.snapshots é subvolume e só o root entra" sh -c "btrfs subvolume show '$A/home/.snapshots' && [ \"\$(stat -c %a:%u '$A/home/.snapshots')\" = 750:0 ]"

# ---------------------------------------------------------------- uma ação do agente, do portão à auditoria
chamada() {   # chamada <hook> <id> <comando>
    python3 -c 'import json,sys; print(json.dumps({"session_id":"s1","cwd":"/home/ana","hook_event_name":"x","tool_name":"Bash","tool_use_id":sys.argv[1],"tool_input":{"command":sys.argv[2]},"tool_response":{"stdout":"","stderr":""}}))' "$2" "$3" \
        | como ana "/usr/lib/gros/agent/hooks/$1"
}
acao() {      # acao <id> <comando>: só roda se o portão deixou sozinho
    PORTAO="$(chamada portao-de-risco "$1" "$2")"
    echo "   $(echo "$PORTAO" | cut -c1-230)"
    case "$PORTAO" in *'"allow"'*) como ana sh -c "$2" ;; *) return 1 ;; esac
    chamada auditoria "$1" "$2" > /dev/null
}
fim_da_resposta() { echo '{"session_id":"s1","hook_event_name":"Stop"}' | como ana /usr/lib/gros/agent/hooks/resumo > "$TRAB/resumo"; }
id_de() {     # id da mudança cujo alvo tem este texto
    como ana gros changes list --json --origem agente -n 200 | python3 -c 'import json,sys; print(next(i["id"] for i in json.load(sys.stdin) if sys.argv[1] in str(i["detalhe"].get("alvo"))))' "$1"
}
retrato() { (cd "$A/home/ana" && find Documentos -printf '%p|%y|%m|%u|%s|%l\n' | sort && find Documentos -type f -print0 | sort -z | xargs -0 sha256sum); }

etapa "abertura da sessão"
echo '{"session_id":"s1","hook_event_name":"SessionStart","source":"startup"}' | como ana /usr/lib/gros/agent/hooks/ponto-da-sessao
for _ in $(seq 60); do [ -s "$A/run/sessao-ana/gros/ponto-da-sessao/s1.json" ] && break; sleep 0.5; done
echo "   $(cat "$A/run/sessao-ana/gros/ponto-da-sessao/s1.json")"
confere "o ponto da sessão é da raiz e do /home" grep -qE '"raiz": [0-9]+, "home": [0-9]+' "$A/run/sessao-ana/gros/ponto-da-sessao/s1.json"

etapa "ação A e ação B na raiz: desfazer A deixa B"
echo antes > "$A/opt/antigo"
acao a 'echo A | sudo tee /opt/a /opt/antigo >/dev/null; sudo rm -f /usr/bin/wall'
sleep 21
acao b 'echo B | sudo tee /opt/b >/dev/null; echo B | sudo tee /etc/b >/dev/null'
fim_da_resposta
dentro snapper -c root list --columns number,type,pre-number,cleanup,description | sed 's/^/   /'
IDA="$(id_de /opt/antigo)"
no_terminal ana SIM gros changes undo "$IDA" > "$TRAB/undo-a" || true
sed 's/^/   | /' "$TRAB/undo-a"
confere "A voltou: o arquivo novo sumiu, o mudado voltou, o apagado reapareceu" sh -c "! test -e '$A/opt/a' && grep -qx antes '$A/opt/antigo'"
confere "B ficou" sh -c "grep -qx B '$A/opt/b' && grep -qx B '$A/etc/b'"
confere "a lista do undo só tinha os arquivos da ação" sh -c "! grep -q '/opt/b' '$TRAB/undo-a'"

etapa "rm -rf de uma pasta do /home no nível 3, pelo portão"
como ana sh -c 'cd; mkdir -p "Documentos/fotos do robô/dentro"; echo oi > "Documentos/fotos do robô/a b.txt"; head -c 3000000 /dev/urandom > Documentos/grande.bin
    ln -s ../fora Documentos/link; chmod 600 Documentos/grande.bin; echo fica > nota.md'
retrato > "$TRAB/antes"
sleep 21
acao c 'rm -rf ~/Documentos'
confere "o portão disse que o ponto é do /home" sh -c "echo '$PORTAO' | grep -q 'do /home'"
confere "a pasta foi apagada mesmo" sh -c "! test -e '$A/home/ana/Documentos'"
como ana sh -c 'echo depois > ~/novo.md'
fim_da_resposta
no_terminal ana SIM gros changes undo "$(id_de 'rm -rf ~/Documentos')" > "$TRAB/undo-c" || true
sed 's/^/   | /' "$TRAB/undo-c"
retrato > "$TRAB/depois" || true
confere "gros changes undo devolveu a pasta inteira (conteúdo, dono, permissão, link)" cmp "$TRAB/antes" "$TRAB/depois"
confere "o que veio depois ficou" grep -qx depois "$A/home/ana/novo.md"
confere "o resumo diz como voltar ao começo da sessão" grep -q 'começo da sessão: gros snapshot undo\|No /home: gros snapshot undo' "$TRAB/resumo"

etapa "voltar uma pasta ao começo da sessão (gros snapshot undo <n> <pasta>)"
N="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["home"])' "$A/run/sessao-ana/gros/ponto-da-sessao/s1.json")"
como ana sh -c 'gros snapshot undo '"$N"' ~/novo.md' | sed 's/^/   /'
confere "só o arquivo pedido voltou" sh -c "! test -e '$A/home/ana/novo.md' && test -e '$A/home/ana/nota.md'"

etapa "o que nenhum ponto cobre pergunta"
mkdir -p "$A/media/pen"; mount -t tmpfs tmpfs "$A/media/pen"; umount "$A/media/pen"
truncate -s 64M "$TRAB/pen.img"; mkfs.ext4 -q "$TRAB/pen.img"; mount -o loop "$TRAB/pen.img" "$A/media/pen"
confere "rm -rf num pendrive: ask" sh -c "! echo '$(chamada portao-de-risco d 'rm -rf /media/pen/fotos')' | grep -q '\"allow\"'"
confere "sudo rm no /var/log (outro subvolume): ask" sh -c "! echo '$(chamada portao-de-risco e 'sudo rm -f /var/log/x.log')' | grep -q '\"allow\"'"
umount "$A/media/pen"

etapa "quem não tem sudo não apaga nem lê ponto nenhum"
confere "snapper delete recusado"            sh -c "! chroot '$A' runuser -u bia -- snapper -c home delete 1"
confere "o ajudante não roda sem ser root"   sh -c "! chroot '$A' runuser -u bia -- /usr/lib/gros/agent/snapshot-criar unico raiz x"
confere "/.snapshots e /home/.snapshots fechados" sh -c "! chroot '$A' runuser -u bia -- ls /.snapshots && ! chroot '$A' runuser -u bia -- ls /home/.snapshots"
confere "bia não fecha um ponto da ana"      sh -c "! chroot '$A' env SUDO_UID=$(dentro id -u bia) /usr/lib/gros/agent/snapshot-criar post home 2 x"

esquece_datas() { for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$A" ] && grep -q snapperd "$p/comm" && kill "${p#/proc/}"; done; sleep 1; }
etapa "20 ações não expulsam os pares do apt"
sn() { dentro snapper -c root "$@"; }
for i in $(seq 10); do
    P="$(sn create --print-number --type pre --cleanup-algorithm number --userdata origem=apt --description "apt $i")"
    sn create --type post --pre-number "$P" --cleanup-algorithm number --userdata origem=apt --description "apt $i"
done
APT="$(grep -l '<value>apt</value>' "$A"/.snapshots/*/info.xml | wc -l)"
UIDA="$(dentro id -u ana)"
for i in $(seq 20); do
    P="$(dentro env SUDO_UID="$UIDA" /usr/lib/gros/agent/snapshot-criar pre raiz "ação $i")"
    echo "$i" > "$A/opt/acao-$i"
    dentro env SUDO_UID="$UIDA" /usr/lib/gros/agent/snapshot-criar post raiz "$P" "ação $i" > /dev/null
done
sed -i -E "s|<date>.*</date>|<date>$(date -u -d '2 hours ago' '+%F %T')</date>|" "$A"/.snapshots/*/info.xml
esquece_datas        # o snapperd guarda a lista na memória
echo "   antes da limpeza: $(ls "$A/.snapshots" | wc -l) snapshots, $APT do apt"
sn cleanup number; dentro /usr/lib/gros/agent/snapshot-limpeza | sed 's/^/   /'
echo "   depois: $(ls "$A/.snapshots" | wc -l)"
confere "os 20 snapshots do apt continuam"   test "$(grep -l '<value>apt</value>' "$A"/.snapshots/*/info.xml | wc -l)" = 20
confere "ficaram 10 pares do agente"         test "$(grep -l '<value>post</value>' "$A"/.snapshots/*/info.xml | wc -l)" = 10

etapa "custo de disco"
usado() { sync; btrfs filesystem sync "$A"; btrfs filesystem usage -b "$A" | awk '/^ +Used:/ {print $2; exit}'; }
U0="$(usado)"; T0="$(date +%s%N)"
for i in $(seq 50); do sn create --cleanup-algorithm number --description custo > /dev/null; done
T1="$(date +%s%N)"; U1="$(usado)"
echo "   50 pontos sem mudança no meio: $(( (U1 - U0) / 1024 )) KiB, $(( (T1 - T0) / 50000000 )) ms cada"
head -c 200M /dev/urandom > "$A/home/ana/video.bin"; U2="$(usado)"
H="$(dentro env SUDO_UID="$UIDA" /usr/lib/gros/agent/snapshot-criar unico home custo)"
rm "$A/home/ana/video.bin"; U3="$(usado)"
dentro snapper -c home delete --sync "$H"; btrfs subvolume sync "$A/home" > /dev/null; U4="$(usado)"
echo "   200 MiB apagados do /home: com o ponto devolvem $(( (U2 - U3) / 1048576 )) MiB; depois que ele sai, $(( (U2 - U4) / 1048576 )) MiB"

etapa "doctor e limpar-antigos"
mkdir -p "$TRAB/topo"; mount -o subvolid=5 "$LOOP" "$TRAB/topo"
mkdir "$TRAB/topo/@gros-antigos"; btrfs subvolume snapshot "$TRAB/topo/@" "$TRAB/topo/@gros-antigos/@-20261120-102231" > /dev/null
btrfs subvolume create "$TRAB/topo/@gros-antigos/@-20261120-102231/var/lib/portables-teste" > /dev/null
dentro gros doctor > "$TRAB/doctor" || true
grep -E "snapshots|raízes" "$TRAB/doctor" | sed 's/^/   /'
confere "doctor conta e diz a data da raiz guardada" sh -c "grep -q 'snapshots da raiz .*o mais antigo é o' '$TRAB/doctor' && grep -q '20/11/2026 10:22' '$TRAB/doctor'"
confere "limpar-antigos sem terminal recusa"         sh -c "! chroot '$A' gros snapshot limpar-antigos < /dev/null"
printf 'nao\n' | dentro script -qec 'gros snapshot limpar-antigos' /dev/null > /dev/null || true
confere "sem SIM nada sai"                           test -d "$TRAB/topo/@gros-antigos/@-20261120-102231/etc"
printf 'SIM\n' | dentro script -qec 'gros snapshot limpar-antigos' /dev/null | sed 's/^/   | /'
confere "com SIM a raiz antiga sai, e a de agora fica" sh -c "! test -e '$TRAB/topo/@gros-antigos/@-20261120-102231' && test -d '$TRAB/topo/@/etc'"
umount "$TRAB/topo"

echo
if [ "$falhas" -eq 0 ]; then echo "PONTOS: tudo certo"; else echo "PONTOS: $falhas falha(s)"; exit 1; fi
