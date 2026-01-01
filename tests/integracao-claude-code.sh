#!/bin/bash
# Integração com o Claude Code DE VERDADE, num chroot próprio do Ubuntu 26.04 (root + internet).
#
# Instala gros-core + gros-agent + gros-mcp e o claude-code do repositório apt OFICIAL da Anthropic — a chave só
# entra se a impressão digital bater com a da documentação (code.claude.com/docs/en/setup, conferida em
# 22/11/2026). Depois, como usuário comum: registra o gros-mcp (registrar) e pede ao próprio Claude Code para
# conectar no servidor (claude mcp list/get, nos dois motores MCP) e validar a configuração (claude doctor).
# NÃO faz login, não usa token nem credencial: só o cliente MCP e o validador de configuração do Claude Code.
# Os hooks chamados pelo Claude Code são provados por tests/contrato-claude-code.sh.
#
# Uso (root): tests/integracao-claude-code.sh [dir-do-chroot-base] [dir-de-trabalho]
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${2:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$RAIZ"/dist/gros-mcp_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/integracao-claude.XXXXXX")"
. "$RAIZ/tests/contrato/montagens.sh"
. "$RAIZ/tests/contrato/instalar.sh"
limpar() {
    for m in dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; dev_proprio "$T"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"

usuario() { chroot "$T" /usr/sbin/runuser -u teste -- /usr/bin/env -i -C /home/teste PATH=/usr/bin:/bin HOME=/home/teste USER=teste LC_ALL=C.UTF-8 "$@"; }
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }

echo ">> pacotes do GROS + curl/gnupg"
dentro apt-get update -qq
instalar_debs "$T/tmp/apt.log" +curl +gnupg +ca-certificates gros-core gros-agent gros-mcp

echo ">> claude-code do repositório da Anthropic (chave conferida)"
instalar_claude "$T/tmp/claude.log"
ok "chave $DIGITAL"
echo "  claude: $(dentro claude --version 2>&1 | head -1)"

echo ">> usuário comum registra o gros-mcp (escopo do usuário)"
dentro useradd -m -s /bin/bash teste
dentro usermod -aG gros-agent teste
usuario /usr/lib/gros/mcp/registrar > "$T/tmp/reg.txt" 2>&1 && ok "registrar" || { falha "registrar"; cat "$T/tmp/reg.txt"; }
grep -q '"gros"' "$T/home/teste/.claude.json" 2>/dev/null && ok "gros em ~/.claude.json" || falha "gros em ~/.claude.json"
test ! -e "$T/etc/claude-code/managed-mcp.json" && ok "sem managed-mcp.json" || falha "sem managed-mcp.json"

# o "mcp list" só chama os servidores numa pasta em que o dono já respondeu à tela de confiança
python3 - "$T/home/teste/.claude.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
d.setdefault("projects", {}).setdefault("/home/teste", {})["hasTrustDialogAccepted"] = True
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(d, f)
PY

echo ">> o Claude Code conecta no servidor"
for motor in v1 v2; do
    usuario env MCP_SDK_GENERATION=$motor MCP_TIMEOUT=60000 timeout 180 claude mcp list > "$T/tmp/lista-$motor.txt" 2>&1 || true
    echo "  [$motor] $(grep -i 'gros' "$T/tmp/lista-$motor.txt" | head -1)"
    grep -iE 'gros.*(connected|✓)' "$T/tmp/lista-$motor.txt" >/dev/null && ok "claude mcp list ($motor): gros conectado" \
        || falha "claude mcp list ($motor): gros conectado"
done
usuario timeout 120 claude mcp get gros > "$T/tmp/get.txt" 2>&1 || true
grep -q '/usr/lib/gros/mcp/gros-mcp' "$T/tmp/get.txt" && ok "claude mcp get gros" || falha "claude mcp get gros"
usuario timeout 180 claude doctor > "$T/tmp/doctor.txt" 2>&1 || true
if grep -qiE 'managed-settings.*(invalid|error|could not be parsed)' "$T/tmp/doctor.txt"; then
    falha "claude doctor: configuração gerenciada inválida"
else
    ok "claude doctor sem erro na configuração gerenciada"
fi

echo ">> sem o gros-agent, o Claude Code continua inteiro"
dentro apt-get remove -y -qq gros-agent > "$T/tmp/remove.txt" 2>&1 && ok "apt remove gros-agent" || { falha "apt remove gros-agent"; tail -5 "$T/tmp/remove.txt"; }
usuario timeout 180 claude doctor > "$T/tmp/doctor-sem.txt" 2>&1 && r=0 || r=$?
if [ "$r" = 0 ] && ! grep -qiE 'usr/lib/gros/agent|managed-settings.*(invalid|error|could not be parsed)' "$T/tmp/doctor-sem.txt" \
    && ! ls "$T"/etc/claude-code/managed-settings.d/*.json >/dev/null 2>&1; then
    ok "claude doctor limpo depois de remover"
else
    falha "claude doctor limpo depois de remover (código $r)"
fi

{ for f in reg lista-v1 lista-v2 get doctor remove doctor-sem; do echo "--- $f"; head -c 4000 "$T/tmp/$f.txt"; echo; done; } > "$TRAB/integracao-claude-ultima.log" 2>&1 || true
echo
if [ "$falhas" -eq 0 ]; then echo "INTEGRAÇÃO CLAUDE CODE: tudo certo"; else echo "INTEGRAÇÃO CLAUDE CODE: $falhas falha(s) (saídas em $TRAB/integracao-claude-ultima.log)"; exit 1; fi
