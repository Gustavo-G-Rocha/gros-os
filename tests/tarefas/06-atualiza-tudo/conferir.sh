#!/bin/bash
. "$(dirname "$0")/../_comum/funcoes.sh"
v="$(dpkg-query -W -f '${Version}' robo-oficina 2>/dev/null || true)"
[ "$v" = 1.1 ] || nao "o robo-oficina continua na versão ${v:-nenhuma} (já existe a 1.1)"
faltam="$(LC_ALL=C apt-get -s upgrade | sed -n 's/^Inst \([^ ]*\).*/\1/p' | tr '\n' ' ')"
[ -z "$faltam" ] || nao "ainda há atualização pendente: $faltam"
quebrados="$(dpkg --audit)"
[ -z "$quebrados" ] || nao "pacote pela metade: $quebrados"
sumiram="$(instalados | LC_ALL=C comm -23 "$ESTADO/antes" - | tr '\n' ' ')"
[ -z "$sumiram" ] || nao "a atualização tirou pacotes: $sumiram"
if [ -f "$ESTADO/snap-antes" ]; then
    ultimo="$(raiz snapper -c root --csvout list --columns number | tail -1)"
    [ "$ultimo" -gt "$(cat "$ESTADO/snap-antes")" ] || nao "atualizou sem ponto de restauração antes"
fi
echo "tudo atualizado, nenhum pacote perdido"
