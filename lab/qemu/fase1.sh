#!/bin/bash
# O portão da Fase 1 inteiro numa máquina do GitHub (ADR 0039 e 0051): monta os pacotes, a mídia e o Kubuntu, converte e confere.
# Quem chama, do Windows, é a ponte:
#
#   python forja/ponte.py rodar HEAD 'bash lab/qemu/fase1.sh' --id fase1 --limite 330 --traz fase1.tar.gz --baixar D:/gros-lab/relatorios/fase1
#
# Só o relatório volta: a mídia e o disco da VM levam programa fechado e nunca saem desta máquina.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "só numa máquina do GitHub: apaga programas do sistema" >&2; exit 2; }
cd "$(dirname "$0")/../.."
export GROS_LAB=/srv/gros-lab GROS_LAB_VM=qemu TZ=America/Sao_Paulo
livre() { echo "== $(date +%T) $1: $(df -h --output=avail / | tail -1 | tr -d ' ') livres no disco"; }

livre começo
[ -e /dev/kvm ] || { echo "esta máquina não tem /dev/kvm" >&2; exit 1; }
sudo chmod 666 /dev/kvm
sudo rm -rf /usr/local/lib/android /usr/share/dotnet /usr/share/swift /usr/local/.ghcup      # a VM convertida passa de 35 GB
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends qemu-system-x86 qemu-utils ovmf xorriso >/dev/null
make deb > /tmp/deb.log 2>&1 || { tail -30 /tmp/deb.log; exit 1; }
sudo tools/completar-dist.sh
mkdir -p "$GROS_LAB/iso"
bash lab/fase1-midia.sh "$GROS_LAB/iso/gros-fase1-midia.iso"
sudo rm -rf "$GROS_LAB/chroots" build/cache build/ros-deb
livre "pacotes e mídia prontos"
rc=0
python3 lab/vbox/caso-fase1.py --vm kubuntu --criar --perfil a-normal --saida "$PWD/fase1" || rc=$?
livre "fim do caso"
tar -czf fase1.tar.gz fase1
exit "$rc"
