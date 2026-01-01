# Laboratório de VMs

Um comando só, no Windows: `python lab/gros-lab ...` (sem argumento, lista tudo). Discos, ISOs, relatórios e histórico ficam em
`D:/gros-lab`. O porquê das escolhas está no [ADR 0006](../docs/adr/0006-forja-e-laboratorio-no-virtualbox.md).

## Perfis (`lab/lab.conf`)

| Perfil | Tamanho | Quando usar |
|---|---|---|
| `a-fraco` | 2 vCPU, 4 GB, 64 GB, UEFI | o padrão, e prova a leveza |
| `a-normal` | 4 vCPU, 6 GB, 64 GB, UEFI | navegação nos níveis 2 e 3 |
| `b-simulado` | 4 vCPU, 8 GB, 128 GB, BIOS | imita o note B; só com o PC parado |

Ao lado da forja ligada só cabe a `a-fraco`, e só se o Windows tiver RAM livre. Para as outras, ou se faltar RAM, congele a forja:
`python lab/vbox/forja.py pausar "motivo"`, e depois `python lab/vbox/forja.py retomar`. Enquanto isso, quem usa o `forja.sh`
espera. Se uma noite morrer no meio e a forja ficar congelada, o `retomar` também resolve.

## O dia a dia

```
python lab/gros-lab vm criar a-fraco teste --iso D:/gros-lab/iso/X.iso   # recusa se passar da cota, com a conta
python lab/gros-lab vm ligar teste
python lab/gros-lab vm tela teste foto.png          # captura; para ver ao vivo: VirtualBox > Mostrar
python lab/gros-lab vm shell teste "gros doctor"    # pela serial, depois de entrar nela
python lab/gros-lab vm snapshot teste tirar limpo   # e "voltar limpo", que deixa a VM desligada
python lab/gros-lab vm pausar teste                 # devolve a RAM; "retomar" continua
python lab/gros-lab vm destruir teste
python lab/gros-lab iso testar D:/gros-lab/iso/X.iso --firmware bios     # instala, confere e anota no histórico
```

O `iso testar` refaz do zero a VM `iso-teste`, ou a do `--nome`: não aponte para uma que você queira guardar.

A serial da ISO só fala pela entrada de diagnóstico: tecla **D** no menu do GRUB.

## Sem gastar memória do PC

Os mesmos roteiros rodam em máquinas do GitHub, uma por caso, todas ao mesmo tempo:
`python lab/qemu/nuvem.py --iso ponte-iso-lite uefi sb bios instalar`. Como usar está no
[`forja/LEIA-ME.md`](../forja/LEIA-ME.md#testes-de-vm-no-github); o porquê, no
[ADR 0051](../docs/adr/0051-vm-de-teste-no-github.md). Lá a VM vê o AVX2 do processador, e o `b-simulado` não.

## Noite, vigia, limpeza e USB

- `noite` instala a ISO mais nova e roda os casos de `lab/noite.ini`; `noite estado` mostra quantas noites verdes seguidas há;
  `noite agendar` imprime o comando do Agendador de Tarefas, e quem cola é o Gustavo. Caso novo: um script em `lab/vbox/` e uma
  seção no `noite.ini`, que explica o contrato.
- `guarda` pausa VMs quando a RAM livre cai abaixo de 3 GB. A noite liga o vigia sozinha. De dia, ele pausa também a VM que
  você acabou de ligar, se ela deixar menos que isso livre.
- `limpar` só apaga acima da cota. Não apaga VM registrada no VirtualBox: a que sobrou de um teste sai com `vm destruir`.
- `usb liberar VID:PID` é do Gustavo, num terminal; depois, `usb anexar VM VID:PID`.
- `lab/vbox/medir.py` mede uma VM instalada (RAM parada, navegação, bench, RMW, compressão) e `lab/vbox/linha-de-base.py`
  monta o Kubuntu de fábrica para comparar. As metas e os números aceitos ficam em [docs/bench](../docs/bench/LEIA-ME.md).
- `lab/vbox/caso-fase1.py` é o portão da Fase 1: um Kubuntu vira GROS pelo `instalar.sh`. `lab/qemu/fase1.sh` faz tudo numa
  máquina do GitHub.
- `relatorio` gera o documento dos 10 critérios em `D:/gros-lab/relatorios/`.

## O que a VM não prova

Driver NVIDIA e Wayland na placa real, Wi-Fi, Bluetooth, suspensão, áudio, brilho, sensores, temperatura e desempenho gráfico. As VMs
daqui também não veem AVX nem AVX2, então passar aqui não diz nada sobre código que usa AVX.
