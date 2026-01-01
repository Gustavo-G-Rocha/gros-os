#!/bin/bash
# `gros mode ros|normal` contra o systemd de usuário DE VERDADE (não os falsos do pytest), sem tela:
# cria uma unidade de usuário de teste, faz o Modo ROS pará-la e pôr as variáveis do ROS no ambiente do
# systemd, e confere que o `normal` religa e tira tudo. Não mexe em serviço do sistema nem em perfil de
# energia (o ros.conf do teste só liga "rotinas sincronizacao ambiente"). Usuário comum com sessão (SSH serve).
# Não é parte do `make teste`. Uso: tests/modo-systemd-usuario.sh
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
UNI=gros-teste-sincronizacao-$$.service
ROT=gros-teste-rotina-$$.service
T="$(mktemp -d)"
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
limpar() {
    systemctl --user stop "$UNI" "$ROT" >/dev/null 2>&1
    rm -f "$HOME/.config/systemd/user/$UNI"
    systemctl --user daemon-reload
    systemctl --user unset-environment GROS_MODO >/dev/null 2>&1
    rm -rf "$T"
}
trap limpar EXIT

systemctl --user show-environment >/dev/null || { echo "sem systemd de usuário nesta sessão" >&2; exit 2; }
mkdir -p "$HOME/.config/systemd/user" "$T/cfg/gros" "$T/etc" "$T/run"
printf '[Unit]\nDescription=GROS teste (sincronizacao falsa)\n[Service]\nExecStart=/bin/sleep 3600\n' \
    > "$HOME/.config/systemd/user/$UNI"
systemctl --user daemon-reload
systemctl --user start "$UNI"
# rotina de mentira: oneshot, como as de verdade (fica em "activating" enquanto roda)
systemd-run --user --quiet --no-block --unit="$ROT" -p Type=oneshot /bin/sleep 3600
cp "$RAIZ/distro.conf" "$RAIZ/packages/gros-core/raiz/etc/gros/ros.conf" "$T/etc/"
printf '[modo ros]\nacoes = rotinas sincronizacao ambiente\n[modo]\nrotinas = gros-teste-rotina-*.service\nsincronizacao = gros-teste-sincronizacao-*.service\n' \
    > "$T/cfg/gros/ros.conf"

g() {
    env -u WAYLAND_DISPLAY -u DISPLAY GROS_ETC="$T/etc" GROS_LIB="$T/sem-lib" GROS_RUN="$T/run" \
        XDG_CONFIG_HOME="$T/cfg" XDG_STATE_HOME="$T/estado" python3 "$RAIZ/tools/gros/gros" "$@"
}
antes="$(systemctl --user show-environment | sort)"

echo ">> gros mode ros"
g mode ros
[ "$(systemctl --user is-active "$UNI")" = inactive ] && ok "unidade de usuário parada" || falha "unidade continua ativa"
[ "$(systemctl --user show -P ActiveState "$ROT")" = inactive ] && ok "rotina oneshot interrompida, sem ficar como falha" \
    || falha "rotina: $(systemctl --user show -P ActiveState "$ROT")"
amb="$(systemctl --user show-environment)"
grep -qx 'ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST' <<< "$amb" && ok "ROS_AUTOMATIC_DISCOVERY_RANGE no systemd" || falha "faltou a descoberta"
grep -qx 'GROS_MODO=ros' <<< "$amb" && ok "GROS_MODO=ros no systemd" || falha "faltou GROS_MODO"
grep -q '^MAKEFLAGS=-j' <<< "$amb" && ok "MAKEFLAGS pela RAM: $(grep '^MAKEFLAGS' <<< "$amb")" || echo "  --    MAKEFLAGS já existia (respeitado)"
g mode is-not ros; [ $? = 1 ] && ok "is-not ros = 1 (rotinas não rodam)" || falha "is-not ros"

echo ">> gros mode normal"
g mode normal
[ "$(systemctl --user is-active "$UNI")" = active ] && ok "unidade religada" || falha "unidade não voltou"
[ "$(systemctl --user show-environment | sort)" = "$antes" ] && ok "ambiente do systemd igual ao de antes" || {
    falha "ambiente mudou:"; diff <(echo "$antes") <(systemctl --user show-environment | sort); }
g mode is-not ros && ok "is-not ros = 0" || falha "is-not ros depois"

echo
if [ "$falhas" -eq 0 ]; then echo "MODO/SYSTEMD: tudo certo"; else echo "MODO/SYSTEMD: $falhas falha(s)"; exit 1; fi
