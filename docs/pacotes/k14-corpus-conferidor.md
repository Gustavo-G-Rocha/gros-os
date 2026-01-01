# k14-corpus-conferidor: Prova que vale para 'abre com o programa certo': janela com o nome do arquivo, por grupo e por edição (critério 6)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: tools/checar-mime.py; tools/gros/cli/files.py; lab/vbox/caso-corpus.py (novo); tests/test_checar_abrir.py (novo)
- Lacunas que fecha: programas/8-abertura-por-grupo, arquivos/11-abrir-em-vm (preparo), arquivos/11-abre-falso-positivo, arquivos/8.4-portao-por-grupo, laboratorio-e-testes/9.7-6-corpus-abre-na-full (preparo), instalador-e-riscos/10-5-corpus-abrir-na-vm (preparo)

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k14 -b wp/k14-corpus-conferidor noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, mime/LEIA-ME.md, o ADR 0019 e o plano (docs/PLANO_MESTRE_GROS.md) 8.3, 8.4 (abertura) e 11. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k14 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01; opção nova que receba caminho em `gros files` precisa de declaração lá, então evite): entregue um parágrafo para o STATUS.
PRÉ-REQUISITO: wp/14 junto (mexe no mesmo tools/checar-mime.py).

CONTEXTO. Em tools/checar-mime.py, abrir_e_esperar aprova qualquer processo que fique de pé N segundos: um programa mostrando 'erro ao abrir' passa, e o critério 6 do Portão ficaria verde sem valer nada.
1. CRITÉRIO. Depois de abrir, procure uma janela nova com o nome do arquivo no título (script do KWin carregado por D-Bus e descarregado em seguida). Reprove se surgir diálogo de erro, se nenhuma janela aparecer ou se o processo sair com erro. Guarde o stderr e uma captura por amostra (spectacle em segundo plano). Mantenha lista escrita dos programas que não põem o nome no título, com o critério alternativo de cada um. Programa de instância única (o processo sai com 0 e a janela aparece em outro) também precisa passar.
2. RECORTES. `--grupo` (os de corpus.GRUPOS) e `--edicao lite|full`: na Lite, só os tipos cujo padrão vem do gros-lite. Assim há um relatório por metapacote de engenharia, na ordem elétrica, CAD, civil, mecânica (plano 8.4).
3. PROGRAMAS SEM ARQUIVO. O plano pede também a 'checagem de abertura do grupo': modo `programas --grupo <metapacote>` que lista os .desktop vindos dos pacotes deb, Flatpak e externos daquele metapacote (packages/metapacotes.ini), abre cada um, confere a janela, tira captura e grava relatório com o que não abriu.
4. Relatórios em Markdown e JSON, com código de saída diferente de 0 se algo reprovar, e o contrato de caso do laboratório: `lab/vbox/caso-corpus.py --vm NOME --saida PASTA` sai 0 se passou e grava resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha).
Teste com um KWin de verdade sem tela (tests/kde-chroot.sh já sobe `kwin_wayland --virtual`): um programa bom, um que abre caixa de erro e fica de pé, um que fecha e um de instância única.
NÃO FAÇA: tipos, amostras, ações e a tabela 8.3 são do k27; se precisar de um campo novo no corpus.py, combine o nome com ele.

## Prova

No KWin sem tela: o programa falso que mostra erro e fica de pé reprova; o bom e o de instância única passam. Na VM: relatório da Lite por `--edicao lite` e, com a Full, `--abrir 8` mais o modo programas por grupo, com capturas.
