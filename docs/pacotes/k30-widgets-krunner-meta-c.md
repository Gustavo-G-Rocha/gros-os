# k30-widgets-krunner-meta-c: Widget GROS na bandeja, widget do agente sem custo parado, KRunner 'claude:' e Meta+C suspenso

- Prioridade 2 · uso da forja: leve · prova em VM: sim
- Depende de: k00-terreno
- Arquivos principais: packages/gros-desktop/raiz/usr/share/plasma/plasmoids/org.gros.sistema/ (novo); packages/gros-agent/raiz/usr/share/plasma/plasmoids/org.gros.agente/; theme/modelos/lnf/layout.js; agent/krunner-claude (novo); packages/gros-agent/raiz/usr/share/krunner/dbusplugins/ (novo); packages/gros-agent/montar.d/krunner.sh (novo); packages/gros-agent/raiz/usr/share/applications/org.gros.operador.desktop; tests/test_widgets.py e tests/test_krunner.py (novos)
- Lacunas que fecha: identidade/6.6-widget-gros, ros-desempenho/7.4-widget-gros, ros-desempenho/7.7-agente-parado, identidade/6.3-agente-em-laranja, identidade/6.5-painel-opaco-e-sombra, hooks-skills-ui/5.8-krunner, instalador-e-riscos/10-4d-krunner, hooks-skills-ui/5.8-meta-c-suspenso, instalador-e-riscos/10-4d-meta-c-suspenso

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k30 -b wp/k30-widgets-krunner noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, os ADRs 0008, 0010 e 0012 e o plano (docs/PLANO_MESTRE_GROS.md) 5.8, 6.3, 6.5, 6.6, 7.4 e 7.7. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k30 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0043.
PRÉ-REQUISITO: fx-agente, fx-boasvindas-tema, fx-identidade e fx-modo-ros juntos.
CONTRATOS, todos podendo faltar: `gros claude ['pedido'] [--continuar]` e `gros ask` (k21); `gros svc status --json` no formato {servicos:[{nome,ativo,habilitado,escopo}]} (k07); `gros agent pendencias|liberar|resolver` (k02); chave remote em `gros agent status json` (k17).

1. WIDGET GROS. Plasmoide org.gros.sistema no gros-desktop, que funciona sem o gros-agent: Modo ROS (ligar, desligar, ícone âmbar aceso quando ativo; `gros mode alternar` já existe), tema escuro, claro e automático, e serviços com ligar e parar. Leia as marcas pequenas de /run/gros/modo e $XDG_RUNTIME_DIR/gros/modo em vez de abrir um Python a cada poucos segundos. Entra em theme/modelos/lnf/layout.js com a mesma guarda knownWidgetTypes do widget do agente; no mesmo arquivo, painel opaco e sombra pequena (plano 6.5). Teste de contrato entre o id do layout e o do pacote, e qmllint.
2. WIDGET DO AGENTE (packages/gros-agent/raiz/usr/share/plasma/plasmoids/org.gros.agente): consulta a cada 20 s abrindo um Python, inclusive em Modo ROS; a meta 7.7 é custo zero parado. Consulte só com o painel aberto; fechado, leia um arquivo pequeno de estado ou espace bem. Pendências e pedidos na cor de destaque (laranja, pelo Kirigami.Theme), com texto só onde o contraste passa. Botões por pendência: liberar abre o Konsole (pede senha), dispensar resolve. Mostra se o Remote Control está ligado.
3. KRUNNER. Digitar `claude: <pedido>`: runner por D-Bus (org.kde.krunner1) em Python, ativado sob demanda, nada residente. Duas opções: 'Perguntar' (roda gros ask e mostra a resposta cortada numa notificação) e 'Abrir no Operador'. O pedido vai sempre como um argumento, nunca por shell; no nível 0, em emergência ou sem o Claude Code, explica. O k23 enxuga o krunnerrc: confira que ele não desliga este runner.
4. META+C SUSPENSO. Um terminal só: o primeiro toque cria, os seguintes escondem e mostram a mesma conversa; se ela terminou, abre outra oferecendo continuar. Meça a RAM das opções (Yakuake sem subir no login, ou Konsole com regra do KWin) e registre a escolha.
CORTE: 1 e 2 primeiro; 4 pode ficar para depois. NÃO FAÇA: não mexa no portão, no `gros svc`, no `gros mode` nem nos temas (k16).

## Prova

qmllint nos dois widgets. Runner no chroot com dbus-run-session: 'claude: oi' devolve duas opções, 'firefox' nenhuma, e um pedido com aspas e $() chega intacto. Na VM: Meta+R acende o indicador em até 2 s, nenhum processo do agente parado com o painel fechado, Meta+C mostra e esconde a mesma conversa, capturas.
