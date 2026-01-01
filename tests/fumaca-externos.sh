#!/bin/bash
# Fumaça dos programas externos (ADR 0016): instala dist/extras/*.deb num Ubuntu 26.04 limpo (chroot),
# com o apt resolvendo as dependências do archive, e roda os testes de cada receita (externos/*/receita.ini):
# versão, bibliotecas (ldd), .desktop, teste funcional, "roda sem AVX2" e, para programa gráfico,
# abrir numa tela virtual (Xvfb) com captura de tela. Depois remove tudo e confere que não sobra nada.
#
# Uso (root): tests/fumaca-externos.sh [dir-do-chroot-base]
#   GROS_FUMACA_TRAB   onde criar a cópia descartável (padrão /srv/gros-lab)
#   GROS_CAPTURAS      pasta (fora do chroot) para guardar as capturas de tela (padrão build/capturas-externos)
#   GROS_EXTERNOS_SO   só estes pacotes (ex.: "projectlibre"): instala e testa só eles, o resto é igual
# Testa exatamente os pacotes que instalou (os de dist/extras): receita pendente sem .deb não entra.
# Pega sozinha a trava /srv/gros-lab/pesado.lock (a mesma da ISO; tools/trava-pesado.sh): copia um chroot e
# instala ~2 GB. Se quem chamou já a segura (sudo flock /srv/gros-lab/pesado.lock make ...), não pega de novo.
# Não testa sessão Plasma, AppArmor carregado nem sandbox do Electron: isso é VM (plano 9.5.3).
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
TRAB="${GROS_FUMACA_TRAB:-/srv/gros-lab}"
CAPTURAS="${GROS_CAPTURAS:-$RAIZ/build/capturas-externos}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
ls "$RAIZ"/dist/extras/*.deb >/dev/null 2>&1 || { echo "rode 'make externos' antes" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "chroot base não encontrado em $BASE (rode 'sudo make fumaca' uma vez)" >&2; exit 1; }
# shellcheck source=tools/trava-pesado.sh
. "$RAIZ/tools/trava-pesado.sh"
pegar_trava_pesado

mkdir -p "$TRAB"
T="$(mktemp -d "$TRAB/fumaca-externos.XXXXXX")"
limpar() {
    # nenhum processo do teste (Electron, Java, Xvfb) pode sobrar rodando dentro do chroot
    for p in /proc/[0-9]*; do [ "$(readlink "$p/root" 2>/dev/null)" = "$T" ] && kill -9 "${p#/proc/}" 2>/dev/null; done
    for m in dev/pts proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf --one-file-system "$T"
}
trap limpar EXIT
echo ">> copiando a base para $T"
cp -a --reflink=auto "$BASE/." "$T/"
mount -t proc proc "$T/proc"; mount -t sysfs sys "$T/sys"; mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"
mount -t devpts -o newinstance,ptmxmode=0666 devpts "$T/dev/pts" 2>/dev/null || true
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"

dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 HOME=/root "$@"; }

# só o necessário para os testes, dentro do chroot (tools/externos.py e as receitas)
mkdir -p "$T/tmp/gros/tools" "$T/tmp/gros/extras" "$T/tmp/gros/capturas"
cp "$RAIZ/tools/externos.py" "$T/tmp/gros/tools/"
cp -r "$RAIZ/externos" "$T/tmp/gros/"
for d in "$RAIZ"/dist/extras/*.deb; do
    p="$(dpkg-deb -f "$d" Package)"
    if [ -z "${GROS_EXTERNOS_SO:-}" ] || [[ " $GROS_EXTERNOS_SO " == *" $p "* ]]; then cp "$d" "$T/tmp/gros/extras/"; fi
done
ls "$T"/tmp/gros/extras/*.deb >/dev/null 2>&1 || { echo "nenhum .deb em dist/extras para: $GROS_EXTERNOS_SO" >&2; exit 1; }
cp "$RAIZ/distro.conf" "$T/tmp/gros/"

# shellcheck disable=SC2016
echo ">> base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME')"
dentro apt-get update -qq
debs=$(find "$T/tmp/gros/extras" -name '*.deb' -printf '/tmp/gros/extras/%f ')
pacotes=$(for d in "$T"/tmp/gros/extras/*.deb; do dpkg-deb -f "$d" Package; done | tr '\n' ' ')
echo ">> instalando (só Depends, sem Recommends): $pacotes"
inicio=$(date +%s)
# shellcheck disable=SC2086
if ! dentro apt-get install -y -q --no-install-recommends $debs > "$T/tmp/apt.log" 2>&1; then
    tail -40 "$T/tmp/apt.log"; echo "FUMAÇA-EXTERNOS: FALHA na instalação"; exit 1
fi
echo "   ok em $(( $(date +%s) - inicio )) s; $(grep -c '^Setting up' "$T/tmp/apt.log") pacotes configurados"
# shellcheck disable=SC2086
ferramentas=$(dentro python3 /tmp/gros/tools/externos.py precisa $pacotes)
echo ">> ferramentas de teste: $ferramentas"
# shellcheck disable=SC2086
dentro apt-get install -y -q --no-install-recommends $ferramentas > "$T/tmp/apt-teste.log" 2>&1 \
    || { tail -20 "$T/tmp/apt-teste.log"; echo "FUMAÇA-EXTERNOS: FALHA nas ferramentas de teste"; exit 1; }

echo ">> testes das receitas (só dos pacotes instalados)"
r=0
# shellcheck disable=SC2086
dentro env GROS_EXTERNOS=/tmp/gros/externos python3 /tmp/gros/tools/externos.py testar-instalados \
    --capturas /tmp/gros/capturas $pacotes || r=$?
mkdir -p "$CAPTURAS"
cp "$T"/tmp/gros/capturas/*.png "$CAPTURAS/" 2>/dev/null && echo ">> capturas de tela em $CAPTURAS" || true

echo ">> remoção"
falhas=0
# shellcheck disable=SC2086
dentro sh -c "for p in $pacotes; do dpkg -L \$p; done" | sort -u > "$T/tmp/arquivos.txt"
# arquivos que os scripts dos FORNECEDORES criam fora do dpkg (e que os próprios scripts têm de tirar)
printf '%s\n' /usr/local/bin/quarto /usr/bin/rstudio /usr/share/applications/projectlibre-ProjectLibre.desktop \
    >> "$T/tmp/arquivos.txt"
# Sobras CONHECIDAS: o script do fornecedor cria e o postrm dele NÃO tira (ADR 0016). Só aviso, mas conferido:
#   /usr/local/man/quarto.1  link para o manual do Quarto (no 26.04 /usr/local/man -> share/man, então fica em
#                            /usr/local/share/man/quarto.1); o postrm do Quarto só apaga /usr/local/bin/quarto
conhecidas="/usr/local/man/quarto.1"
for a in $conhecidas; do
    if [ -e "$T$a" ] || [ -L "$T$a" ]; then echo "  info  $a criado pelo fornecedor na instalação -> $(readlink "$T$a")"; fi
done
# shellcheck disable=SC2086
if dentro apt-get purge -y -q $pacotes > "$T/tmp/purge.log" 2>&1; then echo "  ok    purge de todos"; else
    tail -20 "$T/tmp/purge.log"; echo "  FALHA purge"; falhas=$((falhas + 1)); fi
for a in $conhecidas; do
    if [ -e "$T$a" ] || [ -L "$T$a" ]; then echo "  aviso sobra conhecida do fornecedor depois do purge: $a (ADR 0016)"
    else echo "  ok    $a não sobrou"; fi
done
sobra=$(while read -r a; do [ -n "$a" ] && { [ -f "$T$a" ] || [ -L "$T$a" ]; } && echo "$a"; done < "$T/tmp/arquivos.txt" || true)
if [ -z "$sobra" ]; then echo "  ok    nenhum arquivo dos pacotes sobrou ($(wc -l < "$T/tmp/arquivos.txt") caminhos conferidos)"; else
    echo "  FALHA sobraram arquivos:"; echo "$sobra" | head -20 | sed 's/^/        /'; falhas=$((falhas + 1)); fi
if [ -z "$(ls -A "$T/opt/gros-extras" 2>/dev/null)" ]; then echo "  ok    /opt/gros-extras vazio"; else
    echo "  FALHA sobrou em /opt/gros-extras: $(ls "$T/opt/gros-extras")"; falhas=$((falhas + 1)); fi

echo
if [ "$r" -eq 0 ] && [ "$falhas" -eq 0 ]; then echo "FUMAÇA-EXTERNOS: tudo certo"; else
    echo "FUMAÇA-EXTERNOS: falhou (testes: código $r; remoção: $falhas falha(s))"; exit 1; fi
