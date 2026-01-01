# STATUS — gros-os

**Atualizado:** 22/12/2026, 18:35, com a sessão em andamento · **Versão:** 0.1.0 · **Ramo:** `noite-forja-vbox` (PR nº 1, privado)

O que falta para instalar num PC de verdade está em `docs/portoes.md` e `docs/checklists/03-portao-de-instalacao-real.md`.
O Portão de Instalação Real está **fechado**: nenhum critério fechado, e nada do GROS foi para hardware real.

## Testado

| O quê | Prova |
|---|---|
| Código do `noite-forja-vbox` em `902e5b5` | suíte com 1.219 testes, lint sem erro e CI verde no PR |
| ISO Lite `gros-lite-0.1.0-amd64-20261222-1941.iso` (commit `0256331`, em `D:\gros-lab\iso`) liga | VMs na nuvem: UEFI, UEFI com Secure Boot, BIOS e a máquina que imita o note B, todas aprovadas (`relatorios\20261222-165428-nuvem` e `-170020-nuvem`) |
| A mesma ISO se instala e reinicia no disco | duas instalações na nuvem com tudo certo (`relatorios\20261222-171747-nuvem` e `-173702-nuvem`) e uma na VM deste PC com um defeito, o primeiro da lista abaixo (`relatorios\20261222-1757-inst`) |

## Com defeito conhecido

| Defeito | Conserto | Falta |
|---|---|---|
| No primeiro boot, `gros snapshot list` passa quase dois minutos dizendo que a configuração não existe | `5a95c8d`, com teste | ISO nova em VM |
| Depois de quebrar o sistema de propósito, o `undo` funciona, mas o boot seguinte quebra de novo: a troca não estava gravada no disco | `a420265` | ISO nova em VM, com os três estragos (pacote, `/etc` e boot) |
| O tema da hora às vezes não pega em tudo no login | pacote k44, em construção | construir e ver em VM |

## Escrito, ainda sem a prova completa

O ramo **`previa-tudo`** (worktree `D:\gros-lab\wt\previa-tudo`) junta mais de quinze ramos e vai virar a integração. Nele, as provas do
classificador passam (1.936 de 1.936). A suíte inteira deu 1.866 certos e 2 errados; os dois foram consertados e **a suíte ainda não rodou de
novo**. Faltam também lint, fumaças e `make checar` no commit final.

## Rodando agora

- **Agentes:** dez levas de pacotes (`docs/pacotes/`), cada pacote com executor e conferente, no ramo `wp/kNN-…` e na worktree `D:\gros-lab\wt\kNN`.
  Uma décima primeira revisa a junção e conserta em ramos `fx-j-…`. Andamento em <http://127.0.0.1:8765>.
- **Ainda não lançados:** k18 (espera k02, k04 e k13) e k36 (espera k02, k13 e k21).
- **Forja congelada** desde as 17:39 para caber a VM do login. Volta com `python lab/vbox/forja.py retomar`; os testes pesados dos agentes esperam por ela.
- **VM `gros-lab-inst`** aberta na tela do Gustavo, no login do Claude.

## Esperando o Gustavo

1. **Entrar com a conta Claude** na janela `gros-lab-inst`. Destrava o teste do agente de verdade (portões 4a, 4c, 4d e a injeção).
2. **Os testes no GitHub pararam**: passamos do teto de 1.200 minutos por mês que a sessão se deu (a cota grátis é 2.000). Opção A: um repositório
   público só com o código, sem histórico, sem e-mail e sem os documentos pessoais. Opção B: tudo na forja, mais devagar. Sem resposta, vale a B.
3. **AppArmor** (pacote k21): para o Claude rodar cercado nos projetos, o GROS afrouxa uma proteção do Ubuntu, e um programa malicioso na conta dele
   também aproveitaria. A alternativa é deixar como vem e o Claude não rodar comando em projeto. Está no ramo, **não aprovado**.
4. **Tela de riscos do nível 3** (decisão 3 do `docs/DECISOES.md`) e as decisões 50 e 51, que mexem no Windows dele.
5. **Chave do repositório de atualizações** (ADR 0018): ele cria e cola, junto com a impressão digital em `distro.conf`, `[apt] impressao_digital`.

## Decidido por delegação dele em 22/12/2026

A opção recomendada (A) em toda a lista do `docs/DECISOES.md`, menos: logo e papel de parede (14 e 15) viraram os da **onça-pintada**, em
construção no k46; e o repositório (43) continua privado por enquanto. Os dois primeiros papéis de parede da onça ele recusou.

## Próximos passos

1. Forja de volta: suíte, lint, fumaças e `make checar` do `previa-tudo`.
2. Juntar o que os conferentes aprovarem, lançar k18 e k36, e avançar `integra-3` e este ramo.
3. ISO Lite nova (com os consertos acima, k44 e k46): ligar nos três firmwares, instalar e voltar atrás depois dos três estragos.
4. ISO Full (k05) com o mesmo roteiro, e três noites seguidas de `lab/gros-lab noite`.
5. `main` só com a CI verde e o ok dele.

## Se a sessão cair

- Os ramos estão todos neste repositório: `git worktree list` e `git branch --no-merged noite-forja-vbox`.
- Roteiro das levas: `gros-onda-de-pacotes-gh3.js`, na pasta `workflows/scripts` da sessão; o diário de cada leva fica em `subagents/workflows/wf_…`.
- A VM na nuvem usa o release `ponte-iso-lite`, que guarda a ISO: não apagar antes da próxima.
- As VMs "Ubuntu" e "windows" do VirtualBox são do Gustavo. As do laboratório começam com `gros-`.
