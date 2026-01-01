#!/bin/bash
# Mede a máquina em que a CI roda e escreve uma tabela em Markdown (workflow medir-runner.yml, ADR 0048). Só lê, menos
# um arquivo temporário de 1 GB para medir o disco. Como root o /dev/kvm abre mesmo sem regra do udev.
set -euo pipefail
kvm="$(python3 - <<'PY'
import fcntl, os
try:
    fd = os.open("/dev/kvm", os.O_RDWR | os.O_CLOEXEC)
except FileNotFoundError:
    print("não existe /dev/kvm")
except OSError as e:
    print("existe, mas não abre:", e.strerror)
else:
    try:
        api = fcntl.ioctl(fd, 0xAE00, 0)              # KVM_GET_API_VERSION
        os.close(fcntl.ioctl(fd, 0xAE01, 0))          # KVM_CREATE_VM: cria uma VM vazia e fecha
        print(f"funciona (API {api}, criou uma VM vazia)")
    except OSError as e:
        print("abre, mas não cria VM:", e.strerror)
PY
)"
t="$(mktemp -d "${GROS_MEDIR_DIR:-/var/tmp}/medir.XXXXXX")"
trap 'rm -rf "$t"' EXIT
t0="$(date +%s%N)"
dd if=/dev/zero of="$t/zeros" bs=1M count="${GROS_MEDIR_MB:-1024}" conv=fdatasync status=none
ms=$((($(date +%s%N) - t0) / 1000000 + 1))
echo "| Medida | Valor |"
echo "|---|---|"
echo "| Sistema | $(. /etc/os-release; echo "$PRETTY_NAME"), kernel $(uname -r) |"
echo "| CPU | $(nproc) × $(awk -F': ' '/^model name/ {print $2; exit}' /proc/cpuinfo) |"
echo "| AVX2 | $(grep -qw avx2 /proc/cpuinfo && echo sim || echo não) |"
echo "| Virtualização na CPU (vmx/svm) | $(grep -qwE 'vmx|svm' /proc/cpuinfo && echo sim || echo não) |"
echo "| KVM | $kvm |"
echo "| Memória | $(awk '/^MemTotal/ {printf "%.1f GB", $2 / 1048576}' /proc/meminfo) |"
echo "| Disco livre em / | $(df -BG --output=avail / | tail -n 1 | tr -dc 0-9) GB |"
echo "| Escrita em disco | $((${GROS_MEDIR_MB:-1024} * 1000 / ms)) MB/s |"
