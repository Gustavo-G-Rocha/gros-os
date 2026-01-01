#!/bin/bash
# Deixa a VM da forja pronta para montar e testar o GROS. Roda DENTRO da forja e pode rodar de novo à vontade.
# Do Windows:  python lab/vbox/forja.py preparar
#
#   1. memória: troca em disco e /tmp fora da RAM (no 26.04 o /tmp é em memória, e um lintian enche 1 GB)
#   2. sem atualização automática nem serviço sem uso: disputam CPU, memória, rede e a trava do apt com a montagem
#   3. repositório do ROS 2, com a impressão digital da chave conferida
#   4. ferramentas de montagem, de teste e de simulação
#   5. pastas, travas e vagas do laboratório
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
passo() { printf '\n>> %s\n' "$*"; }
apt_() { sudo -E apt-get -o DPkg::Lock::Timeout=900 -y -q "$@"; }

passo "memória"
if ! grep -q '^/swapfile ' /proc/swaps; then
    [ -e /swapfile ] || sudo fallocate -l 4G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap -q /swapfile
    sudo swapon /swapfile
fi
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
echo 'vm.swappiness = 30' | sudo tee /etc/sysctl.d/90-forja.conf >/dev/null
sudo sysctl -q vm.swappiness=30
grep -q '^TMPDIR=' /etc/environment || echo 'TMPDIR=/var/tmp' | sudo tee -a /etc/environment >/dev/null
# 2 vagas de teste (abaixo) com 3 arquivos por vez em cada
grep -q '^GROS_TESTE_PARALELO=' /etc/environment || echo 'GROS_TESTE_PARALELO=3' | sudo tee -a /etc/environment >/dev/null

passo "sem atualização automática nem serviço sem uso"
sudo systemctl disable --now unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true
sudo systemctl mask --now packagekit.service fwupd.service fwupd-refresh.timer ModemManager.service \
    multipathd.service multipathd.socket networkd-dispatcher.service 2>/dev/null || true

passo "repositório do ROS 2"
if [ ! -e /etc/apt/sources.list.d/ros2.list ]; then
    chave="$(mktemp)"
    curl -fsSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key -o "$chave"
    digitais="$(gpg --show-keys --with-colons "$chave" | awk -F: '$1 == "pub" {p = 1} $1 == "fpr" && p {print $10; p = 0}')"
    [ "$digitais" = C1CF6E31E6BADE8868B172B4F42ED6FBAB17C654 ] \
        || { echo "chave do ROS com impressão digital inesperada: $digitais" >&2; exit 1; }
    sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/ros-archive-keyring.gpg "$chave"
    rm -f "$chave"
    echo "deb [arch=amd64 signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu resolute main" \
        | sudo tee /etc/apt/sources.list.d/ros2.list >/dev/null
fi
sudo sed -i 's/^Components: main restricted$/Components: main restricted universe multiverse/' \
    /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || true

passo "ferramentas"
apt_ update
# montagem e teste dos pacotes, da identidade visual e do repositório APT
apt_ install fakeroot debhelper dh-python lintian shellcheck python3-pytest python3-yaml python3-psutil \
    apt-utils reprepro librsvg2-bin imagemagick fonts-inter fonts-jetbrains-mono grub-common grub2-common \
    plymouth plymouth-themes xvfb xauth python3-pyqt6 python3-pyqt6.qtsvg python3-pyqt6.qtqml python3-pyqt6.qtquick \
    qt6-svg-plugins qt6-declarative-dev-tools qml6-module-qtquick-controls qml6-module-qtquick-layouts \
    qml6-module-qtcore qml6-module-qt-labs-folderlistmodel \
    flatpak inotify-tools btrfs-progs snapper rclone exfatprogs ntfs-3g
# ROS 2: compilar os nossos drivers e rodar simulação e bench
apt_ install ros-dev-tools python3-bloom python3-rosdep ccache mold ninja-build \
    ros-lyrical-desktop ros-lyrical-navigation2 ros-lyrical-nav2-bringup ros-lyrical-slam-toolbox ros-lyrical-ros-gz \
    ros-lyrical-nav2-minimal-tb3-sim ros-lyrical-nav2-loopback-sim ros-lyrical-turtlebot3-msgs ros-lyrical-plotjuggler
apt_ install --no-install-recommends ros-lyrical-mvsim
[ -e /etc/ros/rosdep/sources.list.d/20-default.list ] || sudo rosdep init
rosdep update 2>&1 | tail -1

passo "pastas, travas e vagas"
sudo install -d -o "$USER" -g "$USER" /srv/gros-lab /srv/gros-lab/chroots /srv/gros-lab/iso \
    /srv/gros-lab/artefatos/ros /srv/gros-lab/artefatos/extras
for t in pesado sim; do
    [ -e "/srv/gros-lab/$t.lock" ] || install -m 0666 /dev/null "/srv/gros-lab/$t.lock"
done
[ -e /srv/gros-lab/vagas ] || echo 2 > /srv/gros-lab/vagas
[ -e /srv/gros-lab/pesado.vagas ] || echo 2 > /srv/gros-lab/pesado.vagas
sudo install -m 0755 "$(dirname "$0")/flock" /usr/local/bin/flock      # dá mais de uma vaga ao pesado.lock
sudo install -m 0755 "$(dirname "$0")/sem-sync" /usr/local/bin/sem-sync   # as tarefas pesadas não esperam o disco
sudo install -m 0755 "$(dirname "$0")/make" /usr/local/bin/make   # "make teste" não se repete na mesma árvore
sudo install -m 0755 "$(dirname "$0")/pelo-github" /usr/local/bin/pelo-github   # suíte e fumaças no GitHub, pela ponte
# disco da VM: sem data de leitura em cada arquivo, sem descarte a cada arquivo apagado (há o fstrim semanal) e sem
# barreira, que o VirtualBox já ignora; o agendador de E/S é o do Windows
sudo sed -i -E 's/^(\S+\s+\/\s+ext4\s+)\S+/\1noatime,nodiscard,nobarrier,commit=60,errors=remount-ro/' /etc/fstab
sudo mount -o remount /
echo 'ACTION=="add|change", KERNEL=="sd[a-z]", ATTR{queue/scheduler}="none", ATTR{queue/read_ahead_kb}="512"' |
    sudo tee /etc/udev/rules.d/60-gros-forja-disco.rules >/dev/null
sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=block --action=change
# os agentes entram por SSH a cada poucos segundos, e cada login rodava os scripts de /etc/update-motd.d
# (0,7 s de CPU) e ligava e desligava o systemd do usuário
sudo sed -i 's/^session.*pam_motd\.so/#&/' /etc/pam.d/sshd
sudo loginctl enable-linger "$USER"

# Os testes em chroot fazem "mount --bind /dev" e montam um devpts lá dentro. Com /dev compartilhado (o padrão do
# systemd) essa montagem vaza para a forja inteira e ninguém mais abre terminal: tmux e openpty falham até reiniciar.
sudo tee /etc/systemd/system/gros-dev-privado.service >/dev/null <<'UNIDADE'
[Unit]
Description=/dev privado: montagem feita num chroot de teste não vaza para a forja

[Service]
Type=oneshot
ExecStart=/usr/bin/mount --make-rprivate /dev

[Install]
WantedBy=multi-user.target
UNIDADE
sudo systemctl enable --now gros-dev-privado.service
mkdir -p ~/gros-lab/logs
echo; echo "FORJA PRONTA: $(nproc) CPUs, $(free -h | awk '/^Mem/{print $2}') de RAM, $(df -h / | awk 'END{print $4}') livres"
