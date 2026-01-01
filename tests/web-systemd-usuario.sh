#!/bin/bash
# Node-RED e as extensões do VS Code com o systemd de usuário DE VERDADE e a loja de verdade (ADR 0047): liga, confere e
# para o node-red.service; roda o gros-vscode-extensoes.service, confere a lista e mede tempo, download, disco e memória.
#
# INSTALA pacotes e o repositório da Microsoft na máquina em que roda: só em máquina descartável (a do GitHub), como
# usuário comum com sudo:  GROS_DESCARTAVEL=1 tests/web-systemd-usuario.sh      antes: make deb e os externos node-red
set -uo pipefail
[ "${GROS_DESCARTAVEL:-}" = 1 ] || { echo "instala programas nesta máquina; se ela é descartável: GROS_DESCARTAVEL=1 $0" >&2; exit 2; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
falhas=0
ok() { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }

sudo loginctl enable-linger "$USER"
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "$RAIZ"/dist/gros-repos_*.deb > /tmp/apt1.log 2>&1 \
    && sudo apt-get update -q > /tmp/apt2.log 2>&1
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "$RAIZ"/dist/gros-vscode_*.deb \
    "$RAIZ"/dist/extras/node-red_*.deb code > /tmp/apt3.log 2>&1 || { tail -20 /tmp/apt[123].log; exit 1; }
systemctl --user daemon-reload || { echo "sem systemd de usuário" >&2; exit 2; }

echo ">> Node-RED"
[ "$(systemctl --user is-enabled node-red.service)" = disabled ] && ok "desligado por padrão" || falha "is-enabled: $(systemctl --user is-enabled node-red.service)"
[ "$(systemctl --user is-active node-red.service)" = inactive ] && ok "parado depois de instalar" || falha "rodando sem ninguém pedir"
systemctl --user start node-red.service
for _ in $(seq 60); do curl -fs -o /dev/null http://127.0.0.1:1880/ && break; sleep 1; done
escuta="$(ss -Hltn 'sport = :1880' | awk '{print $4}')"
[ "$escuta" = 127.0.0.1:1880 ] && ok "atende só em $escuta" || { falha "escuta em: ${escuta:-nada}"; journalctl --user -u node-red -n 20 --no-pager; }
echo "        memória: $(( $(systemctl --user show -P MemoryCurrent node-red.service) / 1048576 )) MB"
systemctl --user stop node-red.service
[ "$(systemctl --user show -P Result node-red.service)" = success ] && [ -z "$(ss -Hltn 'sport = :1880')" ] && ok "para limpo" || falha "não parou direito"

echo ">> de quem é a tarefa das extensões"
# conta de pessoa (o controle), tela de login e root: cada uma sobe o próprio systemd de usuário, como num boot
sudo systemctl mask sddm.service > /dev/null 2>&1        # só a conta e os arquivos dela interessam
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends sddm > /tmp/apt4.log 2>&1 || { tail -20 /tmp/apt4.log; exit 1; }
# a máquina do GitHub traz XDG_CONFIG_HOME=/home/runner/.config aqui, o que esconde o defeito com um "permission denied"
sudo sed -i '/^XDG_/d' /etc/environment
sudo useradd -m pessoa
como() { local c="$1"; shift; sudo runuser -u "$c" -- env XDG_RUNTIME_DIR="/run/user/$(id -u "$c")" "$@"; }
# faz o papel do Plasma: o graphical-session.target não aceita start à mão
printf '[Unit]\nBindsTo=graphical-session.target\nBefore=graphical-session.target\n[Service]\nExecStart=/bin/sleep 600\n' \
    | sudo tee /etc/systemd/user/teste-sessao.service > /dev/null
for c in pessoa sddm root; do
    espera=inactive; [ "$c" = pessoa ] && espera=active
    sudo systemctl restart "user@$(id -u "$c").service" || { falha "$c: sem systemd de usuário"; continue; }
    # o systemd do dono sobe no boot, sem ninguém entrar (ADR 0012, §5): nada se baixa antes da área de trabalho
    estado="$(como "$c" systemctl --user is-active gros-vscode-extensoes.timer)"
    [ "$estado" = inactive ] && ok "$c: sem área de trabalho, o timer espera" || falha "$c: timer $estado antes do login"
    como "$c" systemctl --user start teste-sessao.service
    [ "$(como "$c" systemctl --user is-active graphical-session.target)" = active ] || falha "$c: não simulei a área de trabalho"
    estado="$(como "$c" systemctl --user is-active gros-vscode-extensoes.timer)"
    [ "$estado" = "$espera" ] && ok "$c: timer $estado" || falha "$c: timer $estado, esperava $espera"
    if [ "$c" != pessoa ]; then
        como "$c" systemctl --user start gros-vscode-extensoes.service
        [ "$(como "$c" systemctl --user show -P ConditionResult gros-vscode-extensoes.service)" = no ] \
            && [ -z "$(como "$c" systemctl --user show -P ExecMainStartTimestamp gros-vscode-extensoes.service)" ] \
            && ok "$c: nem chamado à mão o serviço roda" || falha "$c: o serviço rodou"
        sudo test -e "$(getent passwd "$c" | cut -d: -f6)/.vscode" && falha "$c: ganhou .vscode" || ok "$c: nada na pasta dela"
    fi
    sudo systemctl stop "user@$(id -u "$c").service"
done

echo ">> extensões do VS Code"
systemctl --user show -P Wants graphical-session.target | grep -qw gros-vscode-extensoes.timer && ok "o timer vale para toda conta" || falha "o graphical-session.target não chama o timer"
bytes() { awk 'NR > 2 && $1 != "lo:" {s += $2} END {print s}' /proc/net/dev; }
antes=$(bytes); inicio=$SECONDS
systemctl --user start gros-vscode-extensoes.service
echo "        $((SECONDS - inicio)) s; baixou $(( ($(bytes) - antes) / 1000000 )) MB; em disco $(du -sm ~/.vscode/extensions | cut -f1) MB"
systemctl --user show gros-vscode-extensoes.service -p Result,MemoryPeak,CPUUsageNSec | sed 's/^/        /'
journalctl --user -u gros-vscode-extensoes --no-pager -o cat | grep -E "pronta|não instalou|Consumed" | sed 's/^/        /'
du -sm ~/.vscode/extensions/*/ | sort -rn | head -8 | sed 's/^/        /'
tem="$(code --list-extensions | tr '[:upper:]' '[:lower:]')"
while IFS=$'\t' read -r id _; do
    case "$id" in ''|\#*) continue ;; esac
    grep -qxF "${id,,}" <<< "$tem" && ok "$id" || falha "$id não está instalada"
done < /usr/share/gros/vscode/extensoes.tsv
echo "        todas: $(tr '\n' ' ' <<< "$tem")"
code --uninstall-extension JakeBecker.elixir-ls > /dev/null 2>&1
inicio=$(date +%s%N)
systemctl --user start gros-vscode-extensoes.service
echo "        nos logins seguintes: $(( ($(date +%s%N) - inicio) / 1000000 )) ms"
code --list-extensions | grep -qi elixir-ls && falha "a extensão removida voltou" || ok "a que a pessoa removeu não volta"

echo
if [ "$falhas" = 0 ]; then echo "WEB/SYSTEMD: tudo certo"; else echo "WEB/SYSTEMD: $falhas falha(s)"; exit 1; fi
