#!/bin/bash
# Partes do ADR 0031 no gros-ros-lite: mixins do colcon, modelo de workspace, lista do rosdep e limpeza dos logs.
# Uso: 60-colcon.sh <dir-do-pacote> <raiz-do-repo>
set -euo pipefail
d="$1"
raiz="$2"
for m in "$raiz"/ros/colcon/*/*.mixin; do
    nome="$(basename "$m" .mixin)"
    install -D -m 0644 "$m" "$d/usr/share/gros/ros/colcon/$nome/$nome.mixin"
done
for f in "$raiz"/ros/modelos/workspace/*; do
    install -D -m 0644 "$f" "$d/usr/share/gros/ros/modelos/workspace/$(basename "$f")"
done

# o mesmo arquivo que o `sudo rosdep init` criaria, com o conteúdo que a receita dos drivers usa
lista="$d/etc/ros/rosdep/sources.list.d/20-default.list"
install -d "$(dirname "$lista")"
python3 -B -X utf8 - "$raiz/tools/ros-deb" > "$lista" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from construir import ROSDEP_PADRAO
print("# Fontes do rosdep, as mesmas do `rosdep init`. O índice de cada usuário vem do `rosdep update`.")
print(ROSDEP_PADRAO, end="")
PY

install -D -m 0755 "$raiz/ros/logs/podar-logs" "$d/usr/lib/gros/ros/podar-logs"
install -D -m 0644 "$raiz/ros/logs/tmpfiles.conf" "$d/usr/share/user-tmpfiles.d/gros-ros.conf"
install -D -m 0644 "$raiz/ros/logs/teto.conf" "$d/usr/lib/systemd/user/systemd-tmpfiles-clean.service.d/10-gros-ros.conf"
# no 26.04 o timer de usuário existe, mas vem desligado
install -d "$d/usr/lib/systemd/user/timers.target.wants"
ln -s ../systemd-tmpfiles-clean.timer "$d/usr/lib/systemd/user/timers.target.wants/systemd-tmpfiles-clean.timer"
