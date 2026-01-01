# k40-ci-ensaiada: CI ensaiada na forja antes do primeiro push, com jobs separados, filtros por pasta e rodada noturna

- Prioridade 2 · uso da forja: pesado · prova em VM: não
- Depende de: nada nesta lista
- Arquivos principais: .github/workflows/ci.yml; .github/workflows/noturno.yml (novo); tools/ci-ensaio.sh (novo); tools/ci-ferramentas.sh (novo, ou o do WP 13); tests/test_ci.py (novo); docs/adr/0048-ci.md (novo)
- Lacunas que fecha: rotinas-e-distro/5.11-ci-do-pr, ros-desempenho/7.6-ci-noturna, laboratorio-e-testes/11-ci-jobs-de-pr-e-noturno, laboratorio-e-testes/9.7-1-github-e-ci-verde (o ensaio), arquivos/11-noturno-e-pr (CI), instalador-e-riscos/12-ci (a parte do Claude)

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k40 -b wp/k40-ci-ensaiada noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, .github/workflows/, Makefile, os ADRs 0006 e 0018 e o plano (docs/PLANO_MESTRE_GROS.md) 9.1, 9.7 (critério 1), 11 e 12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja, na fila de vagas. Sem push, sem token e sem criar repositório: isso é do Gustavo. Não edite STATUS.md nem o plano: entregue um parágrafo para o STATUS. ADR: 0048.
PRÉ-REQUISITO: wp/13 junto (dono do apt.yml).

CONTEXTO. O ci.yml nunca rodou: o repositório no GitHub ainda não existe. Quando o Gustavo der o primeiro push, vão centenas de commits de uma vez, e o critério 1 do Portão pede CI verde. Dá para achar quase tudo antes.
1. ENSAIO. tools/ci-ensaio.sh roda os mesmos passos num ambiente igual ao do runner (ubuntu-latest hoje é 24.04, sem os pacotes que a forja tem): cópia limpa do git, instala só o que o workflow instala e roda make teste, make lint e a fumaça. Conserte o que quebrar: teste que supõe 26.04, ferramenta que falta, tempo, espaço. Teste que não se aplica lá pula com motivo escrito, nunca calado.
2. LISTA ÚNICA de ferramentas em tools/ci-ferramentas.sh, usada pelos dois workflows (o WP 13 pode já ter feito), com teste que reprova se divergirem.
3. JOBS separados, com cache do debootstrap e dos .deb: testes e tema; pacotes e lintian; fumaça; agente (fumaca-agente e suíte de travas); corpus. Filtros por pasta: agent/, mime/ e gros-mime, theme/, packages/, iso/. Limpeza do runner antes do que pesa. Ações de terceiros fixadas por commit, como no apt.yml, e permissões mínimas.
4. NOTURNO agendado: contêiner ubuntu:26.04 com o repositório do ROS, instala gros-core, gros-ros e gros-ros-lite do dia, roda `gros sim` níveis 0, 1 e 2 com --meta e o `gros bench`, guarda o JSON como artefato e compara com docs/bench/aceitos.json, se o k08 já o tiver criado.
5. O QUE NÃO CABE no runner gratuito (ISO, VM, bench de referência): escreva no ADR onde roda (forja e laboratório) e por que não um runner próprio em repositório público, que executaria código de estranhos. Deixe um job manual curto que só mede KVM, disco e memória do runner, para decidir depois com número.
6. Valide os YAML com actionlint (binário fixado) e escreva em meia página, para o Gustavo, o que olhar na primeira execução.
NÃO FAÇA: não enfraqueça teste para passar; não mexa em repo-apt.sh.

## Prova

`sudo tools/ci-ensaio.sh` verde numa cópia limpa em 24.04, com o tempo de cada job; actionlint sem erro; teste que falha se uma ferramenta usada no Makefile não estiver na lista. O verde de verdade vem no primeiro push do Gustavo.
