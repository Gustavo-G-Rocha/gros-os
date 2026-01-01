#!/bin/bash
# Roda DENTRO do chroot do tests/widgets-chroot.sh, como root.
set -uo pipefail
K=/tmp/k30 U=widteste QML=/usr/lib/x86_64-linux-gnu/qt6/qml
P=/usr/share/plasma/plasmoids
falhas=0
confere() { local n="$1"; shift; if "$@" >"$K/ultimo.log" 2>&1; then echo "ok     $n"; else echo "FALHOU $n"; sed 's/^/       /' "$K/ultimo.log" | tail -15; falhas=$((falhas + 1)); fi; }

apt-get install -y -qq --reinstall --no-install-recommends "$K"/gros-core_*.deb "$K"/gros-theme_*.deb >/dev/null || exit 1
dpkg-deb -x "$K"/gros-agent_*.deb / && dpkg-deb -x "$K"/gros-desktop_*.deb /
id $U >/dev/null 2>&1 || useradd -m -u 4330 -s /bin/bash $U
usermod -aG sudo $U          # só quem administra o PC abre o Operador (ADR 0020)
systemd-tmpfiles --create /usr/lib/tmpfiles.d/gros-modo.conf /usr/lib/tmpfiles.d/gros-agent.conf 2>/dev/null
install -d -m 1777 /tmp/.X11-unix; install -d /var/log/gros/agent/registro
echo 2 > /etc/gros/agent.level; rm -f /etc/gros/agent.disabled
printf '{"id":"a1","ts":"2099-01-01T00:00:00-03:00","tipo":"pendencia","resumo":"sudo touch /boot/gros-teste"}\n' > /var/log/gros/agent/registro/4330.jsonl
chmod 644 /var/log/gros/agent/registro/4330.jsonl
# claude falso: anota os argumentos e responde
cat > /usr/bin/claude <<'E'
#!/usr/bin/python3
import json, os, sys, time
open("/tmp/k30/claude.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
print("resposta do claude falso")
while "-p" not in sys.argv and not os.path.exists("/tmp/k30/acaba"): time.sleep(0.5)
E
# o gros de verdade, com uma linha por chamada: é assim que se vê se o widget fechado o chama
[ -e /usr/bin/gros.real ] && rm -f /usr/bin/gros.real; mv /usr/bin/gros /usr/bin/gros.real
printf '#!/bin/sh\necho "$(date +%%s) $*" >> /tmp/k30/gros.log\nexec /usr/bin/gros.real "$@"\n' > /usr/bin/gros
chmod 755 /usr/bin/claude /usr/bin/gros; : > $K/gros.log; : > $K/claude.log; chmod 777 $K; chmod 666 $K/*.log

echo "== qmllint com os módulos do Plasma"
for w in org.gros.sistema org.gros.agente; do
    confere "qmllint $w" /usr/lib/qt6/bin/qmllint -W 0 -I $QML $P/$w/contents/ui/main.qml
done

# o kconfig_compiler grava os nomes em UTF-16
cat > $K/breeze.py <<'PY'
import glob, sys
libs = glob.glob("/usr/lib/**/org.kde.kdecoration*/org.kde.breeze.so", recursive=True) + glob.glob("/usr/lib/**/libbreezecommon*.so*", recursive=True)
dados = b"".join(open(f, "rb").read() for f in libs)
sys.exit([libs, "faltam:", faltam] if (faltam := [n for n in ("Common", "ShadowSize", "ShadowSmall") if n.encode("utf-16-le") not in dados]) else 0)
PY
confere "breezerc: o Breeze conhece ShadowSize=ShadowSmall" python3 $K/breeze.py

X=/tmp/xdg-$U; rm -rf "$X" "/home/$U/.config" "/home/$U/.local"; install -d -m 0700 -o $U -g $U "$X"
como() { runuser -u $U -- env -i HOME="/home/$U" USER=$U LOGNAME=$U PATH=/usr/local/bin:/usr/bin:/bin XDG_RUNTIME_DIR="$X" \
    QT_LOGGING_RULES='kwin_scripting*=true;js*=true' XDG_CURRENT_DESKTOP=KDE KDE_FULL_SESSION=true KDE_SESSION_VERSION=6 GROS_CASO_DIRETO=1 XDG_DATA_DIRS=/usr/share LANG=C.UTF-8 LC_ALL=C.UTF-8 QT_QUICK_BACKEND=software "$@"; }

install -d -o $U -g $U "/home/$U/.config"; install -o $U -g $U -m 644 /usr/share/color-schemes/GrosDark.colors "/home/$U/.config/kdeglobals"

cat > $K/sessao.sh <<'E'
#!/bin/bash
# dentro do kwin_wayland
K=/tmp/k30
exec > $K/sessao.log 2>&1
dbus-update-activation-environment WAYLAND_DISPLAY DISPLAY XAUTHORITY      # quem nasce pelo D-Bus (o runner) acha a tela
bk() { busctl --user --json=short call org.kde.KWin "$@"; }
janelas() {   # estado das janelas, escrito pelo KWin no log dele
    echo 'for (const w of workspace.windowList()) if (w.normalWindow) print(["K30", w.desktopFileName, "min=" + w.minimized, "ativa=" + (workspace.activeWindow === w), "y=" + w.frameGeometry.y, "h=" + w.frameGeometry.height, "pid=" + w.pid].join(" "));' > $K/estado.js
    bk /Scripting org.kde.kwin.Scripting unloadScript s k30 >/dev/null
    bk /Scripting org.kde.kwin.Scripting loadScript ss $K/estado.js k30 >/dev/null
    echo "--- $1" >> $K/janelas.log; l=$(wc -l < $K/kwin.log)
    bk /Scripting org.kde.kwin.Scripting start >/dev/null; sleep 1       # este script fica carregado: outro além do nosso
    tail -n +$((l + 1)) $K/kwin.log | grep -o 'K30.*' >> $K/janelas.log
}
foto() { env $(cat $K/xvfb) import -window root $K/tela-$1.png || echo "sem foto: $1"; }
vm() { python3 $K/agente_dentro.py "$1" "$(python3 -c 'import base64,json,sys,zlib; print(base64.b64encode(zlib.compress(sys.argv[1].encode())).decode())' "$2")" |
    python3 -c 'import base64,sys,zlib; print(zlib.decompress(base64.b64decode(sys.stdin.read().split("RESULTADO ")[1])).decode())'; }
cpu() { cat /proc/"$1"/task/*/schedstat | awk '{s += $1} END {printf "%d", s / 1000000}'; }
pss() { awk '/^Pss:/{print $2}' /proc/$1/smaps_rollup; }

echo "== KRunner"
dono() { busctl --user status org.gros.krunner.claude >/dev/null 2>&1 && echo sim || echo nao; }
krunner --daemon >/dev/null 2>&1 & sleep 6
busctl --user call org.kde.krunner /App org.kde.krunner.App query s firefox >/dev/null; sleep 4
echo "runner de pé depois de buscar firefox: $(dono)"
busctl --user call org.kde.krunner /App org.kde.krunner.App query s "claude: oi" >/dev/null; sleep 5
echo "runner de pé depois de buscar claude: $(dono)"; foto krunner
python3 - <<'PY'
import dbus
o = dbus.Interface(dbus.SessionBus().get_object("org.gros.krunner.claude", "/claude"), "org.kde.krunner1")
print("opções:", [str(x[0]) for x in o.Match('claude: diga "oi" e $(id) $HOME')], "| firefox:", len(o.Match("firefox")))
try:
    o.Run("operador:x", ""); print("Run de fora: aceitou")
except dbus.DBusException as e:
    print("Run de fora:", e.get_dbus_name().rsplit(".", 1)[1])
PY
cat > $K/escolhe.py <<'PY'
import dbus
o = dbus.Interface(dbus.SessionBus().get_object("org.gros.krunner.claude", "/claude"), "org.kde.krunner1")
for a in ("perguntar:", "operador:"):
    o.Run(a + 'diga "oi" e $(id) $HOME', "")
PY
/usr/bin/kwin_x11 $K/escolhe.py            # Python com o nome de quem pode escolher
sleep 25; echo "claude recebeu: $(cat $K/claude.log | tr '\n' ' ')"
sleep 22; echo "runner de pé 30 s depois: $(dono)"
pkill -x krunner; pkill -x konsole; sleep 1

echo "== Meta+C"
/usr/lib/gros/agent/terminal.py; sleep 8; janelas "1º toque"; foto operador; echo "operador na VM 1: $(vm operador '{}')"
/usr/lib/gros/agent/terminal.py; sleep 2; janelas "2º toque"; foto operador-escondido; echo "operador na VM 2: $(vm operador '{}')"
/usr/lib/gros/agent/terminal.py; sleep 2; janelas "3º toque"
p=$(pgrep -u "$(id -u)" -x konsole | head -1)
echo "Konsole: $(pgrep -u "$(id -u)" -x konsole | wc -l) processo(s), PSS $(pss "$p") kB; o terminal.py que espera o Claude dentro dele, $(pss "$(pgrep -u "$(id -u)" -f 'terminal.py --sessao' | tail -1)") kB"
touch $K/acaba; sleep 6; echo "depois que o claude acabou: $(pgrep -u "$(id -u)" -x konsole | wc -l) Konsole"
pkill -x konsole
yakuake >/dev/null 2>&1 & sleep 10; echo "Yakuake com um bash: PSS $(pss "$(pgrep -u "$(id -u)" -x yakuake)") kB"; pkill -x yakuake

echo "== plasmashell com o layout do GROS"
plasmashell --no-respawn > $K/plasmashell.log 2>&1 & sleep 20
ev() { busctl --user --json=short call org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell evaluateScript s "$1"; }
ev "$(cat /usr/share/plasma/look-and-feel/org.gros.escuro/contents/layouts/org.kde.plasma.desktop-layout.js)"; sleep 10
ev 'var p = panels()[panels().length - 1]; print(p.opacity + " " + p.widgets().map(function(w) { return w.type }).join(" "))'
ps=$(pgrep -u "$(id -u)" -x plasmashell | head -1)
[ -n "$ps" ] || { echo "o plasmashell não subiu"; tail -20 $K/plasmashell.log; exit 0; }
echo "escrito no painel: $(vm tela_textos '{"programa": "plasmashell", "tempo": 60}' | cut -c1-600)"
foto painel; echo "luz: $(vm indicador '{"modo": "ros"}')"; foto painel-ros; echo "sem luz: $(vm indicador '{"modo": "normal"}')"
: > $K/gros.log; t0=$(cpu "$ps"); sleep 150
echo "gros chamado em 150 s com os painéis fechados: $(wc -l < $K/gros.log) vez(es): $(cut -d' ' -f2- $K/gros.log | tr '\n' ';')"
: > $K/gros.log; sleep 130; echo "nos 130 s seguintes: $(wc -l < $K/gros.log) vez(es)"
echo "CPU do plasmashell nesses 280 s: $(($(cpu "$ps") - t0)) ms"
grep -iE "gros\." $K/plasmashell.log | sort | uniq -c | head
E
cp "$(readlink -f /usr/bin/python3)" /usr/bin/kwin_x11 2>/dev/null
chmod 755 $K/*.sh; rm -f $K/janelas.log; touch $K/{kwin,janelas,sessao}.log; chmod 666 $K/*.log
# numa janela do Xvfb, e não com --virtual: sem placa de vídeo o KWin não captura a própria tela
cat > $K/kwin.sh <<'E'
#!/bin/bash
echo "DISPLAY=$DISPLAY XAUTHORITY=$XAUTHORITY" > /tmp/k30/xvfb
exec dbus-run-session -- kwin_wayland --x11-display "$DISPLAY" --width 1280 --height 800 --xwayland --no-lockscreen --exit-with-session=/tmp/k30/sessao.sh
E
chmod 755 $K/kwin.sh
como timeout 1000 xvfb-run -a -s "-screen 0 1280x800x24" $K/kwin.sh > $K/kwin.log 2>&1
[ -s $K/sessao.log ] || { echo "a sessão não abriu"; tail -30 $K/kwin.log; }
cat $K/sessao.log $K/janelas.log

echo "== o que tem de ter aparecido"
confere "KRunner: firefox não acorda o runner"  grep -q "firefox: nao" $K/sessao.log
confere "KRunner: claude: acorda"               grep -q "claude: sim" $K/sessao.log
confere "KRunner: duas opções, pedido intacto"  grep -qF "['perguntar:diga \"oi\" e \$(id) \$HOME', 'operador:diga \"oi\" e \$(id) \$HOME'] | firefox: 0" $K/sessao.log
confere "KRunner: Run só de quem pode"          grep -q "Run de fora: AccessDenied" $K/sessao.log
confere "gros ask recebeu o pedido intacto"     grep -qF '["-p", "--settings", "/usr/share/gros/agent/perfis/operador.json", "--", "diga \"oi\" e $(id) $HOME"]' $K/claude.log
confere "Konsole entregou o pedido intacto"     grep -qF '["--settings", "/usr/share/gros/agent/perfis/operador.json", "--", "diga \"oi\" e $(id) $HOME"]' $K/claude.log
confere "KRunner: nada residente"               grep -q "30 s depois: nao" $K/sessao.log
confere "Meta+C: em cima, metade da tela"       sh -c "sed -n '/1º/,/2º/p' $K/janelas.log | grep -q 'org.kde.konsole min=false ativa=true y=0 h=400'"
confere "Meta+C: o 2º toque esconde"            sh -c "sed -n '/2º/,/3º/p' $K/janelas.log | grep -q 'org.kde.konsole min=true'"
confere "Meta+C: o 3º toque mostra a mesma"     sh -c "sed -n '/3º/,\$p' $K/janelas.log | grep -q 'min=false ativa=true' && [ \$(grep -o 'pid=.*' $K/janelas.log | sort -u | wc -l) = 1 ]"
confere "conversa acabou: a janela some"        grep -q "claude acabou: 0 Konsole" $K/sessao.log
confere "painel opaco com os dois widgets"      grep -q "opaque .*org.gros.sistema org.gros.agente org.kde.plasma.systemtray" $K/sessao.log
confere "fechado: no máximo a consulta inicial" grep -q "nos 130 s seguintes: 0 vez" $K/sessao.log

confere "Modo ROS: a luz acende em até 2 s"      grep -qE '^luz: .*"segundos": [01]\.' $K/sessao.log
confere "Modo ROS: a luz apaga em até 2 s"       grep -qE '^sem luz: .*"segundos": [01]\.' $K/sessao.log
confere "roteiro da VM vê o Meta+C esconder"     sh -c "grep '^operador na VM 1' $K/sessao.log | grep -q ': false' && grep '^operador na VM 2' $K/sessao.log | grep -q ': true'"

for f in krunner operador operador-escondido painel painel-ros; do
    confere "foto $f" sh -c "[ \$(identify -format %k $K/tela-$f.png) -gt 50 ]"
done

echo "== telas"
for modo in escuro claro; do
    [ $modo = escuro ] && esq=GrosDark || esq=GrosLight
    como kwriteconfig6 --file kdeglobals --group General --key ColorScheme $esq
    cat /usr/share/color-schemes/$esq.colors > "/home/$U/.config/kdeglobals"; chown $U: "/home/$U/.config/kdeglobals"
    for w in sistema agente; do
        [ $w = sistema ] && echo "ros uid=4330" > /run/gros/modo || echo normal > /run/gros/modo
        como env QT_QPA_PLATFORM=xcb timeout 90 xvfb-run -a -s "-screen 0 480x620x24" dbus-run-session -- \
            bash -c "plasmawindowed org.gros.$w > $K/janela-$w.log 2>&1 & sleep 14; import -window root $K/$w-$modo.png; kill %1"
        # tela vazia (o programa não abriu) tem uma cor só
        confere "captura $w $modo" sh -c "[ \$(identify -format %k $K/$w-$modo.png) -gt 50 ]"
    done
done
grep -hiE "gros|error|qml" $K/janela-*.log | sort | uniq -c | head -20
mv /usr/bin/gros.real /usr/bin/gros; rm -f /usr/bin/kwin_x11
echo "falhas: $falhas"; exit $((falhas > 0))
