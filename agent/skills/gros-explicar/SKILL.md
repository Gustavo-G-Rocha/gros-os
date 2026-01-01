---
name: gros-explicar
description: Explica em português simples o que o agente fez nesta máquina (hoje ou num período) e como desfazer cada coisa. Use quando perguntarem "o que você fez?", "o que mudou?", "como eu volto isso?".
---

# Explicar o que foi feito

1. `mcp__gros__agente_registro` (padrão: histórico de mudanças, inclusive o que foi por Bash ou edição de arquivo) com
   `desde` = hoje (AAAA-MM-DD) ou o período pedido.
2. `mcp__gros__mudancas_listar` com o mesmo `desde`, para incluir o que mudou pelo apt e no `/etc` (inclusive à mão).
   O que não ficar claro pelo resumo: `mcp__gros__mudancas_mostrar` com o `id` (motivo, arquivos e se dá para desfazer).
3. Se pedirem as recusas e leituras também: `mcp__gros__agente_registro` com `fonte: journal`.
4. Conte em ordem de tempo, uma linha por ação: **o quê** (em palavras, não comando), **por quê** (o `motivo`),
   **resultado** e **como desfazer**:
   - pacote instalado → remover; removido → instalar de novo;
   - serviço ligado/desligado → a ação contrária;
   - qualquer mudança com snapshot ou commit do `/etc` → `gros changes undo <id>` (o `id` da linha, ex.:
     `ag-6a1b2c3d4e5f`). O dono roda no terminal: ele mostra o que volta e pede SIM. Se `desfazer.ferramenta` vier
     preenchido em `mcp__gros__mudancas_mostrar`, você também pode voltar com ela, se ele pedir.
5. Destaque o que **não** volta por snapshot (arquivo que saiu da máquina, mensagem enviada).
6. Sem registro no período: diga isso claramente.
