#!/bin/bash
# Teste de verdade do repositório APT do GROS (ADR 0018) num Ubuntu 26.04 limpo (chroot). Precisa de root.
#
#   tests/repo-apt-chroot.sh [dir-da-base]     (padrão: /srv/gros-lab/chroots/resolute, a base da fumaça)
#
# Tudo é descartável, em ${GROS_TRAB:-/srv/gros-lab}/repo-apt.XXXXXX, apagado no fim:
#   - chaves OpenPGP de TESTE (ed25519) num GNUPGHOME temporário — nunca a do Gustavo. A "boa" tem senha de
#     teste (o caminho da CI: GROS_APT_SENHA); a "atacante" faz o papel de quem não é o GROS;
#   - cópia do repositório com a chave pública de teste em packages/gros-archive-keyring/chave-publica.asc e
#     distro.conf [apt] apontando para http://127.0.0.1:<porta> (python3 -m http.server);
#   - chroot copiado da base, com proc/sys/dev e policy-rc.d.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${1:-/srv/gros-lab/chroots/resolute}"
[ "$(id -u)" = 0 ] || { echo "precisa de root" >&2; exit 1; }
[ -x "$BASE/usr/bin/apt-get" ] || { echo "falta a base $BASE (tests/fumaca-chroot.sh cria)" >&2; exit 1; }
for f in gpg gpgv apt-ftparchive dpkg-deb python3; do command -v "$f" >/dev/null || { echo "falta $f" >&2; exit 1; }; done

T="$(mktemp -d "${GROS_TRAB:-/srv/gros-lab}/repo-apt.XXXXXX")"
C="$T/chroot"
export GNUPGHOME="$T/gnupg"
SERVIDOR=""
limpar() {
    [ -z "$SERVIDOR" ] || kill "$SERVIDOR" 2>/dev/null || true
    for m in dev/pts dev sys proc; do mountpoint -q "$C/$m" 2>/dev/null && umount -l "$C/$m" || true; done
    gpgconf --homedir "$GNUPGHOME" --kill all 2>/dev/null || true
    rm -rf --one-file-system "$T"
}
trap limpar EXIT

falhas=0
ok()    { echo "  ok    $*"; }
falha() { echo "  FALHA $*"; falhas=$((falhas + 1)); }
confere() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$desc"; else falha "$desc"; fi; }
nega()    { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then falha "$desc"; else ok "$desc"; fi; }

echo ">> chaves de teste (GNUPGHOME temporário)"
install -d -m 0700 "$GNUPGHOME"
SENHA="senha-de-teste-descartavel"
gpg --batch --quiet --pinentry-mode loopback --passphrase "$SENHA" \
    --quick-gen-key 'GROS TESTE descartavel <teste@gros.invalid>' ed25519 sign 2d
gpg --batch --quiet --pinentry-mode loopback --passphrase '' \
    --quick-gen-key 'ATACANTE de teste <atacante@gros.invalid>' ed25519 sign 2d
fpr() { gpg --batch --with-colons --list-secret-keys "$1" | awk -F: '$1=="fpr" {print $10; exit}'; }
FPR="$(fpr teste@gros.invalid)"; FPR_ATACANTE="$(fpr atacante@gros.invalid)"
gpg --batch --armor --export "$FPR" > "$T/teste.asc"
gpg --batch --armor --export "$FPR_ATACANTE" > "$T/atacante.asc"
gpgconf --kill gpg-agent              # esquece a senha: daqui em diante só a GROS_APT_SENHA destrava
echo "   boa: $FPR   atacante: $FPR_ATACANTE"

echo ">> servidor http em 127.0.0.1"
mkdir -p "$T/www"
python3 -u -m http.server 0 --bind 127.0.0.1 --directory "$T/www" > "$T/http.log" 2>&1 &
SERVIDOR=$!
PORTA=""
for _ in $(seq 100); do
    PORTA="$(sed -n 's/.* port \([0-9][0-9]*\) .*/\1/p' "$T/http.log" | head -n 1)"
    [ -n "$PORTA" ] && break
    sleep 0.1
done
[ -n "$PORTA" ] || { cat "$T/http.log"; echo "FALHA: http.server não subiu"; exit 1; }
URL="http://127.0.0.1:$PORTA/apt"
echo "   $URL"

echo ">> cópia do repositório com a chave pública de TESTE"
mkdir "$T/repo"
tar -C "$RAIZ" --exclude=./dist --exclude=./build --exclude=./.git --exclude=./theme/saida -cf - . | tar -C "$T/repo" -xf -
CHAVE_PUB="$T/repo/packages/gros-archive-keyring/chave-publica.asc"
fixar() { sed -i "s/^impressao_digital =.*/impressao_digital = $2/" "$1/distro.conf"; }     # só na cópia descartável
montar_keyring() { ( cd "$T/repo" && GROS_SILENCIOSO=1 tools/build-deb.sh gros-archive-keyring ) > "$T/build.log" 2>&1; }
cp "$T/teste.asc" "$CHAVE_PUB"
fixar "$T/repo" ""
if montar_keyring; then falha "montou o keyring sem impressão digital fixada"; else ok "sem impressão digital fixada o build recusa a chave"; fi
fixar "$T/repo" "$FPR"
gpg --batch --armor --export "$FPR" "$FPR_ATACANTE" > "$CHAVE_PUB"
if montar_keyring; then falha "chave intrusa junto da boa virou pacote"; else ok "chave intrusa junto da boa: o build recusa"; fi
grep -q "NÃO deveria estar aí: $FPR_ATACANTE" "$T/build.log" || falha "a recusa não diz qual é a chave intrusa"
cp "$T/teste.asc" "$CHAVE_PUB"
( cd "$T/repo" && GROS_SILENCIOSO=1 tools/build-deb.sh gros-archive-keyring ) 2> "$T/build.log" || { cat "$T/build.log"; exit 1; }
cp "$T"/repo/dist/gros-archive-keyring_*_all.deb "$T/keyring-desligado.deb"
python3 - "$T/repo/distro.conf" "$URL" <<'PY'
import re, sys
caminho, url = sys.argv[1], sys.argv[2]
t = open(caminho, encoding="utf-8").read()
t = re.sub(r"(?m)^endereco = .*$", "endereco = " + url, t, count=1)
t = re.sub(r"(?m)^ligado = .*$", "ligado = sim", t, count=1)
open(caminho, "w", encoding="utf-8").write(t)
PY
( cd "$T/repo" && GROS_SILENCIOSO=1 tools/build-deb.sh ) 2> "$T/build.log" || { cat "$T/build.log"; exit 1; }
echo "   $(find "$T/repo/dist" -name '*.deb' | wc -l) pacotes em dist/ (inclui o gros-archive-keyring ligado)"

# o make lint não vê este pacote (sem a chave do Gustavo ele não é montado): lintian aqui, nas duas versões
if command -v lintian >/dev/null; then
    if lintian --fail-on error --suppress-tags-from-file "$RAIZ/tests/lintian-ignorar.txt"         "$T/keyring-desligado.deb" "$T"/repo/dist/gros-archive-keyring_*_all.deb > "$T/lintian.log" 2>&1; then
        ok "lintian do gros-archive-keyring (desligado e ligado) sem erro"
    else
        falha "lintian do gros-archive-keyring"
    fi
    sed 's/^/   lintian: /' "$T/lintian.log"
fi

echo ">> montagem e assinatura (tools/repo-apt.sh)"
assinar() { ( cd "$T/repo" && timeout 120 tools/repo-apt.sh --saida "$T/www/apt" ) > "$T/repo-apt.log" 2>&1; }
if GROS_APT_CHAVE="$FPR" assinar; then falha "assinou sem a senha"; else ok "sem GROS_APT_SENHA a chave com senha não assina"; fi
if assinar; then falha "montou sem GROS_APT_CHAVE"; else ok "sem GROS_APT_CHAVE não monta assinado"; fi
if GROS_APT_CHAVE="$FPR_ATACANTE" assinar; then falha "aceitou outra chave"; else ok "chave que não é a fixada é recusada"; fi
confere "  (e a mensagem diz isso)" grep -q 'não está fixada' "$T/repo-apt.log"
if GROS_APT_CHAVE="$FPR" GROS_APT_SENHA="$SENHA" assinar; then ok "assinado com a senha pela GROS_APT_SENHA"; else cat "$T/repo-apt.log"; falha "assinatura"; exit 1; fi
tail -n 1 "$T/repo-apt.log" | sed 's/^/   /'
D="$T/www/apt/dists/resolute"
confere "InRelease confere com gpgv (só a chave de teste)" sh -c "gpg --batch --dearmor < '$T/teste.asc' > '$T/anel.gpg' && gpgv --keyring '$T/anel.gpg' '$D/InRelease'"
confere "Release.gpg confere" gpgv --keyring "$T/anel.gpg" "$D/Release.gpg" "$D/Release"
publicar_de_novo() { ( cd "$T/repo" && tools/repo-apt.sh --sem-assinatura --saida "$T/repetido" --publicado conf ) > "$T/repetido.log" 2>&1; }
confere "--publicado: o mesmo conteúdo passa" publicar_de_novo
cp "$T"/repo/dist/gros-core_*_all.deb "$T/gros-core.guardado"
mkdir "$T/x" && dpkg-deb -R "$T/gros-core.guardado" "$T/x" && echo mudou > "$T/x/usr/share/doc/gros-core/mudou"
dpkg-deb --root-owner-group --build "$T/x" "$(ls "$T"/repo/dist/gros-core_*_all.deb)" >/dev/null
nega "--publicado: mesma versão com outro conteúdo é recusada" publicar_de_novo
confere "  (e a mensagem diz qual pacote)" grep -q 'suba a versão.*gros-core' "$T/repetido.log"
cp "$T/gros-core.guardado" "$(ls "$T"/repo/dist/gros-core_*_all.deb)"
confere "chave publicada = a de teste" sh -c "gpg --batch --show-keys --with-colons '$T/www/apt/chave-publica.asc' | grep -q ':$FPR:'"

echo ">> chroot limpo do Ubuntu 26.04"
mkdir "$C"
cp -a --reflink=auto "$BASE/." "$C/"
mount -t proc proc "$C/proc"; mount -t sysfs sys "$C/sys"; mount --bind /dev "$C/dev"; mount --make-rprivate "$C/dev"
printf '#!/bin/sh\nexit 101\n' > "$C/usr/sbin/policy-rc.d"; chmod +x "$C/usr/sbin/policy-rc.d"
dentro() { chroot "$C" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@"; }
atualizar() { dentro apt-get update > "$T/update.log" 2>&1; }
avisos() { { grep -E '^(W|E|N|Err|Ign):' "$T/update.log" || true; } | sed -E 's/^(Err|Ign):[0-9]+/\1:/' | sort -u; }
avisos_novos() { avisos | comm -23 - "$T/avisos-base.txt"; }
sem_aviso_novo() { [ -z "$(avisos_novos)" ]; }
politica() { dentro apt-cache policy gros-core > "$T/policy.log" 2>&1; }
mostrar() { sed 's/^/     | /' "$T/update.log"; { grep -E '" (4|5)[0-9][0-9] ' "$T/http.log" || true; } | tail -n 20 | sed 's/^/     http | /'; }

atualizar || { cat "$T/update.log"; echo "FALHA: apt update da base"; exit 1; }
avisos > "$T/avisos-base.txt"
# shellcheck disable=SC2016  # $PRETTY_NAME expande dentro do chroot
echo "   base: $(dentro sh -c '. /etc/os-release; echo $PRETTY_NAME'), apt $(dentro apt-get --version | head -n 1 | cut -d' ' -f2); avisos da própria base: $(wc -l < "$T/avisos-base.txt")"

echo ">> 1. pacote com a fonte DESLIGADA (o distro.conf do git: endereço provisório)"
cp "$T/keyring-desligado.deb" "$C/tmp/k.deb"
confere "dpkg -i gros-archive-keyring (desligado)" dentro dpkg -i /tmp/k.deb
confere "link da fonte criado" sh -c "[ \"\$(readlink '$C/etc/apt/sources.list.d/gros.sources')\" = /usr/share/gros/apt/gros.sources ]"
confere "fonte com Enabled: no" grep -qx 'Enabled: no' "$C/usr/share/gros/apt/gros.sources"
confere "apt update sem erro" atualizar
confere "apt update nem procura o endereço provisório" sh -c "! grep -qi 'conta-github' '$T/update.log'"
confere "apt update sem aviso novo" sem_aviso_novo
politica
confere "gros-core sem candidato" sh -c "! grep -q 'Candidate: [0-9]' '$T/policy.log'"

echo ">> 2. pacote com a fonte LIGADA em $URL"
cp "$T"/repo/dist/gros-archive-keyring_*_all.deb "$C/tmp/k.deb"
confere "dpkg -i gros-archive-keyring (ligado) troca a fonte sem perguntar" dentro dpkg -i /tmp/k.deb
confere "fonte sem Enabled: no" sh -c "! grep -q '^Enabled' '$C/usr/share/gros/apt/gros.sources'"
confere "fonte aponta para o repositório de teste" grep -qx "URIs: $URL" "$C/usr/share/gros/apt/gros.sources"
confere "chave instalada é a de teste" sh -c "gpg --batch --show-keys --with-colons '$C/usr/share/keyrings/gros-archive-keyring.gpg' | grep -q ':$FPR:'"
if atualizar; then ok "apt update sem erro"; else falha "apt update"; cat "$T/update.log"; fi
confere "baixou o InRelease assinado do GROS" grep -Eq "^(Get|Hit):[0-9]+ $URL resolute InRelease" "$T/update.log"
if sem_aviso_novo; then ok "apt update SEM nenhum aviso novo (assinatura aceita)"; else falha "avisos novos:"; avisos_novos; mostrar; fi
confere "índice baixado por hash (by-hash, SHA512)" grep -Eq '"GET /apt/dists/resolute/main/binary-amd64/by-hash/SHA512/[0-9a-f]+ HTTP/1.1" 200' "$T/http.log"
confere "lista assinada guardada pelo apt" sh -c "ls '$C'/var/lib/apt/lists/127.0.0.1*${PORTA}_apt_dists_resolute_InRelease"
politica
confere "gros-core: candidato 0.1.0" grep -q 'Candidate: 0.1.0' "$T/policy.log"
confere "gros-core: candidato vem do repositório do GROS" grep -Eq "500 $URL resolute/main amd64 Packages" "$T/policy.log"
confere "origem GROS no apt" sh -c "chroot '$C' apt-cache policy | grep -q 'o=GROS,a=resolute,n=resolute,l=GROS,c=main,b=amd64'"
sed 's/^/   /' "$T/policy.log"

echo ">> 3. instala o gros-core pelo repositório"
if dentro apt-get install -y -q --no-install-recommends gros-core > "$T/install.log" 2>&1; then ok "apt-get install gros-core"; else falha "apt-get install gros-core"; tail -n 20 "$T/install.log"; fi
confere "baixado de $URL" grep -Eq "^Get:[0-9]+ $URL resolute/main amd64 gros-core all 0.1.0" "$T/install.log"
confere "gros-core instalado" sh -c "chroot '$C' dpkg-query -W -f='\${Status}' gros-core | grep -q 'install ok installed'"
confere "gros version roda" sh -c "chroot '$C' gros version | grep -q '^GROS '"
politica
confere "apt-cache policy: *** 0.1.0 instalado" grep -q '\*\*\* 0.1.0 500' "$T/policy.log"

echo ">> 4. o apt recusa o que não é do GROS"
sed -i 's/^Label: GROS$/Label: GR0S/' "$D/InRelease"
atualizar || true
confere "InRelease adulterado: recusado (BADSIG)" grep -Eq 'BADSIG|signatures were invalid|is not signed' "$T/update.log"
# o atacante monta com o repositório dele, onde a chave fixada é a dele
cp -a "$T/repo" "$T/repo-atacante"
fixar "$T/repo-atacante" "$FPR_ATACANTE"; rm -f "$T"/repo-atacante/dist/gros-archive-keyring_*.deb
( cd "$T/repo-atacante" && GROS_APT_CHAVE="$FPR_ATACANTE" GROS_APT_CHAVE_PUBLICA="$T/atacante.asc" tools/repo-apt.sh --saida "$T/www/apt" ) > /dev/null 2>&1
atualizar || true
confere "assinado por outra chave: recusado (NO_PUBKEY)" grep -Eq 'NO_PUBKEY|is (not|no longer) signed' "$T/update.log"
( cd "$T/repo" && tools/repo-apt.sh --saida "$T/www/apt" --sem-assinatura ) > /dev/null 2>&1
atualizar || true
if grep -Eq 'is (not|no longer) signed' "$T/update.log"; then ok "sem assinatura com Signed-By: recusado"; else falha "sem assinatura com Signed-By: recusado"; mostrar; fi
politica
confere "nenhuma recusa trocou o candidato" grep -q 'Candidate: 0.1.0' "$T/policy.log"

echo ">> 5. modo laboratório (--sem-assinatura + Trusted: yes, em outro endereço)"
cp -a "$T/www/apt" "$T/www/lab"
printf 'Types: deb\nURIs: http://127.0.0.1:%s/lab\nSuites: resolute\nComponents: main\nTrusted: yes\n' "$PORTA" > "$C/etc/apt/sources.list.d/lab.sources"
if GROS_APT_CHAVE="$FPR" GROS_APT_SENHA="$SENHA" assinar; then ok "repositório volta a ser assinado"; else falha "reassinar"; fi
atualizar || true
confere "laboratório: o apt enxerga o repositório sem assinatura" sh -c "chroot '$C' apt-cache policy gros-core | grep -q '127.0.0.1:$PORTA/lab resolute/main'"
confere "repositório assinado aceito de novo" sh -c "! grep -E '^(W|E):.*127.0.0.1:$PORTA/apt' '$T/update.log'"
rm -f "$C/etc/apt/sources.list.d/lab.sources"

echo ">> 6. remoção"
confere "apt-get remove gros-archive-keyring" dentro apt-get remove -y -q gros-archive-keyring
confere "link da fonte saiu" sh -c "! test -e '$C/etc/apt/sources.list.d/gros.sources' && ! test -L '$C/etc/apt/sources.list.d/gros.sources'"
confere "chave saiu" sh -c "! test -e '$C/usr/share/keyrings/gros-archive-keyring.gpg'"
confere "apt update limpo depois da remoção" atualizar
confere "sem aviso novo depois da remoção" sem_aviso_novo

echo ">> 7. gancho da ISO (iso/ganchos/gros-20-chave-apt.sh)"
log() { echo "   [gancho] $*"; }
mkdir -p "$T/vazio/dist"
confere "sem o pacote em dist/: avisa e segue" bash -c "set -euo pipefail; R='$C'; REPO='$T/vazio'; $(declare -f log dentro); C='$C'; . '$RAIZ/iso/ganchos/gros-20-chave-apt.sh' 2>&1 | grep -q AVISO"
confere "com o pacote: instala, liga e o apt aceita" bash -c "set -euo pipefail; R='$C'; REPO='$T/repo'; $(declare -f log dentro); C='$C'; . '$RAIZ/iso/ganchos/gros-20-chave-apt.sh'"
mkdir -p "$T/ruim/packages/gros-archive-keyring" "$T/ruim/dist"
cp "$T/repo/distro.conf" "$T/ruim/"; cp "$T/repo/packages/gros-archive-keyring/chave.py" "$T/ruim/packages/gros-archive-keyring/"
cp "$T"/repo/dist/gros-archive-keyring_*_all.deb "$T/ruim/dist/"; fixar "$T/ruim" "$FPR_ATACANTE"
nega "chave que não é a fixada: a montagem da ISO para" bash -c "set -euo pipefail; R='$C'; REPO='$T/ruim'; $(declare -f log dentro); C='$C'; . '$RAIZ/iso/ganchos/gros-20-chave-apt.sh'"
confere "gancho deixou o link e a chave" sh -c "test -L '$C/etc/apt/sources.list.d/gros.sources' && test -s '$C/usr/share/keyrings/gros-archive-keyring.gpg'"

echo
if [ "$falhas" -eq 0 ]; then echo "REPO-APT: tudo certo"; else echo "REPO-APT: $falhas falha(s)"; exit 1; fi
