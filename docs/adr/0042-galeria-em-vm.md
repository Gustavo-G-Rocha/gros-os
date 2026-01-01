# ADR 0042 — Galeria tirada em VM e comparação com a aprovada

**Data:** 22/12/2026 · **Estado:** aceito; falta a primeira rodada numa VM de verdade

## Contexto
O portão da Fase 2 é o Gustavo aprovar as telas nos dois temas (plano 6.8). A galeria do `make galeria` (ADR 0008)
mostra peças soltas num chroot: não prova painel, programas, bloqueio nem diálogos.

## Decisão
- **`lab/vbox/galeria.py`** entra numa VM instalada como uma pessoa (senha no SDDM), aplica cada tema com `gros theme` e
  fotografa 22 telas por tema. O instalador vem de uma segunda VM, na sessão ao vivo, com a primeira desligada.
- **`theme/comparar.py`** compara duas pastas de telas e desenha a diferença. Os dois rodam no Windows só com a
  biblioteca padrão (`theme/imagem.py` lê e escreve o PNG).

| Ponto | Escolha | Por quê |
|---|---|---|
| Achar e arrumar a janela | script do KWin pelo D-Bus (`galeria_convidado.py`) | no Wayland nenhum programa de fora vê as janelas; aberto sempre no mesmo lugar, dá para comparar |
| Saber que desenhou | duas fotos seguidas iguais, mais de 1% diferente da área de trabalho vazia, e mais de 12 cores na janela | tempo fixo não serve: o Gazebo leva um minuto, e janela em branco também fica parada |
| Relógio | parado em 10:10 de 15/01/2027, e mascarado | a data sai no login e no bloqueio |
| Tolerância | 2 níveis por canal e 60 pixels | duas VMs diferentes (UEFI e BIOS, 23/11/2026) deram a mesma área de trabalho, fora os 70 a 220 pixels do relógio. Um cursor de texto tem menos de 60; um ícone de 16 px tem mais |
| Teto de 300 KB | cópia sem perda se couber; senão, menos níveis por canal | paleta depende da tela inteira: um botão que muda mudaria a cor do resto. O arredondamento tem erro fixo, que o comparador desconta |
| GTK 3 e GTK 4 | o mostruário do próprio GTK (`gtk3-widget-factory`), instalado só na VM | a Lite não traz programa GTK 4 |

## Tela aprovada
- **O que é:** a imagem numa pasta `docs/evidencias/galeria-vm/<edição>-AAAA-MM-DD/`, com a data em que o Gustavo respondeu
  "aprovado". Enquanto não houver pasta, não há base, e nada é comparado. O roteiro se recusa a gravar ali.
- **Quem troca:** só o Gustavo decide. A sessão principal copia a pasta inteira da galeria (com o `telas.json`, que leva
  as máscaras) para a data nova, apaga a anterior da mesma edição (o git guarda) e cita a resposta dele no commit. Tela com
  "muda X" não entra pela metade: conserta, tira de novo e pergunta de novo só por ela.
- **Quando compara:** em toda mudança de tema (token, `theme/`, painel, widget), e na noite do k09, com `--comparar`. Mudança
  que acusa tela vai para o Gustavo com a imagem da diferença; a base não se ajusta sozinha.

## Como foi provado
- `tests/test_galeria_vm.py`: o roteiro inteiro contra uma VM falsa e o comparador com imagens de teste.
- Comparador nas capturas de VM de 23/11/2026: três firmwares, só o relógio difere, e a máscara cobre.
- `tests/galeria-kwin.sh` (root, chroot): o `galeria_convidado.py` contra o KWin e o plasmashell do 26.04. Na rodada de
  22/12/2026 ele achou as janelas do Konsole, do kdialog e do GTK 3 e disparou o widget do agente. Falhou em dois pontos: o
  tamanho pedido ainda não valia na hora da leitura (corrigido, sem nova rodada) e o `gtk4-widget-factory` aborta no chroot,
  causa não apurada.

## O que isto não prova
- GRUB, Plymouth, login em outra resolução, 3D com placa de vídeo e troca automática dia/noite (k38).
- Diferença de até 2 níveis por canal passa. As máscaras de RViz, Gazebo e bloqueio foram estimadas pelo layout: conferir na
  primeira rodada (a imagem da diferença mostra a máscara em cinza).
- No perfil Claude do Konsole o texto é de exemplo: o Claude Code pede login.
