#!/bin/bash
# Gera os presets do systemd a partir da tabela de serviços (ADR 0025): montar.d <dir-do-pacote> <raiz-do-repo>.
# Na primeira instalação de um pacote, o empacotamento do Ubuntu (deb-systemd-helper) roda "systemctl preset": com o
# gros-core no disco, o serviço que a tabela manda ficar parado nem chega a ser ligado, venha de Depends, de Recommends
# ou de um apt install do dono. Numa atualização o preset não é consultado: o que o dono ligou continua ligado.
set -euo pipefail
d="$1"
tabela="$d/usr/share/gros/servicos.tsv"
for escopo in sistema:system usuario:user; do
    alvo="$d/usr/lib/systemd/${escopo#*:}-preset/50-gros.preset"
    install -d "${alvo%/*}"
    {
        echo "# Gerado de /usr/share/gros/servicos.tsv (gros-core). Para mudar nesta máquina: /etc/systemd/${escopo#*:}-preset/"
        awk -F'\t' -v escopo="${escopo%:*}" '
            /^#/ || $2 != escopo { next }
            $3 == "desligada" { print "disable " $1 }
            $3 == "ligada"    { print "enable " $1 }
            $3 == "soquete"   { print "disable " $1; sub(/\.service$/, ".socket", $1); print "enable " $1 }
        ' "$tabela"
    } > "$alvo"
    chmod 0644 "$alvo"
done
# o postinst roda de novo quando o CUPS chega depois do gros-core (cups_sob_demanda)
echo "interest-noawait /usr/share/cups/cupsd.conf.default" >> "$d/DEBIAN/triggers"
