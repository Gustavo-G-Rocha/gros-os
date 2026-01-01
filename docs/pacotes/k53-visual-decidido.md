# k53-visual-decidido: texto escuro no laranja, contorno âmbar, cantos de 12 px e a tela de bloqueio do GROS

- Prioridade 2 · prova em VM: sim (da sessão principal)
- Arquivos: distro.conf (tokens); theme/gerar.py; theme/modelos; packages/gros-theme e gros-desktop; docs/adr/0008; docs/evidencias/contraste-do-tema.md. A logo e o papel são do k48 e do k49.

## Tarefa

1. **16B:** no tema claro, o texto em cima do laranja (`primary`) é escuro. Medido, dá 3,71 de contraste, e o mínimo é 4,5: chegue aos 4,5 clareando o laranja do tema claro ou
   escurecendo o texto, com a menor mudança possível, e mostre a conta. O teste de contraste continua valendo; não o afrouxe.
2. **17B:** contorno âmbar no campo selecionado do tema claro. Ele sozinho quase não aparece no claro (1,55): some com algo que não dependa da cor, como 2 px de espessura e um fio escuro
   por fora, até passar dos 3:1 que o WCAG pede para foco.
3. **18B:** cantos das janelas com 12 px, em cima e embaixo, no KWin 6.6 em Wayland, sem depender de um efeito de terceiro que quebra a cada versão do KDE. Veja o que o Breeze
   da 6.6 já permite, uma decoração Aurorae nossa, e o Klassy; escolha pelo que sobrevive a uma atualização do Plasma e diga o plano de queda: se a decoração não carregar, a janela sai com a
   do Breeze, nunca sem barra. Janela maximizada e encostada não tem canto. Meça o custo na GPU do laboratório.
4. **20B:** tela de bloqueio só do GROS (QML do tema global), com a cara do login: relógio, avatar, senha, teclado (ABNT2), Caps Lock, sessão de outro usuário, mídia tocando. **Ela protege o
   PC:** a senha continua com o `kscreenlocker` e o PAM; o QML não vê nem guarda nada. Se o QML falhar, cai na do KDE, e isso é provado quebrando o arquivo de propósito. Tela preta,
   ou desbloqueio sem senha, é defeito bloqueante. Dois monitores, 1366x768 e 4K, tema claro e escuro.
5. **19A** não muda: login sempre escuro.

## Prova

`tests/test_tema_e_pacotes.py`, `make galeria` com cada imagem vista por você, `kscreenlocker_greet --testing` numa tela virtual com o QML bom e com o quebrado, `sudo make fumaca-tema`. Folha
única em `D:/gros-lab/relatorios/k53/folha.png` (antes e depois) para mostrar ao Gustavo.
