# k59-celular-com-as-mesmas-pastas: pedido pelo celular alcança o que o `gros claude` alcança

- Prioridade 1 · depende do k50 (mesma unidade e mesmo remoto.py) · prova em VM: sim, com o celular do dono
- Arquivos: agent/remoto.py; packages/gros-agent (gros-remote.service, tmpfiles, trabalho/.claude se for esse o caminho); agent/perfil.py se precisar; docs/adr/0029 e 0020; testes.

## Contexto

Decisão 56A do Gustavo, em 23/12/2026: tarefa pedida pelo celular enxerga as mesmas pastas de quando ele está no PC. Hoje a sessão do `gros-remote.service` nasce na pasta do Operador, mas sem o
`operador.json` (`{"sandbox":{"enabled":false}}`) que o `gros claude` passa em `--settings`. Sem ele vale o `~/.claude/settings.json` do Dev, e o Bash do celular só grava na pasta do Operador.

## Tarefa

1. **Descubra como a sessão aberta pelo celular recebe os ajustes.** Confira na documentação (https://code.claude.com/docs/en/remote-control e /settings) e no programa de verdade se
   `claude remote-control` aceita `--settings` e o repassa às sessões que abre. Se não repassar, a alternativa é um `.claude/settings.json` do root dentro da pasta do Operador, instalado pelo
   pacote: ajuste de projeto ganha do ajuste do usuário. A pasta é `root:sudo 3770`; confira que ninguém do grupo troca nem apaga esse arquivo, e que o portão, que desconfia de projeto que
   mexe na cerca, reconhece só este (dono root, sem escrita para mais ninguém).
2. **O alcance é igual, não maior.** Nível, piso, `GROS_APROVACAO_NA_TELA=0` e emergência continuam como estão. O que muda é a cerca do Bash. Prove com o mesmo roteiro nas duas sessões: ler e
   gravar num projeto em `~`, `sudo -n true` no nível 3, um caso do piso negado, uma pasta de segredo negada.
3. **Pedido de permissão vai para o celular** e não abre janela no PC.
4. **`gros agent remote status`** diz em que pasta a sessão nasce e que ela alcança as pastas do dono. O texto do risco, mostrado ao ligar, passa a dizer isso também.
5. Projeto de `~` que o dono abre pelo celular com `cd` não vira Dev por causa disso; diga no ADR o que vale (a marca é a pasta em que a sessão nasceu).

## Prova

`tests/test_remoto.py`, `tests/remoto-systemd-usuario.sh` e `tests/perfis-claude-code.py` com o Claude Code de verdade e a API de mentira (o servidor do Remote Control não fala com a API de
mentira: prove os ajustes abrindo a sessão do mesmo jeito que ele abre, e diga o que ficou para o celular). Entregue o roteiro de VM, com o que o dono digita no celular e o que tem de aparecer.
