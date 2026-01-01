#!/bin/bash
# Monta o repositório APT do GROS a partir de dist/**/*.deb (ADR 0018).
#
#   tools/repo-apt.sh [--saida DIR] [--origem DIR] [--incluir SUB,...] [--publicado ONDE] [--sem-assinatura]
#
#   --saida DIR       onde o repositório fica (padrão: build/apt). É refeito do zero a cada rodada e
#                     só é trocado no fim, quando tudo deu certo (quem está servindo DIR não vê meio-termo).
#   --origem DIR      de onde vêm os .deb (padrão: dist/). Entram só os gros-* que estão direto em DIR.
#   --incluir SUB,... leva também todos os .deb destas subpastas de DIR (ex.: ros,extras). Fora disso eles ficam de
#                     fora, com aviso: publicar programa de terceiro traz a obrigação da licença dele (ADR 0018).
#   --publicado ONDE  endereço (http/https) ou diretório do repositório já publicado, ou "conf" para o de distro.conf
#                     [apt]. Recusa pacote com a mesma versão e conteúdo diferente do publicado: quem já o tem nunca
#                     receberia a mudança. Endereço que responde 404 = primeira publicação.
#   --sem-assinatura  laboratório: Release sem InRelease/Release.gpg (o cliente precisa de [trusted=yes])
#
# Assinatura (o padrão):
#   GROS_APT_CHAVE          impressão digital (ou id) da chave no GNUPGHOME do Gustavo. Obrigatória, e tem de ser uma
#                           das fixadas em distro.conf [apt] impressao_digital.
#   GNUPGHOME               onde a chave está (padrão do gpg: ~/.gnupg). A IA nunca cria a chave real.
#   GROS_APT_SENHA          (opcional, para a CI) senha da chave; vai ao gpg por um pipe, nunca a disco.
#   GROS_APT_CHAVE_PUBLICA  chave que os sistemas instalados conhecem (padrão: a do gros-archive-keyring,
#                           packages/gros-archive-keyring/chave-publica.asc). O repositório assinado com outra
#                           chave é recusado aqui, antes de os sistemas o recusarem.
#   SOURCE_DATE_EPOCH       data do Release (padrão: agora).
#
# Saída: pool/main/<letra>/<pacote>/*.deb, dists/<suite>/{Release,InRelease,Release.gpg},
#        dists/<suite>/main/binary-amd64/Packages{,.gz,.xz}, Contents-amd64.gz, by-hash/SHA{256,512}/ e chave-publica.asc.
# Por que apt-ftparchive e não reprepro: o repositório é função pura de dist/ (sem banco de dados para
# guardar entre rodadas da CI) e a assinatura é um gpg explícito, fácil de auditar. Ver ADR 0018.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SAIDA="$RAIZ/build/apt"
ORIGEM="$RAIZ/dist"
ASSINAR=1
INCLUIR=()
PUBLICADO=""
while [ $# -gt 0 ]; do
    case "$1" in
        --saida) SAIDA="$2"; shift 2 ;;
        --origem) ORIGEM="$2"; shift 2 ;;
        --incluir) IFS=, read -r -a INCLUIR <<<"$2"; shift 2 ;;
        --publicado) PUBLICADO="$2"; shift 2 ;;
        --sem-assinatura) ASSINAR=0; shift ;;
        -h|--help) sed -n '2,/^set -euo/{/^#/p}' "$0"; exit 0 ;;
        *) echo "repo-apt: opção desconhecida: $1 (veja --help)" >&2; exit 2 ;;
    esac
done

ORIGEM="${ORIGEM%/}"
erro() { echo "repo-apt: ERRO: $*" >&2; exit 1; }
aviso() { echo "repo-apt: AVISO: $*" >&2; }
for f in dpkg-deb apt-ftparchive gzip xz sha256sum sha512sum; do
    command -v "$f" >/dev/null || erro "falta o programa $f (pacotes dpkg, apt-utils, gzip, xz-utils)"
done
ler() { python3 -c 'import configparser,sys; c=configparser.ConfigParser(); c.read(sys.argv[1], encoding="utf-8"); print(c[sys.argv[2]][sys.argv[3]])' "$RAIZ/distro.conf" "$1" "$2"; }
SUITE="$(ler distro codinome_base)"
VERSAO="$(ler distro versao)"
NOME="$(ler distro nome)"
CHAVE_PY="$RAIZ/packages/gros-archive-keyring/chave.py"
ARQ=amd64            # as arquiteturas do repositório; pacotes "all" vão no índice de cada uma

# ---------------------------------------------------------------- conferências antes de mexer em algo
if [ "$ASSINAR" = 1 ]; then
    if ! command -v gpg >/dev/null || ! command -v gpgv >/dev/null; then erro "falta o gpg/gpgv (pacotes gpg, gpgv)"; fi
    GROS_APT_CHAVE="${GROS_APT_CHAVE:-}"
    GROS_APT_CHAVE="${GROS_APT_CHAVE// /}"            # impressão digital colada com espaços, como o gpg mostra
    [ -n "$GROS_APT_CHAVE" ] || erro "GROS_APT_CHAVE vazia: diga qual chave assina (impressão digital), ou use --sem-assinatura no laboratório"
    # a chave tem de existir com parte secreta e poder assinar; RSA < 3072 e DSA são recusadas
    # (o apt do 26.04 já avisa: APT::Key::Assert-Pubkey-Algo::Future = ">=rsa3072,ed25519,ed448")
    linhas="$(gpg --batch --with-colons --fixed-list-mode --list-secret-keys -- "$GROS_APT_CHAVE" 2>/dev/null)" \
        || erro "a chave '$GROS_APT_CHAVE' não está no GNUPGHOME (${GNUPGHOME:-~/.gnupg}) com a parte secreta"
    FPR="$(printf '%s\n' "$linhas" | awk -F: '$1=="fpr" {print $10; exit}')"
    [ "$(printf '%s\n' "$linhas" | awk -F: '$1=="sec"' | wc -l)" = 1 ] || erro "GROS_APT_CHAVE casa com mais de uma chave: use a impressão digital completa"
    # a impressão digital fixada (a que o Gustavo disse) manda: outra chave não assina, mesmo estando no GNUPGHOME
    fixadas="$(python3 "$CHAVE_PY" impressoes "$RAIZ")" || erro "não li distro.conf [apt] impressao_digital (mensagem acima)"
    [ -n "$fixadas" ] || erro "distro.conf [apt] impressao_digital está vazio: sem a impressão digital dita pelo Gustavo nenhuma chave é aceita"
    grep -qxF -- "$FPR" <<<"$fixadas" || erro "a chave $FPR não está fixada em distro.conf [apt] impressao_digital"
    assina=0
    while IFS=: read -r tipo val tam algo _ _ expira _ _ _ _ capac _ _ cartao _ curva _; do
        case "$tipo" in sec|ssb) ;; *) continue ;; esac
        case "$capac" in *s*) ;; *) continue ;; esac
        case "$val" in r|e|d|i) continue ;; esac
        [ "$cartao" = "#" ] && continue                       # só o esboço: a parte secreta está fora
        case "$algo" in
            1) [ "$tam" -ge 3072 ] || { aviso "subchave RSA de $tam bits ignorada (mínimo 3072)"; continue; } ;;
            22) case "$curva" in ed25519|ed448|Ed25519|Ed448) ;; *) continue ;; esac ;;
            *) aviso "subchave de algoritmo $algo ignorada (use ed25519 ou RSA >= 3072)"; continue ;;
        esac
        if [ -n "$expira" ] && [ "$expira" -lt $(( $(date +%s) + 90*86400 )) ]; then
            aviso "a chave que assina vence em $(date -u -d "@$expira" +%d/%m/%Y): renove antes (ADR 0018)"
        fi
        assina=1
    done <<<"$linhas"
    [ "$assina" = 1 ] || erro "a chave $FPR não tem (sub)chave válida para assinar com ed25519/ed448 ou RSA >= 3072"
    PUBLICA="${GROS_APT_CHAVE_PUBLICA:-$RAIZ/packages/gros-archive-keyring/chave-publica.asc}"
    [ -f "$PUBLICA" ] || aviso "não existe $PUBLICA: não dá para conferir que os sistemas instalados aceitam esta chave"
fi

# só os gros-* do primeiro nível e as subpastas pedidas; o resto de dist/ é de terceiros e fica de fora
mapfile -t DEBS < <(find "$ORIGEM" -maxdepth 1 -type f -name 'gros-*.deb' 2>/dev/null | LC_ALL=C sort)
for sub in "${INCLUIR[@]}"; do
    case "$sub" in ""|.*|/*|*/*) erro "--incluir '$sub': diga só o nome de uma subpasta de $ORIGEM" ;; esac
    mapfile -t dela < <(find "$ORIGEM/$sub" -type f -name '*.deb' 2>/dev/null | LC_ALL=C sort)
    [ ${#dela[@]} -gt 0 ] || erro "--incluir $sub: nenhum .deb em $ORIGEM/$sub"
    DEBS+=("${dela[@]}")
done
[ ${#DEBS[@]} -gt 0 ] || erro "nenhum gros-*.deb em $ORIGEM (rode 'make deb' antes)"
FORA="$(comm -13 <(printf '%s\n' "${DEBS[@]}" | LC_ALL=C sort -u) <(find "$ORIGEM" -type f -name '*.deb' | LC_ALL=C sort))"
[ -z "$FORA" ] || aviso "ficam de fora $(wc -l <<<"$FORA") .deb que não são gros-* (para levar, --incluir <subpasta>; ver ADR 0018):" \
    "$(while read -r f; do printf '%s ' "${f#"$ORIGEM"/}"; done <<<"$FORA")"

# a saída é apagada e refeita: só aceita um diretório vazio, inexistente ou feito por este script
if [ -e "$SAIDA" ] && [ ! -f "$SAIDA/.gros-repo-apt" ] && [ -n "$(ls -A "$SAIDA" 2>/dev/null)" ]; then
    erro "$SAIDA já existe, não está vazio e não foi feito por este script: não vou apagar"
fi
mkdir -p "$(dirname "$SAIDA")"
NOVO="$(mktemp -d "$(dirname "$SAIDA")/.repo-apt.XXXXXX")"
TRAB="$(mktemp -d)"
limpar() { rm -rf "$NOVO" "$TRAB"; }
trap limpar EXIT

# ---------------------------------------------------------------- pool
declare -A VISTO
n=0; keyring=0
for f in "${DEBS[@]}"; do
    # shellcheck disable=SC2016  # ${Package} é do dpkg-deb, não do shell
    campos="$(dpkg-deb --show --showformat='${Package}\t${Version}\t${Architecture}\n' "$f" 2>/dev/null)" \
        || erro "$f não é um .deb válido"
    IFS=$'\t' read -r pac ver arq <<<"$campos"
    case "$arq" in all|"$ARQ") ;; *) erro "$f é de $arq; este repositório só tem $ARQ e all" ;; esac
    soma="$(sha256sum "$f" | cut -d' ' -f1)"
    chave_v="$pac $ver $arq"
    if [ -n "${VISTO[$chave_v]:-}" ]; then
        [ "${VISTO[$chave_v]}" = "$soma" ] && continue          # o mesmo arquivo em dois lugares de dist/
        erro "dois .deb diferentes para $pac $ver ($arq) — suba a versão em vez de trocar o conteúdo"
    fi
    VISTO[$chave_v]="$soma"
    case "$pac" in lib?*) letra="${pac:0:4}" ;; *) letra="${pac:0:1}" ;; esac
    destino="pool/main/$letra/$pac/${pac}_${ver#*:}_${arq}.deb"
    install -D -m 0644 "$f" "$NOVO/$destino"
    if [ "$pac" = gros-archive-keyring ]; then
        keyring=1
        # o .deb pode ter sobrado de uma montagem com outra chave: confere o que está dentro dele
        [ "$ASSINAR" = 0 ] || python3 "$CHAVE_PY" conferir-deb "$f" "$RAIZ" >/dev/null \
            || erro "$f leva aos sistemas uma chave que não é a fixada (mensagem acima)"
    fi
    n=$((n + 1))
done

# ---------------------------------------------------------------- índices
D="dists/$SUITE"
mkdir -p "$NOVO/$D/main/binary-$ARQ"
SEM_MD5=(-o APT::FTPArchive::MD5=false -o APT::FTPArchive::SHA1=false)
( cd "$NOVO" && apt-ftparchive -qq "${SEM_MD5[@]}" --arch "$ARQ" packages pool/main ) > "$NOVO/$D/main/binary-$ARQ/Packages"
( cd "$NOVO" && apt-ftparchive -qq --arch "$ARQ" contents pool/main ) > "$TRAB/Contents-$ARQ"
gzip -9n < "$TRAB/Contents-$ARQ" > "$NOVO/$D/main/Contents-$ARQ.gz"
gzip -9n < "$NOVO/$D/main/binary-$ARQ/Packages" > "$NOVO/$D/main/binary-$ARQ/Packages.gz"
xz -9 -T1 < "$NOVO/$D/main/binary-$ARQ/Packages" > "$NOVO/$D/main/binary-$ARQ/Packages.xz"
[ "$(grep -c '^Package: ' "$NOVO/$D/main/binary-$ARQ/Packages")" = "$n" ] || erro "o índice não tem os $n pacotes do pool"

# mesma versão com outro conteúdo: quem já instalou nunca recebe, e quem tem o índice velho leva "Hash Sum mismatch"
if [ -n "$PUBLICADO" ]; then
    if [ "$PUBLICADO" = conf ]; then
        PUBLICADO="$(ler apt endereco)"
        case "$PUBLICADO" in *CONTA-GITHUB*) erro "distro.conf [apt] endereco ainda é o provisório ($PUBLICADO)" ;; esac
    fi
    indice="${PUBLICADO%/}/dists/$SUITE/main/binary-$ARQ/Packages"
    antes="$TRAB/publicado"
    case "$PUBLICADO" in
        http://*|https://*)
            command -v curl >/dev/null || erro "falta o curl para --publicado"
            codigo="$(curl -sSL --retry 3 --max-time 120 -H 'Cache-Control: no-cache' -o "$antes" -w '%{http_code}' "$indice")" \
                || erro "não consegui ler $indice"
            case "$codigo" in
                200) ;;
                404) aviso "$indice não existe: primeira publicação, nada a comparar"; antes="" ;;
                *) erro "$indice respondeu HTTP $codigo: sem comparar com o publicado não monto" ;;
            esac ;;
        *) [ -f "$indice" ] || erro "não existe $indice"
           cp "$indice" "$antes" ;;
    esac
    if [ -n "$antes" ]; then
        grep -q '^Package: ' "$antes" || erro "$indice não é um índice de pacotes"
        tabela() {
            awk 'function sai() { if (p != "") print p, v, a, s; p = "" }
                 /^Package:/ {p=$2} /^Version:/ {v=$2} /^Architecture:/ {a=$2} /^SHA256:/ {s=$2} /^$/ {sai()} END {sai()}' "$1"
        }
        tabela "$antes" > "$TRAB/antes.txt"
        tabela "$NOVO/$D/main/binary-$ARQ/Packages" > "$TRAB/agora.txt"
        mudou="$(awk '{k = $1 " " $2 " " $3} NR == FNR {t[k] = $4; next} (k in t) && t[k] != $4 {printf "%s %s; ", $1, $2}' \
            "$TRAB/antes.txt" "$TRAB/agora.txt")"
        [ -z "$mudou" ] || erro "já publicado com a mesma versão e outro conteúdo — suba a versão (distro.conf [distro] versao): $mudou"
    fi
fi

# by-hash: o cliente baixa o índice pelo sha256 que o Release dele cita, então trocar o repositório
# no servidor no meio de um "apt update" não dá "Hash Sum mismatch"
# (o apt pede pelo hash mais forte que o Release lista: SHA512; os dois existem)
for idx in "$D/main/binary-$ARQ/Packages" "$D/main/binary-$ARQ/Packages.gz" "$D/main/binary-$ARQ/Packages.xz" "$D/main/Contents-$ARQ.gz"; do
    for h in SHA256 SHA512; do
        dir="$NOVO/$(dirname "$idx")/by-hash/$h"
        mkdir -p "$dir"
        soma="$("${h,,}sum" "$NOVO/$idx" | cut -d' ' -f1)"
        cp "$NOVO/$idx" "$dir/$soma"
    done
done

DATA=()     # sem SOURCE_DATE_EPOCH o apt-ftparchive põe a hora de agora
[ -n "${SOURCE_DATE_EPOCH:-}" ] && DATA=(-o APT::FTPArchive::Release::Date="$(LC_ALL=C date -u -d "@$SOURCE_DATE_EPOCH" '+%a, %d %b %Y %H:%M:%S UTC')")
( cd "$NOVO/$D" && apt-ftparchive -qq "${SEM_MD5[@]}" "${DATA[@]}" \
    -o APT::FTPArchive::Release::Origin="$NOME" \
    -o APT::FTPArchive::Release::Label="$NOME" \
    -o APT::FTPArchive::Release::Suite="$SUITE" \
    -o APT::FTPArchive::Release::Codename="$SUITE" \
    -o APT::FTPArchive::Release::Version="$VERSAO" \
    -o APT::FTPArchive::Release::Architectures="$ARQ" \
    -o APT::FTPArchive::Release::Components=main \
    -o APT::FTPArchive::Release::Acquire-By-Hash=yes \
    -o APT::FTPArchive::Release::Description="$NOME — pacotes gros-* para Ubuntu 26.04 ($SUITE)" \
    release . ) > "$TRAB/Release"
mv "$TRAB/Release" "$NOVO/$D/Release"

# ---------------------------------------------------------------- assinatura
if [ "$ASSINAR" = 1 ]; then
    gpg_assinar() {
        if [ -n "${GROS_APT_SENHA:-}" ]; then
            gpg --batch --yes --no-tty --pinentry-mode loopback --passphrase-fd 3 "$@" 3< <(printf '%s' "$GROS_APT_SENHA")
        else
            gpg --batch --yes --no-tty "$@"
        fi
    }
    opc=(--armor --digest-algo SHA512 --local-user "$GROS_APT_CHAVE")
    gpg_assinar "${opc[@]}" --clearsign -o "$NOVO/$D/InRelease" "$NOVO/$D/Release" \
        || erro "o gpg não assinou (chave com senha? defina GROS_APT_SENHA ou deixe o gpg-agent destravado)"
    gpg_assinar "${opc[@]}" --detach-sign -o "$NOVO/$D/Release.gpg" "$NOVO/$D/Release" || erro "o gpg não assinou Release.gpg"
    gpg --batch --armor --export-options export-minimal --export "$FPR" > "$NOVO/chave-publica.asc"

    # confere como o apt confere: gpgv com só a chave publicada, e com a que os sistemas instalados têm
    conferir() {
        local anel="$TRAB/anel-$1.gpg"
        gpg --batch --dearmor < "$2" > "$anel"
        gpgv --quiet --keyring "$anel" "$NOVO/$D/InRelease" 2>/dev/null &&
            gpgv --quiet --keyring "$anel" "$NOVO/$D/Release.gpg" "$NOVO/$D/Release" 2>/dev/null
    }
    conferir publicada "$NOVO/chave-publica.asc" || erro "a assinatura não confere com a própria chave"
    if [ -f "$PUBLICA" ]; then
        conferir instalada "$PUBLICA" || erro "o repositório foi assinado por $FPR, que NÃO está em $PUBLICA — os sistemas instalados recusariam"
    fi
    [ "$keyring" = 1 ] || aviso "não há gros-archive-keyring em $ORIGEM: o repositório não leva a chave aos sistemas (falta packages/gros-archive-keyring/chave-publica.asc)"
    assinado="assinado por $FPR"
else
    assinado="SEM ASSINATURA (laboratório: o cliente precisa de [trusted=yes])"
fi

date -u -Is > "$NOVO/.gros-repo-apt"
if [ -d "$SAIDA" ]; then
    VELHO="$(mktemp -d "$(dirname "$SAIDA")/.repo-apt-velho.XXXXXX")"
    mv "$SAIDA" "$VELHO/r" && mv "$NOVO" "$SAIDA" && rm -rf "$VELHO"
else
    mv "$NOVO" "$SAIDA"
fi
chmod 0755 "$SAIDA"
echo "repositório APT do $NOME em $SAIDA: $n pacotes, suite $SUITE/main ($ARQ + all), $assinado"
