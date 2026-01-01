# k22-instalar-sh: instalar.sh: um comando converte um Kubuntu 26.04 limpo em GROS (portão da Fase 1)

- Prioridade 1 · uso da forja: pesado · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: instalar.sh (novo); tests/test_instalar.py (novo); tests/instalar-chroot.sh (novo); lab/vbox/caso-fase1.py (novo); docs/adr/0039-instalar-sh.md (novo)
- Lacunas que fecha: base-e-pacotes/10-f1-instalar-sh, base-e-pacotes/10-f1-portao

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k22 -b wp/k22-instalar-sh noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0002, 0007, 0010, 0014 e 0018 e o plano (docs/PLANO_MESTRE_GROS.md) 4 e 10 (Fase 1). A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k22 make teste`; chroot na fila de vagas). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0039.
PRÉ-REQUISITO: wp/13 (repositório APT) junto.

CONTEXTO. O portão da Fase 1 é: VM limpa, 1 comando, reinicia, `gros sim tb3` navega até uma meta e `gros snapshot undo` reverte uma instalação. O script não existe; hoje o GROS só chega pela ISO.
1. instalar.sh na raiz do repositório: `sudo ./instalar.sh lite|full [--repo ENDERECO]`, em bash, idempotente, com log e mensagem de erro que diz o que fazer. Confere resolute, amd64, rede, espaço, sessão que não é ao vivo e o tipo da raiz (em ext4 avisa que não haverá volta atrás e pede confirmação).
2. FONTE. Usa o APT público quando existir ou um repositório feito por `tools/repo-apt.sh --sem-assinatura` (pasta local ou http). Instala o gros-repos, roda apt update e só então a edição.
3. CONFLITOS. O gros-desktop conflita com snapd, modemmanager e brltty: tire os snaps e o snapd antes, avisando quais programas em snap vão sair. Troque o firefox de transição pelo da Mozilla (a versão 1:1snap1 é maior: exige --allow-downgrades).
4. HARDWARE. Instala gros-hw e, só com placa NVIDIA suportada, gros-hw-nvidia; nunca deixa entrar dkms.
5. USUÁRIO. Põe quem chamou (SUDO_USER) em dialout, plugdev, video, render e kvm; aplica o kglobalshortcutsrc do /etc/skel sem apagar o que ele tem, com cópia do arquivo antigo; cadastra o Flathub e roda `gros apps sync` só se ele aceitar o tamanho. O nível do agente nasce no 1, como na ISO.
6. SNAPSHOTS. Num Kubuntu em btrfs sem os subvolumes do GROS, o gros-primeiro-boot e o `gros snapshot undo <a>..<b>` funcionam ou explicam o limite? Teste e escreva.
7. Pede para reiniciar; nunca reinicia sozinho.
8. ROTEIRO DO PORTÃO: lab/vbox/caso-fase1.py numa VM com Kubuntu 26.04 (o k08 cria uma igual para a linha de base): roda o script, reinicia, `gros doctor`, `gros sim tb3 --level 0 --meta 0.5 1.8` saindo 0, instala o htop e desfaz. Contrato: `--vm NOME --saida PASTA`, sai 0 e grava resultado.json (caso, passou, inicio, fim, vm, iso, numeros, evidencias, falha).
NÃO FAÇA: não publique nada; não mexa no gros install (k06).

## Prova

`sudo tests/instalar-chroot.sh`: 26.04 com os pacotes do Kubuntu converte sem erro, snapd, modemmanager e brltty fora, `apt-get check` limpo, e a segunda rodada não muda nada. Na VM (sessão principal): o portão da Fase 1 inteiro pelo caso-fase1.py.
