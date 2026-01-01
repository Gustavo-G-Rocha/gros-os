#!/bin/bash
# Ensaia a CI do GitHub na forja, antes do push (ADR 0048): executa os passos dos workflows, como estão escritos, num
# runner de mentira. Cada job ganha um Ubuntu limpo (chroot) do tamanho do que o runner garante: git, sudo,
# ca-certificates e um usuário "runner" com sudo sem senha. O que mais um job precisar tem de vir dos passos dele.
#
#   sudo flock /srv/gros-lab/pesado.lock tools/ci-ensaio.sh                          # o ci.yml inteiro
#   sudo flock /srv/gros-lab/pesado.lock tools/ci-ensaio.sh testes pacotes           # só estes jobs, nesta ordem
#   sudo flock /srv/gros-lab/sim.lock tools/ci-ensaio.sh --workflow noturno          # outro workflow
#
#   GROS_ENSAIO=DIR           pasta de trabalho (padrão /srv/gros-lab/ensaio-ci). O runner de cada job é apagado no fim;
#                             ficam ali, para o próximo ensaio, os .deb baixados, o cache, os artefatos e os logs
#   GROS_TESTE_PARALELO=N     repassado ao make teste
#
# Ensaia o último COMMIT, numa cópia rasa, como o checkout faz. O que ele não prova: systemd ligado, limites de disco
# e memória do runner, permissões do GitHub, os gatilhos e os filtros por pasta (tests/test_ci.py cobre estes).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "precisa de root: sudo $0" >&2; exit 1; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
D="${GROS_ENSAIO:-/srv/gros-lab/ensaio-ci}"
WF=ci
if [ "${1:-}" = --workflow ]; then WF="$2"; shift 2; fi
ARQ="$RAIZ/.github/workflows/$WF.yml"
[ -f "$ARQ" ] || { echo "não existe: $ARQ" >&2; exit 1; }

# tudo que for montado some quando o script termina, mesmo que ele caia
[ "${GROS_ENSAIO_NS:-}" = 1 ] || exec env GROS_ENSAIO_NS=1 unshare --mount --propagation private "$0" --workflow "$WF" "$@"

mkdir -p "$D/troca" "$D/debs/partial" "$D/logs"
exec 8>"$D/trava"; /usr/bin/flock -n 8 || { echo "já há um ensaio em $D" >&2; exit 1; }
if [ -n "$(git -C "$RAIZ" status --porcelain --untracked-files=no)" ]; then echo "AVISO: há mudança sem commit, que fica fora do ensaio"; fi
python3 "$RAIZ/tools/ci-passos.py" json "$ARQ" > "$D/troca/workflow.json"
cp "$RAIZ/tools/ci-passos.py" "$D/troca/"
mapfile -t TODOS < <(python3 "$D/troca/ci-passos.py" jobs "$D/troca/workflow.json")
JOBS=("$@"); [ $# -gt 0 ] || JOBS=("${TODOS[@]%% *}")
SISTEMAS="$(printf '%s\n' "${TODOS[@]#* }" | sort -u)"
[ "$SISTEMAS" = ubuntu-26.04 ] || { echo "o ensaio só tem runner Ubuntu 26.04, e o $WF.yml pede: $SISTEMAS" >&2; exit 1; }

MODELO="$D/modelo-26.04"
if [ ! -e "$MODELO/.pronto" ]; then
    echo ">> criando o runner de mentira (Ubuntu 26.04)"
    rm -rf --one-file-system "$MODELO"
    "$RAIZ/tests/base-chroot.sh" "$MODELO"
    # como a imagem do GitHub: atualizada, e sem nada além do que o checkout usa
    cat > "$MODELO/etc/apt/sources.list" <<'FIM'
deb http://archive.ubuntu.com/ubuntu resolute main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu resolute-updates main restricted universe multiverse
deb http://security.ubuntu.com/ubuntu resolute-security main restricted universe multiverse
FIM
    cp -L /etc/resolv.conf "$MODELO/etc/resolv.conf"
    printf '#!/bin/sh\nexit 101\n' > "$MODELO/usr/sbin/policy-rc.d"; chmod +x "$MODELO/usr/sbin/policy-rc.d"
    chroot "$MODELO" sh -ec 'export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get dist-upgrade -y -qq
        apt-get install -y -qq --no-install-recommends git sudo ca-certificates; apt-get clean
        useradd -m -u 1001 -s /bin/bash runner; echo "runner ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/runner
        chmod 0440 /etc/sudoers.d/runner' > "$D/logs/modelo.log" 2>&1 || { tail -n 30 "$D/logs/modelo.log"; exit 1; }
    touch "$MODELO/.pronto"
fi

T="$D/runner"
limpar() {
    local m
    for m in var/cache/apt/archives ensaio dev sys proc; do
        if mountpoint -q "$T/$m"; then umount -l -R "$T/$m"; fi
    done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
chown -R 1001:1001 "$D/troca"
echo '{}' > "$D/troca/resultados.json"
# uma cópia só para o ensaio inteiro: commit novo no meio dele não mistura versões entre os jobs
rm -rf "$D/copia"
git -c safe.directory='*' clone -q --depth 1 "file://$RAIZ" "$D/copia"
chown -R 1001:1001 "$D/copia"
COMMIT="$(git -c safe.directory='*' -C "$D/copia" log -1 --format=%h)"
echo ">> ensaio do $WF.yml em $COMMIT: ${JOBS[*]}"
RESUMO=(); ruins=0
for j in "${JOBS[@]}"; do
    limpar
    cp -a --reflink=auto "$MODELO" "$T"
    antes="$(du -sxm "$T" | cut -f1)"
    W=/home/runner/work/gros-os/gros-os
    install -d -o 1001 -g 1001 "$T/home/runner/work" "$T/home/runner/work/gros-os" "$T/ensaio"
    cp -a "$D/copia" "$T$W"
    mount -t sysfs sys "$T/sys"; mount --rbind /dev "$T/dev"; mount --make-rprivate "$T/dev"
    mount --bind "$D/troca" "$T/ensaio"; mount --bind "$D/debs" "$T/var/cache/apt/archives"
    t0=$SECONDS
    # processos próprios: o que um passo deixar rodando morre com o job
    if unshare --pid --fork --kill-child --mount-proc="$T/proc" chroot "$T" /usr/bin/env -i \
        /usr/sbin/runuser -u runner -- /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/home/runner USER=runner LOGNAME=runner LANG=C.UTF-8 ${GROS_TESTE_PARALELO:+GROS_TESTE_PARALELO="$GROS_TESTE_PARALELO"} \
        bash -c "cd $W && exec python3 /ensaio/ci-passos.py executar /ensaio/workflow.json $j --pasta /ensaio" \
        < /dev/null 2>&1 | tee "$D/logs/$WF-$j.log"
    then r=success; else r=failure; ruins=$((ruins + 1)); fi
    tempo=$((SECONDS - t0))
    # o que o job deixou no disco (o que os scripts apagam antes de sair não aparece aqui)
    disco=$(($(du -sxm "$T" | cut -f1) - antes))
    python3 - "$D/troca/resultados.json" "$j" "$r" <<'PY'
import json, sys
arq, job, r = sys.argv[1:]
d = json.load(open(arq)); d[job] = {"result": r, "outputs": {}}
json.dump(d, open(arq, "w"))
PY
    RESUMO+=("$(printf '%-9s %-8s %4d min %02d s  %6d MB' "$j" "$r" $((tempo / 60)) $((tempo % 60)) "$disco")")
    echo ">> $j: $r em $tempo s"
done
echo; echo "job       resultado    tempo      disco"
printf '%s\n' "${RESUMO[@]}"
if [ "$ruins" = 0 ]; then echo "ENSAIO: tudo certo ($WF.yml em $COMMIT)"; else echo "ENSAIO: $ruins job(s) com falha; logs em $D/logs"; exit 1; fi
