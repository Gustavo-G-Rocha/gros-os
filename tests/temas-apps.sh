#!/bin/bash
# Abre cada programa de verdade, num X virtual, com os .deb do GROS instalados, e confere na foto da tela que as cores
# são as do tema (ADR 0028). Não é parte do `make teste`: instala programas e pede sudo, internet e systemd de usuário.
# Feito para máquina descartável (forja/ponte.py) com Ubuntu 26.04. Precisa de `make deb` antes.
#     tests/temas-apps.sh konsole|kate|vscode|firefox|flatpak|ros [pasta-das-fotos]
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
PARTE="${1:?uso: temas-apps.sh konsole|kate|vscode|firefox|flatpak|ros [pasta]}"
FOTOS="${2:-/tmp/temas-apps}"
FALHAS=0
mkdir -p "$FOTOS"
unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME      # a máquina do GitHub as define: aqui vale o HOME de cada parte

instalar() { sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@" > /tmp/apt.log 2>&1 || { tail -5 /tmp/apt.log; exit 1; }; }
fornecedor() {      # fornecedor <nome do .sources>
    local r="$RAIZ/packages/gros-repos/raiz"
    sudo cp "$r"/usr/share/keyrings/* /usr/share/keyrings/
    sudo cp "$r/usr/share/gros/repos/$1.sources" /etc/apt/sources.list.d/
    sudo cp "$r"/etc/apt/preferences.d/* /etc/apt/preferences.d/
    sudo apt-get update -qq
}
token() { python3 - "$RAIZ" "$1" "$2" <<'PY'
import sys; from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/theme"); import gerar
print(gerar.ler_tokens(Path(sys.argv[1], "distro.conf"))["temas"][sys.argv[2]][sys.argv[3]])
PY
}
certo() { echo "ok: $1"; }
errado() { echo "FALHOU: $1"; FALHAS=$((FALHAS + 1)); }
confere() { local d="$1"; shift; if "$@"; then certo "$d"; else errado "$d"; fi; }
esquemas() { local d; for d in "$RAIZ/theme/saida/color-schemes" /usr/share/color-schemes; do [ -d "$d" ] && { echo "$d"; return; }; done; }
tema() {            # tema escuro|claro: o que o Plasma grava no kdeglobals ao aplicar o tema global
    local esq=GrosDark; [ "$1" = claro ] && esq=GrosLight
    mkdir -p ~/.config
    { sed -n '/^\[Colors:/,$p' "$(esquemas)/$esq.colors" | sed "/^\[General\]/,\$d"; printf '[General]\nColorScheme=%s\n' "$esq"; } > ~/.config/.kdeglobals.novo
    mv ~/.config/.kdeglobals.novo ~/.config/kdeglobals
}
foto() { import -window root "$FOTOS/$1.png"; }
# tem_cor <foto> <#cor> <mínimo de pixels>
tem_cor() {
    local n; n="$(convert "$FOTOS/$1.png" -depth 8 -format '%c' histogram:info:- | grep -i -- "${2}" | awk -F: '{s += $1} END {print s + 0}')"
    echo "   $1: $2 em $n pixels (mínimo $3)"; [ "$n" -ge "$3" ]
}
sem_cor() { ! tem_cor "$@"; }
ver_cores() {       # ver_cores <foto> <modo> <token:mínimo>...
    local f="$1" m="$2" p; shift 2
    for p in "$@"; do confere "$f: ${p%%:*} do $m na tela" tem_cor "$f" "$(token "$m" "${p%%:*}")" "${p#*:}"; done
}

[ "$PARTE" = ros ] || instalar "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-theme_*.deb xvfb xauth imagemagick dbus dbus-user-session x11-utils xdotool
export DISPLAY=:77 LIBGL_ALWAYS_SOFTWARE=1 LANG=C.UTF-8 XDG_CURRENT_DESKTOP=KDE KDE_SESSION_VERSION=6
Xvfb :77 -screen 0 1280x800x24 > /dev/null 2>&1 & X=$!
trap 'kill $X 2>/dev/null' EXIT
[ "$PARTE" = ros ] || { sudo loginctl enable-linger "$USER"; sleep 2; }
export XDG_RUNTIME_DIR="/run/user/$(id -u)" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"

case "$PARTE" in
konsole)
    instalar konsole breeze breeze-icon-theme plasma-integration
    dpkg-deb -x "$RAIZ"/dist/gros-desktop_*.deb /tmp/desktop
    sudo cp /tmp/desktop/etc/xdg/konsolerc /etc/xdg/
    sudo cp /tmp/desktop/usr/lib/systemd/user/gros-tema-apps.* /etc/systemd/user/
    tema escuro
    systemctl --user daemon-reload
    systemctl --user start gros-tema-apps.path || errado "a unidade .path não liga"
    # um aberto normalmente e outro com -e, como os menus do Dolphin abrem: o Konsole dá a este um perfil sem nome
    konsole --profile GROS-ROS.profile > /tmp/konsole.log 2>&1 &
    konsole --profile GROS-Claude.profile -e sleep 600 >> /tmp/konsole.log 2>&1 &
    sleep 10
    janelas() { xdotool search --onlyvisible --class konsole; }
    # uma ao lado da outra; o foco é o que faz o Konsole pintar a cor da aba (ViewContainer::currentSessionControllerChanged)
    arrumar() { local x=0 w; for w in $(janelas); do xdotool windowsize "$w" 630 700 windowmove "$w" "$x" 0 windowfocus "$w"; x=$((x + 640)); sleep 1; done; sleep 1; }
    arrumar; foto konsole-escuro
    ver_cores konsole-escuro escuro fundo:300000 primaria:50 destaque:50
    tema claro; sleep 12; foto konsole-claro
    ver_cores konsole-claro claro fundo:300000
    ver_cores konsole-claro escuro primaria:50 destaque:50
    confere "nada do escuro sobrou nas janelas abertas" sem_cor konsole-claro "$(token escuro fundo)" 200000
    [ "$FALHAS" = 0 ] || { systemctl --user show-environment | grep -E "XDG|HOME"; ls -l ~/.local/share/konsole /usr/share/gros/tema/konsole; tail -5 /tmp/konsole.log; }
    konsole -e sleep 600 >> /tmp/konsole.log 2>&1 & sleep 6
    foto konsole-nova-no-claro
    tema escuro; sleep 12; arrumar; foto konsole-de-volta
    ver_cores konsole-de-volta escuro fundo:300000
    confere "de volta ao escuro, o esquema do usuário sai" test ! -e ~/.local/share/konsole/GROS.colorscheme
    systemctl --user show gros-tema-apps.path gros-tema-apps.service -p ActiveState,Result
    confere "a unidade .path continua de pé" systemctl --user is-active --quiet gros-tema-apps.path
    ;;
kate)
    instalar kate plasma-integration breeze breeze-icon-theme
    printf '#include <vector>\n// comentário\nint main() {\n  const char *s = "texto";\n  return 42;\n}\n' > /tmp/x.cpp
    for m in escuro claro; do
        tema "$m"; rm -rf ~/.config/kate* ~/.local/share/kate
        kate -n /tmp/x.cpp > /tmp/kate.log 2>&1 & p=$!
        sleep 12; xdotool search --onlyvisible --class kate windowsize %@ 1200 760 2>/dev/null; sleep 2
        xdotool key Escape; foto "kate-$m"; kill $p; wait $p 2>/dev/null
        ver_cores "kate-$m" "$m" fundo:200000 texto:20
        confere "kate-$m: palavra-chave na cor do tema" tem_cor "kate-$m" "$(token "$m" contorno)" 5
        confere "kate-$m: texto literal na cor do tema" tem_cor "kate-$m" "$(token "$m" positivo)" 10
    done
    ;;
vscode)
    fornecedor vscode; instalar code
    printf 'def f(x):\n    """texto"""\n    return x + 42  # comentario\n\nclass A:\n    pass\n' > /tmp/x.py
    for m in escuro claro; do
        extra=(); [ "$m" = escuro ] && extra=(--force-dark-mode)
        code --no-sandbox --disable-gpu --user-data-dir "/tmp/code-$m" --skip-welcome --skip-release-notes --disable-workspace-trust \
            --wait "${extra[@]}" /tmp/x.py > "/tmp/code-$m.log" 2>&1 & p=$!
        sleep 30; xdotool search --onlyvisible --class code windowsize %@ 1200 760 2>/dev/null; sleep 4
        foto "vscode-$m"; pkill -f "code-$m"; wait $p 2>/dev/null
        ver_cores "vscode-$m" "$m" fundo:100000 cartao:20000 secundaria:5000
        confere "vscode-$m: palavra-chave na cor do tema" tem_cor "vscode-$m" "$(token "$m" contorno)" 10
    done
    ;;
firefox)
    fornecedor mozilla; instalar firefox
    abrir_firefox() {       # abrir_firefox <nome> <escuro|claro> [pref a mais]
        local perfil="/tmp/ff-$1"; mkdir -p "$perfil"
        { echo 'user_pref("browser.aboutwelcome.enabled", false); user_pref("datareporting.policy.dataSubmissionEnabled", false);'
          echo 'user_pref("termsofuse.bypassNotification", true);'
          echo "user_pref(\"ui.systemUsesDarkTheme\", $([ "$2" = escuro ] && echo 1 || echo 0)); ${3:-}"; } > "$perfil/user.js"
        firefox --no-remote --profile "$perfil" about:blank > "/tmp/ff-$1.log" 2>&1 & local p=$!
        sleep 20; xdotool search --onlyvisible --class firefox windowsize %@ 1200 760 2>/dev/null; sleep 3
        foto "firefox-$1"; pkill -f "profile $perfil"; wait $p 2>/dev/null
        grep -aE "activeThemeID|gros.tema" "$perfil/prefs.js"
    }
    for m in escuro claro; do
        abrir_firefox "$m" "$m"
        ver_cores "firefox-$m" "$m" cartao:20000 secundaria:20000
        confere "firefox-$m: o tema do GROS foi escolhido" grep -q 'activeThemeID", "tema@gros-os"' "/tmp/ff-$m/prefs.js"
        abrir_firefox "$m" "$m"
        ver_cores "firefox-$m" "$m" cartao:20000 secundaria:20000       # e continua na segunda vez
    done
    # quem já recebeu a oferta e voltou para o tema do Firefox fica com ele
    abrir_firefox recusou escuro 'user_pref("gros.tema.oferecido", true);'
    confere "firefox-recusou: a escolha do usuário fica" sem_cor firefox-recusou "$(token escuro secundaria)" 20000
    ;;
flatpak)
    instalar flatpak
    printf '[Context]\nsockets=!x11;\n' | sudo install -D -m 0644 /dev/stdin /var/lib/flatpak/overrides/global
    dpkg-deb -e "$RAIZ"/dist/gros-desktop_*.deb /tmp/desktop-control
    sudo sh /tmp/desktop-control/postinst configure "" || errado "o postinst do gros-desktop falhou"
    flatpak override --system --show
    confere "Flatpak lê as cores do tema" bash -c 'flatpak override --system --show | grep -q "xdg-config/kdeglobals:ro"'
    confere "o que o dono já tinha posto fica" bash -c 'flatpak override --system --show | grep -q "!x11"'
    ;;
ros)
    # direto do repositório, num HOME próprio: roda também na forja, que já tem o ROS e não é descartável
    [ -d /opt/ros/lyrical ] || { fornecedor ros; instalar ros-lyrical-rviz2 ros-lyrical-ros-gz-sim; }
    HOME="$(mktemp -d)"; export HOME XDG_RUNTIME_DIR="$HOME" GROS_TEMA="$RAIZ/theme/saida/aplicativos"
    export GROS_TEMA_APPS="$RAIZ/tools/gros/cli/_tema_apps.py" GZ_PARTITION=k16-$$ ROS_LOCALHOST_ONLY=1
    set +u; . /opt/ros/lyrical/setup.bash; set -u
    W="$RAIZ/packages/gros-desktop/raiz/usr/lib/gros/ros/abrir-gui"
    for m in escuro claro; do
        tema "$m"
        setsid bash "$W" rviz2 > "/tmp/k16-rviz-$m.log" 2>&1 & p=$!
        sleep "${ESPERA:-25}"; foto "rviz-$m"; kill -- -$p; wait $p 2>/dev/null
        ver_cores "rviz-$m" "$m" fundo:50000
        confere "rviz-$m: grade na cor do tema" grep -q "Color: $(python3 -c "c='$(token "$m" texto_secundario)'; print('; '.join(str(int(c[i:i+2],16)) for i in (1,3,5)))")" "$HOME/.rviz2/default.rviz"
        # só a janela: o fundo da cena é o do mundo (o SDF dá um <scene> cinza a quem não tem)
        printf '<sdf version="1.9"><world name="k16"><light name="sol" type="directional"/></world></sdf>' > "$HOME/mundo.sdf"
        setsid bash "$W" gz sim "$HOME/mundo.sdf" > "/tmp/k16-gz-$m.log" 2>&1 & p=$!
        sleep "${ESPERA:-45}"; foto "gazebo-$m"; kill -- -$p; wait $p 2>/dev/null
        ver_cores "gazebo-$m" "$m" cartao:3000 primaria:300
        tail -3 "/tmp/k16-gz-$m.log"
    done
    rm -rf "$HOME"
    ;;
*) echo "parte desconhecida: $PARTE" >&2; exit 2 ;;
esac

echo "temas-apps $PARTE: $FALHAS falha(s)"
if [ "${GROS_FOTOS_NO_TEXTO:-0}" = 1 ]; then     # a ponte só devolve texto
    shopt -s nullglob
    for f in "$FOTOS"/*.png; do convert "$f" -resize 60% -quality 60 "${f%.png}.jpg"; echo "FOTO $(basename "$f" .png) $(base64 -w0 < "${f%.png}.jpg")"; done
fi
[ "$FALHAS" = 0 ]
