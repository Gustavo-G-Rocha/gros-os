# k56-atualizacoes-locais: o GROS se atualiza a partir do próprio PC, sem nada hospedado fora

- Prioridade 2 · prova em VM: sim (da sessão principal)
- Arquivos: tools/repo-apt.sh, tools/repo-local.sh; tools/gros/cli/distro.py, repos.py; packages/gros-archive-keyring; iso/ganchos/gros-20 e gros-30; .github/workflows/apt.yml; docs/adr/0018, 0024, 0036

## Tarefa

O Gustavo, em 23/12/2026: "não precisa da cloudflare então deixa tudo local". Não existe Pages, R2, domínio nem servidor. Ubuntu, ROS, Mozilla, Microsoft e Anthropic continuam vindo dos repositórios deles.

1. **Um repositório local** no sistema instalado (proponha o lugar; algo como `/var/lib/gros/apt`), que o apt lê por `file:`. Nasce com os `gros-*`, os `dist/ros` e os externos que vieram na ISO, para
   `gros install` e reinstalar funcionarem sem internet. Se a cópia custar espaço demais, meça e diga o que deixou de fora.
2. **Assinatura.** Só o root publica. A chave é gerada na própria máquina, pelo root, na instalação, e só ele a lê (não é credencial do Gustavo). `Signed-By` só nela. O agente não assina nem troca
   essa chave: hoje isso já é piso? Confira e, se não for, escreva em `para_outros_pacotes` para o k47.
3. **Como uma mudança chega:** alguém muda o código da distro (`gros distro`, k34: ramo, testes, PR), monta os `.deb` e publica no repositório local com um comando
   (`gros distro publicar`, ou o nome que couber). Ele recusa versão repetida com outro conteúdo, pede a senha de administrador, e a atualização semanal passa a trazer. `apt upgrade` e o
   Discover mostram. Dá para voltar para a versão anterior.
4. **Outro PC da casa:** opcional e desligado. Se for barato, `gros distro exportar PASTA` grava o repositório numa pasta (pendrive ou rede) que outra máquina aponta. Nada de servidor ligado.
5. **O portão 4f** ("um ajuste feito por conversa vira PR aprovado e chega por `apt upgrade` em outra VM"): escreva o roteiro com o repositório exportado.
6. O que era da internet sai: `apt.yml`, a chave do Gustavo, os 7 passos do ADR 0018, o endereço provisório em `distro.conf`, avisos da ISO que pedem a chave. O ADR 0018 é reescrito para o que é hoje,
   curto. O `gros-archive-keyring` vira o que for preciso, ou sai com transição.

## Prova

`sudo make fumaca-repo-apt` refeita para o caso local: publica, `apt upgrade` pega, versão repetida é recusada, repositório adulterado é recusado, chave ilegível para usuário comum, e tudo sem rede.
`tests/test_repo_local.py`, `sudo make fumaca-iso`.
