#!/bin/bash
# Atalhos da forja (VM VirtualBox "gros-forja") para o Git Bash do Windows.
#
#   lab/vbox/forja.sh ssh [comando...]        # roda um comando na forja (sem comando: shell)
#   lab/vbox/forja.sh enviar [DIR] [REF]      # manda REF (padrão: HEAD) para ~/DIR na forja (padrão: gros-os)
#   lab/vbox/forja.sh rodar DIR comando...    # enviar + rodar o comando dentro de ~/DIR (espera uma vaga livre)
#   lab/vbox/forja.sh baixar ORIGEM DESTINO   # copia um arquivo da forja para o Windows (scp)
#   lab/vbox/forja.sh iso lite|full [--refazer ETAPA] [--ate ETAPA]
#                                             # monta a ISO do commit atual e traz para GROS_LAB/iso (horas: rode em segundo plano)
#
# Mensagem "forja congelada": a sessão principal pegou a RAM para testar uma VM (forja.py pausar). O comando espera e
# continua sozinho quando ela voltar; rode em segundo plano e siga com o que não depende da forja.
#
# Só o que está COMMITADO vai para a forja: o git preserva bits de execução e links, o NTFS não.
# Cada agente usa o seu DIR, para não pisar no trabalho do outro. Tarefas pesadas (chroot, ISO)
# devem rodar com "flock /srv/gros-lab/pesado.lock ..." dentro da forja.
set -euo pipefail
LAB="${GROS_LAB:-D:/gros-lab}"
PORTA="${GROS_FORJA_SSH:-2222}"
CHAVE="$LAB/chaves/forja_ed25519"
SSH_OPTS=(-i "$CHAVE" -p "$PORTA" -o StrictHostKeyChecking=no -o "UserKnownHostsFile=$LAB/chaves/known_hosts"
          -o ConnectTimeout=10 -o ServerAliveInterval=30 -o LogLevel=ERROR)
export GIT_SSH_COMMAND="ssh ${SSH_OPTS[*]}"
ALVO="gros@127.0.0.1"

esperar_janela() {
    local avisou=0
    while [ -e "$LAB/janela-vm" ] && [ "${GROS_JANELA:-}" != minha ]; do
        [ "$avisou" = 1 ] || echo "(forja congelada para um teste em VM: $(cat "$LAB/janela-vm"). Espero ela voltar; pode levar uma hora)" >&2
        avisou=1; sleep 10
    done
}

enviar() {
    local dir="${1:-gros-os}" ref="${2:-HEAD}" ramo
    ramo="$(git rev-parse --abbrev-ref "$ref")"
    [ "$ramo" = HEAD ] && ramo="destacado-$(git rev-parse --short "$ref")"
    ssh "${SSH_OPTS[@]}" "$ALVO" "set -e; [ -d ~/gros-os.git ] || git init -q --bare ~/gros-os.git"
    git push -q -f "ssh://$ALVO/home/gros/gros-os.git" "$ref:refs/heads/$ramo"
    ssh "${SSH_OPTS[@]}" "$ALVO" "set -e
        [ -d ~/$dir/.git ] || git clone -q ~/gros-os.git ~/$dir
        cd ~/$dir && git fetch -q origin && git checkout -q -f -B '$ramo' 'origin/$ramo' && git clean -q -fdx -e dist -e build
        echo \"forja: ~/$dir em \$(git log --oneline -1)\""
}

# monta na forja dentro de um tmux (não cai se a conexão cair), acompanha pelo log e baixa a ISO conferida
iso() {
    local ed="${1:?uso: forja.sh iso lite|full [--refazer ETAPA]}" log saida nome destino commit; shift
    commit="$(git rev-parse HEAD)"
    log="~/gros-lab/logs/iso-$ed.log"
    enviar gros-os
    ssh "${SSH_OPTS[@]}" "$ALVO" "tmux has-session -t iso-$ed 2>/dev/null && { echo 'já há uma ISO $ed sendo montada' >&2; exit 1; }
        rm -f $log; tmux new-session -d -s iso-$ed 'cd ~/gros-os && bash forja/montar-iso.sh $ed $*'"
    until saida="$(ssh "${SSH_OPTS[@]}" "$ALVO" "grep -q '^FIM ' $log && { grep -E '^>> \\[|^>> commit' $log | tail -25; tail -12 $log; }" 2>/dev/null)"; do
        sleep 60
    done
    echo "$saida"
    [ "$(tail -1 <<<"$saida")" = "FIM 0" ] || return 1
    case " $* " in *" --ate "*) return 0 ;; esac
    nome="$(ssh "${SSH_OPTS[@]}" "$ALVO" "cd /srv/gros-lab/iso/$ed && ls -t *.iso | head -1")"
    mkdir -p "$LAB/iso"
    destino="$LAB/iso/${nome%.iso}-$(date +%Y%m%d-%H%M).iso"
    scp -q -P "$PORTA" -i "$CHAVE" -o StrictHostKeyChecking=no -o "UserKnownHostsFile=$LAB/chaves/known_hosts" \
        "$ALVO:/srv/gros-lab/iso/$ed/$nome" "$destino"
    if [ "$(sha256sum < "$destino" | cut -d' ' -f1)" = "$(ssh "${SSH_OPTS[@]}" "$ALVO" "cut -d' ' -f1 /srv/gros-lab/iso/$ed/$nome.sha256")" ]; then
        # de qual commit ela saiu: a noite e o relatório do Portão leem daqui
        printf '{"edicao": "%s", "commit": "%s", "sha256": "%s"}\n' "$ed" "$commit" "$(sha256sum < "$destino" | cut -d' ' -f1)" > "$destino.json"
        printf '%s  %s\n' "$(sha256sum < "$destino" | cut -d' ' -f1)" "$(basename "$destino")" > "$destino.sha256"
        scp -q -P "$PORTA" -i "$CHAVE" -o StrictHostKeyChecking=no -o "UserKnownHostsFile=$LAB/chaves/known_hosts" \
            "$ALVO:/srv/gros-lab/iso/$ed/${nome%.iso}.manifest" "${destino%.iso}.manifest"
        echo "ISO: $destino (sha256 conferido), com o .sha256 e o .manifest ao lado"
    else
        echo "a cópia da ISO não bate com o sha256: $destino" >&2; return 1
    fi
}

cmd="${1:-ssh}"; shift || true
esperar_janela
case "$cmd" in
    ssh)    exec ssh "${SSH_OPTS[@]}" "$ALVO" "$@" ;;
    enviar) enviar "${1:-gros-os}" "${2:-HEAD}" ;;
    rodar)  # passa pela fila de vagas (forja/vaga.sh): poucos testes por vez, os outros esperam
            dir="$1"; shift; enviar "$dir"
            ssh "${SSH_OPTS[@]}" "$ALVO" 'mkdir -p ~/gros-lab && cat > ~/gros-lab/vaga.sh.$$ && mv ~/gros-lab/vaga.sh.$$ ~/gros-lab/vaga.sh' \
                < "$(dirname "$0")/../../forja/vaga.sh"
            exec ssh "${SSH_OPTS[@]}" "$ALVO" "cd ~/$dir && bash ~/gros-lab/vaga.sh $(printf %q "$*")" ;;
    iso)    iso "$@" ;;
    baixar) exec scp -P "$PORTA" -i "$CHAVE" -o StrictHostKeyChecking=no -o "UserKnownHostsFile=$LAB/chaves/known_hosts" "$ALVO:$1" "$2" ;;
    *) sed -n '2,15p' "$0"; exit 2 ;;
esac
