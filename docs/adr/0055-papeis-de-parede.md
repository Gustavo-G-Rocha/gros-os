# ADR 0055 — Os papéis de parede do Gustavo

- **Data:** 23/12/2026 · **Estado:** aceito (falta ver na VM) · Decisão 15 · Substitui a parte de papel de parede do ADR 0053

## Decisão

As 22 imagens que o Gustavo escolheu viram 12 papéis do Plasma. Cada um tem a imagem de dia e a de noite e troca com o tema. O
padrão (`gros-escuro-A-v4` com `gros-claro-A-v1`) vai no `gros-theme`; os outros 11, no pacote novo `gros-wallpapers`, que a Full
traz como recomendado: dá para tirar sem mexer no resto. O papel desenhado por código (`theme/papel.py`) saiu.

- **Pares** (`theme/parede.py`). O critério foi o olho, ou o corpo, cair quase no mesmo lugar nas duas imagens. São 12 escuras e
  10 claras, então duas claras servem a dois pares. No padrão valeu mais a claro-A-v1: na A-v4 o olho casa melhor, mas ela tem uma
  mancha solta no ombro e uma emenda visível no fundo. A claro-C-v1 anda para o outro lado e ficou no par "vai e volta".
- **Nomes** pela pose e um número ("GROS Onça de frente 2"): ficam juntos na lista e dá para falar deles.
- **Recortes:** 3840x2160, 2560x1440, 1920x1080, 2560x1600 (16:10), 3440x1440 (21:9) e 1600x1200 (4:3), sempre encostados na
  direita. A 21:9 não cabe na imagem original: nas de meio rosto o fundo liso da esquerda foi esticado, sem tocar na onça; nas de
  frente sai um pouco em cima e embaixo; nas andando, só em cima.
- **2560x1440 existe por um empate:** nessa tela a conta do Plasma dá o mesmo para a 4K e a 1080p, e ele ampliava a 1080p.
- **JPEG com qualidade 90, sem subamostrar cor.** O grão das imagens esconde o degradê: ampliando o contraste 8 vezes, a 90 não
  mostra faixa que a original não tenha, e a 95 dobra o tamanho sem diferença visível. O Qt lê JPEG sem plugin.
- **Sem metadado nenhum.** O `copyright` dos dois pacotes diz que as imagens foram feitas com IA generativa.
- **Tamanho:** 34 MB no repositório; 3,3 MB no `gros-theme` e 34 MB no `gros-wallpapers`. O limite era 60 MB.

Fundo do login, tela de bloqueio e área de trabalho nova usam o padrão. O GRUB continua sem papel (ADR 0053).

## Custo na entrada da sessão

Medido com o leitor do Qt numa máquina do GitHub (mediana de 15 leituras; pico de memória do processo):

| Arquivo → tela | Tempo | Pico | Imagem na memória |
|---|---|---|---|
| 4K → 4K | 29 ms | 67 MB | 33 MB |
| 4K → 1920x1080 | 16 ms | 19 MB | 8 MB |
| 1920x1080 → 1920x1080 | 6 ms | 19 MB | 8 MB |
| para comparar: a mesma 4K em PNG → 4K | 88 ms | 98 MB | 33 MB |

O Plasma 6.6 lê o papel em outra thread e já no tamanho da tela, então a 4K não ocupa 33 MB numa tela de 1080p. A exceção é quem
nunca escolheu papel: ali ele abre a imagem inteira, na thread da tela, só para ver se ela existe (`useSingleImageDefaults`). É
por isso que a 1920x1080 vai junto: nessa tela o passo cai de 29 para 6 ms.

## Como trocar ou acrescentar uma imagem

Ponha o nome dela em `ORIGINAIS` (`theme/preparar-papeis.py`), rode `python theme/preparar-papeis.py PASTA nome-da-imagem`,
ajuste `PAPEIS` (`theme/parede.py`) e olhe a folha `wallpaper-todos.jpg` do `make galeria`. Se for o padrão, acerte também `OLHO`,
de onde os testes tiram que o cartão do login não cobre o olho.

## Evidência

`tests/test_identidade.py` (as 22 em pares, tamanhos, metadado, nada cortado em cada recorte, cartão do login longe do olho) e
`tests/identidade-chroot.sh` (o próprio Plasma dizendo que imagem usa em 11 telas, nos dois temas, para os 12 papéis; a lista da tela
de escolha; o login em quatro telas; e a tela de bloqueio).
