#!/bin/bash
# O que só um sistema ligado prova: o polkit deixa a sessão ativa criar um ponto sem senha (e só isso), e o sudo do 26.04 pede
# a senha na janela do pedir-senha, que mostra o comando.
#
#   sudo GROS_MAQUINA_DESCARTAVEL=1 tests/ponto-sem-senha.sh [pasta-das-capturas]
#
# Instala pacotes e cria contas NESTA máquina: só numa VM que vai fora depois. O btrfs é um arquivo (loop).
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
FOTOS="${1:-/tmp/ponto-sem-senha}"
[ "$(id -u)" = 0 ] && [ "${GROS_MAQUINA_DESCARTAVEL:-}" = 1 ] || { echo "só como root, numa máquina descartável (GROS_MAQUINA_DESCARTAVEL=1)" >&2; exit 1; }
[ ! -e /etc/snapper/configs/root ] || { echo "esta máquina já tem snapper: não é descartável" >&2; exit 1; }
mkdir -p "$FOTOS"; chmod 755 "$FOTOS"
falhas=0
confere() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then echo "  ok    $d"; else echo "  FALHA $d"; falhas=$((falhas + 1)); fi; }
etapa() { echo; echo ">> $*"; }

etapa "pacotes, snapper num btrfs em arquivo e contas"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -q --no-install-recommends "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-agent_*.deb "$RAIZ"/dist/gros-mcp_*.deb \
    snapper btrfs-progs polkitd pkexec sudo-rs kdialog xvfb xdotool imagemagick fonts-noto-core dbus-x11 > /tmp/apt.log 2>&1 || { tail -30 /tmp/apt.log; exit 1; }
truncate -s 1G /tmp/pontos.img; mkfs.btrfs -q -f /tmp/pontos.img; mkdir -p /mnt/pontos /.snapshots
mount -o loop /tmp/pontos.img /mnt/pontos
snapper -c root create-config /mnt/pontos
mount --bind /mnt/pontos/.snapshots /.snapshots
useradd -m -s /bin/bash bia; useradd -m -s /bin/bash dona; usermod -aG sudo dona
SENHA="teste$RANDOM"; echo "dona:$SENHA" | chpasswd
echo 1 > /etc/gros/agent.level
systemctl reload polkit 2>/dev/null || systemctl restart polkit

etapa "bia, sem sudo, na sessão ativa do console"
cat > /tmp/na-sessao.sh <<'S'
#!/bin/bash
exec > /tmp/na-sessao.log 2>&1
loginctl show-session "$XDG_SESSION_ID" -p Active,Remote,Seat,State | tr '\n' ' '; echo
t0=$(date +%s%N); echo "criou=$(gros snapshot create --auto --tipo pre --onde raiz -- 'antes: teste da bia')"; echo "ms=$(( ($(date +%s%N) - t0) / 1000000 ))"
echo "pelo-usuario=$(systemd-run --user --wait --pipe -q gros snapshot create --auto --tipo unico --onde raiz -- 'do gerenciador do usuário')"
echo "limpo=$(env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=C.UTF-8 gros snapshot create --auto --tipo unico --onde raiz -- 'ambiente limpo, como o portão')"
echo "opcao=$(pkexec --disable-internal-agent /usr/lib/gros/agent/snapshot-criar delete raiz 1 2>&1; echo cod=$?)" | tail -1
snapper -c root delete 1 && echo APAGOU
pkexec --disable-internal-agent /usr/bin/snapper -c root delete 1 && echo APAGOU
pkexec --disable-internal-agent /usr/lib/gros/agent/snapshot-limpeza && echo APAGOU
sudo -n true && echo SUDO
echo fim
S
chmod 755 /tmp/na-sessao.sh
systemd-run -q --unit=sessao-bia -p PAMName=login -p User=bia -p TTYPath=/dev/tty9 -p StandardInput=tty -p TTYReset=yes \
    -p UtmpIdentifier=tty9 -p UtmpMode=user bash -c 'for i in $(seq 40); do [ "$(loginctl show-session "$XDG_SESSION_ID" -p Active --value)" = yes ] && break; sleep 0.25; done; /tmp/na-sessao.sh'
sleep 1; chvt 9
for _ in $(seq 60); do grep -qx fim /tmp/na-sessao.log 2>/dev/null && break; sleep 0.5; done
sed 's/^/   /' /tmp/na-sessao.log
confere "a sessão ativa cria sem senha"                     grep -qE '^criou=[0-9]+$' /tmp/na-sessao.log
confere "também do gerenciador do usuário (é onde o Konsole roda)" grep -qE '^pelo-usuario=[0-9]+$' /tmp/na-sessao.log
confere "e com o ambiente limpo do portão"                  grep -qE '^limpo=[0-9]+$' /tmp/na-sessao.log
confere "o ajudante recusa o que não é criar"               grep -q 'cod=2' /tmp/na-sessao.log
confere "sem sudo, ela não apaga nada"                      sh -c "! grep -qE 'APAGOU|SUDO' /tmp/na-sessao.log"
confere "a marca é do root, com o uid dela"                 sh -c "[ \$(stat -c %u:%a /run/gros/pontos-$(id -u bia).json) = 0:644 ]"
confere "o snapshot diz de quem é"                          grep -q "<value>$(id -u bia)</value>" /.snapshots/1/info.xml
confere "fora de uma sessão ativa, não cria"                sh -c "! runuser -u bia -- gros snapshot create --auto --tipo unico --onde raiz -- x"

etapa "a janela da senha"
Xvfb :99 -screen 0 1000x700x24 > /dev/null 2>&1 & X=$!
trap 'kill $X' EXIT
sleep 2; export DISPLAY=:99; xhost + > /dev/null 2>&1 || true
sudo() { echo "não use" >&2; return 1; }
dona() { setsid -w runuser -u dona -- env -i HOME=/home/dona PATH=/usr/lib/gros/agent/bin:/usr/bin:/bin LANG=pt_BR.UTF-8 DISPLAY=:99 XDG_RUNTIME_DIR=/home/dona "$@" < /dev/null; }
janela() {   # espera a janela e fotografa: janela <nome>
    for _ in $(seq 60); do W="$(xdotool search --name 'senha de administrador' 2>/dev/null | tail -1)" || true; [ -n "$W" ] && break; sleep 0.5; done
    [ -n "$W" ] || return 1
    sleep 2; import -window root "$FOTOS/$1.png"
}
digita() { xdotool windowfocus "$W" 2>/dev/null || true; xdotool type --delay 40 "$1"; xdotool key Return; }
dona sudo apt-get install --dry-run htop > /tmp/janela1.log 2>&1 & P=$!
confere "o sudo sem terminal abre a janela"                 janela senha-do-sudo
ps -ef > /tmp/ps.log
digita "$SENHA"; C=0; wait $P || C=$?
tail -3 /tmp/janela1.log | sed 's/^/   /'
confere "com a senha, o comando roda como root"             sh -c "[ $C = 0 ] && grep -qi 'htop' /tmp/janela1.log"
confere "a senha não aparece em processo nem na saída"      sh -c "! grep -q '$SENHA' /tmp/ps.log /tmp/janela1.log"
dona sudo id -u > /tmp/janela2.log 2>&1 & P=$!
janela cancelar; xdotool windowfocus "$W" 2>/dev/null || true; xdotool key Escape; T="$(date +%s)"; C=0; wait $P || C=$?
confere "cancelou uma vez, a janela não volta"              test $(( $(date +%s) - T )) -lt 15
sed 's/^/   /' /tmp/janela2.log
confere "cancelar não roda nada"                            sh -c "[ $C != 0 ] && ! grep -qx 0 /tmp/janela2.log"
dona sudo id -u > /tmp/janela4.log 2>&1 & P=$!
janela errada-1 || true; digita "nao-e-esta"; sleep 6; janela errada-2 || true; digita "$SENHA"; C=0; wait $P || C=$?
confere "errou a senha, tenta de novo"                      grep -qx 0 /tmp/janela4.log
dona env DISPLAY= sudo id -u > /tmp/janela3.log 2>&1 || true
confere "sem tela, diz por quê e não espera"                grep -q 'sessão gráfica' /tmp/janela3.log
confere "um programa qualquer não abre a janela"            sh -c "! setsid -w runuser -u dona -- env DISPLAY=:99 /usr/lib/gros/agent/pedir-senha x < /dev/null"

etapa "gros-mcp: uma janela por ferramenta, e a senha não sobra"
cat > /tmp/mcp.py <<'S'
import sys, time
sys.path.insert(0, "/usr/lib/gros/mcp")
from gros_mcp import executar as e
print("pode", e.pode_pedir_senha(), "livre", e.sudo_livre(), flush=True)
for _ in range(2):
    r = e.rodar(["id", "-u"], root=True, com_senha=True); print("passo", r.codigo, r.out.strip(), r.err.strip()[:80], flush=True)
e.esquecer_senha()
r = e.rodar(["id", "-u"], root=True); print("depois", r.sem_senha, flush=True)
S
dona python3 /tmp/mcp.py > /tmp/mcp.log 2>&1 & P=$!
janela gros-mcp && digita "$SENHA"
C=0; timeout 60 tail --pid=$P -f /dev/null || kill $P; wait $P || C=$?
sed 's/^/   /' /tmp/mcp.log
confere "dois passos com uma janela só"                     test "$(grep -c '^passo 0 0' /tmp/mcp.log)" = 2
confere "a senha guardada sai no fim da ferramenta"         grep -qx 'depois True' /tmp/mcp.log

echo
if [ "$falhas" -eq 0 ]; then echo "PONTO SEM SENHA: tudo certo"; else echo "PONTO SEM SENHA: $falhas falha(s)"; exit 1; fi
