# k13-mcp-base: gros-mcp: a base que as ferramentas novas usam (tarefa longa, confirmação, imagem) e histórico único (portão 4c)

- Prioridade 1 · uso da forja: leve · prova em VM: não
- Depende de: nada nesta lista
- Arquivos principais: agent/mcp/gros_mcp/servidor.py, registro.py, executar.py, auditoria.py e doc.py; agent/mcp/gros_mcp/ferramentas/ (as 11 que existem); agent/registro.py; agent/hooks/auditoria; packages/gros-mcp/postinst; tests/test_mcp.py; tests/fumaca-mcp.sh; docs/adr/0011-gros-mcp.md
- Lacunas que fecha: cli/5.12-changes-com-gros-mcp, agente-niveis/5.4-registro-do-que-nao-e-sistema, mcp/5.5-servico-controlar-fura-piso (lado do servidor), mcp/5.5-historico-unico, mcp/5.5-confirmacao-por-ferramenta, mcp/5.5-base-para-as-que-faltam, mcp/5.5-pacotes-indice-do-apt-vazio, mcp/5.5-sistema-logs-periodo, mcp/H-sistema-estado-modo-ros, mcp/5.5-agente-estado, mcp/5.5-pacote-buscar-fornecedor, rotinas-e-distro/5.12-historico-unico, hooks-skills-ui/5.7-historico-nas-skills

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k13 -b wp/k13-mcp-base noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0011 e 0012 e o plano (docs/PLANO_MESTRE_GROS.md) 5.5 e 5.12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k13 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01; as classes das 74 ferramentas já estão em MCP_GROS): entregue um parágrafo para o STATUS. Decisões no ADR 0011.
PRÉ-REQUISITO: wp/06, fx-mcp e fx-agente juntos.

CONTEXTO. O gros-mcp é o servidor de ferramentas do Claude (Python, só biblioteca padrão, stdio) em agent/mcp/gros_mcp, com 28 das 74 ferramentas do plano. k18, k19, k26, k32, k33, k34, k36 e k42 esperam por este: entregue a parte A primeiro, em commits próprios.

A. BASE
1. ferramentas/__init__.py descobre os módulos sozinho; doc.py aceita mais de um arquivo por área; o 28 fixo em tests/test_mcp.py e tests/fumaca-mcp.sh vira contagem do registro.
2. Contexto.mudar() tira snapshot em toda escrita; o certo é só nas classes sistema e sensivel. Marca na ferramenta para 'só mexe na pasta do usuário': sem snapshot da raiz, mas com o valor anterior guardado no registro.
3. ctx.tarefa(...): trabalho longo por `systemd-run --user --collect`, com limite de memória e log em arquivo; a ferramenta tem ação iniciar, estado e parar e responde na hora. A parada de emergência derruba essas tarefas e o programa que o servidor estiver rodando, menos o apt em andamento.
4. Resultado com bloco de imagem opcional, nas duas eras do protocolo; marca de esquema que permite quebra de linha em campo de conteúdo.
5. ctx.confirmar(titulo, texto, chave): diálogo do kdialog no molde de agent/hooks/aprovacao-na-tela; True só com clique do dono; sem tela, em rotina ou com tempo esgotado devolve False e vira pendência. O piso continua recusado pelo servidor; escreva no ADR que ferramenta de piso (distro_enviar, repositorio_adicionar) só prepara e deixa pendência com o comando exato para o dono.
6. tools/list passa a lista por `getattr(portao, 'visiveis', ...)`, se existir: é por ali que o k21 esconde a escrita no perfil Dev, sem mexer em servidor.py.
7. HISTÓRICO ÚNICO. Hoje o servidor grava em /var/lib/gros/agent/mudancas.jsonl e os hooks no registro do root: `gros changes` não vê o motivo dado ao servidor, e mudancas_listar e agente_registro não veem o que foi feito por Bash ou Edit. O servidor passa a gravar por agent/registro.py (soquete do root), com tipo, motivo, snapshot e resumo legível ('instalou: htop'); o hook auditoria reconhece mcp__gros__* e completa em vez de repetir; mudancas_listar e agente_registro devolvem o mesmo que `gros changes list --json`, com ids que servem no undo. Leia o arquivo antigo sem perder nada e aposente o chattr do postinst. Comando de Bash guarda como motivo a descrição que o Claude manda junto. Mudanças do usuário (kwriteconfig6, plasma-apply-*, flatpak --user, systemctl --user, pipx, gros theme) também entram no registro: a lista fica no hook auditoria, não no classificador.
8. Credencial em argumento, motivo, erro e comando sai como *** (redigir já existe em registro.py; o servidor não usa). simular=true não cria registro de mudança.

B. CONSERTOS nas que existem: pacote_buscar e pacote_instalar com o índice do apt vazio (a ISO sai assim) dizem que não existe: atualize antes ou avise; fornecedores lidos de /usr/share/gros/repos/*.sources, não de lista à mão (packages.microsoft.com não é reconhecido); sistema_logs com período não fica preso ao boot atual; sistema_estado diz se está em Modo ROS e usa a detecção de tomada das rotinas; agente_estado sai de operar.estado(), com pendências, gasto e rotinas de sistema; servico_controlar usa a mesma lista intocável no escopo usuario; no nível 1 a mensagem traz os comandos prontos para o dono.
No fim, `make mcp-doc`. docs/gros-mcp.md é gerado: em conflito de junção, regenere.

## Prova

pytest: uma mudança por Bash e uma pelo MCP aparecem uma vez cada, com o mesmo id, em `gros changes list`, mudancas_listar e agente_registro, e a do MCP traz o motivo; classe outro não cria snapshot; tarefa longa responde em menos de 2 s e parar encerra tudo; kdialog falso (sim, não, tempo esgotado, rotina). `sudo make fumaca-mcp` verde com as listas do apt apagadas antes.
