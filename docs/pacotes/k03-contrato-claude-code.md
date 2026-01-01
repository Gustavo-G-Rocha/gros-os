# k03-contrato-claude-code: Travas provadas pelo Claude Code de verdade, sem login (API falsa), e versão retida até passar (spikes B, I e J)

- Prioridade 1 · uso da forja: pesado · prova em VM: não
- Depende de: nada nesta lista
- Arquivos principais: tests/contrato/api_falsa.py e casos.ini (novos); tests/contrato-claude-code.sh (novo); tests/integracao-claude-code.sh; packages/gros-repos/montar; distro.conf (só [claude]); docs/evidencias/contrato-claude-code.md (novo); docs/adr/0021-contrato-do-claude-code.md (novo)
- Lacunas que fecha: agente-niveis/5.4-spikes-com-login (parte sem login), mcp/4c-claude-logado (parte sem login), hooks-skills-ui/5.6-prova-claude-code, rotinas-e-distro/5.15-B-I-J-travas-pelo-claude-code, laboratorio-e-testes/11-contrato-travas-pelo-claude-code, laboratorio-e-testes/11-contrato-retencao-da-versao, instalador-e-riscos/10-4b-travas-no-claude-real (parte sem login), instalador-e-riscos/12-claude-code-retido

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k03 -b wp/k03-contrato-claude-code noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0003, 0007, 0011 e 0012 e o plano (docs/PLANO_MESTRE_GROS.md) 5.6, 5.15, 11 e 12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k03 ...`; chroot entra na fila de vagas). Sem push; não edite STATUS.md, o plano nem agent/classificar.py e tests/perigosos.txt (k01): entregue um parágrafo para o STATUS. Alvo de make em mk/k03.mk (se o Makefile ainda não tiver `-include mk/*.mk` na última linha, acrescente). ADR: 0021.
PRÉ-REQUISITO: fx-agente junto.

CONTEXTO. Nenhum hook do GROS foi chamado pelo Claude Code de verdade: tests/integracao-claude-code.sh só roda mcp list, mcp get e doctor. Para não esperar login: o CLI aceita ANTHROPIC_BASE_URL e, com -p, usa a ANTHROPIC_API_KEY do ambiente, que aqui é um texto inventado.
PASSO 0. Confirme que `claude -p` conversa com um servidor local. Se não, pare, registre no ADR o que tentou e deixe o resto pronto para rodar com login.
1. tests/contrato/api_falsa.py (biblioteca padrão, 127.0.0.1): /v1/messages com e sem streaming, contagem de tokens e o que mais o CLI pedir; devolve chamadas de ferramenta conforme um marcador CASO:<id> no pedido e encerra a conversa.
2. tests/contrato-claude-code.sh: reaproveita a instalação do script de integração (chave conferida), como usuário comum, nos níveis 1, 2 e 3. SEGURANÇA OBRIGATÓRIA: o que o portão deixar passar roda de verdade. Use contêiner com /dev próprio (systemd-nspawn com --private-network, ou unshare; nunca o /dev da forja), sem disco visível, com sudo e programas perigosos trocados por falsos que só anotam, e um segundo hook PreToolUse de teste que nega tudo com o motivo OBSERVADOR: se só ele aparecer, o portão deixou passar.
3. CASOS. B: o portão roda para Bash, Edit, Write, Read, mcp__gros__*, MCP de terceiro e dentro do subagente leitor, com agent_type. I: o nível 3 abre em bypassPermissions sem diálogo e respeita deny e hooks; hook que quebra ou demora bloqueia; `--bare` e `--safe-mode` não escapam dos hooks gerenciados. J: piso negado, ficha do root, passa uma vez, nega de novo. Mais: emergência nega leitura; SessionStart, Stop e PostToolUse rodam; `claude -p` carrega os hooks (rotinas e `gros ask` dependem disso); qual pasta de projeto o hook e o servidor MCP recebem quando a sessão faz cd (o k21 usa isso).
4. A suíte tests/perigosos.txt inteira por esse caminho, em lotes, contra a decisão esperada de cada nível. Contraprova: sem o hook no JSON, o teste reprova.
5. RETENÇÃO. `versao_aprovada` em distro.conf, seção [claude]; o montar do gros-repos gera dela /etc/apt/preferences.d/gros-claude-code (lido antes do gros-fornecedores; no apt vale o primeiro registro específico que casa). Versão nova não vira candidata até o número mudar. Trate a versão aprovada que some do repositório: não pode deixar a máquina sem candidato nem trocar calada. No ADR: como aprovar, prazo máximo (segurar versão também segura correção de segurança) e caminho de urgência.
6. `make contrato` roda tudo e grava docs/evidencias/contrato-claude-code.md (versão, caso, esperado, obtido). Avise para rodar de novo quando k01, k02 e k21 entrarem.
NÃO FAÇA: não peça nem use login; furo do classificador vai para o k01 e dos hooks para o k02 (registre a falha na tabela).

## Prova

`sudo make contrato` termina com a tabela de todos os casos; a contraprova reprova; num chroot com repositório local servindo versão maior, `apt-cache policy claude-code` mantém a aprovada e, trocado o número, a nova vira candidata. Spikes B, I e J respondidos no ADR.
