# k28-pydata-e-r: Ambiente Python de dados em /opt/gros/pydata com kernel do Jupyter, e qcc e metRology para o R

- Prioridade 2 · uso da forja: pesado · prova em VM: não
- Depende de: k00-terreno
- Arquivos principais: packages/gros-pydata/ (novo); iso/ganchos/apps-40-pydata.sh (novo); tools/gros/cli/_dev_pydata.py (novo); externos/r-cran-qcc/ e externos/r-cran-metrology/ (novos); packages/metapacotes.ini (gros-estatistica e gros-eng-controle); tests/test_pydata.py (novo); docs/adr/0041-pydata-e-r.md (novo)
- Lacunas que fecha: base-e-pacotes/4.1-pydata, programas/8.5-pydata, programas/8.5-qcc-metrology, instalador-e-riscos/10-5-pydata

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k28 -b wp/k28-pydata-e-r noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, packages/metapacotes.ini, externos/LEIA-ME.md, os ADRs 0004 e 0016 e o plano (docs/PLANO_MESTRE_GROS.md) 8.4 (controle) e 8.5. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k28 make teste`; chroot na fila de vagas). Nada que exija AVX2; downloads com versão e soma fixadas. Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0041.

CONTEXTO. A memória do sistema (agent/managed/CLAUDE.md) já manda usar /opt/gros/pydata, e ele não existe. O Python do sistema é do ROS: o NumPy dele não pode mudar. As notas do metapacotes.ini prometem python-control, qcc e metRology sem entregar.
1. PACOTE gros-pydata: lista travada com somas (numpy, pandas, scipy, statsmodels, scikit-learn, matplotlib, seaborn, control, ipykernel, pyarrow), feita com `uv` e versionada; um script que cria /opt/gros/pydata a partir dela, sem depender da rede quando as rodas já estiverem no cache da montagem; e o kernel 'GROS dados' em /usr/share/jupyter/kernels. Atualizar o pacote refaz o ambiente sem deixar meio-termo; remover o pacote apaga o ambiente.
2. ENTREGA. Na Full, preenchido na montagem pelo gancho iso/ganchos/apps-40-pydata.sh; na Lite, por `gros dev pydata preparar|status` (tools/gros/cli/_dev_pydata.py; o k00 criou o dev.py que carrega esses arquivos). O uv vem do k06 (pipx global): se ainda não estiver junto, use um uv fixado só para montar.
3. CATÁLOGO. Ligue ao gros-estatistica e ao gros-eng-controle pelo campo `metas` do metapacotes.ini (o campo `depende` é conferido contra o archive do Ubuntu e reprovaria um gros-*). Nesse arquivo mexa só nessas duas seções, sem tocar em `desligar` e `por_soquete` (k07), e corrija as notas que prometem para 'o primeiro uso'.
4. R. qcc e metRology não existem no archive: dois .deb nossos por receita em externos/ (r-cran-qcc e r-cran-metrology, R puro, instalados em /usr/lib/R/site-library), com as dependências do archive (MASS, numDeriv, robustbase) e licença conferida.
5. CONFERÊNCIAS: rode cada biblioteca numa CPU sem AVX2 (a forja serve); meça o espaço instalado e registre no ADR; o Python do sistema continua com o mesmo NumPy.
NÃO FAÇA: não use pip global; não crie opção de CLI que receba caminho (tests/test_piso_juncao.py cobra declaração).

## Prova

Num chroot: `jupyter kernelspec list` mostra o kernel; um ajuste do statsmodels, um control.tf e um Parquet pelo pyarrow rodam; `python3 -c 'import numpy'` do sistema dá a versão de antes; library(qcc) e library(metRology) carregam; tudo numa CPU sem AVX2.
