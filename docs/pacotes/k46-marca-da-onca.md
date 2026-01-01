# k46-marca-da-onca: a onça-pintada vira a logo e o papel de parede do GROS

- Prioridade 1 · uso da forja: nenhum (máquinas do GitHub) · prova em VM: na ISO final, com a sessão principal
- Depende de: nada (a arte está pronta em `D:/gros-lab/marca/`)
- ADR: 0053 (novo) e 0008 (atualizar) · Decisões 14 e 15
- Arquivos principais: theme/identidade.py; theme/onca.py e theme/papel.py (novos); theme/galeria.py; theme/modelos/;
  tools/boas-vindas/boasvindas/janela.py; tests/test_identidade.py; tests/identidade-chroot.sh; docs/evidencias/galeria/

## Contexto

Em 22/12/2026 o Gustavo pediu a logo "baseada em uma onça" e descartou os papéis de parede antigos ("tá feio"). A escolha
entre os desenhos ficou delegada à IA. Escolhidos, depois de júri e refino:

- **Logo:** `D:/gros-lab/marca/final-a-frontal/` (`onca.py` desenha tudo; `miudos/` tem o desenho próprio de 16, 22 e 24 px,
  que precisa ser usado nesses tamanhos; veja `folha.png` e `folha-miudos.png`).
- **Papel de parede:** `D:/gros-lab/marca/final-w3-olhos/` (`desenho.py`, função `wallpaper(t, modo, largura)`; `gerar.py`
  mostra como chamar; veja `escuro.png` e `claro.png`).

Ele também está gerando imagens em outra IA e pode mandar uma para pôr no lugar. A troca tem de mexer num lugar só.

## Tarefa

1. Traga os dois geradores para `theme/onca.py` e `theme/papel.py`, só com biblioteca padrão e sem nenhuma cor escrita: tudo
   vem dos tokens (âmbar = `primaria`; placa = `fundo` do escuro; osso = `texto` do escuro; tinta = `texto` do claro). O
   traçado tem de sair idêntico ao de `D:/gros-lab/marca` (compare os SVGs). `identidade.py` chama os dois por uma função para
   a marca e uma para o papel: trocar de arte é trocar o que essas funções devolvem.
2. As três opções antigas (G articulado, Varredura, Elo; Mapa) saem do código, do pacote e da galeria, sem deixar arquivo
   `opcao-*` para trás. O git guarda a história.
3. Onde cada peça entra:

   | Lugar | O que usa |
   |---|---|
   | ícone `gros` (hicolor, pixmaps) | logo com placa; 16, 22 e 24 px com o desenho miúdo do tamanho; 32 px para cima com o grande; o SVG em `scalable` |
   | ícone `gros-symbolic` (novo, hicolor `symbolic`) | versão de uma cor, que o Plasma pinta com a cor do tema |
   | `/usr/share/gros/marca/` | logo, símbolo, uma cor, nome para fundo escuro e nome para fundo claro |
   | Plymouth, Calamares (`welcome.png`) | nome para fundo escuro |
   | GRUB | fundo liso na cor `fundo`, com o nome no alto. Sem a onça atrás do menu: em 800x600 ele corta o olho |
   | SDDM | nome no canto; o papel de parede no fundo. O cartão de login não pode cobrir o olho em 1366x768, 1280x800 e 1920x1080 |
   | splash, Calamares (`logo.png`, `icon.png`, slides) | símbolo no escuro, logo com placa no claro |
   | Boas-vindas (a etiqueta âmbar "GROS" no alto da janela) | nome com a onça, conforme o tema; sem o arquivo, volta ao texto de hoje. Nada de dependência nova sem necessidade |

4. Papel de parede em cada proporção, porque o corte automático do 16:9 come o focinho: 16:9 (3840x2160 e 1920x1080), 16:10
   (2560x1600 e 1920x1200), 21:9 (3440x1440) e 4:3 (1600x1200), claro e escuro. Confira no código do Plasma 6.6 como ele
   escolhe a imagem do pacote e prove com o próprio programa, se der sem tela. Diga quanto o `gros-theme` engordou.
5. Testes: os de hoje que falam de traço em 16 px viram testes do desenho novo (16, 22 e 24 px com o desenho próprio, placa e
   cabeça presentes); cor só de token (opacidade pode); saída igual em duas gerações; o terço esquerdo do papel, onde ficam os
   ícones, é liso; nada de `opcao-` no pacote; `COMBINACOES` descreve o que se usa agora.
6. Galeria: `make galeria` com a logo nos dois fundos e em todos os tamanhos, os papéis e as capturas novas do Plymouth, do
   GRUB e do SDDM. Abra cada imagem e olhe antes de entregar.
7. ADR 0053, curto: o que foi escolhido e por quê, por delegação do Gustavo em 22/12/2026, o que ficou de fora
   (`b-placa`, `f-olhar`, `w1-lidar`, `w2-pelagem`), a licença de desenho (roseta na bochecha) e como trocar por uma imagem dele.
   Atualize o que o ADR 0008 diz da marca, do papel e do GRUB.

NÃO FAÇA: não mexa em `docs/DECISOES.md` (mande a linha das decisões 14 e 15 no relatório), nos temas de aplicativos (k16) nem
nas capturas de VM (k29). Não crie variação nova do desenho: se algo não couber, diga qual tamanho e por quê.

## Prova

`make teste`, `make lint` e `sudo make fumaca` verdes; `tests/identidade-chroot.sh` passa e as capturas foram olhadas uma a uma;
`make galeria` refeita; Boas-vindas capturada com a marca nova nos dois temas.
