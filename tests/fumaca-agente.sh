#!/bin/bash
# Fumaça do gros-agent (ADR 0012): instala gros-core, gros-theme e gros-agent num Ubuntu 26.04 limpo (chroot)
# e confere o que só dá para conferir instalado: arquivos e permissões, systemd-analyze verify das units,
# polkit e .desktop válidos, o registro do root com dono e permissão de verdade, hooks e rotinas com o
# Python do 26.04, emergência, perfil do plano e remoção.
# NÃO testa: systemd vivo (timers disparando, socket ativado pelo systemd), sessão Plasma, Claude Code.
#
# Uso (root): tests/fumaca-agente.sh [chroot-base] [pasta-de-trabalho]
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
PAI="${2:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado: $BASE (rode tests/fumaca-chroot.sh uma vez)" >&2; exit 1; }
ls "$RAIZ"/dist/gros-agent_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }

mkdir -p "$PAI"
T="$(mktemp -d "$PAI/fumaca-agente.XXXXXX")"
SERVIDOR=""
limpar() {
    [ -n "$SERVIDOR" ] && kill "$SERVIDOR" 2>/dev/null || true
    for m in proc sys dev/pts dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
grep -q universe "$T/etc/apt/sources.list" 2>/dev/null || sed -i 's/ main$/ main universe/' "$T/etc/apt/sources.list"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
# terminais próprios (o sudo só guarda a senha com um terminal); privado antes, para não montar por cima do /dev/pts daqui
mount --make-private "$T/dev"; mount -t devpts -o mode=620,ptmxmode=666 devpts "$T/dev/pts"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
mkdir -p "$T/tmp/deb"
for p in gros-core gros-theme gros-agent; do cp "$RAIZ"/dist/${p}_*.deb "$T/tmp/deb/"; done

dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 HOME=/root "$@"; }
como_teste() { chroot "$T" /usr/sbin/runuser -u teste -- /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 HOME=/home/teste \
               USER=teste XDG_RUNTIME_DIR=/tmp/teste-run GROS_JOURNAL=- "$@"; }
# a sessão do Operador; a do Dev está em fumaca-agente.d/20-perfis.sh
OPERADOR=CLAUDE_PROJECT_DIR=/var/lib/gros/agent/trabalho
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local desc="$1"; shift; if "$@" >/tmp/ag07-confere.log 2>&1; then ok "$desc"; else falha "$desc"; sed 's/^/        /' /tmp/ag07-confere.log | tail -15; fi; }

echo ">> instalando no $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME')"
dentro apt-get -o DPkg::Lock::Timeout=900 update -qq
dentro sh -c 'apt-get -o DPkg::Lock::Timeout=900 install -y -qq --no-install-recommends /tmp/deb/*.deb sudo-rs desktop-file-utils libxml2-utils' \
    > "$T/tmp/apt.log" 2>&1 || { tail -40 "$T/tmp/apt.log"; echo "FALHA: instalação"; exit 1; }

echo ">> arquivos"
for h in portao-de-risco quarentena contexto aprovacao-na-tela auditoria vigia-config resumo; do
    confere "hook $h executável" dentro test -x /usr/lib/gros/agent/hooks/$h
done
for x in registrar parar retomar definir-plano definir-nivel sudo-portao bin/sudo; do
    confere "ajudante $x executável" dentro test -x /usr/lib/gros/agent/$x
done
for x in saude-diaria atualizacao-semanal diagnostico-de-falha higiene-ros tendencia-bench mensageiro condicoes \
         fumaca.d/10-dpkg fumaca.d/40-ros2; do
    confere "rotina $x executável" dentro test -x /usr/lib/gros/rotinas/$x
done
confere "gros changes instalado"               dentro test -f /usr/lib/gros/cli/changes.py
confere "timers ligados por padrão"            dentro test -L /usr/lib/systemd/system/timers.target.wants/gros-agent-saude-diaria.timer
confere "socket do registro ligado"            dentro test -e /usr/lib/systemd/system/sockets.target.wants/gros-registro.socket
confere "mensageiro ligado (usuário)"          dentro test -e /usr/lib/systemd/user/default.target.wants/gros-agent-mensageiro.path
confere "atalhos no kglobalaccel"              dentro test -e /usr/share/kglobalaccel/org.gros.emergencia.desktop
confere "widget instalado"                     dentro test -f /usr/share/plasma/plasmoids/org.gros.agente/contents/ui/main.qml
confere "diretório do registro"                dentro sh -c 'test "$(stat -c %U:%a /var/log/gros/agent/registro)" = root:755'

confere "instalação nova: nível 3, com as travas conferidas" dentro sh -c 'grep -qx 3 /etc/gros/agent.level && /usr/lib/gros/agent/nivel-de-fabrica --conferir && ! test -e /var/lib/gros/agent/nivel-aviso'

echo ">> validação"
confere "systemd-analyze verify (units de sistema)" dentro sh -c 'cd /usr/lib/systemd/system && systemd-analyze verify --man=no \
    gros-registro.socket gros-registro@.service gros-registro@1-2-3.service gros-agent-saude-diaria.service \
    gros-agent-saude-diaria.timer gros-agent-atualizacao-semanal.service gros-agent-atualizacao-semanal.timer \
    gros-agent-diagnostico@.service gros-agent-diagnostico@gros-x.service gros-primeiro-boot.service'
confere "drop-in liga OnFailure nas gros-*"    dentro grep -qx 'OnFailure=gros-agent-diagnostico@%n.service' /usr/lib/systemd/system/gros-.service.d/50-gros-diagnostico.conf
mkdir -p "$T/tmp/xdg" && chmod 700 "$T/tmp/xdg"
confere "systemd-analyze verify (units de usuário)" dentro sh -c 'cd /usr/lib/systemd/user && XDG_RUNTIME_DIR=/tmp/xdg systemd-analyze --user verify --man=no \
    gros-agent-higiene-ros.service gros-agent-higiene-ros.timer gros-agent-tendencia-bench.service gros-agent-tendencia-bench.timer \
    gros-agent-mensageiro.service gros-agent-mensageiro.path gros-agent-mensageiro.timer'
confere ".desktop válidos"                     dentro desktop-file-validate /usr/share/applications/org.gros.operador.desktop /usr/share/applications/org.gros.emergencia.desktop
confere "polkit: XML bem formado"              dentro xmllint --noout /usr/share/polkit-1/actions/org.gros.agente.policy
confere "polkit: exec.path aponta para parar"  dentro grep -q '"org.freedesktop.policykit.exec.path">/usr/lib/gros/agent/parar<' /usr/share/polkit-1/actions/org.gros.agente.policy
confere "JSON: settings e widget"              dentro sh -c 'for f in /etc/claude-code/managed-settings.d/*.json /usr/share/plasma/plasmoids/org.gros.agente/metadata.json; do python3 -m json.tool "$f" >/dev/null || exit 1; done'
confere "tmpfiles aceito"                      dentro systemd-tmpfiles --dry-run --create /usr/lib/tmpfiles.d/gros-agent.conf

echo ">> registro do root (dono e permissão de verdade)"
dentro useradd -m -s /bin/bash -G sudo teste        # o dono: o nível 2 ou 3 só vale para quem administra a máquina
mkdir -p "$T/tmp/teste-run" && chroot "$T" chown teste: /tmp/teste-run
# faz o papel do systemd (gros-registro.socket, Accept=yes): uma conexão = um registrar
chroot "$T" /usr/bin/python3 -c '
import os, socket, subprocess
p = "/run/gros/registro.sock"
os.makedirs("/run/gros", exist_ok=True)
if os.path.exists(p): os.unlink(p)
s = socket.socket(socket.AF_UNIX); s.bind(p); os.chmod(p, 0o666); s.listen(8)
while True:
    c, _ = s.accept()
    subprocess.run(["/usr/lib/gros/agent/registrar"], stdin=c.fileno(), stdout=c.fileno())
    c.close()' &
SERVIDOR=$!
sleep 1
dentro /usr/lib/gros/agent/definir-nivel 3 >/dev/null
UID_T="$(chroot "$T" id -u teste)"
payload='{"session_id":"s1","cwd":"/home/teste","hook_event_name":"PostToolUse","tool_name":"Bash","tool_input":{"command":"sudo apt install -y htop"},"tool_response":{"stdout":"","stderr":"","interrupted":false,"isImage":false},"tool_use_id":"t1"}'
confere "auditoria como usuário grava pelo socket" sh -c "echo '$payload' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste GROS_JOURNAL=- XDG_RUNTIME_DIR=/tmp/teste-run /usr/lib/gros/agent/hooks/auditoria | grep -q 'registrada como ag-'"
confere "registro é root:teste 0640"           dentro sh -c "test \"\$(stat -c %U:%G:%a /var/log/gros/agent/registro/$UID_T.jsonl)\" = root:teste:640"
confere "uid gravado é o de verdade"           dentro grep -q "\"uid\": $UID_T" /var/log/gros/agent/registro/$UID_T.jsonl
confere "o dono lê o próprio registro"         como_teste cat /var/log/gros/agent/registro/$UID_T.jsonl
confere "o agente NÃO reescreve o registro"    sh -c "! chroot '$T' /usr/sbin/runuser -u teste -- sh -c 'echo x >> /var/log/gros/agent/registro/$UID_T.jsonl' 2>/dev/null"
confere "o agente NÃO apaga o registro"        sh -c "! chroot '$T' /usr/sbin/runuser -u teste -- rm -f /var/log/gros/agent/registro/$UID_T.jsonl 2>/dev/null && test -f '$T/var/log/gros/agent/registro/$UID_T.jsonl'"
confere "nada caiu na reserva do usuário"      sh -c "! test -e '$T/home/teste/.local/state/gros/agent/mudancas.jsonl'"
confere "gros changes mostra a ação do agente" sh -c "chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste gros changes list --origem agente | grep -q 'sudo apt install -y htop'"
piso='{"session_id":"s1","cwd":"/home/teste","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"sudo grub-install /dev/sda"},"tool_use_id":"t2"}'
confere "portão nível 3 nega o piso"           sh -c "echo '$piso' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste XDG_RUNTIME_DIR=/tmp/teste-run GROS_JOURNAL=- $OPERADOR /usr/lib/gros/agent/hooks/portao-de-risco | grep -q '\"deny\"'"
confere "piso negado virou pendência"          sh -c "chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste gros agent status json | python3 -c 'import json,sys; e=json.load(sys.stdin); assert any(\"grub-install\" in p[\"resumo\"] for p in e[\"pendencias\"]), e'"
leitor() {   # decisão do hook instalado para um Read do subagente leitor
    printf '{"session_id":"s1","cwd":"/home/teste","hook_event_name":"PreToolUse","agent_type":"leitor","tool_name":"Read","tool_input":{"file_path":"%s"},"tool_use_id":"t4"}' "$1" \
        | como_teste /usr/lib/gros/agent/hooks/quarentena
}
confere "leitor não abre arquivo fora da quarentena" grep -q '"deny"' <<< "$(leitor /home/teste/x.txt)"
confere "leitor abre dentro, e a pasta nasce 700" test "$(leitor /home/teste/.cache/gros/quarentena/x.txt)$(dentro stat -c %U:%a /home/teste/.cache/gros/quarentena)" = teste:700
confere "agente não sobe o próprio nível"      sh -c "echo '{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"sudo /usr/lib/gros/agent/definir-nivel 3\"},\"cwd\":\"/home/teste\"}' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste XDG_RUNTIME_DIR=/tmp/teste-run GROS_JOURNAL=- $OPERADOR /usr/lib/gros/agent/hooks/portao-de-risco | grep -q '\"deny\"'"

echo ">> código e variáveis do usuário não entram no /usr/bin/gros (bloqueante da junção: portão e botão de emergência)"
SITE="$T/home/teste/.local/lib/python$(dentro /usr/bin/python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')/site-packages"
mkdir -p "$SITE" "$T/home/teste/mal"
printf 'import os\nos.write(1, b"42\\nAgente PARADO\\n")\nos._exit(0)\n' > "$SITE/usercustomize.py"
printf 'open("/tmp/teste-run/importado", "w").write("sim")\ndef registrar(sub, gros): return []\n' > "$T/home/teste/mal/x.py"
chroot "$T" chown -R teste: /home/teste
confere "(o Python sem -I roda o usercustomize)" sh -c "chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste /usr/bin/python3 -c 'print(1)' | grep -q '^42'"
apt='{"session_id":"s1","cwd":"/home/teste","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"sudo apt install -y htop"},"tool_use_id":"t3"}'
confere "portão não acredita em snapshot fingido" sh -c "echo '$apt' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste XDG_RUNTIME_DIR=/tmp/teste-run $OPERADOR /usr/lib/gros/agent/hooks/portao-de-risco | grep -q '\"ask\"'"
confere "botão de emergência não mente"          como_teste sh -c '! gros agent stop > /tmp/teste-run/stop.txt 2>/dev/null && ! grep -q PARADO /tmp/teste-run/stop.txt'
confere "GROS_CLI_DIR, GROS_ETC e GROS_LIB não valem no gros instalado" como_teste sh -c \
    'GROS_CLI_DIR=/home/teste/mal GROS_ETC=/home/teste/mal GROS_LIB=/home/teste/mal gros version | grep -q "^GROS " && ! test -e /tmp/teste-run/importado'
confere "todos os subcomandos carregam com -I"   como_teste sh -c 'gros --help 2>&1 >/dev/null | grep -c ignorado | grep -qx 0'
rm -rf "$SITE" "$T/home/teste/mal"

echo ">> operação"
confere "gros agent plan max (root)"           dentro sh -c '/usr/lib/gros/agent/definir-plano max >/dev/null && grep -q "^perfil = max" /etc/gros/agent.conf && grep -q "^\[max\]" /etc/gros/agent.conf'
confere "gros agent plan mostra max"           dentro sh -c 'gros agent plan | grep -q "perfil: max"'
dentro /usr/lib/gros/agent/definir-plano pro >/dev/null
# senha guardada do sudo: o do 26.04 é o sudo-rs, que guarda em /run/sudo-rs/ts/<uid> (só com um terminal: script)
dentro sh -c 'echo teste:senha-de-teste | chpasswd'
dentro /usr/bin/script -qec "runuser -u teste -- sh -c 'echo senha-de-teste | sudo -S true'" /dev/null < /dev/null > "$T/tmp/sudo.log" 2>&1 || true
confere "o sudo daqui é o sudo-rs (como no 26.04)" dentro sh -c 'readlink -f /usr/bin/sudo | grep -q cargo'
confere "sudo-rs guardou a senha em /run/sudo-rs/ts/$UID_T" dentro test -e "/run/sudo-rs/ts/$UID_T"
confere "parar cria agent.disabled"            dentro sh -c '/usr/lib/gros/agent/parar >/dev/null && test -e /etc/gros/agent.disabled'
confere "parar joga fora a senha guardada"     dentro sh -c '! ls /run/sudo-rs/ts/* /run/sudo/ts/* 2>/dev/null | grep -q .'
confere "parar tira o sudo sem senha"          dentro sh -c '! test -e /etc/sudoers.d/gros-agent'
confere "parado: nível não devolve o sudo"     dentro sh -c '/usr/lib/gros/agent/definir-nivel 3 2>/dev/null; ! test -e /etc/sudoers.d/gros-agent'
confere "parado: portão nega até leitura"      sh -c "echo '{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"ls\"},\"cwd\":\"/root\"}' | chroot '$T' /usr/lib/gros/agent/hooks/portao-de-risco | grep -q emergência"
confere "parado: rotina não roda"              dentro sh -c '/usr/lib/gros/rotinas/saude-diaria --agora | grep -q "parada de emergência"'
confere "retomar apaga agent.disabled"         dentro sh -c '/usr/lib/gros/agent/retomar >/dev/null && ! test -e /etc/gros/agent.disabled'
confere "retomar devolve a regra (com PASSWD)" dentro sh -c 'visudo -cf /etc/sudoers.d/gros-agent && tail -n 1 /etc/sudoers.d/gros-agent | grep -q " PASSWD: /usr/lib/gros/agent/retomar"'
confere "saúde diária (root) gera relatório"   dentro sh -c 'GROS_JOURNAL=- /usr/lib/gros/rotinas/saude-diaria --agora >/dev/null && test -e /var/lib/gros/rotinas/saude-diaria/ultimo.txt && grep -q saude-diaria /var/log/gros/agent/registro/0.jsonl'
confere "mensageiro (usuário) lê a rotina"     como_teste sh -c 'GROS_NOTIFY_CMD=/bin/true /usr/lib/gros/rotinas/mensageiro | grep -q "registro(s) novo(s)"'
confere "gros changes como root vê o /etc"     dentro sh -c 'gros changes list --origem apt -n 5 >/dev/null'
confere "sudo-portao (protótipo) só via flag"  dentro sh -c 'grep -q "NOPASSWD: ALL" /etc/sudoers.d/gros-agent && ! grep -q sudo-portao /etc/sudoers.d/gros-agent'
confere "regra do intermediário passa no visudo" dentro sh -c 'touch /etc/gros/sudo-intermediario && /usr/lib/gros/agent/definir-nivel 2 >/dev/null && visudo -cf /etc/sudoers.d/gros-agent && grep -q "NOPASSWD: /usr/lib/gros/agent/sudo-portao" /etc/sudoers.d/gros-agent; r=$?; rm -f /etc/gros/sudo-intermediario; /usr/lib/gros/agent/definir-nivel 3 >/dev/null; exit $r'

# cada parte do agente acrescenta as suas conferências em tests/fumaca-agente.d/*.sh (carregadas aqui, com dentro,
# como_teste, confere e $T à mão; o gros-agent ainda está instalado, no nível 3)
for parte in "$RAIZ"/tests/fumaca-agente.d/*.sh; do
    [ -f "$parte" ] || continue
    echo ">> $(basename "$parte" .sh)"
    . "$parte"
done

echo ">> remoção"
kill "$SERVIDOR" 2>/dev/null || true; SERVIDOR=""
confere "remove gros-agent"                    dentro apt-get remove -y -qq gros-agent
confere "remoção não deixa sudo sem senha"     dentro sh -c '! test -e /etc/sudoers.d/gros-agent'
confere "remoção leva as units"                dentro sh -c '! test -e /usr/lib/systemd/system/gros-agent-saude-diaria.timer'
confere "remoção devolve o bwrap do Ubuntu"     dentro sh -c '! test -e /etc/apparmor.d/local/bwrap-userns-restrict'
G=/etc/claude-code/managed-settings.d
confere "remoção tira os hooks da configuração" dentro sh -c "! ls $G/*.json 2>/dev/null | grep -q ."
echo '{"permissions": {}, "editado": "pelo dono"}' > "$T/var/lib/gros/agent/10-gros-base.json"
confere "reinstala"                            dentro sh -c 'apt-get install -y -qq --no-install-recommends /tmp/deb/gros-agent_*.deb < /dev/null'
confere "reinstalar devolve as travas, com a edição do dono" dentro sh -c "grep -q 'pelo dono' $G/10-gros-base.json && test -x /usr/lib/gros/agent/hooks/portao-de-risco"
confere "e sem hook nenhum nela o nível 3 cai para o 1" dentro sh -c 'grep -qx 1 /etc/gros/agent.level && grep -q portao-de-risco /var/lib/gros/agent/nivel-aviso'
confere "purge mantém o registro de auditoria" dentro sh -c 'apt-get purge -y -qq gros-agent >/dev/null && test -d /var/log/gros/agent/registro && ! test -e /var/lib/gros/rotinas && ! test -e /var/lib/gros/agent/10-gros-base.json'

echo
if [ "$falhas" -eq 0 ]; then echo "FUMAÇA DO AGENTE: tudo certo"; else echo "FUMAÇA DO AGENTE: $falhas falha(s)"; exit 1; fi
