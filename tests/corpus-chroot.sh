#!/bin/bash
# Corpus de arquivos num Ubuntu 26.04 limpo (chroot) — plano mestre 8.3 e 11.
#
#   1. (--fixos) refaz mime/fixos/ com os codificadores do 26.04 (ffmpeg, libheif, libjxl, qemu-img, h5py...);
#      --fixos-faltando faz só os que ainda não existem
#   2. gera o corpus e confere que CADA arquivo é válido, abrindo com uma ferramenta de verdade
#   3. instala gros-core + gros-mime, o mimeapps.list do gros-desktop e os XMLs de tipo e .desktop dos
#      aplicativos da Full (tirados dos .deb, sem instalar os aplicativos) e roda o modo sistema do checar-mime
#      duas vezes: como numa sessão do Plasma (kmimetypefinder), que é a que reprova, e fora dela (só informativo)
#
# Uso (root): tests/corpus-chroot.sh [--fixos|--fixos-faltando] [dir-do-chroot-base]
#   GROS_CHROOT_PRONTO=DIR  usa (e mantém) um chroot já preparado em vez de copiar a base
#   GROS_CACHE_DEBS=DIR     onde guardar os .deb dos aplicativos (só os XMLs e .desktop são usados)
# Relatórios em build/corpus/. Não escreve em disco real; só no diretório do chroot.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
FIXOS=0
QUAIS=""
case "${1:-}" in --fixos) FIXOS=1; shift ;; --fixos-faltando) FIXOS=1; QUAIS=--faltando; shift ;; esac
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
tem_debs() { ls "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-mime_*.deb "$RAIZ"/dist/gros-desktop_*.deb >/dev/null; }
# com --fixos os .deb são refeitos depois (o gros-mime leva os fixos novos); sem, precisam existir
[ "$FIXOS" = 1 ] || tem_debs || { echo "rode 'make deb' antes" >&2; exit 1; }

# ferramentas: validadores + codificadores dos fixos + o que o modo sistema usa
FERRAMENTAS="ffmpeg flac opus-tools mkvtoolnix imagemagick ghostscript libheif-examples libheif-plugin-x265 libheif-plugin-aomenc
 libjxl-tools libmagickcore-7.q16-10-extra librsvg2-bin libraw-bin webp python3-pil qemu-utils python3-h5py python3-scipy hdf5-tools netcdf-bin 7zip unar cabextract
 djvulibre-bin poppler-utils qpdf fontconfig python3-fonttools gdal-bin gnupg openssl xorriso mtools dosfstools
 default-jre-headless sqlite3 libxml2-utils lz4 zstd bzip2 xz-utils unzip binutils file python3-yaml python3-nbformat
 assimp-utils iverilog ghdl sigrok-cli ngspice gerbv gtkwave libgxps-utils libreoffice-nogui kicad
 ghdl-tools rpm wixl msitools r-base-core r-cran-haven pspp python3-pyarrow libemail-outlook-message-perl libemail-address-perl
 libchm-bin pst-utils aapt
 shared-mime-info xdg-utils libfile-mimeinfo-perl kde-cli-tools desktop-file-utils"
# só para fazer os fixos (--fixos): programas grandes, que a conferência não usa
FERRAMENTAS_FIXOS="calibre blender fp-utils aapt android-framework-res python3-laspy python3-venv ca-certificates"
# pacotes da Full, com as dependências, que trazem XML de tipos (Contents-amd64 cruzado com "apt-get install -s" de
# todo o catálogo da Full, 22/12/2026; é a mesma lista do mime/tipos-resolute.tsv) e o plasma-desktop, que traz o
# /usr/share/applications/kde-mimeapps.list (vale depois do nosso /etc/xdg/mimeapps.list)
COM_TIPOS="akonadi-mime-data arduino audacity-data calibre cantor chemical-mime-data fritzing gcr gretl gtkwave jabref
 kdenlive-data kicad kio-extras-data kleopatra labplot-data libkf5coreaddons-data libkf6coreaddons-data librecad
 libreoffice-common libsigrok4t64 meshlab okteta openscad prusa-slicer pspp qelectrotech qgis scilab-cli solvespace
 systemd wireshark-common wxmaxima plasma-desktop"
# pacotes cujos .desktop o mimeapps.list cita (mime/aplicativos.ini, canal deb)
COM_DESKTOP="$(sed -n '/^\[deb\]/,/^\[/{/^[a-zA-Z0-9]/{s/^[^=]*= *//;s/ via .*//;p}}' "$RAIZ/mime/aplicativos.ini" | sort -u | tr '\n' ' ')"
DOS_APPS="$(printf '%s\n' $COM_TIPOS $COM_DESKTOP | sort -u | tr '\n' ' ')"      # numa linha só: vai para um sh -c
[ "$FIXOS" = 0 ] || FERRAMENTAS="$FERRAMENTAS $FERRAMENTAS_FIXOS"
CACHE="${GROS_CACHE_DEBS:-/srv/gros-lab/cache-debs-corpus}"

"$RAIZ/tests/base-chroot.sh" "$BASE"        # cria a base se ainda não existe
if [ -n "${GROS_CHROOT_PRONTO:-}" ]; then
    T="$GROS_CHROOT_PRONTO"; MANTER=1
    [ -x "$T/usr/bin/apt-get" ] || cp -a --reflink=auto "$BASE/." "$T/"
else
    T="$(mktemp -d /srv/gros-lab/corpus.XXXXXX)"; MANTER=0
    cp -a --reflink=auto "$BASE/." "$T/"
fi
limpar() {
    for m in proc sys dev; do mountpoint -q "$T/$m" && umount -l "$T/$m" || true; done
    rm -rf "$T/tmp/repo" "$T/tmp/corpus" "$T/tmp/deb"
    [ "$MANTER" = 1 ] || rm -rf --one-file-system "$T"
}
trap limpar EXIT
for m in proc sys dev; do mountpoint -q "$T/$m" || true; done
mountpoint -q "$T/proc" || mount -t proc proc "$T/proc"
mountpoint -q "$T/sys" || mount -t sysfs sys "$T/sys"
mountpoint -q "$T/dev" || { mount --bind /dev "$T/dev"; mount --make-rprivate "$T/dev"; }
printf '#!/bin/sh\nexit 101\n' > "$T/usr/sbin/policy-rc.d" && chmod +x "$T/usr/sbin/policy-rc.d"
cp /etc/resolv.conf "$T/etc/resolv.conf" 2>/dev/null || true
grep -q universe "$T/etc/apt/sources.list" 2>/dev/null || sed -i 's/ main$/ main restricted universe multiverse/' "$T/etc/apt/sources.list"

dentro() { chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LANG=C.UTF-8 LC_ALL=C.UTF-8 \
           DEBIAN_FRONTEND=noninteractive "$@"; }
echo ">> base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME')"
echo ">> ferramentas"
dentro apt-get update -qq
dentro apt-get install -y -qq --no-install-recommends $FERRAMENTAS > "$T/tmp/apt-ferramentas.log" 2>&1 \
    || { tail -30 "$T/tmp/apt-ferramentas.log"; echo "FALHA: instalar ferramentas"; exit 1; }

rm -rf "$T/tmp/repo" && mkdir -p "$T/tmp/repo"
(cd "$RAIZ" && git ls-files -z | xargs -0 tar -cf - ) | tar -xf - -C "$T/tmp/repo"
[ -d "$RAIZ/mime/fixos" ] && cp -a "$RAIZ/mime/fixos" "$T/tmp/repo/mime/"
SAIDA="$RAIZ/build/corpus"
mkdir -p "$SAIDA"
dono_saida() { chown -R --reference="$RAIZ" "$RAIZ/build/corpus" && chown --reference="$RAIZ" "$RAIZ/build"; }
dono_saida      # rodando como root: sem isto o "make checar-mime" do usuário não grava mais em build/corpus

if [ "$FIXOS" = 1 ]; then
    echo ">> refazendo mime/fixos com as ferramentas do 26.04"
    dentro sh -c 'cd /tmp/repo && python3 mime/corpus.py fixos '"$QUAIS"
    rm -rf "$RAIZ/mime/fixos" && cp -a "$T/tmp/repo/mime/fixos" "$RAIZ/mime/fixos"
    chown -R --reference="$RAIZ" "$RAIZ/mime/fixos"
    echo ">> refazendo os .deb (o gros-mime leva os fixos novos)"
    runuser -u "${SUDO_USER:-root}" -- make -C "$RAIZ" deb > "$T/tmp/make-deb.log" 2>&1 \
        || { tail -30 "$T/tmp/make-deb.log"; echo "FALHA: make deb"; exit 1; }
    tem_debs
fi

echo ">> gerando o corpus e conferindo cada arquivo"
dentro python3 /tmp/repo/mime/corpus.py baixar || echo "aviso: sem as fotos cruas e o APE nesta rodada"
dentro python3 /tmp/repo/mime/corpus.py gerar /tmp/corpus
dentro python3 /tmp/repo/tests/validar-corpus.py /tmp/corpus --relatorio /tmp/validade.md > /dev/null && VALIDADE=0 || VALIDADE=$?
cp "$T/tmp/validade.md" "$SAIDA/validade.md"
dono_saida
grep -E '^\*\*' "$SAIDA/validade.md" || true
grep -E '\*\*(INVÁLIDO|AUSENTE)\*\*|não conferido \|' "$SAIDA/validade.md" || true

echo ">> instalando gros-core + gros-mime e o mimeapps.list do gros-desktop"
mkdir -p "$T/tmp/deb"
cp "$RAIZ"/dist/gros-core_*.deb "$RAIZ"/dist/gros-mime_*.deb "$T/tmp/deb/"
# --reinstall: com GROS_CHROOT_PRONTO o chroot é reaproveitado, e a mesma versão não seria trocada
dentro sh -c 'apt-get install -y -qq --reinstall --no-install-recommends /tmp/deb/*.deb' > "$T/tmp/apt-gros.log" 2>&1 \
    || { tail -30 "$T/tmp/apt-gros.log"; echo "FALHA: instalar gros-mime"; exit 1; }
dpkg-deb --fsys-tarfile "$RAIZ"/dist/gros-desktop_*.deb | tar -x -C "$T" ./etc/xdg/mimeapps.list

echo ">> XMLs de tipo e .desktop dos aplicativos da Full (dos .deb, sem instalar)"
mkdir -p "$CACHE" "$T/tmp/cache"
mount --bind "$CACHE" "$T/tmp/cache"
dentro sh -c "cd /tmp/cache && apt-get download -qq $DOS_APPS" > "$T/tmp/download.log" 2>&1 || true
umount "$T/tmp/cache"
APPS=0
for p in $DOS_APPS; do
    deb="$(ls -t "$CACHE/${p}_"*.deb 2>/dev/null | head -1 || true)"
    [ -n "$deb" ] || { echo "  FALTA: não baixou $p"; APPS=1; continue; }      # sem ele o modo sistema confere menos
    dpkg-deb --fsys-tarfile "$deb" | tar -x -C "$T" --wildcards './usr/share/mime/packages/*' './usr/share/applications/*' 2>/dev/null || true
done
# programas externos do GROS (ADR 0016: .ino, .dig, .mpp/.pod): XMLs de tipo e .desktop direto do repositório
for x in "$RAIZ"/externos/*/raiz/usr/share/mime/packages/*.xml; do cp "$x" "$T/usr/share/mime/packages/"; done
for x in "$RAIZ"/externos/*/raiz/usr/share/applications/*.desktop; do cp "$x" "$T/usr/share/applications/"; done
dentro update-mime-database /usr/share/mime
dentro update-desktop-database -q /usr/share/applications || true

# o xdg-mime ignora um .desktop cujo programa não existe: põe um executável vazio no lugar de cada programa citado no
# mimeapps.list que não está instalado aqui, para conferir a ESCOLHA do padrão (abrir de verdade é na VM: --abrir)
dentro python3 - <<'PY'
import importlib.machinery, importlib.util, pathlib, shutil, sys
sp = importlib.util.spec_from_loader("cm", importlib.machinery.SourceFileLoader("cm", "/usr/lib/gros/mime/checar-mime"))
cm = importlib.util.module_from_spec(sp); sys.modules["cm"] = cm; sp.loader.exec_module(cm)
secoes, _ = cm.ler_mimeapps(pathlib.Path("/etc/xdg/mimeapps.list"))
feitos = 0
for d in sorted({d for m in secoes.values() for apps in m.values() for d in apps}):
    f = cm.achar_desktop(d)
    if not f:
        continue
    e = cm.ler_desktop(f)
    for alvo in filter(None, (e.get("TryExec", ""), (e.get("Exec", "").split() or [""])[0])):
        alvo = alvo.strip('"')
        if shutil.which(alvo):
            continue
        q = pathlib.Path(alvo if alvo.startswith("/") else "/usr/bin/" + alvo)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text("#!/bin/sh\nexit 0\n"); q.chmod(0o755)
        feitos += 1
print(f"  {feitos} programa(s) de mentira")
PY

echo ">> modo sistema do checar-mime"
# O que vale é o do Plasma, a única sessão do GROS (é o mesmo motor do Dolphin). O genérico usa o File::MimeInfo do
# Perl, que nos empates de extensão decide pelo primeiro nome e não pelo conteúdo: fica só como informação.
dentro /usr/lib/gros/mime/checar-mime sistema --corpus /tmp/corpus --exigir deteccao --relatorio /tmp/sistema-generico.md \
    && GENERICO=0 || GENERICO=$?
chroot "$T" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LANG=C.UTF-8 XDG_CURRENT_DESKTOP=KDE \
    KDE_SESSION_VERSION=6 QT_QPA_PLATFORM=offscreen \
    /usr/lib/gros/mime/checar-mime sistema --corpus /tmp/corpus --exigir deteccao --relatorio /tmp/sistema-kde.md \
    && KDE=0 || KDE=$?
cp "$T/tmp/sistema-generico.md" "$SAIDA/sistema-generico.md"
cp "$T/tmp/sistema-kde.md" "$SAIDA/sistema-kde.md"
grep -E '^\*\*' "$SAIDA/sistema-generico.md" "$SAIDA/sistema-kde.md" || true

dono_saida

echo ">> .desktop do gros-mime"
dentro sh -c 'desktop-file-validate /usr/share/applications/gros-*.desktop' && DESKTOP=0 || DESKTOP=$?

echo
echo "validade dos arquivos: $([ $VALIDADE = 0 ] && echo ok || echo FALHOU) · sistema (fora do Plasma, só informativo): $([ $GENERICO = 0 ] && echo ok || echo "ver relatório")" \
     "· sistema (Plasma): $([ $KDE = 0 ] && echo ok || echo FALHOU) · .deb dos aplicativos: $([ $APPS = 0 ] && echo ok || echo FALHOU) · desktop-file-validate: $([ $DESKTOP = 0 ] && echo ok || echo FALHOU)"
echo "relatórios em $SAIDA"
[ $VALIDADE = 0 ] && [ $APPS = 0 ] && [ $KDE = 0 ] && [ $DESKTOP = 0 ] && echo "CORPUS: tudo certo" || { echo "CORPUS: falhou"; exit 1; }
