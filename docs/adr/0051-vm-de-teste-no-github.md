# ADR 0051 — Os testes de VM também rodam nas máquinas do GitHub, em QEMU com KVM

- **Data:** 22/12/2026, com a montagem na própria máquina em 23/12/2026 · **Estado:** aceito
- Completa o ADR 0006 (forja e laboratório no VirtualBox), que continua valendo no PC A. Plano 9.5.2 e 9.5.3.

## Contexto
O PC A roda uma VM de teste por vez, e só quando sobra memória. Uns quinze pacotes entregaram roteiros que esperavam essa
fila. As máquinas do GitHub que a ponte já usa têm `/dev/kvm`: no repositório privado, 2 processadores e 8 GB; no público, que
é o de hoje, 4 processadores, 16 GB, 85 GB livres, 6 horas por trabalho e nenhuma cota de minutos.

## Decisão
1. **Um segundo vm.py, com a mesma linha de comando.** Os roteiros só falam com a VM por ela, então nenhum muda.
   `lab/qemu/vm.py` dirige o QEMU; `lab/vm_comum.py` tem o que é igual nos dois, inclusive a lista de subcomandos. O
   `roteiro.py` escolhe: VirtualBox no Windows, QEMU no Linux; `GROS_LAB_VM=vbox|qemu` manda.
2. **Sem KVM ele recusa.** Emulado, um boot leva 15 minutos e o resultado não vale como medida.
3. **Secure Boot de verdade:** OVMF com SMM e as variáveis que já trazem as chaves da Microsoft (`OVMF_VARS_4M.ms.fd`).
4. **`cpu = IvyBridge` vale aqui.** No PC A o perfil quebra o boot. No QEMU, o `b-simulado` é o teste do note B sem AVX2.
5. **A serial é um arquivo mais um cano (FIFO)**, não um socket: com `logfile`, o QEMU repete um byte no log quando quem
   escreveu desconecta, e a marca do fim do comando se perde. Custou uma falha falsa na primeira instalação.
6. **A ISO é montada na máquina que a testa** (`nuvem.py --montar`) e morre com ela. Ela leva programa que não podemos
   distribuir, e num repositório público qualquer release, artefato ou cache é público. Custa refazer a montagem em cada
   pedido; em troca, testa-se o commit, e não uma ISO velha. O caminho por release (`--iso`), com partes e sha256, ficou para
   repositório privado: a chave do workflow só existe nos passos que falam com o release, que não rodam nada do commit.
7. **Os relatórios voltam por um release de passagem**, que a ponte baixa e apaga. Se não conseguir baixar, ela não apaga
   e diz onde ficou. O release da ISO não é tocado.
8. **Um roteiro que falha não cala os outros** (`lab/qemu/lote.py --seguir`, sempre ligado com `--montar`). A VM instalada vira
   um snapshot, e cada roteiro parte dele. Só a instalação que não chegou ao fim segura os que dependem dela, e "pulado" conta
   como falha. O lote acaba 15 minutos antes da máquina: nas 6 horas o GitHub a derruba, e aí nada volta.
9. **O que compilamos sai do Ubuntu limpo**, num chroot. O gcc e as bibliotecas da máquina do GitHub são x86-64-v3 (regra 10).
10. **O `vm.py` ganhou `externo`**, o HD externo de mentira que o `testar-backup.py` tira e põe. Antes ele falava direto com o
    VirtualBox.
11. **O `forja/ponte.yml` não mudou.** A ponte que atende a forja o relê a cada pedido com o programa antigo na memória, e
   uma marca nova ali quebraria os pedidos de todo mundo. Os passos de VM entram pelo `ponte.py`.

## Medido (22/12/2026, ISO Lite de 5 GB, VM de 4 GB e 2 processadores)

| Caso | O roteiro | Minutos cobrados |
|---|---|---|
| boot em UEFI, UEFI com Secure Boot, BIOS e BIOS sem AVX2 | 95 a 117 s | 3 a 4 (8 com o servidor do Ubuntu lento) |
| instalação e conferência do sistema instalado | 11 a 12 min | com o rollback, 21 |
| rollback, três quebras | 5 min e meio | na mesma máquina da instalação |

Antes do roteiro vão 1 a 2 minutos de preparo e de baixar a ISO. A instalação em si são 7 minutos.

Cada caso cobra o minuto cheio da máquina. Para gastar menos:
- `na-nuvem.sh` para no primeiro roteiro que falha, e só apaga programas de fábrica da máquina quando falta disco (apagar
  todos levava 3 minutos, e o boot não precisa).
- As esperas acabam quando a VM desliga ou quando o boot para de vez (pânico do kernel, modo de emergência).
- `python forja/ponte.py guardar-preparo` agora guarda também os pacotes do QEMU. Sem isso eles vêm do servidor do Ubuntu,
  que levou de 20 segundos a 4 minutos. Alguém precisa rodar o comando uma vez.

## Limites
- A cota: um lote completo (três boots e uma instalação com rollback) cobra uns 32 minutos dos 2.000 do mês.
- 4 GB para a VM. Os perfis `a-normal` (6 GB) e `b-simulado` (8 GB) só com `--ram 4096`; a edição Full instalada precisa
  ser medida.
- Vídeo por software, como no VirtualBox. Desempenho gráfico só no hardware real.
- O processador da máquina varia (AMD EPYC ou Intel): tempo medido lá serve para comparar rodadas do mesmo lote, não para o
  `gros bench`.
- `desligar` sem `--forcar` aperta o botão de energia. Com alguém logado no Plasma, ele abre a tela de sair e a VM só apaga
  aos 2 minutos, à força, igual ao VirtualBox.
