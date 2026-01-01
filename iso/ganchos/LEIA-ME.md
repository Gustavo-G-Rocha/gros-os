# Ganchos da receita da ISO

`iso/construir.sh` lê, no fim de cada etapa (antes do carimbo), os arquivos `iso/ganchos/<etapa>-NN-nome.sh`
com `.`. Eles enxergam `R` (raiz do sistema montado), `TRAB`, `REPO`, `EDICAO` (lite|full), `SEM_FORNECEDOR` e as
funções do `iso/funcoes.sh`: `dentro` (chroot), `dentro_raiz` (o mesmo, para o que usa bwrap), `apt_instalar`, `log`.

Etapas: `base sistema repos gros apps vivo squashfs imagem`.

Regras: um gancho por assunto; gancho de fornecedor sai cedo com `[ "$SEM_FORNECEDOR" = 1 ] && return 0`;
nada de escrever fora de `$R`/`$TRAB`; chave de repositório só entra com a impressão digital conferida.
Quem instala pacote pelo apt fica antes do `90` da etapa, que anota de que canal ele veio.

Gancho novo entra na tabela (o `tests/test_iso.py` cobra):

| Gancho | O que faz | O que exige | Para a montagem se |
|---|---|---|---|
| `repos-10-fornecedores` | liga os repositórios de fornecedor pelo `gros-repos` | `make deb`, rede | uma chave não bater |
| `repos-50-externos` | confere os programas de terceiros da edição | Full: `make externos` | faltar um |
| `repos-50-pacotes-do-gros` | confere os `.deb` que nós compilamos | Full: `dist/ros` (`make ros-deb`) | faltar um |
| `repos-60-simular` | ensaia a etapa `gros` com `apt-get -s` | `dpkg-dev` em quem monta | faltar candidato, ou entrar `dkms`, `snapd`, `modemmanager`, `brltty` ou `gnome-keyring` |
| `gros-20-chave-apt` | põe a chave do repositório APT do GROS | a chave pública do Gustavo; sem ela, só avisa | a chave não for a do `distro.conf` |
| `gros-50-nvidia` | instala `gros-hw` e o driver da NVIDIA | rede | entrar DKMS ou faltar a assinatura da Canonical |
| `gros-90-manifesto` | anota o canal de cada pacote | as listas do apt | um pacote não tiver canal conhecido |
| `apps-10-flatpak` | confere os Flatpaks, os tipos de arquivo e os ícones deles | nada | faltar um, ou um gatilho não tiver rodado |
| `apps-90-manifesto` | o mesmo que o `gros-90`, para o que a etapa `apps` instalou | as listas do apt | um pacote não tiver canal conhecido |
| `vivo-10-grupos-usuario-ao-vivo` | grupos do usuário ao vivo | nada | o debconf não guardar |
| `vivo-50-identidade` | marca do GROS no instalador | `librsvg2-bin` e `fonts-inter` em quem monta | faltar uma imagem |
| `vivo-55-traducao-calamares` | conserta a tradução do resumo do instalador | nada | nunca: só avisa |
| `vivo-90-sem-segredos` | tira as chaves geradas na instalação e procura segredo | `gros-core` com o `chaves-da-maquina` | achar chave privada, token, login, senha ou conexão salva |
| `vivo-95-manifesto` | escreve o manifesto | os `90` da `gros` e da `apps` | entrar pacote que eles não anotaram |
