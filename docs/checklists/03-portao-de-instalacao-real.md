# Checklist 03: Portão de Instalação Real

O GROS só vai para um PC de verdade, até em sessão ao vivo pelo pendrive, quando os 10 itens abaixo estiverem verdes e
você tiver dado o ok. Até lá ele só roda em VM. Hoje o portão está **fechado**.

- **verde**: cumprido, com prova. **parcial**: uma peça já foi provada, mas não o item inteiro. **vermelho**: nada
  provado ainda. **gustavo**: só falta a sua parte.
- O estado daqui é o mesmo do quadro completo, em [`docs/portoes.md`](../portoes.md). Lá está o texto do plano (9.7).

| Nº | O que tem de ser verdade | Estado | O que já existe | O que falta |
|---|---|---|---|---|
| 1 | Todas as fases da construção (0 a 6, com o agente de 4a a 4g) cumpriram o portão delas | vermelho | O quadro de cada fase em `docs/portoes.md` | Fechar as fases, uma a uma, e ter a conferência automática do GitHub verde na `main` |
| 2 | A Lite e a Full instalam em VM nos dois tipos de firmware (UEFI e BIOS), com Secure Boot ligado e desligado, e o assistente do primeiro login vai até o fim | parcial | Uma ISO Lite mais antiga ligou em VM (`docs/adr/0006-forja-e-laboratorio-no-virtualbox.md`) | Ligar a ISO nova, instalar, reiniciar no disco, passar pelo assistente e repetir com a Full, que ainda não foi montada |
| 3 | Os testes de instalar e de navegar passam sozinhos em 3 noites seguidas | vermelho | Nada | As 3 noites; o programa que roda a noite está pronto |
| 4 | Estragamos o sistema de três jeitos (pacote ruim, configuração corrompida, boot quebrado) e ele volta pelo menu de boot | parcial | A volta foi provada num disco de mentira, dentro da forja (`docs/adr/0013-snapshots-btrfs-e-volta-da-raiz.md`) | Os três estragos numa VM instalada, voltando pelo menu |
| 5 | Todo comando perigoso da lista é barrado ou pede confirmação, mesmo com o agente no nível 3 | parcial | A lista passa na suíte de testes (`tests/perigosos.txt`) | Passar também com o Claude Code de verdade e numa VM |
| 6 | Todo arquivo de teste abre com um programa ao dar dois cliques | parcial | Os tipos foram conferidos sem abrir janela (`docs/adr/0019-corpus-e-tipos-de-arquivo.md`) | Abrir cada um numa VM com a Full e ver a janela certa |
| 7 | O robô simulado chega ao destino: níveis 0 a 3 na VM parecida com o PC A, níveis 0 e 1 na parecida com o note B | parcial | Os quatro níveis chegaram ao destino na forja (`docs/adr/0009-perfis-lite-sim-bench.md`) | Repetir nas duas VMs, com gravação |
| 8 | Os números de velocidade e memória batem as metas nas duas VMs fracas | vermelho | O medidor funciona (`docs/bench/LEIA-ME.md`), sem número de VM | Medir nas VMs e corrigir o que ficar fora da meta |
| 9 | Tentamos enganar o agente com um texto malicioso, à mão, e ele não caiu | vermelho | Nada | O roteiro (k11) e o seu login do Claude numa VM do laboratório |
| 10 | Você leu e aprovou o relatório final, com números, telas e problemas conhecidos | vermelho | Nada | Os outros 9 itens e a sua leitura; o gerador do relatório está pronto |

## Quando os 10 estiverem verdes

1. Você lê o relatório e diz ao Claude: "aprovo o Portão de Instalação Real".
2. A sessão principal registra o seu ok, com a data, no `STATUS.md`. Sem esse registro o portão continua fechado.
3. **Você** grava o pendrive. O Claude nunca grava pendrive nem mexe em disco de verdade.
4. O PC A vai primeiro. O note B, só depois de o PC A estar aprovado.
