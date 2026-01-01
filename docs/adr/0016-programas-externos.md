# ADR 0016 — Programas de terceiros sem .deb no archive nem Flatpak

- **Data:** 23/11/2026 · **Estado:** aceito (WP 11; as escolhas estão em "Decisões tomadas")

- **Atualização de 22/12/2026 (ADR 0024):** os externos são `Recommends`, não `Depends`. As receitas vão no pacote
  `gros-externos`, e o `gros install` baixa, confere e monta na máquina instalada.
- **Atualização de 22/12/2026:** escolher entre fnm e mise é a decisão nº 31 de `docs/DECISOES.md`; o Java do
  ProjectLibre é a nº 32 e o QCAD, a nº 33.

## Contexto
A conferência do ADR 0004 achou programas que o plano (8.2–8.5) dá como instalados na Full e que não
têm `.deb` no archive do Ubuntu 26.04 nem Flatpak conferido: Arduino IDE 2, RStudio, Quarto,
ProjectLibre, DuckDB, Typst, Digital e QCAD. Pela ordem de canais do ADR 0001, o próximo canal é o
**nosso APT**: o binário oficial do fornecedor, com versão fixa e sha256 conferido.

## Decisão
- Cada programa é uma **receita declarativa** em `externos/<pacote>/receita.ini` (versão, URL, sha256,
  contra o quê o sha256 foi conferido, licença, dependências, testes). `tools/externos.py` baixa para
  `build/cache/externos/`, confere o sha256 (e o md5, quando é só isso que o fornecedor publica) e gera
  `dist/extras/*.deb`. `make externos` roda tudo; a receita da ISO já leva `dist/**/*.deb`.
- **Receita pendente** (`pendente = <motivo>`): pronta, mas fora do catálogo; `make externos` pula.
- **Três tipos.** `deb`: o fornecedor publica `.deb` que instala limpo no 26.04 → entra **sem mudar um
  byte** (a ferramenta só confere sha256, `Package`, `Version` e `Architecture`). `reempacotar`: zip/tar
  oficial → `.deb` nosso, programa em `/opt/gros-extras/<pacote>/` (como o ROS em `/opt/ros`), link em
  `/usr/bin`, `.desktop`, ícone, tipo MIME, `copyright` com a licença e a origem, versão
  `<upstream>-0gros1` (perde para um `.deb` do Ubuntu da mesma versão, se um dia existir). O `Source:` do
  `copyright` aponta o **código-fonte da mesma versão** (`fonte_codigo`: repositório + tag), obrigatório em
  binário AGPL/GPL/LGPL que redistribuímos; o ProjectLibre (CPAL) não publica tag do 1.9.8 (o git do
  SourceForge para no v1.6.2), então fica o site. `compilar`:
  só quando não há binário oficial utilizável — o código-fonte oficial é compilado sem mudanças num
  Ubuntu 26.04 limpo (`sudo make compilar-externos`, chroot descartável, trava
  `/srv/gros-lab/pesado.lock` — a mesma da ISO), com as flags do Ubuntu e `-march=x86-64`; daí em diante é igual ao
  reempacotado. `make externos` não compila: avisa PENDENTE e mantém o `.deb` já compilado.
- Nunca recompilamos nem fazemos *strip* de binário de terceiro. Lintian: **zero erro** nos nossos; o
  que é inevitável em binário de terceiro (`dir-or-file-in-opt`, `embedded-library`,
  `unstripped-binary-or-object`, `statically-linked-binary`) vai em `externos/<pacote>/lintian-overrides`
  com o motivo. Os `.deb` do fornecedor não são nossos: o lintian só informa (`make lint-externos`).
- **`.deb` reprodutível:** mesmo commit e mesmos arquivos baixados dão o mesmo sha256, em qualquer clone (tudo
  leva a data do último commit da receita, inclusive o que vem de `raiz/`). Conferido em 22/12/2026 na forja com
  dois clones: DuckDB, Digital, ProjectLibre, Railway e Typst iguais byte a byte.
- Metapacotes: campo novo `externo` no `metapacotes.ini` → `Depends`. Com `GROS_SEM_FORNECEDOR=1` ou
  `GROS_SEM_EXTERNOS=1` vira `Suggests` (montar sem baixar nada de fornecedor). O gancho
  `iso/ganchos/repos-50-externos.sh` para a montagem da ISO cedo se faltar um externo pedido.
- **Uma tarefa pesada por vez na forja.** A fumaça (copia um chroot e instala ~2 GB) e a compilação pegam
  sozinhas o `/srv/gros-lab/pesado.lock`, a mesma trava da ISO (`tools/trava-pesado.sh`); se quem chamou já
  a segura (`sudo flock /srv/gros-lab/pesado.lock make fumaca-externos`), não esperam por si mesmas.
- **Nada que exija AVX2.** A fumaça (`sudo make fumaca-externos`) roda numa CPU sem AVX2 e tem teste
  `sem_avx2`; numa CPU com AVX2, usa `qemu-x86_64 -cpu IvyBridge`.

## Programas, versões e licenças (conferidos em 22/11/2026)

| Pacote | Versão | Tipo | Licença | sha256 conferido contra | Metapacote |
|---|---|---|---|---|---|
| `arduino-ide` | 2.3.11 | reempacotar (.zip) | AGPL-3.0-only | resumo sha256 do GitHub (release) | `gros-embedded` |
| `rstudio` | 2026.11.0+203 | deb (Posit) | AGPL-3.0-only | `downloads.json` da Posit (chave `resolute`), sha256 e md5 | `gros-estatistica` |
| `quarto` | 1.11.9 | deb (Posit) | MIT | `quarto-1.11.9-checksums.txt` + resumo do GitHub | `gros-estatistica` |
| `duckdb` | 1.5.6 | reempacotar (.zip) | MIT | resumo sha256 do GitHub (release) | `gros-estatistica` |
| `projectlibre` | 1.9.8 | reempacotar (.tar.gz, Java; roda no OpenJDK 21) | CPAL-1.0 | md5 do SourceForge (o mesmo do AUR) | `gros-office` |
| `typst` | 0.15.1 | reempacotar (.tar.xz, estático) | Apache-2.0 | resumo sha256 do GitHub (release) | `gros-office` |
| `hneemann-digital` | 0.31 | reempacotar (.zip, Java) | GPL-3.0-only | sem checksum do autor; manifesto independente do Scoop | `gros-eng-eletrica` |
| `qcad` (edição comunitária) | 27.0.6.0 | compilar (Qt 6) — **pendente** | GPL-3.0-or-later (+ partes CC-BY-3.0, MIT, BSD-2, domínio público) | sha512 do PKGBUILD oficial do Arch Linux | fora do catálogo até compilar (`gros-eng-cad`) |
| `railway` (Railway CLI) | 5.75.0 | reempacotar (.tar.gz, estático) | MIT | resumo sha256 do GitHub (release) | `gros-dev-web` |

Ícone e texto de licença baixados à parte (Arduino IDE, DuckDB) ficam fixados pelo objeto git da tag
(`git hash-object` conferido contra a árvore da tag no GitHub).

## O que a conferência mostrou (muda o que o plano supunha)
1. **DuckDB 2.x exige AVX2.** Desde a 2.0.0 o binário oficial da linha de comando é compilado para
   x86-64-v3 (PR duckdb#24391; issue duckdb#27691 aberta). A 2.0.1 morre com "Illegal instruction" na
   forja; o note B (Ivy Bridge) não tem AVX2. Fica a **1.5.6**, a mais nova sem nenhuma instrução AVX.
2. **O `.deb` oficial do ProjectLibre não instala num 26.04 limpo**: o `postinst` chama
   `xdg-desktop-menu install`, que falha sem `/etc/xdg/menus` ("No writable system menu directory
   found") — conforme a ordem do apt, derrubaria a ISO. Ele também traz um Java próprio parado no
   OpenJDK 21.0.7 (abril/2025). Usamos o pacote genérico oficial do mesmo release (só os `.jar`) com o
   **OpenJDK 21 do Ubuntu** (`openjdk-21-jre`, 21.0.13 em `resolute-updates`/`-security`), que recebe
   correção de segurança. **Não** serve o `default-jre`: no 26.04 ele é o OpenJDK 25, e o ProjectLibre 1.9.8
   chama `System.setSecurityManager`, que desde o Java 24 sempre lança exceção (JEP 486) — morre em ~15 s
   com tela preta (a revisão `0gros1` saiu assim; achado da revisão). Com o 21 abre e desenha a janela
   (forja, 23/11/2026). O `/usr/bin/projectlibre` chama `/usr/lib/jvm/java-21-openjdk-amd64/bin/java`
   pelo caminho, porque o `java` do PATH é o 25. Custo: o JRE 21 a mais na Full (~47 MB de download).
   O Digital (`hneemann-digital`) roda no 25 e continua no `default-jre`.
3. **`*.mpp` é áudio Musepack no shared-mime-info**; o MS Project não existe lá. O pacote `projectlibre`
   define `application/vnd.ms-project` com a assinatura OLE2 (o Musepack continua áudio) e
   `application/x-projectlibre` para `*.pod` (peso maior que o da documentação Perl). `*.ino` e `*.dig`
   também não existiam: `arduino-ide` e `hneemann-digital` definem `text/x-arduino` e `text/x-digital`.
4. **QCAD comunitário não tem binário do fornecedor.** O que o site distribui é o "QCAD com teste do
   QCAD Professional" (parte proprietária, 15 min por vez); a edição comunitária (GPLv3) só sai em
   código-fonte. Também não há Flatpak. A receita compila a 27.0.6.0 com o Qt 6 do Ubuntu (o mesmo do
   Plasma, não puxa o Qt 5), pelo mesmo caminho do pacote oficial do Arch Linux (qtjsapi → qcad →
   qcadjsapi). Na forja, em 23/11/2026, chroot, dependências, extração e CMake funcionaram, mas são ~5.000
   arquivos C++ só no núcleo, até ~1,7 GB cada; com as outras tarefas da forja o kernel matou o
   compilador por falta de memória. **O QCAD fica fora do catálogo** (`pendente` na receita) até
   compilar e passar na fumaça. A compilação agora roda numa caixa de memória (cgroup, `GROS_MEMORIA`,
   padrão: metade da RAM; uma tarefa do ninja a cada 2 GB do teto) para nunca derrubar o trabalho dos outros.
5. O Electron do Arduino IDE precisa de *user namespaces*, que o Ubuntu restringe por AppArmor
   (`kernel.apparmor_restrict_unprivileged_userns=1`). O pacote traz `/etc/apparmor.d/gros-arduino-ide`
   (só `userns`, no modelo dos perfis que o Ubuntu traz para outros apps Electron). O RStudio resolve do
   jeito dele (`chrome-sandbox` com setuid, no `postinst` da Posit).

## Também entrou
O **Railway CLI** (plano 8.2), que estava como "binário do fornecedor, Fase 5" no `gros-dev-web`.
Ficou de fora, por precisar de escolha: o gerenciador de versões do Node (fnm ou mise).

## Como os externos chegam ao repositório público (ADR 0018)
Hoje só pela ISO: a receita da ISO leva `dist/**/*.deb`. O repositório APT público (ADR 0018) só publica os `gros-*`;
`dist/extras/` fica de fora, a não ser com `tools/repo-apt.sh --incluir extras`. Os metapacotes `gros-estatistica`,
`gros-embedded`, `gros-office`, `gros-eng-eletrica` e `gros-dev-web` dependem dos externos, por isso **a CI publica os
metapacotes com `GROS_SEM_EXTERNOS=1`** (viram `Suggests`): pelo repositório público eles instalam, só que sem os externos.

| Opção | Como | Prós | Contras |
|---|---|---|---|
| **A. Ficar só na ISO** (como está) | `GROS_SEM_EXTERNOS=1` no `apt.yml` | nada a fazer; nenhuma obrigação de licença nova | quem instala pelo APT (Kubuntu existente) fica sem RStudio, Arduino IDE… |
| B. Publicar também | `make externos` na CI e `--incluir extras` (reempacotar não compila: só baixa com sha256 fixo e monta) | repositório completo | ~660 MB no Pages (RStudio 305, Arduino IDE 145, Quarto 141), 2/3 do limite de 1 GB; publicar binário AGPL/GPL/CPAL obriga a oferecer o código-fonte de cada versão; o QCAD (compilado) teria de vir da forja |

**Recomendo A** até o repositório funcionar; se um dia for B, com a hospedagem no R2 (ADR 0018).

## Decisões tomadas (22/12/2026, delegadas ao Claude; números do `docs/DECISOES.md`)
1. **ProjectLibre no OpenJDK 21** (nº 32): leva um JRE a mais na Full, ~47 MB.
2. **QCAD** (nº 33): fora do catálogo por enquanto. Compilar pede uma máquina com folga (≥16 GB).
3. **Externos no repositório público** (nº 48): A, fora dele.
4. **Padrões de arquivo** (plano 8.3; ADR 0019): `.ino` → Arduino IDE, `.dig` → Digital, `.mpp`/`.pod` →
   ProjectLibre — propostos no `mimeapps.list` conforme a tabela do plano.

## Consequências
- Atualizar um programa = trocar versão/URL/sha256 na receita, `make externos`, `sudo make
  fumaca-externos`. O teste `sem_avx2` pega binário novo que passe a exigir AVX2.
- **Todo conserto de externo sobe a `revisao`** (`0gros1` → `0gros2`…), mesmo sem mudar a versão do
  programa: com a mesma versão, um sistema já instalado nunca recebe o `.deb` novo pelo apt. Na ISO, ao
  refazer a etapa `gros`, o `iso/construir.sh` reinstala tudo que já está instalado e vem do repositório
  local (não só os `gros-*`): `apt install gros-full` não atualizaria uma dependência já satisfeita. O gancho
  `repos-50-externos.sh` só roda na etapa `repos` (carimbada): depois de mexer em `dist/extras`, use
  `--refazer repos` para conferir de novo.
- `make externos` baixa ~800 MB na primeira vez (cache em `build/cache/externos/`). Não roda na CI de testes.
- Os scripts dos fornecedores criam arquivos fora do dpkg (`/usr/local/bin/quarto`, `/usr/bin/rstudio`);
  a fumaça confere que o `purge` os tira. **Sobra conhecida:** o `postinst` do Quarto também cria o link
  `/usr/local/man/quarto.1` (no 26.04 `/usr/local/man` aponta para `share/man`, então ele fica em
  `/usr/local/share/man/quarto.1`) e o `postrm` dele não o apaga: depois de remover o Quarto sobra um link
  morto, inofensivo. Não mexemos no `.deb` do fornecedor (é usado sem mudar um byte); a fumaça mostra o link
  na instalação e avisa se ele sobrar. Se incomodar, a saída é um gatilho (`dpkg trigger`) num pacote do GROS.
- A sandbox real do Electron e o perfil AppArmor carregado só se testam em VM com o sistema instalado.
