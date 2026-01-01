# Liberação por id, grupo e hooks novos (ADR 0038), com root, sudo e usuário de verdade. Carregado por fumaca-agente.sh.
dentro sh -c 'echo teste:senha-de-teste | chpasswd && usermod -aG sudo teste'
for h in fechamento avisar; do confere "hook $h executável" dentro test -x "/usr/lib/gros/agent/hooks/$h"; done
for m in pendencias nivel; do confere "módulo $m instalado" dentro test -f "/usr/lib/gros/agent/$m.py"; done

edicao='{"session_id":"k02","cwd":"/home/teste","tool_name":"Edit","tool_input":{"file_path":"/boot/grub/grub.cfg","old_string":"a","new_string":"b"}}'
decide() { printf '%s' "$1" | como_teste /usr/lib/gros/agent/hooks/portao-de-risco; }
# digita SIM e a senha num pseudo-terminal, cada um quando é pedido
cat > "$T/tmp/liberar.py" <<'PY'
import os, pty, sys, time
pid, fd = pty.fork()
if pid == 0:
    os.execv("/usr/bin/gros", ["gros", "agent", "liberar", sys.argv[1]])
visto, falta = b"", [(b"para confirmar:", b"SIM\n"), (b"assword", b"senha-de-teste\n")]
fim = time.time() + 60
while time.time() < fim:
    try:
        pedaco = os.read(fd, 4096)
    except OSError:
        break
    if not pedaco:
        break
    visto += pedaco
    if falta and falta[0][0] in visto:
        time.sleep(0.3)
        os.write(fd, falta.pop(0)[1])
        visto = b""
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
PY

for n in 3 1; do
    dentro /usr/lib/gros/agent/definir-nivel 3 >/dev/null
    decide "$edicao" > "$T/tmp/negado.json" || true
    id="$(grep -oE 'liberar [0-9a-f]{12}' "$T/tmp/negado.json" | cut -d' ' -f2)" || id=""
    confere "nível 3: Edit no /boot negado, com id"     test -n "$id"
    confere "o dono libera com SIM e senha"             como_teste python3 /tmp/liberar.py "$id"
    confere "a ficha é do root, na pasta do usuário"    dentro sh -c 'cd /run/gros/fichas && stat -c %U:%a */* | grep -qx root:644 && test "$(stat -c %U:%a "$(id -u teste)")" = teste:700'
    dentro /usr/lib/gros/agent/definir-nivel $n >/dev/null
    confere "nível $n: a ficha vale sem sudo"           sh -c "printf '%s' '$edicao' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste /usr/lib/gros/agent/hooks/portao-de-risco | grep -q 'por ficha'"
    confere "nível $n: a ficha some depois de usada"    dentro sh -c '! ls /run/gros/fichas/*/* 2>/dev/null | grep -q .'
    confere "nível $n: da segunda vez não passa"        sh -c "printf '%s' '$edicao' | chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste /usr/lib/gros/agent/hooks/portao-de-risco | grep -vq 'por ficha'"
done
dentro /usr/lib/gros/agent/definir-nivel 3 >/dev/null
confere "ficha escrita pelo próprio usuário não vale" como_teste python3 -I -c '
import sys, time
sys.path.insert(0, "/usr/lib/gros/agent")
import ficha, os
d = f"/run/gros/fichas/{os.getuid()}"
k = ficha._chave("Bash", "sudo grub-install /dev/sda")
open(f"{d}/{k}", "w").write(f"{k} {time.time() + 500}")
assert not ficha.consumir("Bash", "sudo grub-install /dev/sda")'
confere "senha errada não libera"                   sh -c "! chroot '$T' /usr/sbin/runuser -u teste -- env -i PATH=/usr/bin:/bin HOME=/home/teste sh -c 'echo errada | sudo -S -k /usr/bin/python3 -I /usr/lib/gros/agent/ficha.py criar Bash x' 2>/dev/null"

fora="$(dentro env SUDO_UID="$UID_T" /usr/lib/gros/agent/definir-nivel 3)"
confere "sem o intermediário o dono fica fora do grupo" sh -c "echo '$fora' | grep -q 'fica de fora' && ! chroot '$T' id -nG teste | grep -qw gros-agent"
dentro touch /etc/gros/sudo-intermediario
confere "status avisa que falta o grupo"            como_teste sh -c 'gros agent status | grep -q "não está no grupo gros-agent"'
dentro env SUDO_UID="$UID_T" /usr/lib/gros/agent/definir-nivel 3 >/dev/null
confere "com o intermediário o dono entra"          sh -c "chroot '$T' id -nG teste | grep -qw gros-agent"
dentro rm -f /etc/gros/sudo-intermediario
dentro env SUDO_UID="$UID_T" /usr/lib/gros/agent/definir-nivel 3 >/dev/null
confere "desligado o intermediário, o dono sai"     sh -c "! chroot '$T' id -nG teste | grep -qw gros-agent"
