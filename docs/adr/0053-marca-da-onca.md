# ADR 0053 — A onça-pintada é a logo e o papel de parede

- **Data:** 22/12/2026, com a logo trocada em 23/12/2026 · **Estado:** aceito (falta ver na VM e na ISO final) · Decisões 14 e 15
- Substitui, no ADR 0008, as três opções de logo e as três de papel de parede. O resto daquele ADR continua valendo.

## Decisão

Em 22/12/2026 o Gustavo escolheu a logo: uma imagem dele, a `gros-logo-A-v4`, com o rosto de uma onça de frente numa cor só. O
desenho que a IA tinha feito saiu.

- **Logo:** a imagem, passada para curvas (`theme/onca.py`). O rosto é um caminho só, com olhos, manchas, nariz e boca vazados, e
  por isso a versão de uma cor é o mesmo desenho. O PNG dele não fica no repositório.
- **Limpo, não redesenhado:** o que tem par nos dois lados do rosto virou a média dos dois, o que tira o tremido da imagem gerada, e
  os cantos vivos foram refeitos. As duas rosetas do alto são diferentes entre si na imagem e continuam assim. O desenho coincide
  com a imagem em 99,7% (0,994 na máscara de 256 px do teste, onde a borda pesa mais).
- **16, 22 e 24 px têm desenho próprio,** na grade do pixel: orelhas, olhos com a linha que desce até o focinho, nariz e mandíbula
  solta. As manchas e o risco da bochecha saem, porque ali viram borrão.
- **A palavra GROS** continua a desenhada, sem fonte, agora com 21 de altura para um rosto de 44 (era 24 para 42): o rosto novo tem
  traço fino e a palavra pesava mais que ele. Fica na altura da cabeça, sem contar a mandíbula.
- **Papel de parede:** o desenhado por código saiu. São as imagens do Gustavo, em pares claro/escuro (ADR 0055).

## Onde cada peça entra

| Peça | Onde | Por quê |
|---|---|---|
| logo com placa escura | ícone `gros` (lançador do painel, "Sobre este sistema", Boas-vindas), splash claro, ícone da janela do instalador, `README.md` | âmbar não vai direto em fundo claro (regra 6.2.1), e o painel pode estar claro ou escuro |
| desenho próprio de 16, 22 e 24 px | `gros` e `gros-symbolic` nesses tamanhos | o grande reduzido borra as manchas; de 32 px para cima vale o grande |
| uma cor | ícone `gros-symbolic` | o Plasma e o GTK pintam com a cor do tema |
| símbolo sem placa | splash escuro, barra lateral do instalador | só em fundo escuro |
| nome para fundo escuro ou claro | Plymouth, GRUB, login, instalador, Boas-vindas | — |

- **GRUB sem papel de parede.** Em 800x600 o menu taparia o olho: o fundo é liso, com o nome no alto.
- **Papel por proporção.** O Plasma 6.6 (`findPreferredImageInPackage`) escolhe a imagem de proporção mais perto da tela e corta
  a sobra dos dois lados; com um 16:9 só, a tela 16:10 e a 4:3 perderiam o focinho. A tela de login faz a mesma conta no
  `Main.qml`. No `theme.conf`, `fundoEscuro` e `fundoClaro` aceitam a pasta (com `/` no fim) ou o caminho de uma imagem.
- **Boas-vindas** lê os SVGs de `/usr/share/gros/marca` com o leitor de imagem do Qt. Sem eles (ou sem o `qt6-svg-plugins`, que o
  `gros-theme` recomenda), volta a etiqueta de texto. Nenhuma dependência nova.

## Como trocar

A arte só entra por duas funções do `theme/identidade.py`, e um teste confere que ninguém desenha por fora:

- `arte_marca(tokens)` devolve os SVGs `logo`, `simbolo`, `mono`, `nome-escuro` e `nome-claro` (e, se houver, `logo-16`, `mono-16`
  e os de 22 e 24; sem eles, o ícone pequeno sai do grande);
- `arte_papel(modo, tamanho)` devolve o JPEG do papel padrão naquele tamanho (como trocar: ADR 0055).

**Logo nova** (rosto de frente, claro em fundo escuro, uma cor):

1. `python3 theme/tracar.py IMAGEM.png` imprime as curvas; cole no lugar de `MEIO` até `SOLTAS` no `theme/onca.py`.
2. O mesmo com `--mascara tests/dados/logo-mascara.png` grava a imagem reduzida com que o teste compara.
3. Refaça `MIUDO22` e `MIUDO16` à mão, olhando para a imagem.
4. `make tema`, copie `theme/saida/raiz/usr/share/gros/marca/logo.svg` para `docs/logo.svg` e rode `make galeria`.

O `tracar.py` pede numpy e Pillow, que o build não usa. Logo em pixels não serve: a versão de uma cor precisa do vetor.

Os testes da seção "a onça" do `tests/test_identidade.py` descrevem esta arte e mudam junto.

## Evidência

`tests/test_identidade.py` (logo igual à imagem do Gustavo, sem cor escrita, saída repetível, tamanhos pequenos, terço esquerdo,
cartão do login longe do olho), `tests/identidade-chroot.sh` (Plymouth, login em quatro telas, instalador, GRUB, e o próprio
Plasma dizendo que imagem usa em cada tela e desenhando o ícone nos dois temas) e a galeria em `docs/evidencias/galeria/`.
