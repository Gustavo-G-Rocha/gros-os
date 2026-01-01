# shellcheck shell=bash
# Gancho da etapa "vivo" (lido com "." por iso/construir.sh): "instalado não é rodando" (plano 1.3; ADR 0025).
# O postinst do metapacote pode rodar antes do pacote que traz o serviço (Recommends não têm ordem). Aqui, com tudo
# configurado, a tabela /usr/share/gros/servicos.tsv é reaplicada, e a montagem PARA se algo sobrar ligado.
log "serviços: reaplicando a tabela do gros-core"
dentro gros svc aplicar || { echo "gancho vivo-20: não consegui aplicar a tabela de serviços" >&2; return 1; }
dentro gros svc conferir || { echo "gancho vivo-20: a ISO sairia com serviço fora da tabela (lista acima)" >&2; return 1; }
# para achar serviço novo que nenhuma tabela decide: tudo o que sobe sozinho nesta edição
for _e in system global; do
    dentro systemctl "--$_e" list-unit-files --no-legend --state=enabled || true
done > "$TRAB/unidades-ligadas.txt"
unset _e
