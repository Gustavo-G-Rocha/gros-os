# shellcheck shell=bash
# Gancho da etapa "repos" (lido com "." por iso/construir.sh; vê REPO, EDICAO...). ADR 0016.
# Antes de instalar gros-<edição>, confere que os programas externos que os metapacotes MONTADOS pedem
# como dependência (campo `externo` do metapacotes.ini: RStudio, Arduino IDE...) estão em dist/extras/.
# Sem isto, o apt só reclamaria lá na etapa "gros" ("rstudio não é instalável"), depois de muito tempo.
# Roda também com GROS_SEM_FORNECEDOR=1: aí os metapacotes só sugerem os externos e nada falta.
# Roda no fim da etapa "repos", que fica carimbada: depois de mexer em dist/extras, refaça desde ela
# (--refazer repos) para conferir de novo; com --refazer gros, um externo que falte só aparece no apt.
# Externo consertado (revisão nova) ou refeito com a mesma versão: a etapa gros reinstala tudo que já está
# instalado e vem do repositório local, então a ISO não sai com os arquivos velhos.
if ! faltam="$(python3 "$REPO/tools/externos.py" faltando --edicao "$EDICAO")"; then
    echo "faltam programas externos em dist/extras/ (ou estão em outra versão): ${faltam//$'\n'/ }" >&2
    echo "os r-cran-* vêm de 'sudo make compilar-externos'; os outros, de 'make externos' e 'python3 tools/externos.py guardar'" >&2
    echo "(guardar: o forja.sh iso só usa o que está em /srv/gros-lab/artefatos/extras; o compilar-externos já guarda)" >&2
    echo "ou monte os metapacotes sem eles: GROS_SEM_EXTERNOS=1 make deb" >&2
    exit 1
fi
log "externos: nada faltando para a edição $EDICAO"
