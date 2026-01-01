# Roteiros do Gustavo

Cada roteiro é uma tabela: o passo, o que fazer, o que tem que aparecer, o que fazer se não aparecer e o resultado.
Você não precisa entender o motivo de nada. Se um passo não for claro, o defeito é do roteiro: me diga qual foi.

Na ordem de uso:

| Ordem | Roteiro | Onde roda | Quando |
|---|---|---|---|
| 1 | [00 — Coleta de hardware](00-coleta-de-hardware.md) | nos PCs reais, no sistema que já está neles; só lê | já pode |
| 2 | [01 — Instalar o GROS numa VM](01-instalar-iso-em-vm.md) | VM, no PC A | quando eu entregar a ISO com o sha256 |
| 3 | [07 — `gros sim` e `gros bench`](07-sim-bench.md) | na VM do 01 | depois do 01 |
| 4 | [02 — O Claude como operador](02-agente.md) | na VM do 01; pede o seu login | depois do 01 |
| 5 | `04-injecao-de-prompt.md` (chega com k11) | na VM do 01; pede o seu login | depois do 02 |
| 6 | `03-portao-de-instalacao-real.md` | não roda: é a lista dos 10 critérios que você lê e aprova | depois de todos os de cima |
| 7 | [05 — GROS no PC A](05-pc-a-real.md) | **PC real** | só com o Portão (03) aprovado |
| 8 | [06 — GROS no note B](06-note-b.md) | **PC real**; a parte 1, de medir o Ubuntu, já pode | só com o 05 aprovado |
| à parte | [08 — A primeira vez da CI](08-primeira-ci.md) | no site do GitHub | quando eu avisar que a CI nova chegou lá |

- **"chega com kNN"** quer dizer: ainda não existe, e o pacote de trabalho kNN é quem traz.
- **"falta"** quer dizer: ninguém testou ainda. Nunca é um resultado bom nem ruim.
- Senha, chave do BitLocker e códigos de login nunca entram nestes arquivos nem na conversa.

## Para quem mantém

- `tests/test_checklists.py` confere cada comando `gros` e `lab/vbox/vm.py` contra o programa de verdade, cada caminho
  contra o repositório, os textos das telas do 01 contra o código e o formato das tabelas. Mudou um texto de tela? O
  teste diz qual roteiro ficou velho.
- Texto que não é nosso (Calamares, VirtualBox, Windows, mensagens do Ubuntu) o teste **não** confere: está na lista
  `DE_FORA`, e só uma VM mostra se mudou. Frase nova em negrito ou entre aspas no 01 ou existe no código, ou entra lá.
- O que ainda não existe leva "chega com kNN" na mesma linha. Ao juntar o pacote, tire a marca.
- Quem entrega uma ISO preenche o nome e o sha256 esperado no começo do 01.
