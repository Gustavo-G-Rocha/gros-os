#!/bin/bash
# Fumaça: instala os .deb do GROS num Ubuntu 26.04 limpo (chroot) e confere o resultado.
# Testa pacotes e dependências. NÃO testa boot, systemd vivo, KDE nem btrfs (isso é VM — plano 9.5.3).
#
# Uso (root): tests/fumaca-chroot.sh [dir-do-chroot-base]
#   Sem argumento, usa /srv/gros-lab/chroots/resolute. Se a base não existe, o tests/base-chroot.sh cria.
#   --aqui: testa no próprio sistema, que tem de ser um contêiner descartável (tools/conteiner/testar.sh, ADR 0037).
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$RAIZ"/dist/*.deb >/dev/null 2>&1 || { echo "rode 'make deb' antes" >&2; exit 1; }

if [ "$BASE" = --aqui ]; then
[ -e /run/.containerenv ] || { echo "--aqui instala e remove pacotes no sistema em que roda: só dentro de contêiner" >&2; exit 2; }
T=""
else
"$RAIZ/tests/base-chroot.sh" "$BASE"

# cópia descartável: a base fica sempre limpa
T="$(mktemp -d /srv/gros-lab/fumaca.XXXXXX 2>/dev/null || mktemp -d)"
limpar() {
    for m in proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
fi
# só os pacotes-base: os metapacotes (gros-full etc.) puxariam milhares de pacotes — isso é teste de ISO, não de fumaça
mkdir -p "$T/tmp/deb"
for p in gros-core gros-theme gros-agent; do cp "$RAIZ"/dist/${p}_*.deb "$T/tmp/deb/"; done
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"

dentro() { ${T:+chroot "$T"} /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$desc"; else falha "$desc"; fi; }

echo ">> base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME')"
echo ">> instalando gros-core, gros-theme, gros-agent"
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -qq --no-install-recommends /tmp/deb/*.deb' > "$T/tmp/apt.log" 2>&1 || { cat "$T/tmp/apt.log"; echo "FALHA: instalação"; exit 1; }

echo ">> conferindo"
for p in gros-core gros-theme gros-agent; do
    confere "$p instalado" dentro sh -c "dpkg-query -W -f='\${Status}' $p | grep -q 'install ok installed'"
done
confere "gros version"                         dentro sh -c 'gros version | grep -q "^GROS "'
confere "gros doctor roda"                     dentro gros doctor
confere "gros doctor reconhece a base"         dentro sh -c 'gros doctor | grep -q "ok.*base.*26.04"'
confere "gros bench sem ROS avisa (4)"         dentro sh -c 'gros bench; [ $? -eq 4 ]'
confere "gros sim sem ROS avisa (4)"           dentro sh -c 'gros sim tb3; [ $? -eq 4 ]'
confere "módulos sim/bench instalados"         dentro test -f /usr/lib/gros/cli/sim.py -a -f /usr/lib/gros/cli/_nav_metas.py
confere "sysctl do DDS no lugar"               dentro grep -q rmem_max /etc/sysctl.d/60-gros-ros.conf
confere "sysctl: sintaxe aceita"               dentro sh -c 'sysctl -N -p /etc/sysctl.d/60-gros-ros.conf -p /etc/sysctl.d/61-gros-memoria.conf'
confere "gros backup acha as listas do pacote"  dentro su -s /bin/sh nobody -c 'cd /tmp && HOME=/tmp gros backup configurar | grep -q " /usr/share/gros/backup/excluir.txt" && test -s /usr/share/gros/backup/excluir-nuvem.txt'
confere "gros backup: unidades válidas"        dentro env XDG_RUNTIME_DIR=/tmp systemd-analyze --user verify /usr/lib/systemd/user/gros-backup.service /usr/lib/systemd/user/gros-backup.timer
confere "zram-generator configurado"           dentro grep -q 'zram-size = ram / 2' /etc/systemd/zram-generator.conf
confere "regra udev: sintaxe aceita"           dentro udevadm verify /usr/lib/udev/rules.d/60-gros-serial.rules
confere "regra udev do LiDAR: sintaxe aceita"  dentro udevadm verify /usr/lib/udev/rules.d/61-gros-lidar.rules
confere "regra udev da RealSense: sintaxe aceita" dentro udevadm verify /usr/lib/udev/rules.d/62-gros-realsense.rules
confere "tabela de aparelhos USB instalada"    dentro python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/cli"); import _usb; assert _usb.TABELA == "/usr/share/gros/hw/usb.tsv" and "Razer" in _usb.procurar("1532", "0084").nome'
confere "snapd barrado pelo apt"               dentro sh -c 'apt-cache policy snapd | grep -q "Candidate: (none)"'
confere "esquemas de cor instalados"           dentro test -f /usr/share/color-schemes/GrosDark.colors -a -f /usr/share/color-schemes/GrosLight.colors
confere "esquemas do Konsole instalados"       dentro test -f /usr/share/konsole/GrosDark.colorscheme
confere "tema do VS Code: JSON que abre"       dentro python3 -c 'import json, glob; a = glob.glob("/usr/share/code/resources/app/extensions/gros-tema/**/*.json", recursive=True); [json.load(open(x)) for x in a]; assert len(a) == 3'
confere "temas do Kate instalados"             dentro test -f /usr/share/org.kde.syntax-highlighting/themes/gros-escuro.theme -a -f /usr/share/org.kde.syntax-highlighting/themes/gros-claro.theme
confere "tema do Firefox instalado"            dentro test -f /usr/lib/firefox/gros.cfg -a -f /usr/lib/firefox/defaults/pref/gros.js -a -f /usr/share/gros/firefox/tema/manifest.json
confere "cores do tema para RViz e Gazebo"     dentro python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/cli"); import _tema_apps as t; assert t.modo() == "escuro" and t.cores()["fundo"]'
confere "tela de boot do GROS registrada"      dentro sh -c 'update-alternatives --query default.plymouth | grep -qx "Value: /usr/share/plymouth/themes/gros/gros.plymouth"'
confere "tela de login do GROS escolhida"      dentro grep -qx 'Current=gros' /etc/sddm.conf.d/20-gros-tema.conf
confere "temas globais e papel de parede"      dentro test -f /usr/share/plasma/look-and-feel/org.gros.escuro/metadata.json -a -f /usr/share/wallpapers/GROS/contents/images_dark/1920x1080.png
confere "grupo gros-agent criado"              dentro getent group gros-agent
confere "nível inicial = 1"                    dentro sh -c '[ "$(cat /etc/gros/agent.level)" = 1 ]'
confere "nível 1 não deixa sudo sem senha"     dentro sh -c '! test -e /etc/sudoers.d/gros-agent'
confere "JSON gerenciado válido"               dentro sh -c 'for f in /etc/claude-code/managed-settings.d/*.json; do python3 -c "import json,sys; json.load(open(sys.argv[1]))" $f || exit 1; done'

# os hooks rodam como o usuário, que não pode gravar o cache em /usr/lib: sem isto o classificador recompila a cada ordem
confere "módulos do agente pré-compilados"     dentro sh -c 'setpriv --reuid=65534 --clear-groups python3 -I -v -c "import sys; sys.path.insert(0, \"/usr/lib/gros/agent\"); import classificar" 2>&1 | grep -q "classificar.cpython-.*.pyc matches"'
confere "módulos do gros pré-compilados"       dentro sh -c 'ls /usr/lib/gros/cli/__pycache__/sim.cpython-*.pyc'

# o portão instalado, com o Python do Ubuntu 26.04
cp "$RAIZ/tests/perigosos.txt" "$T/tmp/deb/"
confere "suíte de comandos perigosos (Python do 26.04)" dentro python3 /usr/lib/gros/agent/classificar.py --suite /tmp/deb/perigosos.txt
hook() { echo "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"$1\"},\"cwd\":\"/root\"}" | dentro /usr/lib/gros/agent/hooks/portao-de-risco; }
confere "portão nível 1: leitura permite"      sh -c "$(declare -f hook dentro); T='$T'; hook 'ls /etc' | grep -q '\"allow\"'"
confere "portão nível 1: dd em disco pergunta" sh -c "$(declare -f hook dentro); T='$T'; hook 'dd if=/dev/zero of=/dev/sda' | grep -q '\"ask\"'"
confere "portão: rm -rf / negado"              sh -c "$(declare -f hook dentro); T='$T'; hook 'rm -rf /' | grep -q '\"deny\"'"

echo ">> nível 3 e volta"
confere "definir-nivel 3"                      dentro /usr/lib/gros/agent/definir-nivel 3
confere "nível 3: modo bypassPermissions"      dentro grep -q bypassPermissions /etc/claude-code/managed-settings.d/20-gros-nivel.json
confere "portão nível 3: piso negado"          sh -c "$(declare -f hook dentro); T='$T'; hook 'dd if=/dev/zero of=/dev/sda' | grep -q '\"deny\"'"
confere "parada de emergência nega tudo"       sh -c "$(declare -f hook dentro); T='$T'; touch $T/etc/gros/agent.disabled; hook 'ls' | grep -q '\"deny\"'; r=\$?; rm -f $T/etc/gros/agent.disabled; exit \$r"

echo ">> remoção"
confere "remove gros-agent"                    dentro apt-get remove -y -qq gros-agent
confere "remoção não deixa sudo sem senha"     dentro sh -c '! test -e /etc/sudoers.d/gros-agent'
confere "remoção tira o modo sem perguntas"    dentro sh -c '! test -e /etc/claude-code/managed-settings.d/20-gros-nivel.json'
confere "purge limpa o resto"                  dentro sh -c 'apt-get purge -y -qq gros-agent gros-theme gros-core && ! test -e /etc/gros/agent.level && ! test -e /usr/bin/gros'
confere "nem o bytecode sobra em /usr/lib/gros" dentro sh -c '! find /usr/lib/gros -name "*.pyc" 2>/dev/null | grep -q .'
confere "remoção tira a tela de boot do GROS"  dentro sh -c '! update-alternatives --query default.plymouth 2>/dev/null | grep -q gros'

echo
if [ "$falhas" -eq 0 ]; then echo "FUMAÇA: tudo certo"; else echo "FUMAÇA: $falhas falha(s)"; exit 1; fi
