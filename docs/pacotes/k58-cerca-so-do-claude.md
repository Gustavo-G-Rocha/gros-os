# k58-cerca-so-do-claude: a liberação do AppArmor vale só para o Claude Code

- Prioridade 1 · prova em VM: sim (da sessão principal: `lab/vbox/testar-perfis.py`)
- Arquivos: packages/gros-agent (raiz/usr/share/gros/agent/apparmor, raiz/etc/apparmor.d, só o trecho do AppArmor do postinst e do postrm); tools/gros/cli/doctor_claude_code.py;
  tests/perfis-claude-code.py; tests/fumaca-agente.d/20-perfis.sh; docs/adr/0020. Não toque no agent/classificar.py (é do k47) nem no resto do postinst (é do k50).

## Contexto

Decisão 55A do Gustavo, em 23/12/2026: "libero só para o Claude". Hoje o `postinst` põe `priority=10 allow ix /**,` em `/etc/apparmor.d/local/bwrap-userns-restrict`, e qualquer
programa do usuário consegue, pelo `bwrap`, namespaces com capacidades. A pergunta que ele respondeu já avisava do risco que sobra: um programa malicioso na mesma conta pode abrir o próprio
`claude` e pegar o mesmo caminho. O que não pode continuar é o caminho aberto para quem nem passa pelo Claude.

## Tarefa

1. **Quem ganha a liberação é o `bwrap` chamado pelo Claude Code**, não o `bwrap` de qualquer um. A ideia de partida: um perfil preso ao caminho do binário do `claude` que não restringe
   nada, a não ser mandar o `bwrap` que ele (ou o shell que ele abre) chamar para um perfil nosso, com a linha de hoje; o perfil do Ubuntu fica como veio, sem arquivo em `local/`. Leia a
   documentação do AppArmor da versão do 26.04 (`allow all`, `flags=(unconfined)`, `px ->`, `pix`, prioridade de regra) antes de escolher, e confirme no kernel de verdade: em perfil
   `unconfined` as regras de execução podem não valer.
2. **A sessão do Operador não pode perder nada.** Ela nasce do mesmo binário e roda `sudo`, `apt` (com scripts de pacote), `systemctl` do sistema e do usuário, `flatpak`, `snap` se existir,
   `docker`, `man`, navegador, `code`, `kwrite`, `ros2`, `gz`, `apparmor_parser`. Programa que tem perfil próprio continua entrando nele. Faça a lista, rode antes e depois numa máquina com
   AppArmor ligado e compare o rótulo (`/proc/self/attr/current`) e o resultado. O preço em tempo de abertura do `claude` entra no ADR.
3. **O `claude` por outro caminho** (instalado por npm ou pelo instalador da Anthropic em `~/.local/bin`): diga o que acontece. Caminho que o usuário escreve não ganha perfil, senão qualquer
   programa se copia para lá. O `gros doctor` explica quando a cerca não sobe por causa disso e manda instalar pelo apt.
4. **Quem atualiza** tem o arquivo antigo em `local/`: some se for igual ao que nós pusemos (confira pelo conteúdo) e fica se o dono mexeu, com aviso no `gros doctor`.
5. **Se não der** para fechar sem estragar o item 2, não force: fique com a linha de hoje, escreva no ADR 0020 o que foi tentado e por que cada caminho falhou, com a saída, e devolva a
   pergunta em decisoes_para_gustavo.

## Prova

- `tests/perfis-claude-code.py --maquina-descartavel` numa máquina do GitHub, com o Claude Code de verdade e a API de mentira: o Dev roda comando na cerca; o Operador roda a lista do item 2.
- Um programa qualquer do mesmo usuário (compilado ou `python3`) que chama `bwrap --unshare-user` e cria outro namespace dentro: hoje consegue `CAP_SYS_ADMIN`; no fim tem de voltar a falhar
  como no Ubuntu de fábrica. É a prova principal, e tem de falhar com o pacote de antes.
- `sudo make fumaca-agente`: instala, atualiza de quem tinha o arquivo antigo, remove e devolve o Ubuntu como era.
