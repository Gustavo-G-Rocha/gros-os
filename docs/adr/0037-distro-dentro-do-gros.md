# ADR 0037 — Mudar a própria distro de dentro do GROS

- **Data:** 22/12/2026, revisto em 23/12/2026 · **Estado:** proposto. O que foi provado e onde está na seção "Provas".
- **Plano:** 5.5 ("A própria distro"), 5.11 (pista da distro), 9.3. Portão, critério 4f: um ajuste feito no PC vira uma proposta que
  o dono envia.

## O caminho

`gros distro preparar` (o dono, uma vez) → `distro_fonte` → `distro_propor` → `distro_construir` → `distro_testar` → subagente
`revisor` → `distro_propor` acao=enviar → pendência → o dono roda os dois comandos no terminal. A skill é a
`gros-levar-pra-distro`.

## A versão sobe com a proposta

Todos os pacotes `gros-*` têm a versão do `distro.conf` e pedem uns aos outros nessa mesma versão. O `gros distro publicar` (ADR 0018)
recusa versão repetida com outro conteúdo, e o apt não trocaria o pacote. Por isso:

- O `distro_propor` sobe o último número de `versao` quando ela não passa da que está na `main`. Conteúdo novo também passa da versão que este
  PC já tem instalada ou publicada, que pode ser a da rodada anterior da mesma proposta. Quem quiser outro número o escreve na branch.
- Se outra proposta foi juntada antes, a `main` chega à mesma versão e o envio é recusado. Repetir o `distro_propor` com o mesmo assunto junta
  a `main` na branch, sobe a versão e testa de novo. Conflito que não seja a linha da versão desfaz a junção e para.
- A linha da versão não conta como mudança nos pacotes que nascem do `distro.conf`: senão toda proposta testaria todos.
- `distro_testar` acao=instalar só escreve a pendência, com um `sudo apt install` de todos os `gros-*` instalados: um só, numa versão nova,
  faria o apt tirar os outros. O do agente vai junto, e é por isso que quem roda é o dono. Antes a ferramenta instalava com um clique.

## Decisões

1. **O mapa de origens é feito pelo build, não escrito à mão.** O `tools/build-deb.sh` fotografa o pacote depois de cada etapa e o
   `tools/origens.py` atribui cada arquivo à etapa que o pôs lá; se o conteúdo é igual ao de um arquivo do repositório, a
   origem é ele. Vai em `/usr/share/gros/origens/<pacote>.tsv` (arquivo, origem, tipo). O `make lint` recusa .deb com
   arquivo sem origem ou com origem que não existe. Pacote de `externos/` não tem mapa: o `distro_fonte` diz a pasta.
2. **Cada etapa deixa um papel por commit** (`~/.local/state/gros/agent/distro/<commit>.<etapa>.json`). O envio só é preparado para um
   commit que tem os três, então mudar uma linha depois dos testes obriga a refazê-los. O `distro_propor` compara a árvore do git antes
   e depois do `make teste`: o que é commitado é exatamente o que foi testado.
3. **Arquivo que andou nos dois lados é juntado** (`git merge-file`, com a versão do pacote instalado como base): copiar o
   arquivo da máquina por cima desfaria o que mudou no repositório.
4. **Contêiner sem root e sem pasta montada.** O commit entra e os .deb saem por um cano (`tar`). `ubuntu:26.04` fixado por digest;
   as dependências são as do `tools/ci-dependencias.sh`. `--cgroups=disabled` mantém o contêiner dentro da unidade da tarefa:
   o limite de memória vale para ele e o `parar` o derruba.
5. **A fumaça é a da CI** (`tests/fumaca-chroot.sh --aqui`), e depois entra cada pacote que a mudança alcança. O que
   baixaria mais de 300 MB (o `gros-desktop` traz o Plasma) é só desempacotado, depois de o apt dizer que as dependências fecham.
6. **Enviar é do dono, sempre.** O `distro_enviar` é piso, e no nível 3 o portão o nega antes de o servidor rodar; por isso a preparação também está
   em `distro_propor` acao=enviar. As duas só escrevem a pendência. Os comandos usam o endereço do `distro.conf` (do root) e não o
   remoto do clone, que o agente troca, e empurram o commit exato, não a ponta da branch. O `gros agent liberar`
   não libera pendência do gros-mcp (ADR 0038): `gros changes show ag-<id>` mostra os comandos.
7. **Proposta que mexe em trava pede o clique do dono antes do commit** (classificador, hooks, pacotes do agente, chaves, CI,
   receita do contêiner). O sim vale para aquele conteúdo. O pacote do agente nunca é instalado pelo agente: vira pendência.
8. **`gros-extra-distro` é sob demanda.** Enquanto o repositório APT não estiver no ar, o `gros distro preparar` instala a mesma lista
   lendo o `metapacotes.ini` do clone.

## O que isto não garante

A prova de que o revisor leu o diff é a linha que o hook `auditoria` escreve no journal quando ele abre o arquivo, mais o
sha256 no parecer. Um agente comprometido no nível 3 consegue escrever os papéis e o journal por fora. A lista de exigências
segura o erro honesto; a barreira é o dono, que lê o PR e roda os comandos, e depois dele a CI.

## Provas

`tests/test_mcp_distro.py` e `tests/test_distro.py` (git de verdade, podman e gh falsos) e `tests/distro-ponta-a-ponta.py` (make teste
inteiro, contêiner, systemd e journal de verdade, com um repositório local no lugar do GitHub). O resultado de cada rodada está no `STATUS.md`.
