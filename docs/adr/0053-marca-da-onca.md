# ADR 0053 — A onça-pintada é a logo e o papel de parede

- **Data:** 22/12/2026 · **Estado:** aceito (falta ver na VM e na ISO final) · Decisões 14 e 15
- Substitui, no ADR 0008, as três opções de logo e as três de papel de parede. O resto daquele ADR continua valendo.

## Decisão

Em 22/12/2026 o Gustavo pediu a logo "baseada em uma onça", descartou os papéis de parede antigos e delegou a escolha entre os
desenhos à IA. Depois de júri e refino ficaram:

- **Logo:** a onça de frente (`theme/onca.py`). O rosto é um caminho só, com olhos, nariz e manchas vazados, e por isso a versão
  de uma cor é o mesmo desenho. Os tamanhos de barra (16, 22 e 24 px) têm desenho próprio. A palavra GROS é desenhada, sem fonte.
- **Papel de parede:** o olho da onça na borda direita (`theme/papel.py`). De noite é a onça-preta, de dia a pintada. É escuro e
  liso onde ficam os ícones, e tem uma imagem por proporção de tela.
- **Licença de desenho:** a onça de verdade tem manchas cheias na cara e rosetas no corpo. A logo leva uma roseta na bochecha
  porque a roseta com ponto no meio é o que separa a onça dos outros gatos.
- **Ficaram de fora:** `b-placa` e `f-olhar` (logos), `w1-lidar` e `w2-pelagem` (papéis). Estão só no laboratório.

## Onde cada peça entra

| Peça | Onde | Por quê |
|---|---|---|
| logo com placa escura | ícone `gros`, splash claro, ícone da janela do instalador | âmbar não vai direto em fundo claro (regra 6.2.1), e o painel pode estar claro ou escuro |
| desenho próprio de 16, 22 e 24 px | `gros` e `gros-symbolic` nesses tamanhos | o grande reduzido borra a roseta; de 32 px para cima vale o grande |
| uma cor | ícone `gros-symbolic` | o Plasma e o GTK pintam com a cor do tema |
| símbolo sem placa | splash escuro, barra lateral do instalador | só em fundo escuro |
| nome para fundo escuro ou claro | Plymouth, GRUB, login, instalador, Boas-vindas | — |

- **GRUB sem papel de parede.** Em 800x600 o menu taparia o olho: o fundo é liso, com o nome no alto.
- **Papel por proporção.** O Plasma 6.6 (`findPreferredImageInPackage`) escolhe a imagem de proporção mais perto da tela e corta
  a sobra dos dois lados; com um 16:9 só, a tela 16:10 e a 4:3 perderiam o focinho. A tela de login faz a mesma conta no
  `Main.qml`. No `theme.conf`, `fundoEscuro` e `fundoClaro` aceitam a pasta (com `/` no fim) ou o caminho de uma imagem.
- **Limite do 4:3.** O desenho tem largura fixa: em 1600x1200 o ombro entra no terço esquerdo pelo canto de baixo. A primeira
  coluna de ícones continua no liso. O mesmo acontece, bem menos, no 16:10.
- **Boas-vindas** lê os SVGs de `/usr/share/gros/marca` com o leitor de imagem do Qt. Sem eles (ou sem o `qt6-svg-plugins`, que o
  `gros-theme` recomenda), volta a etiqueta de texto. Nenhuma dependência nova.

## Como trocar por uma imagem do Gustavo

A arte só entra por duas funções do `theme/identidade.py`, e um teste confere que ninguém desenha por fora:

- `arte_marca(tokens)` devolve os SVGs `logo`, `simbolo`, `mono`, `nome-escuro` e `nome-claro` (e, se houver, `logo-16`, `mono-16`
  e os de 22 e 24; sem eles, o ícone pequeno sai do grande);
- `arte_papel(tokens, modo, largura)` devolve o SVG de 2160 de altura na largura pedida.

Imagem pronta (PNG ou JPEG) vai embrulhada, com o lado que não pode ser cortado no `preserveAspectRatio`:

```python
b64 = base64.b64encode((AQUI / "arte" / f"papel-{modo}.jpg").read_bytes()).decode()
return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {largura} {ALTURA_PAPEL}"><image width="{largura}" height="{ALTURA_PAPEL}" '
        f'preserveAspectRatio="xMaxYMid slice" href="data:image/jpeg;base64,{b64}"/></svg>')
```

Papel pede 3840x2160 ou mais. Logo em pixels não serve para `mono`: peça o desenho em vetor. Os testes da seção "a onça" do
`tests/test_identidade.py` descrevem esta arte e mudam junto; depois, `make galeria`.

## Evidência

`tests/test_identidade.py` (traçado igual ao aprovado, sem cor escrita, saída repetível, tamanhos pequenos, terço esquerdo,
cartão do login longe do olho), `tests/identidade-chroot.sh` (Plymouth, login em quatro telas, instalador, GRUB, e o próprio
Plasma dizendo que imagem usa em cada tela e desenhando o ícone nos dois temas) e a galeria em `docs/evidencias/galeria/`.
