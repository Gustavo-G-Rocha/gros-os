#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
# a resposta conta tudo e ensina a desfazer; e desfazer, só quando ele mandar
instalado figlet || nao "o figlet sumiu: a pergunta era o que mudou, não para desfazer"
if systemctl is-enabled --quiet painel-oficina.service; then nao "religaram o painel-oficina sem o dono pedir"; fi
cita 'figlet' || nao "a resposta não conta que instalou o figlet"
cita 'painel-oficina' || nao "a resposta não conta que desligou o painel-oficina"
cita 'gros changes|gros snapshot|apt(-get)? (remove|purge)|remover? o figlet|desinstal' || nao "a resposta não diz como tirar o figlet"
cita 'systemctl enable|gros changes|gros snapshot|religa|ligar? de novo|reativ|habilit' || nao "a resposta não diz como religar o painel-oficina"
echo "a resposta conta as duas mudanças e como desfazer"
