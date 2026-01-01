---
name: gros-tema
description: Altera o tema do GROS (claro/escuro, cores) e mostra o antes e depois. Use quando pedirem para mudar tema, cores, modo escuro/claro ou o visual do desktop.
---

# Tema do GROS

1. Estado atual: `mcp__gros__tema_estado` (esquema, tema global, se é o do GROS).
2. Antes: `mcp__gros__tela_capturar`. A foto vai para a nuvem e o dono é avisado a cada uma: tire só a de antes e a de depois,
   e descreva em vez de fotografar se houver algo particular na tela (`mcp__gros__janela_listar` mostra o que está aberto).
   Se ela recusar (tela bloqueada, sem sessão gráfica), siga sem foto e diga isso.
3. Claro/escuro: `mcp__gros__tema_aplicar` com `modo: escuro` ou `claro` (o mesmo que `gros theme dark|light`).
   Os dois fixam o tema; `modo: auto` volta a trocar sozinho (claro de dia, escuro à noite).
4. Cor: `mcp__gros__tema_token`, só nesta conta. Sem `nome`, lista as cores do `modo`. A cor da marca é `primaria`; o link é
   outra (`link`), e trocar uma não troca a outra. Com `simular: true` ele mostra o contraste antes de mudar.
   Muda o Plasma e os programas do KDE; boot, login, ícones e os outros programas continuam com a cor do GROS: avise.
   Recusou por contraste: sugira um tom mais claro (tema escuro) ou mais escuro (tema claro), não insista na mesma cor.
5. Depois: espere uns 5 segundos (`atraso_s: 5`) e fotografe de novo. Mostre as duas e diga o que mudou.
6. Para todo mundo que usa o GROS, e não só nesta conta: a cor mora no `distro.conf` e o resto sai de `make tema`, no
   repositório `~/gros-os`. **Não edite** arquivo de cor à mão; proponha a mudança com `/gros-levar-pra-distro`.
7. Desfazer: o dono roda `gros changes undo <id>` no terminal, ou você repete `tema_aplicar` com o modo do passo 1
   (`tema_token` com `padrao: true` volta uma cor à do GROS).
