# 08 — A primeira vez da CI no GitHub

**Onde:** no site do GitHub, quando eu avisar que a CI nova chegou lá. Nada roda no seu PC.
**Tempo:** uns 10 minutos seus. A primeira rodada pode levar perto de uma hora, porque nada está guardado ainda; as
seguintes são mais curtas.

A CI é a conferência automática: a cada mudança, o GitHub monta os pacotes e testa tudo num Ubuntu limpo. Ela
já foi ensaiada na forja com os mesmos passos (`docs/adr/0048-ci.md`). O que só o GitHub mostra é se a máquina deles se
comporta como a daqui.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 1 | Abra o repositório e clique em **Actions** | Uma linha **CI** com bolinha amarela girando | Clique em **CI**, à esquerda, e em **Run workflow** | [ ] |
| 2 | Clique na linha e espere terminar | Sete quadros, todos com ✓ verde: O que mudou, Testes e tema, Pacotes e lintian, Fumaça, Agente, Corpus de arquivos e, por último, **CI verde** | Clique no quadro com X vermelho, copie as últimas 30 linhas e me mande. Os quadros cinza depois dele só não chegaram a rodar | [ ] |
| 3 | À esquerda, **Medir o runner** → **Run workflow** | Uma tabela com KVM, memória e disco | Me mande a captura do erro | [ ] |
| 4 | Copie essa tabela e me mande | É com ela que se decide se um dia a ISO cabe na CI | — | [ ] |
| 5 | À esquerda, **Noturno** → **Run workflow** | Depois de até 2 horas, uma tabela com os níveis 0, 1 e 2 e o bench, tudo **ok** | Me mande a tabela. Se falhou só um nível, rode de novo uma vez: a máquina deles é dividida | [ ] |
| 6 | **Settings → Rules → Rulesets → New branch ruleset**: nome `main`, **Enforcement: Active**, alvo **Default branch**, marque **Require status checks to pass** e, em **Add checks**, escolha **CI verde** | A regra aparece na lista como **Active**. Daí em diante, nada entra na `main` sem a CI verde | Se **CI verde** não estiver na lista, o passo 2 ainda não terminou. Se o GitHub disser que a regra não vale em repositório privado sem plano pago, deixe assim: a regra fica sendo nossa | [ ] |

Depois disso:

- Com o repositório privado, são 2.000 minutos grátis por mês para tudo. Se a cota acabar, os quadros param na hora com
  um aviso de cobrança (**billing**): não é defeito, é esperar o mês virar.
- O **Noturno** nasce desligado, por causa dessa cota. Para ele rodar toda madrugada: **Settings → Secrets and variables
  → Actions → Variables → New repository variable**, nome `GROS_NOTURNO`, valor `sim`.
- **Repositório APT** também aparece na lista. Não rode ainda: ele depende da chave que você vai criar
  (`docs/adr/0018-repositorio-apt-e-hospedagem.md`).
- Nunca aceite um "self-hosted runner" (seu PC servindo de máquina da CI): num repositório público, código de estranhos
  rodaria nele.
