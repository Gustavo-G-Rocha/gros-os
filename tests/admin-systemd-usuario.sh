#!/bin/bash
# servico_criar contra o systemd de usuário DE VERDADE, e rede_teste contra a internet de verdade (ADR 0050).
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
    systemctl --user daemon-reload
    rm -rf "${T:?}"
}
trap limpar EXIT
systemctl --user show-environment >/dev/null || { echo "sem systemd de usuário nesta sessão" >&2; exit 2; }

mkdir -p "$U" "$T/etc"; echo 3 > "$T/etc/agent.level"; cp "$RAIZ/distro.conf" "$T/etc/"
mcp() {
    env GROS_ETC="$T/etc" GROS_ESTADO="$T/estado" GROS_ESTADO_AGENTE="$T/agente" GROS_REGISTRO_DIR="$T/registro" GROS_REGISTRO_SOCK="$T/sem.sock" \
        GROS_JOURNAL="$T/journal" GROS_PASTA_OPERADOR="$PWD" python3 "$RAIZ/tests/mcp_cliente.py" "$@"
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
echo
[ "$falhas" -eq 0 ] && echo "ADMIN NO SYSTEMD DE USUÁRIO: tudo certo" || { echo "ADMIN NO SYSTEMD DE USUÁRIO: $falhas falha(s)"; exit 1; }
