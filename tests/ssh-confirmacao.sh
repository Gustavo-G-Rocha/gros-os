#!/bin/bash
# Prova do "cada uso da chave SSH pede um clique" (plano 5.4; ADR 0040): ssh-agent, ksshaskpass e kdialog de verdade num X
# virtual, com o xdotool no papel da pessoa. NÃO é parte do `make teste`: precisa de root e dos pacotes abaixo, já instalados
# (openssh-server ksshaskpass kdialog xvfb xdotool procps) com o gros-desktop por cima. Serve num chroot, onde o ssh-agent sobe à
# mão com o ambiente da unidade, e numa máquina descartável com systemd. Cria um usuário e chaves só de teste.
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
K=/var/tmp/k23-ssh; rm -rf $K; install -d -m 1777 $K; falhas=0
confere() { local n="$1"; shift; if "$@" >"$K/ultimo.log" 2>&1; then echo "  ok     $n"; else echo "  FALHOU $n"; tail -5 "$K/ultimo.log" | sed 's/^/         /'; falhas=$((falhas + 1)); fi; }
como() { runuser -u $U -- env -i HOME=$H USER=$U LOGNAME=$U SHELL=/bin/bash PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 XDG_RUNTIME_DIR=/run/user/"$N" \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/"$N"/bus "$@"; }
sc() { como systemctl --user "$@"; }
# uid próprio: num chroot os processos são os da máquina toda, e o pkill daqui não pode achar os de mais ninguém
U=grosssh N=4391 H=/home/grosssh PORTA=22990
! pgrep -u $N >/dev/null || { echo "já há processo do uid $N" >&2; exit 1; }
# a conta nasce trancada ("!" no shadow), e o sshd sem PAM recusa conta trancada antes de olhar a chave: "*" só tira a senha
userdel -r $U 2>/dev/null; useradd -m -u $N -s /bin/bash $U && usermod -p '*' $U || exit 1
SISTEMA=0; [ -d /run/systemd/system ] && { SISTEMA=1; loginctl enable-linger $U; sleep 3; }
[ $SISTEMA = 1 ] || install -d -m 700 -o $U -g $U /run/user/"$N"
trap 'pkill -u $N; pkill -f "sshd.*$PORTA"; [ $SISTEMA = 1 ] && loginctl disable-linger $U; true' EXIT
como Xvfb :99 -screen 0 1024x768x24 -ac >/dev/null 2>&1 & sleep 2
SOCK=/run/user/$N/openssh_agent
if [ $SISTEMA = 1 ]; then sc set-environment DISPLAY=:99
else    # chroot: o ambiente vem da unidade do openssh-client e do nosso drop-in, como o systemd faria
    mapfile -t AMB < <(sed -n 's/^Environment=//p' /usr/lib/systemd/user/ssh-agent.service /usr/lib/systemd/user/ssh-agent.service.d/*.conf)
    como env DISPLAY=:99 "${AMB[@]}" ssh-agent -D -a "$SOCK" >/dev/null 2>&1 &
fi
install -d -m 0755 /run/sshd; ssh-keygen -q -t ed25519 -N '' -f $K/host
como mkdir -p -m 700 $H/.ssh
como ssh-keygen -q -t ed25519 -N senha-de-teste -C chave-com-senha -f $H/.ssh/id_ed25519
como ssh-keygen -q -t ecdsa -N '' -C chave-sem-senha -f $H/.ssh/sem
como sh -c 'cat ~/.ssh/*.pub > ~/.ssh/authorized_keys'
/usr/sbin/sshd -f /dev/null -p "$PORTA" -h $K/host -o UsePAM=no -o AuthorizedKeysFile=$H/.ssh/authorized_keys -o StrictModes=no -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no \
    -o PerSourcePenalties=no      # senão o sshd passa a recusar a conexão depois de alguns "não", e a prova não prova nada
ASK=$(como sh -c '. /etc/xdg/plasma-workspace/env/gros-ssh.sh; echo $SSH_ASKPASS')
x() { como env DISPLAY=:99 xdotool "$@" 2>/dev/null; }
usar() {    # usar CHAVE tecla... : um ssh sem terminal; cada tecla responde a uma janela. Deixa JANELAS e RESP
    local chave=$1 id t; shift; JANELAS=""
    como env DISPLAY="${TELA-:99}" SSH_ASKPASS="$ASK" SSH_AUTH_SOCK="$SOCK" setsid ssh -p "$PORTA" -i "$H/.ssh/$chave" -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=accept-new $U@127.0.0.1 echo ENTROU > $K/ssh.txt 2>&1 < /dev/null &
    local pid=$!
    for t in "$@"; do
        for _ in $(seq 1 40); do id=$(x search --onlyvisible --name . | tail -1); [ -n "$id" ] && break; kill -0 $pid 2>/dev/null || break; sleep 0.25; done
        [ -n "$id" ] || break
        JANELAS="$JANELAS[$(x getwindowname "$id") | $(pgrep -u $N -ax 'kdialog|ksshaskpass' | cut -d' ' -f2- | tr '\n' ' ')]"; sleep 1
        x windowfocus "$id"; sleep 0.3
        case $t in senha) x type senha-de-teste; x key Return ;; nada) ;; *) x key $t ;; esac
        for _ in $(seq 1 20); do x search --onlyvisible --name . | grep -qx "$id" || break; sleep 0.25; done
    done
    for _ in $(seq 1 24); do kill -0 $pid 2>/dev/null || break; sleep 0.25; done
    pgrep -u $N -x 'kdialog|ksshaskpass' >/dev/null && JANELAS="$JANELAS[sobrou: $(pgrep -u $N -ax 'kdialog|ksshaskpass' | tr '\n' ' ')]"
    pkill -u $N -x 'kdialog|ksshaskpass|ssh'; wait $pid 2>/dev/null; RESP="$(tr '\n\r' '  ' < $K/ssh.txt)"
    echo "     janelas: ${JANELAS:-nenhuma}"; echo "     resposta: $RESP"
}
no_agente() { como env SSH_AUTH_SOCK="$SOCK" ssh-add -l; }
entrou() { case "$RESP" in *ENTROU*) return 0 ;; esac; return 1; }
# negado pelo ssh-agent, e não por outro motivo qualquer (conexão recusada, chave com permissão errada)
nao_entrou() { case "$RESP" in *ENTROU*) return 1 ;; *"agent refused operation"*) return 0 ;; esac; return 1; }
usar id_ed25519 senha;          confere "1º uso: pede a senha da chave e entra" entrou
confere "a chave ficou no ssh-agent" sh -c "$(declare -f como); U=$U N=$N H=$H; como env SSH_AUTH_SOCK=$SOCK ssh-add -l | grep chave-com-senha"
usar id_ed25519 Escape Escape;  confere "2º uso, cancelado: não entra" nao_entrou
usar id_ed25519 Return;         echo "     (só Enter na pergunta: $(entrou && echo entra || echo 'não entra'))"
usar id_ed25519 "Tab Return" Escape; echo "     (Tab e Enter: $(entrou && echo entra || echo 'não entra'))"
if [ $SISTEMA = 1 ]; then
    sc set-environment SSH_ASKPASS=/bin/true
    usar id_ed25519 Escape Escape;  confere "SSH_ASKPASS trocado no systemd do usuário não responde por você" nao_entrou; sc unset-environment SSH_ASKPASS
    # o ssh-agent continua de pé depois que a sessão acaba: aqui, com uma tela que não existe mais
    sc set-environment DISPLAY=:98
    usar id_ed25519 nada;           confere "a tela da sessão sumiu: negado" nao_entrou; sc set-environment DISPLAY=:99
fi
usar sem nada;                  echo "     (chave SEM senha, 1º uso: $(entrou && echo 'entra direto' || echo 'não entra'))"
usar sem Escape Escape;         echo "     (chave SEM senha, 2º uso cancelado: $(entrou && echo 'entra mesmo assim' || echo 'não entra'))"
no_agente
echo "falhas: $falhas"; exit $((falhas > 0))
