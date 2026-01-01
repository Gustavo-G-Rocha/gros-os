# k43-vm-no-github: Os roteiros de VM rodam também nas máquinas do GitHub (QEMU com KVM), vários ao mesmo tempo

- Prioridade 1 · uso da forja: nenhum · prova em VM: sim (em QEMU, no GitHub)
- Depende de: nada nesta lista
- Arquivos principais: lab/qemu/vm.py e lab/qemu/na-nuvem.sh (novos); lab/vbox/roteiro.py (só a escolha do vm.py); forja/ponte.py e forja/ponte.yml (trazer arquivo e apagar a passagem); tests/test_lab_qemu.py (novo); docs/adr/0051-vm-de-teste-no-github.md (novo)
- Lacunas que fecha: laboratorio-e-testes/9.5-vm-em-paralelo

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k43 -b wp/k43-vm-no-github noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, forja/LEIA-ME.md (seção da ponte), o ADR 0006 e o plano (docs/PLANO_MESTRE_GROS.md) 9.5 e 9.7. Sem push fora da ponte; não edite STATUS.md nem o plano: entregue um parágrafo para o STATUS. ADR: 0051.

CONTEXTO. Hoje só a sessão principal roda VM, uma por vez, no VirtualBox do PC A, e quase nunca sobra memória. Uns quinze pacotes entregam roteiro que espera essa fila. As máquinas do GitHub têm 2 vCPU, 8 GB e /dev/kvm. Todo roteiro (testar-iso.py, instalar-iso.py, testar-rollback.py e os caso-*.py dos ramos k12, k22, k29, k37 e k38) só fala com a VM pela linha de comando de lab/vbox/vm.py, chamada por `vm()` em lab/vbox/roteiro.py.

1. lab/qemu/vm.py com os mesmos subcomandos, opções, saídas e códigos do lab/vbox/vm.py. QEMU q35 com KVM; sem /dev/kvm, recusa e diz por quê. UEFI (OVMF), UEFI com Secure Boot de verdade (as variáveis com as chaves da Microsoft que vêm no pacote ovmf) e BIOS; perfis do lab/lab.conf, com `cpu = IvyBridge` valendo aqui (sem AVX2). Disco qcow2 em arquivo dentro de GROS_LAB/vms/<nome>/, nunca dispositivo real. Serial num log e num canal de entrada, tela e teclado pelo QMP (PNG, combinações, texto em US e ABNT2), mouse em coordenada absoluta. A tela tem de sair em 1280x800, porque o instalar-iso.py clica por posição. O que for igual nos dois programas vira módulo comum, se isso não mudar nada no VirtualBox.
2. roteiro.py escolhe o vm.py: VirtualBox no Windows, QEMU no Linux, e GROS_LAB_VM=vbox|qemu manda. Nenhum roteiro muda por causa disso.
3. lab/qemu/na-nuvem.sh roda na máquina do GitHub: abre espaço (os SDKs que vêm nela passam de 30 GB), instala o QEMU, baixa a ISO de um release privado deste repositório (as partes `.parteNN` juntas, sha256 conferido), roda os roteiros pedidos em ordem na mesma VM (instalar e depois o rollback) e junta relatório, capturas e log da serial num arquivo só. Disco e memória que não dão são erro claro no começo, não no meio.
4. Um comando no Windows dispara vários casos ao mesmo tempo, cada um numa máquina, espera, traz os relatórios para D:/gros-lab/relatorios e apaga o release de passagem. Aproveite `forja/ponte.py rodar … --traz`; a chave de leitura do próprio workflow só entra no passo que baixa a ISO.
5. ECONOMIA. A cota é de 2.000 minutos por mês para tudo: meça quantos minutos custam o boot, a instalação e o rollback, escreva no ADR e deixe o roteiro parar assim que o resultado estiver decidido.
6. Se a ISO tiver defeito de verdade, relate com captura e log; não conserte a ISO aqui.

## Prova

pytest com um QMP de mentira para tela, tecla, texto e clique, e o contrato entre os dois vm.py (mesmos subcomandos e opções) conferido por teste. No GitHub, com a ISO Lite do release: testar-iso.py em uefi, uefi com `--secureboot` e bios, em três máquinas ao mesmo tempo; instalar-iso.py em uefi, reinício no disco e testar-rollback.py na mesma VM. Os relatórios e as capturas chegam ao PC, e nada sobra no GitHub.
