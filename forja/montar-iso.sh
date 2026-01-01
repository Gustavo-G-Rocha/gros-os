#!/bin/bash
# Monta a ISO na forja, do commit que está na pasta: .deb, pacotes já compilados e iso/construir.sh.
# Quem chama é o lab/vbox/forja.sh (comando "iso"), dentro de um tmux, para a montagem não cair com a conexão.
#
#   forja/montar-iso.sh lite|full [--refazer ETAPA] [--ate ETAPA]
#
# Log completo em ~/gros-lab/logs/iso-<edição>.log; a última linha é "FIM <código>".
# /srv/gros-lab/artefatos guarda o que demora para compilar ou baixar: ros/*.deb (tools/ros-deb) e
# extras/*.deb. A ISO pega daqui (a Lite, só ros/), e o que houver em dist/ros e dist/extras é descartado: quem gera um
# novo guarda aqui (o compilar-externos.sh faz sozinho; depois do "make externos", python3 tools/externos.py guardar).
set -uo pipefail
EDICAO="${1:?uso: forja/montar-iso.sh lite|full [--refazer ETAPA] [--ate ETAPA]}"; shift
cd "$(dirname "$0")/.." || exit 1
mkdir -p ~/gros-lab/logs
LOG=~/gros-lab/logs/iso-$EDICAO.log
ARTEFATOS="${GROS_ARTEFATOS:-/srv/gros-lab/artefatos}"

montar() {
    echo ">> commit: $(git log --oneline -1)"
    make deb || return 1
    # drivers ROS compilados nas duas edições (decisão nº 26 de docs/DECISOES.md), programas de terceiros só na Full;
    # sempre os últimos guardados
    for par in ros extras; do
        [ "$par" = ros ] || [ "$EDICAO" = full ] || { rm -rf "dist/$par"; continue; }
        if ls "$ARTEFATOS/$par"/*.deb >/dev/null 2>&1; then
            rm -rf "dist/$par"; mkdir -p "dist/$par"
            cp -l "$ARTEFATOS/$par"/*.deb "dist/$par/" || cp "$ARTEFATOS/$par"/*.deb "dist/$par/" || return 1
        fi
    done
    # metade das CPUs no squashfs: o Gustavo usa o PC enquanto isto roda
    sudo GROS_SQUASH="${GROS_SQUASH:--comp zstd -Xcompression-level 15 -processors $(( ($(nproc) + 1) / 2 ))}" \
        nice -n 5 flock /srv/gros-lab/pesado.lock iso/construir.sh "$EDICAO" "$@"
}

montar "$@" > "$LOG" 2>&1
rc=$?
echo "FIM $rc" >> "$LOG"
exit $rc
