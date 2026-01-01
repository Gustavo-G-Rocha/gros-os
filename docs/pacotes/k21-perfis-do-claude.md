# k21-perfis-do-claude: Perfis Dev, Operador e Rotina: sandbox no projeto, gros claude e gros ask com pedido (portões 4a e 4g)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: k00-terreno, k02-portao-e-liberacao
- Arquivos principais: agent/perfil.py (novo); agent/ganchos.py (constante da pasta); tools/gros/cli/claude.py; packages/gros-agent/raiz/usr/share/gros/agent/perfis/operador.json (novo); packages/gros-agent/raiz/etc/skel/.claude/settings.json (novo); packages/gros-agent/raiz/usr/lib/tmpfiles.d/gros-agent.conf; agent/mcp/gros_mcp/portao.py; packages/metapacotes.ini (só depende de gros-claude); tests/test_perfis.py (novo); docs/adr/0020-perfis-do-claude.md (novo)
- Lacunas que fecha: cli/5.3-claude-perfil-operador, cli/4.3-cli-sem-teste (claude e ask), cli/5.14-nivel-0-desliga-tudo (conferir), agente-niveis/5.3-perfil-dev, agente-niveis/5.3-operador-pasta-de-trabalho, agente-niveis/5.2-apparmor-do-bwrap, mcp/5.3-mcp-perfil-dev, hooks-skills-ui/5.8-gros-claude-ask, rotinas-e-distro/5.10-ia-da-rotina-so-leitura (lado do portão), rotinas-e-distro/5.12-perfil-dev-com-sandbox-e-mascara, instalador-e-riscos/10-4a-perfil-dev-sandbox

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k21 -b wp/k21-perfis-do-claude noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0003, 0011 e 0012 e o plano (docs/PLANO_MESTRE_GROS.md) 5.2, 5.3, 5.8 e 5.12. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k21 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0020.
DEPENDE do k02: o portão já chama perfil.regra(dados, ferramenta, entrada, classe, nivel) se agent/perfil.py existir.

CONTEXTO. O plano 5.3 separa Claude Dev (num projeto: sandbox ligado, sem sudo, gros-mcp só leitura) de Claude Operador (gros claude, widget, atalho, Remote). O Dev não existe: qualquer `claude` num projeto abre com tudo e, no nível 3, com sudo sem senha.
1. A MARCA DO PERFIL É A PASTA EM QUE A SESSÃO ABRIU, não uma variável de ambiente (o ADR 0011 explica: variável o agente troca, e os hooks instalados ignoram GROS_*). /var/lib/gros/agent/trabalho = Operador; qualquer outra = Dev. No hook, use a pasta de projeto que o Claude Code informa (confira na documentação oficial de hooks; CLAUDE_PROJECT_DIR), nunca o cwd, que muda com cd; no gros-mcp, a pasta em que o servidor nasceu. Constante única em agent/ganchos.py.
2. agent/perfil.py. Dev nega sudo, pkexec, ferramenta mcp__gros__ que não é leitura e abrir outra sessão do Claude (`claude`, `gros claude`: senão bastava abrir uma na pasta do Operador; o k01 dá o motivo constante), com a dica 'use gros claude'. Rotina (GROS_ROTINA começando com 'ia-') = só leitura, em qualquer nível; essa variável só restringe, então pode vir do ambiente.
3. PADRÃO DEV: sandbox do Bash ligado, escrita só no projeto, rede por lista de domínios e credenciais comuns escondidas ou mascaradas, se a versão aceitar. Configuração gerenciada vence as outras, então vai na do usuário: /etc/skel/.claude/settings.json e, para quem já existe, uma vez no login, sem sobrescrever o que houver. Confira precedência e nomes das chaves em settings e sandboxing na documentação oficial.
4. OPERADOR: /usr/share/gros/agent/perfis/operador.json, com sandbox desligado, passado por `--settings`.
5. CLI, em tools/gros/cli/claude.py (criado pelo k00): `gros claude ['pedido'] [--continuar]` e `gros ask 'pergunta'`, com o pedido como um argumento separado, nunca por shell. Recusa no nível 0, em emergência, como root e sem o Claude Code (a dica certa é `gros install claude`). A pasta gravável nasce por tmpfiles.d, com limpeza de 30 dias: a de hoje é do root e está no piso.
6. MCP: função visiveis(ferramentas) em agent/mcp/gros_mcp/portao.py (o k13 já a chama no tools/list): em Dev só leitura; chamada de escrita em Dev é recusada.
7. SANDBOX DE PÉ: `apparmor` nas dependências de [gros-claude] em packages/metapacotes.ini (só essa linha) e checagem no doctor de que o bwrap roda para o usuário.
No ADR, explique o que a marca não garante. Avise k12, k17, k25 e k30 se a pasta mudar de nome. NÃO mexa em portao-de-risco nem no JSON gerenciado (k02).

## Prova

pytest: fora da pasta do Operador, sudo e pacote_instalar são negados e sistema_estado passa; cd para a pasta não muda o perfil; abrir outra sessão em Dev é negado; GROS_ROTINA=ia-x nega escrita no nível 3; `gros claude` com aspas e $() chega intacto (claude falso). Na VM: escrita fora do projeto barrada pelo sandbox e bwrap funcionando.
