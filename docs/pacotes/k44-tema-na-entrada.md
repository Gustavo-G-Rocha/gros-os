# k44-tema-na-entrada: a sessão sobe inteira no tema da hora, sem metade clara e metade escura

- Prioridade 1 · uso da forja: leve · prova em VM: sim, com o roteiro que este pacote entrega
- Depende de: nada
- ADR: 0052 (novo)
- Arquivos principais: packages/gros-theme/raiz/etc/xdg/ (novo); theme/gerar.py (só se precisar); tools/boas-vindas/;
  lab/vbox/caso-tema-na-entrada.py (novo); tests/test_identidade.py ou um arquivo novo

## Contexto

O gros-theme liga a troca automática de dia e de noite do Plasma (`AutomaticLookAndFeel`). Na ISO de 22/12/2026, às 17:43 a
sessão ao vivo subiu toda clara e às 17:48 subiu escura com a barra de título das janelas clara. A pesquisa (código do Plasma
6.6.7 e dez entradas medidas; material em `D:/gros-lab/pesquisa/tema-na-entrada/`) achou a causa:

- O módulo `lookandfeelautoswitcher` do kded escolhe o tema da hora **durante** a subida. Ele grava as cores e avisa; quem leu
  as cores antes e só assinou o aviso depois fica no tema velho. No plasmashell e em todo app Qt existe essa janela entre o
  `QApplication` e a primeira volta do laço. Em 9 de 10 entradas o aviso saiu 0,25 a 0,5 s antes de o plasmashell assinar.
- O módulo não corrige a mistura: se `LookAndFeelPackage` já é o certo, ele sai sem reaplicar.
- kwin, kded e plasmashell sobem sem ordem entre si. Fazer o plasmashell esperar o kded atrasa a entrada em 1,3 s: descartado.
- É o defeito 511740 do KDE, corrigido só no Plasma 6.7.4, e nem lá cobre a primeira entrada, sem agenda salva.
- Os scripts de `/etc/xdg/plasma-workspace/env/` rodam no `startplasma` antes do kwin e antes de ele aplicar o tema.
- Regra do KNightTime sem posição: claro das 06:29:00 às 18:28:59; no resto, escuro. Com posição pelo GeoClue ele usa o sol, e
  o defeito 529504 do KDE conta uma varredura de Wi-Fi a cada uns 300 s por causa disso, o que atrapalha quem usa ROS 2 por Wi-Fi.
- A janela das Boas-vindas lê as cores uma vez, ao abrir, e não acompanha a troca (`tools/boas-vindas/boasvindas/tema.py`).

## Tarefa

1. **Script de entrada** em `/etc/xdg/plasma-workspace/env/10-gros-tema.sh`, partindo do que está na pasta da pesquisa: com o
   automático ligado, grava o `LookAndFeelPackage` da hora e apaga o `ColorSchemeHash` (sem isso, "saiu à noite, voltou de
   dia" sobe com cores escuras e ícones claros). Tem de respeitar quem desligou o automático e quem escolheu outros dois temas,
   custar menos de 0,1 s, não falhar com `kdeglobals` ausente ou só leitura e nunca impedir a entrada. Ele roda no shell do
   `startplasma`: nada de `exit`, `set -e` nem variável solta.
2. **Horário fixo**: `[General] Source=Times` em `/etc/xdg/knighttimerc`, com os horários da regra. O nascer do sol real se
   perde; em troca, nada de localização nem de varredura de Wi-Fi. Diga no ADR e em uma linha do `docs/problemas-conhecidos.md`
   como voltar atrás. Confira no código que o script e o serviço usam exatamente os mesmos minutos.
3. **Boas-vindas** acompanha a troca com a janela aberta (sinal do D-Bus ou o que o Qt já dá), sem consumir nada parada.
4. **Outras janelas nossas** que leem o tema uma vez (veja `gros-boas-vindas`, o widget e o GROS Sim): diga quais são e
   conserte as que ficarem baratas.
5. **Roteiro de VM** `lab/vbox/caso-tema-na-entrada.py --vm NOME --saida PASTA`, no contrato dos outros casos (sai 0 e grava
   `resultado.json`): numa VM instalada, acerta o relógio e entra pela tela de login quatro vezes: primeira de dia, primeira à
   noite (usuário novo), saiu à noite e voltou de dia, e a mesma volta com agenda salva. Em cada uma confere, na imagem e nos
   arquivos, papel de parede, painel, barra de título e janela das Boas-vindas no mesmo tema, e guarda a captura.
6. **ADR 0052**, curto: a causa, o conserto, o que ele não cobre (relógio acertado pela rede durante a subida, entrada no
   minuto da virada) e o que fazer quando o Plasma 6.7.4 chegar.

NÃO FAÇA: não mexa em `theme/identidade.py` nem nos papéis de parede (k46), nos temas de aplicativos (k16) nem no
`roteiro.py` além de função nova no fim (k37, k38 e k43 mexem nele).

## Prova

`make teste` e `make lint` verdes; fumaça da identidade ou do KDE em chroot com o script chamado pelo `startplasma` de verdade;
o caso de VM provado com comandos falsos (a sessão principal roda a VM).
