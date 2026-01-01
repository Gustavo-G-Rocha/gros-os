---
name: gros-levar-pra-distro
description: Transforma um ajuste local que deu certo numa mudança do repositório gros-os (pista da distro, plano 5.11) — acha o arquivo de origem, propõe numa branch testada, constrói e testa em contêiner, passa pelo revisor e deixa o PR pronto para o dono enviar. Use quando pedirem para "levar para a distro", "deixar isso padrão no GROS" ou "valer para toda máquina".
---

# Levar um ajuste para a distro

O código fica em `~/gros-os`. Se `gros distro status` disser que falta algo, peça ao dono para rodar `gros distro preparar` no
terminal: o login no GitHub é dele.

1. Diga o ajuste em uma frase e confirme com o dono que ele quer para **toda** máquina GROS.
2. `distro_fonte` com o arquivo mexido: pacote, se mudou aqui e onde ele nasce. O campo `tipo` decide o passo 3.
3. `distro_propor` acao=iniciar, com `assunto` (vira a branch `ajuste/…` e o título do commit) e `motivo`:
   - `copia`: passe `arquivos` (ou `mudanca`, o id de `mudancas_listar`). Arquivo que nenhum pacote instala pede também `pacote`.
   - `token`, `meta` ou `gerado`: chame sem arquivos (só abre a branch), edite a origem em `~/gros-os` e chame de novo com o
     **mesmo assunto**. Tema é sempre token no `distro.conf`. Leia antes o `CLAUDE.md` de lá: as regras valem. Decisão
     relevante vira ADR curto.
   Ele roda `make teste` e só commita se passar. Acompanhe com acao=estado; se falhar, conserte na branch e repita.
4. `distro_construir` e depois `distro_testar` (iniciar, estado): os `.deb` saem e são instalados em Ubuntu 26.04 limpo.
   `distro_testar` acao=instalar põe o resultado **nesta** máquina: só se o dono pedir.
5. Subagente `revisor`: passe o caminho do `diff` que o `distro_propor` acao=estado devolve. Reprovou, volte ao passo 3.
6. `distro_propor` acao=enviar com `titulo`, `texto`, `veredito` e o `parecer` inteiro dele. Vira pendência: mostre ao dono os
   comandos e o que muda na prática. Quem roda é ele, no terminal.

7. Depois do PR juntado, a mudança chega ao PC quando o dono roda `git -C ~/gros-os pull` na `main` e `gros distro publicar`, que
   pede a senha dele. Versão repetida é recusada: a proposta precisa subir `versao` no `distro.conf`. Diga isso a ele no passo 6.

Nunca faça `git push` nem `gh pr create` pelo shell, nem em branch: enviar é sempre do dono. `main`, tag e APT também.
Se a proposta mexer nas travas do agente, uma janela pergunta ao dono antes do commit; não tente contornar um não.
