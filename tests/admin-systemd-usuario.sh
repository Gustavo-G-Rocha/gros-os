#!/bin/bash
# servico_criar contra o systemd de usuário DE VERDADE, rede_teste contra a internet de verdade e, com o podman instalado,
# dev_container com a imagem de verdade (baixa uns 300 MB), criado e desfeito pelo `gros changes undo` num terminal (ADR 0050).
# Cria serviços de teste com nome próprio, confere que rodam, param na parada de emergência e somem ao remover. O servidor
# roda da árvore, com configuração, histórico e estado numa pasta temporária: nada do agente instalado é tocado.
# Usuário comum com sessão (SSH serve) e internet. Não é parte do `make teste`. Uso: tests/admin-systemd-usuario.sh
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
N="teste-k42-$$"
U="${HOME:?}/.config/systemd/user"
T="$(mktemp -d)"
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; return 1; fi; }
limpar() {
    systemctl --user disable --now "$N.service" "$N-hora.timer" >/dev/null 2>&1
    rm -f "${U:?}/${N:?}.service" "${U:?}/${N:?}-hora.service" "${U:?}/${N:?}-hora.timer"
    systemctl --user stop "gros-tarefa-conteiner-$N.service" >/dev/null 2>&1
    systemctl --user daemon-reload
    if command -v podman >/dev/null; then podman rm --force --ignore -t 0 "gros-$N" >/dev/null 2>&1; fi
    rm -rf "${T:?}" "${HOME:?}/conteineres/${N:?}"
}
trap limpar EXIT
systemctl --user show-environment >/dev/null || { echo "sem systemd de usuário nesta sessão" >&2; exit 2; }

mkdir -p "$U" "$T/etc"; echo 3 > "$T/etc/agent.level"; cp "$RAIZ/distro.conf" "$T/etc/"
isolado() {
    env GROS_ETC="$T/etc" GROS_ESTADO="$T/estado" GROS_ESTADO_AGENTE="$T/agente" GROS_REGISTRO_DIR="$T/registro" GROS_REGISTRO_SOCK="$T/sem.sock" \
        GROS_JOURNAL="$T/journal" GROS_AGENT_DIR="$RAIZ/agent" GROS_PASTA_OPERADOR="$PWD" "$@"
}
mcp() { isolado python3 "$RAIZ/tests/mcp_cliente.py" "$@"; }
desfazer() {     # o dono, num terminal de verdade, sem tela: desfaz a ação cuja resposta está em $1
    local id; id="$(sed -n 's/^ *"registro": "\(ag-[0-9a-f]*\)".*/\1/p' "$1" | head -1)"
    printf 'SIM\n' | isolado env -u DISPLAY -u WAYLAND_DISPLAY script -qec "python3 '$RAIZ/tools/gros/gros' changes undo $id" /dev/null
}
ativo() { systemctl --user is-active "$1" 2>/dev/null; }

echo ">> serviço que liga no login"
mcp servico_criar "{\"nome\":\"$N\",\"comando\":[\"sleep\",\"3600\"],\"quando\":\"no_login\",\"reiniciar\":true}" > "$T/criar.txt"
confere "criado sem erro" grep -q '^## servico_criar ok' "$T/criar.txt" || cat "$T/criar.txt"
confere "rodando" test "$(ativo "$N.service")" = active
confere "habilitado para o próximo login" test "$(systemctl --user is-enabled "$N.service")" = enabled
PID="$(systemctl --user show -P MainPID "$N.service")"
confere "com a marca que a parada de emergência procura" grep -qz '^GROS_MCP_PROGRAMA=1$' "/proc/$PID/environ"
[ "${PID:-0}" -gt 1 ] && kill -9 "$PID"
sleep 2
for _ in $(seq 30); do [ "$(ativo "$N.service")" = active ] && break; sleep 1; done
confere "reiniciar: volta depois de morrer, com outro processo" test "$(ativo "$N.service")" = active -a "$(systemctl --user show -P MainPID "$N.service")" != "$PID"

echo ">> unidade alheia e nome gros-*"
printf '[Service]\nExecStart=/bin/true\n' > "$U/$N-hora.service"
mcp servico_criar "{\"nome\":\"$N-hora\",\"comando\":[\"true\"],\"quando\":\"manual\"}" > "$T/alheia.txt"
confere "unidade do dono não é trocada" test "$(grep -c '^## servico_criar ERRO' "$T/alheia.txt")$(wc -l < "$U/$N-hora.service")" = 12
rm -f "${U:?}/${N:?}-hora.service"
mcp servico_criar '{"nome":"gros-teste-k42","comando":["true"],"quando":"manual"}' > "$T/gros.txt"
confere "nome gros-* recusado" test "$(grep -c '^## servico_criar ERRO' "$T/gros.txt")" = 1 -a ! -e "$U/gros-teste-k42.service"

echo ">> serviço com horário"
mcp servico_criar "{\"nome\":\"$N-hora\",\"comando\":[\"sh\",\"-c\",\"echo \\\"rodou \$((40+2)) 100%\\\" > $T/saida\"],\"quando\":\"horario\",\"horario\":\"*:*:0/5\"}" > "$T/hora.txt"
confere "criado sem erro" grep -q '^## servico_criar ok' "$T/hora.txt" || cat "$T/hora.txt"
for _ in $(seq 90); do [ -s "$T/saida" ] && break; sleep 1; done
confere "o timer disparou e o comando chegou inteiro" test "$(cat "$T/saida" 2>/dev/null)" = "rodou 42 100%"

echo ">> remover"
mcp servico_criar "{\"acao\":\"remover\",\"nome\":\"$N\"}" servico_criar "{\"acao\":\"remover\",\"nome\":\"$N-hora\"}" > "$T/remover.txt"
confere "removidos sem erro" test "$(grep -c '^## servico_criar ok' "$T/remover.txt")" = 2 || cat "$T/remover.txt"
confere "processo parado" test "$(ativo "$N.service")" != active
confere "nenhum arquivo ficou" test -z "$(find "$U" -name "$N*" 2>/dev/null)"

echo ">> rede_teste na internet de verdade"
mcp rede_teste '{}' | tee "$T/rede.txt"
confere "respondeu sem erro" grep -q '^## rede_teste ok' "$T/rede.txt"

conteiner() { podman ps --all --format '{{.Names}} {{.State}}' | grep "^gros-$N "; }
rodando() { [ "$(ativo "gros-tarefa-conteiner-$N.service")" = active ]; }
if command -v podman >/dev/null; then
    echo ">> contêiner desfeito com o download andando"
    mcp dev_container "{\"acao\":\"criar\",\"nome\":\"$N\"}" > "$T/c1.txt"
    confere "criar volta na hora, com o download andando" rodando || cat "$T/c1.txt"
    desfazer "$T/c1.txt" > "$T/u1.txt"; COD=$?
    confere "undo num terminal, sem tela: feito" test "$COD" = 0 || cat "$T/u1.txt"
    confere "disse que parou o download" grep -q 'parou o download' "$T/u1.txt"
    confere "o download parou" test "$(rodando && echo sim)" = ""
    sleep 10
    confere "e nenhum contêiner nasceu depois" test -z "$(conteiner)"

    echo ">> contêiner pronto, usado e desfeito"
    mcp dev_container "{\"acao\":\"criar\",\"nome\":\"$N\"}" > "$T/c2.txt"
    for _ in $(seq 600); do rodando || break; sleep 1; done
    confere "criado com a imagem de verdade" test -n "$(conteiner)" || mcp dev_container "{\"acao\":\"estado\",\"nome\":\"$N\"}"
    mcp dev_container "{\"acao\":\"iniciar\",\"nome\":\"$N\"}" > "$T/c3.txt"
    confere "ligou" grep -q '^## dev_container ok' "$T/c3.txt" || cat "$T/c3.txt"
    confere "é o ROS Humble" test "$(podman exec "gros-$N" /ros_entrypoint.sh printenv ROS_DISTRO)" = humble
    podman exec "gros-$N" touch /trabalho/de-dentro
    confere "a pasta é a mesma, e o arquivo é do dono" test "$(stat -c %U "$HOME/conteineres/$N/de-dentro")" = "$(id -un)"
    confere "não enxerga a pasta pessoal" test "$(podman exec "gros-$N" sh -c "ls -d '$HOME/.config' 2>/dev/null")" = ""
    desfazer "$T/c2.txt" > "$T/u2.txt"; COD=$?
    confere "undo num terminal, sem tela: feito" test "$COD" = 0 || cat "$T/u2.txt"
    confere "avisou o que some" grep -q 'ATENÇÃO: some o contêiner' "$T/u2.txt"
    confere "o contêiner sumiu" test -z "$(conteiner)"
    confere "a pasta do projeto ficou" test -e "$HOME/conteineres/$N/de-dentro"
else
    echo ">> contêiner: PULADO, sem o podman aqui"
fi
echo
[ "$falhas" -eq 0 ] && echo "ADMIN NO SYSTEMD DE USUÁRIO: tudo certo" || { echo "ADMIN NO SYSTEMD DE USUÁRIO: $falhas falha(s)"; exit 1; }
