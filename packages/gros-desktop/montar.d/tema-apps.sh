#!/bin/bash
# Liga para todo usuário a troca de tema dos aplicativos (desligar: systemctl --user mask gros-tema-apps.path).
set -euo pipefail
u="$1/usr/lib/systemd/user"
for par in default.target:gros-tema-apps.path graphical-session.target:gros-tema-apps.service; do
    install -d "$u/${par%%:*}.wants"
    ln -sf "../${par#*:}" "$u/${par%%:*}.wants/${par#*:}"
done
