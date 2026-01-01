#!/bin/bash
# A unidade gros-remote.service e o `gros agent remote` contra o systemd DE VERDADE (gerenciador do usuário), com um
# claude de mentira e sem login (ADR 0029): sem login não sobe nem insiste; o servidor que sai com código 0 volta; a
# parada de emergência derruba até quem ignora o TERM; `gros agent start` não religa; o login que aparece depois sobe o
# servidor sozinho, pela gros-remote.path; on e off de ponta a ponta, e o desligado que continua desligado.
# Só mudam nas unidades os caminhos e a espera (60 s viram 3 s). O pacote instalado de verdade é o tests/fabrica-systemd.sh.
# Não é parte do `make teste` (precisa de sessão com systemd de usuário; SSH serve). Recusa se já houver uma
# gros-remote.service nesta conta. Uso: tests/remoto-systemd-usuario.sh
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
U=gros-remote.service
P=gros-remote.path
DADOS="${XDG_DATA_HOME:-$HOME/.local/share}/systemd/user"
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; return 1; fi; }
sc()    { systemctl --user "$@"; }
ver()   { sc show -p "$1" --value "$U"; }
ativo() { [ "$(ver ActiveState)" = active ]; }
parado() { ! ativo; }
partidas() { if [ -e "$T/pids" ]; then wc -l < "$T/pids"; else echo 0; fi; }
espera() { local seg="$1" i; shift; for ((i = 0; i < seg * 5; i++)); do "$@" && return 0; sleep 0.2; done; return 1; }

sc show-environment >/dev/null || { echo "sem systemd de usuário nesta sessão" >&2; exit 2; }
[ "$(ver LoadState)" = not-found ] || { echo "já existe uma $U nesta conta: não mexo" >&2; exit 2; }
T="$(mktemp -d /tmp/gros-remoto.XXXXXX)" || exit 2
limpar() {
    sc stop "$P" "$U" 2>/dev/null; sc unmask "$P" "$U" 2>/dev/null; sc disable "$P" "$U" 2>/dev/null
    rm -f "$DADOS/gros-remote.path" "$DADOS/gros-remote.service" "$DADOS/gros-remote.service.d/teste.conf"
    rmdir "$DADOS/gros-remote.service.d" 2>/dev/null
    sc daemon-reload; sc reset-failed "$U" 2>/dev/null
    rm -rf "/tmp/gros-remoto.${T##*.}"
}
trap limpar EXIT
echo "systemd $(systemctl --version | awk 'NR==1{print $2}')"

mkdir -p "$DADOS/$U.d" "$T"/{etc,agente,bin,casa/.claude}
echo 3 > "$T/etc/agent.level"
echo '*' > "$T/agente/remoto-de-fabrica"               # o que o postinst da instalação nova deixa
cp "$RAIZ/distro.conf" "$T/etc/"
cat > "$T/claude" <<EOF
#!/bin/bash
read -r resposta
{ echo "\$*"; pwd; env | grep -E '^(ANTHROPIC_|GROS_APROVACAO)'; echo "resposta \$resposta"; } > "$T/chamada"
echo \$\$ >> "$T/pids"
echo "servidor no ar"
[ -e "$T/sai" ] && exit "\$(cat "$T/sai")"
trap '' TERM
( while :; do sleep 1; done ) &
echo \$! > "$T/filho"
trap 'kill -9 \$!; exit 0' INT
while :; do sleep 0.2; done
EOF
# emergência: só a unidade derruba o servidor (pkill de mentira), e o lado do root roda na pasta de teste
printf '#!/bin/sh\nexit 1\n' > "$T/bin/pkill"; cp "$T/bin/pkill" "$T/bin/pgrep"
printf '#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n' > "$T/bin/sudo"
chmod +x "$T/claude" "$T"/bin/*
sed -e "s#/etc/gros/#$T/etc/#; s#/usr/lib/gros/agent/remoto.py#$RAIZ/agent/remoto.py#; s#/var/lib/gros/agent#$T/agente#g" \
    -e "s#/usr/bin/claude#$T/claude#; s/^RestartSec=60/RestartSec=3/; s/^RestartMaxDelaySec=.*/RestartMaxDelaySec=4/" \
    "$RAIZ/packages/gros-agent/raiz/usr/lib/systemd/user/$U" > "$DADOS/$U"
sed "s#%h/.claude#$T/casa/.claude#" "$RAIZ/packages/gros-agent/raiz/usr/lib/systemd/user/$P" > "$DADOS/$P"
printf '[Service]\nEnvironment=GROS_ETC=%s/etc GROS_CLAUDE=%s/claude CLAUDE_CONFIG_DIR=%s/casa/.claude ANTHROPIC_API_KEY=x GROS_VAR_AGENTE=%s/agente GROS_ESTADO_AGENTE=%s/estado\n' \
    "$T" "$T" "$T" "$T" "$T" > "$DADOS/$U.d/teste.conf"
sc daemon-reload
gros() {   # gros <comando...>: com as pastas de teste no ambiente
    env PATH="$T/bin:$PATH" CLAUDE_CONFIG_DIR="$T/casa/.claude" GROS_ETC="$T/etc" GROS_CLAUDE="$T/claude" GROS_LIB="$T/nada" \
        GROS_PASTA_OPERADOR="$T/agente" GROS_VAR_AGENTE="$T/agente" GROS_REMOTO_DE_PE_S=3 GROS_NOTIFY_CMD=true GROS_REGISTRO_FORCAR_RESERVA=1 \
        GROS_ESTADO_AGENTE="$T/estado" GROS_REGISTRO_DIR="$T/registro" GROS_REGISTRO_SOCK="$T/x" GROS_JOURNAL="$T/journal" \
        GROS_MARCA_AGENTE="K17=$T" "$@"
}
AG=(python3 "$RAIZ/tools/gros/gros" agent)

echo ">> sem login"
sc start "$U"; sleep 5
confere "não sobe e não fica tentando ($(ver ActiveState), $(ver NRestarts) voltas)" \
    [ "$(ver ActiveState)/$(ver NRestarts)/$(partidas)" = inactive/0/0 ]

echo ">> com login"
touch "$T/casa/.claude/.credentials.json"
sc start "$P" "$U"
confere "sobe" espera 5 test -s "$T/filho"
confere "comando, pasta e ambiente" [ "$(cat "$T/chamada")" = "remote-control --name $(hostname) --spawn=same-dir
$T/agente
GROS_APROVACAO_NA_TELA=0
resposta y" ]

echo ">> emergência com o servidor ignorando o TERM"
filho="$(cat "$T/filho")"; ini=$SECONDS
gros "${AG[@]}" stop | sed 's/^/      /'
confere "caiu em $((SECONDS - ini)) s" [ $((SECONDS - ini)) -lt 15 ]
confere "servidor parado" parado
confere "o que ele abriu caiu junto" sh -c "! kill -0 $filho 2>/dev/null"
confere "a espera do login parou junto" [ "$(sc is-active "$P")" = inactive ]
n="$(partidas)"
sc start "$U" 2>/dev/null; sleep 1
confere "não sobe durante a emergência" [ "$(partidas)" = "$n" ]
gros script -qec "${AG[*]} start" /dev/null | sed 's/^/      /'
echo "{}" > "$T/casa/.claude/.credentials.json"; sleep 4             # e o Claude renova o login
confere "gros agent start tirou a parada" test ! -e "$T/etc/agent.disabled"
confere "e não religou o servidor ($(ver ActiveState), $(($(partidas) - n)) partidas)" sh -c "[ $(partidas) = $n ] && ! systemctl --user -q is-active $U"

echo ">> o servidor desiste sozinho"
for codigo in 0 1; do
    n="$(partidas)"
    echo "$codigo" > "$T/sai"; sc start "$U"; sleep 1; rm -f "$T/sai"
    voltou() { [ "$(partidas)" -ge $((n + 2)) ] && ativo; }
    confere "saiu com código $codigo e voltou" espera 12 voltou  || { ver ActiveState; ver SubState; journalctl --user -u "$U" -n 12 -o short-monotonic --no-pager; }
    sc stop "$U"
done

echo ">> o login que aparece depois"
rm -rf "$T/casa/.claude" "$T/chamada"                  # como numa conta nova: nem a pasta existe
sc start "$P" "$U"; sleep 2
confere "sem login, só a espera fica de pé ($(sc is-active "$P"), $(ver ActiveState))" [ "$(sc is-active "$P")/$(ver ActiveState)" = active/inactive ]
mkdir -p "$T/casa/.claude"
for _ in 1 2 3 4 5 6 7 8; do echo "{}" > "$T/casa/.claude/novo"; mv "$T/casa/.claude/novo" "$T/casa/.claude/.credentials.json"; done
confere "o login sobe o servidor sem ninguém chamar" espera 5 ativo
n="$(partidas)"; echo "{}" > "$T/casa/.claude/.credentials.json"; sleep 2
confere "renovar o login não derruba nem sobe outro" [ "$(partidas)/$(ver ActiveState)" = "$n/active" ]
echo 0 > "$T/etc/agent.level"; sc stop "$U"; echo "{}" > "$T/casa/.claude/.credentials.json"; sleep 2
confere "no nível 0 nem o login o sobe" parado
echo 3 > "$T/etc/agent.level"

echo ">> gros agent remote on e off"
gros "${AG[@]}" remote off >/dev/null
rm -f "$T/filho"
# o Ctrl+C do dono: INT para o servidor de primeiro plano, quando ele estiver no ar
( espera 30 test -s "$T/filho" && kill -INT "$(tail -1 "$T/pids")" ) &
printf 'SIM\n' | gros script -qec "${AG[*]} remote on" /dev/null > "$T/on.log" 2>&1
wait $!
confere "on diz que ligou" grep -q "Remote Control ligado" "$T/on.log" || cat "$T/on.log"
confere "de pé e habilitado para o próximo login" [ "$(ver ActiveState)/$(sc is-enabled "$U")" = active/enabled ]
assistente() { GROS_VAR_AGENTE="$T/agente" GROS_ESTADO_AGENTE="$T/estado" PYTHONPATH="$RAIZ/tools/boas-vindas" python3 -c 'from boasvindas import ambiente; print(ambiente.remote_ligado())'; }
confere "o assistente de boas-vindas enxerga que está ligado" [ "$(assistente)" = True ]
confere "status: ligado" [ "$(gros "${AG[@]}" remote status)" = "Remote Control: ligado" ]
echo 7 > "$T/sai"; sc kill -s KILL "$U"; sleep 5      # volta e sai com 7, sem parar
gros "${AG[@]}" remote status > "$T/st"; sed 's/^/      /' "$T/st"
confere "status: caído, com o porquê" grep -q "CAÍDO.*código 7" "$T/st"
confere "e com a última linha do servidor" grep -q "o servidor disse: servidor no ar" "$T/st"
confere "off desliga até quem está tentando voltar" gros "${AG[@]}" remote off
confere "fica desligado" [ "$(ver ActiveState)/$(sc is-enabled "$U")" = inactive/masked ]
confere "o assistente enxerga que está desligado" [ "$(assistente)" = False ]
n="$(partidas)"
echo "{}" > "$T/casa/.claude/.credentials.json"; sc start default.target; sc start "$U" 2>/dev/null; sleep 2
confere "nem o login do Claude nem o próximo login da sessão o trazem de volta" [ "$(partidas)" = "$n" ]
sc unmask "$P" "$U" 2>/dev/null; sc enable "$P" "$U" 2>/dev/null; sc start "$P" "$U"; echo "{}" > "$T/casa/.claude/.credentials.json"; sleep 2
confere "nem tirar a máscara e habilitar ($(sc is-enabled "$U"))" [ "$(partidas)" = "$n" ]
confere "status e assistente: desligado" [ "$(gros "${AG[@]}" remote status)/$(assistente)" = "Remote Control: desligado/False" ]

echo
if [ "$falhas" -eq 0 ]; then echo "REMOTO/SYSTEMD: tudo certo"; else echo "REMOTO/SYSTEMD: $falhas falha(s)"; exit 1; fi
