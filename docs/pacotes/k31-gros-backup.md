# k31-gros-backup: gros backup: cópia do /home para disco externo ou nuvem, que o passo 7 do assistente já promete

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: tools/gros/cli/backup.py (novo); packages/gros-core/raiz/usr/lib/systemd/user/gros-backup.service e .timer (novos); packages/gros-core/raiz/usr/share/gros/backup/ (novo); tools/boas-vindas/boasvindas/textos.py e logica.py (passo 7); tests/test_backup.py (novo); docs/adr/0044-gros-backup.md (novo)
- Lacunas que fecha: cli/8.7-backup-home, programas/8.7-backup-home, instalador-e-riscos/10-6-passo7-backup

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k31 -b wp/k31-gros-backup noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0013 e 0015 e o plano (docs/PLANO_MESTRE_GROS.md) 8.7, 10 (Fase 6, passo 7) e 12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k31 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01, que já dá classe aos comandos): entregue um parágrafo para o STATUS. Senha de backup e conta de nuvem são do Gustavo: o código nunca pede, lê nem guarda credencial. ADR: 0044.
PRÉ-REQUISITO: fx-boasvindas-tema junto.

CONTEXTO. O assistente grava [backup] modo e destino em ~/.config/gros/preferencias.conf e diz na tela que o gros backup ainda não existe. Os snapshots protegem o sistema; os arquivos do dono não têm cópia fora do disco.
1. MÓDULO tools/gros/cli/backup.py (contrato: registrar(sub, gros)): configurar, agora, ligar, desligar, status e restaurar. Lê a seção [backup] que já existe. Não crie opção que receba caminho (tests/test_piso_juncao.py cobra declaração): use argumento posicional ou a configuração.
2. DISCO EXTERNO reconhecido pelo UUID, não pelo caminho; só se já estiver montado; nunca formata, particiona nem monta à força; confere espaço antes. NUVEM pelo remoto do rclone que o Gustavo criou no terminal.
3. CÓPIA incremental com versões. Escolha a ferramenta por critérios escritos no ADR: o Kup, o bup e o rsync já vêm na ISO (docs/evidencias/iso-lite-sem-fornecedor.manifest); restaurar sem o GROS e conferir integridade contam pontos. Se existir a configuração `home` do snapper (k18), copie de um snapshot do /home, para ser coerente; senão, da pasta viva, avisando.
4. EXCLUSÕES: caches, builds, bags, imagens de VM, node_modules e ambientes Python; na nuvem, também os segredos (.ssh, .gnupg, navegador, .env, credenciais). A lista mora em /usr/share/gros/backup e aceita acréscimo do usuário.
5. SOZINHO: timer de usuário desligado por padrão, fora do Modo ROS (`gros mode is-not ros`) e da bateria, com prioridade baixa; aviso se passar dias sem cópia ou se o disco não aparecer. `status` diz quando foi a última, quanto ocupa e se está inteira; linha no doctor por CHECAGENS_EXTRAS.
6. RESTAURAR pergunta antes de sobrescrever e sabe pôr numa pasta ao lado.
7. ASSISTENTE: tire do passo 7 o 'ainda não existe' (textos.py e logica.py, só esse passo). Não refaça as capturas versionadas: a sessão principal faz isso depois da junção.
NÃO FAÇA: não mexa em snapshots (k18) nem no agente.

## Prova

pytest: copiar, mudar, apagar, restaurar e sha256 igual; versão antiga recuperada; disco ausente avisa sem erro feio; segredo não vai para a nuvem; modo nuvem com um remoto local do rclone. Na VM: cópia num segundo disco virtual, tirar o disco, voltar e restaurar uma pasta.
