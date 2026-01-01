#!/bin/bash
# Desligar/religar as rotinas pelo assistente contra o systemd DE VERDADE (gerenciador do usuário, sem root):
#   1. as ações que o assistente monta (logica.acoes_rotinas, rodadas pelo executor dele) e
#   2. o ajudante aplicar-rotinas (o das rotinas de sistema), com um `systemctl` que só troca os nomes fixos das
#      rotinas do gros-agent por unidades de teste e acrescenta --user, e um `id` que diz 0;
# conferindo que desligar deixa tudo masked e PARADO, sem nada em `systemctl --user --failed`, e que religar
# volta a active. Controle: mostra o que o `mask --now` antigo fazia nesta versão do systemd (mascarar um timer
# ativo e só depois pará-lo deixa o timer failed/Result=resources até o próximo boot).
# As unidades de teste ficam em ~/.local/share/systemd/user (abaixo do ~/.config, onde o mask grava o link).
# Não toca em unidade do sistema nem nas rotinas de verdade (menos a última parte, que só roda em máquina descartável). Não é parte do `make teste` (precisa de sessão com
# systemd de usuário; SSH serve). Uso: tests/rotinas-systemd-usuario.sh
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
N="gros-agent-teste-rotina-$$"                    # o assistente limpa as falhas de gros-agent-*
DADOS="${XDG_DATA_HOME:-$HOME/.local/share}/systemd/user"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
T="$(mktemp -d)"
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
sc()    { systemctl --user "$@"; }
limpar() {
    sc stop "$N"-'*' >/dev/null 2>&1
    rm -rf "${DADOS:?}/${N:?}"* "${CONF:?}/${N:?}"*              # as unidades de teste e os links do mask delas
    sc daemon-reload
    sc reset-failed "$N"-'*' >/dev/null 2>&1
    rm -rf "$T"
}
trap limpar EXIT

sc show-environment >/dev/null || { echo "sem systemd de usuário nesta sessão" >&2; exit 2; }
echo "systemd $(systemctl --version | head -1 | awk '{print $2}')"
mkdir -p "$DADOS" "$T/bin"
unidade() {   # unidade <nome> : um timer + um .path + o serviço que os dois disparam (como o mensageiro)
    printf '[Unit]\nDescription=GROS teste %s\n[Service]\nType=oneshot\nExecStart=/bin/true\n' "$1" > "$DADOS/$1.service"
    printf '[Unit]\nDescription=GROS teste %s\n[Timer]\nOnCalendar=*-*-* 03:00\nUnit=%s.service\n' "$1" "$1" > "$DADOS/$1.timer"
    printf '[Unit]\nDescription=GROS teste %s\n[Path]\nPathModified=%s\nUnit=%s.service\n' "$1" "$T/gatilho-$1" "$1" > "$DADOS/$1.path"
}
for u in usr velho sd as rd; do unidade "$N-$u"; done
printf '[Unit]\nDescription=GROS teste diagnóstico %%i\n[Service]\nType=oneshot\nExecStart=/bin/touch %s\n' "$T/diagnosticou" > "$DADOS/$N-diag@.service"
# a do assistente demora, como o mensageiro esperando o servidor de notificações, e chama o diagnóstico se falhar
printf '[Unit]\nDescription=GROS teste demorada\nOnFailure=%s-diag@%%n.service\n[Service]\nType=oneshot\nExecStart=/bin/sleep 300\n' \
    "$N" > "$DADOS/$N-usr.service"
sc daemon-reload

estado() { sc show -p LoadState -p ActiveState -p Result --value "$1" | paste -sd/; }
falhos() { sc --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | grep -- "^$N" || true; }
ligar()  { sc start "$@" && for u in "$@"; do [ "$(sc is-active "$u")" = active ] || return 1; done; }

# ---------------------------------------------------------------- controle: o jeito antigo
echo ">> controle: mask --now num timer ativo (o que o assistente fazia antes)"
ligar "$N-velho.timer" "$N-velho.path" || falha "não liguei as unidades do controle"
sc mask --now "$N-velho.timer" "$N-velho.path" >/dev/null 2>&1
echo "      $N-velho.timer: $(estado "$N-velho.timer")"
if falhos | grep -q -- "-velho"; then
    echo "  --    nesta versão do systemd o mask --now deixa failed (é o defeito que o conserto evita)"
else
    echo "  --    nesta versão do systemd o mask --now não deixou failed"
fi
sc unmask "$N-velho.timer" "$N-velho.path" >/dev/null 2>&1
sc reset-failed "$N-velho.timer" "$N-velho.path" >/dev/null 2>&1

# ---------------------------------------------------------------- 1. as ações do assistente
assistente() {   # assistente <sim|nao> <unidades já desligadas: sim|nao> -> roda logica.acoes_rotinas de verdade
    python3 - "$1" "$2" "$N-diag@.service" "$N-usr.timer" "$N-usr.path" "$N-usr.service" <<'EOF'
import os, sys
sys.path.insert(0, os.path.join(os.environ["RAIZ"], "tools", "boas-vindas"))
from boasvindas import ambiente, logica
ambiente.DIAGNOSTICO = sys.argv[3]
ligar, desligadas, unidades = sys.argv[1] == "sim", sys.argv[2] == "sim", sys.argv[3:]
s = logica.Situacao(rotinas_usuario={u: desligadas for u in unidades}, rotinas_sistema={}, pkexec=False)
acoes = logica.acoes_rotinas(logica.Escolhas(rotinas=ligar), s)
ruins = 0
for r in logica.executar_todas(acoes):
    print(f"      {' '.join(r.acao.argv)} -> {r.estado} {r.mensagem}".rstrip())
    ruins += r.estado != "ok"
sys.exit(1 if ruins or not acoes else 0)
EOF
}
export RAIZ
echo ">> controle: parar uma rotina no meio, com o diagnóstico ligado"
no_meio() { sc start --no-block "$N-usr.service"; for _ in $(seq 50); do [ "$(sc is-active "$N-usr.service")" = activating ] && return; sleep 0.1; done; return 1; }
no_meio || falha "a rotina de teste não começou"
sc stop "$N-usr.service"
for _ in $(seq 50); do [ -e "$T/diagnosticou" ] && break; sleep 0.1; done
[ -e "$T/diagnosticou" ] && ok "vira falha e chama o diagnóstico (é o que o assistente tem de evitar)" || falha "o controle não chamou o diagnóstico"
sc reset-failed "$N-usr.service"; rm -f "$T/diagnosticou"
echo ">> assistente: desligar as rotinas de usuário, com uma no meio"
ligar "$N-usr.timer" "$N-usr.path" && no_meio || falha "não liguei as unidades de teste"
assistente nao nao && ok "ações do assistente saíram ok" || falha "ação do assistente falhou"
for u in "$N-usr.timer" "$N-usr.path" "$N-usr.service"; do
    e="$(estado "$u")"
    case "$e" in masked/inactive/*) ok "$u: $e" ;; *) falha "$u: $e (esperado masked/inactive)" ;; esac
done
[ -z "$(falhos)" ] && ok "nada em systemctl --user --failed" || falha "em --failed: $(falhos | paste -sd' ')"
sleep 1
[ ! -e "$T/diagnosticou" ] && ok "o diagnóstico não foi chamado" || falha "desligar criou uma falha falsa"
[ "$(sc show -p LoadState --value "$N-diag@x.service")" = masked ] && ok "diagnóstico desligado" || falha "diagnóstico ainda ligado"
echo ">> assistente: religar"
assistente sim sim && ok "ações do assistente saíram ok" || falha "ação do assistente falhou"
for u in "$N-usr.timer" "$N-usr.path"; do
    e="$(estado "$u")"
    case "$e" in loaded/active/success) ok "$u: $e" ;; *) falha "$u: $e (esperado loaded/active/success)" ;; esac
done
[ -z "$(falhos)" ] && ok "nada em systemctl --user --failed" || falha "em --failed: $(falhos | paste -sd' ')"

# ---------------------------------------------------------------- 2. o ajudante das rotinas de sistema
cat > "$T/bin/systemctl" <<EOF
#!/bin/bash
a=()
for x in "\$@"; do
    case "\$x" in
        gros-agent-saude-diaria.timer) a+=("$N-sd.timer") ;;
        gros-agent-atualizacao-semanal.timer) a+=("$N-as.timer") ;;
        gros-agent-revisao-da-distro.timer) a+=("$N-rd.timer") ;;
        gros-agent-diagnostico@.service) a+=("$N-diag@.service") ;;
        gros-agent-*) echo "systemctl de teste: unidade de verdade \$x" >&2; exit 9 ;;
        *) a+=("\$x") ;;
    esac
done
exec "$(command -v systemctl)" --user "\${a[@]}"
EOF
printf '#!/bin/sh\necho 0\n' > "$T/bin/id"
chmod +x "$T/bin/systemctl" "$T/bin/id"
ajudante() { env PATH="$T/bin:$PATH" PKEXEC_UID="$(command id -u)" sh "$RAIZ/tools/boas-vindas/aplicar-rotinas" "$1" 2>&1 \
    | sed 's/^/      /'; return "${PIPESTATUS[0]}"; }
echo ">> ajudante aplicar-rotinas nao (rotinas de sistema, com nomes de teste)"
[ -d /run/systemd/system ] || echo "  --    sem /run/systemd/system: o ajudante só mascara (não para)"
ligar "$N-sd.timer" "$N-as.timer" "$N-rd.timer" || falha "não liguei os timers de teste"
ajudante nao && ok "ajudante saiu 0" || falha "ajudante falhou"
for u in "$N-sd.timer" "$N-as.timer" "$N-rd.timer" "$N-diag@x.service"; do
    e="$(estado "$u")"
    case "$e" in masked/inactive/*) ok "$u: $e" ;; *) falha "$u: $e (esperado masked/inactive)" ;; esac
done
[ -z "$(falhos)" ] && ok "nada em systemctl --user --failed" || falha "em --failed: $(falhos | paste -sd' ')"
echo ">> ajudante aplicar-rotinas sim"
ajudante sim && ok "ajudante saiu 0" || falha "ajudante falhou"
for u in "$N-sd.timer" "$N-as.timer" "$N-rd.timer"; do
    e="$(estado "$u")"
    case "$e" in loaded/active/success) ok "$u: $e" ;; *) falha "$u: $e (esperado loaded/active/success)" ;; esac
done
[ "$(sc show -p LoadState --value "$N-diag@x.service")" = loaded ] && ok "diagnóstico desmascarado" || falha "diagnóstico ainda mascarado"
[ -z "$(falhos)" ] && ok "nada em systemctl --user --failed" || falha "em --failed: $(falhos | paste -sd' ')"

# ---------------------------------------------------------------- 3. quem dispara o diagnóstico
# O drop-in de prefixo liga o OnFailure em toda unidade; o arquivo de mesmo nome apontando para /dev/null é o que tira
# (é o que o pacote usa no próprio diagnóstico, para não dar laço, e nas tarefas gros-tarefa-*); um arquivo só com
# comentário também tira (gros-backup). `OnFailure=` vazio não tira: fica de controle. Quem tem Restart= dispararia a
# cada volta: com RestartMode=direct (gros-remote, gros-vscode-extensoes) só volta.
echo ">> OnFailure por prefixo, e quem fica de fora"
mkdir -p "$DADOS/$N-.service.d" "$DADOS/$N-fora.service.d" "$DADOS/$N-vazio.service.d" "$DADOS/$N-aviso@.service.d"
printf '[Unit]\nOnFailure=%s-aviso@%%n.service\n' "$N" > "$DADOS/$N-.service.d/50-gros-diagnostico.conf"
printf '[Unit]\nOnFailure=\n' > "$DADOS/$N-vazio.service.d/90-sem.conf"
ln -s /dev/null "$DADOS/$N-fora.service.d/50-gros-diagnostico.conf"
ln -s /dev/null "$DADOS/$N-aviso@.service.d/50-gros-diagnostico.conf"
mkdir -p "$DADOS/$N-tarefa-.service.d" "$DADOS/$N-coment.service.d"
ln -s /dev/null "$DADOS/$N-tarefa-.service.d/50-gros-diagnostico.conf"
echo "# vazio de propósito" > "$DADOS/$N-coment.service.d/50-gros-diagnostico.conf"
printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nType=oneshot\nExecStart=/bin/sh -c "exit 75"\nRestart=on-failure\nRestartSec=1\nRestartMode=direct\n' \
    > "$DADOS/$N-depois.service"
printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nType=exec\nExecStart=/bin/false\nRestart=always\nRestartSec=1\nRestartMode=direct\n' \
    > "$DADOS/$N-sempre.service"
sed '/^RestartMode=/d' "$DADOS/$N-depois.service" > "$DADOS/$N-antes.service"
for u in ruim fora vazio coment tarefa-x; do printf '[Service]\nType=oneshot\nExecStart=/bin/false\n' > "$DADOS/$N-$u.service"; done
printf '[Service]\nType=oneshot\nExecStart=/bin/sh -c "echo %%i >> %s/avisos; exit 1"\n' "$T" > "$DADOS/$N-aviso@.service"
sc daemon-reload
: > "$T/avisos"
for u in ruim fora vazio coment tarefa-x; do sc start "$N-$u.service" >/dev/null 2>&1; done
sc start --no-block "$N-depois.service" "$N-sempre.service" "$N-antes.service"
avisou() { grep -cx "$N-$1.service" "$T/avisos"; }
voltas() { sc show -p NRestarts --value "$N-$1.service"; }
for _ in $(seq 150); do
    [ "$(voltas depois)" -ge 2 ] && [ "$(voltas sempre)" -ge 2 ] && [ "$(voltas antes)" -ge 2 ] && break
    sleep 0.2
done
for _ in $(seq 50); do [ "$(avisou ruim)" -ge 1 ] && [ "$(avisou vazio)" -ge 1 ] && break; sleep 0.2; done
sleep 1                                            # tempo para um aviso a mais (o do laço) aparecer
[ "$(avisou ruim)" = 1 ] && ok "a falha disparou o diagnóstico uma vez" || falha "falha comum: $(avisou ruim) aviso(s)"
[ "$(avisou fora)" = 0 ] && ok "com o /dev/null, não dispara" || falha "o /dev/null não tirou o OnFailure"
[ "$(avisou coment)" = 0 ] && ok "com o arquivo só de comentário, não dispara" || falha "o arquivo vazio não tirou o OnFailure"
[ "$(avisou tarefa-x)" = 0 ] && ok "a máscara por prefixo vale para as tarefas" || falha "a tarefa disparou o diagnóstico"
for u in depois sempre; do
    [ "$(voltas "$u")" -ge 2 ] && [ "$(avisou "$u")" = 0 ] && ok "$u: $(voltas "$u") voltas e nenhum diagnóstico" \
        || falha "$u: $(voltas "$u") voltas, $(avisou "$u") diagnóstico(s)"
done
[ "$(avisou antes)" -ge 1 ] && ok "controle: sem RestartMode=direct, $(avisou antes) diagnóstico(s) em $(voltas antes) voltas" \
    || echo "  --    nesta versão o Restart= sozinho já não dispara"
sc stop "$N-depois.service" "$N-sempre.service" "$N-antes.service"
[ "$(avisou vazio)" = 1 ] && ok "controle: OnFailure= vazio não tira" || echo "  --    nesta versão o OnFailure= vazio tira"
# quem se religa sozinho (gros-remote, gros-vscode-extensoes): com RestartMode=direct tenta de novo sem avisar a cada vez
for m in normal direct; do
    printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nType=oneshot\nExecStart=/bin/sh -c "exit 75"\nRestart=on-failure\nRestartSec=1\nRestartMode=%s\n' \
        "$m" > "$DADOS/$N-religa$m.service"
done
sc daemon-reload
for m in normal direct; do sc start --no-block "$N-religa$m.service"; done
sleep 6
for m in normal direct; do
    vezes="$(sc show -P NRestarts "$N-religa$m.service")"
    sc stop "$N-religa$m.service" 2>/dev/null
    case "$m/$([ "$vezes" -ge 2 ] && echo religou)/$([ "$(avisou "religa$m")" -gt 0 ] && echo avisou)" in
        normal/religou/avisou|direct/religou/) ok "RestartMode=$m: $vezes novas tentativas, $(avisou "religa$m") aviso(s)" ;;
        *) falha "RestartMode=$m: $vezes novas tentativas, $(avisou "religa$m") aviso(s)" ;;
    esac
done
[ "$(grep -c -- "-aviso@" "$T/avisos")" = 0 ] && ok "o diagnóstico que falha não chama a si mesmo" || falha "laço: $(cat "$T/avisos")"

# ---------------------------------------------------------------- na tela de login, sem ninguém ter entrado (13B)
# Instala o gros-agent e o gros-core de dist/ e cria contas: só em máquina descartável (a do GitHub), com sudo, depois do
# `make deb`:   GROS_DESCARTAVEL=1 tests/rotinas-systemd-usuario.sh
sem_login() {
    local eu uid sem out f
    como() { local c="$1"; shift; sudo runuser -u "$c" -- env -i PATH=/usr/bin:/bin HOME="/home/$c" LANG=C.UTF-8 XDG_RUNTIME_DIR="/run/user/$(id -u "$c")" "$@"; }
    mostra() { como dona systemctl --user show -P "$1" "$2"; }
    ate() { local n="$1"; shift; for _ in $(seq "$n"); do "$@" && return 0; sleep 1; done; return 1; }
    sudo sed -i '/^XDG_/d' /etc/environment                      # a do GitHub aponta XDG_CONFIG_HOME para a pasta do runner
    # o dono é a primeira pessoa do grupo sudo: aqui, uma conta nova, que nunca entrou
    for eu in $(getent group sudo | cut -d: -f4 | tr ',' ' '); do sudo gpasswd -d "$eu" sudo >/dev/null; done
    sudo useradd -m -s /bin/bash -G sudo dona; sudo useradd -m -s /bin/bash visita
    uid="$(id -u dona)"
    sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "$RAIZ"/dist/gros-core_*.deb \
        "$RAIZ"/dist/gros-agent_*.deb > "$T/apt.log" 2>&1 || { tail -20 "$T/apt.log"; falha "não instalei o gros-agent"; return; }
    # como numa máquina instalada pela ISO: o pacote entrou antes de a conta existir, e quem liga é a primeira partida
    sudo loginctl disable-linger dona; sudo rm -f /var/lib/gros/agent/dono-no-boot
    sudo systemctl stop "user@$uid.service"
    systemctl show -P Wants multi-user.target | grep -qw gros-agent-dono-no-boot.service && ok "a primeira partida chama a unidade" \
        || falha "o multi-user.target não chama a gros-agent-dono-no-boot"
    sudo systemctl --global enable gros-remote.service >/dev/null 2>&1      # como de fábrica (decisão 8B)
    sudo systemctl start gros-agent-dono-no-boot.service
    [ "$(loginctl show-user dona -P Linger)" = yes ] && ok "o systemd do dono sobe no boot" || falha "sem linger: $(journalctl -u gros-agent-dono-no-boot -n 5 --no-pager -o cat)"
    [ ! -e /var/lib/systemd/linger/visita ] && ok "só o do dono" || falha "a visita também"
    ate 30 sudo test -S "/run/user/$uid/bus" || falha "o systemd do dono não subiu"
    ate 20 sh -c "[ \"\$(systemctl is-active user@$uid.service)\" = active ]"
    echo "        dona: $(loginctl show-user dona -P State); graphical-session.target: $(mostra ActiveState graphical-session.target)"
    for u in gros-agent-higiene-ros.timer gros-agent-tendencia-bench.timer gros-agent-mensageiro.timer gros-agent-mensageiro.path; do
        [ "$(mostra ActiveState "$u")" = active ] && ok "$u no ar sem ninguém ter entrado" || falha "$u: $(mostra ActiveState "$u")"
    done
    for u in gros-agent-mensageiro.service gros-ao-entrar.service; do
        [ -z "$(mostra ExecMainStartTimestamp "$u")" ] && ok "$u espera a sessão" || falha "$u já rodou"
    done
    [ "$(mostra ActiveState gros-remote.service)" = inactive ] && [ -z "$(mostra ExecMainStartTimestamp gros-remote.service)" ] \
        && ok "o Remote Control não sobe na tela de login ($(mostra Result gros-remote.service))" || falha "Remote Control: $(mostra ActiveState gros-remote.service)"
    [ -z "$(como dona systemctl --user --failed --no-legend --plain)" ] && ok "nada com falha" || falha "falhou: $(como dona systemctl --user --failed --no-legend --plain)"
    echo "        o que subiu junto: $(como dona systemctl --user list-units --state=active --no-legend --plain | awk '$1 ~ /\.(service|timer|path)$/ {print $1}' | paste -sd' ')"

    # a higiene do ROS roda de verdade, pela unidade dela, com o PC na tela de login
    sudo sed -i 's/^janela_rotinas.*/janela_rotinas = 00:00-23:59/' /etc/gros/agent.conf
    como dona mkdir -p /home/dona/ros_ws/src /home/dona/.ros/log
    como dona systemctl --user start gros-agent-higiene-ros.service
    f=/home/dona/.local/state/gros/rotinas/execucoes/higiene-ros.json
    sudo grep -q '"completa"' "$f" && ok "a higiene do ROS rodou sem login" \
        || falha "higiene: $(sudo cat "$f" 2>&1) $(sudo journalctl "_SYSTEMD_USER_UNIT=gros-agent-higiene-ros.service" -n 8 --no-pager -o cat)"

    # um aviso da madrugada: o mensageiro roda na hora, não espera 60 s e guarda
    sem="$(date +%s)"
    sudo sh -c 'cd /usr/lib/gros/rotinas && python3 -c "import _comum as c; c.registrar(\"atualizacao-semanal\", \"falhou\", \"aviso de teste\")"'
    ate 40 sudo grep -q '"avisos": \["' /home/dona/.local/state/gros/rotinas/mensageiro.json
    out="$(sudo python3 -c 'import json; print(len(json.load(open("/home/dona/.local/state/gros/rotinas/mensageiro.json")).get("avisos", [])))')"
    [ "$out" -ge 1 ] && ok "o aviso ficou guardado em $(( $(date +%s) - sem )) s, sem sessão" || falha "aviso: $out guardado(s)"

    # ela entra: sessão de verdade no logind e a área de trabalho no ar
    sudo systemd-run --quiet --unit=entrou --uid=dona -p PAMName=login -p Type=exec sleep 600
    ate 10 sh -c '[ "$(loginctl show-user dona -P State)" != lingering ]'
    echo "        dona: $(loginctl show-user dona -P State)"
    como dona sh /usr/lib/gros/rotinas/alguem-entrou && ok "o logind diz que ela entrou" || falha "alguem-entrou: $(loginctl show-user dona -P State)"
    printf '[Unit]\nBindsTo=graphical-session.target\nBefore=graphical-session.target\n[Service]\nExecStart=/bin/sleep 600\n' \
        | sudo tee /etc/systemd/user/teste-sessao.service >/dev/null
    como dona systemctl --user daemon-reload
    como dona systemctl --user start teste-sessao.service
    [ "$(mostra ActiveState graphical-session.target)" = active ] || falha "não simulei a área de trabalho"
    ate 90 sh -c "[ -n \"\$(sudo runuser -u dona -- env XDG_RUNTIME_DIR=/run/user/$uid systemctl --user show -P ExecMainExitTimestamp gros-ao-entrar.service)\" ]"
    [ "$(mostra Result gros-ao-entrar.service)" = success ] && [ -n "$(mostra ExecMainStartTimestamp gros-ao-entrar.service)" ] \
        && ok "ao entrar, o Remote Control é chamado" || falha "gros-ao-entrar: $(mostra Result gros-ao-entrar.service)"
    [ -n "$(mostra ExecMainStartTimestamp gros-agent-mensageiro.service)" ] && ok "ao entrar, o mensageiro passa" || falha "o mensageiro não rodou"
    como dona systemctl --user stop teste-sessao.service
    sudo systemctl stop entrou.service

    # remover o pacote desfaz
    sudo env DEBIAN_FRONTEND=noninteractive apt-get remove -y -q gros-agent > "$T/apt2.log" 2>&1 || falha "não removeu: $(tail -5 "$T/apt2.log")"
    [ ! -e /var/lib/systemd/linger/dona ] && [ ! -e /var/lib/gros/agent/dono-no-boot ] && ok "a remoção desliga" || falha "o linger ficou depois da remoção"
}
if [ "${GROS_DESCARTAVEL:-}" = 1 ]; then echo ">> na tela de login, sem ninguém ter entrado"; sem_login
else echo "  --    a parte sem login só roda em máquina descartável: GROS_DESCARTAVEL=1 $0"; fi

echo
if [ "$falhas" -eq 0 ]; then echo "ROTINAS/SYSTEMD: tudo certo"; else echo "ROTINAS/SYSTEMD: $falhas falha(s)"; exit 1; fi
