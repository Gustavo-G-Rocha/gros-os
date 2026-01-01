# k39-web-e-editor: Web e editor da Full: versões de Node e Elixir por projeto, pnpm, Angular CLI, Node-RED e extensões do VS Code

- Prioridade 2 · uso da forja: pesado · prova em VM: não
- Depende de: k00-terreno
- Arquivos principais: externos/ (gerenciador de versões, npm do GROS e node-red: receitas novas); tools/gros/cli/_dev_web.py e _dev_elixir.py (novos); iso/ganchos/apps-50-web.sh (novo); packages/metapacotes.ini (gros-dev-web e gros-editor); tests/test_web.py (novo); docs/adr/0047-web-e-editor.md (novo)
- Lacunas que fecha: base-e-pacotes/4.1-dev-web, cli/4.3-svc-node-red, ros-desempenho/7.1-node-red, programas/8.2-node-gerenciador, programas/8.2-pnpm-angular, programas/8.2-node-red, programas/8.2-elixir-hex-phoenix, programas/8.7-vscode-extensoes, instalador-e-riscos/10-5-dev-web, instalador-e-riscos/10-5-vscode

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k39 -b wp/k39-web-e-editor noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, packages/metapacotes.ini, externos/LEIA-ME.md, os ADRs 0004, 0007 e 0016 e o plano (docs/PLANO_MESTRE_GROS.md) 4.3, 8.2 e 8.7. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k39 make teste`; chroot na fila de vagas). Download com versão fixada e sha256; nunca `npm -g` com sudo. Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0047.
PRÉ-REQUISITO: wp/11 e wp/02 juntos.

CONTEXTO. São itens F do plano (vêm na Full), e a nota do gros-dev-web promete tudo para um `gros dev web preparar` que não existe.
1. GERENCIADOR DE VERSÕES. O ADR 0016 deixou a escolha para o Gustavo (fnm ou mise). Se ele não respondeu, siga com o mise, que também cobre Erlang e Elixir, numa receita só em externos/, para trocar sem mexer no resto. Instalar não pode mudar o node do sistema nem o ambiente de quem não usa.
2. PNPM E ANGULAR CLI num .deb nosso com prefixo /opt/gros/npm, lockfile versionado e links pnpm e ng em /usr/bin, sem baixar nada na máquina do usuário.
3. NODE-RED com versão fixada, unidade de USUÁRIO node-red.service escutando só em 127.0.0.1:1880, desligada por padrão. `gros svc start|stop node-red` funciona pelo que o k07 fez em svc.py e na tabela servicos.tsv: se ele ainda não estiver junto, entregue só a unidade. O `gros mode ros` já cita node-red.service entre os do sistema: avise se precisar mudar o escopo.
4. ELIXIR: `gros dev elixir preparar` (Hex, rebar e phx_new com versões fixadas, por usuário e repetível) e `gros dev web preparar|status`, em tools/gros/cli/_dev_elixir.py e _dev_web.py (o k00 criou o dev.py que carrega esses arquivos). Na Full, o que for do sistema entra pelo gancho iso/ganchos/apps-50-web.sh.
5. VS CODE: lista versionada de extensões (C/C++, Python, ROS, PlatformIO, C#, Java, Elixir, Angular, ESLint, Docker), com a licença de cada uma conferida; instaladas uma vez por usuário no primeiro login, repetindo quando houver rede, ou por .vsix baixados na montagem. Escolha, meça o peso no login e registre. O tema é do k16.
Em packages/metapacotes.ini mexa só em gros-dev-web e gros-editor, sem tocar em `desligar` e `por_soquete` (k07). Não crie opção de CLI que receba caminho.

## Prova

Num chroot, como usuário novo e sem rede: `ng version`, `pnpm -v` e o gerenciador respondem; um projeto fixa outra versão do Node sem mudar a do sistema; Node-RED sobe só em 127.0.0.1 e para; `mix phx.new` cria um projeto. Na VM com a Full: `code --list-extensions` traz a lista depois do primeiro login.
