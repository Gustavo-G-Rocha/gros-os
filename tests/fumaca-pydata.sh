#!/bin/bash
# Prova do ambiente Python de dados e dos pacotes do R (ADR 0041) num Ubuntu 26.04 limpo (cópia descartável).
#
# Uso (root): tests/fumaca-pydata.sh [python] [r]        (padrão: os dois)
#   python  gancho da ISO, kernel do Jupyter usado por um usuário comum, montagem sem rede, atualização que dá certo e
#           que falha, remoção; o NumPy do sistema não muda. Precisa de dist/gros-core e dist/gros-pydata (make deb)
#   r       library(qcc) e library(metRology). Compila antes o dist/extras/r-cran-* que faltar (menos de um minuto)
# Numa CPU com AVX2, a conta de cada biblioteca roda de novo num processador emulado sem ele (qemu-user, IvyBridge).
#   GROS_CACHE: onde as rodas ficam entre uma vez e outra (padrão /srv/gros-lab/cache)
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${GROS_CHROOT_BASE:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
CACHE="${GROS_CACHE:-/srv/gros-lab/cache}"
PARTES="${*:-python r}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
"$RAIZ/tests/base-chroot.sh" "$BASE"

T="$(mktemp -d "$TRAB/fumaca-pydata.XXXXXX")"
limpar() {
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in var/cache/gros/pydata dev/pts proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d"; chmod +x "$T/usr/sbin/policy-rc.d"

SEM_REDE=""
AMB=(/usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8)
# shellcheck disable=SC2086
dentro() { $SEM_REDE chroot "$T" "${AMB[@]}" HOME=/root "$@"; }
pessoa() { chroot --userspec=1000:1000 "$T" "${AMB[@]}" HOME=/home/pessoa OPENBLAS_NUM_THREADS=2 "$@"; }
falhas=0
confere() {      # confere "descrição" comando...
    local d="$1"; shift
    if "$@" > "$T/tmp/saida" 2>&1; then echo "  ok    $d"; else
        echo "  FALHA $d"; tail -15 "$T/tmp/saida" | sed 's/^/        /'; falhas=$((falhas + 1)); fi
}
instalar() { dentro apt-get install -y -q --no-install-recommends "$@" > "$T/tmp/apt.log" 2>&1 || { tail -30 "$T/tmp/apt.log"; exit 1; }; }

dentro apt-get update -qq
dentro useradd -m -u 1000 pessoa
emular=()
if grep -qw avx2 /proc/cpuinfo; then
    instalar qemu-user
    emular=(qemu-x86_64 -cpu IvyBridge)
fi
echo ">> CPU: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2-), $([ ${#emular[@]} -gt 0 ] && echo "com AVX2 (sem AVX2: ${emular[*]})" || echo "sem AVX2")"

# ---------------------------------------------------------------- Python
AMBIENTE=/usr/lib/gros/pydata/ambiente
prova() { pessoa "$@" /opt/gros/pydata/bin/python /tmp/prova.py > "$T/tmp/prova" 2>&1 && grep '^PROVA ok' "$T/tmp/prova" || { cat "$T/tmp/prova"; return 1; }; }
gancho() (       # o gancho de verdade, como o iso/construir.sh o lê
    # shellcheck disable=SC2034
    R="$T" EDICAO=full SEM_FORNECEDOR=0 GROS_CACHE="$CACHE"
    log() { echo "$*"; }
    # shellcheck source=iso/ganchos/apps-40-pydata.sh
    . "$RAIZ/iso/ganchos/apps-40-pydata.sh"
)
numpy_do_sistema() { dentro /usr/bin/python3 -c 'import numpy; print(numpy.__version__, numpy.__file__)'; }
com_trava() {    # com_trava <expressão do sed>: instala um gros-pydata igual, com a trava mudada
    rm -rf "$T/tmp/novo"
    dpkg-deb -R "$RAIZ"/dist/gros-pydata_*_all.deb "$T/tmp/novo"
    sed -i "$1" "$T/tmp/novo/usr/share/gros/pydata/trava.txt"
    dpkg-deb --root-owner-group -Znone -b "$T/tmp/novo" "$T/tmp/novo.deb" >/dev/null
    dentro dpkg -i /tmp/novo.deb
}
sem_kernel() { ! dentro jupyter kernelspec list 2>&1 | grep gros-dados; }
um_so() { [ "$(find "$T/opt/gros" -mindepth 1 -maxdepth 1 | wc -l)" = 2 ] || { ls -la "$T/opt/gros"; return 1; }; }     # o atalho e a pasta dele

parte_python() {
    instalar python3-numpy python3-tk jupyter-client
    local antes; antes="$(numpy_do_sistema)"
    cp "$RAIZ"/dist/gros-core_*_all.deb "$T/tmp/core.deb"; cp "$RAIZ"/dist/gros-pydata_*_all.deb "$T/tmp/pydata.deb"
    instalar /tmp/core.deb /tmp/pydata.deb
    cp "$RAIZ/tests/dados/pydata_prova.py" "$T/tmp/prova.py"
    confere "instalar o pacote avisa como montar e não mostra kernel que não abre" sem_kernel
    grep -q 'gros dev pydata preparar' "$T/tmp/apt.log" || { echo "  FALHA sem aviso no apt"; falhas=$((falhas + 1)); }
    confere "status diz que falta montar" sh -c "! chroot '$T' gros dev pydata status"

    echo ">> gancho da ISO"
    confere "monta o ambiente (com rede, se faltar roda no cache)" gancho
    confere "não deixa cache na ISO" [ ! -e "$T/var/cache/gros/pydata" ]
    dentro gros dev pydata status || falhas=$((falhas + 1))
    dentro du -sh /opt/gros/pydata/ | sed 's/^/   tamanho: /'
    dentro sh -c 'cd /opt/gros/pydata/lib/python3*/site-packages && du -sm -- * | sort -rn | head -12 | xargs -n2 printf "%s %s MB; "'; echo

    echo ">> uso, como usuário comum"
    pessoa jupyter kernelspec list
    confere "jupyter kernelspec list mostra o kernel" sh -c "chroot '$T' jupyter kernelspec list 2>&1 | grep 'gros-dados .*/usr/share/jupyter/kernels/gros-dados'"
    confere "o kernel roda a prova pelo Jupyter" sh -c "chroot --userspec=1000:1000 '$T' /usr/bin/env -i HOME=/home/pessoa PATH=/usr/bin:/bin LC_ALL=C.UTF-8 jupyter run --kernel=gros-dados /tmp/prova.py | tee /dev/stderr | grep 'PROVA ok em /opt/gros/pydata'"
    prova || falhas=$((falhas + 1))
    if [ ${#emular[@]} -gt 0 ]; then
        prova "${emular[@]}" || falhas=$((falhas + 1))
        confere "a emulação é mesmo sem AVX2" grep 'AVX2 nao' "$T/tmp/prova"
    else
        confere "a CPU é mesmo sem AVX2" grep 'AVX2 nao' "$T/tmp/prova"
    fi
    confere "todas carregam sem AVX2, com as do kernel" pessoa MPLCONFIGDIR=/tmp/mpl "${emular[@]}" /opt/gros/pydata/bin/python -I /usr/share/gros/pydata/conferir.py
    confere "janela do Matplotlib (Tk) disponível" pessoa /opt/gros/pydata/bin/python -c 'import tkinter, matplotlib.backends.backend_tkagg'
    confere "usuário comum não escreve no ambiente" sh -c "! chroot --userspec=1000:1000 '$T' touch /opt/gros/pydata/x"

    echo ">> biblioteca apagada de dentro do ambiente"
    rm -rf "$T"/opt/gros/pydata/lib/python3*/site-packages/numpy
    confere "status acusa" sh -c "chroot '$T' gros dev pydata status | grep danificado"
    confere "preparar monta outro (pelo gancho, com as rodas do cache)" gancho
    confere "... e tira o danificado" um_so
    prova || falhas=$((falhas + 1))
    dentro bash -c 'time gros dev pydata status' 2>&1 | sed 's/^/   /'

    echo ">> sem rede, só com o cache da montagem"
    dentro "$AMBIENTE" apagar
    confere "apagar não deixa nada" [ ! -e "$T/opt/gros" ]
    SEM_REDE="unshare -n"
    confere "o gancho monta de novo sem rede" gancho
    prova || falhas=$((falhas + 1))

    echo ">> atualização do pacote"
    local velho; velho="$(readlink "$T/opt/gros/pydata")"
    confere "trava nova, sem rede nem cache: o apt segue" com_trava '1i # outra trava'
    confere "... e o ambiente de antes continua valendo" [ "$(readlink "$T/opt/gros/pydata")" = "$velho" ]
    confere "... sem resto da tentativa" um_so
    mkdir -p "$T/var/cache/gros/pydata"; mount --bind "$CACHE/pydata" "$T/var/cache/gros/pydata"
    confere "trava com biblioteca faltando: o apt segue" com_trava '/^seaborn==/d'
    confere "... e o ambiente de antes continua valendo" [ "$(readlink "$T/opt/gros/pydata")" = "$velho" ]
    confere "trava nova com as rodas à mão: refaz" com_trava '1i # outra trava'
    confere "... troca o ambiente" [ "$(readlink "$T/opt/gros/pydata")" != "$velho" ]
    confere "... e tira o antigo" um_so
    prova || falhas=$((falhas + 1))
    umount "$T/var/cache/gros/pydata"; rmdir "$T/var/cache/gros/pydata"
    SEM_REDE=""

    echo ">> o resto do sistema"
    local depois; depois="$(numpy_do_sistema)"
    echo "   NumPy do sistema: antes $antes; depois $depois"
    confere "o NumPy do sistema é o mesmo" [ "$antes" = "$depois" ]
    confere "nenhum arquivo dos pacotes Python do sistema mudou" dentro dpkg -V python3-numpy python3.14-minimal libpython3.14-stdlib
    confere "remover o pacote" dentro apt-get remove -y -q gros-pydata
    confere "... apaga o ambiente" [ ! -e "$T/opt/gros" ]
    confere "... e o kernel some do Jupyter" sem_kernel
}

# ---------------------------------------------------------------- R
parte_r() {
    local p faltam=()        # o dist/extras não vai no git: numa máquina nova eles são compilados agora, num chroot limpo
    for p in r-cran-qcc r-cran-metrology; do compgen -G "$RAIZ/dist/extras/${p}_*.deb" >/dev/null || faltam+=("$p"); done
    [ ${#faltam[@]} = 0 ] || GROS_BASE_CHROOT="$BASE" GROS_COMPILA_TRAB="$TRAB" "$RAIZ/tools/compilar-externos.sh" "${faltam[@]}"
    cp "$RAIZ"/dist/extras/r-cran-{qcc,metrology}_*.deb "$T/tmp/"
    instalar binutils desktop-file-utils "$(cd "$T" && ls tmp/r-cran-qcc_*.deb | sed 's|^|/|')" "$(cd "$T" && ls tmp/r-cran-metrology_*.deb | sed 's|^|/|')"
    mkdir -p "$T/tmp/gros/tools"
    cp "$RAIZ/tools/externos.py" "$T/tmp/gros/tools/"; cp -r "$RAIZ/externos" "$RAIZ/distro.conf" "$T/tmp/gros/"
    dentro python3 /tmp/gros/tools/externos.py testar-instalados r-cran-qcc r-cran-metrology || falhas=$((falhas + 1))
    # o Rscript só chama o R: emulado, tem de ser o programa de verdade
    # shellcheck disable=SC2016
    confere "qcc e metRology carregam sem AVX2" pessoa R_HOME=/usr/lib/R LD_LIBRARY_PATH=/usr/lib/R/lib "${emular[@]}" \
        /usr/lib/R/bin/exec/R --no-echo --no-restore -e 'library(qcc); library(metRology); r <- uncert(expression(a + 2 * b), x = list(a = 1, b = 3), u = list(a = 0.1, b = 0.05)); stopifnot(abs(r$u.y - sqrt(0.02)) < 1e-6)'
    dentro du -sh /usr/lib/R/site-library/qcc /usr/lib/R/site-library/metRology
}

for p in $PARTES; do echo; echo "=== $p"; "parte_$p"; done
echo
[ "$falhas" = 0 ] || { echo "FUMAÇA-PYDATA: $falhas falha(s)"; exit 1; }
echo "FUMAÇA-PYDATA: tudo certo"
