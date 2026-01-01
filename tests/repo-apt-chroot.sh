#!/bin/bash
# O repositório do GROS que mora no PC (ADR 0018), de verdade: dois Ubuntu 26.04 limpos e SEM REDE. Precisa de root.
#
#   sudo tests/repo-apt-chroot.sh [chroot-base]          (ou: sudo make fumaca-repo-apt; rode 'make deb' antes)
#
#   1. nasce como na ISO (sem chave) e o primeiro boot gera a chave e liga a fonte; usuário comum não a lê
#   2. "gros distro publicar" pede a senha sempre, e o "apt upgrade" e o PackageKit (de onde o Discover lê) veem a versão nova
#   3. versão repetida com outro conteúdo é recusada; --desfazer volta o pacote instalado
#   4. o apt recusa índice, pacote e assinatura mexidos
#   5. outro PC: exporta, confere a chave, publica, atualiza
# A rede só existe no preparo, para instalar as dependências. Tudo descartável, em ${GROS_TRAB:-/srv/gros-lab}/repo-apt.XXXXXX.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
compgen -G "$RAIZ/dist/gros-core_*.deb" >/dev/null || { echo "rode 'make deb' antes" >&2; exit 1; }
"$RAIZ/tests/base-chroot.sh" "$BASE"

T="$(mktemp -d "${GROS_TRAB:-/srv/gros-lab}/repo-apt.XXXXXX")"
LOCAL=/usr/share/gros/apt-local; DISTS=$LOCAL/dists/resolute
soltar() {      # mata o que ficou rodando lá dentro e desmonta
    local p m
    for p in /proc/[0-9]*; do case "$(readlink "$p/root" 2>/dev/null)" in "$T"/*) kill -9 "${p#/proc/}" 2>/dev/null || true ;; esac; done
    for m in "$T"/*/; do for p in dev/pts dev sys proc; do mountpoint -q "$m$p" && umount -l "$m$p" || true; done; done
}
trap 'soltar; rm -rf --one-file-system "$T"' EXIT
montar() { mount -t proc proc "$T/$1/proc"; mount -t sysfs sys "$T/$1/sys"; mount --bind /dev "$T/$1/dev"; mount --make-rprivate "$T/$1/dev"
           mount -t devpts -o newinstance,ptmxmode=0666 devpts "$T/$1/dev/pts"; }
AMB=(/usr/bin/env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive)
em() { local m="$1"; shift; unshare -n chroot "$T/$m" "${AMB[@]}" "$@"; }                    # em MÁQUINA COMANDO..., sem rede
dono() { local m="$1"; shift; em "$m" runuser -u dono -- env HOME=/home/dono USER=dono "$@"; }
digitar() { local m="$1"; shift; dono "$m" python3 /usr/local/lib/digitar.py "$@"; }          # num terminal, digitando a senha

falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; tail -n 15 "$T/saida" | sed 's/^/     | /'; falhas=$((falhas + 1)); }
confere() { local d="$1"; shift; if "$@" > "$T/saida" 2>&1; then ok "$d"; else falha "$d"; fi; }
nega()    { local d="$1"; shift; if "$@" > "$T/saida" 2>&1; then falha "$d"; else ok "$d"; fi; }
# recusa "DESCRIÇÃO" TRECHO COMANDO...: sai com erro E diz TRECHO
recusa()  { local d="$1" t="$2"; shift 2; if ! "$@" > "$T/saida" 2>&1 && grep -qE -- "$t" "$T/saida"; then ok "$d"; else falha "$d"; fi; }
diz()     { local d="$1" t="$2"; shift 2; if "$@" > "$T/saida" 2>&1 && grep -qE -- "$t" "$T/saida"; then ok "$d"; else falha "$d"; fi; }
versao()  { em "$1" dpkg-query -W -f='${Version}' gros-core; }
e_a_versao() { [ "$(versao "$1")" = "$2" ]; }

echo ">> preparo (com rede)"
cp -a --reflink=auto "$BASE" "$T/a"; montar a
printf '#!/bin/sh\nexit 101\n' > "$T/a/usr/sbin/policy-rc.d"; chmod +x "$T/a/usr/sbin/policy-rc.d"
cp -L /etc/resolv.conf "$T/a/etc/resolv.conf"
mkdir "$T/a/tmp/deb"; cp "$RAIZ"/dist/gros-{core,repos}_*.deb "$T/a/tmp/deb/"
chroot "$T/a" "${AMB[@]}" sh -c 'apt-get update -q && apt-get -y -q upgrade && apt-get install -y -q --no-install-recommends /tmp/deb/*.deb sudo packagekit dbus' \
    > "$T/prep.log" 2>&1 || { tail -20 "$T/prep.log"; echo "FALHA: preparo"; exit 1; }
rm -rf "$T/a/tmp/deb"
em a sh -c 'useradd -m -s /bin/bash -G sudo dono && echo dono:senha-de-teste | chpasswd'
cat > "$T/a/usr/local/lib/digitar.py" <<'PY'
"""Roda o comando num terminal e digita a senha toda vez que ela for pedida. No fim diz quantas foram."""
import os, pty, re, sys
pid, fd = pty.fork()
if pid == 0:
    os.execvp(sys.argv[1], sys.argv[1:])
tudo, visto, pedidas = "", 0, 0
while True:
    try:
        dados = os.read(fd, 4096)
    except OSError:
        break
    if not dados:
        break
    tudo += dados.decode("utf-8", "replace")
    m = re.search(r"(password|senha)[^\n:]*:\s*$", tudo[visto:], re.I)
    if m:
        pedidas, visto = pedidas + 1, len(tudo)
        os.write(fd, b"senha-de-teste\n")
codigo = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
print(tudo, f"SENHAS PEDIDAS: {pedidas}", sep="\n")
sys.exit(codigo)
PY
"$RAIZ/tools/repo-local.sh" "$T/a" "$RAIZ/dist" | sed 's/^/   /'
soltar; cp -a --reflink=auto "$T/a" "$T/b"; montar a; montar b
V1="$(versao a)"; V2="$V1.teste2"; V3="$V1.teste3"
# lote PASTA VERSÃO TEXTO: um gros-core de VERSÃO, que se reconhece por /usr/share/gros/ajuste
lote() {
    rm -rf "$T/x"; mkdir -p "$1"; dpkg-deb -R "$(ls "$RAIZ"/dist/gros-core_*.deb)" "$T/x"
    sed -i "s/^Version: .*/Version: $2/" "$T/x/DEBIAN/control"; echo "$3" > "$T/x/usr/share/gros/ajuste"
    dpkg-deb -Znone --root-owner-group -b "$T/x" "$1/gros-core_$2_all.deb" > /dev/null; chmod -R a+rX "$1"
}
lote "$T/a/home/dono/dois" "$V2" "ajuste feito"; lote "$T/a/home/dono/trocado" "$V2" "outro conteúdo"; lote "$T/a/home/dono/tres" "$V3" "terceiro"
nega "as máquinas estão sem rede" em a python3 -c 'import socket; socket.create_connection(("archive.ubuntu.com", 80), 5)'

echo ">> 1. como nasce"
nega "a cópia da ISO não tem chave, assinatura nem fonte" sh -c "ls -d '$T/a/root/.gnupg/gros-apt' '$T/a$DISTS/InRelease' '$T/a/etc/apt/sources.list.d/gros-local.sources' 2>/dev/null | grep ."
confere "primeiro boot da máquina A" em a /usr/lib/gros/chaves-da-maquina refazer
confere "primeiro boot da máquina B" em b /usr/lib/gros/chaves-da-maquina refazer
so_local() { em "$1" apt-get update -o Dir::Etc::SourceList=/etc/apt/sources.list.d/gros-local.sources -o Dir::Etc::SourceParts=- -o APT::Get::List-Cleanup=0 -o APT::Update::Error-Mode=any; }
confere "o apt aceita a assinatura" so_local a
confere "sem aviso nenhum" sh -c "! grep -E '^[WE]:' '$T/saida'"
diz "os pacotes vêm do repositório local, com a prioridade de sempre" "500 file:$LOCAL resolute/main" em a apt-cache policy gros-core
confere "reinstala sem internet" em a apt-get install --reinstall -y -q gros-core
KEY="$(ls "$T"/a/root/.gnupg/gros-apt/private-keys-v1.d/*.key)"
confere "a chave é de root, 0600, numa pasta 0700" sh -c "[ \"\$(stat -c '%u %a' '$KEY')\" = '0 600' ] && [ \"\$(stat -c '%u %a' '$T/a/root/.gnupg/gros-apt')\" = '0 700' ]"
nega "usuário comum não lê a chave" dono a cat "${KEY#"$T/a"}"
nega "nem assina com ela" dono a gpg --homedir /root/.gnupg/gros-apt --batch --clearsign /etc/hostname
nega "nem escreve no repositório" dono a sh -c "echo x > $DISTS/x || echo x >> $DISTS/InRelease"
diz "quem não é administrador vê o estado" "chave desta máquina: [0-9A-F]{40}" dono a gros repos estado
nega "duas máquinas da mesma ISO têm chaves diferentes" cmp "$T/a/usr/share/keyrings/gros-local.gpg" "$T/b/usr/share/keyrings/gros-local.gpg"

echo ">> 2. publicar"
nega "sem a senha não publica" dono a sh -c 'gros distro publicar /home/dono/dois --sim < /dev/null'
diz "gros distro publicar, digitando a senha" "publicado: 1 pacote" digitar a gros distro publicar /home/dono/dois --sim
diz "pede a senha de novo mesmo logo depois de ela ter sido digitada" "SENHAS PEDIDAS: 2" \
    digitar a sh -c 'sudo true && sudo true && gros distro publicar /home/dono/dois --simular'
diz "apt list --upgradable mostra" "gros-core/.* $V2 " em a apt list --upgradable
mkdir -p "$T/a/run/dbus"; em a dbus-daemon --system --fork || true
diz "o PackageKit, de onde o Discover lê, mostra" "gros-core.$V2" em a sh -c 'if command -v pkcon >/dev/null; then timeout 120 pkcon -p get-updates; else timeout 120 pkgcli list-updates || pkgcli --help; fi; true'
em a apt-get -s upgrade > "$T/simulado" 2>&1
confere "apt upgrade só mexe no gros-core" sh -c "[ \"\$(grep -c '^Inst' '$T/simulado')\" = 1 ] && grep -q '^Inst gros-core' '$T/simulado'"
confere "apt upgrade instala" em a apt-get upgrade -y -q
confere "e a mudança chegou" grep -qx "ajuste feito" "$T/a/usr/share/gros/ajuste"

echo ">> 3. recusar e voltar atrás"
recusa "versão repetida com outro conteúdo" "outro conteúdo" digitar a gros distro publicar /home/dono/trocado --sim
diz "a mesma pasta outra vez: nada a fazer" "nada novo" digitar a gros distro publicar /home/dono/dois --sim
diz "--desfazer" "foi desfeita" digitar a gros distro publicar --desfazer --sim
confere "voltou o pacote instalado para $V1" e_a_versao a "$V1"
confere "e a mudança saiu" test ! -e "$T/a/usr/share/gros/ajuste"
recusa "a versão desfeita não volta com outro conteúdo" "outro conteúdo" digitar a gros distro publicar /home/dono/trocado --sim
confere "publica de novo a mesma de antes" digitar a gros distro publicar /home/dono/dois --sim

echo ">> 4. mexido por fora"
guardar() { rm -rf "$T/guardado"; cp -a "$T/a$LOCAL" "$T/guardado"; }
devolver() { rm -rf "$T/a${LOCAL:?}"; cp -a "$T/guardado" "$T/a$LOCAL"; so_local a >/dev/null 2>&1 || true; }
guardar
sed -i 's/^Description: /&x/' "$T/a$DISTS/main/binary-amd64/Packages"
so_local a > /dev/null 2>&1 || true
echo "   com a lista já lida, o apt $(em a apt-cache show gros-core | grep -q '^xDescription' && echo 'usou o índice mexido' || echo 'não usou o índice mexido')"
rm -f "$T"/a/var/lib/apt/lists/*_apt-local_*          # quem ainda não leu este índice, como depois de uma publicação
recusa "índice mexido: o apt recusa" "Hash Sum mismatch|unexpected size" so_local a
recusa "índice mexido: o publicar recusa" "mexido por fora" digitar a gros distro publicar /home/dono/tres --sim
diz "e o gros doctor avisa" "mexido por fora" em a sh -c 'gros doctor; true'
devolver
sed -i 's/^Label: GROS/Label: GR0S/' "$T/a$DISTS/InRelease"
recusa "assinatura que não bate: o apt recusa" "BADSIG|[Bb]ad signature|not signed|invalid" so_local a
devolver
rm -rf "$T/a${LOCAL:?}/dists"; cp -a "$T/b$LOCAL/dists" "$T/a$LOCAL/dists"
recusa "assinado pela chave de outra máquina: o apt recusa" "NO_PUBKEY|Missing key|not signed" so_local a
devolver
rm "$T/a$DISTS/InRelease"
recusa "sem assinatura: o apt recusa" "not signed|no longer signed|does not have a Release|InRelease" so_local a
devolver
PACOTE="$(ls "$T/a$LOCAL"/pool/main/g/gros-core/gros-core_"$V2"_all.deb)"
printf x | dd of="$PACOTE" bs=1 seek=2000 conv=notrunc status=none
recusa "pacote mexido: o apt não instala" "Hash Sum mismatch|unexpected size" em a apt-get install -y -q gros-core
recusa "pacote mexido: não é exportado" "não confere" dono a gros distro exportar /home/dono/ruim
devolver
confere "devolvido, o apt aceita de novo" so_local a

echo ">> 5. o outro PC da casa"
CHAVE="$(em a /usr/bin/python3 -I /usr/lib/gros/repos/aptlocal.py estado | sed -n 's/.*chave desta máquina: //p')"
diz "exportar não precisa de administrador, e mostra a chave" "$CHAVE" dono a gros distro exportar /home/dono/pendrive
confere "a chave secreta não vai junto" sh -c "! find '$T/a/home/dono/pendrive' -name '*.key' -o -name '*private*' | grep ."
mkdir -p "$T/b/media"; cp -r "$T/a/home/dono/pendrive" "$T/b/media/"
recusa "sem alguém conferir a chave não entra" "terminal|confirmação" em b sh -c 'gros distro publicar /media/pendrive/gros-apt --sim < /dev/null'
recusa "com a chave errada não entra" "não a chave que você disse" em b gros distro publicar /media/pendrive/gros-apt --sim --chave "$(printf 'A1%.0s' {1..20})"
confere "com a chave certa entra" digitar b gros distro publicar /media/pendrive/gros-apt --sim --chave "$CHAVE"
confere "apt upgrade na máquina B" em b apt-get upgrade -y -q
confere "o ajuste da A chegou à B" grep -qx "ajuste feito" "$T/b/usr/share/gros/ajuste"
digitar a gros distro publicar /home/dono/tres --sim > /dev/null; dono a gros distro exportar /home/dono/pendrive > /dev/null
cp -r "$T/a/home/dono/pendrive" "$T/b/media/"
confere "da segunda vez não pergunta da chave" digitar b gros distro publicar /media/pendrive/gros-apt --sim
confere "e a B segue atualizando" sh -c "unshare -n chroot '$T/b' apt-get upgrade -y -q && grep -qx terceiro '$T/b/usr/share/gros/ajuste'"
confere "--desfazer na B" digitar b gros distro publicar --desfazer --sim
confere "voltou para $V2" e_a_versao b "$V2"

echo ">> 6. falta de espaço e queda no meio"
mkdir -p "$T/a/media/cheio"; mount -t tmpfs -o size=1m,mode=1777 tmpfs "$T/a/media/cheio"
recusa "exportar para um disco pequeno diz que não cabe" "não cabe" dono a gros distro exportar /media/cheio
umount "$T/a/media/cheio"
mv "$T/a$LOCAL/dists" "$T/a$LOCAL/dists.velho"           # caiu entre tirar o índice velho e pôr o novo
diz "o gros doctor ensina a saída" "gros repos sincronizar" em a sh -c 'gros doctor; true'
confere "gros repos sincronizar conserta" em a gros repos sincronizar
confere "o apt lê de novo" so_local a
recusa "e a memória das versões ficou" "outro conteúdo" digitar a gros distro publicar /home/dono/trocado --sim
lote "$T/a/home/dono/epoca" "1:$V1" "com época"
confere "versão com época: publica" digitar a gros distro publicar /home/dono/epoca --sim
confere "e o apt acha o arquivo" em a sh -c "apt-get upgrade -y -q && grep -qx 'com época' /usr/share/gros/ajuste"

echo ">> 7. tirar o gros-repos"
em b dpkg --purge --force-depends gros-repos > "$T/saida" 2>&1 || falha "purge"
nega "leva a fonte, o chaveiro, a chave e o repositório" sh -c "ls -d '$T/b/etc/apt/sources.list.d/gros-local.sources' '$T/b/usr/share/keyrings/gros-local.gpg' '$T/b/root/.gnupg/gros-apt' '$T/b$LOCAL' 2>/dev/null | grep ."

echo "   repositório na A: $(du -sh "$T/a$LOCAL" | cut -f1)"
echo
if [ "$falhas" -eq 0 ]; then echo "REPO-APT: tudo certo"; else echo "REPO-APT: $falhas falha(s)"; exit 1; fi
