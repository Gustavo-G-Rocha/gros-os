# k29-galeria-em-vm: Galeria automática das cerca de 20 telas em VM, nos dois temas, com comparador (portão da Fase 2)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: lab/vbox/galeria.py (novo); theme/comparar.py (novo); theme/galeria.py (só o índice); docs/evidencias/galeria/LEIA-ME.md; tests/test_galeria_vm.py (novo); docs/adr/0042-galeria-em-vm.md (novo)
- Lacunas que fecha: identidade/6.8-galeria-em-vm, identidade/11-visual-comparar-com-aprovado, laboratorio-e-testes/11-visual-comparacao

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k29 -b wp/k29-galeria-em-vm noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0006 e 0008, docs/evidencias/galeria/LEIA-ME.md, theme/galeria.py e o plano (docs/PLANO_MESTRE_GROS.md) 6.8 e 11. A auditoria leu o commit acf8915: confira o que ainda está aberto. O roteiro roda no Windows, em Python só com a biblioteca padrão, e dirige VMs gros-lab-* por lab/vbox/vm.py em horário combinado com a sessão principal; os testes passam também na forja (`lab/vbox/forja.sh rodar k29 make teste`). Sem push; não edite STATUS.md nem o plano: entregue um parágrafo para o STATUS. ADR: 0042.
PRÉ-REQUISITO: fx-identidade e fx-boasvindas-tema juntos.

CONTEXTO. O portão da Fase 2 é o Gustavo aprovar a galeria nos dois temas. A de hoje (theme/galeria.py) mostra peças soltas num chroot, não a área de trabalho de verdade.
1. lab/vbox/galeria.py: numa VM com o GROS instalado, aplica cada tema por `gros theme`, abre e captura: login (SDDM), área de trabalho, lançador, Dolphin, Konsole nos 4 perfis, Configurações, RViz, Gazebo, VS Code, LibreOffice, Firefox, Kate, um app GTK 3 e um GTK 4, tela de bloqueio, Boas-vindas, instalador (sessão ao vivo), widget do agente e diálogo de aprovação (com um pedido falso ao hook aprovacao-na-tela). VS Code e LibreOffice só existem na Full: na Lite, a tela sai como 'não se aplica'. Espere a janela desenhar antes de capturar; resolução fixa; relógio e papel de parede previsíveis.
2. SAÍDA: nomes fixos por tema, cada imagem abaixo de 300 KB, e um índice que o Gustavo abre e responde 'aprovado' ou 'muda X' por item, reaproveitando o formato do LEIA-ME que já existe. Contrato de caso: `--vm NOME --saida PASTA`, sai 0 se todas as telas saíram e grava resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha).
3. theme/comparar.py: compara duas pastas com tolerância e máscara para relógio, contagem e cursor, e gera a imagem da diferença (tests/_png.py já lê PNG sem dependência externa). Antes da aprovação não há base: não crie uma sozinho; quando o Gustavo aprovar, a pasta aprovada entra com data.
4. No ADR: o que é tela aprovada, quem troca a base e quando a comparação roda (mudança de tema e noite do k09).
Monte o roteiro já; a galeria que vai para o Gustavo só é tirada depois de o k16 e o k30 entrarem, para ele não aprovar tela que vai mudar. NÃO FAÇA: não mexa em theme/gerar.py nem em identidade.py (k16) e não conserte tema aqui: liste o que ficou feio.

## Prova

pytest do comparador: imagens iguais passam, relógio diferente passa pela máscara, um botão de outra cor reprova com a imagem da diferença. Na VM: a pasta com as telas nos dois temas; mudar um token e rodar de novo acusa as telas certas.
