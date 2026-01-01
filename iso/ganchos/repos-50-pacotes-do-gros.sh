# shellcheck shell=bash
# Gancho da etapa "repos" (lido com "." por iso/construir.sh): antes de instalar gros-<edição>, confere que
# os .deb que o PRÓPRIO GROS compila estão em dist/. Sem isto o apt quebraria lá na etapa "gros" com
# "dependência não satisfeita"; aqui o erro sai claro e cedo. ADR 0017.
#
# O que se exige: os pacotes dos campos "nosso" e "nosso_recomenda" (packages/metapacotes.ini) da edição e de
# todas as metas dela (o recomendado faltando não quebraria o apt: sairia uma ISO sem ele, calada) e, se a
# edição pede algum, TODAS as receitas de tools/ros-deb/fontes.ini — elas dependem umas das outras (o micro-ros-agent precisa do microxrcedds-agent, que não aparece em "nosso") e o construir.py
# monta todas juntas. A etapa "gros" do construir.sh lê este mesmo arquivo de novo antes do apt, para
# quem refaz só ela (--refazer gros) não pular a conferência.
# Variáveis do construir.sh: REPO, EDICAO, ROS, SEM_FORNECEDOR; função log.
[ "${SEM_FORNECEDOR:-0}" = 1 ] && return 0      # sem fornecedor eles viram Suggests (todos dependem do ROS)

gros_nossos_faltam="$(python3 - "$REPO" "$EDICAO" "$ROS" <<'PY'
import configparser, pathlib, sys
repo, edicao, ros = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
cp = configparser.ConfigParser(interpolation=None)
cp.read(repo / "packages" / "metapacotes.ini", encoding="utf-8")
secao = f"gros-{edicao}"
if cp.has_section(secao):                       # as opcionais (Recommends) também têm de sair na ISO
    cp[secao]["metas"] = f'{cp[secao].get("metas", "")} {cp[secao].get("metas_opcionais", "")}'
metas = [secao] + (cp[secao].get("metas", "").split() if cp.has_section(secao) else [])
pedidos = {p for m in metas if cp.has_section(m) for campo in ("nosso", "nosso_recomenda")
           for p in cp[m].get(campo, "").split()}
if pedidos:
    receitas = configparser.ConfigParser(interpolation=None)
    receitas.read(repo / "tools" / "ros-deb" / "fontes.ini", encoding="utf-8")
    pedidos |= {f"ros-{ros}-{nome.replace('_', '-')}" for nome in receitas.sections()}
debs = {p.name.split("_")[0] for p in (repo / "dist").rglob("*.deb")}
for p in sorted(pedidos - debs):
    print(p)
PY
)"
if [ -n "$gros_nossos_faltam" ]; then
    echo "ERRO: faltam em dist/ pacotes que o GROS compila: $(echo "$gros_nossos_faltam" | tr '\n' ' ')" >&2
    echo "      monte antes (na forja, com ROS instalado): make ros-deb" >&2
    echo "      (= tools/ros-deb/construir.py --instalar-deps --isolar-rede; detalhes em tools/ros-deb/LEIA-ME.md)" >&2
    exit 1
fi
log "pacotes compilados pelo GROS presentes em dist/"
unset gros_nossos_faltam
