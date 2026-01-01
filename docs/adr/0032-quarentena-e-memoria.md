# ADR 0032 — Pasta de quarentena do leitor, "Esta máquina" e aviso da nuvem

- **Data:** 22/12/2026 · **Estado:** proposto (falta rodar com o Claude Code logado, na VM: injeção do k11)
- Plano mestre: 5.4, 5.7, 5.12, 5.14 e Apêndice F. Completa o ADR 0012 (hooks) e o 0015 (boas-vindas).

## 1. O leitor só abre arquivo na quarentena

`leitor` tem `Read` e `WebFetch` juntos: uma página ou um README malicioso podia mandar ler `~/Documentos` e levar o
conteúdo numa URL. Agora o hook `quarentena` nega `Read`, `Grep` e `Glob` dele fora de `[quarentena] pasta`
(`agent.conf`, padrão `~/.cache/gros/quarentena`), de `/usr/share/doc` e de `/usr/share/man`. Quem chama copia para lá
com `cp -a` e passa o caminho completo. A conversa principal e os outros subagentes não mudam.

- **Vale o caminho real.** Um link dentro da pasta que aponta para fora é negado; numa busca em pasta, um link assim em
  qualquer nível nega a busca (não dependemos de o buscador não seguir links). Teto de 20.000 arquivos por busca.
- **`cp -a`, nunca `-L`**: num repositório malicioso, `notas -> ~/.ssh` copiado com `-L` viraria a chave dentro da
  quarentena.
- **O que o Claude Code resolveria diferente do hook é negado**: `..`, `~usuario`, espaço nas pontas, caractere
  invisível e nome que muda ao normalizar o Unicode para um caminho de fora.
- **A pasta precisa ser cerca**: se for link, de outro usuário, caminho incompleto ou contiver a pasta pessoal, o leitor
  não lê arquivo nenhum. Erro no hook também nega (`onFailure: block`).
- **Por que `~/.cache`**: uma por usuário, fora do backup e gravável sem snapshot. Nada a esvazia sozinha ainda.
- **Efeito colateral**: página grande que o Claude Code guarda em `~/.claude/projects/…/tool-results` o leitor não reabre
  com `Read`. A pasta guarda também a saída da conversa principal, então fica fechada.

## 2. "Perguntar ao Claude sobre isto" abre só com leitura

O modo de planejamento não segura comando nem edição quando `bypassPermissions` está disponível (nível 3), diz a
documentação oficial. A sessão agora abre com `--tools Read,Grep,Glob --disallowedTools mcp__*` (o `--tools` não alcança
MCP) e `--permission-mode default`. Para mudar algo, o dono abre "Abrir Claude Code aqui".

## 3. "Esta máquina" vem do hook, não de um arquivo gerado

O Apêndice F previa um trecho do `CLAUDE.md` gerado pelo `gros doctor`. O arquivo é conffile (gerar em cima dele faria o
apt perguntar a cada atualização) e envelheceria. O hook `contexto` lê na hora CPU (AVX2/FMA), RAM, placa de vídeo,
motor do Gazebo, seriais, disco e preferências. Esse texto vai para a Anthropic, então ficam de fora: nome do computador e
de rede, números de série (inclusive os de `/dev/serial/by-id`), destino do backup, e qualquer texto livre
(nome que o aparelho USB dá a si mesmo, valor fora do comum no `preferencias.conf`), que poderia trazer uma instrução.
Limite de 3.500 caracteres: se faltar espaço, quem perde a ponta são as mudanças recentes.

## 4. Aviso da nuvem

O passo 3 das boas-vindas diz o que vai para a Anthropic antes do botão de login. A tela do nível 3 dizia só que "mandar
arquivos seus para fora da máquina" é barrado; agora diz "para outros lugares" e lembra que o que o Claude lê vai para a
Anthropic. **O texto espera o ok do Gustavo.**
