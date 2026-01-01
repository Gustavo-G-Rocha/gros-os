# KRunner `claude:` e terminal do Meta+C (ADR 0043). O Plasma de verdade fica no tests/widgets-chroot.sh.
confere "runner e terminal instalados"         dentro sh -c 'test -x /usr/lib/gros/agent/krunner-claude && test -x /usr/lib/gros/agent/terminal.py'
confere "runner registrado no KRunner e no D-Bus" dentro sh -c 'test -f /usr/share/krunner/dbusplugins/gros-claude.desktop && test -x "$(sed -n s/^Exec=//p /usr/share/dbus-1/services/org.gros.krunner.claude.service)"'
confere "Exec do Meta+C existe"                dentro sh -c 'test -x "$(sed -n s/^Exec=//p /usr/share/applications/org.gros.operador.desktop)"'
confere "Meta+C sem o Claude explica"          como_teste sh -c '/usr/lib/gros/agent/terminal.py --sessao < /dev/null | grep -q "gros install claude"'
