# ADR 0036 — O agente vê e ajusta o desktop pelo gros-mcp

- **Data:** 22/12/2026 · **Estado:** proposto (pacote k33; falta a prova em VM, spike F)
- Completa os ADRs 0008, 0010 e 0011. Plano mestre 5.5, 5.9, 5.15 (F) e 6.8.

## 1. Spike F: o que dá para ver no Wayland
@@SPIKE@@

## 2. Foto da tela
A foto vai para a conversa, ou seja, para a nuvem. Por isso `tela_capturar` recusa com a tela bloqueada (ou se não der para
saber), em rotina e sem sessão gráfica, e **avisa o dono a cada foto**: se o aviso não sair, a foto é jogada fora. O arquivo
vive em RAM (`$XDG_RUNTIME_DIR`), numa pasta 0700 apagada sempre. O Spectacle roda com configuração vazia, para não copiar,
abrir nem salvar conforme o que o dono escolheu para ele. É `leitura`: em qualquer nível o agente fotografa sem perguntar, e
o aviso é o freio. Os títulos das janelas também vão para a conversa, cortados e sem o que parece credencial.

## 3. Desfazer é chamar a ferramenta de novo
Snapshot da raiz não cobre o `/home`. Cada ferramenta que só mexe na conta guarda em `anterior` os **argumentos** que a
levariam de volta, e o `gros changes undo` a chama com eles (`/usr/lib/gros/mcp/voltar`), sem sudo e só num terminal. O
agente consegue escrever no histórico; como o valor passa pelo mesmo esquema e pelas mesmas recusas, forjar uma linha não
dá nada que ele já não pudesse fazer. O `tema_aplicar` ganhou o desfazer junto.

## 4. O que cada uma recusa
- `kde_config_escrever`: cofre de senhas, bloqueio de tela, atalhos (o botão de emergência está lá), regras de janela
  (esconderiam a pergunta de aprovação), avisos, acesso remoto; chave que escolhe programa a executar; `$(…)`.
  `padrao: true` tira a linha do arquivo: o `kwriteconfig6 --delete` grava `Chave[$d]`, que esconde o padrão do GROS.
- `arquivo_padrao`: programa que não existe ou não declara o tipo.
- `tela_configurar`: modo que o monitor não anuncia e desligar a última tela. Quem volta a tela depois de 15 s sem clique é
  a própria ferramenta; um timer do systemd do usuário, armado **antes** da mudança, faz o mesmo aos 25 s se ela morrer. A
  volta não respeita a parada de emergência: parar o agente não pode deixar o dono sem imagem.

## 5. Cor do tema só nesta conta
`tema_token` grava em `~/.config/gros/tokens.ini`, com as seções do `distro.conf`, e nunca no `/etc/gros/distro.conf` (piso).
O `gros-theme` leva o `theme/gerar.py` para `/usr/lib/gros/theme`, e só a parte de cor do KDE é usada. O esquema sai com o
**mesmo nome** do pacote em `~/.local/share/color-schemes`, que ganha dele: a troca dia/noite continua valendo.
Cor que reprova no contraste é recusada.

Limites aceitos: só Plasma e programas do KDE mudam (boot, login, Konsole, VS Code e papel de parede, não); se uma
atualização do GROS mudar as outras cores do tema, esta conta continua com as antigas até a próxima troca ou `padrao: true`.

## 6. Fora
`entrada_enviar` (mouse e teclado sintéticos): experimental, e nenhum portão pede.

## Como se prova
`tests/test_mcp_desktop.py` (KDE de mentira), `tests/desktop-kwin.sh` (Plasma de verdade num KWin sem tela) e, em VM,
`lab/vbox/testar-desktop.py`, que roda o mesmo `desktop_dentro.py` de dentro de um Konsole.
