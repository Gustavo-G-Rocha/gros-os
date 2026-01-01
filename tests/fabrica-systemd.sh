#!/bin/bash
# O gros-agent instalado DE VERDADE numa máquina com systemd, com um claude de mentira: nasce no nível 3 e com o Remote
# Control ligado; sobe quando o login aparece; o nível 0 e a emergência derrubam em menos de 2 s; desligado continua
# desligado depois de atualizar e de entrar de novo; a outra conta e a conta de sistema não ganham nada.
#
# INSTALA pacotes, cria contas e troca o /usr/bin/claude: só em máquina descartável (a do GitHub), como usuário com sudo:
#   make deb && GROS_DESCARTAVEL=1 tests/fabrica-systemd.sh
set -uo pipefail
[ "${GROS_DESCARTAVEL:-}" = 1 ] || { echo "instala programas e cria contas; se a máquina é descartável: GROS_DESCARTAVEL=1 $0" >&2; exit 2; }
[ ! -e /usr/bin/claude ] || { echo "esta máquina tem o Claude Code de verdade: não mexo" >&2; exit 2; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
U=gros-remote.service; P=gros-remote.path
M=/home/dono/.local/state/gros/agent/remoto                  # a escolha do dono (agent/remoto.py)
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; return 1; fi; }
espera() { local seg="$1" i; shift; for ((i = 0; i < seg * 10; i++)); do "$@" && return 0; sleep 0.1; done; return 1; }
conta() { local c="$1"; shift; sudo runuser -u "$c" -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$(getent passwd "$c" | cut -d: -f6)" USER="$c" LOGNAME="$c" \
    XDG_RUNTIME_DIR="/run/user/$(id -u "$c")" "$@"; }
estado() { conta "${2:-dono}" systemctl --user show -P ActiveState "$1"; }
de_pe() { [ "$(estado $U "${1:-dono}")" = active ] && conta "${1:-dono}" test -s /tmp/servidor-"${1:-dono}"; }
parado() { [ "$(estado $U)" != active ] && ! pgrep -u dono -f '[c]laude remote-control' > /dev/null; }
entrar() { sudo systemctl restart "user@$(id -u "$1").service"; }              # sai e entra de novo na sessão
nivel() { cat /etc/gros/agent.level; }
reinstalar() { sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --reinstall --no-install-recommends "$RAIZ"/dist/gros-agent_*.deb > /tmp/apt.log 2>&1 || tail -20 /tmp/apt.log; }
renovar() { conta dono sh -c 'echo "{}" > ~/.claude/.credentials.json'; sleep 3; }          # o Claude grava o arquivo de novo
sem_falha() { test -z "$(conta dono systemctl --user --failed --no-legend --plain)"; }
sem_espera() { [ "$(estado $P)" = inactive ]; }
milis() { echo $(($(date +%s%N) / 1000000)); }

sudo sed -i '/^XDG_/d' /etc/environment                                        # a do GitHub aponta para a casa do runner
sudo chmod go-w /usr/share /usr/share/polkit-1 /usr/share/polkit-1/actions 2>/dev/null   # a imagem do GitHub deixa 777, e a conferência recusa
sudo tee /usr/bin/claude > /dev/null <<'FIM'
#!/bin/bash
# servidor de mentira: recusa como o de verdade sem a pasta confiada e sem o "y" da primeira vez; ignora o TERM
[ "$1" = remote-control ] || { echo "9.9.9 (Claude Code de mentira)"; exit 0; }
[ -e ~/confiada ] || { echo "Error: Workspace not trusted."; exit 1; }
read -r r; [ "$r" = y ] || { echo 'Remote Control did not start: "Enable Remote Control?" got no answer.'; exit 1; }
trap '' TERM
{ echo $$; pwd; } > "/tmp/servidor-$(id -un)"
while :; do sleep 0.2; done
FIM
sudo chmod 755 /usr/bin/claude
sudo useradd -m -s /bin/bash -G sudo dono; sudo useradd -m -s /bin/bash outra; sudo useradd -r -m -d /var/lib/robo -s /bin/bash robo
echo 'dono ALL=(ALL) NOPASSWD: ALL' | sudo tee /etc/sudoers.d/teste-dono > /dev/null

echo ">> instalação nova"
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-agent_*.deb \
    > /tmp/apt.log 2>&1 || { tail -30 /tmp/apt.log; exit 1; }
confere "nível 3, sem aviso"                              test "$(nivel)$(cat /var/lib/gros/agent/nivel-aviso 2>/dev/null)" = 3
confere "travas conferidas"                               sudo /usr/lib/gros/agent/nivel-de-fabrica --conferir
for c in dono outra robo; do sudo loginctl enable-linger $c; entrar $c; done
sleep 2
confere "sem o login do Claude: não sobe, e a espera fica de pé" test "$(estado $U)/$(estado $P)" = inactive/active
confere "nada em falha na sessão do dono"                 test -z "$(conta dono systemctl --user --failed --no-legend --plain)"
conta dono gros agent status | grep 'Remote Control' | sed 's/^/        /'
confere "o status diz que está ligado e o que espera"     grep -q 'ligado, esperando (.*login' <<< "$(conta dono gros agent remote status)"

echo ">> o login aparece, sem reiniciar nem sair da sessão"
conta dono touch /home/dono/confiada
ini=$(milis); conta dono sh -c 'mkdir -p ~/.claude; echo "{}" > ~/.claude/.credentials.json'
confere "sobe sozinho" espera 10 de_pe && echo "        em $(($(milis) - ini)) ms"
confere "na pasta do Operador"                            grep -qx /var/lib/gros/agent/trabalho /tmp/servidor-dono
confere "status: ligado"                                  test "$(conta dono gros agent remote status)" = "Remote Control: ligado"
for c in outra robo; do
    conta $c sh -c 'touch ~/confiada; mkdir -p ~/.claude; echo "{}" > ~/.claude/.credentials.json'; sleep 2
    conta $c systemctl --user start $U 2>/dev/null; sleep 1
    confere "$c: com login e tudo, não sobe"              test "$(estado $U $c)" = inactive -a ! -e "/tmp/servidor-$c"
done
confere "robo: nem a espera"                              test "$(estado $P robo)" = inactive

echo ">> nível 0"
filho="$(head -1 /tmp/servidor-dono)"; ini=$(milis); sudo /usr/lib/gros/agent/definir-nivel 0 > /dev/null &
confere "derruba quem ignora o TERM" espera 5 parado; t=$(($(milis) - ini)); wait
confere "em menos de 2 s ($t ms)"                         test "$t" -lt 2000
confere "o processo morreu"                               sh -c "! sudo kill -0 $filho 2>/dev/null"
confere "a espera do login também parou"                  sem_espera
confere "e nada fica em falha"                            sem_falha
renovar
confere "renovar o login não o traz de volta"             parado
sudo /usr/lib/gros/agent/definir-nivel 3 > /dev/null; renovar
confere "de volta ao 3, sem sair da sessão: segue parado, mesmo renovando o login" parado
entrar dono
confere "e sobe no próximo login da sessão" espera 10 de_pe

echo ">> emergência"
ini=$(milis); conta dono gros agent stop > /tmp/stop.log 2>&1 &
confere "derruba" espera 10 parado; t=$(($(milis) - ini)); wait
confere "em menos de 2 s ($t ms)"                         test "$t" -lt 2000 || cat /tmp/stop.log
confere "a espera do login também parou"                  sem_espera
confere "e nada fica em falha"                            sem_falha
start() { conta dono script -qec 'gros agent start' /dev/null > /tmp/start.log 2>&1; test ! -e /etc/gros/agent.disabled || cat /tmp/start.log; }
start; renovar
confere "gros agent start, sem sair da sessão: segue parado, mesmo renovando o login" parado
conta dono gros agent remote status | sed 's/^/        /'
conta dono gros agent stop > /tmp/stop.log 2>&1
entrar dono; sleep 2
confere "em emergência, nem o próximo login da sessão o sobe" parado
start; entrar dono
confere "depois do gros agent start e de entrar, sobe" espera 10 de_pe || cat /tmp/start.log

echo ">> desligado continua desligado"
conta dono gros agent remote off | sed 's/^/        /'
confere "off derruba"                                     parado
confere "e nada fica em falha"                            sem_falha
reinstalar; entrar dono; renovar
confere "atualizar, entrar de novo e renovar o login: segue desligado" parado
confere "status: desligado"                               test "$(conta dono gros agent remote status)" = "Remote Control: desligado"
conta dono sh -c 'cd ~/.config/systemd/user && rm -rf ./*'; entrar dono; renovar
confere "apagar a pasta de unidades do usuário e entrar de novo: segue desligado ($(conta dono systemctl --user is-enabled $U))" parado
confere "e o status continua dizendo desligado"           test "$(conta dono gros agent remote status)" = "Remote Control: desligado"
conta dono rm $M; entrar dono
confere "sem a escolha do dono vale a marca de fábrica" espera 10 de_pe
conta dono sudo gros agent remote off | sed 's/^/        /'
confere "off com sudo: desliga, e a marca é do dono"      test "$(sudo stat -c %U $M)/$(sudo cat $M)" = dono/desligado
confere "e parou"                                         parado

echo ">> máquina que atualizou e nunca teve o Remote Control"
conta dono sh -c 'rm -rf ~/.config/systemd/user ~/.local/state/gros/agent/remoto'
sudo rm -f /etc/systemd/user/default.target.wants/gros-remote.* /var/lib/gros/agent/remoto-de-fabrica; reinstalar; entrar dono; renovar
confere "a atualização não o liga"                        parado
conta dono systemctl --user preset-all > /dev/null 2>&1; entrar dono; renovar
confere "preset-all habilita a unidade ($(conta dono systemctl --user is-enabled $U)) e ele não sobe" parado
confere "status: desligado"                               test "$(conta dono gros agent remote status)" = "Remote Control: desligado"
confere "a atualização não mexeu no nível"                test "$(nivel)" = 3
conta dono gros agent level 1 > /dev/null; reinstalar
confere "quem baixou para o 1 fica no 1"                  test "$(nivel)" = 1

echo
if [ "$falhas" -eq 0 ]; then echo "FÁBRICA/SYSTEMD: tudo certo"; else echo "FÁBRICA/SYSTEMD: $falhas falha(s)"; exit 1; fi
