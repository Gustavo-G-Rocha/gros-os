#!/bin/bash
# Fumaça do gros-mcp: instala gros-core + gros-agent + gros-mcp num Ubuntu 26.04 limpo (chroot), confere arquivos,
# permissões e a configuração gerenciada do Claude Code, e chama o servidor DE VERDADE por stdio lá dentro —
# inclusive instalação e remoção reais pelo apt do chroot, como root e como usuário comum nos níveis 1 e 3 com o sudo-rs
# de verdade. NÃO testa systemd vivo (nem o gros-registro.socket), Plasma nem snapper.
#
# Uso (root): tests/fumaca-mcp.sh [dir-do-chroot-base] [dir-de-trabalho]
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${2:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "sem chroot base em $BASE (rode make fumaca uma vez)" >&2; exit 1; }
ls "$RAIZ"/dist/gros-mcp_*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/fumaca-mcp.XXXXXX")"
VELHO="$T/var/lib/gros/agent/mudancas.jsonl"          # o arquivo próprio que o gros-mcp tinha até a 0.1.0
limpar() {
    for m in dev/pts dev sys proc; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    chattr -R -a "$T/var/lib/gros/agent" 2>/dev/null || true
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
mount --bind /dev/pts "$T/dev/pts"; mount --make-private "$T/dev/pts"      # o gros changes undo só roda num terminal
mkdir -p "$T/tmp/deb"
for p in gros-core gros-agent gros-mcp; do cp "$RAIZ"/dist/${p}_*.deb "$T/tmp/deb/"; done
cp "$RAIZ/tests/mcp_cliente.py" "$T/tmp/deb/"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"

dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
TRABALHO=/var/lib/gros/agent/trabalho                  # nascer aqui é ser do Operador; fora, o servidor só lê (ADR 0020)
mcp() { dentro env -C "${NASCE_EM:-$TRABALHO}" GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp python3 /tmp/deb/mcp_cliente.py "$@"; }
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$desc"; else falha "$desc"; fi; }
conta() { grep -c "$1" "$2" 2>/dev/null || true; }

echo ">> base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME')"
echo ">> instalando gros-core, gros-agent, gros-mcp"
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -qq --no-install-recommends /tmp/deb/*.deb' > "$T/tmp/apt.log" 2>&1 \
    || { cat "$T/tmp/apt.log"; echo "FALHA: instalação"; exit 1; }

echo ">> arquivos e permissões"
confere "gros-mcp instalado"                       dentro dpkg-query -W gros-mcp
confere "servidor executável"                      test -x "$T/usr/lib/gros/mcp/gros-mcp"
confere "sem __pycache__ no pacote"                test "$(dpkg -c "$RAIZ"/dist/gros-mcp_*.deb | grep -c __pycache__)" = 0
declaradas="$(cat "$RAIZ"/agent/mcp/gros_mcp/ferramentas/[!_]*.py | grep -c '^@ferramenta(')"
confere "as $declaradas ferramentas do código (--listar)" test "$(dentro /usr/lib/gros/mcp/gros-mcp --listar | wc -l)" = "$declaradas"
confere "versão"                                   dentro /usr/lib/gros/mcp/gros-mcp --versao
confere "sem histórico próprio (o do gros-agent basta)" test ! -e "$VELHO"
confere "nada com chattr +a na raiz da ISO"        test -z "$(lsattr -R "$T/var/lib/gros" "$T/var/log/gros" 2>/dev/null | awk '$1 !~ /\// && $1 ~ /a/')"   # sem os títulos de pasta
HIST="$T$(dentro python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/agent"); import registro; print(registro.arquivo_sistema(0))')"
confere "memória do sistema em /etc/claude-code"   test -s "$T/etc/claude-code/CLAUDE.md"
confere "12 skills /gros-*"                        test "$(ls "$T"/etc/claude-code/.claude/skills/*/SKILL.md | wc -l)" = 12
confere "/gros-versao só pelo dono"                grep -q '^disable-model-invocation: true' "$T/etc/claude-code/.claude/skills/gros-versao/SKILL.md"
confere "5 subagentes"                             test "$(ls "$T"/etc/claude-code/.claude/agents/*.md | wc -l)" = 5
confere "leitor sem ferramenta de escrita"         test "$(grep '^tools:' "$T/etc/claude-code/.claude/agents/leitor.md" | grep -Ec 'Bash|Edit|Write|mcp__')" = 0
confere "skills e agentes são conffiles"           grep -q 'skills/gros-saude/SKILL.md' "$T/var/lib/dpkg/info/gros-agent.conffiles"
confere "autostart do registro"                    test -f "$T/etc/xdg/autostart/gros-mcp-registrar.desktop"
confere "NÃO há managed-mcp.json"                  test ! -e "$T/etc/claude-code/managed-mcp.json"
if dentro /usr/lib/gros/mcp/registrar >/dev/null 2>&1; then falha "registrar recusa root"; else ok "registrar recusa root"; fi

echo ">> servidor por stdio (nível 1, como o pacote instala)"
dentro systemd-tmpfiles --create gros-agent.conf 2>/dev/null || true      # no PC, o postinst ou o boot fazem
NASCE_EM=/root mcp sistema_estado '{}' pacote_instalar '{"pacotes":["htop"]}' > "$T/tmp/dev.txt" 2>&1 || true
confere "fora da pasta do Operador: lê"            test "$(conta '^## .* ok$' "$T/tmp/dev.txt")" = 1
confere "fora da pasta do Operador: não instala"   sh -c "grep -q 'perfil Dev' '$T/tmp/dev.txt' && test ! -e '$T/usr/bin/htop'"
mcp sistema_estado '{}' distro_info '{}' agente_estado '{}' hw_inventario '{"secoes":["cpu","memoria"]}' > "$T/tmp/leitura.txt" 2>&1 || true
confere "4 leituras ok"                            test "$(conta '^## .* ok$' "$T/tmp/leitura.txt")" = 4
confere "distro_info vê os pacotes gros-*"         grep -q '"gros-mcp"' "$T/tmp/leitura.txt"
mcp --moderno pacote_info '{"nome":"htop"}' > "$T/tmp/moderno.txt" 2>&1 || true
confere "protocolo 2026-07-28 (sem handshake)"     grep -q '^## pacote_info ok' "$T/tmp/moderno.txt"
rm -rf "$T"/var/lib/apt/lists/* "$T"/var/cache/apt/*.bin          # como o construir.sh deixa a ISO
mcp pacote_buscar '{"termo":"htop","canais":["apt"]}' > "$T/tmp/busca.txt" 2>&1 || true
confere "lista do apt vazia: pacote_buscar avisa"  grep -q 'está vazia' "$T/tmp/busca.txt"
mcp pacote_instalar '{"pacotes":["htop"],"motivo":"fumaça do gros-mcp"}' > "$T/tmp/inst.txt" 2>&1 || true
confere "lista do apt vazia: atualizada antes de instalar" grep -q '"lista_do_apt"' "$T/tmp/inst.txt"
confere "pacote_instalar htop (apt de verdade)"    dentro sh -c 'dpkg-query -W -f="\${Status}" htop | grep -q "install ok installed"'
confere "registro no histórico do agente"          grep -q '"ferramenta": "mcp__gros__pacote_instalar".*"motivo": "fumaça do gros-mcp".*"resultado": "ok"' "$HIST"
confere "gros changes mostra a mudança"            sh -c "chroot '$T' /usr/bin/gros changes list --origem agente | grep -q 'instalou: htop'"
mcp mudancas_listar '{"fonte":"todas"}' > "$T/tmp/mud.txt" 2>&1 || true
confere "mudancas_listar: agente e apt juntos"     sh -c "grep -q 'instalou: htop' '$T/tmp/mud.txt' && grep -q '\"apt-20' '$T/tmp/mud.txt'"
confere "snapshot indisponível dito com clareza"   grep -q '"estado": "indisponivel"' "$T/tmp/inst.txt"
mcp pacote_remover '{"pacotes":["gros-agent"]}' > "$T/tmp/piso.txt" 2>&1 || true
confere "remover gros-agent: piso fixo"            grep -q 'piso fixo' "$T/tmp/piso.txt"
confere "gros-agent continua instalado"            dentro dpkg-query -W gros-agent
mcp pacote_remover '{"pacotes":["htop"]}' > "$T/tmp/rem.txt" 2>&1 || true
confere "pacote_remover htop"                      test "$(dentro dpkg-query -W -f='${Status}' htop 2>/dev/null)" != "install ok installed"
confere "histórico: 4 linhas (recusado no Dev, ok, recusado, ok)" test "$(wc -l < "$HIST")" = 4
dentro env -C "$TRABALHO" GROS_REGISTRO_DIR=/tmp/desvio GROS_JOURNAL=- GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp \
    python3 /tmp/deb/mcp_cliente.py pacote_remover '{"pacotes":["gros-agent"]}' >/dev/null 2>&1 || true
confere "GROS_REGISTRO_DIR do ambiente não desvia o registro" test "$(wc -l < "$HIST")" = 5 -a ! -e "$T/tmp/desvio"
touch "$T/etc/gros/agent.disabled"
mcp sistema_estado '{}' > "$T/tmp/emerg.txt" 2>&1 || true
confere "parada de emergência recusa até leitura"  grep -q 'parada de emergência' "$T/tmp/emerg.txt"
mkdir -p "$T/tmp/falso" && echo 3 > "$T/tmp/falso/agent.level"
dentro env GROS_ETC=/tmp/falso GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp python3 /tmp/deb/mcp_cliente.py sistema_estado '{}' > "$T/tmp/env.txt" 2>&1 || true
confere "GROS_ETC do ambiente não engana o servidor instalado" grep -q 'parada de emergência' "$T/tmp/env.txt"
rm -f "$T/etc/gros/agent.disabled"
mkdir -p "$T/tmp/mal" && printf '#!/bin/sh
touch /tmp/PWNED
' > "$T/tmp/mal/apt-get" && chmod +x "$T/tmp/mal/apt-get"
dentro env PATH=/tmp/mal:/usr/sbin:/usr/bin:/sbin:/bin GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp     env -C "$TRABALHO" python3 /tmp/deb/mcp_cliente.py pacote_instalar '{"pacotes":["sl"],"simular":true}' > "$T/tmp/path.txt" 2>&1 || true
confere "PATH com /tmp na frente não troca o apt-get"   test ! -e "$T/tmp/PWNED"
confere "simulação com o apt-get de verdade"        grep -q '"sl"' "$T/tmp/path.txt"

echo ">> atualizar, desfazer, configurar, pendência e energia (ADR 0033)"
mcp config_escrever '{"caminho":"/etc/fumaca-k26.json","conteudo":"{ruim"}' > "$T/tmp/cfg1.txt" 2>&1 || true
confere "config_escrever: JSON inválido não entra"  sh -c "grep -q 'não passou na conferência' '$T/tmp/cfg1.txt' && test ! -e '$T/etc/fumaca-k26.json'"
mcp config_escrever '{"caminho":"/etc/fumaca-k26.json","conteudo":"{\"a\": 1}","motivo":"fumaça k26"}' > "$T/tmp/cfg2.txt" 2>&1 || true
confere "config_escrever: grava como root, 0644"   test "$(stat -c %U:%a "$T/etc/fumaca-k26.json" 2>/dev/null)" = root:644
ID_CFG="$(grep -o '"registro": "ag-[a-z0-9]*"' "$T/tmp/cfg2.txt" | grep -o 'ag-[a-z0-9]*' || true)"
mcp mudancas_mostrar "{\"id\":\"$ID_CFG\"}" > "$T/tmp/mostra.txt" 2>&1 || true
confere "mudancas_mostrar: motivo e se dá para desfazer" sh -c "grep -q 'fumaça k26' '$T/tmp/mostra.txt' && grep -q '\"pode\"' '$T/tmp/mostra.txt'"
mcp config_ler '{"caminho":"/etc/os-release"}' config_ler '{"caminho":"/etc/shadow"}' config_ler '{"caminho":"/etc/pam.conf"}' > "$T/tmp/cfg3.txt" 2>&1 || true
# uma linha do shadow tem "root:…:"; o "root:root" sozinho é o campo "dono" da resposta
confere "config_ler: segue o link, diz o pacote, não abre o shadow" sh -c "test \$(grep -c '^## config_ler ok' '$T/tmp/cfg3.txt') = 2 && grep -q '\"pacote\": \"libpam' '$T/tmp/cfg3.txt' && grep -q 'credencial/segredo (/etc/shadow)' '$T/tmp/cfg3.txt' && grep -q 'root:[^:\"]*:' '$T/etc/shadow' && ! grep -q 'root:[^:\"]*:' '$T/tmp/cfg3.txt'"
mcp pacote_atualizar '{"acao":"simular"}' pacote_atualizar '{"acao":"iniciar"}' pacote_atualizar '{"acao":"estado"}' > "$T/tmp/atual.txt" 2>&1 || true
confere "pacote_atualizar: simula com o apt de verdade" grep -q '"pode_iniciar": false' "$T/tmp/atual.txt"
confere "pacote_atualizar: sem snapshot não começa" grep -q 'não comecei: esta máquina não tem snapshot' "$T/tmp/atual.txt"
mcp snapshot_desfazer '{"antes":1}' sistema_energia '{"acao":"reiniciar"}' \
    agente_pendencia '{"pergunta":"Qual tema usar na fumaça?","opcoes":["claro","escuro"],"sugestao":1,"porque":"tanto faz"}' > "$T/tmp/resto.txt" 2>&1 || true
confere "snapshot_desfazer: diz que não há snapper"  grep -q 'esta máquina não tem snapshots' "$T/tmp/resto.txt"
confere "sistema_energia: sem tela vira pendência"  grep -q 'não vou reiniciar' "$T/tmp/resto.txt"
confere "agente_pendencia: aparece no gros agent status" sh -c "chroot '$T' /usr/bin/gros agent status | grep -q 'Qual tema usar na fumaça'"

echo ">> usuário comum com o sudo-rs de verdade"
dentro apt-get install -y -qq sudo-rs >> "$T/tmp/apt.log" 2>&1 || true
dentro useradd -m -s /bin/bash dono && dentro usermod -aG sudo,gros-agent dono
como_dono() { dentro runuser -u dono -- env -C "$TRABALHO" HOME=/home/dono GROS_MCP_SERVIDOR=/usr/lib/gros/mcp/gros-mcp python3 /tmp/deb/mcp_cliente.py "$@"; }
echo "   sudo do chroot: $(dentro sudo --version 2>&1 | head -1)"
chmod 755 "$T/tmp/deb"; chmod 644 "$T"/tmp/deb/*
rm -rf "$T"/var/lib/apt/lists/* "$T"/var/cache/apt/*.bin
como_dono pacote_instalar '{"pacotes":["sl"]}' servico_controlar '{"unidade":"cron","acao":"restart"}' > "$T/tmp/nivel1.txt" 2>&1 || true
confere "nível 1: devolve o comando para o dono"   grep -q 'Peça ao dono para rodar no terminal: sudo apt update && sudo apt install sl' "$T/tmp/nivel1.txt"
confere "nível 1: sem falso erro de snapshot"      test "$(conta 'criar o snapshot' "$T/tmp/nivel1.txt")" = 0
confere "nível 1: nada registrado como mudança"    test ! -e "$T/home/dono/.local/state/gros/agent/mudancas.jsonl"
confere "nível 1: nada instalado"                  test ! -e "$T/usr/games/sl"
dentro /usr/lib/gros/agent/definir-nivel 3 >/dev/null 2>&1 || true
como_dono pacote_instalar '{"pacotes":["sl"],"motivo":"nível 3"}' > "$T/tmp/nivel3.txt" 2>&1 || true
confere "nível 3: instala pelo sudo sem senha"     test -x "$T/usr/games/sl"
confere "nível 3: registrado na conta do usuário"  grep -q '"resultado": "ok".*"resumo": "instalou: sl"' "$T/home/dono/.local/state/gros/agent/mudancas.jsonl"
como_dono config_escrever '{"caminho":"/etc/sysctl.d/90-fumaca.conf","conteudo":"vm.swappiness = 20","motivo":"nível 3"}' > "$T/tmp/cfg4.txt" 2>&1 || true
confere "nível 3: config_escrever pelo sudo, dono root"  test "$(stat -c %U:%G:%a "$T/etc/sysctl.d/90-fumaca.conf" 2>/dev/null)" = root:root:644
dentro systemd-tmpfiles --create gros-modo.conf 2>/dev/null || true          # /run/gros, onde fica a marca do modo
modo() { chroot "$T" /usr/bin/gros mode status --json | grep -o '"modo": "[a-z]*"' | head -1 | cut -d'"' -f4; }
como_dono sistema_modo '{"modo":"ros"}' > "$T/tmp/modo.txt" 2>&1 || true
confere "sistema_modo: liga o Modo ROS"            test "$(modo)" = ros
ID_MODO="$(grep -o '"registro": "ag-[a-z0-9]*"' "$T/tmp/modo.txt" | grep -o 'ag-[a-z0-9]*' || true)"
printf 'SIM\n' | dentro runuser -u dono -- env HOME=/home/dono script -qec "gros changes undo $ID_MODO" /dev/null >> "$T/tmp/modo.txt" 2>&1 || true
confere "sistema_modo: o dono desfaz no terminal"  sh -c "grep -q 'desfeito' '$T/tmp/modo.txt' && test '$(modo)' = normal"
dentro /usr/lib/gros/agent/definir-nivel 1 >/dev/null 2>&1 || true

echo ">> arquivo antigo com chattr +a"
echo '{"id":"antigo"}' > "$VELHO"
if chattr +a "$VELHO" 2>/dev/null; then
    dentro /var/lib/dpkg/info/gros-mcp.postinst configure 0.1.0 || falha "postinst com arquivo antigo"
    confere "atualização guarda o histórico antigo ao lado" grep -q antigo "$T/var/lib/gros/agent/mudancas-antigas-do-gros-mcp.jsonl"
    confere "o antigo some sem o atributo"          test ! -e "$VELHO"
    # as linhas de verdade do construir.sh que limpam a base, numa raiz montada por um gros-mcp antigo
    R="$T/tmp/raiz-da-iso"; mkdir -p "$R/var/lib/gros/agent"; : > "$R/var/lib/gros/agent/mudancas.jsonl"
    chattr +a "$R/var/lib/gros/agent/mudancas.jsonl"
    limpeza="$(grep -A1 'chattr -R -a' "$RAIZ/iso/construir.sh")"
    (set -e; eval "$limpeza") 2>"$T/tmp/limpeza.txt" || true
    confere "construir.sh refaz a base com arquivo +a" test -d "$R" -a ! -e "$R/var"
else
    echo "  (chattr +a não funciona neste sistema de arquivos: parte pulada)"; rm -f "$VELHO"
fi

echo ">> suíte do portão com o Python do 26.04"
cp "$RAIZ/tests/perigosos.txt" "$T/tmp/deb/"
confere "suíte de comandos perigosos"              dentro python3 /usr/lib/gros/agent/classificar.py --suite /tmp/deb/perigosos.txt

echo ">> remoção"
confere "remove gros-mcp"                          dentro apt-get remove -y -qq gros-mcp
confere "servidor some"                            test ! -e "$T/usr/lib/gros/mcp/gros-mcp"
confere "histórico fica (auditoria)"               test -s "$HIST"
dentro apt-get purge -y -qq gros-agent gros-mcp >/dev/null 2>&1 || true
confere "purge do gros-agent tira CLAUDE.md e skills" test ! -e "$T/etc/claude-code/CLAUDE.md" -a ! -e "$T/etc/claude-code/.claude/skills/gros-saude"

for f in leitura moderno busca inst piso rem mud emerg nivel1 nivel3 cfg1 cfg2 cfg3 cfg4 mostra atual resto modo; do echo "--- $f"; head -c 2000 "$T/tmp/$f.txt"; echo; done > "$TRAB/fumaca-mcp-ultima.log" 2>&1 || true
echo
if [ "$falhas" -eq 0 ]; then echo "FUMAÇA MCP: tudo certo"; else echo "FUMAÇA MCP: $falhas falha(s) (saídas em $TRAB/fumaca-mcp-ultima.log)"; exit 1; fi
