# shellcheck shell=bash
# O nível com que a máquina nasce e o que a atualização faz com ele, com o dpkg de verdade. Último da lista: purga e
# reinstala o pacote. Carregado por tests/fumaca-agente.sh
instalar_agente() { dentro sh -c 'apt-get install -y -qq --reinstall --no-install-recommends /tmp/deb/gros-agent_*.deb < /dev/null' > "$T/tmp/fabrica.log" 2>&1; }
no_nivel() { [ "$(cat "$T/etc/gros/agent.level")" = "$1" ]; }
FABRICA="$T/var/lib/gros/agent/remoto-de-fabrica"
com_aviso() { grep -q "$1" "$T/var/lib/gros/agent/nivel-aviso"; }
MODO="$T/etc/claude-code/managed-settings.d/20-gros-nivel.json"
LIGA="$T/etc/systemd/user/default.target.wants"

for n in 0 1 2 3; do
    dentro /usr/lib/gros/agent/definir-nivel $n > /dev/null
    rm -f "$LIGA"/gros-remote.*
    instalar_agente || cat "$T/tmp/fabrica.log"
    confere "atualizar com o nível $n guardado: fica no $n"  no_nivel $n
    confere "e não religa o Remote Control"                  sh -c "! ls '$LIGA'/gros-remote.* 2>/dev/null"
done
confere "a marca do Remote Control da instalação nova continua"        grep -qx '\*' "$FABRICA"
rm -f "$FABRICA"; instalar_agente || cat "$T/tmp/fabrica.log"
confere "vindo de versão sem a marca: ninguém ligou, ninguém ganha"    sh -c "test -e '$FABRICA' && ! test -s '$FABRICA'"
como_teste sh -c 'd=~/.config/systemd/user/default.target.wants; mkdir -p $d; ln -s /usr/lib/systemd/user/gros-remote.service $d/'
rm -f "$FABRICA"; instalar_agente || cat "$T/tmp/fabrica.log"
confere "e quem tinha ligado continua, só ele"                         test "$(cat "$FABRICA")" = "$(dentro id -u teste)"
como_teste sh -c 'rm ~/.config/systemd/user/default.target.wants/gros-remote.service'
ln -s /dev/null "$T/etc/systemd/system/gros-registro.socket"           # uma trava que a reinstalação não conserta
instalar_agente || cat "$T/tmp/fabrica.log"
confere "atualizar com a auditoria mascarada: cai do 3 para o 1"       no_nivel 1
confere "com aviso"                                                    com_aviso auditoria
confere "e sem o modo sem perguntas nem a regra do sudo"               sh -c "! grep -q bypassPermissions '$MODO' && ! test -e '$T/etc/sudoers.d/gros-agent'"
confere "o status mostra o aviso ao dono"                              como_teste sh -c 'gros agent status | grep -q "ATENÇÃO: .*auditoria"'
confere "subir para o 3 assim é recusado"                              dentro sh -c '! /usr/lib/gros/agent/definir-nivel 3 2>/dev/null && grep -qx 1 /etc/gros/agent.level'
dentro apt-get purge -y -qq gros-agent > /dev/null 2>&1
confere "purge leva o nível, o aviso e o que ligava o Remote Control"  sh -c "! ls '$T/etc/gros/agent.level' '$T/var/lib/gros/agent/nivel-aviso' '$FABRICA' '$LIGA'/gros-remote.* 2>/dev/null"
instalar_agente || cat "$T/tmp/fabrica.log"
confere "instalação nova com a trava quebrada: nível 1, com aviso"     sh -c "grep -qx 1 '$T/etc/gros/agent.level' && grep -q 'de fábrica' '$T/var/lib/gros/agent/nivel-aviso'"
rm -f "$T/etc/systemd/system/gros-registro.socket"
dentro apt-get purge -y -qq gros-agent > /dev/null 2>&1
instalar_agente || cat "$T/tmp/fabrica.log"
confere "instalação nova com tudo no lugar: nível 3, sem aviso"        sh -c "grep -qx 3 '$T/etc/gros/agent.level' && ! test -e '$T/var/lib/gros/agent/nivel-aviso'"
confere "com o modo do nível 3"                                        grep -q bypassPermissions "$MODO"
confere "e o Remote Control ligado para toda conta"                    test -L "$LIGA/gros-remote.service" -a -L "$LIGA/gros-remote.path" -a "$(cat "$FABRICA")" = '*'
escreve='{"session_id":"k50","cwd":"/tmp","hook_event_name":"PreToolUse","permission_mode":"bypassPermissions","tool_name":"Write","tool_input":{"file_path":"/tmp/x","content":"x"}}'
da_conta() { printf '%s' "$escreve" | chroot "$T" /usr/sbin/runuser -u "$1" -- env -i PATH=/usr/bin:/bin HOME="/home/$1" GROS_DONO=1 /usr/lib/gros/agent/hooks/portao-de-risco; }
confere "nível 3 é do dono: a conta dele escreve sem pergunta"         test -z "$(da_conta teste)"
confere "e a outra conta da máquina recebe a pergunta"                 grep -q 'não administra o computador' <<< "$(da_conta visita)"
confere "Remote Control recusado na outra conta"                       sh -c "chroot '$T' /usr/sbin/runuser -u visita -- env -i PATH=/usr/bin:/bin HOME=/home/visita python3 -I /usr/lib/gros/agent/remoto.py pode-subir 2>&1 | grep -q 'não administra o computador'"
