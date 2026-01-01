#!/bin/bash
# Fumaça do gros-boas-vindas num Ubuntu 26.04 limpo (chroot). Confere, com o pacote INSTALADO:
#   - as dependências reais do archive (python3-pyqt6, pkexec, konsole...) resolvem e importam;
#   - o ajudante de nível faz o que o pkexec mandaria (nível + grupo gros-agent só com o intermediário do sudo);
#   - o ajudante de rotinas mascara e desmascara as rotinas de sistema do gros-agent instalado;
#   - o autostart abre só uma vez por usuário;
#   - o render offscreen de todas as telas, com os esquemas de cor, kdeglobals e fontes instalados.
# NÃO testa: polkit de verdade (precisa de D-Bus e de sessão), Konsole abrindo, sessão Plasma — isso é VM.
#
# Uso (root):  tests/fumaca-boas-vindas.sh [chroot-base] [pasta-para-copiar-as-capturas]
#   GROS_CHROOT_TMP=/srv/gros-lab/<seu-dir>  onde criar a cópia descartável (padrão: /srv/gros-lab)
# shellcheck disable=SC2016  # aspas simples de propósito: o $ é expandido dentro do chroot
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
CAPTURAS="${2:-}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta o chroot base em $BASE (rode 'sudo make fumaca' uma vez)" >&2; exit 1; }
for p in gros-core gros-theme gros-agent gros-boas-vindas; do
    ls "$RAIZ"/dist/${p}_*.deb >/dev/null 2>&1 || { echo "falta dist/$p (rode 'make deb')" >&2; exit 1; }
done

mkdir -p "${GROS_CHROOT_TMP:-/srv/gros-lab}"
T="$(mktemp -d "${GROS_CHROOT_TMP:-/srv/gros-lab}/fumaca-bv.XXXXXX")"
limpar() {
    for m in dev/pts dev proc sys; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"; mount --bind /dev/pts "$T/dev/pts"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
mkdir -p "$T/tmp/deb"
for p in gros-core gros-theme gros-agent gros-boas-vindas; do cp "$RAIZ"/dist/${p}_*.deb "$T/tmp/deb/"; done

dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
como_ana() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LANG=pt_BR.UTF-8 LC_ALL=C.UTF-8 HOME=/home/ana \
             USER=ana LOGNAME=ana XDG_RUNTIME_DIR=/tmp/run-ana QT_QPA_PLATFORM=offscreen setpriv --reuid=1000 --regid=1000 --init-groups "$@"; }
falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$desc"; else falha "$desc"; fi; }
contem() { grep -q -- "$2" <<<"$1"; }

echo ">> base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME')"
echo ">> instalando gros-core, gros-theme, gros-agent e gros-boas-vindas (com Recommends, como na ISO)"
dentro apt-get update -qq
dentro sh -c 'apt-get install -y -q /tmp/deb/*.deb' > "$T/tmp/apt.log" 2>&1 || { tail -40 "$T/tmp/apt.log"; echo "FALHA: instalação"; exit 1; }
echo "   $(grep -c '^Setting up' "$T/tmp/apt.log") pacotes configurados"

echo ">> conferindo o pacote"
confere "gros-boas-vindas instalado"            dentro sh -c "dpkg-query -W -f='\${Status}' gros-boas-vindas | grep -q 'install ok installed'"
confere "PyQt6 do 26.04 importa"                dentro python3 -c 'import PyQt6.QtWidgets'
confere "marca: a onça, não o texto"            dentro env QT_QPA_PLATFORM=offscreen python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/boas-vindas"); from boasvindas import janela as j; a = j.QApplication([]); assert j.Marca(32).objectName() == "marcaImagem"'
confere "pkexec instalado"                      dentro test -u /usr/bin/pkexec
confere "konsole instalado"                     dentro test -x /usr/bin/konsole
confere "gh instalado (Recommends)"             dentro test -x /usr/bin/gh
confere "gros-boas-vindas --help"               dentro gros-boas-vindas --help
confere "política polkit no lugar"              dentro test -f /usr/share/polkit-1/actions/org.gros.boas-vindas.policy
confere "polkit: só baixar o nível sai sem senha" dentro sh -c '[ "$(grep -c "<allow_active>yes<" /usr/share/polkit-1/actions/org.gros.boas-vindas.policy)" = 1 ]'
confere "política polkit: XML válido"           dentro python3 -c 'import xml.etree.ElementTree as E; E.parse("/usr/share/polkit-1/actions/org.gros.boas-vindas.policy")'
confere "ajudante: root:root 0755"              dentro sh -c '[ "$(stat -c %U:%G:%a /usr/lib/gros/boas-vindas/aplicar-nivel)" = root:root:755 ]'
confere "autostart no /etc/xdg"                 dentro grep -q -- '--autostart' /etc/xdg/autostart/gros-boas-vindas.desktop
confere "sem __pycache__ no pacote"             dentro sh -c '! dpkg -L gros-boas-vindas | grep -q __pycache__'

echo ">> ajudante de nível (como o pkexec chamaria)"
dentro useradd -m -u 1000 -s /bin/bash -G sudo ana
confere "a tela encontra o nível 3 e o Remote Control já ligados, na conta do dono" \
    dentro setpriv --reuid=1000 --regid=1000 --clear-groups env HOME=/home/ana python3 -B -c 'import sys; sys.path.insert(0, "/usr/lib/gros/boas-vindas"); from boasvindas import logica
s = logica.situacao_atual(); assert (s.nivel, s.dono, s.remote, s.aviso_nivel) == (3, True, True, ""), s'
saida="$(dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-nivel 3 2>&1)" && r=0 || r=$?
while IFS= read -r l; do echo "      $l"; done <<<"$saida"
confere "nível 3 aplicado"                      sh -c "[ $r = 0 ] && [ \"\$(cat $T/etc/gros/agent.level)\" = 3 ]"
confere "nível 3: modo bypassPermissions"       dentro grep -q bypassPermissions /etc/claude-code/managed-settings.d/20-gros-nivel.json
# achado 16 da junção: sem o intermediário do sudo, ninguém entra no gros-agent (a regra seria NOPASSWD: ALL)
confere "sem intermediário: ana fica de fora"   dentro sh -c '! id -nG ana | tr " " "\n" | grep -qx gros-agent'
confere "avisa que ficou de fora"               contem "$saida" "ana fica de fora"
confere "sem intermediário: sudo pede senha"    dentro sh -c '! sudo -l -U ana | grep -q NOPASSWD'
confere "regra PASSWD depois do NOPASSWD"       dentro sh -c 'tail -n 1 /etc/sudoers.d/gros-agent | grep -q " PASSWD: /usr/lib/gros/agent/retomar"'
dentro touch /etc/gros/sudo-intermediario
saida="$(dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-nivel 3 2>&1)" || true
confere "com intermediário: ana entrou"         dentro sh -c 'id -nG ana | tr " " "\n" | grep -qx gros-agent'
confere "avisa que vale no próximo login"       contem "$saida" "ana adicionado"
confere "regra só alcança o sudo-portao"        dentro sh -c 'sudo -l -U ana | grep -q "NOPASSWD: /usr/lib/gros/agent/sudo-portao" && ! sudo -l -U ana | grep -q "NOPASSWD: ALL"'
saida="$(dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-nivel 3 2>&1)" || true
confere "de novo: 'já estava'"                  contem "$saida" "ana já estava"
confere "assistente vê a ana no grupo (sem relogin)" \
    dentro setpriv --reuid=1000 --regid=1000 --clear-groups python3 -B -c 'import sys; sys.path.insert(0, "/usr/lib/gros/boas-vindas"); from boasvindas import ambiente as a
assert a.no_grupo_agente() and a.sudo_intermediario()'
dentro rm -f /etc/gros/sudo-intermediario
saida="$(dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-nivel 3 2>&1)" || true
confere "intermediário desligado: ana sai"      contem "$saida" "ana retirado"
confere "ana fora do grupo"                     dentro sh -c '! id -nG ana | tr " " "\n" | grep -qx gros-agent'
confere "ajudante que baixa: root:root 0755"    dentro sh -c '[ "$(stat -c %U:%G:%a /usr/lib/gros/boas-vindas/baixar-nivel)" = root:root:755 ]'
confere "baixar para 2 (ajudante sem senha)"    dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/baixar-nivel 2
confere "nível 2 aplicado"                      sh -c "[ \"\$(cat $T/etc/gros/agent.level)\" = 2 ]"
confere "baixar-nivel não sobe (3 e igual)"     dentro sh -c 'export PKEXEC_UID=1000; a=/usr/lib/gros/boas-vindas/baixar-nivel; $a 3; [ $? = 2 ] && { $a 2; [ $? = 1 ]; }'
confere "baixar para 1 (ajudante sem senha)"    dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/baixar-nivel 1
confere "baixar-nivel sem PKEXEC_UID: recusa"   dentro sh -c '/usr/lib/gros/boas-vindas/baixar-nivel 0; [ $? = 1 ]'
confere "nível 1: sem sudo sem senha"           dentro sh -c '! test -e /etc/sudoers.d/gros-agent && ! sudo -l -U ana | grep -q NOPASSWD'
confere "sem PKEXEC_UID: recusa"                dentro sh -c '/usr/lib/gros/boas-vindas/aplicar-nivel 3; [ $? = 1 ]'
confere "nível inválido: recusa (2)"            dentro sh -c 'PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-nivel 9; [ $? = 2 ]'
confere "recusa não mexeu no nível"             sh -c "[ \"\$(cat $T/etc/gros/agent.level)\" = 1 ]"

echo ">> ajudante de rotinas (como o pkexec chamaria; no chroot o systemctl só grava os links)"
confere "ajudante de rotinas: root:root 0755"   dentro sh -c '[ "$(stat -c %U:%G:%a /usr/lib/gros/boas-vindas/aplicar-rotinas)" = root:root:755 ]'
confere "assistente acha as rotinas do gros-agent instalado (3 de sistema, 5 de usuário e o diagnóstico)" \
    dentro python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/boas-vindas"); from boasvindas import ambiente as a
s, u = a.rotinas_sistema(), a.rotinas_usuario()
assert list(s) == list(a.ROTINAS_SISTEMA) and not any(s.values()), s
assert len(u) == 6 and not any(u.values()), u'
saida="$(dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-rotinas nao 2>&1)" && r=0 || r=$?
while IFS= read -r l; do echo "      $l"; done <<<"$saida"
confere "desligar: saiu 0"                      test "$r" = 0
for u in gros-agent-saude-diaria.timer gros-agent-atualizacao-semanal.timer gros-agent-revisao-da-distro.timer gros-agent-diagnostico@.service; do
    confere "desligar: $u mascarada"            sh -c "[ \"\$(readlink '$T/etc/systemd/system/$u')\" = /dev/null ]"
done
confere "assistente lê as 3 como desligadas"   dentro python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/boas-vindas"); from boasvindas import ambiente as a
assert all(a.rotinas_sistema().values())'
confere "religar"                               dentro env PKEXEC_UID=1000 /usr/lib/gros/boas-vindas/aplicar-rotinas sim
confere "religar: nenhum mask sobrou"           sh -c "! ls '$T'/etc/systemd/system/gros-agent-* >/dev/null 2>&1"
confere "rotinas sem PKEXEC_UID: recusa"        dentro sh -c '/usr/lib/gros/boas-vindas/aplicar-rotinas nao; [ $? = 1 ]'
confere "recusa não mascarou nada"              sh -c "! ls '$T'/etc/systemd/system/gros-agent-* >/dev/null 2>&1"

echo ">> autostart: uma vez por usuário"
mkdir -p "$T/tmp/run-ana" && chroot "$T" chown ana:ana /tmp/run-ana && chmod 700 "$T/tmp/run-ana"
r=0; como_ana timeout 8 gros-boas-vindas --autostart >/dev/null 2>&1 || r=$?
confere "sem marca: abre o assistente (fica aberto até o timeout)" test "$r" = 124
como_ana sh -c 'mkdir -p ~/.config/gros && echo teste > ~/.config/gros/boas-vindas.feito'
r=0; como_ana timeout 8 gros-boas-vindas --autostart >/dev/null 2>&1 || r=$?
confere "com marca: sai na hora (0)"            test "$r" = 0

echo ">> telas (offscreen, com o tema e as fontes instalados)"
r=0; como_ana sh -c 'cd /tmp && gros-boas-vindas --capturar /tmp/capturas' > "$T/tmp/capt.log" 2>&1 || r=$?
grep -v propagateSizeHints "$T/tmp/capt.log" | sed 's/^/      /'
n="$(find "$T/tmp/capturas" -name '*.png' 2>/dev/null | wc -l)"
confere "capturas: 22 telas (11 × 2 temas)"     test "$r" = 0 -a "$n" = 22
confere "capturas: a tela de riscos e a do Remote Control cabem inteiras" sh -c "! grep 'CORTADO em 0[45]' '$T/tmp/capt.log'"
grandes="$(find "$T/tmp/capturas" -name '*.png' -size +200k | wc -l)"
confere "capturas: todas < 200 KB"              test "$grandes" = 0
confere "capturas não gravaram preferência"     test ! -e "$T/home/ana/.config/gros/preferencias.conf"
if [ -n "$CAPTURAS" ] && [ "$n" -gt 0 ]; then
    mkdir -p "$CAPTURAS" && cp "$T"/tmp/capturas/*.png "$CAPTURAS/"
    echo "   capturas copiadas para $CAPTURAS"
fi

echo ">> remoção"
# root importando os módulos (como um teste ou um script faria) não pode impedir o purge
dentro python3 -c 'import sys; sys.path.insert(0, "/usr/lib/gros/boas-vindas"); import boasvindas.logica' || true
confere "purge do gros-boas-vindas"             dentro apt-get purge -y -qq gros-boas-vindas
sobra="$(cd "$T" && ls -d etc/xdg/autostart/gros-boas-vindas.desktop usr/lib/gros/boas-vindas \
         usr/share/polkit-1/actions/org.gros.boas-vindas.policy usr/bin/gros-boas-vindas 2>/dev/null || true)"
[ -z "$sobra" ] || echo "      sobrou: $(find "$T/usr/lib/gros/boas-vindas" 2>/dev/null | sed "s|$T||" | tr '\n' ' ') $sobra"
confere "purge limpa autostart, ajudante, polkit" test -z "$sobra"

echo
if [ "$falhas" -eq 0 ]; then echo "FUMAÇA BOAS-VINDAS: tudo certo"; else echo "FUMAÇA BOAS-VINDAS: $falhas falha(s)"; exit 1; fi
