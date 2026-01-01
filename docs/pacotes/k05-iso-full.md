# k05-iso-full: ISO Full montada até o fim, com manifesto por canal e sem segredo dentro (critério 2)

- Prioridade 1 · uso da forja: pesado · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: iso/construir.sh; iso/ganchos/repos-60-simular.sh, gros-90 e apps-90-manifesto.sh, vivo-90-sem-segredos.sh (novos); tools/manifesto-iso.py (novo); packages/gros-core/raiz/usr/lib/gros/chaves-da-maquina e a unidade (novos); iso/LEIA-ME.md; iso/ganchos/LEIA-ME.md; docs/evidencias/iso-full.manifest (novo); docs/adr/0023-iso-full-e-manifesto.md (novo)
- Lacunas que fecha: base-e-pacotes/3.7-iso-full, rotinas-e-distro/5.11-iso-reprodutivel-pelo-git, rotinas-e-distro/5.12-iso-sem-segredos, programas/8-full-nunca-montada, programas/8-manifesto-e-versoes, laboratorio-e-testes/9.7-2-iso-full, instalador-e-riscos/10-6-iso-full, instalador-e-riscos/10-6-manifesto, instalador-e-riscos/12-iso-datada, documentacao/4-iso-leia-me-velho, documentacao/8-manifesto-da-iso

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k05 -b wp/k05-iso-full noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, iso/LEIA-ME.md, iso/ganchos/LEIA-ME.md, os ADRs 0004, 0005, 0007, 0014, 0016 e 0017 e o plano (docs/PLANO_MESTRE_GROS.md) 3.7, 5.12, 8 e 12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Tudo roda na forja, na fila de vagas (é a tarefa mais pesada da leva; reserve 60 GB). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0023.

CONTEXTO. iso/construir.sh monta por etapas (base, sistema, repos, gros, apps, vivo, squashfs, imagem) com ganchos iso/ganchos/<etapa>-NN-nome.sh. A Lite já saiu; a Full só tem base e sistema prontas. A etapa apps (Flatpaks no chroot) nunca rodou com lista. `lab/vbox/forja.sh iso` (commit 03fdd06) já monta em tmux e traz a cópia conferida: use, não refaça.
1. ENSAIO RÁPIDO: gancho repos-60-simular.sh faz um repositório local temporário com dist/ e roda `apt-get -s install gros-<edição> gros-hw gros-hw-nvidia`; para a montagem se faltar candidato ou se entrar dkms, snapd, modemmanager, brltty ou gnome-keyring.
2. MONTAR: make deb, make externos, make ros-deb e a receita a partir de repos; conserte o que quebrar. Gatilhos do Flatpak (tipos, ícones, extra-data) usam bwrap e podem falhar calados no chroot: confira `flatpak list --system` e /var/lib/flatpak/exports; se falharem, monte a raiz sobre ela mesma ou use systemd-nspawn. Fixe os idiomas pt;en. `gros apps list` sem FALTA.
3. MANIFESTO (tools/manifesto-iso.py) dentro da imagem e ao lado do .iso: nome, versão, canal (Ubuntu, ROS, Anthropic, Mozilla, Microsoft, GROS, externo, Flatpak com commit, pipx), commit do gros-os e data. A origem do apt se lê antes da etapa vivo, que apaga as listas: use as etapas gros e apps. Inclua um comparador de dois manifestos; guarde os da Lite e da Full em docs/evidencias.
4. SEM SEGREDO: gancho vivo-90-sem-segredos.sh para a montagem se achar chave privada, chave de host do SSH, .credentials.json, ~/.claude.json, hosts.yml do gh, token nos formatos que agent/registro.py conhece, conexão salva do NetworkManager ou fonte com trusted=yes (menos o repositório local do k06). Na Full, ssl-cert e MySQL geram chave e identificador na instalação, iguais em toda máquina: apague na ISO e refaça no primeiro boot com a unidade gros-chaves-da-maquina.service (arquivos novos no gros-core; o primeiro-boot é do k18).
5. DATA: GROS_DATA usa snapshot.ubuntu.com para archive, updates e security; na etapa vivo as fontes voltam às normais. Fornecedor sem histórico fica com a versão anotada.
6. MEDIDAS por edição, com data: ISO, squashfs, descompactado e pacotes, em iso/LEIA-ME.md. Passe o tamanho instalado ao k04.
7. DOCUMENTOS: iso/LEIA-ME.md com pré-requisitos por edição, limites que já caíram e testes pelo lab/vbox/testar-iso.py; em iso/ganchos/LEIA-ME.md, tabela dos ganchos com o que cada um exige (os que chegarem depois entram na junção). A seção Dual-boot é do k04.
Outros pacotes vão trazer ganchos (pipx, Arduino, pydata, web, serviços): não espere, a montagem final será refeita. NÃO rode VM e não troque a lista de programas em packages/metapacotes.ini.

## Prova

gros-full-*.iso, .sha256 e manifesto em D:/gros-lab/iso, com firefox pela Mozilla, claude-code pela Anthropic e Flatpaks com commit; chave de mentira plantada para a montagem; duas Lites com a mesma GROS_DATA dão a mesma parte do Ubuntu. Na VM: boot e instalação nos três firmwares e chaves diferentes entre duas instalações.
