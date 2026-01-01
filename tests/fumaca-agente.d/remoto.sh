# shellcheck shell=bash
# gros agent remote instalado (ADR 0029); carregado por tests/fumaca-agente.sh
confere "unidade do Remote Control válida"     dentro sh -c 'XDG_RUNTIME_DIR=/tmp/xdg systemd-analyze --user verify --man=no /usr/lib/systemd/user/gros-remote.service'
confere "instalar não liga, nem com preset"    dentro sh -c 'systemctl --global preset gros-remote.service; ! find /etc/systemd/user /usr/lib/systemd/user -name gros-remote.service -type l | grep .'
confere "sem o Claude Code não sobe, e GROS_CLAUDE do ambiente não vale" como_teste GROS_CLAUDE=/bin/true sh -c '
    ! python3 -I /usr/lib/gros/agent/remoto.py pode-subir 2>/tmp/teste-remoto && grep -q "gros install claude" /tmp/teste-remoto'
confere "remote on sem terminal recusa"        como_teste sh -c '! gros agent remote on </dev/null 2>/tmp/teste-remoto && grep -q "terminal de verdade" /tmp/teste-remoto'
