#!/bin/bash
# gros backup com o findmnt e o UUID DE VERDADE (ADR 0044), num disco em ARQUIVO para cada formato que um HD externo
# costuma ter: ext4, btrfs, NTFS, exFAT e FAT32, montados como o udisks monta. Em cada um: configurar, copiar, mudar,
# desmontar, montar noutro lugar, conferir e restaurar a versão antiga com o sha256 igual. No ext4, o disco também some
# no meio da cópia. Não é parte do `make teste` (precisa de root para montar o arquivo).
#
#   sudo tests/backup-disco.sh [formato...]
#
# Só toca em arquivos de /srv/gros-lab/k31-backup e no loop deles; o gros roda como o usuário que chamou o sudo.
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
T="${GROS_TESTE_TRAB:-/srv/gros-lab/k31-backup}"
DONO="${SUDO_USER:-}"
[ "$(id -u)" = 0 ] && [ -n "$DONO" ] && [ "$DONO" != root ] || { echo "rode com sudo, a partir do seu usuário" >&2; exit 2; }
case "$T" in /srv/gros-lab/?*) ;; *) echo "pasta de trabalho fora de /srv/gros-lab: $T" >&2; exit 2 ;; esac
CASA="$T/home/ana"; A="$T/media/HD"; B="$T/media/HD1"
U="$(id -u "$DONO")"; G="$(id -g "$DONO")"
falhas=0; LOOP=""
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@"; then ok "$d"; else falha "$d"; fi; }
soltar() {
    umount -l "$A" 2>/dev/null; umount -l "$B" 2>/dev/null
    [ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null
    LOOP=""
}
trap 'soltar; rm -rf --one-file-system "$T"' EXIT
como_dono() { sudo -u "$DONO" env HOME="$CASA" LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 "$@"; }
gros() { como_dono python3 "$RAIZ/tools/gros/gros" backup "$@" </dev/null 2>&1; }
soma() { ( cd "$1" && find . -type f ! -path './.config/*' ! -path './.local/*' -print0 | sort -z | xargs -0 sha256sum ); }
diz() { grep -q -- "$1" <<<"$saida" || { echo "$saida" | tail -5 | sed 's/^/        /'; return 1; }; }

montar() {   # montar <formato> <onde>
    mkdir -p "$2"
    case "$1" in
        ext4|btrfs) mount "$LOOP" "$2" && chown "$U:$G" "$2" ;;
        ntfs) mount -t ntfs3 -o "uid=$U,gid=$G,windows_names" "$LOOP" "$2" ;;
        exfat|vfat) mount -t "$1" -o "uid=$U,gid=$G" "$LOOP" "$2" ;;
    esac
}

um_formato() {
    local f="$1" saida dia1
    echo ">> $f"
    soltar; rm -rf --one-file-system "$T"; mkdir -p "$CASA" "$A" "$B"
    truncate -s 700M "$T/disco.img"
    case "$f" in
        ext4) mkfs.ext4 -q -L TESTE "$T/disco.img" ;;
        btrfs) mkfs.btrfs -q -L TESTE "$T/disco.img" ;;
        ntfs) mkfs.ntfs -q -F -L TESTE "$T/disco.img" >/dev/null 2>&1 ;;
        exfat) mkfs.exfat -q -L TESTE "$T/disco.img" >/dev/null ;;
        vfat) mkfs.vfat -n TESTE "$T/disco.img" >/dev/null ;;
    esac || { falha "$f: não formatou o arquivo"; return; }
    LOOP="$(losetup --find --show "$T/disco.img")"; udevadm settle
    montar "$f" "$A" || { falha "$f: não montou"; return; }

    mkdir -p "$CASA/Documentos/sub" "$CASA/.ssh"
    echo "versão 1" > "$CASA/Documentos/tese.txt"; echo a > "$CASA/Documentos/12:30?.txt"
    echo M > "$CASA/Documentos/LEIA"; echo m > "$CASA/Documentos/leia"; echo chave > "$CASA/.ssh/id"
    chmod 600 "$CASA/.ssh/id"; ln -s tese.txt "$CASA/Documentos/atalho"
    head -c 20M /dev/urandom > "$CASA/Documentos/sub/grande.bin"
    chown -R "$U:$G" "$T/home"
    soma "$CASA" > "$T/antes.txt"

    saida="$(gros configurar disco "$A")"; confere "$f: disco reconhecido" diz 'disco externo "TESTE"'
    saida="$(gros agora)"; confere "$f: cópia feita" diz "pronto: versão"
    confere "$f: nada ficou para trás" eval '! diz "não foram copiados" >/dev/null'
    dia1="$(gros restaurar | head -1 | cut -d' ' -f1)"
    echo "versão 2" > "$CASA/Documentos/tese.txt"; rm -r "$CASA/Documentos/sub" "$CASA/Documentos/LEIA"
    saida="$(gros agora)"; confere "$f: só o que mudou" diz "1 arquivos copiados"
    umount "$A"
    saida="$(gros agora)"; confere "$f: desmontado, avisa" diz "não montado\|não está ligado"
    [ -z "$(ls -A "$A")" ] && ok "$f: nada escrito no lugar do disco ausente" || falha "$f: escreveu em $A sem o disco"
    montar "$f" "$B" || { falha "$f: não montou de novo"; return; }
    saida="$(gros agora)"; confere "$f: montado noutro lugar, é o mesmo disco e nada mudou" diz "nada mudou"
    saida="$(gros status --conferir)"; confere "$f: conferência completa" diz "inteira: sim"
    saida="$(gros restaurar "$CASA" "$dia1" --ao-lado)"; confere "$f: restaurou a versão 1" diz "restaurado:"
    ( cd "$CASA"/"Pasta pessoal (cópia"* && sha256sum --quiet -c "$T/antes.txt" ) && ok "$f: sha256 igual em tudo" || falha "$f: sha256 diferente"
    [ "$(stat -c %a "$CASA"/"Pasta pessoal (cópia"*/.ssh/id)" = 600 ] && [ -L "$(echo "$CASA"/"Pasta pessoal (cópia"*)/Documentos/atalho" ] \
        && ok "$f: permissão e atalho voltaram" || falha "$f: permissão ou atalho perdido"
    [ "$f" = ext4 ] || { soltar; return; }

    como_dono bash -c 'mkdir ~/muitos; cd ~/muitos; for i in $(seq 4000); do echo $i > $i; done; head -c 200M /dev/urandom > zz'
    gros agora > "$T/no-meio.txt" & local pid=$!
    for _ in $(seq 300); do [ "$(find "$B" -path '*atual/muitos/*' 2>/dev/null | head -50 | wc -l)" = 50 ] && break; sleep 0.1; done
    umount -l "$B"; wait "$pid"
    saida="$(cat "$T/no-meio.txt")"; confere "$f: disco some no meio e a mensagem é clara" diz "sumiu no meio da cópia"
    [ -z "$(ls -A "$B")" ] && ok "$f: nada escrito fora do disco" || falha "$f: escreveu em $B sem o disco"
    montar "$f" "$B"
    saida="$(gros agora)"; confere "$f: a cópia seguinte termina" diz "pronto: versão"
    saida="$(gros status --conferir)"; confere "$f: e está inteira" diz "inteira: sim"
    soltar
}

for f in "${@:-ext4}"; do um_formato "$f"; done
[ $# -gt 0 ] || for f in btrfs ntfs exfat vfat; do um_formato "$f"; done
[ "$falhas" = 0 ] && echo "PASSOU" || { echo "FALHOU: $falhas"; exit 1; }
