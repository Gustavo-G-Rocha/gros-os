# k42-mcp-rede-servicos-dev: gros-mcp de rede, serviço de usuário, rotinas, repositórios, bancos e contêiner de desenvolvimento

- Prioridade 2 · uso da forja: leve · prova em VM: não
- Depende de: k13-mcp-base
- Arquivos principais: agent/mcp/gros_mcp/ferramentas/servico_usuario.py, rede_acoes.py, rotinas.py, repositorios.py e dev_ambiente.py (novos); tests/test_mcp_admin.py (novo); docs/adr/0050-mcp-rede-servicos-dev.md (novo)
- Lacunas que fecha: mcp/5.5-servico-criar, mcp/5.5-rede-teste, mcp/5.5-agente-rotina, mcp/5.5-repositorio-listar, mcp/5.5-repositorio-adicionar, mcp/5.5-rede-configurar, mcp/5.5-dev-versao-instalar, mcp/5.5-dev-banco, mcp/5.5-dev-container

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k42 -b wp/k42-mcp-rede-servicos-dev noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0007, 0011 e 0012 e o plano (docs/PLANO_MESTRE_GROS.md) 5.5. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k42 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): use a classe de MCP_GROS e entregue um parágrafo para o STATUS. Regra 6: esquema, teste e classe. ADR: 0050.
PRÉ-REQUISITO: fx-boasvindas-tema junto (liga e desliga rotinas). DEPENDE do k13: ctx.tarefa, ctx.confirmar e a marca 'só mexe na pasta do usuário'.

Em módulos novos de agent/mcp/gros_mcp/ferramentas/, por ordem de valor. Se a sessão apertar, 1 a 3 são o mínimo:
1. servico_criar (nome, comando como LISTA de argumentos, descrição, pasta, quando: no_login, manual ou horario, reiniciar) e a remoção: grava ~/.config/systemd/user/<nome>.service e .timer, valida com `systemd-analyze --user verify`, recusa nome gros-*, comando do piso e sobrescrever unidade que não criou.
2. rede_teste, com alvos fechados: gateway, cada servidor DNS resolvendo um nome conhecido, HTTPS até archive.ubuntu.com, packages.ros.org, downloads.claude.ai e o Flathub, com tempos, portal cativo e relógio errado (que quebra o TLS). Não aceita host livre.
3. agente_rotina (listar, pausar, retomar, horario): mascara e desmascara o timer certo, de sistema ou de usuário, pelo mapa ROTINAS de agent/operar.py, e muda a hora por drop-in dentro da janela do perfil. Não cria rotina com IA que escreve.
4. repositorio_listar: `gros repos estado` em JSON mais as outras fontes do apt e os remotos do Flatpak, dizendo de quem é cada uma e por que está fora. repositorio_adicionar é piso, então só prepara: baixa a chave, compara com a impressão digital informada e diz de onde veio, monta o deb822 com Signed-By e prioridade -1 para o resto, e deixa pendência com o comando para o dono. Recusa fonte sem assinatura.
5. rede_configurar (ativar, desativar, ip_fixo, dhcp, dns, porta_abrir, porta_fechar): nmcli com volta automática se a rede cair; abrir porta só para a rede local e com clique do dono; nunca pede nem mostra senha de Wi-Fi.
6. dev_banco: liga pelo `gros svc`, cria usuário do banco com o nome do Linux e autenticação por soquete (nenhuma senha na mão do agente), cria o banco e devolve a URL; apaga só banco que ela criou, com clique. dev_versao_instalar: usa o gerenciador do k39, se existir, fixando no arquivo do projeto. dev_container (criar, listar, parar, apagar): podman sem root, imagem do Humble ou Jazzy fixada por digest, com pasta própria em vez da casa inteira.
Entregue no relatório a linha para o subagente sysadmin (k26). No fim, `make mcp-doc`; docs/gros-mcp.md é gerado: em conflito, regenere. NÃO mexa no servidor (k13), em svc.py (k07) nem nas rotinas (k12).

## Prova

pytest com nmcli, systemctl e podman falsos: unidade inválida não fica; comando do piso e nome gros-* recusados; rede que cai volta sozinha; chave com impressão errada recusada; repositório novo vira pendência e nunca fonte ativa. Na forja: serviço de usuário criado, rodando e removido; rede_teste de verdade; banco criado e apagado.
