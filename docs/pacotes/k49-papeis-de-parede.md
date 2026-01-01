# k49-papeis-de-parede: os 22 papéis que ele escolheu, com um padrão e o resto à escolha

- Prioridade 1 · prova em VM: sim (da sessão principal) · divide o `theme/identidade.py` com o k48: aqui, só `arte_papel`, `PAPEIS`, o fundo do login e o que usa papel
- Arquivos: theme/identidade.py; theme/papel.py; packages/gros-wallpapers (novo); packages/gros-theme; docs/adr/0053; tests/test_identidade.py; tests/identidade-*.{sh,py}

## O que se sabe

(linha pessoal, fora do espelho)
  onça de frente). `gros-logo-*` não são papéis. O padrão é o `gros-escuro-A-v4.png` (rosto na borda direita; o olho fica em x≈3430, y≈846 em 3840x2160).
- Grupos: A = meio rosto na borda direita; B e os `studio` = de frente, à direita do centro; C = andando.
- No Plasma 6.6 um pacote de papel tem `contents/images` (claro) e `contents/images_dark` (escuro) e segue o tema; `findPreferredImageInPackage` escolhe a proporção mais
  perto da tela e corta a sobra dos dois lados. Por isso existem recortes próprios de 16:10 e 4:3, **alinhados à direita**.

## Tarefa

1. **Pares claro/escuro**, um por pacote de papel, com nome em português que a pessoa entenda na tela de escolha. Ponto de partida: padrão = escuro-A-v4 com claro-A-v1;
   A-v1 com claro-A-v3; A-v3 com claro-A-v4; os de frente 4 com 4; os andando 4 escuros com 3 claros (o que sobra entra sozinho, ou com o claro mais parecido repetido).
   Todas as 22 imagens têm de aparecer para ele escolher. Olhe cada par e troque se outro combinar melhor.
2. Formato: 3840x2160 em JPEG de qualidade alta (perto de 90; confira faixas no degradê escuro e aumente se aparecerem, ou use outro formato que o Plasma leia), mais 16:10 e 4:3.
   Ver que o rosto não é cortado em 1920x1080, 1366x768, 1920x1200, 3440x1440 e 1600x1200.
3. O padrão vai no `gros-theme`. Os outros, no pacote novo `gros-wallpapers`, que a Full traz por padrão. As imagens prontas ficam no repositório (público): só o que vai
   no pacote, sem metadado (EXIF, XMP, nome de gerador). Some o tamanho e diga no ADR; se passar de uns 60 MB no total, reduza com critério e diga como.
4. Fundo do login (sempre escuro) e do bloqueio, galeria, `lnf_defaults`, `kscreenlocker`: usam o padrão novo. O cartão do login não pode cobrir o olho. O GRUB continua sem papel.
5. O papel desenhado pela IA (`theme/papel.py`) sai, com o que só ele usava.
6. Papel de parede não pode atrasar a sessão: meça o tempo de decodificar e a memória do 4K, e diga no ADR.

## Prova

`tests/test_identidade.py`, `tests/identidade-chroot.sh`, `tests/identidade-plasma.py` (o próprio Plasma dizendo que imagem usa em cada tela, nos dois temas, e listando todos os
papéis), `sudo make fumaca-tema`, `make lint` (o pacote novo entra), e `make galeria` com as imagens vistas por você. Deixe em `D:/gros-lab/relatorios/k49/folha.jpg` a
folha com o padrão nos dois temas e as miniaturas de todos os papéis com os nomes.
