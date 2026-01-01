# k16-temas-dos-aplicativos: Tema GROS nos aplicativos (VS Code, RViz, Gazebo, Firefox, Kate, Konsole) e consertos que mudariam a galeria (Fase 2)

- Prioridade 1 · uso da forja: leve · prova em VM: sim
- Depende de: nada nesta lista
- Arquivos principais: theme/aplicativos.py (novo); theme/gerar.py; theme/identidade.py (favoritos); distro.conf (cores do terminal); packages/gros-theme/montar; packages/gros-desktop/raiz/etc/xdg/konsolerc; packages/gros-desktop/raiz/usr/lib/gros/ros/abrir-gui; tools/gros/cli/_simlib.py (só .rviz e gui.config); tests/test_identidade.py; tests/test_temas_apps.py (novo)
- Lacunas que fecha: identidade/6.6-favoritos-separador, identidade/6.3-konsole-cor-da-aba, identidade/6.7-konsole-tema-claro, identidade/6.7-rviz-fundo-e-grade, identidade/6.7-gazebo-gui-config, identidade/6.7-firefox-tema, identidade/6.7-vscode-tema, identidade/6.7-kate-kdevelop-realce, identidade/6.7-flatpak-tema, identidade/6.2-pares-do-esquema-kde, identidade/6.1-cores-do-terminal-nos-tokens, programas/8.7-vscode-tema

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k16 -b wp/k16-temas noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, distro.conf, os ADRs 0008, 0010 e 0015 e a seção 6 do plano (docs/PLANO_MESTRE_GROS.md). A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k16 make teste`). Regra 2: tema nunca à mão, tudo sai dos tokens do distro.conf. Sem push; não edite STATUS.md, o plano nem o classificador (k01): entregue um parágrafo para o STATUS. ADR: 0028.
PRÉ-REQUISITO: fx-identidade, fx-boasvindas-tema e o WP 04 juntos.

REGRAS DE COR (6.2): no tema claro o âmbar só preenche, nunca é texto, link nem contorno fino; texto sobre âmbar é sempre o escuro; mínimo de 4,5:1 para texto, conferido na geração.

A. CONSERTOS
1. theme/identidade.py (kicker_favoritos) junta os favoritos com vírgula, e o Kicker do Plasma 6.6 separa essa chave por ponto e vírgula: sai uma lista inválida. Corrija o gerador e o teste, que usa split de vírgula e aprova o erro.
2. TabColor dos perfis do Konsole está em [General]; o Konsole 25.12 só lê em [Appearance]. A barra de abas fica sempre visível, senão a cor âmbar do ROS e a laranja do Claude não aparecem.
3. As 32 cores do terminal estão fixas em theme/gerar.py (ANSI): passe para o distro.conf (as que copiam token derivam dele) e use a mesma paleta no realce de código.
4. Pares do esquema KDE que não passam: link visitado e texto inativo em botão no claro; texto inativo sobre a seleção dá 4,48:1. Ponha todos os pares de cada grupo em pares_obrigatorios.

B. TEMAS, num módulo novo theme/aplicativos.py chamado pelo gerar.py, nos dois modos. Se a sessão apertar, a ordem é VS Code, RViz, Gazebo, Konsole claro, Kate, Firefox, Flatpak.
VS Code: extensão 'GROS Escuro' e 'GROS Claro' para todos os usuários, já escolhida para usuário novo e trocando com o sistema. RViz: fundo e grade dos tokens em todo .rviz que o GROS abre (perfil leve, mapa, robô e o do menu), trocados numa cópia temporária conforme o tema em uso. Gazebo: gui.config gerado e passado por --gui-config em packages/gros-desktop/raiz/usr/lib/gros/ros/abrir-gui quando o usuário não deu o dele. Konsole: variante clara dos quatro perfis e troca junto com o tema, inclusive nas janelas abertas, sem processo residente. Kate: dois temas do KSyntaxHighlighting com BackgroundColor igual ao token fundo e TextSelection igual à primária, porque o KF6 escolhe sozinho o tema que casa com a paleta. Firefox: sem extensão assinada (exige conta da Mozilla); tente configuração automática em /usr/lib/firefox com CSS do GROS mais política em /etc/firefox/policies, sem travar a escolha do usuário e sobrevivendo à atualização; se não ficar bom, registre no ADR e deixe seguir o sistema. Flatpak: permissão de leitura do tema para todos.
Em tools/gros/cli/_simlib.py mexa só no .rviz e no gui.config (preparar_env é do k08). NÃO FAÇA: canto de 12 px, tela de bloqueio própria e estilo do Plasma esperam o Gustavo; painel e widgets são do k30; o prompt do ROS (bashrc-ros) é do k20; a galeria é do k29.

## Prova

`python3 theme/gerar.py --checar` cobrindo os pares novos; arquivos gerados só com cor de token; favoritos lidos com a regra do KConfig; mudar um token muda VS Code, Kate, Konsole, RViz e Gazebo. Em tela virtual na forja, Kate, VS Code e RViz abrem com as cores certas. Na VM: troca de tema com os programas abertos.
