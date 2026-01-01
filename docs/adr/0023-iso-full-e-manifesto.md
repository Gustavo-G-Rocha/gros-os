# ADR 0023 — ISO Full: ensaio, manifesto por canal, data fixa e nada de segredo ou chave repetida

- **Data:** 22/12/2026 · **Estado:** aceito (k05); @ESTADO@
- Plano 3.7, 5.12, 8 e 12 · ADRs 0004, 0005, 0007, 0014, 0016 e 0017

## Decisão

1. **Ensaio antes de baixar.** O gancho `repos-60-simular` roda `apt-get -s install` da edição com o índice de `dist/`. Leva
   segundos e para a montagem com pacote sem candidato, `dkms`, `snapd`, `modemmanager`, `brltty` ou `gnome-keyring`.
2. **Flatpak com a raiz trocada, e não em chroot.** O kernel recusa o `pivot_root` e o espaço de usuário do bwrap a quem está
   em chroot. O programa entra, os gatilhos falham e o `flatpak` sai com 0: nenhum tipo de arquivo fica registrado, e programa
   com extra-data não instala. Montar a raiz sobre ela mesma não resolveu. A `dentro_raiz` (`iso/funcoes.sh`) faz de `$R` a
   raiz num espaço de montagem próprio, com `unshare` e `pivot_root`; dispensa o `systemd-nspawn`. O gancho `apps-10` confere
   os caches, não o código de saída. Traduções: só `pt;en`.
3. **Manifesto próprio, por canal** (`tools/manifesto-iso.py`). O canal sai das listas do apt, que a etapa `vivo` apaga; por
   isso a `gros` e a `apps` o anotam antes. Os fornecedores vêm das fontes do `gros-repos`: um novo entra sozinho. Pacote sem
   canal conhecido para a montagem. O comparador ignora mudança de `-updates` para `-security`, que não muda o pacote.
4. **Data fixa só para o Ubuntu.** Com `GROS_DATA`, os índices de archive, updates e security vêm do snapshot.ubuntu.com. Os
   `.deb` vêm do espelho normal, e do snapshot só os que o normal já apagou: ele recusou metade dos downloads quando a base
   inteira vinha dele (13 minutos e falha, em duas máquinas). O debootstrap usa o archive, cuja parte de lançamento não muda.
   Com ou sem ela, pacotes em liberação gradual entram sempre: o apt sorteia por máquina, e duas montagens iguais sairiam
   diferentes. A `vivo` devolve as fontes normais. Não combina com `GROS_BASE` nem com `GROS_ESPELHO`.
5. **Chave gerada na instalação do pacote não vai na ISO.** Seria a mesma em toda máquina. O gancho `vivo-90` manda o
   `/usr/lib/gros/chaves-da-maquina` apagar, e a `gros-chaves-da-maquina.service` refaz no primeiro boot, antes da rede e do
   primeiro snapshot. O MySQL 8.4 e o open-iscsi refazem os deles sozinhos ao ligar.
6. **O `/etc/.git` também sai.** O etckeeper começa a guardar o `/etc` quando é instalado, e o histórico tinha a chave do
   certificado local e o `shadow`. Toda ISO até aqui levou esse histórico. O primeiro boot já recomeça do zero (ADR 0013).
7. **A busca de segredo olha o que é nosso.** `tools/sem-segredos.py` lê `/etc`, as pastas pessoais, os `gros-*` e tudo que
   nenhum pacote trouxe. Ficam de fora os arquivos de pacote público, o `.pyc` que a instalação compilou de um `.py`
   deles (data e tamanho do cabeçalho têm de bater) e o que `pip`, `npm`, Arduino e Flatpak baixam: trazem chaves de teste,
   iguais para todo mundo. Um segredo nosso plantado ali não seria visto.

## Medido (22/12/2026)

@MEDIDO@

## Consequências

- Montar a Full pede `dpkg-dev`, `make externos` e `dist/ros`. Quem não tem disco usa o `forja/iso-github.sh`.
- `make fumaca-iso` prova ensaio, Flatpak e chaves num Ubuntu limpo, com segredos de mentira plantados um a um.
- A regra "duas ISOs iguais" vale para a lista de pacotes do Ubuntu, não para os bytes da imagem.
- O identificador do cluster do PostgreSQL continua igual em toda máquina. Não é segredo, e só importa em replicação.
