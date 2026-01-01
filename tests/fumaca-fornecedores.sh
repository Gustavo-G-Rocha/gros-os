#!/bin/bash
# Aceitação do gros-repos (ADR 0007), num Ubuntu 26.04 limpo (chroot descartável):
#   1. o gancho da ISO (iso/ganchos/repos-10-fornecedores.sh) liga tudo e tira a sobra de uma ros2.list antiga,
#      confere as chaves e o apt update sai limpo;
#   2. todo pacote "fornecedor" do catálogo tem candidato do fornecedor certo (tools/checar-fornecedores.py);
#   3. firefox, firefox-l10n-pt-br e claude-code instalam de verdade e mostram a versão;
#   4. convivência: VS Code e Claude Desktop não gravam fonte duplicada; o ros2-apt-source oficial do ROS
#      assume o repositório (e devolve ao sair); fonte manual da Mozilla tira a do GROS; remover o gros-repos
#      não deixa o apt quebrado.
#
# Uso (root, com rede; baixa ~1 GB):  tests/fumaca-fornecedores.sh [dir-do-chroot-base]
#   GROS_FUMACA_TRAB=/srv/gros-lab   onde fica a cópia descartável
#   GROS_FUMACA_RAPIDA=1             pula VS Code e Claude Desktop (os downloads maiores)
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "sem chroot base em $BASE (rode 'sudo make fumaca' uma vez)" >&2; exit 1; }
DEB="$(find "$RAIZ/dist" -maxdepth 1 -name 'gros-repos_*_all.deb' 2>/dev/null | sort -V | tail -n 1)"
[ -n "$DEB" ] || { echo "rode 'make deb' antes" >&2; exit 1; }

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/fornecedores.XXXXXX")"
limpar() {
    for m in dev/pts dev sys proc; do mountpoint -q "$T/$m" 2>/dev/null && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
# as mesmas fontes do Ubuntu que a ISO usa (iso/construir.sh, etapa base)
cat > "$T/etc/apt/sources.list" <<'EOF'
deb http://archive.ubuntu.com/ubuntu resolute main universe restricted multiverse
deb http://archive.ubuntu.com/ubuntu resolute-updates main universe restricted multiverse
deb http://security.ubuntu.com/ubuntu resolute-security main universe restricted multiverse
EOF

# mesmas funções que o iso/construir.sh oferece aos ganchos
R="$T"; REPO="$RAIZ"
dentro() { chroot "$R" /usr/bin/env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
apt_instalar() { dentro apt-get install -y -q -o Dpkg::Options::=--force-confold -o APT::Install-Suggests=false "$@"; }
log() { printf '>> %s\n' "$*"; }

falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else falha "$d"; fi; }
apt_limpo() {   # apt update sem nenhuma linha W:/E:/N: (fonte duplicada, chave errada, Signed-By em conflito...)
    local saida
    saida="$(dentro apt-get update 2>&1)" || { echo "$saida" | tail -5; return 1; }
    if echo "$saida" | grep -E '^(W|E|N):'; then return 1; fi
    return 0
}
candidato_de() {   # pacote host -> 0 se o candidato vem de host
    dentro apt-cache policy "$1" | awk -v h="$2" '
        /Candidate:/ {c=$2}
        /^     [^ ]+ -?[0-9]+$/ || /^ \*\*\* [^ ]+ -?[0-9]+$/ {v=($1=="***")?$2:$1; next}
        v==c && index($0, h) {achou=1}
        END {exit !(achou && c!="(none)")}'
}
links() { find "$T/etc/apt/sources.list.d" -maxdepth 1 -type l -name 'gros-*.sources' -printf '%f\n' | sort | tr '\n' ' '; }
TODOS="gros-claude-code.sources gros-claude-desktop.sources gros-google-chrome.sources gros-mozilla.sources gros-ros.sources gros-vscode.sources "

echo ">> base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME') · pacote: $(basename "$DEB")"
dentro apt-get update -qq

echo ">> 1. gancho da ISO (etapa repos)"
( SEM_FORNECEDOR=1; . "$RAIZ/iso/ganchos/repos-10-fornecedores.sh"; echo "depois-do-gancho" ) > "$T/tmp/sem.log" 2>&1
confere "GROS_SEM_FORNECEDOR=1: gancho não faz nada"  sh -c "grep -q depois-do-gancho '$T/tmp/sem.log' && ! test -e '$T/usr/share/gros/repos'"
# sobra de árvore antiga: a fonte provisória que o construir.sh escrevia, com a chave em outro caminho
cp "$RAIZ/packages/gros-repos/raiz/usr/share/keyrings/gros-ros.gpg" "$T/usr/share/keyrings/ros-archive-keyring.gpg"
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu resolute main" > "$T/etc/apt/sources.list.d/ros2.list"
dentro apt-get update -qq
if ( SEM_FORNECEDOR=0; . "$RAIZ/iso/ganchos/repos-10-fornecedores.sh" ) > "$T/tmp/gancho.log" 2>&1; then ok "gancho repos-10 rodou"; else falha "gancho repos-10 (log abaixo)"; cat "$T/tmp/gancho.log"; fi
sed -n '/fontes\|ligado\|fora/p' "$T/tmp/gancho.log" | head -20 | sed 's/^/        /'
confere "fonte provisória do ROS saiu"            sh -c "! test -e '$T/etc/apt/sources.list.d/ros2.list'"
confere "os 6 repositórios ligados"               test "$(links)" = "$TODOS"
confere "fontes verificar"                        dentro /usr/lib/gros/repos/fontes verificar
confere "apt update limpo (sem W:/E:/N:)"          apt_limpo

echo ">> 2. candidatos do catálogo"
if python3 "$RAIZ/tools/checar-fornecedores.py" --chroot "$T" --sem-chaves --sem-flatpak > "$T/tmp/cand.log" 2>&1; then
    ok "todo pacote de fornecedor do catálogo tem candidato do fornecedor certo"
else
    falha "candidatos (log abaixo)"
fi
sed 's/^/        /' "$T/tmp/cand.log"
confere "firefox: candidato da Mozilla"           candidato_de firefox packages.mozilla.org
confere "firefox do Ubuntu (snap) com -1"         sh -c "chroot '$T' apt-cache policy firefox | grep -Eq '^ +[^ ]*snap[^ ]* -1\$'"
confere "mozillavpn (não pedido) sem candidato"   sh -c "chroot '$T' apt-cache policy mozillavpn | grep -q 'Candidate: (none)'"
confere "claude-code: candidato da Anthropic"     candidato_de claude-code downloads.claude.ai/claude-code
confere "claude-desktop: candidato da Anthropic"  candidato_de claude-desktop downloads.claude.ai/claude-desktop
confere "code: candidato da Microsoft"            candidato_de code packages.microsoft.com/repos/code
confere "code-insiders (não pedido) sem candidato" sh -c "chroot '$T' apt-cache policy code-insiders | grep -q 'Candidate: (none)'"
# o Edge vem do mesmo endereço que o VS Code: quem o instala tem de continuar recebendo atualização
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/gros-microsoft.asc] https://packages.microsoft.com/repos/edge stable main" > "$T/etc/apt/sources.list.d/microsoft-edge.list"
confere "apt update limpo com a fonte do Edge"    apt_limpo
confere "Edge do usuário segue com candidato"     candidato_de microsoft-edge-stable packages.microsoft.com/repos/edge
rm "$T/etc/apt/sources.list.d/microsoft-edge.list"; dentro apt-get update -qq
confere "ros-dev-tools: candidato do ROS"         candidato_de ros-dev-tools packages.ros.org
confere "ros-lyrical-desktop: candidato do ROS"   candidato_de ros-lyrical-desktop packages.ros.org

echo ">> 3. instalação de verdade"
if apt_instalar firefox firefox-l10n-pt-br claude-code > "$T/tmp/inst.log" 2>&1; then ok "firefox + claude-code instalados"; else falha "instalação"; tail -20 "$T/tmp/inst.log"; fi
echo "        firefox:     $(dentro firefox --version 2>&1 | tail -1)  [$(dentro dpkg-query -W -f='${Version}' firefox)]"
echo "        claude-code: $(dentro claude --version 2>&1 | tail -1)  [$(dentro dpkg-query -W -f='${Version}' claude-code)]"
confere "firefox --version responde"              sh -c "chroot '$T' /usr/bin/env -i HOME=/root PATH=/usr/bin:/bin firefox --version | grep -q '^Mozilla Firefox [0-9]'"
confere "claude --version responde"               sh -c "chroot '$T' /usr/bin/env -i HOME=/root PATH=/usr/bin:/bin claude --version | grep -q '(Claude Code)'"
confere "firefox instalado é o da Mozilla"        sh -c "chroot '$T' dpkg-query -W -f='\${Version}' firefox | grep -qv snap"
confere "snapd continua fora"                     sh -c "! chroot '$T' dpkg-query -W snapd >/dev/null 2>&1"

echo ">> 4. convivência"
if [ "${GROS_FUMACA_RAPIDA:-0}" != 1 ]; then
    if apt_instalar --no-install-recommends code > "$T/tmp/code.log" 2>&1; then ok "VS Code instalado ($(dentro dpkg-query -W -f='${Version}' code))"; else falha "VS Code"; tail -20 "$T/tmp/code.log"; fi
    # já foi code.desktop; quem cita o atalho (favoritos do lançador, em theme/identidade.py) precisa do nome certo
    confere "atalho do VS Code: com.microsoft.VSCode.desktop" test -f "$T/usr/share/applications/com.microsoft.VSCode.desktop"
    confere "VS Code não gravou vscode.sources/.list" sh -c "! ls '$T'/etc/apt/sources.list.d/vscode.* >/dev/null 2>&1"
    confere "apt update limpo com o VS Code"          apt_limpo
    if apt_instalar --no-install-recommends claude-desktop > "$T/tmp/desk.log" 2>&1; then ok "Claude Desktop instalado ($(dentro dpkg-query -W -f='${Version}' claude-desktop))"; else falha "Claude Desktop"; tail -20 "$T/tmp/desk.log"; fi
    confere "Claude Desktop não gravou claude-desktop.list" sh -c "! test -e '$T/etc/apt/sources.list.d/claude-desktop.list'"
    confere "nem o 50claude-desktop do unattended"    sh -c "! test -e '$T/etc/apt/apt.conf.d/50claude-desktop'"
    confere "apt update limpo com o Claude Desktop"   apt_limpo
    dentro apt-get purge -y -q code claude-desktop > "$T/tmp/purge.log" 2>&1 || true
    confere "purge de code e claude-desktop: links do GROS intactos"  test "$(links)" = "$TODOS"
    confere "purge de code e claude-desktop: chaves do GROS intactas" test -f "$T/usr/share/keyrings/gros-microsoft.asc" -a -f "$T/usr/share/keyrings/gros-anthropic.asc"
    confere "apt update limpo depois do purge"        apt_limpo
else
    echo "  (GROS_FUMACA_RAPIDA=1: VS Code e Claude Desktop pulados)"
fi
if apt_instalar ros2-apt-source > "$T/tmp/rosapt.log" 2>&1; then ok "ros2-apt-source (oficial do ROS) instalado"; else falha "ros2-apt-source"; tail -20 "$T/tmp/rosapt.log"; fi
# (o ros2.sources do ROS é link absoluto: visto de fora do chroot, só dá para testar que o link existe)
confere "ros2-apt-source pôs o ros2.sources"      test -L "$T/etc/apt/sources.list.d/ros2.sources"
confere "gatilho: o do GROS saiu da frente do ROS" test "$(links)" = "gros-claude-code.sources gros-claude-desktop.sources gros-google-chrome.sources gros-mozilla.sources gros-vscode.sources "
confere "apt update limpo com o ros2-apt-source"  apt_limpo
confere "ros-dev-tools segue com candidato do ROS" candidato_de ros-dev-tools packages.ros.org
dentro apt-get purge -y -q ros2-apt-source > /dev/null 2>&1 || true
confere "gatilho: sem ele, o do GROS volta"       test "$(links)" = "$TODOS"
confere "apt update limpo de novo"                apt_limpo

install -D -m 0644 "$RAIZ/packages/gros-repos/raiz/usr/share/keyrings/gros-mozilla.asc" "$T/etc/apt/keyrings/packages.mozilla.org.asc"
echo "deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main" > "$T/etc/apt/sources.list.d/mozilla.list"
# ninguém roda o sincronizar quando a fonte é posta à mão: o apt para, e é o doctor (fontes problemas) que diz
confere "antes do sincronizar o apt para mesmo"   sh -c "chroot '$T' apt-get update 2>&1 | grep -q 'Conflicting values set for option Signed-By'"
confere "fontes problemas acusa a falha"          sh -c "chroot '$T' /usr/lib/gros/repos/fontes problemas | grep -q '^falha.*mozilla.list.*sudo gros repos sincronizar'"
dentro /usr/lib/gros/repos/fontes sincronizar
confere "e se cala depois do sincronizar"         test -z "$(dentro /usr/lib/gros/repos/fontes problemas)"
confere "fonte manual da Mozilla: a do GROS sai"  sh -c "! test -e '$T/etc/apt/sources.list.d/gros-mozilla.sources'"
confere "apt update limpo com a fonte manual"     apt_limpo
confere "firefox continua vindo da Mozilla"       candidato_de firefox packages.mozilla.org

echo "deb-src [signed-by=/etc/apt/keyrings/ros.gpg] http://packages.ros.org/ros2/ubuntu resolute main" > "$T/etc/apt/sources.list.d/ros-src.list"
dentro /usr/lib/gros/repos/fontes sincronizar > "$T/tmp/src.log" 2>&1
confere "deb-src do ROS com outra chave: a do GROS sai, com aviso" sh -c "! test -e '$T/etc/apt/sources.list.d/gros-ros.sources' && grep -q deb-src '$T/tmp/src.log'"
confere "o apt lê as fontes (não para)"           sh -c "chroot '$T' apt-get --print-uris update"
rm "$T/etc/apt/sources.list.d/ros-src.list"; dentro /usr/lib/gros/repos/fontes sincronizar

dentro ln -sf /dev/null /etc/apt/sources.list.d/gros-vscode.sources
confere "desligado com 'ln -sf /dev/null': sincronizar calado" test -z "$(dentro /usr/lib/gros/repos/fontes sincronizar 2>&1)"
confere "e o estado sai com 0"                    dentro /usr/lib/gros/repos/fontes estado
confere "apt update limpo com ele desligado"      apt_limpo
confere "desligado de verdade: code sem candidato" sh -c "! chroot '$T' apt-cache policy code | grep -q 'Candidate: [0-9]'"
rm "$T/etc/apt/sources.list.d/gros-vscode.sources"; dentro /usr/lib/gros/repos/fontes sincronizar

echo ">> 5. remoção e reinstalação"
dentro apt-get purge -y -q gros-repos > "$T/tmp/rm.log" 2>&1 || true
confere "purge tira os links do GROS"             test -z "$(links)"
confere "purge tira chaves e preferências"        sh -c "! ls '$T'/usr/share/keyrings/gros-* >/dev/null 2>&1 && ! test -e '$T/etc/apt/preferences.d/gros-fornecedores'"
confere "apt update limpo sem o gros-repos"       apt_limpo
cp "$DEB" "$T/tmp/gros-repos.deb"
if dentro apt-get install -y -q /tmp/gros-repos.deb > "$T/tmp/reinst.log" 2>&1; then ok "reinstalado por 'apt install ./gros-repos.deb'"; else falha "reinstalação"; tail -20 "$T/tmp/reinst.log"; fi
confere "com a Mozilla manual: 5 ligados, Mozilla fora" test "$(links)" = "gros-claude-code.sources gros-claude-desktop.sources gros-google-chrome.sources gros-ros.sources gros-vscode.sources "
confere "apt update limpo"                        apt_limpo
dentro /usr/lib/gros/repos/fontes estado | sed 's/^/        /'

echo
if [ "$falhas" -eq 0 ]; then echo "FORNECEDORES: tudo certo"; else echo "FORNECEDORES: $falhas falha(s)"; exit 1; fi
