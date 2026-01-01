# k48-logo-do-gustavo: a logo que ele escolheu, no lugar da que a IA desenhou

- Prioridade 1 · prova em VM: sim (da sessão principal) · divide o `theme/identidade.py` com o k49: aqui, só `arte_marca` e o que ela alimenta
- Arquivos: theme/onca.py; theme/identidade.py (arte_marca); docs/adr/0053; tests/test_identidade.py; tests/identidade-chroot.sh; docs/evidencias/galeria

## O que se sabe

(linha pessoal, fora do espelho)
  (âmbar no escuro), com olhos, manchas, bigode e boca vazados e a mandíbula solta embaixo. Não tem a palavra GROS.
- Já foi traçada em vetor, em `D:/gros-lab/marca/do-gustavo/`: `contorno.py` gera `lacos.npz`, `cantos_vivos.py` acha os cantos, `ajuste.py TOL` gera `pecas.json`,
  `ver.py` monta `logo-fiel.svg` (viewBox 4096) e `compara.png`. Com tolerância 1,5 a sobreposição com o original é 0,997. A imagem dele é levemente
  assimétrica (`assimetria.png`) e tem defeitos de geração no contorno (`defeitos.py`, `miudos0.png`): limpe o defeito, **não redesenhe**. Quem escolheu foi ele.
- Python com numpy, PIL e resvg_py: `D:/gros-lab/venv-win/Scripts/python.exe` (com `PYTHONUTF8=1`). Você consegue ver PNG com a ferramenta de leitura: olhe.

## Tarefa

1. `theme/onca.py` passa a guardar o traçado dele (um caminho só, `fill-rule="evenodd"`, na grade que o resto espera), com poucas casas decimais e sem cor escrita.
   Diga no arquivo de onde veio e como refazer. O desenho antigo sai: nada de duas onças.
2. **Tamanhos de barra:** desenho próprio para 16, 22 e 24 px, alinhado ao pixel, que se reconheça como o MESMO bicho: orelhas, os dois olhos, focinho e a mandíbula. As
   manchas da testa somem. Compare lado a lado com o grande reduzido, em 1x e 2x, no claro e no escuro.
3. `mono` (o Plasma e o GTK pintam), `simbolo`, `logo` com placa escura, `nome-escuro` e `nome-claro`: a palavra GROS que existe continua, com a proporção e o respiro
   refeitos para o rosto novo. Âmbar não vai direto em fundo claro (6.2.1).
4. Confira cada lugar onde entra: ícones 16 a 256 e o simbólico, Plymouth, GRUB (800x600 também), SDDM, splash, Calamares, Boas-vindas, `kcm_about`, bandeja, README e o
   ícone do lançador de aplicativos do painel. Ache o que ainda desenha a antiga (`git grep`, inclusive `docs/evidencias`).
5. ADR 0053: a logo agora é a imagem do Gustavo. Atualize a decisão, a seção "Como trocar" e a evidência; apague o que virou mentira.

## Prova

`tests/test_identidade.py` com o traçado novo (sobreposição ≥ 0,99 com uma máscara pequena guardada como dado de teste, sem o PNG dele), `sudo make fumaca-tema`,
`tests/identidade-chroot.sh`, e `make galeria` (numa máquina do GitHub, trazendo as imagens com `--traz`) com cada imagem **vista por você**. Deixe em
`D:/gros-lab/relatorios/k48/` uma folha única (`folha.png`) com a logo em todos os tamanhos e nos dois fundos, para mostrar a ele.
