# 06 — GROS no note B

> **PARE. Só depois do Portão de Instalação Real** e só com o PC A aprovado no [roteiro 05](05-pc-a-real.md). O portão é
> o roteiro `03-portao-de-instalacao-real.md`. Em 22/12/2026 ele está **fechado**.
> A única parte liberada desde já é a 1, a linha de base: ela roda no Ubuntu que já está no note e não instala nada.

**Onde:** no notebook (i7 de 3ª geração, 8 GB, vídeo Intel HD 4000), edição **Lite**.
**Quem faz:** você. **Situação:** nada daqui foi testado. O note B é meta, não é obrigação: se ficar ruim, o resultado
vira lista do que cortar da Lite.

## 1. Linha de base do Ubuntu, antes de mexer

Sem estes números não dá para dizer se o GROS ficou melhor ou pior. Depois de instalar por cima, não tem volta.

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 1.1 | Faça a parte "Note B" do [roteiro 00](00-coleta-de-hardware.md) | O bloco colado | — | [ ] |
| 1.2 | Reinicie, entre, **não abra nada**, espere 5 minutos na tomada. Terminal: `free -m` | O número da coluna **usado** (ou "used"): ____ MB | Repita se algum programa abriu sozinho | [ ] |
| 1.3 | `systemd-analyze` | O tempo total de boot: ____ s | "Bootup is not yet finished": espere mais 2 minutos | [ ] |
| 1.4 | Repita 1.2 e 1.3 mais duas vezes | 3 números de cada. Vale o do meio: ____ MB e ____ s | — | [ ] |
| 1.5 | Abra o navegador com 5 abas de sempre e rode `free -m` | ____ MB usados | — | [ ] |

## 2. Sessão ao vivo e backup

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 2.1 | Copie os seus arquivos do note para um disco externo e abra 3 deles a partir do disco | Abrem | Refaça | [ ] |
| 2.2 | Tire o disco externo. Faça os passos 1.1 a 1.8 do roteiro 05, com a ISO **Lite** | Vídeo, Wi-Fi, som, teclado, touchpad e brilho funcionam | Anote o que falhou e pare | [ ] |
| 2.3 | `gros doctor` na sessão ao vivo | "AVX2 NÃO", que é esperado, e nenhuma linha `[FALHA]` | Captura | [ ] |

## 3. Instalar a Lite

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 3.1 | Decida: o Ubuntu pode sumir? Se **sim**, no instalador use **Formatar o disco**. Se **não**, pare e me diga: é outro roteiro, que ainda falta escrever | — | Na dúvida, não instale | [ ] |
| 3.2 | Siga a parte C do [roteiro 01](01-instalar-iso-em-vm.md). Na tela de partições, confira o nome do disco | O SSD do note, de uns 500 GB (e não "VBOX HARDDISK") | Outro disco: **Cancelar** | [ ] |
| 3.3 | Desligue, tire o pendrive e ligue | O menu do GROS e a tela de login | Fotografe a tela | [ ] |
| 3.4 | Nas Boas-vindas, passo 1, escolha **Modesta** | A própria tela sugere **Modesta** | Sugeriu **Normal**: anote | [ ] |
| 3.5 | Faça as partes F, G e H do roteiro 01 | Tudo ok | Anote os passos | [ ] |

## 4. Ele aguenta?

| Passo | O que fazer | Tem que aparecer | Se não aparecer | Resultado |
|---|---|---|---|---|
| 4.1 | Repita 1.2, 1.3 e 1.5 no GROS | ____ MB, ____ s e ____ MB. A meta é usar menos memória que o Ubuntu | Anote mesmo assim: é o resultado | [ ] |
| 4.2 | Na tela de login, escolha a sessão **GROS Sim**, a leve | Entra em poucos segundos | Volte para Plasma e anote | [ ] |
| 4.3 | Nível 0: `gros sim tb3 --meta 0.5 1.8` | **CHEGOU à meta** | Captura. O comando mostra a pasta dos registros | [ ] |
| 4.4 | Nível 1: `gros sim tb3 --level 1 --meta 0.5 1.8` | **CHEGOU à meta** | Idem | [ ] |
| 4.5 | `gros bench --perfil lite --level 0 --saida noteb-lite.json` | "metas" com 4 ou mais, e o arquivo criado | Captura. Me mande o arquivo | [ ] |
| 4.6 | Só por curiosidade, nível 2: `gros sim tb3 --level 2 --meta 0.5 1.8` | Chegar é bônus; não chegar é aceitável | Só anote | [ ] |
| 4.7 | Feche a tampa por 5 minutos e abra. Repita 3 vezes | Volta com rede e som | Anote em qual falhou | [ ] |

O aviso "DWB no lugar do MPPI" é esperado neste note: o processador não tem o que o MPPI pede.

## Registro

| Medida | Ubuntu (antes) | GROS Lite (depois) |
|---|---|---|
| Memória parado, MB | falta | falta |
| Boot, s | falta | falta |
| Memória com 5 abas, MB | falta | falta |
| `gros sim` nível 0 e nível 1 | não se aplica | falta |
| Data, ISO e sha256 (8 primeiros) | falta | falta |
