# Perfis Operador e Dev (ADR 0020), com o pacote instalado. Carregado por fumaca-agente.sh.
P=/var/lib/gros/agent/trabalho
dentro systemd-tmpfiles --create gros-agent.conf 2>/dev/null || true
confere "pasta do Operador é root:sudo 3770"        dentro sh -c "test \"\$(stat -c %U:%G:%a $P)\" = root:sudo:3770"
confere "administrador entra e escreve"             como_teste sh -c "cd $P && touch rascunho && rm rascunho"
dentro useradd -m -s /bin/bash visita
confere "outra conta não entra"                     sh -c "! chroot '$T' /usr/sbin/runuser -u visita -- ls $P 2>/dev/null"
dentro touch -d '40 days ago' $P/velho; dentro touch $P/novo
# o tmpfiles olha também o ctime, que nenhum programa volta no tempo: aqui só se prova que o recente fica
confere "a faxina de 30 dias não leva o recente"    dentro sh -c "systemd-tmpfiles --clean gros-agent.conf; test -e $P/novo"
confere "faxina marcada para 30 dias"               dentro sh -c "systemd-tmpfiles --cat-config gros-agent.conf | grep -q '^d $P 3770 root sudo 30d\$'"
dentro rm -f $P/velho $P/novo

apt='{"session_id":"k21","cwd":"/home/teste","tool_name":"Bash","tool_input":{"command":"sudo apt install -y htop"}}'
dentro /usr/lib/gros/agent/definir-nivel 3 >/dev/null
em() { printf '%s' "$apt" | como_teste env ${1:+CLAUDE_PROJECT_DIR="$1"} /usr/lib/gros/agent/hooks/portao-de-risco; }
confere "Dev: sudo negado no nível 3"               grep -q 'perfil Dev' <<< "$(em /home/teste)"
confere "sem CLAUDE_PROJECT_DIR é Dev"              grep -q 'perfil Dev' <<< "$(em '')"
confere "Operador: não cai na regra do Dev"         sh -c '! grep -q "perfil Dev"' <<< "$(em $P)"
confere "GROS_PASTA_OPERADOR não vale instalado"    sh -c "printf '%s' '$apt' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste CLAUDE_PROJECT_DIR=/home/teste GROS_PASTA_OPERADOR=/home/teste /usr/lib/gros/agent/hooks/portao-de-risco | grep -q 'perfil Dev'"

confere "conta nova nasce com o isolamento ligado"  dentro python3 -c 'import json; s = json.load(open("/home/visita/.claude/settings.json"))["sandbox"]; assert s["enabled"] and s["failIfUnavailable"]'
confere "o settings.json da conta é dela"           dentro sh -c 'test "$(stat -c %U /home/visita/.claude/settings.json)" = visita'
chroot "$T" rm -rf /home/teste/.claude
confere "conta antiga ganha no login"               como_teste sh -c '/usr/lib/gros/agent/padrao-dev --se-preciso && grep -q strictAllowlist ~/.claude/settings.json'
confere "padrao-dev recusa root"                    sh -c "! chroot '$T' /usr/lib/gros/agent/padrao-dev 2>/dev/null"
confere "autostart válido"                          dentro desktop-file-validate /etc/xdg/autostart/gros-agent-perfil.desktop
confere "os dois ajustes são JSON"                  dentro sh -c 'python3 -m json.tool /etc/skel/.claude/settings.json >/dev/null && python3 -m json.tool /usr/share/gros/agent/perfis/operador.json >/dev/null'
printf '#!/bin/sh\npwd; printf "[%%s]\\n" "$@"\n' > "$T/usr/bin/claude"; chmod 755 "$T/usr/bin/claude"
confere "gros claude abre na pasta, pedido inteiro" sh -c "chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste gros claude 'a \"b\" \$(id)' | tr '\n' ' ' | grep -qF '$P [--settings] [/usr/share/gros/agent/perfis/operador.json] [--] [a \"b\" \$(id)]'"
confere "conta sem sudo: gros claude explica"       sh -c "chroot '$T' /usr/sbin/runuser -u visita -- env -i PATH=/usr/bin:/bin HOME=/home/visita gros claude 2>&1 | grep -q 'grupo sudo'"
rm -f "$T/usr/bin/claude"
# a liberação da cerca (ADR 0020). O que o kernel faz com ela está em tests/perfis-claude-code.py
A=/etc/apparmor.d; EXTRA=$A/local/bwrap-userns-restrict
antigo() { printf '%s\n' '# GROS (ADR 0020): o isolamento do Claude Code cria um namespace dentro do bwrap, e o Ubuntu tira de quem roda dentro do' \
    '# bwrap a permissão de que ele precisa: sem esta linha nenhum comando do perfil Dev roda. Ela deixa os filhos do bwrap no' \
    '# perfil do próprio bwrap. O preço: qualquer programa seu consegue, pelo bwrap, o que essa restrição do Ubuntu evita.' \
    '# Para desligar, deixe este arquivo vazio (apagado, ele volta na próxima atualização) e rode:' \
    '#   sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict' 'priority=10 allow ix /**,'; }
dentro apt-get install -y -qq --no-install-recommends apparmor > "$T/tmp/aa.log" 2>&1 || cat "$T/tmp/aa.log"
confere "instalar não mexe no bwrap de todo mundo"  dentro sh -c "! test -e $EXTRA"
confere "o AppArmor do 26.04 aceita o perfil"       dentro apparmor_parser -Q -K $A/gros-claude
confere "e o acha entre os do sistema"              sh -c "chroot '$T' apparmor_parser -N $A | grep -qx gros-claude"
antigo > "$T$EXTRA"
confere "atualizar tira a liberação antiga"         dentro sh -c "dpkg-reconfigure gros-agent && ! test -e $EXTRA && test -e $A/local/README"
{ antigo; echo '# meu'; } > "$T$EXTRA"
confere "e deixa a que o dono editou"               dentro sh -c "dpkg-reconfigure gros-agent && grep -qx '# meu' $EXTRA"
rm -f "$T$EXTRA"
