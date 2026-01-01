# Problemas conhecidos

O `gros-lab relatorio` copia os itens desta lista para o relatório do Portão. Entra aqui o que não é crítico e vai junto
na instalação; o que impede instalar é critério vermelho em `docs/portoes.md`. Resolveu, apague a linha.

- As VMs do laboratório não veem AVX, AVX2 nem placa de vídeo: MPPI do Nav2, Wayland na NVIDIA e desempenho gráfico só se provam no PC real (ADR 0006 e 0009).
- Calamares em português: o resumo mostra "Configure timezone para 1", erro de tradução do próprio Calamares (visto em 23/11/2026).
- Calamares no tema escuro: a legenda do gráfico de partições fica quase ilegível (visto em 23/11/2026).
- O tema troca às 06:29 e às 18:29 o ano todo, e não com o sol: é de propósito (ADR 0052). Para seguir o sol: Configurações do Sistema > Ciclo dia-noite.
