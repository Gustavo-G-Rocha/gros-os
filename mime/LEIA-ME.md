# mime/ — corpus de arquivos de teste e tipos de arquivo (plano mestre 8.3 e 11)

| Arquivo | O que é |
|---|---|
| `tabela-8.3.tsv` | a tabela-verdade da 8.3: extensão, tipo, programa do plano, programa do GROS, motivo da diferença e exceção |
| `corpus.py` | a lista de amostras (arquivo, tipo MIME esperado no Ubuntu 26.04, grupo da 8.3) e o gerador |
| `formatos.py` | os formatos binários escritos à mão (PNG, JPEG, FLAC, Ogg, MKV, 7z, ISO, TTF, certificado, MCAP...) |
| `fixos/` | os arquivos que precisam de codificador de verdade; `tests/corpus-chroot.sh --fixos` refaz todos, `--fixos-faltando` só os novos |
| `receitas.py` | as receitas dos fixos que não cabem num comando só (fonte, planilha R, RPM, MSI...) |
| `tipos-resolute.tsv` | foto dos tipos MIME do 26.04 + XMLs de tudo que a Full puxa (lista em `COM_TIPOS`, no `tests/corpus-chroot.sh`) (para a CI, que roda no 24.04) |
| `aplicativos.ini` | de onde vem cada `.desktop` citado no `mimeapps.list` (pacote do archive, Flatpak ou pacote do GROS) |
| `abrir.py` | abre um programa e diz se abriu de verdade: janela do KWin com o nome do arquivo, sem diálogo de erro |
| `abertura.ini` | os programas que não põem o nome no título e o critério de cada um |

Os tipos próprios do GROS e as ações do Dolphin estão no pacote `packages/gros-mime/`; o `mimeapps.list`
continua no `gros-desktop`. Decisões em `docs/adr/0019-corpus-e-tipos-de-arquivo.md`.

## Comandos

```
python3 mime/corpus.py gerar /tmp/corpus           # escreve o corpus
python3 mime/corpus.py listar                      # arquivo · tipo esperado · grupo
python3 tools/checar-mime.py estatico --mostrar    # confere associações (CI; sem instalar nada)
sudo tests/corpus-chroot.sh                        # validade de cada arquivo + modo sistema num 26.04 limpo
tests/corpus-ros.sh                                # arquivos ROS e ações contra o ROS 2 de verdade
gros files check --abrir 8 --relatorio X.md        # no GROS instalado, com o Plasma: abre cada arquivo
gros files check --edicao lite --abrir 8           # só os tipos cujo programa vem da Lite (--grupo cad: só um grupo)
gros files programas --grupo gros-eng-cad          # abre cada programa que o metapacote põe no menu
sudo tests/abrir-chroot.sh                         # o conferidor contra um KWin sem tela; com argumentos, programas de verdade
python lab/vbox/caso-corpus.py --vm NOME --saida PASTA     # no PC: tudo isso numa VM instalada, com pranchas das capturas
```

## Quando um arquivo reprova no `--abrir`

O relatório diz o motivo, o stderr e aponta a captura. "Nenhuma janela com o nome do arquivo; abriram: “X”" tem duas causas:
o programa abriu sem carregar o arquivo (defeito: conserte) ou carregou e não põe o nome no título. Só no segundo caso,
visto na captura, acrescente a seção dele em `abertura.ini`, com o motivo. Diálogo de erro nunca vira exceção.

## Acrescentar um tipo

1. Uma amostra em `corpus.py` (texto, função que devolve bytes, ou `fixo(...)` com receita em `RECEITAS_FIXOS`).
2. O padrão em `packages/gros-desktop/raiz/etc/xdg/mimeapps.list`, com o nome **canônico** do 26.04.
3. Se o `.desktop` é novo: a origem em `aplicativos.ini` (o pacote precisa estar na Full).
4. Se nenhum pacote da Full define o tipo: em `packages/gros-mime/raiz/usr/share/mime/packages/gros-arquivos.xml`
   (ou `gros-ros.xml`, se for do ROS), com comentário em pt_BR.
5. A linha em `tabela-8.3.tsv`. Se abre em outro programa que não o do plano, com o motivo; se não abre ou não há amostra, com a
   exceção. Exceção é o Gustavo quem aceita.
6. `python3 tools/checar-mime.py estatico` tem de dar "tudo certo"; `make teste` também.
