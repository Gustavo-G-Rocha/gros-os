# Programas externos

Programas que o plano pede e que **não existem** no archive do Ubuntu 26.04 nem como Flatpak conferido
(ADR 0004). Cada um é uma receita em `externos/<pacote>/receita.ini`; `tools/externos.py` baixa a
versão fixada, confere o sha256 e monta `dist/extras/<pacote>_<versão>_<arq>.deb`. A receita da ISO já
pega `dist/**/*.deb`. Decisões e licenças: [`docs/adr/0016-programas-externos.md`](../docs/adr/0016-programas-externos.md).

| Pacote | Programa | Versão | Como entra | Metapacote |
|---|---|---|---|---|
| `arduino-ide` | Arduino IDE 2 | 2.3.11 | .zip oficial reempacotado | `gros-embedded` |
| `micro-ros-arduino` | biblioteca Arduino do micro-ROS (ADR 0049) | 2.0.8-kilted | .tar.gz oficial reempacotado | `gros-embedded` |
| `rstudio` | RStudio Desktop | 2026.11.0+203 | .deb oficial (Posit) | `gros-estatistica` |
| `quarto` | Quarto | 1.11.9 | .deb oficial (Posit) | `gros-estatistica` |
| `duckdb` | DuckDB | 1.5.6 | .zip oficial reempacotado (a 2.x exige AVX2) | `gros-estatistica` |
| `projectlibre` | ProjectLibre | 1.9.8 | .tar.gz oficial (Java) reempacotado, no OpenJDK 21 (não roda no 25) — o .deb oficial não instala limpo | `gros-office` |
| `typst` | Typst | 0.15.1 | .tar.xz oficial reempacotado | `gros-office` |
| `hneemann-digital` | Digital (H. Neemann) | 0.31 | .zip oficial (Java) reempacotado | `gros-eng-eletrica` |
| `qcad` | QCAD, edição comunitária | 27.0.6.0 | **compilar** do código-fonte (Qt 6) — **pendente**, fora do catálogo | (`gros-eng-cad`) |
| `railway` | Railway CLI | 5.75.0 | .tar.gz oficial reempacotado | `gros-dev-web` |
| `mise` | mise (versões de Node, Elixir e Erlang por projeto) | 2026.12.15 | .tar.xz oficial reempacotado | `gros-dev-web` |
| `gros-npm` | pnpm e Angular CLI | 11.29.1 e 21.2.34 | pacotes do npm, por package-lock.json | `gros-dev-web` |
| `node-red` | Node-RED | 5.0.12 | pacotes do npm, por package-lock.json | `gros-dev-web` |
| `chrome-devtools-mcp` | servidor MCP do navegador do Claude | 1.17.0 | pacote do npm, por package-lock.json | `gros-claude-navegador` |
| `elixir-hex-phoenix` | Hex, rebar3 e phx_new | 2.8.0, 3.28.0 e 1.8.19 | arquivos oficiais do hex.pm reempacotados | `gros-dev-web` |
| `r-cran-qcc`, `r-cran-metrology` | pacotes qcc e metRology do R | 2.7 e 0.9-29-2 | **compilar** do CRAN (segundos; ADR 0041) | `gros-estatistica` |

O `mise`, o `gros-npm`, o `node-red` e o `elixir-hex-phoenix` são do [ADR 0047](../docs/adr/0047-web-e-editor.md).

## Comandos

```
make externos          # baixa (cache em build/cache/externos/), confere e monta dist/extras/*.deb
make lint-externos     # lintian: zero erro nos nossos; nos .deb do fornecedor, só relatório
sudo make compilar-externos # compila os pacotes do R num chroot limpo (uns 3 minutos); a ISO Full precisa deles
sudo tools/compilar-externos.sh qcad   # o QCAD, ainda fora do catálogo (horas; precisa de memória livre)
sudo make fumaca-externos   # instala tudo num Ubuntu 26.04 limpo e testa cada programa
sudo GROS_EXTERNOS_SO=projectlibre make fumaca-externos   # só alguns pacotes
python3 tools/externos.py guardar  # na forja: leva dist/extras para os artefatos, de onde o forja.sh iso full os pega
python3 tools/externos.py listar | conferir | baixar | montar <pacote>
```

A fumaça e a compilação pegam sozinhas a trava `/srv/gros-lab/pesado.lock` (a mesma da ISO): uma tarefa
pesada por vez na forja. Chamá-las dentro de `sudo flock /srv/gros-lab/pesado.lock ...` também funciona.

## Quatro tipos de receita

- **`tipo = deb`** — o fornecedor publica `.deb`: entra **sem modificação** (nem um byte muda). A
  ferramenta só confere sha256 e que `Package`/`Version`/`Architecture` batem com a receita.
- **`tipo = reempacotar`** — o fornecedor publica zip/tar: vira um `.deb` nosso com o programa em
  `/opt/gros-extras/<pacote>/` (sem recompilar), link em `/usr/bin`, `.desktop`, ícone e tipo MIME
  (arquivos em `externos/<pacote>/raiz/`), `copyright` com a licença e de onde veio o arquivo, e
  `postinst`/`postrm` quando precisa (ex.: perfil AppArmor do Electron).
- **`tipo = compilar`** — só quando não há binário oficial utilizável (pacote do R, que vai para
  `/usr/lib/R/site-library/<nome>` com o `construir.sh` do `r-cran-qcc`; QCAD: o site só distribui o
  binário com o teste do QCAD Professional, proprietário). `externos/<pacote>/construir.sh` compila o
  código-fonte oficial num Ubuntu 26.04 limpo (`sudo make compilar-externos`, nunca no sistema), com as
  flags do Ubuntu e `-march=x86-64` (nada de AVX2); o resto é igual ao reempacotado. `make externos`
  não compila: avisa PENDENTE e mantém o `.deb` já compilado da mesma versão.
- **`tipo = npm`** — programa publicado no npm: a receita não tem `[fonte]`, e sim um `package.json` com versões exatas
  e o `package-lock.json` dele, de onde saem os endereços e as somas (sha512) de cada pacote. Vira um `.deb` em
  `/opt/gros/<nome>` com o `node_modules` pronto. Nenhum script de instalação roda, e pacote que depende de um é recusado.

## Atualizar um programa

1. Ache a versão nova **estável** na página oficial (nada de "latest" na URL: a receita recusa).
2. Troque `versao`, `url` e `sha256` — o sha256 tem de vir **do fornecedor** (arquivo de checksums,
   resumo do GitHub, downloads.json da Posit...). Escreva em `conferencia` contra o quê conferiu e quando.
   Se o fornecedor não publica checksum, confira contra uma fonte independente (ex.: manifesto do Scoop).
3. `make externos && make lint-externos && sudo make fumaca-externos`. A fumaça roda numa CPU **sem
   AVX2** (a forja): se o binário novo exigir AVX2 (como o DuckDB 2.x), o teste `sem_avx2` reprova.

Receita do **tipo npm**: troque a versão no `package.json` (e em `versao`), rode na pasta dela
`npm install --package-lock-only --ignore-scripts` e depois `npm audit fix --package-lock-only --ignore-scripts`, e siga do
passo 3. O `tests/test_web.py` reprova versão que não roda no Node do Ubuntu. **`elixir-hex-phoenix`**: o arquivo do Hex e o do
rebar3 têm de ser os do Elixir e do OTP do Ubuntu (`hex.csv` e `rebar.csv` em `builds.hex.pm/installs/`).

## Campos da receita

`[pacote]`: `tipo`, `versao`, `revisao` (padrão `0gros1`), `arquitetura` (`amd64`/`all`), `licenca`
(SPDX), `copyright`, `site`, `fonte_codigo` (repositório + tag do código-fonte desta versão; vai no
`Source:` do copyright; obrigatório em AGPL/GPL/LGPL), `secao`, `resumo`, `descricao`, `depende`/`recomenda`/`sugere` (sintaxe do
Debian), `links` (`/usr/bin/x -> caminho/dentro/do/destino`), `excluir` (padrões do que não entra),
`instalar` (`/usr/share/... <- arquivo/do/pacote/original`), `licenca_arquivo` (arquivo do pacote
original ou `@<fonte>`).
`[fonte]` e `[fonte.<nome>]`: `url`, `sha256`, `md5` (quando é o que o fornecedor publica), `conferencia`,
`tamanho` (bytes do download; na `[fonte]`, é o que o `gros install` mostra antes de baixar),
`raiz` (pasta de dentro do arquivo), `extrair`, `destino` (fontes extras: onde o arquivo vai; `-` = só
na montagem).
`[compilar]`: `depende` (pacotes para compilar). Em `depende` do pacote, `${shlibs}` vira a lista das
bibliotecas que os binários compilados pedem.
`[teste]` (rodado pela fumaça): `versao` (a saída cita a versão), `funciona*`, `sem_avx2*`, `abre*`
(programa gráfico numa tela virtual: tem de desenhar a janela e continuar aberto; guarda a captura),
`abre_espera`, `precisa` (pacotes só do teste), `ldd_ignorar`.

Lintian: só se aceita aviso em binário de terceiro, com o motivo escrito em
`externos/<pacote>/lintian-overrides` (vai para `/usr/share/lintian/overrides/<pacote>`).
