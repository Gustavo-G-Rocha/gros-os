# shellcheck shell=bash
# Gancho da etapa "repos" (lido com "." por iso/construir.sh): repositórios de fornecedor (ADR 0007).
#
# Instala no sistema da ISO o MESMO gros-repos que o sistema instalado recebe (dist/gros-repos_*.deb):
# ROS 2, Claude Code, Claude Desktop, Firefox (Mozilla) e VS Code, em deb822, com as chaves que vêm no
# pacote. Antes de o apt confiar em qualquer uma, confere a impressão digital de cada chave contra a
# constante documentada; se uma não bater, a montagem PARA.
#
# Este gancho é a ÚNICA fonte dos repositórios de fornecedor na ISO (a etapa "repos" do construir.sh não
# escreve mais a fonte provisória do ROS). Uma ros2.list de árvore antiga ainda é apagada: duas definições
# do mesmo repositório com chaves em arquivos diferentes fazem o apt recusar todas as fontes
# ("Conflicting values set for option Signed-By").
#
# Variáveis e funções do construir.sh: R, REPO, SEM_FORNECEDOR, dentro, log.

[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0

gancho_deb="$(find "$REPO/dist" -maxdepth 1 -name 'gros-repos_*_all.deb' | sort -V | tail -n 1)"
[ -n "$gancho_deb" ] || { echo "gancho repos-10: falta dist/gros-repos_*_all.deb — rode 'make deb' antes" >&2; exit 1; }
log "repos: fornecedores pelo gros-repos ($(basename "$gancho_deb"))"

rm -f "$R/etc/apt/sources.list.d/ros2.list" "$R/usr/share/keyrings/ros-archive-keyring.gpg"
cp "$gancho_deb" "$R/tmp/gros-repos.deb"
dentro apt-get install -y -q --no-install-recommends /tmp/gros-repos.deb      # o apt traz o gpg, que não está na base
rm -f "$R/tmp/gros-repos.deb"

# conferência explícita (o postinst já recusa ligar repositório com chave que não bate; aqui a montagem para)
dentro /usr/lib/gros/repos/fontes verificar || { echo "gancho repos-10: chave de fornecedor com impressão digital inesperada" >&2; exit 1; }
# na ISO não há fonte de fornecedor de outra origem: todos os do gros-repos têm de estar ligados
dentro /usr/lib/gros/repos/fontes estado --todos-ligados || { echo "gancho repos-10: repositório de fornecedor desligado" >&2; exit 1; }
dentro apt-get update -q
unset gancho_deb
