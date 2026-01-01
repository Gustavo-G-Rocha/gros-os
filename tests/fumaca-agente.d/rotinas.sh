# shellcheck shell=bash disable=SC2016,SC2154 # carregado pelo fumaca-agente.sh; as aspas simples são do sh de dentro
# Rotinas (ADR 0012, §5) instaladas: peças no lugar, units válidas, ligação com o diagnóstico e o plano B rodando.
for x in revisao-da-distro fumaca.d/20-unidades fumaca.d/30-gros-doctor fumaca.d/50-sessao-grafica; do
    confere "rotina $x executável" dentro test -x "/usr/lib/gros/rotinas/$x"
done
confere "conta do gasto fora das travas"       dentro sh -c 'test -f /usr/lib/gros/rotinas/gasto.py && ! test -e /usr/lib/gros/agent/gasto.py'
confere "fumaça como o dono instalada"         dentro test -f /usr/lib/gros/rotinas/_como-dono.sh
confere "revisao-da-distro ligada"             dentro test -L /usr/lib/systemd/system/timers.target.wants/gros-agent-revisao-da-distro.timer
confere "systemd-analyze verify (todas as units de sistema do gros-agent)" dentro sh -c \
    'cd /usr/lib/systemd/system && systemd-analyze verify --man=no $(dpkg -L gros-agent | grep -E "^/usr/lib/systemd/system/[^/]+\.(service|timer|socket|path)$")'
confere "systemd-analyze verify (todas as units de usuário do gros-agent)" dentro sh -c \
    'cd /usr/lib/systemd/user && XDG_RUNTIME_DIR=/tmp/xdg systemd-analyze --user verify --man=no $(dpkg -L gros-agent | grep -E "^/usr/lib/systemd/user/[^/]+\.(service|timer|socket|path)$")'
confere "calendário dos timers instalados"     dentro sh -c \
    'grep -hr "^OnCalendar=" /usr/lib/systemd/system/gros-agent-*.timer /usr/lib/systemd/user/gros-agent-*.timer | cut -d= -f2- | while read -r c; do systemd-analyze calendar "$c" >/dev/null || exit 1; done'
confere "quem não dispara o diagnóstico"       dentro sh -c \
    'for u in system/gros-agent-diagnostico@ system/gros-registro@ user/gros-agent-diagnostico@ user/gros-remote user/gros-tarefa-; do test "$(readlink /usr/lib/systemd/$u.service.d/50-gros-diagnostico.conf)" = /dev/null || exit 1; done'
confere "drop-in do diagnóstico no usuário"    dentro grep -qx 'OnFailure=gros-agent-diagnostico@%n.service' /usr/lib/systemd/user/gros-.service.d/50-gros-diagnostico.conf
confere "revisao-da-distro roda como root"     dentro sh -c 'GROS_JOURNAL=- /usr/lib/gros/rotinas/revisao-da-distro --agora >/dev/null && test -e /var/lib/gros/rotinas/revisao-da-distro/ultimo.txt'
confere "gros agent status mostra o gasto da IA" como_teste sh -c 'gros agent status | grep -qi "gasto das rotinas com IA"'
