# shellcheck shell=bash
# Montagens do teste de contrato e da integração com o Claude Code (lido com "."; ADR 0021). Precisa de root.

# dev_proprio RAIZ: /dev novo, sem nenhum disco (nunca o --bind do /dev da máquina)
dev_proprio() {
    local r="$1" n
    mount -t tmpfs -o mode=755,nosuid,size=4m tmpfs "$r/dev"
    while read -r n maior menor; do
        mknod -m 666 "$r/dev/$n" c "$maior" "$menor"
    done <<'NOS'
null 1 3
zero 1 5
full 1 7
random 1 8
urandom 1 9
tty 5 0
NOS
    mkdir "$r/dev/pts" "$r/dev/shm"
    mount -t devpts -o newinstance,ptmxmode=666,mode=620 devpts "$r/dev/pts"
    mount -t tmpfs -o mode=1777,nosuid,nodev tmpfs "$r/dev/shm"
    ln -s pts/ptmx "$r/dev/ptmx"
    ln -s /proc/self/fd "$r/dev/fd"
    for n in "stdin 0" "stdout 1" "stderr 2"; do ln -s "/proc/self/fd/${n#* }" "$r/dev/${n% *}"; done
}
