# ADR 0024 — `gros install` sem o repositório público: cópia em disco, externos na hora e agente opcional

- **Data:** 22/12/2026, item 1 revisto em 23/12/2026 · **Estado:** aceito (pacotes k06 e k56)
- Plano 3.5, 3.7, 4, 4.3, 8 e 14 · completa os ADRs 0004, 0016, 0017 e 0018

## Contexto
Na máquina instalada, nenhum `gros-*` tinha candidato no apt: a ISO apagava o repositório da montagem e o público está
desligado (ADR 0018). `gros install` também ignorava Flatpak, pipx e programas de fornecedor, e estes eram `Depends`:
sem o Arduino IDE no apt, `gros-embedded` não instalava. `apt remove gros-agent` levava a edição inteira junto.

## Decisão
1. **Cópia em disco.** O gancho `gros-30` deixa em `/usr/share/gros/apt-local` os `gros-*`, os de `dist/ros/` e
   os programas de fornecedor de `dist/extras/`, por `tools/repo-local.sh RAIZ [DIST]`. É o repositório de onde o GROS se
   atualiza: o primeiro boot gera a chave da máquina, assina e liga a fonte `gros-local.sources` (ADR 0018).
2. **Programa de fornecedor é `Recommends`**, com o mesmo `.deb` em todo lugar. Na montagem da Full o apt o encontra e
   instala; na Lite ele falta e o metapacote entra assim mesmo. A alternativa, um segundo `.deb` sem a dependência só para
   a cópia em disco, daria dois pacotes diferentes com a mesma versão. Como o apt pula calado um recomendado que não
   entra, a Full é segurada em dois pontos: `repos-50-externos.sh` (falta em `dist/extras`) e `gros-10-edicao-completa.sh`
   (não foi instalado).
3. **`gros-externos`** leva as receitas e o `tools/externos.py`. Depois do apt, o `gros install` baixa do fornecedor,
   confere o sha256, monta e instala. Roda como root do download ao apt, em `/var/cache/gros/externos`, para nenhum
   processo do usuário trocar o arquivo entre a conferência e a instalação. O pacote fica marcado como automático.
   Receita nova no `gros-externos` aparece como `ANTIGO` no `gros apps list`, e o `gros apps sync` atualiza.
4. **O plano antes de instalar** vem de campos `Gros-Flatpak`, `Gros-Pipx`, `Gros-Externo` e `Gros-Aviso` no control: o
   apt os mostra antes de baixar o metapacote. O que falha fora do apt vira aviso, com saída 0 e o comando para repetir
   (`gros apps sync`, que sai com 1 se algo continuar faltando).
5. **Agente opcional.** `metas_opcionais` vira `Recommends`: `gros-agent`, `gros-mcp`, `gros-claude` e
   `gros-claude-desktop` saem sem levar `gros-lite` ou `gros-full`.
6. **`gros remove`** simula, mostra e pergunta. Sem terminal, só aceita levar outros pacotes com `--sim`. Recusa sempre o
   que leve a base, o kernel ou a sessão gráfica; o agente sai se pedido pelo nome. `gros-full` depende de tudo, então
   tirar uma parte dela tira o `gros-full`: antes disso o resto da edição é marcado como manual, senão o próximo
   `apt autoremove` levaria o desktop.
7. **pipx global**, com versão fixa no catálogo: `uv` 0.14.0 (a mesma do travamento do `gros-pydata`) e PlatformIO 6.2.0.
   Só o pacote principal é fixo; as dependências do PlatformIO são as do dia. Versão mais nova posta à mão não é rebaixada.

## Limites
- A cópia em disco nasce com a versão da ISO. Correção dos `gros-*` chega quando alguém a publica nela (ADR 0018).
- Arduino IDE e RStudio só se atualizam com receita nova no `gros-externos` ou `.deb` novo publicado neste PC.
- `pacote_instalar` do gros-mcp chama o apt direto e não traz Flatpak, pipx nem externo.

## Evidência
`sudo make fumaca-instalar` (`tests/fumaca-instalar.sh`), num Ubuntu 26.04 limpo só com a cópia em disco:

| Grupo | Resultado |
|---|---|
| `base` | cópia em disco com 42 pacotes e 1,5 MB; `apt update` sem aviso, mesmo com o relógio atrasado; nome que não existe, programa do Ubuntu e fonte ausente explicados; listas vazias atualizadas sozinhas; tamanho dos Flatpaks antes da pergunta; `uv` e `pio` no pipx global (72 MB) |
| `eng-cad` | 664 pacotes do apt mais o FreeCAD do Flathub, em 4 minutos |
| `embedded` | 517 pacotes do apt, PlatformIO e Arduino IDE montado pela receita, em 3 min 30 s |
| `lite` | `gros-lite` inteira pela cópia em disco (3045 pacotes); `apt-get -s remove gros-agent` tira só `gros-agent` e `gros-mcp`, também com `--auto-remove` |
| `robot-drivers` | precisa de `dist/ros/*.deb`: só roda na forja |

Nenhuma ISO foi montada com estes ganchos ainda: os três rodaram sobre raízes de teste.
