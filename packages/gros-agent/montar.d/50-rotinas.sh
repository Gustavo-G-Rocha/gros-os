#!/bin/bash
# Gancho de montagem do gros-agent, parte das rotinas (ADR 0012, §5): 50-rotinas.sh <dir-do-pacote> <raiz-do-repo>.
set -euo pipefail
d="$1"
r="$2"

# conta do gasto da IA: usada pelo mensageiro e pelo `gros agent status` (operar.py procura aqui também)
install -D -m 0644 "$r/agent/gasto.py" "$d/usr/lib/gros/rotinas/gasto.py"
# a conversa com a IA que conduz a atualização semanal
install -D -m 0644 "$r/agent/rotinas/_conduz.py" "$d/usr/lib/gros/rotinas/_conduz.py"
# parte comum dos testes de fumaça que rodam como o dono
install -D -m 0644 "$r/agent/rotinas/_como-dono.sh" "$d/usr/lib/gros/rotinas/_como-dono.sh"

# Quem não pode disparar o diagnóstico: o próprio diagnóstico (laço), a gravação de cada registro (iria uma por falha) e
# quem sai com erro no uso normal: o Remote Control, que o systemd religa a cada minuto sem rede ou com o login vencido (o
# `gros agent status` já diz que caiu), e as tarefas do gros-mcp (compilação que não passou: quem pediu lê o resultado).
# `OnFailure=` vazio num drop-in não apaga nada (dependência só acumula, systemd.unit(5)). O que tira é um arquivo com
# o MESMO nome do drop-in geral numa pasta mais específica, apontando para /dev/null.
sem_diagnostico() {   # sem_diagnostico <system|user> <unidade>
    install -d "$d/usr/lib/systemd/$1/$2.d"
    ln -sfn /dev/null "$d/usr/lib/systemd/$1/$2.d/50-gros-diagnostico.conf"
}
sem_diagnostico system gros-agent-diagnostico@.service
sem_diagnostico system gros-registro@.service
sem_diagnostico user gros-agent-diagnostico@.service
sem_diagnostico user gros-remote.service
sem_diagnostico user gros-tarefa-.service              # prefixo: toda gros-tarefa-<nome>.service

install -d "$d/usr/lib/systemd/system/timers.target.wants"
ln -sf ../gros-agent-revisao-da-distro.timer "$d/usr/lib/systemd/system/timers.target.wants/gros-agent-revisao-da-distro.timer"
