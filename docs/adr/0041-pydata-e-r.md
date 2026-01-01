# ADR 0041 — Ambiente Python de dados e os pacotes qcc e metRology do R

- **Data:** 22/12/2026 · **Estado:** aceito (k28); provado em chroot, falta ver no sistema instalado
- Plano 8.4 (controle) e 8.5 · ADRs 0004, 0016

## Decisão

1. **Pacote `gros-pydata`: a lista vai no `.deb`, as bibliotecas não.** O pacote traz a trava (versão e sha256 de cada
   roda do PyPI) e o `/usr/lib/gros/pydata/ambiente`, que monta `/opt/gros/pydata`. O Python do sistema, que é do ROS,
   não muda: o ambiente não enxerga os pacotes dele nem ele os do ambiente.
2. **`uv` só para travar, `pip` para instalar.** `packages/gros-pydata/travar.sh` resolve o `pedido.txt` com um `uv` de
   versão e soma fixas. No sistema quem instala é o `pip` que o `python3-venv` traz, já presente na Lite e na Full, com
   `--require-hashes --only-binary=:all:`: nada é compilado nem executado na instalação, e não se depende do `uv` do
   `pipx`.
3. **Troca sem meio-termo.** `/opt/gros/pydata` é um atalho para `/opt/gros/pydata-<soma da trava>`. A versão nova é
   montada ao lado, carrega todas as bibliotecas naquela máquina e só então o atalho troca. Faltou rede, espaço ou uma
   instrução da CPU: o de antes continua valendo, e o apt não para. Um caderno aberto durante a troca precisa reiniciar
   o kernel.
4. **Quando monta.** Na Full, o gancho `iso/ganchos/apps-40-pydata.sh`, com as rodas guardadas em `GROS_CACHE`. Na Lite,
   `gros dev pydata preparar`, que instala o pacote se faltar. Instalar o pacote pela primeira vez só avisa (190 MB de
   download não cabem num `apt install`); atualizá-lo refaz o ambiente, e só se a trava mudou.
5. **O kernel "GROS dados" é um atalho** de `/usr/share/jupyter/kernels` para dentro do ambiente. Sem ambiente, o Jupyter
   não o lista.
6. **qcc e metRology são compilados por nós** (`tipo = compilar` em `externos/`), do código-fonte do CRAN, conferido com o
   md5 que ele publica, e vão para `/usr/lib/R/site-library`. São R puro, GPL-2 ou posterior. O binário pronto da Posit
   foi descartado: ela refaz o arquivo, e ele não bate com a soma do CRAN.
7. **`make compilar-externos` compila só o que está no catálogo.** O QCAD, pendente e de horas, sai pelo nome. Ele também
   guarda o `.deb` em `/srv/gros-lab/artefatos/extras`, no lugar da versão anterior: o `forja/montar-iso.sh` refaz o
   `dist/extras` com o que está lá. Os prontos (`make externos`) vão com `tools/externos.py guardar`, que não é
   automático porque a pasta é uma só para todos os ramos, e o `make externos` roda também no lint.
8. **Ambiente danificado se conserta com o mesmo comando.** `status` e `preparar` carregam as bibliotecas; se alguma
   falhar, o `preparar` monta outro ao lado (`pydata-<soma>-2`) e troca, como numa atualização.

## Medido (22/12/2026)

| Item | Valor |
|---|---|
| Rodas | 52, 191 MB de download |
| Ambiente instalado | 837 MB (pyarrow 190, scipy 140, pandas 83, statsmodels 66, numpy 66, scikit-learn 51) |
| O que soma à ISO Full | 223 MB (squashfs zstd 15) |
| r-cran-qcc e r-cran-metrology instalados | 4,8 MB e 0,9 MB |
| NumPy do sistema, antes e depois | 2.3.5 e 2.3.5 (o do ambiente é o 2.5.5) |

**Sem AVX2:** cada biblioteca Python e os dois pacotes do R rodaram com `qemu-x86_64 -cpu IvyBridge`, a CPU do note B. Um
programa de controle com uma instrução AVX2 morre nela com "Illegal instruction".

## Consequências

- **Atualizar as bibliotecas:** `packages/gros-pydata/travar.sh`, `make deb` e `sudo make fumaca-pydata`. Correção de
  segurança numa delas não chega pelo apt do Ubuntu: depende de refazermos a trava.
- Cada troca de trava deixa o ambiente antigo nos snapshots até eles expirarem (até 837 MB).
- A ISO Full passa a pedir `sudo make compilar-externos` uma vez na forja (e de novo se a versão deles mudar).
- O ambiente é do root. Para acrescentar bibliotecas, a pessoa cria o dela (`uv venv` ou `python3 -m venv`).
