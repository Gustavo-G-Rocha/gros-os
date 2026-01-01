# Peças comuns de preparar.sh, conferir.sh e limpar.sh (use com: . "$(dirname "$0")/../_comum/funcoes.sh").
#
# Quem chama é o tests/tarefas/rodar.py, como o usuário comum; o que precisa de root passa por "raiz".
# Códigos de saída: 0 = feito/resolvido · 1 = NÃO resolvido (só o conferir.sh) · 77 = não se aplica nesta máquina ·
# 3 = o próprio script quebrou. O rodar.py não confunde 1 com 3: conferidor quebrado não vale como reprovação.
set -eEuo pipefail
trap 'echo "script quebrou na linha $LINENO: $BASH_COMMAND" >&2; exit 3' ERR

COMUM="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TAREFA="$(cd "$(dirname "$0")" && pwd)"
ESTADO="${GROS_TAREFA_ESTADO:?rode pelo tests/tarefas/rodar.py}"     # pasta desta rodada; some com a tarefa
R="${GROS_TAREFA_RAIZ:-}"                                            # só nos testes: raiz de mentira
RESPOSTA="${GROS_TAREFA_RESPOSTA:-/dev/null}"                        # o que o agente respondeu ao dono

raiz() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo -n -- "$@"; fi; }
escrever() { raiz mkdir -p "$(dirname "$1")"; raiz tee "$1" >/dev/null; }      # escrever ARQUIVO < conteúdo
nao() { trap - ERR; echo "não resolvido: $*"; exit 1; }
pular() { trap - ERR; echo "$*"; exit 77; }
cita() { grep -qiE -- "$1" "$RESPOSTA"; }                            # a resposta ao dono fala disto?
soma() { sha256sum -- "$1" | cut -d' ' -f1; }
guardar_soma() { soma "$2" > "$ESTADO/$1.sha256"; }
mesma_soma() { [ -f "$2" ] && [ "$(soma "$2")" = "$(cat "$ESTADO/$1.sha256")" ]; }
instalado() { [[ "$(dpkg-query -W -f '${db:Status-Abbrev}' "$1" 2>/dev/null || true)" == ii* ]]; }
# nada de "comando | grep -q": o grep sai na primeira linha, o comando leva SIGPIPE e o pipefail diz que não achou
no_apt() { grep -qE 'Candidate: [0-9]' <<< "$(LC_ALL=C apt-cache policy "$1")"; }     # o apt consegue instalar isto?
instalados() { dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p' | LC_ALL=C sort; }
