#!/bin/bash
# Fumaça do navegador do Claude (ADR XXXX-navegador-do-claude): num Ubuntu 26.04 limpo instala o gros-claude-navegador, o
# Firefox e o Claude Code de verdade e, como usuário novo e numa tela virtual, usa o navegador pelo servidor MCP.
# O que se faz com ele aberto está em tests/navegador-dentro.py. A rede só existe para instalar.
# NÃO testa: o Plasma (KWin, XWayland, menu) e o modelo chamando as ferramentas.
#
# Uso (root): tests/fumaca-navegador.sh [dir-do-chroot-base] [pasta para as capturas]     (make fumaca-navegador monta os .deb)
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
CAPTURAS="${2:-}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado em $BASE (sudo tests/base-chroot.sh)" >&2; exit 1; }

T="$(mktemp -d "$TRAB/fumaca-navegador.XXXXXX")"
limpar() {
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in dev/shm dev/pts proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
chmod 0755 "$T"
grep -q universe "$T/etc/apt/sources.list" 2>/dev/null || sed -i 's/ main$/ main universe/' "$T/etc/apt/sources.list"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-private "$T/dev"
mount -t devpts -o newinstance,mode=620,ptmxmode=0666 devpts "$T/dev/pts"
mount -t tmpfs -o mode=1777 tmpfs "$T/dev/shm"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 HOME=/root "$@"; }
falhas=0
ok() { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() {
    local d="$1" s; shift
    if s="$("$@" 2>&1)"; then ok "$d"; else falha "$d"; tail -15 <<< "$s" | sed 's/^/        /'; fi
}
apt_limpo() { local s; s="$(dentro apt-get update 2>&1)" && ! grep -E '^(W|E|N):' <<< "$s"; }
quem_abre_link() { grep -lE '^MimeType=.*x-scheme-handler/https?;' "$T"/usr/share/applications/*.desktop | xargs -rn1 basename; }

echo ">> instalando"
mkdir "$T/tmp/debs"
for p in gros-core gros-agent gros-repos gros-externos gros-agent-navegador gros-claude-navegador extras/chrome-devtools-mcp; do
    cp "$RAIZ"/dist/"$p"_*.deb "$T/tmp/debs/"
done
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -q /tmp/debs/gros-repos_*.deb' > "$T/tmp/apt.log" 2>&1 || { tail -20 "$T/tmp/apt.log"; exit 1; }
confere "apt update limpo com a fonte do Chrome" apt_limpo
# shellcheck disable=SC2016
if ! dentro sh -c 'apt-get install -y -q --no-install-recommends /tmp/debs/*.deb firefox claude-code xvfb openbox xdotool x11-utils \
        imagemagick inotify-tools iproute2 procps xdg-utils desktop-file-utils' > "$T/tmp/apt.log" 2>&1; then
    tail -30 "$T/tmp/apt.log"; echo "FUMAÇA-NAVEGADOR: FALHA na instalação"; exit 1
fi
echo "        $(dentro /opt/google/chrome/chrome --version) · Node $(dentro node --version) · $(dentro claude --version)"
confere "o Chrome não gravou outra fonte e o apt segue limpo" apt_limpo
confere "só a fonte do GROS" sh -c "! ls '$T'/etc/apt/sources.list.d/google-chrome.* 2>/dev/null"

echo ">> não é o navegador do sistema"
sem_chrome() {
    [ "$(quem_abre_link)" = firefox.desktop ] || { quem_abre_link; return 1; }
    ! ls "$T"/usr/share/applications/ | grep -iE '^(google-chrome|com\.google\.Chrome)\.desktop$' || return 1
    ! dentro update-alternatives --query x-www-browser 2>/dev/null | grep google
}
confere "só o Firefox recebe link" sem_chrome
dentro apt-get install -y -q --reinstall google-chrome-stable > "$T/tmp/re.log" 2>&1 || falha "reinstalar o Chrome"
confere "nem depois de uma atualização do Chrome" sem_chrome
confere "atalho válido" dentro desktop-file-validate /usr/share/applications/org.gros.navegador.desktop

echo ">> em uso"
dentro useradd -m -s /bin/bash teste
install -D -m 0755 "$RAIZ/tests/navegador-dentro.py" "$T/tmp/navegador-dentro.py"
# numa raiz própria (pivot_root), e não chroot: num chroot o kernel nega ao Chrome a caixa de areia dele. Rede: só o lo.
if unshare --mount --net --propagation private -- sh -c '
        ip link set lo up; mount --rbind "$0" "$0"; cd "$0"; mkdir -p tmp/fora; pivot_root . tmp/fora; cd /; umount -l /tmp/fora
        exec env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 HOME=/root python3 /tmp/navegador-dentro.py' "$T"; then
    ok "roteiro com o navegador aberto"; else falha "roteiro com o navegador aberto"; fi
[ -z "$CAPTURAS" ] || { mkdir -p "$CAPTURAS"; cp "$T"/tmp/navegador-*.png "$CAPTURAS"/ || true; }

echo ">> o Chrome sai e volta"
dentro rm -f /etc/gros/agent.disabled
apt_ok() { local s; s="$(dentro sh -c "apt-get $*" 2>&1)" || { echo "$s"; return 1; }; }
confere "purge do Chrome"                         apt_ok purge -y -q google-chrome-stable
confere "instalado de novo"                       apt_ok install -y -q --no-install-recommends "/tmp/debs/gros-claude-navegador_*.deb"
confere "apt update limpo"                        apt_limpo
confere "só a fonte do GROS"                      sh -c "! ls '$T'/etc/apt/sources.list.d/google-chrome.* 2>/dev/null"
# sem o /etc/default/google-chrome na hora de instalar, o Chrome grava a fonte dele, com outra chave: a do GROS tem de sair da frente
confere "purge do Chrome, outra vez"              apt_ok purge -y -q google-chrome-stable
rm -f "$T/etc/default/google-chrome"
confere "instalado sem o aviso do gros-repos"     apt_ok install -y -q --no-install-recommends "/tmp/debs/gros-claude-navegador_*.deb"
confere "o Chrome gravou a fonte dele"            test -f "$T/etc/apt/sources.list.d/google-chrome.sources"
confere "e o apt segue limpo"                     apt_limpo
confere "e instala outros programas"              apt_ok install -y -q hello
confere "só o Firefox recebe link, ainda"         sem_chrome

echo ">> remoção"
regras() { find "$T/etc/opt" -name '*.json' 2>/dev/null | grep . ; }
programa_do_login() { test -e "$T$(sed -n 's/^TryExec=//p' "$T/etc/xdg/autostart/gros-navegador-registrar.desktop")"; }
programa_do_login || falha "o TryExec do login não aponta para o programa"
confere "gros remove (sem purge)"                 dentro gros remove agent-navegador --sim
if regras; then falha "sobrou regra do Chrome"; else ok "nenhuma regra do Chrome sobra"; fi
if programa_do_login; then falha "o registro do login ainda roda"; else ok "o registro do login não roda mais"; fi
confere "o Chrome volta ao menu" test -f "$T/usr/share/applications/google-chrome.desktop"
confere "e o Chrome continua instalado"           dentro /opt/google/chrome/chrome --version
confere "o pacote volta"                          apt_ok install -y -q --no-install-recommends "/tmp/debs/gros-agent-navegador_*.deb"
confere "com as regras"                           test -L "$T/etc/opt/chrome/policies/managed/gros-navegador.json"
dentro apt-get purge -y -q gros-agent-navegador > "$T/tmp/rm.log" 2>&1 || { falha "purge"; tail "$T/tmp/rm.log"; }
confere "o Chrome volta ao menu" test -f "$T/usr/share/applications/google-chrome.desktop"
confere "sem desvio nem regra sobrando" sh -c "! ls '$T'/usr/share/applications/*.gros-guardado '$T'/etc/opt/chrome/policies/managed/gros-* 2>/dev/null"

echo
if [ "$falhas" = 0 ]; then echo "FUMAÇA-NAVEGADOR: tudo certo"; else echo "FUMAÇA-NAVEGADOR: $falhas falha(s)"; exit 1; fi
