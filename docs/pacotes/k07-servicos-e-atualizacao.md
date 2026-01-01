# k07-servicos-e-atualizacao: Instalado não é rodando: tabela única de serviços, gros svc e atualização de segurança só ociosa (critério 8)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: k00-terreno
- Arquivos principais: packages/gros-core/raiz/usr/share/gros/servicos.tsv (novo); packages/gros-core/control; packages/gros-core/raiz/etc/apt/apt.conf.d/52gros-seguranca (novo); packages/gros-core/raiz/usr/lib/systemd/system/apt-daily*.service.d/ (novos); packages/gros-desktop/postinst; tools/gerar-metapacotes.py (só POSTINST e desligar); packages/metapacotes.ini (só desligar e por_soquete); tools/gros/cli/svc.py; iso/ganchos/vivo-20-servicos.sh (novo); tests/test_servicos.py (novo)
- Lacunas que fecha: base-e-pacotes/3.4-atualizacao-de-seguranca, base-e-pacotes/4.1-servicos-desligados, ros-desempenho/7.1-atualizacao-automatica, ros-desempenho/7.1-servicos-desligados-prova, ros-desempenho/7.1-cups-por-soquete, ros-desempenho/7.1-bluetooth-sob-demanda, programas/8-nada-rodando-na-full

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k07 -b wp/k07-servicos-e-atualizacao noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0004, 0010, 0012 e 0013 e o plano (docs/PLANO_MESTRE_GROS.md) 1.3, 3.4, 7.1 e 7.7. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k07 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0025.

CONTEXTO. O plano promete que tudo vem instalado e nada roda sem necessidade. Hoje a lista do postinst do gros-desktop roda antes de alguns pacotes serem configurados, vários serviços da Full não estão em lista nenhuma e ninguém confere o resultado.
1. TABELA ÚNICA /usr/share/gros/servicos.tsv: unidade, escopo (sistema ou usuário), estado esperado (desligada, por soquete, ligada) e motivo. Cobre a tabela 7.1 do plano e a Full: libvirtd e virtlogd, open-iscsi e iscsid, cups.service (cups.socket e cups.path ficam ligados), cups-browsed, avahi, epmd (escuta a 4369 em todas as interfaces), podman-*, docker, bancos, mosquitto, apport, whoopsie, kerneloops e node-red.service de usuário (o pacote vem no k39). Teste que falha se o campo `desligar` do metapacotes.ini e a tabela divergirem.
2. SOQUETES. gros-embedded desliga pcscd.service, cuja unidade traz Also=pcscd.socket: o soquete morre junto e o leitor NFC nunca sobe. O CUPS tem a mesma armadilha. Crie o campo `por_soquete` no metapacotes.ini; no tools/gerar-metapacotes.py mexa só no POSTINST e no bloco do `desligar` (o resto é do k06), e no .ini só nas linhas `desligar` e `por_soquete`.
3. APLICAR NO FIM: gancho iso/ganchos/vivo-20-servicos.sh reaplica a tabela com todos os pacotes já configurados e PARA a montagem se algo sobrar ligado.
4. gros svc, em tools/gros/cli/svc.py (criado pelo k00): start, stop, restart, status, `status --json` no formato {servicos:[{nome,ativo,habilitado,escopo}]} (o widget do k30 lê isso), unidade de usuário sem sudo, libvirt e pcscd, e `conferir`, que compara `systemctl is-enabled` com a tabela e sai 1 se divergir.
5. ATUALIZAÇÃO AUTOMÁTICA: unattended-upgrades explícito nas dependências do gros-core; apt.conf.d do GROS que limpa a lista de origens com #clear (senão ela só soma) e deixa só segurança, sem reinício, só na tomada; drop-ins em apt-daily.service e apt-daily-upgrade.service com ExecCondition que recusa em Modo ROS (`gros mode is-not ros`) e com a máquina ocupada, prioridade ociosa e nova tentativa depois. Garanta um par só de snapshots por rodada (em passos pequenos ela gastaria os 10 pares da retenção numa noite) e que não colida com a rotina de domingo às 02:40.
6. BLUETOOTH: só meça; sem adaptador o serviço nem sobe. Se não aparecer na medida, registre no ADR que fica ligado.
Regra 3: anote RAM ociosa e tempo de boot antes e depois. NÃO FAÇA: falta de RAM, Discover e padrões do Plasma são do k23; não mexa em testar-iso.py nem em mode.py.

## Prova

pytest da tabela, do gerador e do svc com systemctl falso. Num chroot com os metapacotes da Full, `gros svc conferir` sai 0 e `apt-config dump` só mostra origens de segurança. Na VM: `gros svc conferir` no vivo e no instalado, Lite e Full; com `gros mode ros`, o apt-daily-upgrade.service é pulado.
