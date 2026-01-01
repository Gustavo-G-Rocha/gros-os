# k33-mcp-desktop: gros-mcp de desktop: ver a tela, janelas, chaves do KDE, programa padrão e monitores (spike F)

- Prioridade 2 · uso da forja: leve · prova em VM: sim
- Depende de: k13-mcp-base
- Arquivos principais: agent/mcp/gros_mcp/ferramentas/desktop_tela.py, desktop_config.py e desktop_tema.py (novos); agent/skills/gros-tema/SKILL.md; agent/skills/gros-instalar-app/SKILL.md; tests/test_mcp_desktop.py (novo); docs/adr/0036-mcp-de-desktop.md (novo)
- Lacunas que fecha: mcp/5.5-kde-config, mcp/5.5-arquivo-padrao, mcp/5.5-tela-capturar, mcp/5.5-tela-configurar, mcp/5.5-janelas, mcp/5.5-tema-token, hooks-skills-ui/5.9-tela-capturar, hooks-skills-ui/5.9-ferramentas-desktop, rotinas-e-distro/5.15-F-captura-e-janelas-no-wayland, identidade/6.8-antes-e-depois-pelo-agente

## Tarefa

REGRAS: worktree própria (`git worktree add D:/gros-lab/wt/k33 -b wp/k33-mcp-desktop noite-forja-vbox`, a partir da pasta principal do repositório). Leia CLAUDE.md, STATUS.md, docs/gros-mcp.md, os ADRs 0008, 0010 e 0011 e o plano (docs/PLANO_MESTRE_GROS.md) 5.5 (tabela Desktop), 5.9, 5.15 (F) e 6.8. A auditoria leu o commit acf8915: confira o que ainda está aberto. Teste na forja (`lab/vbox/forja.sh rodar k33 make teste`). Sem push; não edite STATUS.md, o plano nem o classificador (k01): use a classe de MCP_GROS e entregue um parágrafo para o STATUS. Regra 6: esquema, teste e classe. ADR: 0036.
PRÉ-REQUISITO: fx-boasvindas-tema junto (tema_aplicar completo). DEPENDE do k13: bloco de imagem no resultado, ctx.confirmar e a marca 'só mexe na pasta do usuário'.

PASSO 0, SPIKE F. Captura e janelas funcionam para o agente no Wayland? Teste num KWin de verdade sem tela (tests/kde-chroot.sh sobe `kwin_wayland --virtual`) e depois na VM, chamando como o servidor chama (processo filho do claude num Konsole): Spectacle em segundo plano, sem diálogo, e a interface ScreenShot2 do KWin (confira a autorização por .desktop). Escreva a resposta no ADR e a linha para docs/spikes.md (k24).
1. tela_capturar (tela inteira, monitor ou janela ativa, com atraso): arquivo temporário em $XDG_RUNTIME_DIR, reduzido para cerca de 1600 px, devolvido como imagem e apagado; notificação ao dono, porque a imagem vai para a nuvem; recusa sem sessão gráfica, com a tela bloqueada e em rotina.
2. janela_listar (título cortado, aplicativo, área, minimizada, pid) e janela_focar, por script do KWin carregado e descarregado por D-Bus.
3. kde_config_ler e kde_config_escrever sobre kreadconfig6 e kwriteconfig6 --notify: arquivo é nome simples, sem barra; grupo aninhado é lista; recusa kwalletrc, kscreenlockerrc e chave que executa programa; guarda o valor anterior para `gros changes undo`.
4. arquivo_padrao (tipo ou extensão, aplicativo, simular): confere que o .desktop existe e se declara o tipo, aplica com xdg-mime e devolve o anterior.
5. tela_configurar sobre o kscreen-doctor: sem argumento lista saídas e modos; valida contra os anunciados, nunca desliga a última tela e volta sozinha em 15 s se o dono não confirmar.
6. tema_token: muda um token SÓ nesta máquina, em ~/.config/gros/tokens.ini (nunca em /etc/gros/distro.conf, que é piso); leva ao sistema instalado só o gerador de cor de theme/gerar.py, recusa cor que reprova no contraste e devolve o antes e o depois.
7. SKILLS gros-tema (antes e depois com captura) e gros-instalar-app (arquivo_padrao). Entregue no relatório a linha para o subagente sysadmin (k26).
entrada_enviar (teclado e mouse sintéticos) fica fora: é experimental e nenhum portão a pede. No fim, `make mcp-doc`; docs/gros-mcp.md é gerado: em conflito, regenere. NÃO mexa no servidor (k13) nem em theme/gerar.py além de torná-lo importável (combine com o k16).

## Prova

No KWin sem tela: captura devolve imagem e não deixa arquivo; janela_listar acha o Konsole aberto; kde_config muda e o undo devolve. pytest: arquivo com barra, kwalletrc e chave que executa programa recusados; monitor volta sozinho sem confirmação. Na VM: o agente muda o tema e mostra as duas capturas.
