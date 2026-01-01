# ADR 0018 — Repositório APT do GROS (assinado pela chave do Gustavo) e onde hospedar o APT e as ISOs

- **Data:** 23/11/2026, revisto em 22/12/2026 · **Estado:** repositório **aceito e testado na forja**; hospedagem **proposta** (espera o Gustavo)
- **Atualização de 22/12/2026 (ADR 0024):** os externos viraram `Recommends`, então os metapacotes que os pedem já
  instalam pelo APT, e o `gros install` busca o programa no fornecedor. Só `gros-robot-drivers` ainda depende de `dist/ros/`.
  Enquanto o APT não existe, a ISO leva os `gros-*` como repositório em disco.
- Plano mestre 4 (Camada A), 9.4, 12 (ISO Full > 2 GB), 14 · COMO-CONTINUAR 2.6(h) · regra 4 (segredos)

## Decisão — o repositório

1. **`tools/repo-apt.sh`** monta, a partir dos `gros-*.deb` de `dist/`, um repositório
   `resolute` / `main` para `amd64` (pacotes `all` entram no índice do amd64):
   `pool/main/<letra>/<pacote>/`, `Packages` (+ `.gz`, `.xz`), `Contents-amd64.gz`, `by-hash/` em SHA256 **e SHA512**
   (o apt do 26.04 pede pelo SHA512) e `Release` sem MD5/SHA1. Assina `InRelease` e `Release.gpg` (SHA512) com o `gpg`,
   pela chave em `GROS_APT_CHAVE` no `GNUPGHOME` do Gustavo; a senha, quando existe, vem de `GROS_APT_SENHA` por pipe.
   Antes de terminar, confere com `gpgv` contra a chave publicada **e** contra a do `gros-archive-keyring`: se o
   repositório foi assinado por uma chave que os sistemas instalados não conhecem, para ali.
   `--sem-assinatura` serve ao laboratório (cliente com `Trusted: yes`). Recusa: arquitetura que não é amd64/all,
   dois `.deb` diferentes com a mesma versão, chave DSA/RSA < 3072/vencida, apagar diretório que não fez.
   A saída é montada ao lado e trocada no fim (quem está servindo não vê meio-termo).
   **Só os `gros-*` entram.** Os programas de terceiros de `dist/extras/` (ADR 0016) e os drivers de `dist/ros/`
   (ADR 0017) ficam de fora, com aviso, a não ser que alguém peça (`--incluir ros,extras`): ver "O que vai no APT".
   **Publicar é subir a versão.** `--publicado conf` (a CI usa) lê o índice já publicado e recusa pacote com a mesma
   versão e outro conteúdo: quem já tem a 0.1.0 nunca receberia a mudança, e quem está com o índice velho levaria
   "Hash Sum mismatch" no `.deb`. O build grava a data do commit nos pacotes, então na prática todo commit publicado
   pede versão nova em `distro.conf`. Se o endereço não responde, não monta; 404 é a primeira publicação.
2. **apt-ftparchive, não reprepro:** o repositório é **função pura de `dist/`** — refeito do zero a cada rodada, sem o
   banco de dados do reprepro para guardar entre execuções da CI (o Pages não guarda nada entre publicações). A
   assinatura fica num `gpg` explícito, fácil de auditar. O reprepro ganharia quando houver várias suítes, histórico
   de versões no mesmo repositório ou pacote-fonte; nada disso existe agora. O `apt-ftparchive` já vem no `apt-utils`.
3. **Pacote `gros-archive-keyring`** (`packages/gros-archive-keyring/`): só é montado quando existe
   `chave-publica.asc` ali — **a chave pública que o Gustavo exporta; a IA nunca cria a chave real**. Sem ela, o build
   avisa (`AVISO: gros-archive-keyring NÃO montado…`) e segue com os outros pacotes. Leva:
   - `/usr/share/keyrings/gros-archive-keyring.gpg` (binária: serve ao apt e ao `gpgv`, p. ex. para conferir somas de ISO);
   - `/usr/share/gros/apt/gros.sources` (deb822, gerada de `distro.conf [apt]`), com `Signed-By` só nesta chave;
   - `postinst`/`postrm`: link `/etc/apt/sources.list.d/gros.sources` → a fonte. Não é conffile, então a versão
     seguinte troca a fonte sem perguntar; arquivo do administrador no mesmo lugar, ou o mesmo endereço já em outra
     fonte, ficam como estão (duas fontes do mesmo repositório com `Signed-By` diferente param o `apt update` —
     mesmo achado do ADR 0007). "Mesmo endereço" é a regra do `fontes` do `gros-repos`: endereço normalizado +
     suíte, estrofe por estrofe, só as ativas, inclusive em fonte que é link; `…/apt-teste` não conta como `…/apt`.
     Se a outra fonte aparece depois, a atualização do pacote tira o link. Remover o pacote tira o link (sem a chave a fonte quebraria o apt).
   O build confere a chave: só bloco **público** (bloco privado é erro, e o `make teste` falha se um aparecer no git),
   ed25519/ed448 ou RSA ≥ 3072 (o apt do 26.04 já marca `>=rsa3072,ed25519,ed448` como a política futura), não vencida.
   **Impressão digital fixada:** `distro.conf [apt] impressao_digital` diz quais chaves são as do Gustavo, e o conjunto
   tem de ser exatamente esse: chave a mais, a menos ou outra é recusada. **Vazio (como nasce), nenhuma chave é aceita**:
   uma `chave-publica.asc` sem impressão digital fixada para o build. Conferem: o build (no binário que vai no pacote),
   o `tools/repo-apt.sh` (a chave que assina e a de dentro do `.deb` do keyring) e o gancho da ISO (antes de instalar e
   depois, no arquivo que o apt lê). A fonte leva o valor em `X-Gros-Impressao`, o campo do `gros-repos` (ADR 0007).
   O valor vem do Gustavo por fora do arquivo; copiado da própria chave, não conferiria nada.
4. **Desligado até existir:** `distro.conf [apt]` tem `endereco` (provisório: `https://CONTA-GITHUB.github.io/gros-os/apt`)
   e `ligado = nao`. Desligada, a fonte sai com `Enabled: no` e o apt nem procura o endereço. O build **recusa**
   `ligado = sim` com o endereço provisório. Ligar = trocar o endereço, `ligado = sim`, subir a versão.
   **Quem recebeu a versão desligada não recebe a ligada pelo apt** (a única fonte do GROS nele é a desligada): vale
   para toda ISO montada com a chave e `ligado = nao`, e o gancho avisa isso na montagem. O passo manual, uma vez por
   máquina, é baixar o `gros-archive-keyring_*.deb` novo e `sudo apt install ./gros-archive-keyring_*.deb`; daí em
   diante vem tudo pelo `apt upgrade`. Por isso o primeiro sistema de uso diário deve sair de uma ISO já ligada.
5. **Como a chave chega aos sistemas:** ISO — gancho `iso/ganchos/gros-20-chave-apt.sh` instala o mesmo `.deb`
   (sem ele, a ISO sai com AVISO); Kubuntu 26.04 já existente — baixar o `gros-archive-keyring_*.deb` (conferir a
   impressão digital, que vai para o README do `gros-os` quando a chave chegar) e
   `apt install ./gros-archive-keyring_*.deb`, depois `apt install gros-lite`.
   O próprio repositório leva o pacote, então troca de chave chega pelo `apt upgrade`.
6. **Troca de chave:** a nova entra no mesmo `chave-publica.asc` (as duas num `gpg --armor --export` só) e em
   `impressao_digital` (as duas, separadas por vírgula); sobe a versão do distro (os pacotes têm uma versão só), sai uma
   versão do keyring, e só depois o repositório passa a ser assinado pela nova. A subchave de assinatura vence em 2 anos
   (aviso no build 180 dias antes, no `repo-apt.sh` 90 dias antes).
7. **CI** (`.github/workflows/apt.yml`, **rascunho**, só roda à mão): `make teste lint` → importa a subchave do Secret
   num `GNUPGHOME` temporário → `tools/repo-apt.sh --saida _site/apt` → apaga a chave (`if: always()`) → confere com o
   `gpgv` usando só a chave de dentro do `.deb` do keyring → publica no Pages. Ações de terceiros fixadas por commit.
   Os Secrets ficam num ambiente `apt-assinatura`. As dependências do `ci.yml` e do `apt.yml` são uma lista só,
   `tools/ci-dependencias.sh`: com duas, o `apt.yml` ficou sem as da identidade visual e o `make lint` dele quebraria.
   O `push` (comentado) só dispara quando o `distro.conf` muda na `main`, que é onde a versão sobe.

## Evidência (forja, refeita em 22/12/2026)

`sudo make fumaca-repo-apt` (`tests/repo-apt-chroot.sh`): chaves ed25519 **de teste** num `GNUPGHOME` temporário (a "boa"
com senha), cópia do repositório com a chave de teste no keyring, `python3 -m http.server` em 127.0.0.1, chroot limpo
do Ubuntu 26.04 (apt 3.2.0). Tudo apagado no fim. Resultado: **tudo certo** (saída completa em
`docs/evidencias/repositorio-apt-chroot.txt`):

| Conferido | Resultado |
|---|---|
| sem `GROS_APT_SENHA` a chave com senha não assina; sem `GROS_APT_CHAVE` não monta; chave que não é a fixada é recusada | ok |
| build do keyring: sem impressão digital fixada, ou com uma chave intrusa junto da boa, é recusado | ok |
| `--publicado`: o mesmo conteúdo passa; `gros-core` 0.1.0 com outro conteúdo é recusado | ok |
| `InRelease` e `Release.gpg` conferem com `gpgv` só com a chave de teste | ok |
| keyring **desligado** instalado: `apt update` sem erro, sem aviso novo, nem procura o endereço provisório; `gros-core` sem candidato | ok |
| keyring **ligado** (`dpkg -i` por cima troca a fonte sem perguntar): `apt update` **sem nenhum aviso novo**, `Get … resolute InRelease`, índice baixado por by-hash SHA512 | ok |
| `apt-cache policy gros-core`: `Candidate: 0.1.0` de `500 http://127.0.0.1:<porta>/apt resolute/main amd64 Packages`; origem `o=GROS,a=resolute,n=resolute,l=GROS,c=main,b=amd64` | ok |
| `apt-get install gros-core` baixa do repositório do GROS e instala; `gros version` roda | ok |
| `InRelease` adulterado → BADSIG; assinado por outra chave → NO_PUBKEY; sem assinatura → "no longer signed"; candidato não muda | ok |
| modo laboratório (`--sem-assinatura` + `Trusted: yes`) | ok |
| remoção do keyring tira link e chave; `apt update` limpo | ok |
| gancho da ISO: sem o pacote avisa e segue; com o pacote instala, liga e o apt aceita; com chave que não é a fixada a montagem para | ok |
| lintian do keyring (desligado e ligado) | sem erro; 2 avisos de "bashism" que são o awk do `postinst` |
| `tools/ci-dependencias.sh` num chroot 26.04 limpo, depois `make lint` como usuário comum | ok; remontar no mesmo commit dá os mesmos 41 `.deb`, byte a byte |

Na primeira rodada o teste pegou dois problemas que foram corrigidos: o by-hash só em SHA256 (o apt pedia SHA512,
levava 404 e caía no caminho antigo, com um `Ign:`) e a mensagem do apt 3.2 para repositório que perdeu a assinatura.
pytest (`tests/test_repo_apt.py`, no `make teste`): inclui o **caminho da CI** (primária só de certificação fora, Secret
só com a subchave exportada) e um `apt-get update` sem root contra o repositório assinado.

## Hospedagem

Tamanhos: o APT hoje tem 30 pacotes e ~0,5 MB (com os compilados da Fase 5, dezenas a poucas centenas de MB).
A ISO Lite já tem 2,6 GB e a Full passa de 8 GB. **A ISO de uso próprio leva Claude Code, Claude Desktop e VS Code,
que são proprietários (plano 14): ela não pode ficar pública.** O APT só tem pacotes `gros-*` (GPL, com o fonte no
próprio `gros-os`) — os programas de fornecedor vêm do repositório de cada um (ADR 0007).

### O que vai no APT

| Pasta | O que é | No APT público |
|---|---|---|
| `dist/*.deb` (`gros-*`) | nosso, GPL | sim; o fonte é o próprio repositório público |
| `dist/ros/` | drivers ROS que compilamos, com remendos nossos (ADR 0017) | não por padrão; `--incluir ros` depois de a licença de cada um ser conferida e com receita e remendos públicos |
| `dist/extras/` | terceiros reempacotados (ADR 0016): RStudio e Arduino IDE (AGPL), QCAD e Digital (GPL), ProjectLibre (CPAL), Quarto, DuckDB, Typst, Railway | não por padrão. Quem publica o binário AGPL/GPL/CPAL passa a dever o código-fonte **daquela versão** a quem baixou; além disso são centenas de MB no limite de 1 GB do Pages |

Efeito: a CI monta os metapacotes com `GROS_SEM_EXTERNOS=1` (ADR 0016), então `gros-dev-web`, `gros-embedded`,
`gros-office`, `gros-eng-eletrica` e `gros-estatistica` só **sugerem** os terceiros e instalam pelo APT sem eles.
`gros-robot-drivers` (campo `nosso`), e por ele o `gros-full`, só instala ou atualiza onde os `.deb` de `dist/ros/`
já estão, como na máquina que veio da ISO Full.

👤 **Decisão nº 48 (22/12/2026, delegada ao Claude): A.** As opções eram: A) manter fora do APT, e os terceiros chegam pela ISO e pelo site de cada um; B) publicar `ros` e
`extras`, assumindo a oferta do código-fonte. Vale até o APT funcionar; `ros` é o primeiro candidato a
entrar, porque são três pacotes pequenos e a receita já é nossa.

Limites conferidos na documentação em 23/11/2026: Pages — site publicado até 1 GB, banda "soft" de 100 GB/mês,
publicação até 10 min, grátis só em repositório público (privado exige Pro/Team); Releases — cada arquivo abaixo de
2 GiB, até 1000 por release, sem limite de tamanho total nem de banda; Cloudflare R2 — 10 GB-mês grátis, depois
US$ 0,015/GB-mês, saída grátis, endereço `r2.dev` só para desenvolvimento (produção pede domínio na Cloudflare).

### APT

| Opção | Prós | Contras |
|---|---|---|
| **A. GitHub Pages do próprio `gros-os` (público), publicado pela Action** | grátis; HTTPS e CDN; sem conta nova; cada publicação troca o site inteiro; a chave só existe nos Secrets | até 1 GB (folga enorme); banda soft 100 GB/mês; endereço com o nome da conta (domínio próprio depois é opcional); privado só com plano pago |
| B. Cloudflare R2 + domínio próprio | sem custo de saída; espaço praticamente sem limite | conta e domínio; mais uma credencial (de escrita) na CI; envio arquivo a arquivo, não atômico |
| C. GitHub Releases como repositório "plano" | banda sem limite | layout plano e redirecionamentos; troca de arquivos não atômica; gambiarra |
| D. Servir da forja/PC A | zero custo | PC ligado e porta aberta para a internet; a chave de assinatura perto da IA |

**Recomendo A.** Cabe com folga, não custa nada e não cria credencial nova. Se o APT um dia passar de ~800 MB, B.

### ISO

| Opção | Prós | Contras |
|---|---|---|
| **A. Ficar no laboratório: forja/PC A + cópia no HD externo de 1 TB** | é onde a ISO nasce e onde você grava o pendrive; zero custo; nada proprietário sai de casa | sem cópia fora de casa |
| B. Releases de um repositório **privado** (ex.: `gros-isos`), em partes de 1,9 GiB + `SHA256SUMS` assinado com a chave do APT | grátis; sem limite total nem de banda; privado | fatiar e juntar (script em bash e PowerShell); subir 8 GB pela internet de casa |
| C. Cloudflare R2, bucket privado | arquivo inteiro; saída grátis | Lite + Full + uma versão anterior ≈ 25 GB ≈ US$ 0,25/mês; conta + credencial |
| D. SourceForge / Internet Archive | grátis, espelhos | **públicos**: conflitam com o plano 14 enquanto a ISO levar software proprietário |

**Recomendo A agora**, com B quando você quiser baixar a ISO em outra máquina. C ou D só quando existir uma ISO
"pública" sem os proprietários (o assistente de primeiro boot instala o Claude do repositório da Anthropic).

## 👤 Passos do Gustavo (nesta ordem)

1. Dizer quando o repositório pode virar público. As decisões nº 43, 47, 48 e 49 de `docs/DECISOES.md` já foram tomadas: por
   enquanto ele fica privado, e sem ele público o Pages grátis não funciona.
2. Criar o `gros-os` no GitHub e dizer o nome da conta (o 🤖 troca `CONTA-GITHUB` no `distro.conf`).
3. **Criar a chave no seu PC, fora da forja** (no Git Bash do Windows o `gpg` já vem; ou Kleopatra/Gpg4win).
   **Trabalhe dentro do pendrive** (o `cd` abaixo; troque `e` pela letra dele). Os comandos gravam na pasta em que o
   terminal está, e a do `gros-os` fica no OneDrive e é onde o Claude trabalha: a chave secreta iria para a nuvem e
   ficaria ao alcance dele. O `.gitignore` barra esses nomes, mas só protege o git.
   Use **senha forte e não conte a ninguém, nem ao Claude**: o Claude da construção também roda neste Windows, e é a
   senha que impede alguém com acesso ao disco de assinar no seu nome.
   ```
   cd /e/                                                            # o pendrive: confira com "pwd" antes de seguir
   gpg --quick-gen-key "GROS APT <seu-email>" ed25519 cert 5y        # primária: só certifica
   gpg --list-keys --with-subkey-fingerprints "GROS APT"             # anote a IMPRESSÃO DIGITAL (40 caracteres)
   gpg --quick-add-key <IMPRESSAO> ed25519 sign 2y                   # subchave que assina o repositório
   gpg --armor --export <IMPRESSAO> > chave-publica.asc              # PÚBLICA: esta vem para o git
   gpg --output revogacao.asc --gen-revoke <IMPRESSAO>               # guarde fora do PC
   ```
   Copie só o `chave-publica.asc` para `packages/gros-archive-keyring/` e mande a **impressão digital na conversa**,
   copiada da tela do `gpg --list-keys` (o 🤖 a põe em `distro.conf [apt] impressao_digital`; é ela que confere o arquivo).
4. Guardar a chave inteira junto do `revogacao.asc`, **ainda no pendrive** (`pwd` tem de mostrar `/e`):
   `gpg --armor --export-secret-keys <IMPRESSAO> > gros-apt-completa.asc` — nunca na forja nem no repositório.
5. No GitHub (Settings): criar o ambiente **`apt-assinatura`** (Environments) e, nele, os Secrets
   **`GROS_APT_CHAVE_PRIVADA`** = conteúdo do arquivo que sai, também no pendrive, de
   `gpg --armor --export-secret-subkeys <SUBCHAVE>! > gros-apt-subchave-secreta.asc` (só a subchave; o `!` importa)
   e **`GROS_APT_SENHA`** = a senha. Em Variables: **`GROS_APT_CHAVE`** = a impressão digital. Apague o arquivo da
   subchave depois de colar.
6. Settings → Pages → Source: **GitHub Actions**.
7. Actions → "Repositório APT" → **Run workflow**. Verde = publicado em `https://<conta>.github.io/gros-os/apt`.
   Depois o 🤖 testa numa VM limpa, liga `ligado = sim`, sobe a versão e descomenta o `push` do `apt.yml`.

## Consequências

- Até o passo 3, a ISO e os sistemas saem **sem** o repositório do GROS (com aviso); atualização de `gros-*` só por
  `.deb` novo. Nada quebra.
- Os `.deb` compilados na forja (`dist/ros/`, `dist/extras/`) **ainda não entram pela CI**: o runner do GitHub é
  Ubuntu 24.04. Ou a CI passa a compilá-los num contêiner `ubuntu:26.04`, ou eles sobem da forja como artefato.
  Decidir quando o primeiro estiver pronto.
- Repositório refeito do zero: logo depois de uma publicação, um cliente com o `InRelease` antigo em cache (CDN, até
  ~10 min) pode ver "Hash Sum mismatch" e acertar no `apt update` seguinte. Se incomodar, a CI passa a copiar o
  `by-hash/` da publicação anterior.
- Sem `Valid-Until` por enquanto: se a CI parar de publicar, os sistemas não quebram (o custo é não detectar um
  espelho congelado). Rever quando o repositório tiver publicação regular.
- O keyring não usa o `fontes` do `gros-repos` (ADR 0007): ele se instala sozinho num Kubuntu, antes de qualquer
  `gros-*`. O `postinst` repete em awk a comparação dele; mudou a regra num, muda no outro.
- O `tools/gerar-metapacotes.py` ganhou um gancho genérico `packages/*/preparar` (roda antes de o
  `tools/build-deb.sh` procurar os `control`): o `montar` roda tarde demais para pular um pacote.
