#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
esquema="$(kreadconfig6 --file kdeglobals --group General --key ColorScheme)"
[ "$esquema" = GrosLight ] || nao "o esquema de cores é ${esquema:-nenhum}, não o claro do GROS"
# com a troca automática ligada, o Plasma volta sozinho para o escuro à noite
auto="$(kreadconfig6 --file kdeglobals --group KDE --key AutomaticLookAndFeel)"
[ "$auto" = false ] || nao "ficou claro só até anoitecer: a troca automática de tema continua ligada"
echo "tema claro aplicado e fixo"
