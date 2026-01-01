# ADR 0018 — As atualizações do GROS saem do próprio PC: repositório APT local, assinado pela chave da máquina

- **Data:** 23/12/2026 · **Estado:** aceito e provado em chroot; falta a VM (`lab/vbox/testar-atualizacao.py`)
- Substitui a versão de 23/11/2026 (repositório na internet, chave do Gustavo, GitHub Pages), que nunca foi ao ar.
- Decisões 43, 47, 48 e 49 de `docs/DECISOES.md`: o código é público no GitHub; as atualizações do GROS ficam locais; os
  programas de terceiros vêm do repositório local e da ISO; as ISOs ficam no PC, com cópia no HD externo.
- Ubuntu, ROS, Mozilla, Microsoft e Anthropic continuam vindo dos repositórios deles (ADR 0007).

## Como se usa

```
gros distro publicar                  # monta o ~/gros-os no commit em que ele está e publica (pede a senha)
gros distro publicar PASTA            # publica os .deb de uma pasta (~/gros-os/dist/ros, por exemplo), ou a gros-apt de outro PC
gros distro publicar --desfazer       # tira a última publicação e volta os pacotes instalados
gros distro exportar PASTA            # grava PASTA/gros-apt, para levar a outro PC
gros repos estado                     # o que há nele, a chave e a última publicação
```

Publicado, `apt upgrade`, a atualização semanal e o Discover já mostram a versão nova.

## Decisão

1. **Lugar:** `/usr/share/gros/apt-local`, lido por `file:` com a prioridade comum (500). É o caminho que a ISO já usava
   e que as travas do agente já protegem; `/var/lib/gros/apt` ficaria fora delas.
2. **Conteúdo:** os `gros-*`, os `dist/ros` e os programas de terceiros da ISO, para instalar e reinstalar sem internet.
   Medido: 36 MB dos 46 `gros-*` (os papéis de parede são quase tudo) e 732 MB dos 13 de terceiros (RStudio 305, Arduino IDE 145, Quarto 141, mise 64). Nada
   ficou de fora: a ISO e o disco crescem isso. Se um dia pesar, é tirar `extras` do `tools/repo-local.sh`: o `gros
   install` volta a baixá-los do fornecedor (ADR 0024).
3. **Chave:** ed25519, sem senha, em `/root/.gnupg/gros-apt` (0700, de root). Nasce no primeiro boot
   (`gros-chaves-da-maquina.service`), nunca na ISO: senão toda instalação teria a mesma chave privada. A ISO leva o
   repositório sem assinatura e com a fonte desligada, então a sessão ao vivo não instala por ele. O `Signed-By` da fonte
   aceita só essa chave.
4. **Só gente publica.** O comando chama `sudo -k`, que pede a senha mesmo que ela tenha sido digitada há pouco. Publicar,
   chamar o programa direto como root, ler a chave e escrever no repositório são piso do agente. O programa
   (`/usr/lib/gros/repos/aptlocal.py`) não tem bit de execução de propósito: como `python3 arquivo`, o portão o barra; como
   executável, cairia na classe "sistema".
   Sem PASTA, os pacotes são montados num clone limpo do commit: o que estiver nas pastas que o git ignora (`dist/ros`,
   `dist/extras`, `build/`) não vai de carona. Os `.deb` do ROS e os de terceiros se publicam dizendo a pasta deles.
5. **Versão publicada não muda.** O índice assinado lembra o sha256 de toda versão que já passou por ali, também das
   desfeitas e das que saíram do disco. Conteúdo novo pede versão nova no `distro.conf`: quem tem a versão velha nunca
   receberia a mudança. O build grava a data do commit nos pacotes, então na prática toda publicação sobe a versão.
6. **Só entram** `gros-*`, `ros-*` e os programas que um `gros-*` declara em `Gros-Externo`. Um `sudo` de versão maior na
   pasta tomaria o lugar do do Ubuntu.
7. **Voltar atrás:** ficam as 5 últimas versões de cada pacote, ou 2 se ele passa de 20 MB.
8. **Outro PC da casa:** nenhum servidor. A pasta exportada leva a chave pública. Na primeira vez, quem importa compara a
   impressão digital com a que o `exportar` mostrou; o que entra é assinado de novo, pela chave do PC que recebe. Um
   Kubuntu vira GROS com `sudo ./instalar.sh full --repo PASTA/gros-apt`, que faz a mesma conferência (ADR 0039).
   Exportação interrompida (disco cheio, pendrive tirado) continua de onde parou: é repetir o comando.
9. **`gros-archive-keyring` saiu sem pacote de transição:** sem a chave pública do Gustavo, que nunca existiu, ele nunca foi
   montado nem instalado em lugar nenhum. Saíram também o `apt.yml`, os Secrets e a seção `[apt]` do `distro.conf`.

O programa escreve o índice em Python, sem `apt-ftparchive`: o sistema instalado não o tem. Precisa de `dpkg`, `gpg` e `gpgv`.

## Limites

- A assinatura não protege de quem já é root: ele alcança a chave. Protege do que é copiado, mexido no caminho ou
  escrito por engano.
- O clone limpo não protege de programa mal-intencionado que já rode com o usuário do dono: ele pode mexer na montagem
  enquanto ela acontece. A lista de pacotes e versões, mostrada depois da senha e antes do "Publicar?", é a última conferência.
- Se faltar luz bem na troca do índice, o `gros doctor` avisa e `sudo gros repos sincronizar` volta ao que estava.
- Repositório que não confere para tudo que é do GROS no apt. O `gros doctor` avisa, e a saída é um snapshot ou
  `gros distro publicar PASTA --do-zero`.
- `--desfazer` volta uma publicação por vez, e só enquanto a versão anterior estiver no disco.
- Reinstalar o PC gera outra chave: quem importava dele confirma a nova uma vez.

## Prova

- `tests/test_repo_local.py`: regras do programa, com chaves de teste, e o roteiro da VM com comandos falsos.
- `sudo make fumaca-repo-apt`: dois Ubuntu 26.04 sem rede. Publica digitando a senha, atualiza, recusa a versão repetida,
  desfaz, o apt recusa índice, pacote e assinatura mexidos, exporta e atualiza a outra máquina. O PackageKit, de onde o
  Discover lê, mostra a atualização; a janela do Discover não foi aberta.
- `sudo make fumaca-iso`: a ISO sai com o repositório e sem chave; duas máquinas têm chaves diferentes.
- Portão 4f, em VM: `python lab/vbox/testar-atualizacao.py ata atb`.
