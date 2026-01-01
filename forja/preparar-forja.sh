#!/bin/bash
# Prepara a FORJA — o ambiente isolado onde o Claude constrói e testa o GROS (plano 9.5.1).
# Rode UMA vez, dentro da distro WSL2 "GROS-Forja" (ou de um Linux dedicado):
#
#     bash forja/preparar-forja.sh
#
# O que faz: instala as ferramentas de build e de laboratório, cria ~/gros-lab e responde ao
# spike N (KVM aninhado funciona?). NÃO instala o Claude Code e NÃO mexe em credencial nenhuma.
#
# ESTADO: escrito em 16/11/2026 e ainda NÃO executado num WSL2 de verdade — a primeira execução
# é o próprio teste. Se algo falhar, copie a saída para o Claude.
set -uo pipefail

ok()    { printf '  ok     %s\n' "$*"; }
aviso() { printf '  AVISO  %s\n' "$*"; }
falha() { printf '  FALHA  %s\n' "$*"; PROBLEMAS=$((PROBLEMAS + 1)); }
PROBLEMAS=0

echo ">> 1/4 Onde estou"
. /etc/os-release
ok "sistema: $PRETTY_NAME"
[ "${VERSION_CODENAME:-}" = resolute ] || aviso "a forja recomendada é Ubuntu 26.04 (aqui: ${VERSION_CODENAME:-?})"
if grep -qi microsoft /proc/version; then
    ok "rodando em WSL2"
    if ls /mnt/c >/dev/null 2>&1 && [ -n "$(ls -A /mnt/c 2>/dev/null)" ]; then
        falha "o C:\\ está visível em /mnt/c — a forja não pode enxergar o Windows. Aplique forja/wsl.conf e rode 'wsl --shutdown'."
    else
        ok "C:\\ não está montado"
    fi
    if command -v cmd.exe >/dev/null 2>&1 || command -v powershell.exe >/dev/null 2>&1; then
        falha "programas do Windows estão acessíveis (interop ligado). Aplique forja/wsl.conf."
    else
        ok "interop com o Windows desligado"
    fi
else
    ok "Linux nativo"
fi
[ -d /run/systemd/system ] && ok "systemd ativo" || falha "systemd não está ativo (em WSL: [boot] systemd=true no /etc/wsl.conf)"
[ "$(id -u)" != 0 ] && ok "usuário comum: $(id -un)" || aviso "rodando como root — crie um usuário comum para a forja"

echo ">> 2/4 Recursos"
ram_gb=$(awk '/MemTotal/ {printf "%.0f", $2/1048576}' /proc/meminfo)
[ "$ram_gb" -ge 7 ] && ok "RAM visível: ${ram_gb} GB" || aviso "RAM visível: ${ram_gb} GB (o plano prevê teto de 10 GB no .wslconfig)"
ok "threads: $(nproc)"
livre_gb=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc 0-9)
[ "$livre_gb" -ge 100 ] && ok "disco livre: ${livre_gb} GB" || aviso "disco livre: ${livre_gb} GB (o laboratório pede até 100 GB)"
grep -q ' avx2' /proc/cpuinfo && ok "CPU com AVX2" || aviso "CPU sem AVX2"

echo ">> 3/4 Ferramentas (pede a sua senha de sudo uma vez)"
PACOTES="git make python3 python3-pytest lintian fakeroot dpkg-dev debootstrap squashfs-tools xorriso
         qemu-system-x86 qemu-utils ovmf swtpm podman uidmap slirp4netns tmux jq curl ca-certificates"
if sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends $PACOTES; then
    ok "pacotes instalados"
else
    falha "não consegui instalar os pacotes (veja a mensagem do apt acima)"
fi
getent group kvm >/dev/null && sudo usermod -aG kvm "$(id -un)" && ok "usuário no grupo kvm (vale no próximo login)"

echo ">> 4/4 Spike N — virtualização aninhada"
if grep -qE ' (vmx|svm)( |$)' /proc/cpuinfo; then
    ok "a CPU expõe virtualização (vmx/svm)"
else
    falha "a CPU não expõe vmx/svm aqui: ligue a virtualização na BIOS e 'nestedVirtualization=true' no .wslconfig"
fi
if [ -e /dev/kvm ]; then
    ok "/dev/kvm existe"
    if command -v qemu-system-x86_64 >/dev/null 2>&1; then
        # sobe uma VM vazia por 3 s só para ver se o KVM aceita
        if sudo timeout 3 qemu-system-x86_64 -enable-kvm -machine q35 -m 256 -display none -serial none -monitor none 2>/tmp/gros-kvm.err; [ $? -eq 124 ]; then
            ok "KVM aninhado FUNCIONA (uma VM de teste subiu) — spike N: sim"
        else
            falha "o QEMU não conseguiu usar o KVM: $(head -2 /tmp/gros-kvm.err | tr '\n' ' ')"
        fi
    fi
else
    falha "/dev/kvm não existe — spike N: não. Plano B do plano mestre: note B como laboratório remoto por SSH."
fi

mkdir -p "$HOME"/gros-lab/{iso,imagens,vms,logs,relatorios}
[ -f "$HOME/gros-lab/lab.conf" ] || cp "$(dirname "$0")/../lab/lab.conf" "$HOME/gros-lab/lab.conf" 2>/dev/null || true
ok "laboratório em ~/gros-lab"

echo
if [ "$PROBLEMAS" -eq 0 ]; then
    echo "FORJA PRONTA. Próximo passo: instalar o Claude Code (https://code.claude.com/docs/en/setup.md),"
    echo "fazer login, abrir 'claude' dentro de ~/gros-os e dizer: continue do STATUS.md"
else
    echo "FORJA COM $PROBLEMAS PROBLEMA(S). Copie esta saída para o Claude."
    exit 1
fi
