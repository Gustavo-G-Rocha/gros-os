# ADR 0006 — Forja e laboratório no VirtualBox (plano B da 9.5.1)

- **Data:** 22/11/2026 · **Estado:** aceito (responde ao spike N da Fase 0)

## Contexto
O plano (9.5.1) previa a forja numa distro WSL2 com KVM aninhado. No PC A, em 22/11/2026:
- o WSL **não está instalado** (instalar pede administrador e reinício — ação do Gustavo);
- o Windows roda com o hipervisor ligado (Segurança Baseada em Virtualização), então o
  VirtualBox 7.2.8 já instalado funciona pela **API do Hyper-V (NEM)**, sem VT-x direto;
- o VirtualBox informa **"nested HW virtualization: no"**: KVM dentro de uma VM não existe aqui.

Spike N respondido: **KVM aninhado não funciona neste PC** (nem em WSL2 sem reconfigurar o Windows,
nem dentro do VirtualBox).

## Decisão
Plano B previsto no próprio 9.5.1: **VirtualBox no Windows**, em duas peças.

| Peça | O que é | Onde |
|---|---|---|
| **Forja** | VM `gros-forja`: imagem de nuvem oficial do Ubuntu 26.04 (sha256 conferido), cloud-init com usuário `gros` só por chave SSH do laboratório, 4 vCPU e 3 GB (`lab/lab.conf`), disco virtual de até 200 GB | `lab/vbox/forja.py` / `lab/vbox/forja.sh` |
| **Laboratório** | VMs de teste `gros-lab-*` criadas a partir dos perfis do `lab/lab.conf` (`a-normal`, `a-fraco`, `b-simulado`), direto no VirtualBox do Windows | `lab/vbox/vm.py`, `lab/vbox/testar-iso.py` |

- A ISO é montada **na forja** (Linux de verdade, root, debootstrap) e copiada para `D:\gros-lab\iso`.
- As VMs de teste rodam **no Windows**, sem aninhamento: cada uma com UEFI ou BIOS, Secure Boot
  com as chaves da Microsoft (`modifynvram enrollmssignatures`), e a `b-simulado` com o perfil de CPU
  **Intel Core i5-3570** (Ivy Bridge, sem AVX2 — a mesma geração do note B).
- O Claude dirige as VMs sem janela: capturas de tela (`screenshotpng`), teclado (scancodes US e ABNT2)
  e **um shell pela porta serial** (a entrada de diagnóstico da ISO, tecla D, põe console e login em ttyS0;
  o GRUB da ISO também aparece na serial quando ela existe).
- Tudo do laboratório mora em `D:\gros-lab` (fora do OneDrive e do repositório): discos `.vdi`, ISOs,
  chave SSH do laboratório, relatórios.

## Cota, vigia e noite (22/12/2026)
O guia de uso é `lab/LEIA-ME.md`; os números ficam em `lab/lab.conf`. Aqui, só o porquê:
- **A cota é cobrada pelo `vm.py`**, antes de criar e de ligar: soma a RAM e as vCPUs da forja e das `gros-lab-*` ligadas.
  As outras VMs do PC são do Gustavo: não entram na conta nem são tocadas. Teto de RAM de 8 GB; com `--noite`, 10 GB, o
  teto que o plano 9.5.2 dá ao laboratório no Windows.
- **O teto de CPU do VirtualBox (`cpuexecutioncap`) não funciona sob o Hyper-V**: uma VM em laço gastou o mesmo com teto 5 e
  com 100. No lugar dele, a soma das vCPUs não passa de metade das threads. A prioridade baixa funciona: a thread da vCPU
  cai de base 8 para 6.
- **Pausar é guardar em disco** (`savestate`): só assim a RAM volta para o Windows. Por isso o vigia retoma uma VM quando há
  o limite **mais a RAM dela**: com um número fixo (5 GB, por exemplo) uma VM de 4 GB voltaria e seria pausada de novo.
- **Temperatura:** o sensor do ACPI pede administrador, mas o contador de zona térmica do Windows não, e responde à carga
  neste PC (61 a 72 °C).
- **USB:** o VirtualBox não diz a classe do dispositivo; ela vem do Windows (`Win32_PnPEntity`, sem administrador). O que não dá
  para identificar é recusado. A liberação digitada é um cinto: quem escreve em `D:/gros-lab` conseguiria forjar o arquivo,
  mas a recusa por classe vale do mesmo jeito.
- **Noite:** vai do meio-dia ao meio-dia. Conta verde só com instalação e navegação verdes para a mesma ISO (pelo sha256); o
  que não existe ou foi pulado nunca é verde. Noite pulada, ou gasta com outra ISO, zera a conta já na manhã seguinte. Com
  mais de uma rodada na mesma noite, uma vermelha a deixa vermelha; já a pulada não testou nada, e a que rodou é que vale. A base dos casos é um snapshot tirado com a VM desligada.
- **Relatório:** verde pede prova que existe. O critério 2 pede ainda as seis instalações das ISOs atuais no histórico, e o 3 sai
  só do histórico, diga o que disser o `docs/portoes.md`. A linha F4 do quadro é opcional: a Fase 4 é medida por 4a a 4g.

## Isolamento (o que a forja enxerga)
A forja não monta nada do Windows: só rede NAT e o próprio disco virtual. O código entra nela por
`git push` (só o que está commitado — preserva bit de execução e links, que o NTFS perde). A chave SSH
é do laboratório (gerada para isso, não é credencial do Gustavo).

## Consequências
- Sem KVM aninhado, os testes de VM rodam no VirtualBox do Windows, que **é** acelerado (NEM).
  O vídeo das VMs é por software (VMSVGA, sem 3D): serve para fluxo e leveza; desempenho gráfico só
  no hardware real (Fase 8a), como o plano já dizia.
- RAM: forja com 3 GB + uma VM de teste de 4 GB por vez (cota de 8 GB do plano 9.5.2). Os perfis `a-normal` (6 GB) e
  `b-simulado` (8 GB) inteiros só com a forja congelada. Com a forja em 8 GB, o Windows ficou sem memória na
  madrugada de 23/11 e as vCPUs travavam por minutos ("soft lockup").
- `forja/preparar-forja.sh` (WSL2) continua valendo para quem tiver WSL2 com KVM; aqui não é usado.
- Se um dia o WSL2 for instalado, nada muda no repositório: os mesmos `make` rodam lá.

## Medido no laboratório (23/11/2026)
- Sob o Hyper-V (NEM), as VMs **não veem AVX nem AVX2** (nem a forja): `/proc/cpuinfo` do i5-10400 sem `avx`.
  Todo teste de VM aqui já é, portanto, um teste "sem AVX2" — mais rigoroso que o note B (Ivy Bridge tem AVX).
- O **perfil de CPU** do VirtualBox (`--cpu-profile "Intel Core i5-3570"`) **quebra o boot** sob o NEM: em UEFI
  o OVMF nem desenha a tela; em BIOS o GRUB entrega e o kernel trava calado. Com a CPU padrão, BIOS e UEFI dão
  boot. O `vm.py` ignora o perfil (aviso) a não ser com `GROS_LAB_PERFIL_CPU=1`.
- ISO Lite (82 s até o login na serial, ~110 s até o Plasma) em UEFI, UEFI + Secure Boot e BIOS.
- Vários agentes na mesma forja: `lab/vbox/forja.sh rodar` passa por uma fila (`forja/vaga.sh`, 2 por vez), e a suíte roda
  um processo por arquivo de teste (`tests/rodar.py`): 73 s com 4 vCPU, contra 140 a 300 s em série (22/12/2026).
