# k35-quem-exige-avx2: Lista do que não roda sem AVX2 na Lite e na Full, medida e com decisão (spike K, portão da Fase 0)

- Prioridade 1 · uso da forja: leve · prova em VM: não
- Depende de: nada nesta lista
- Arquivos principais: tools/checar-avx.py (novo); docs/evidencias/avx.md (novo); tests/test_checar_avx.py (novo); docs/adr/0045-quem-exige-avx2.md (novo)
- Lacunas que fecha: rotinas-e-distro/5.15-K-quem-exige-avx2

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k35 -b wp/k35-avx2 noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0006, 0009, 0016 e 0017 e o plano (docs/PLANO_MESTRE_GROS.md) 5.15 (K) e 9.6. A auditoria leu o commit acf8915. Teste na forja (`lab/vbox/forja.sh rodar k35 make teste`), que não vê AVX: serve de máquina de prova. Sem push; não edite STATUS.md, o plano nem packages/metapacotes.ini: entregue um parágrafo para o STATUS. ADR: 0045.

CONTEXTO. O portão da Fase 0, que entra no critério 1, pede todos os spikes respondidos com evidência. O note B (Ivy Bridge) tem AVX, mas não AVX2 nem FMA. Já se sabe de dois casos: DuckDB 2.x (exige AVX2) e o MPPI do Nav2 (AVX e FMA). Ninguém varreu o resto.
1. tools/checar-avx.py <raiz>: percorre os ELF de um sistema montado (as raízes da ISO ficam em /srv/gros-lab/iso/lite/root e /srv/gros-lab/iso/full/root; a Full pode ainda não estar completa) e acha instrução AVX, AVX2, FMA e AVX-512 com objdump. Reaproveite a checagem de ymm e zmm de tools/ros-deb/construir.py e o teste sem_avx2 de tools/externos.py em vez de escrever outra. Rode com prioridade baixa e guarde o resultado por sha256, para a segunda rodada ser rápida.
2. SEPARE quem escolhe em tempo de execução (glibc-hwcaps, OpenBLAS, ffmpeg, libvpx, x265, numpy...) de quem usa sem perguntar: procure cpuid ou ifunc no mesmo arquivo e, na dúvida, execute o programa ou carregue a biblioteca na forja e veja se morre com SIGILL. Bibliotecas do ROS: carregue por um nó mínimo.
3. FLATPAKS e externos: os do catálogo que estiverem instalados na raiz da Full, e os binários de dist/extras.
4. SAÍDA docs/evidencias/avx.md: tabela por pacote com 'exige AVX', 'exige AVX2 ou FMA', 'escolhe sozinho' ou 'limpo', com a prova, separando Lite e Full. Consequência no ADR: o que sai da Lite, o que ganha aviso no doctor e o que tem versão antiga que serve. Quem muda o catálogo é o dono da seção: entregue a lista.
5. GUARDA: teste rápido no `make lint` para os pacotes gros-* (regra 10) e instrução de uma linha para rodar a varredura na montagem da ISO. Entregue também a linha pronta para docs/spikes.md (k24).

## Prova

A varredura acusa libmppi_controller.so e um DuckDB 2.x de propósito e não acusa a glibc nem o OpenBLAS; tabela da Lite completa e da Full com o que já estiver montado; cada 'exige' tem o SIGILL ou o trecho do objdump como prova.
