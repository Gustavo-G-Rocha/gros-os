---
name: gros-instalar-app
description: Acha o melhor canal para um programa (Ubuntu, repositório de fornecedor, GROS, Flatpak), instala, associa tipos de arquivo e confere se abre. Use quando pedirem para instalar um programa ou app.
---

# Instalar um programa

Ordem de canais do GROS (ADR 0001): archive do Ubuntu → apt do fornecedor → repositório do GROS → Flatpak.
Snap não existe no GROS.

1. `mcp__gros__pacote_buscar` com o nome (e sinônimos). Use o `recomendado`, mas leia a lista: às vezes o nome
   certo é outro.
2. `mcp__gros__pacote_info` do escolhido: tamanho e o que vem junto. Passou de ~500 MB: diga o tamanho e pergunte.
3. `mcp__gros__pacote_instalar` com `simular: true`. Se aparecer remoção, explique e só aceite
   (`aceitar_remocoes`) com o OK do dono.
4. `mcp__gros__pacote_instalar` de verdade, com `motivo` em uma frase.
5. Tipos de arquivo: `mcp__gros__arquivo_padrao` com o `tipo` (`.stl`) diz quem abre hoje e quem mais pode abrir. Troque
   (com `aplicativo`) só se o dono pediu esse programa para esse tipo, e diga qual era o de antes. Ele recusa programa que
   não declara o tipo: aí o dono escolhe no Dolphin.
6. Confira que abre (`<programa> --version` ou o `.desktop`) e diga onde achar no menu.
7. Programa que não existe em nenhum canal: diga isso. Não invente PPA nem script `curl | sh` — o portão nega,
   e repositório novo exige chave conferida.
